"""Testy parserów na zapisanych stronach (tests/fixtures) – bez sieci.

Uruchomienie:  python3 -m unittest discover -s tests
"""
import json, re, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))
import zrodla  # noqa: E402


def fx(name):
    return (FX / name).read_text(encoding="utf-8")


def run(fn, name):
    """Skaner na jednej zapisanej stronie listy (fetch zwraca ją tylko raz – druga strona = brak)."""
    t = fx(name)
    calls = []

    def fetch(url):
        calls.append(url)
        return t if len(calls) == 1 else None
    return fn(fetch, 1, 0, log=lambda *a: None)


class Sane:
    """Wspólne sprawdzenia „rozsądnych” wartości dla każdej oferty."""

    def check_ads(self, ads, src, min_n, district_share=0.9, street_share=0.8):
        self.assertGreaterEqual(len(ads), min_n, f"{src}: za mało ofert")
        ids = [a["id"] for a in ads]
        self.assertEqual(len(ids), len(set(ids)), f"{src}: zduplikowane id")
        for a in ads:
            self.assertTrue(a["id"].startswith(src + ":"), a["id"])
            self.assertTrue(a["url"].startswith("https://"), a["url"])
            self.assertIsInstance(a["price"], (int, float), a["id"])
            self.assertTrue(500 <= a["price"] <= 60000, (a["id"], a["price"]))
            self.assertTrue(a["area"] and 8 <= a["area"] <= 400, (a["id"], a["area"]))
            self.assertTrue(a["rooms"] is None or 1 <= a["rooms"] <= 10, (a["id"], a["rooms"]))
            self.assertTrue(a["district"] is None or a["district"] in zrodla.DISTRICTS, (a["id"], a["district"]))
            if a.get("admin") is not None:
                self.assertTrue(0 <= a["admin"] < a["price"], (a["id"], a["admin"], a["price"]))
        self.assertGreaterEqual(sum(1 for a in ads if a["district"]) / len(ads), district_share, f"{src}: mało dzielnic")
        self.assertGreaterEqual(sum(1 for a in ads if a["rooms"]) / len(ads), 0.95, f"{src}: brak pokoi")
        if street_share:
            self.assertGreaterEqual(sum(1 for a in ads if a["street"]) / len(ads), street_share, f"{src}: mało ulic")
        return {a["id"]: a for a in ads}


class TestMorizon(unittest.TestCase, Sane):
    def test_list(self):
        ads = self.check_ads(run(zrodla.morizon, "morizon_list.html"), "morizon", 30)
        a = ads["morizon:1543412045"]   # Powiśle | Solec | 54 m²
        self.assertEqual((a["price"], a["area"], a["rooms"], a["floor"]), (5000.0, 54.0, 2, 3))
        self.assertEqual((a["district"], a["subdistrict"], a["street"]), ("Śródmieście", "Solec", "Solec"))
        # lokalizacja tylko „Warszawa” – dzielnica z tytułu („Saska Kępa | …”) albo z ulicy
        self.assertEqual(ads["morizon:1543411742"]["district"], "Praga-Południe")
        self.assertEqual(ads["morizon:1543412060"]["district"], "Śródmieście")   # Chmielna
        self.assertEqual(ads["morizon:1543411742"]["floor"], 0)                  # „parter/6”

    def test_detail(self):
        t = fx("morizon_detail.html")
        d = zrodla.detail(lambda u: t, {"url": "x", "source": "morizon"})
        self.assertAlmostEqual(d["lat"], 52.2288, places=3)
        self.assertAlmostEqual(d["lon"], 20.9976, places=3)
        self.assertEqual(d["floor"], 3)
        self.assertIn("Chmiel", d["desc"])


class TestNieruchomosciOnline(unittest.TestCase, Sane):
    def test_list(self):
        ads = self.check_ads(run(zrodla.nol, "nol_list.html"), "nol", 30)
        a = ads["nol:27146514"]
        self.assertEqual((a["price"], a["area"], a["rooms"], a["district"], a["street"]), (3600.0, 49.0, 2, "Śródmieście", "Solec"))
        self.assertEqual(ads["nol:27004245"]["district"], "Targówek")       # z danych kafelka (rlocqtn)
        self.assertEqual(ads["nol:27124399"]["district"], "Mokotów")        # brak w kafelku → z opisu
        self.assertEqual(ads["nol:27038918"]["district"], "Praga-Południe")  # Aleja Jerzego Waszyngtona
        # „Mikrokawalerka” 11 m² to w opisie „Pokój do wynajęcia … w 3-pokojowym mieszkaniu” – odrzucona
        self.assertNotIn("nol:26988420", ads)

    def test_detail(self):
        t = fx("nol_detail.html")
        d = zrodla.detail(lambda u: t, {"url": "x", "source": "nieruchomosci-online"})
        self.assertAlmostEqual(d["lat"], 52.3101, places=3)
        self.assertEqual(d["floor"], 0)          # „parter / 4”
        self.assertEqual(d["admin"], 2000)       # „Opłaty uzupełniające: 2 000 zł”


class TestDomiporta(unittest.TestCase, Sane):
    def test_list(self):
        ads = self.check_ads(run(zrodla.domiporta, "domiporta_list.html"), "domiporta", 30)
        a = ads["domiporta:157003130"]
        self.assertEqual((a["price"], a["area"], a["rooms"]), (3000.0, 54.0, 2))
        self.assertEqual((a["district"], a["subdistrict"]), ("Praga-Południe", "Saska Kępa"))
        self.assertEqual(a["admin"], 1310)               # „+ czynsz: 1 310 zł” z kafelka
        self.assertIsNone(ads["domiporta:157018409"]["admin"])
        self.assertGreaterEqual(sum(1 for x in ads.values() if x["admin"]), 25)
        self.assertEqual(ads["domiporta:157017272"]["district"], "Mokotów")  # „Warszawa: Wiślicka” – z ulicy
        self.assertEqual(ads["domiporta:157003111"]["area"], 41.4)           # metraż z przecinkiem

    def test_detail(self):
        t = fx("domiporta_detail.html")
        d = zrodla.detail(lambda u: t, {"url": "x", "source": "domiporta"})
        self.assertAlmostEqual(d["lat"], 52.2251, places=3)
        self.assertEqual((d["floor"], d["year"]), (4, 1960))
        # na stronie są kafelki podobnych ofert z „+ czynsz: 1 300 zł” – to nie jest czynsz tej oferty
        self.assertIsNone(d["admin"])


class TestAdresowo(unittest.TestCase, Sane):
    def test_list(self):
        ads = self.check_ads(run(zrodla.adresowo, "adresowo_list.html"), "adresowo", 30, street_share=0.7)
        a = ads["adresowo:u7c1b0"]
        self.assertEqual((a["price"], a["area"], a["rooms"], a["district"], a["street"]), (2950.0, 37.0, 2, "Bielany", "ul. Przy Agorze"))
        # „Warszawa · Kabaty” – drugi wiersz to osiedle, nie ulica
        k = ads["adresowo:o7g0t8"]
        self.assertEqual((k["district"], k["subdistrict"], k["street"]), ("Ursynów", "Kabaty", None))

    def test_detail(self):
        t = fx("adresowo_detail.html")
        d = zrodla.detail(lambda u: t, {"url": "x", "source": "adresowo"})
        self.assertAlmostEqual(d["lat"], 52.2927, places=3)
        self.assertEqual((d["floor"], d["admin"]), (2, 674))


class TestLifeSpot(unittest.TestCase):
    def test_page(self):
        t = fx("lifespot.html")
        ads = zrodla.lifespot(lambda u: t if u == zrodla.LIFESPOT_WAW[0] else None, 1, 0, log=lambda *a: None)
        self.assertGreaterEqual(len(ads), 3)
        for a in ads:
            self.assertEqual(a["district"], "Praga-Południe")
            self.assertTrue(a["street"].startswith("Ostrobramska"))
            self.assertTrue(2000 <= a["price"] <= 10000 and 15 <= a["area"] <= 100 and 1 <= a["rooms"] <= 5)
            self.assertEqual(a["admin"], 0)


class TestOtodomOlx(unittest.TestCase, Sane):
    @classmethod
    def setUpClass(cls):
        import tracker
        cls.tracker = tracker

    def test_otodom(self):
        t = fx("otodom_list.html")
        sa = json.loads(re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S).group(1))["props"]["pageProps"]["data"]["searchAds"]
        ads = [a for a in (self.tracker.parse_otodom(it) for it in sa["items"]) if a]
        self.check_ads(ads, "otodom", 25, street_share=0.3)
        for a in ads:
            self.assertTrue(a["admin"] is None or a["admin"] < a["price"])
            self.assertTrue(a["floor"] is None or -1 <= a["floor"] <= 99)

    def test_olx(self):
        t = fx("olx_list.html")
        i = t.index("window.__PRERENDERED_STATE__")
        raw, _ = json.JSONDecoder().raw_decode(t[t.index('"', i):])
        raw_ads = json.loads(raw)["listing"]["listing"]["ads"]
        ads = self.check_ads([a for a in (self.tracker.parse_olx(x) for x in raw_ads) if a], "olx", 30,
                             district_share=0.85, street_share=0)
        g = [a for a in ads.values() if "Gibalskiego" in a["title"]]
        self.assertTrue(g and g[0]["district"] == "Wola")    # OLX podaje Śródmieście, tytuł mówi „Wola”

    def test_olx_admin_equal_to_price(self):
        a = {"id": 1, "url": "https://www.olx.pl/d/oferta/x", "title": "Mieszkanie 2 pokoje", "price": {"regularPrice": {"value": 2600}},
             "params": [{"key": "rent", "value": "2600 zł"}, {"key": "m", "value": "34 m²"}, {"key": "rooms", "normalizedValue": "two"}],
             "location": {"districtName": "Mokotów"}}
        r = self.tracker.parse_olx(a)
        self.assertIsNone(r["admin"])      # czynsz = cena => wpisano czynsz najmu, nie administracyjny
        self.assertEqual((r["rooms"], r["area"]), (2, 34.0))

    def test_olx_room_ad(self):
        a = {"id": 2, "url": "https://www.olx.pl/d/oferta/y", "title": "Pokoje z balkonem do wynajęcia - ulica Postępu",
             "price": {"regularPrice": {"value": 1750}}, "params": [{"key": "m", "value": "13 m²"}], "location": {}}
        self.assertIsNone(self.tracker.parse_olx(a))


class TestHelpers(unittest.TestCase):
    def test_district_basic(self):
        d = zrodla.district_from
        self.assertEqual(d("Warszawa Mokotów"), "Mokotów")
        self.assertEqual(d("praga-poludnie-ul-grochowska"), "Praga-Południe")
        self.assertEqual(d("Praga Południe (Gocławek)", loose=True), "Praga-Południe")
        self.assertEqual(d("Praga-Północ, Stalowa", loose=True), "Praga-Północ")
        self.assertEqual(d("Praga", loose=True), "Praga-Północ")
        self.assertEqual(d("Praga Płd.", loose=True), "Praga-Południe")
        self.assertEqual(d("Saska Kępa"), "Praga-Południe")
        self.assertIsNone(d("Kraków Nowa Huta"))

    def test_district_inflection(self):
        d = zrodla.district_from
        self.assertEqual(d("Mieszkanie na Mokotowie, 2 pokoje"), "Mokotów")
        self.assertEqual(d("Kawalerka na Woli przy metrze"), "Wola")
        self.assertEqual(d("2 pokoje na Bielanach"), "Bielany")
        self.assertEqual(d("Apartament w Śródmieściu"), "Śródmieście")
        self.assertEqual(d("Nowe mieszkanie na Ursynowie"), "Ursynów")
        self.assertEqual(d("Kawalerka na Pradze-Południe"), "Praga-Południe")
        self.assertEqual(d("Dwa pokoje na Pradze Północ"), "Praga-Północ")
        self.assertEqual(d("blisko Kabat, mieszkanie na Kabatach"), "Ursynów")
        self.assertEqual(d("okolice Żoliborza"), "Żoliborz")

    def test_district_ambiguous(self):
        d = zrodla.district_from
        self.assertIsNone(d("Mieszkanie do woli umeblowane"))           # „do woli” to nie Wola
        self.assertIsNone(d("Czyste mieszkanie koło metra blisko centrum"))
        self.assertIsNone(d("Mieszkanie na Pradze"))                    # która Praga? – nie zgadujemy
        self.assertIsNone(d("w wesołej atmosferze"))
        self.assertEqual(d("Koło", loose=True), "Wola")                 # w polu lokalizacji już tak
        self.assertEqual(d("Wesoła, Stara Miłosna", loose=True), "Wesoła")

    def test_district_earliest_wins(self):
        self.assertEqual(zrodla.district_from("Mokotów, blisko Ursynowa"), "Mokotów")
        self.assertEqual(zrodla.district_from("", None, "Bemowo"), "Bemowo")

    def test_explicit_district(self):
        e = zrodla.explicit_district
        self.assertEqual(e("Mieszkanie Warszawa ul. Gibalskiego 19 Wola Centrum"), "Wola")
        self.assertEqual(e("Kawalerka na Mokotowie"), "Mokotów")
        self.assertIsNone(e("3 pokoje | Wola Park | Garaż"))           # nazwa galerii
        self.assertIsNone(e("Nowoczesny apartament Ochota/Włochy"))     # dwie dzielnice
        self.assertIsNone(e("Saska Kępa, kamienica"))                   # osiedle – nie liczymy jako „wprost”

    def test_street_district(self):
        s = zrodla.street_district
        self.assertEqual(s("ul. Polinezyjska 5"), "Ursynów")
        self.assertEqual(s("Aleja Jerzego Waszyngtona"), "Praga-Południe")
        self.assertEqual(s("Wiślicka"), "Mokotów")
        self.assertIsNone(s("Grzybowska"))        # Wola/Śródmieście – nie zgadujemy
        self.assertIsNone(s(None))

    def test_num(self):
        n = zrodla.num
        self.assertEqual(n("3 500 zł"), 3500)
        self.assertEqual(n("2\xa0950 zł"), 2950)
        self.assertEqual(n("41,40 m²"), 41.4)
        self.assertEqual(n("37.5"), 37.5)
        self.assertEqual(n(1200), 1200)
        self.assertIsNone(n(None))
        self.assertIsNone(n("brak"))

    def test_floor_from(self):
        f = zrodla.floor_from
        self.assertEqual(f("parter/6"), 0)
        self.assertEqual(f("piętro 3/9"), 3)
        self.assertEqual(f("Parter"), 0)
        self.assertEqual(f("-1"), -1)
        self.assertIsNone(f(None))
        self.assertIsNone(f("brak"))

    def test_rooms_from_title(self):
        r = zrodla.rooms_from_title
        self.assertEqual(r("Przytulna kawalerka blisko metra"), 1)
        self.assertEqual(r("Studio z balkonem"), 1)
        self.assertEqual(r("Do wynajęcia 2-pokojowe mieszkanie"), 2)
        self.assertEqual(r("3 pokoje z balkonem"), 3)
        self.assertEqual(r("Apartament trzypokojowy"), 3)
        self.assertIsNone(r("Mieszkanie z widokiem"))
        self.assertIsNone(r("Mieszkanie 45 m2"))

    def test_room_ad(self):
        f = zrodla.is_room_ad
        self.assertTrue(f("Pokój do wynajęcia", "", 12))
        self.assertTrue(f("Mikrokawalerka", "Pokój do wynajęcia w 3-pokojowym mieszkaniu", 11))
        self.assertTrue(f("Nieduży pokój dla jednej osoby w 3 pok.mieszaniu", "", 8))
        self.assertFalse(f("Kawalerka 18 m²", "Mieszkanie jednopokojowe", 18))
        self.assertFalse(f("2 pokoje", "Duży pokój do pracy zdalnej", 45))   # metraż mieszkania – nie pokój

    def test_fix(self):
        a = zrodla.ad(id="x:1", price=3000, admin=3000, title="Kawalerka", street="ul. Sarmacka 1")
        self.assertIsNone(a["admin"])
        self.assertEqual(a["rooms"], 1)
        self.assertEqual(a["district"], "Wilanów")
        self.assertEqual(zrodla.ad(id="x:2", price=3000, admin=600)["admin"], 600)


if __name__ == "__main__":
    unittest.main()
