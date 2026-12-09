"""Przegląd 01.12: przeczenia cech, kaucja, daty, „bez prowizji”, czynsz w cenie, model ceny (bez sieci)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import szczegoly as sz  # noqa: E402
import tracker as t  # noqa: E402

CRIT = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))["criteria"]


class Negation(unittest.TestCase):
    def test_cases(self):
        for key, txt, exp in [("lift", "Winda: nie", 0), ("balcony", "Balkon: brak", 0), ("garage", "Miejsce parkingowe: brak", 0),
                              ("balcony", "nie posiada balkonu", 0), ("ac", "nie jest klimatyzowane", 0),
                              ("balcony", "Oferta bez prowizji z balkonem", 1), ("furnished", "Mieszkanie nieumeblowane", 0),
                              ("ac", "przygotowanie pod klimatyzację", None), ("garage", "Bezpłatne miejsca parkingowe na ulicy", None),
                              ("balcony", "Balkon: tak", 1), ("lift", "winda w budynku", 1)]:
            self.assertEqual(sz.text_flag(key, txt), exp, txt)


class Money(unittest.TestCase):
    def test_deposit(self):
        for txt, exp in [("Kaucja: 5000,00 zł", 5000), ("kaucja 3500,- zł", 3500), ("Kaucja w kwocie 3000 zł", 3000),
                         ("Kaucja 2 x czynsz, tj. 7000 zł", 7000), ("kaucja 4 000 zł", 4000)]:
            self.assertEqual(sz.text_extras(txt)["deposit"], exp, txt)

    def test_garage_not_from_rent(self):
        self.assertIsNone(sz.garage_price("Cena najmu 3 500 zł + miejsce postojowe płatne dodatkowo"))
        self.assertIsNone(sz.garage_price("Czynsz administracyjny 650 zł. Garaż płatny dodatkowo."))
        self.assertEqual(sz.garage_price("Miejsce postojowe: 1 200 zł kaucji, 250 zł/mies."), 250)
        self.assertEqual(sz.garage_paid("Czynsz 3000 zł + 600 zł opłaty. Miejsce postojowe w cenie."), 0)

    def test_no_fee_and_admin_included(self):
        self.assertFalse(t.NO_FEE.search("można BEZPOŚREDNIO w 15 minut dotrzeć do centrum"))
        self.assertFalse(t.NO_FEE.search("prowadzi bezpośrednio do części kuchennej"))
        self.assertTrue(t.NO_FEE.search("BEZPOŚREDNIO!!! Kawalerka"))
        self.assertTrue(t.ADMIN_INCLUDED.search("CZYNSZ WLICZONY W CENĘ"))
        self.assertFalse(t.ADMIN_INCLUDED.search("czynsz administracyjny 600 zł"))
        self.assertTrue(t.ADMIN_INCLUDED.search("Lake Park | 33 m² | 3 000 zł z czynszem"))
        self.assertTrue(t.ADMIN_INCLUDED.search("3500 zł razem z czynszem administracyjnym"))
        self.assertFalse(t.ADMIN_INCLUDED.search("3000 zł + czynsz 600 zł"))
        self.assertFalse(t.ADMIN_INCLUDED.search("3000 zł z czynszem 600 zł"))
        self.assertFalse(t.ADMIN_INCLUDED.search("mieszkanie z czynszem w wysokości 500 zł"))


class Dates(unittest.TestCase):
    def test_explicit_date_beats_od_reki(self):
        self.assertEqual(sz.text_free_from("Dostępne od 1 lutego 2027. Klucze od ręki po podpisaniu umowy."), "2027-02-01")
        self.assertEqual(sz.text_free_from("od 1 stycznia 2028"), "2028-01-01")
        self.assertTrue(sz.text_free_from("od 30 stycznia").endswith("-01-30"))
        self.assertEqual(sz.text_free_from("od 2027-02-01"), "2027-02-01")


class PriceWeight(unittest.TestCase):
    def test_cheaper_is_not_much_better(self):
        W = {**sz.DEFAULT_W, **CRIT["value"]}
        base = {"id": "x:1", "district": "Mokotów", "rooms": 1, "area": 32, "price": 2500, "floor": 2, "no_fee": 1,
                "year": 2022, "garage": 1, "balcony": 1, "suspect": False, "discount": 0, "agency": None, "title": "", "desc": ""}
        a, b = dict(base, total=3000), dict(base, total=3400)
        sz.apply_value(a, CRIT, W); sz.apply_value(b, CRIT, W)
        self.assertAlmostEqual(a["surplus"] - b["surplus"], 400 * W["price_weight_under_budget"], delta=20)
        c = dict(base, total=3700); sz.apply_value(c, CRIT, W)
        self.assertAlmostEqual(b["surplus"] - c["surplus"], 100 * W["price_weight_under_budget"] + 200, delta=20)


if __name__ == "__main__":
    unittest.main()
