import json
import sqlite3
import unittest
from types import SimpleNamespace as NS

import szczegoly as sz
import teczka
import tracker
import zdjecia

DOS = {"verdict": "dobre", "why": "Ładne, garaż w cenie.", "interior": "nowoczesne", "taste": 14, "building": "nowy_po_2015",
       "layout": "duzy_salon", "hidden_costs": ["prąd osobno"], "red_flags": [], "questions": ["Od kiedy wolne?"],
       "negotiation": ["wisi 40 dni"], "good": ["klimatyzacja"]}
AREA = {"vibe": "Nowe osiedle.", "commute": "Metro 400 m.", "daily": "Lidl obok.", "green": "Park 300 m.",
        "noise": "Cicho.", "parking": "Łatwo.", "pros": ["metro"], "cons": ["korki"]}


def resp(obj, tin=10000, tout=1000, stop="end_turn"):
    return NS(stop_reason=stop, content=[NS(type="text", text=json.dumps(obj))],
              usage=NS(input_tokens=tin, output_tokens=tout, cache_creation_input_tokens=0, cache_read_input_tokens=0))


class Fake:
    def __init__(self, responses):
        self.responses, self.calls, self.messages = list(responses), [], self

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(sz.SCHEMA)
    for col, t in sz.EXTRA_COLS.items():
        try:
            c.execute(f"ALTER TABLE details ADD COLUMN {col} {t}")
        except sqlite3.OperationalError:
            pass
    teczka.ensure(c)
    return c


def row(i, surplus=100, match=True, **kw):
    return {"id": i, "source": "otodom", "title": "Mieszkanie " + i, "price": 3000, "admin": 500, "total": 3500,
            "area": 40, "rooms": 2, "surplus": surplus, "match": match, "near": False, "desc": "Opis " + i,
            "lat": 52.2, "lon": 21.0, "loc_exact": True, "district": "Mokotów", **kw}


CFG = {"budget_usd_month": 7.0, "dossier": {"enabled": True, "top": 2, "budget_usd_run": 1.0, "priority": ["otodom:9"]},
       "area": {"enabled": True, "top": 5, "budget_usd_run": 1.0}}


class TestDossier(unittest.TestCase):
    def test_priority_first_then_ranking(self):
        rows = [row("otodom:1", 500), row("otodom:2", 300), row("otodom:9", -50, match=False), row("otodom:3", 900, suspect=True)]
        got = [r["id"] for r in teczka.pick_dossier(rows, ["otodom:9"], 2)]
        self.assertEqual(got, ["otodom:9", "otodom:1"])

    def test_run_saves_and_skips_unchanged(self):
        c = db()
        rows = [row("otodom:9"), row("otodom:1", 400)]
        fake = Fake([resp(DOS), resp(DOS)])
        n = teczka.run_dossiers(c, rows, CFG, client=fake)
        self.assertEqual(n, 2)
        self.assertIn("Opis otodom:9", fake.calls[0]["messages"][0]["content"][-1]["text"])
        d = teczka.dossiers(c)
        self.assertEqual(d["otodom:9"]["taste"], 10)           # przycięte do 1–10
        self.assertGreater(zdjecia.month_spend(c), 0)          # koszt w tym samym liczniku co zdjęcia
        self.assertEqual(teczka.run_dossiers(c, rows, CFG, client=Fake([])), 0)   # bez zmian = bez kosztu
        rows[0]["price"] = 2900                                 # zmiana ceny => nowa teczka
        self.assertEqual(teczka.run_dossiers(c, rows, CFG, client=Fake([resp(DOS)])), 1)

    def test_budget_stop(self):
        c = db()
        cfg = {**CFG, "budget_usd_month": 0.01}
        self.assertEqual(teczka.run_dossiers(c, [row("otodom:9")], {**cfg, "dossier": {**CFG["dossier"], "budget_usd_month": 0.01}},
                                             client=Fake([])), 0)

    def test_failed_not_retried(self):
        c = db()
        rows = [row("otodom:9")]
        teczka.run_dossiers(c, rows, CFG, client=Fake([resp(DOS, stop="refusal")]))
        self.assertEqual(teczka.dossiers(c), {})
        self.assertEqual(teczka.run_dossiers(c, rows, CFG, client=Fake([])), 0)


class TestArea(unittest.TestCase):
    def test_cells_shared_and_facts(self):
        c = db()
        ap = {"metro": [[52.201, 21.0, "Wilanowska"]], "train": [], "tram": [[52.2005, 21.0, "Racławicka"]], "park": []}
        rows = [row("otodom:9"), row("otodom:1", 400, lat=52.2001), row("otodom:2", 300, lat=52.25)]
        fake = Fake([resp(AREA, 1500, 700), resp(AREA, 1500, 700)])
        n = teczka.run_areas(c, rows, CFG, client=fake, ap=ap)
        self.assertEqual(n, 2)                                   # 9 i 1 w tej samej kratce
        txt = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("Wilanowska", txt)
        self.assertIn("Racławicka", txt)
        a = teczka.areas(c)
        self.assertEqual(a[teczka.cell(52.2, 21.0)]["facts"]["metro"], "Wilanowska (111 m)")


class TestMultisport(unittest.TestCase):
    def test_chains(self):
        p = {"gym": [[52.2, 21.0, "McFit"], [52.21, 21.0, "Zdrofit Racławicka"], [52.2, 21.0, "Fitness  Academy"]]}
        self.assertEqual([g[2] for g in sz.ms_gyms(p)], ["Zdrofit Racławicka", "Fitness  Academy"])
        self.assertEqual(sz.nearest(52.2, 21.0, sz.ms_gyms(p))[1], "Fitness  Academy")


class TestMarketPool(unittest.TestCase):
    CRIT = {"rooms": [1, 2], "min_area_m2": 30, "excluded_districts": ["Białołęka"], "move_in": {"to": "2027-01-05"}}

    def test_pool_and_picks(self):
        base = dict(price=3500, area=40, rooms=2, district="Wola", garage=1, total=3900, basic_ok=False, year=2019)
        rs = [dict(id="a", **base, photo_ai={"interior": "nowoczesne"}),
              dict(id="b", **{**base, "total": 4200}, photo_ai={"interior": "luksusowe"}),      # za drogo
              dict(id="c", **{**base, "garage": None}, photo_ai={"interior": "luksusowe"}),     # bez garażu
              dict(id="d", **base, free_from="2027-02-01", photo_ai={"interior": "luksusowe"}), # za późno
              dict(id="e", **base, photo_ai={"interior": "zwykle"}),
              dict(id="f", **{**base, "basic_ok": True}, photo_ai={"interior": "luksusowe"}),   # już na liście
              dict(id="g", **{**base, "year": 1976}, photo_ai={"interior": "nowoczesne"}),      # PRL po remoncie
              dict(id="h", **{**base, "year": None}, photo_ai={"interior": "nowoczesne", "building": "blok_prl"}),
              dict(id="i", **{**base, "year": None}, photo_ai={"interior": "nowoczesne", "building": "nowy_po_2015"})]
        self.assertEqual([r["id"] for r in tracker.market_pool(rs, self.CRIT)], ["a", "e", "i"])
        tracker.mark_market_picks(rs, self.CRIT)
        self.assertEqual([r["id"] for r in rs if r.get("mkt_pick")], ["a", "i"])



class TestAiFilter(unittest.TestCase):
    def test_ai_near_only_close_ones(self):
        c = {"min_year": 2018}
        ok = {"ai_old": True, "basic_ok": True, "year": 2020, "surplus": 5, "title": "x", "photo_ai": {"interior": "zwykle", "taste_why": "szare panele"}}
        rows = [{**ok, "id": "a"}, {**ok, "id": "b", "surplus": 90}, {**ok, "id": "rok", "year": None}, {**ok, "id": "stary", "year": 2010},
                {**ok, "id": "drogi", "basic_ok": False}, {**ok, "id": "zly", "photo_ai": {"interior": "zle"}},
                {**ok, "id": "susp", "suspect": True}, {**ok, "id": "moje", "watched": True}, {**ok, "id": "lista", "ai_old": False}]
        out = tracker.ai_near(rows, c)
        self.assertEqual([r["id"] for r in out], ["b", "a"])
        self.assertEqual(out[0]["ai_why"], "szare panele")
        self.assertEqual(len(tracker.ai_near(rows, c, limit=1)), 1)

    def test_ai_old(self):
        c = {}
        self.assertIsNone(tracker.ai_old({}, c))
        self.assertTrue(tracker.ai_old({"photo_ai": {"interior": "zwykle", "building": "nowy_po_2015"}}, c))
        self.assertTrue(tracker.ai_old({"photo_ai": {"interior": "nowoczesne", "building": "blok_prl"}}, c))
        self.assertTrue(tracker.ai_old({"photo_ai": {"interior": "nowoczesne", "building": "lata_2000_2014"}}, c))
        self.assertFalse(tracker.ai_old({"photo_ai": {"interior": "nowoczesne", "building": "nie_wiadomo"}}, c))
        # druga opinia ma pierwszeństwo
        self.assertFalse(tracker.ai_old({"photo_ai": {"interior": "zwykle"}, "photo_ai2": {"interior": "luksusowe", "building": "nowy_po_2015"}}, c))

    def test_adresowo_hex_photo_ids(self):
        import zdjecia
        page = ('<img src="https://s2.adresowa.pl/oi/17/1c/418ab2_413f_xbig.jpg">'
                '<img src="https://s2.adresowa.pl/oi/17/1c/418ab2_413f_xbig-2-pokojowe.jpg">'
                '<img src="https://s2.adresowa.pl/oi/37/65/418ab2_ef9b_xbig-2-pokojowe.jpg">')
        urls = zdjecia.image_urls(lambda u: page, {"source": "adresowo", "url": "x"}, 8)
        self.assertEqual(len(urls), 2)


if __name__ == "__main__":
    unittest.main()
