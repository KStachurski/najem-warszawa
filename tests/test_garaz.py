"""Garaż płatny osobno: kwota z opisu zamiast założonych 250 zł (bez sieci)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import szczegoly as sz  # noqa: E402

CRIT = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))["criteria"]


class GaragePrice(unittest.TestCase):
    def test_amount_from_description(self):
        # osiedle Reve (OLX): „Miejsce postojowe płatne dodatkowo 300 PLN razem z opłatą do administracji.”
        t = "Miejsce postojowe płatne dodatkowo 300 PLN razem z opłatą do administracji."
        self.assertEqual((sz.garage_paid(t), sz.garage_price(t)), (1, 300))
        self.assertEqual(sz.garage_price("Garaż płatny dodatkowo 150,00 zł"), 150)

    def test_monthly_fee_means_paid(self):
        self.assertEqual(sz.garage_paid("Miejsce w garażu podziemnym 200zł miesięcznie"), 1)
        self.assertEqual(sz.garage_paid("garaż w cenie 3500 zł miesięcznie"), 0)

    def test_other_sentence_not_taken(self):
        t = "miejsce postojowe za dopłatą. Czynsz administracyjny 600 zł/mies."
        self.assertEqual((sz.garage_paid(t), sz.garage_price(t)), (1, None))
        self.assertEqual(sz.garage_paid("miejsce parkingowe. Opłaty 700 zł/mies."), 0)

    def test_value_part_uses_real_amount(self):
        W = {**sz.DEFAULT_W, **CRIT["value"]}
        r = {"id": "olx:1", "district": "Włochy", "rooms": 1, "area": 32, "total": 3200, "price": 2500, "floor": 2,
             "no_fee": 1, "year": 2024, "garage_paid": 1, "garage_price": 300}
        parts = {t: v for v, t in sz.value_model(r, CRIT, W)}
        self.assertEqual(parts["Garaż płatny osobno – 300 zł/mies. (z ogłoszenia)"], -300)
        r["garage_price"] = None
        parts = {t: v for v, t in sz.value_model(r, CRIT, W)}
        self.assertEqual(parts["Garaż płatny osobno (kwoty brak w ogłoszeniu – przyjmuję ok. 250 zł)"], -250)


if __name__ == "__main__":
    unittest.main()
