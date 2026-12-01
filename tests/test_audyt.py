"""Poprawki z przeglądu 01.12: daty dostępności (przeskok roku, „od marketu”), stare ogłoszenia (bez sieci)."""
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import szczegoly as sz  # noqa: E402


class FreeFrom(unittest.TestCase):
    def test_rollover_fixed_for_stored_dates(self):
        # adresowo: „od listopada” odczytane 1 grudnia jako listopad 2027
        self.assertEqual(sz.fix_free_from("2027-11-01", date(2026, 12, 1)), "2026-11-01")
        self.assertEqual(sz.fix_free_from("2027-01-15", date(2026, 12, 1)), "2027-01-15")   # styczeń – prawdziwa przyszłość
        self.assertIsNone(sz.fix_free_from(None))

    def test_month_words_only(self):
        self.assertIsNone(sz.text_free_from("5 minut od marketu"))
        self.assertIsNone(sz.text_free_from("idealne od majowych weekendów"))
        self.assertIsNotNone(sz.text_free_from("najem od stycznia"))
        self.assertIsNotNone(sz.text_free_from("dostępne od 1 marca"))


class Stale(unittest.TestCase):
    def test_old_ad_with_past_date(self):
        r = {"created": "2025-05-06T20:50:41+00:00", "free_from": "2025-10-31"}
        self.assertIn("05.2025", sz.stale_ad(r, date(2026, 12, 1)))

    def test_old_ad_with_future_date_ok(self):
        self.assertIsNone(sz.stale_ad({"created": "2025-01-24", "free_from": "2027-01-15"}, date(2026, 12, 1)))
        self.assertIsNone(sz.stale_ad({"created": "2026-11-20", "free_from": "2026-09-01"}, date(2026, 12, 1)))
        self.assertIsNone(sz.stale_ad({"created": None, "free_from": "2025-01-01"}, date(2026, 12, 1)))


if __name__ == "__main__":
    unittest.main()
