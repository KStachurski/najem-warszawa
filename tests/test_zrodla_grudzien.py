"""Źródła dodane 12.12.2026: Domplace, Mapawynajmu, Lett + miesięczne podniesienie limitu AI (bez sieci).
Uruchom: python -m unittest discover -s tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import zrodla  # noqa: E402
import zdjecia  # noqa: E402
import tracker  # noqa: E402
import szczegoly as sz  # noqa: E402

DOMPLACE_X = {"id": 41331, "title": "WŁOCHY Raków | 2 pokoje 43 m² | Balkon + Garaż | Nowy blok 2024",
              "description": "Wynajmę mieszkanie<br>w budynku z 2024", "price": 3600, "location": "WARSZAWA, WŁOCHY, ul. Jutrzenki 114F",
              "areaM2": 43, "rooms": 2, "createdAt": "2026-12-10T11:08:23", "latitude": 52.19, "longitude": 20.93,
              "isHidden": False, "isDemo": False, "buildYear": 2024, "floor": 1, "hasBalcony": True, "hasGarage": True,
              "photos": [{"url": "/uploads/listings/41331/a.webp", "isMain": False}, {"url": "/uploads/listings/41331/b.webp", "isMain": True}],
              "ownerCompanyType": "agent", "ownerCompanyName": "hōmfi"}

MAPA_HTML = ('<html><script>self.__next_f.push([1,"{\\"latitude\\":52.2933234,\\"longitude\\":20.928664,'
             '\\"availabilityDate\\":\\"2026-12-12\\"}"])</script><body><h1>Mieszkanie na wynajem Warszawa - Bielany</h1> 518 Pokaż '
             '<p>41.4 m<sup>2</sup></p><p>2600 <sup>00</sup> zł /MC</p> 62 81 zł /m 2 /MC <p>1 pokój</p><p>5 piętro</p>'
             '<h2>Zalety</h2> Winda. Opłaty miesięcznie: czynsz najmu - 2600 zł + 700 zł czynsz administracyjny. '
             '<img src="https://warsawlease.s3.eu-central-1.amazonaws.com/announcements/19414/x-.png">'
             '<img src="https://warsawlease.s3.eu-central-1.amazonaws.com/announcements/18000/inna-.png">'
             '<footer>Dla wynajmujących</footer></body></html>')

LETT_HTML = ('<html><head><title>Apartament 2-pokojowy na abonament, 34 m² | Lett</title></head><body>'
             '<p>Dostępne od lutego 2027</p><p>3 700 PLN / mies. przy podpisaniu umowy do 31.12.2026, potem 3 850 PLN</p>'
             '<p>Pokoje</p><p>2 pokoje</p><p>Metraż</p><p>34,04 m²</p><p>Piętro</p><p>6</p>'
             '<h2>O lokalu</h2><p>LETT Metro Młociny przy ul. Otulinowej 7, Bielany.</p>'
             '<h3>Udogodnienia budynku</h3><p>Metro 3 min</p><p>Winda</p><p>Fitness</p>'
             '<img src="https://hamiltonmay.s3.amazonaws.com/y/yWEZx5JDEbFi6hk55.jpg"></body></html>')


class Domplace(unittest.TestCase):
    def test_ad(self):
        a = zrodla.domplace_ad(DOMPLACE_X)
        self.assertEqual(a["id"], "domplace:41331")
        self.assertEqual((a["price"], a["area"], a["rooms"], a["floor"]), (3600, 43, 2, 1))
        self.assertEqual(a["district"], "Włochy")
        self.assertEqual(a["street"], "Jutrzenki 114F")
        self.assertEqual(a["photo"], "https://domplace.pl/api/uploads/listings/41331/b.webp")
        self.assertEqual(a["agency"], "hōmfi")
        self.assertIn("Rok budowy: 2024", a["desc"])
        self.assertTrue(a["url"].endswith("-41331"))

    def test_outside_warsaw_and_hidden_dropped(self):
        self.assertIsNone(zrodla.domplace_ad({**DOMPLACE_X, "location": "PIASECZNO, ul. Puławska"}))
        self.assertIsNone(zrodla.domplace_ad({**DOMPLACE_X, "isHidden": True}))

    def test_listing_finder(self):
        root = {"data": {"search": {"items": [DOMPLACE_X, {**DOMPLACE_X, "id": 2}]}}}
        self.assertEqual(len(zrodla.domplace_listings(root)), 2)


class Mapawynajmu(unittest.TestCase):
    def test_parse(self):
        d = zrodla.mapawynajmu_parse("u", MAPA_HTML)
        self.assertEqual(d["price"], 2600)          # nie 260000 (grosze „00” po cenie)
        self.assertEqual(d["admin"], 700)
        self.assertEqual((d["area"], d["rooms"], d["floor"]), (41.4, 1, 5))
        self.assertEqual(d["district"], "Bielany")
        self.assertEqual(d["free_from"], "2026-12-12")
        self.assertAlmostEqual(d["lat"], 52.2933, places=3)

    def test_photos_only_this_offer(self):
        r = {"source": "mapawynajmu", "id": "mapawynajmu:19414", "url": "u"}
        urls = zdjecia.image_urls(lambda u: MAPA_HTML, r, 10)
        self.assertEqual(len(urls), 1)
        self.assertIn("/19414/", urls[0])


class Lett(unittest.TestCase):
    def test_parse(self):
        d = zrodla.lett_parse("https://www.lett.pl/apartamenty-na-abonament/apartament-2-pokojowy-34-m2-metro-mlociny-24149", LETT_HTML)
        self.assertEqual(d["price"], 3850)       # cena po promocji (ostrożnie)
        self.assertEqual(d["price_now"], 3700)
        self.assertEqual((d["area"], d["rooms"], d["floor"]), (34.04, 2, 6))
        self.assertEqual(d["free_from"], "2027-02-01")
        self.assertTrue(d["fitness"])
        self.assertEqual(d["district"], "Bielany")

    def test_fitness_counts_as_gym_in_building(self):
        txt = "Fitness w budynku dla mieszkańców. Udogodnienia budynku Metro 3 min Winda Fitness"
        self.assertTrue(sz.GYM_BUILDING.search(txt))

    def test_lett_photos(self):
        urls = zdjecia.image_urls(lambda u: LETT_HTML, {"source": "lett", "id": "lett:24149", "url": "u"}, 5)
        self.assertEqual(urls, ["https://hamiltonmay.s3.amazonaws.com/y/yWEZx5JDEbFi6hk55.jpg"])


class Registered(unittest.TestCase):
    def test_sources_and_names(self):
        for s in ("domplace", "mapawynajmu", "lett"):
            self.assertIn(s, zrodla.SOURCES)
            self.assertIn(s, tracker.SOURCE_NAMES)
            self.assertIn(s, tracker.CFG["scraping"]["max_pages"])


class MonthOverride(unittest.TestCase):
    def cfg(self):
        return {"photos": {"budget_usd_month": 7.0, "budget_month_override": {"2026-12": 9.0},
                           "market": {"until_usd_month": 6.3}}}

    def test_december(self):
        c = tracker.apply_month_override(self.cfg(), "2026-12")
        self.assertEqual(c["photos"]["budget_usd_month"], 9.0)
        self.assertEqual(c["photos"]["market"]["until_usd_month"], 8.3)

    def test_january_back(self):
        c = tracker.apply_month_override(self.cfg(), "2027-01")
        self.assertEqual(c["photos"]["budget_usd_month"], 7.0)
        self.assertEqual(c["photos"]["market"]["until_usd_month"], 6.3)


if __name__ == "__main__":
    unittest.main()


class StudioAndDryer(unittest.TestCase):
    """12.12 wieczór: kawalerka tylko z oddzielonym łóżkiem; pralka +100, suszarka +300; 35 m², 2018+, sufit 4000."""
    CRIT = tracker.CFG["criteria"]

    def offer(self, **kw):
        r = {"id": "x:1", "district": "Mokotów", "rooms": 2, "area": 38, "total": 3600, "price": 3000, "floor": 3,
             "no_fee": 1, "deposit": 3000, "year": 2021, "pets": None, "sleep_area": None, "studio_sep": False}
        r.update(kw)
        return r

    def test_dryer_regex(self):
        for t in ("W mieszkaniu pralko-suszarka i zmywarka", "pralka i suszarka bębnowa", "Pralka + suszarka",
                  "suszarka kondensacyjna", "washer-dryer"):
            self.assertTrue(sz.DRYER.search(t), t)
        for t in ("suszarka na pranie na balkonie", "suszarka do włosów w łazience", "pralka, zmywarka, lodówka"):
            self.assertFalse(sz.DRYER.search(t), t)

    def test_studio_regex(self):
        for t in ("Studio z oddzieloną sypialnią", "łóżko za przesuwną ścianką", "wnęka sypialniana", "antresola do spania",
                  "wydzielona strefa do spania"):
            self.assertTrue(sz.STUDIO_SEP.search(t), t)
        self.assertFalse(sz.STUDIO_SEP.search("Przytulna kawalerka z aneksem kuchennym"))

    def test_open_studio_hidden(self):
        self.assertFalse(sz.basic_ok(self.offer(rooms=1, sleep_area="w_salonie"), self.CRIT))
        self.assertTrue(sz.basic_ok(self.offer(rooms=1, sleep_area="w_salonie", studio_sep=True), self.CRIT))
        self.assertTrue(sz.basic_ok(self.offer(rooms=1, sleep_area="nie_wiadomo"), self.CRIT))
        self.assertTrue(sz.basic_ok(self.offer(rooms=1, sleep_area="oddzielone", studio_sep=True), self.CRIT))

    def test_limits(self):
        self.assertFalse(sz.basic_ok(self.offer(area=29), self.CRIT))   # 17.12: próg 30 m², ciasnotę ocenia punktacja
        self.assertTrue(sz.basic_ok(self.offer(area=30), self.CRIT))
        self.assertTrue(sz.basic_ok(self.offer(total=4000), self.CRIT))
        self.assertFalse(sz.basic_ok(self.offer(total=4001), self.CRIT))
        self.assertFalse(sz.basic_ok(self.offer(year=2017), self.CRIT))
        self.assertTrue(sz.basic_ok(self.offer(year=2018), self.CRIT))

    def test_photo_fields(self):
        r = {"rooms": 1}
        res = {"ac": "nie_wiadomo", "bathroom": "prysznic", "interior": "nowoczesne", "brightness": "jasne", "wall_unit": False,
               "desk": "tak_w_salonie", "renders_only": False, "red_flags": [], "sleep_area": "oddzielone",
               "washer": "widoczna", "dryer": "widoczna"}
        zdjecia.apply(r, res, {**sz.DEFAULT_W, **self.CRIT["value"]})
        self.assertEqual((r["washer"], r["dryer"], r["sleep_area"]), (1, 1, "oddzielone"))

    def test_studio_reanalysis_planned(self):
        import sqlite3
        c = sqlite3.connect(":memory:")
        zdjecia.ensure(c)
        old = json.dumps({"interior": "nowoczesne", "building": "nowy_po_2015", "taste": 6})
        for i in ("a:1", "a:2"):
            c.execute("INSERT INTO photo_ai(id, analyzed, result, status, attempts) VALUES(?,?,?,?,?)",
                      (i, "2026-12-10T00:00:00+00:00", old, "ok", 0))
        todo = zdjecia.plan(c, [{"id": "a:1", "rooms": 1, "year": 2021}, {"id": "a:2", "rooms": 2, "year": 2021}],
                            {"rescale_top": 0}, 10)
        self.assertEqual([(r["id"], why) for r, why in todo], [("a:1", zdjecia.STUDIO_REDO)])


class DepositAndDates(unittest.TestCase):
    CRIT = tracker.CFG["criteria"]

    def test_deposit_hard_5000(self):
        r = {"id": "x:1", "district": "Wola", "rooms": 2, "area": 40, "total": 3800, "price": 3200, "floor": 3, "no_fee": 1,
             "year": 2022, "pets": None, "deposit": 5000}
        self.assertTrue(sz.basic_ok(r, self.CRIT))
        r["deposit"] = 6400
        self.assertFalse(sz.basic_ok(r, self.CRIT))
        self.assertIsNone(sz.almost_reasons(r, self.CRIT))

    def test_soft_dates(self):
        v = self.CRIT["value"]
        self.assertEqual((v["avail_now"], v["avail_unknown"], v["avail_dec"]), (-300, -300, -100))


class BalconyAndYearWins(unittest.TestCase):
    CRIT = tracker.CFG["criteria"]

    def test_balcony_is_bonus_not_required(self):
        self.assertNotIn("balcony", self.CRIT["require"])
        W = {**sz.DEFAULT_W, **self.CRIT["value"]}
        base = {"id": "x:1", "district": "Wola", "rooms": 2, "area": 40, "total": 3800, "price": 3200, "floor": 3, "no_fee": 1,
                "year": 2022, "pets": None, "deposit": 4000, "lat": None, "lon": None, "title": ""}
        p = lambda **kw: {t: v for v, t in sz.value_model({**base, **kw}, self.CRIT, W)}
        self.assertEqual(p(balcony=1)["Balkon / taras"], 200)
        self.assertEqual(p(balcony=0)["Brak balkonu"], -200)
        self.assertTrue(sz.basic_ok({**base, "balcony": 0}, self.CRIT))

    def test_year_from_ad_beats_photo_era(self):
        ai = {"interior": "nowoczesne", "building": "lata_2000_2014"}
        self.assertFalse(tracker.ai_old({"year": 2021, "photo_ai": ai}, self.CRIT))
        self.assertTrue(tracker.ai_old({"year": None, "photo_ai": ai}, self.CRIT))
        self.assertTrue(tracker.ai_old({"year": 2021, "photo_ai": {**ai, "interior": "zwykle"}}, self.CRIT))


class PartialFurniture(unittest.TestCase):
    def test_partial_is_neutral(self):
        CRIT = tracker.CFG["criteria"]
        W = {**sz.DEFAULT_W, **CRIT["value"]}
        base = {"id": "x:1", "district": "Wola", "rooms": 2, "area": 40, "total": 3800, "price": 3200, "floor": 3, "no_fee": 1,
                "year": 2022, "pets": None, "deposit": 4000, "lat": None, "lon": None, "title": ""}
        p = lambda **kw: {t: v for v, t in sz.value_model({**base, **kw}, CRIT, W)}
        self.assertEqual(p(furnished=0)["Nieumeblowane – trzeba kupić meble"], -600)
        part = p(furnished=1, furnished_partial=True)
        self.assertNotIn("Umeblowane", part)
        self.assertFalse(any(v < 0 for t, v in part.items() if "umeblowan" in t.lower()))


class ViewAndLift(unittest.TestCase):
    CRIT = tracker.CFG["criteria"]
    W = {**sz.DEFAULT_W, **tracker.CFG["criteria"]["value"]}
    base = {"id": "x:1", "district": "Wola", "rooms": 2, "area": 40, "total": 3800, "price": 3200, "floor": 5, "no_fee": 1,
            "year": 2022, "pets": None, "deposit": 4000, "lat": None, "lon": None, "title": ""}

    def p(self, **kw):
        return {t: v for v, t in sz.value_model({**self.base, **kw}, self.CRIT, self.W)}

    def test_view(self):
        self.assertEqual(self.p(view="wyjatkowy")["Wyjątkowy widok (zdjęcia)"], 300)
        self.assertEqual(self.p(view="slaby")["Słaby widok – okno blisko innego budynku (zdjęcia)"], -150)
        self.assertEqual(self.p(view=None, view_desc=True)["Opis: ładny widok (Wisła / panorama / zieleń)"], 200)
        self.assertNotIn("Opis: ładny widok (Wisła / panorama / zieleń)", self.p(view="zwykly", view_desc=True))
        self.assertTrue(sz.VIEW_DESC.search("Piękny widok na Wisłę i Stadion"))
        self.assertTrue(sz.VIEW_DESC.search("panoramiczny widok z 15. piętra"))
        self.assertFalse(sz.VIEW_DESC.search("okna z widokiem na podwórko"))

    def test_lift(self):
        self.assertEqual(self.p(lift=0)["Brak windy (5. piętro)"], -300)
        self.assertEqual(self.p(lift=0, floor=2)["Brak windy (2. piętro)"], -100)
        self.assertFalse(any("windy" in t for t in self.p(lift=None)))
        self.assertFalse(any("windy" in t for t in self.p(lift=0, floor=1)))


class OutsideWarsaw(unittest.TestCase):
    def test_suburbs(self):
        self.assertTrue(sz.outside_warsaw({"title": "Ząbki ul. Skrajna - 2 pokoje + msc parkingowe"}))
        self.assertTrue(sz.outside_warsaw({"title": "Mieszkanie 2 pok.", "street": "Marki, Piłsudskiego"}))
        self.assertFalse(sz.outside_warsaw({"title": "2 pokoje blisko Ząbek, Targówek"}))
        self.assertFalse(sz.outside_warsaw({"title": "Nowoczesne 2 pokoje Osiedle Urbino ul. Równoległa"}))
        self.assertFalse(sz.outside_warsaw({"title": "Bemowo: 2 pokoje, balkon i winda", "subdistrict": "Chrzanów"}))
        self.assertFalse(sz.outside_warsaw({"title": "Mokotów, ul. Marka Aurelego"}))

    def test_warsaw_names_not_suburbs(self):
        self.assertFalse(sz.outside_warsaw({"title": "Nowoczesne 2 pokoje, Wilanów", "subdistrict": "Błonia Wilanowskie"}))
        self.assertFalse(sz.outside_warsaw({"title": "Grodzisk, Białołęka"}))


class Lokalizacja1712(unittest.TestCase):
    CRIT = tracker.CFG["criteria"]
    W = {**sz.DEFAULT_W, **tracker.CFG["criteria"]["value"]}
    base = {"id": "x:1", "district": "Praga-Północ", "rooms": 2, "area": 40, "total": 3800, "price": 3200, "floor": 3, "no_fee": 1,
            "year": 2022, "pets": None, "deposit": 4000, "lat": None, "lon": None, "title": "", "loc_exact": True}

    def p(self, **kw):
        return {t: v for v, t in sz.value_model({**self.base, **kw}, self.CRIT, self.W)}

    def test_prestige_and_friends(self):
        k = self.p(lat=52.2525, lon=21.0449)          # Markowska – przy Koneserze
        self.assertEqual(k.get("Prestiżowe miejsce: Koneser"), 450)
        self.assertNotIn("Okolice Portu Praskiego", k)
        self.assertFalse(any("centrum" in t or "pracy" in t for t in k))
        far = self.p(lat=52.228, lon=20.88)           # Chrzanów – daleko od znajomych
        self.assertTrue(any(t.startswith("Średnio ok.") and v < 0 for t, v in far.items()))
        near = self.p(lat=52.17, lon=21.02, district="Mokotów")
        self.assertFalse(any(t.startswith("Średnio ok.") for t in near))

    def test_area_and_rooms(self):
        self.assertEqual(self.p(area=40)["40 m² – więcej miejsca"], 300)
        self.assertTrue(sz.basic_ok({**self.base, "rooms": 3, "lat": 52.2, "lon": 21.0, "garage": 1, "ac": 1}, self.CRIT))
