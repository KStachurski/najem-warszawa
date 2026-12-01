"""Testy roku budowy z 01.12: daty dostępności/remontu to nie rok budowy; uzupełnianie roku z kopii, budynku, opisu
i zdjęć; ukrywanie ofert bez roku (bez sieci). Uruchom: python -m unittest discover -s tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import szczegoly as sz  # noqa: E402

CRIT = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))["criteria"]


class TextYear(unittest.TestCase):
    def test_dates_are_not_build_years(self):
        for t in ["Mieszkanie dostępne od 1 grudnia 2026 roku.", "Do wynajęcia od 1 stycznia 2027 r. komfortowa",
                  "po generalnym remoncie z 2025 r.", "po odświeżeniu przeprowadzonym w 2026 roku",
                  "Wolne od 01.12.2026r.", "sprzęty kupione w 2020 roku"]:
            self.assertIsNone(sz.text_year(t), t)

    def test_build_years(self):
        cases = {"w 4-piętrowym budynku z 2022 roku": 2022, "budynku z 2022r. Miejsce": 2022, "bloku z 2019 roku": 2019,
                 "Nowe fajne osiedle z ochroną z 2015 r": 2015, "apartamentowcu oddanym w 2020 r": 2020,
                 "osiedlu wybudowanym w 2008 roku": 2008, "Rok budowy: 1975": 1975, "kamienica z 1910 r.": 1910}
        for t, y in cases.items():
            self.assertEqual(sz.text_year(t), y, t)

    def test_clean_stored_year(self):
        # rok zapisany starym wzorcem z daty dostępności – znika; rok z pola portalu (nie ma go w opisie) – zostaje
        self.assertIsNone(sz.clean_year(2027, "Kawalerka Stegny. Do wynajęcia od 1 stycznia 2027 r."))
        self.assertEqual(sz.clean_year(2019, "Ładne mieszkanie, dostępne od zaraz"), 2019)
        self.assertEqual(sz.clean_year(2026, "dostępne od 1 grudnia 2026 r., w nowym budynku z 2026 roku"), 2026)

    def test_era_from_text(self):
        self.assertEqual(sz.era_from_text("blok z wielkiej płyty")[0], 1975)
        self.assertEqual(sz.era_from_text("mieszkanie w odnowionej kamienicy")[0], 1930)
        self.assertEqual(sz.era_from_text("pierwszy najem, nowe osiedle"), (None, "nowe"))
        # Muranów: porównanie z „nowymi inwestycjami” to nie dowód, że budynek jest nowy
        self.assertIsNone(sz.era_from_text("Budynek ma coś, czego nie znajdziesz w wielu nowych inwestycjach."))


class Resolve(unittest.TestCase):
    def det(self, **kw):
        d = {"year": None, "desc": "", "exact": 1, "lat": 52.2, "lon": 21.0}
        d.update(kw)
        return d

    def test_from_duplicate(self):
        details = {"a": self.det(lat=None), "b": self.det(year=1978, lat=None)}
        uniq = [{"id": "a", "title": "", "dupes": [{"id": "b"}]}]
        sz.resolve_years(uniq, details)
        self.assertEqual((details["a"]["year"], details["a"]["year_src"]), (1978, "kopia ogłoszenia na innym portalu"))

    def test_from_same_building(self):
        details = {"a": self.det(), "n1": self.det(year=1976, lat=52.20005), "n2": self.det(year=1976, lon=21.0002),
                   "far": self.det(year=2022, lat=52.21)}
        uniq = [{"id": "a", "title": ""}]
        sz.resolve_years(uniq, details)
        self.assertEqual(details["a"]["year"], 1976)

    def test_neighbours_disagree_left_unknown(self):
        details = {"a": self.det(), "n1": self.det(year=1976, lat=52.20005), "n2": self.det(year=2021, lon=21.0002)}
        sz.resolve_years([{"id": "a", "title": ""}], details)
        self.assertIsNone(details["a"]["year"])

    def test_stale_date_year_cleaned(self):
        details = {"a": self.det(year=2027, desc="Do wynajęcia od 1 stycznia 2027 r.", lat=None)}
        sz.resolve_years([{"id": "a", "title": "Kawalerka Stegny"}], details)
        self.assertIsNone(details["a"]["year"])

    def test_portal_field_year_kept(self):
        # Livero: pole „Rok budowy 2027” w formularzu Otodom, a w opisie „dostępne od stycznia 2027 r.”
        details = {"a": self.det(year=2027, year_from="pole", desc="Dostępne od 1 stycznia 2027 r.", lat=None)}
        sz.resolve_years([{"id": "a", "title": "Studio | Livero"}], details)
        self.assertEqual(details["a"]["year"], 2027)


class Hide(unittest.TestCase):
    def offer(self, **kw):
        r = {"id": "x:1", "district": "Mokotów", "rooms": 2, "area": 38, "total": 3400, "price": 3000, "floor": 3,
             "no_fee": 1, "deposit": 3000, "year": None}
        r.update(kw)
        return r

    def test_unknown_year_waits_for_photos(self):
        self.assertTrue(sz.basic_ok(self.offer(), CRIT))                               # zdjęcia jeszcze nieocenione
        r = self.offer(photo_ai={"building": "nie_wiadomo"})
        self.assertFalse(sz.basic_ok(r, CRIT))                                         # ocenione, brak dowodu nowości
        r = self.offer(photo_ai={"building": "nowy_po_2015"})
        sz.apply_photo_era(r)
        self.assertTrue(sz.basic_ok(r, CRIT))
        r = self.offer(photo_ai={"building": "blok_prl"})
        sz.apply_photo_era(r)
        self.assertEqual(r["year"], 1975)
        self.assertFalse(sz.basic_ok(r, CRIT))
        self.assertTrue(sz.basic_ok(self.offer(year_src="opis: nowy budynek", photo_ai={"building": "nie_wiadomo"}), CRIT))

    def test_doubtful_year(self):
        r = self.offer(year=2024, year_src="ogłoszenie", photo_ai={"building": "blok_prl"})
        sz.apply_photo_era(r)
        W = {**sz.DEFAULT_W, **CRIT["value"]}
        p = {t: v for v, t in sz.value_model(r, CRIT, W)}
        self.assertIn("Rok budowy 2024 wątpliwy – na zdjęciach wygląda na blok z PRL, sprawdź", p)
        self.assertEqual(sz.part_group("Rok budowy 2024 wątpliwy – na zdjęciach wygląda na blok z PRL, sprawdź"), "rok_budowy")


if __name__ == "__main__":
    unittest.main()
