"""Testy poprawek z 30.11: zdjęte ogłoszenia, kwota łączna, duplikaty po ulicy, dzielnice, pinezki (bez sieci).
Uruchom: python -m unittest discover -s tests"""
import sqlite3
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker as t  # noqa: E402
import szczegoly as sz  # noqa: E402
import zrodla  # noqa: E402


class Gone(unittest.TestCase):
    def test_morizon_message(self):
        self.assertTrue(zrodla.is_gone('<div><svg></svg> To ogłoszenie nie jest już dostępne. Na szczęście mamy coś podobnego.</div>'))

    def test_ui_translations_in_scripts_ignored(self):
        # OLX/Otodom trzymają teksty interfejsu („ogłoszenie nieaktualne”) w skryptach – to nie znaczy, że oferta zdjęta
        self.assertFalse(zrodla.is_gone('<script>{"msg":"Ogłoszenie nieaktualne"}</script><p>Mieszkanie jest już dostępne</p>'))

    def test_live_offer(self):
        self.assertFalse(zrodla.is_gone("<p>czy mieszkanie jest już dostępne do wynajęcia?</p>"))

    def test_gone_hidden_from_analysis(self):
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE listings(id TEXT PRIMARY KEY, active INT)")
        c.execute("INSERT INTO listings VALUES('morizon:1', 1)")
        sz.mark_gone(c, "morizon:1")
        self.assertEqual(sz.gone_ids(c), {"morizon:1"})
        self.assertEqual(c.execute("SELECT active FROM listings").fetchone()[0], 0)
        sz.mark_gone(c, "morizon:1", 0)   # ponownie działa
        self.assertEqual(sz.gone_ids(c), set())


class Total(unittest.TestCase):
    def test_monthly_word_between(self):
        self.assertEqual(t.total_from_text("Łączny miesięczny koszt: 4 450 zł.", 3700), 4450)
        self.assertEqual(t.total_from_text("Całkowity miesięczny koszt 3 200 zł", 2600), 3200)

    def test_old_forms_still_work(self):
        self.assertEqual(t.total_from_text("łączny koszt 2 584 zł + prąd", 2000), 2584)


class Streets(unittest.TestCase):
    def test_street_from_title(self):
        self.assertEqual(t.street_from_title("1-pok 33m² | Metro Racławicka | ul. Wiktorska | Mokotów"), "Wiktorska")
        self.assertIsNone(t.street_from_title("Mieszkanie 2 pokoje Mokotów"))

    def test_goclawek_is_wawer(self):
        self.assertEqual(zrodla.district_from("Gocławek", loose=True), "Wawer")
        self.assertEqual(zrodla.district_from("Gocław", loose=True), "Praga-Południe")


class Groups(unittest.TestCase):
    def test_unknown_year_counts_as_year_group(self):
        self.assertEqual(sz.part_group("Ogłoszenie nie podaje roku budowy"), "rok_budowy")
        self.assertEqual(sz.part_group("Budynek z 2019 r."), "rok_budowy")


class PinCheck(unittest.TestCase):
    def grid(self, district, lat0, lon0, n=60):
        rows, det = [], {}
        for i in range(n):
            rid = f"x:{district}{i}"
            rows.append({"id": rid, "district": district, "street": None, "title": ""})
            det[rid] = {"lat": lat0 + (i % 8) * 0.001, "lon": lon0 + (i // 8) * 0.001, "exact": 1}
        return rows, det

    def test_wrong_pin_becomes_approximate(self):
        rows, det = self.grid("Bemowo", 52.24, 20.91)
        rows.append({"id": "otodom:rem", "district": "Targówek", "street": "ul. Rembielińska", "title": ""})
        det["otodom:rem"] = {"lat": 52.2415, "lon": 20.912, "exact": 1}
        t.pin_check(rows, det)
        self.assertEqual(det["otodom:rem"]["exact"], 0)
        self.assertEqual(rows[-1]["district"], "Targówek")

    def test_unknown_street_left_alone(self):
        rows, det = self.grid("Bemowo", 52.24, 20.91)
        rows.append({"id": "otodom:y", "district": "Wola", "street": None, "title": ""})
        det["otodom:y"] = {"lat": 52.2415, "lon": 20.912, "exact": 1}
        t.pin_check(rows, det)
        self.assertEqual(det["otodom:y"]["exact"], 1)
        self.assertEqual(rows[-1]["district"], "Wola")


if __name__ == "__main__":
    unittest.main()
