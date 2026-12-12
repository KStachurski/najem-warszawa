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
