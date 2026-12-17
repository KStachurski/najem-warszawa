"""Strażnik ofert (straz.py) i źródło Gratka – bez sieci."""
import io
import json
import sqlite3
import sys
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import straz  # noqa: E402
import szczegoly as sz  # noqa: E402
import zrodla  # noqa: E402

I18N = '"ad.inactiveAdTitle":"Ogłoszenie nieaktualne","ad.x":"To ogłoszenie nie jest już dostępne"'


def otodom_page(status="active", price=2999, rent=860):
    ad = {"id": 1, "status": status, "target": {"Price": price, "Rent": rent}}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps({"props": {"pageProps": {"ad": ad}}})}</script></html>'


def olx_page(status="active", active=True, price=3000, rent=None):
    params = [{"key": "rent", "normalizedValue": str(rent)}] if rent else []
    state = {"ad": {"ad": {"id": 5, "status": status, "isActive": active, "price": {"regularPrice": {"value": price}}, "params": params}}}
    # tłumaczenia interfejsu z „Ogłoszenie nieaktualne” są na KAŻDEJ stronie OLX – nie mogą oznaczać zdjęcia
    return f'<script>var t={{{I18N}}}</script><script>window.__PRERENDERED_STATE__= {json.dumps(json.dumps(state))};</script>'


def db():
    c = sqlite3.connect(":memory:")
    c.executescript("""CREATE TABLE listings(id TEXT PRIMARY KEY, source TEXT, url TEXT, price REAL, admin REAL,
                       active INT DEFAULT 1, last_seen TEXT);
                       CREATE TABLE price_history(id TEXT, ts TEXT, price REAL, admin REAL);""")
    c.execute("INSERT INTO listings VALUES('otodom:1','otodom','https://www.otodom.pl/pl/oferta/a-ID1',2999,860,0,'x')")
    return c


class Resp:
    def __init__(self, body, url, status=200):
        self.body, self.url, self.status = body, url, status

    def read(self):
        return self.body.encode()

    def geturl(self):
        return self.url


class Parsers(unittest.TestCase):
    def test_otodom(self):
        self.assertEqual(straz.parse_otodom(otodom_page())["status"], "active")
        r = straz.parse_otodom(otodom_page(price=3100, rent=900))
        self.assertEqual((r["price"], r["admin"]), (3100, 900))
        self.assertEqual(straz.parse_otodom(otodom_page(status="removed_by_user"))["status"], "gone")
        self.assertIsNone(straz.parse_otodom("<html>brak danych</html>"))

    def test_olx_i18n_text_is_not_gone(self):
        r = straz.parse_olx(olx_page(rent=500, price=3200))
        self.assertEqual((r["status"], r["price"], r["admin"]), ("active", 3200, 500))
        self.assertEqual(straz.parse_olx(olx_page(status="removed_by_user", active=False))["status"], "gone")
        self.assertIsNone(straz.parse_olx("<html></html>"))

    def test_check_http(self):
        url = "https://www.otodom.pl/pl/oferta/a-ID1"

        def opener(code=None, body="", final=None):
            def f(req, timeout=0):
                if code:
                    raise urllib.error.HTTPError(url, code, "x", {}, io.BytesIO(b""))
                return Resp(body, final or url)
            return f
        self.assertEqual(straz.check(url, "otodom", opener(code=404))["status"], "gone")
        self.assertEqual(straz.check(url, "otodom", opener(code=403))["status"], "unknown")
        self.assertEqual(straz.check(url, "otodom", opener(body=otodom_page(), final="https://www.otodom.pl/pl/wyniki"))["status"], "gone")
        self.assertEqual(straz.check(url, "otodom", opener(body=otodom_page()))["status"], "active")

        def boom(req, timeout=0):
            raise OSError("sieć")
        self.assertEqual(straz.check(url, "otodom", boom)["status"], "unknown")


class Record(unittest.TestCase):
    def test_gone_needs_two_scans(self):
        c = db()
        u = "https://www.otodom.pl/pl/oferta/a-ID1"
        self.assertEqual(straz.record(c, "otodom:1", u, {"status": "gone"}, ts="2026-12-09T10:00:00+00:00"), "pending")
        # ten sam skan (kilka minut później) – nadal tylko „do potwierdzenia”
        self.assertEqual(straz.record(c, "otodom:1", u, {"status": "gone"}, ts="2026-12-09T10:05:00+00:00"), "pending")
        self.assertNotIn("otodom:1", sz.gone_ids(c))
        # błąd sieci nie zmienia licznika
        self.assertEqual(straz.record(c, "otodom:1", u, {"status": "unknown"}, ts="2026-12-09T10:40:00+00:00"), "unknown")
        self.assertEqual(straz.record(c, "otodom:1", u, {"status": "gone"}, ts="2026-12-09T11:10:00+00:00"), "gone")
        self.assertIn("otodom:1", sz.gone_ids(c, days=10 ** 4))

    def test_active_revives_and_tracks_price(self):
        c = db()
        u = "https://www.otodom.pl/pl/oferta/a-ID1"
        straz.record(c, "otodom:1", u, {"status": "gone"}, ts="2026-12-09T10:00:00+00:00")
        self.assertEqual(straz.record(c, "otodom:1", u, {"status": "active", "price": 2899, "admin": 860}), "active")
        row = c.execute("SELECT price, admin, active FROM listings").fetchone()
        self.assertEqual(row, (2899, 860, 1))
        self.assertEqual(c.execute("SELECT price FROM price_history").fetchall(), [(2899,)])
        self.assertEqual(c.execute("SELECT streak, status FROM watch").fetchone(), (0, "active"))
        # brak czynszu na stronie nie kasuje znanego czynszu i nie jest „zmianą ceny”
        straz.record(c, "otodom:1", u, {"status": "active", "price": 2899, "admin": None})
        self.assertEqual(c.execute("SELECT COUNT(*) FROM price_history").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT admin FROM listings").fetchone()[0], 860)

    def test_old_unconfirmed_gone_flags_reset_once(self):
        c = db()
        sz.ensure_alive(c)
        c.execute("INSERT INTO alive VALUES('olx:9','2026-12-08T00:00:00+00:00',1)")
        straz.ensure(c)
        self.assertEqual(sz.gone_ids(c, days=10 ** 4), set())
        sz.mark_gone(c, "olx:9", 1)
        straz.ensure(c)   # tylko przy pierwszym utworzeniu tabeli
        self.assertEqual(sz.gone_ids(c, days=10 ** 4), {"olx:9"})

    def test_run_orders_mine_first_and_snapshot(self):
        c = db()
        seen = []

        def checker(url, source):
            seen.append(url)
            return {"status": "active", "price": 2999, "admin": 860}
        tg = {"olx:7": ("match", "https://www.olx.pl/d/oferta/x-ID7.html"), "otodom:1": ("saved", None)}
        straz.run(c, tg, delay=0, checker=checker)
        self.assertEqual(seen[0], "https://www.otodom.pl/pl/oferta/a-ID1")   # url z bazy, Twoje najpierw
        snap = straz.snapshot(c, {"otodom:1", "olx:7"})
        self.assertEqual((snap["otodom:1"]["st"], snap["olx:7"]["st"]), ("active", "active"))


class Statuses(unittest.TestCase):
    ST = {"otodom:1": {"s": "saved", "snap": {"url": "u1"}}, "olx:2": {"s": "rejected"}, "olx:3": {"s": "wrote"},
          "r:otodom:1": {"x": 1}, "otodom:4": {"s": None, "snap": {"url": "u4"}},
          "fin": {"lv": {"otodom:4": 5, "olx:2": 3, "otodom:5": -2}}}

    def test_watched(self):
        w = straz.watched(self.ST, ["otodom:9", "olx:2"], finalists=True)
        self.assertEqual(set(w), {"otodom:1", "olx:3", "otodom:4", "otodom:9"})
        self.assertEqual(w["otodom:4"], ("fin", "u4"))
        # 17.12: domyślnie bez finalistów – tylko statusy z Centrum
        self.assertEqual(set(straz.watched(self.ST, ["otodom:9", "olx:2"])), {"otodom:1", "olx:3"})

    def test_load_from_gist_and_cache(self):
        with TemporaryDirectory() as d:
            cache = Path(d) / "st.json"
            calls = []

            def opener(req, timeout=0):
                calls.append(req.full_url)
                if "page=" in req.full_url:
                    return Resp(json.dumps([{"id": "abc", "files": {straz.GIST_FILE: {}}}]), req.full_url)
                return Resp(json.dumps({"files": {straz.GIST_FILE: {"content": json.dumps(self.ST)}}}), req.full_url)
            self.assertEqual(straz.load_statuses(cache, token="t", opener=opener), self.ST)
            self.assertTrue(calls[1].endswith("/gists/abc"))

            def down(req, timeout=0):
                raise OSError("x")
            self.assertEqual(straz.load_statuses(cache, token="t", opener=down), self.ST)   # ostatnia kopia
            self.assertEqual(straz.load_statuses(Path(d) / "brak.json", token=""), {})


NODE = {"idOnFrontend": "49786823", "title": "mieszkanie na wynajem", "advertisementText": "Odnowione 2 pokoje, Warszawa Włochy",
        "url": "/nieruchomosci/mieszkanie-warszawa-wlochy-lamana/oi/49786823", "addedAt": "2026-11-23", "area": "40",
        "numberOfRooms": "2 pokoje", "floorFormatted": "piętro 2/6", "price": {"amount": "3200.00"},
        "location": {"location": ["mazowieckie", "Warszawa", "Włochy", "Stare Włochy"], "street": "Łamana",
                     "map": {"center": {"latitude": 52.205273, "longitude": 20.914422}}},
        "contact": {"company": None, "person": {"type": "OWNER"}}}


class Gratka(unittest.TestCase):
    def setUp(self):
        zrodla._gratka_cache.clear()

    def test_listing(self):
        pages = []

        def gql(q, v):
            pages.append(v["url"])
            return {"searchProperties": {"properties": {"totalCount": 40, "nodes": [NODE, {**NODE, "location": {"location": ["x", "Kraków"]}}]}}}
        out = zrodla.gratka(lambda u: None, 5, 0, log=lambda *_: None, gql=gql)
        self.assertEqual(len(pages), 2)           # 40 ofert / 35 na stronę
        self.assertIn("sort=newest", pages[0])
        a = out[0]
        self.assertEqual((a["id"], a["price"], a["area"], a["rooms"], a["floor"], a["district"], a["street"], a["private"]),
                         ("gratka:49786823", 3200, 40, 2, 2, "Włochy", "Łamana", 1))
        self.assertEqual(a["url"], "https://gratka.pl/nieruchomosci/mieszkanie-warszawa-wlochy-lamana/oi/49786823")
        self.assertEqual(len(out), 2)              # obie strony, bez Krakowa

    def test_detail_and_gone(self):
        prop = {"floor": 2, "description": "<p>Czynsz administracyjny 450 zł miesięcznie.</p>", "price": {"amount": "3200.00"},
                "detailedInformation": [{"label": "Dostępne od", "value": "2026-11-24"}],
                "buildingDetailedInformation": [{"label": "Rok budowy", "value": "2004"}],
                "photos": [{"id": "aHR0cHM6Ly9kLWdyLmNkbmdyLnBsL2EuanBn"}]}
        r = {"url": "https://gratka.pl" + NODE["url"], "lat": 52.2, "lon": 20.9, "source": "gratka"}
        d = zrodla.gratka_detail(r, gql=lambda q, v: {"getProperty": prop})
        self.assertEqual((d["year"], d["admin"], d["floor"], d["lat"]), (2004, 450, 2, 52.2))
        self.assertEqual(zrodla.gratka_photos(zrodla.gratka_property(r["url"])), ["https://d-gr.cdngr.pl/a.jpg"])
        zrodla._gratka_cache.clear()
        self.assertEqual(zrodla.gratka_detail(r, gql=lambda q, v: {"getProperty": None}), {"gone": True})
        zrodla._gratka_cache.clear()
        self.assertIsNone(zrodla.gratka_detail(r, gql=lambda q, v: None))
        zrodla._gratka_cache.clear()
        self.assertEqual(straz.check(r["url"], "gratka", gql=lambda q, v: {"getProperty": prop})["price"], 3200)


if __name__ == "__main__":
    unittest.main()
