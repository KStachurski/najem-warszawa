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

    def test_total_includes_paid_garage(self):
        """Cena pokazywana i budżet = najem + czynsz + płatny garaż; wycena wartości – bez zmian (na koszcie bez garażu)."""
        base = {"id": "olx:2", "source": "olx", "title": "Mieszkanie", "agency": None, "no_fee": 1, "lat": None, "lon": None,
                "district": "Włochy", "rooms": 2, "area": 45, "price": 3000, "admin": 400, "floor": 2, "private": 1,
                "discount": 0, "suspect": False, "is_new": False, "created": None, "first_seen": "2026-12-01T00:00:00+00:00", "furnished": None}
        r = {**base, "total": 3400, "desc": "Miejsce postojowe płatne dodatkowo 300 PLN."}
        sz.apply(r, None, {}, CRIT)
        self.assertEqual((r["total_base"], r["garage_cost"], r["garage_known"], r["total"]), (3400, 300, True, 3700))
        sz.apply(r, None, {}, CRIT)                       # ponowne wywołanie nie dolicza drugi raz
        self.assertEqual(r["total"], 3700)
        r2 = {**base, "total": 3400, "desc": "Miejsce postojowe za dopłatą."}
        sz.apply(r2, None, {}, CRIT)
        self.assertEqual((r2["garage_cost"], r2["garage_known"], r2["total"]), (250, False, 3650))
        r3 = {**base, "total": 3400, "desc": "Garaż w cenie."}
        sz.apply(r3, None, {}, CRIT)
        self.assertEqual(r3["total"], 3400)


class GarageForPrice(unittest.TestCase):
    def test_w_cenie_kwota(self):
        for t, v in (("Miejsce parkingowe w garażu podziemnym w cenie 250 zł.", 250), ("(opcjonalnie miejsce postojowe w cenie 200zł)", 200),
                     ("Możliwość wynajmu miejsca parkingowego w garażu podziemnym w cenie 200 PLN/miesiąc.", 200)):
            self.assertEqual((sz.garage_paid(t), sz.garage_price(t)), (1, v), t)

    def test_encje_html(self):
        t = sz.clean_text("miejsca&nbsp;parkingowego w garażu podziemnym w cenie&nbsp;200 PLN/miesiąc.&amp;nbsp;")
        self.assertEqual((sz.garage_paid(t), sz.garage_price(t)), (1, 200))
        self.assertNotIn("&nbsp;", t)
        self.assertIsNone(sz.clean_text(None))

    def test_w_cenie_najmu(self):
        for t in ("Miejsce postojowe w garażu podziemnym w cenie najmu.", "garaż w cenie, czynsz 700 zł", "Garaż w cenie 3 500 zł miesięcznie",
                  "Miejsce postojowe w garażu podziemnym – w cenie Kaucja zwrotna – 6 000 zł"):
            self.assertEqual(sz.garage_paid(t), 0, t)

    def test_kaucja_jako_nastepna_pozycja(self):
        t = "Miejsce w garażu podziemnym (zjazd bezpośrednio windą) – 200 zł Kaucja: 3600 zł"
        self.assertEqual((sz.garage_paid(t), sz.garage_price(t)), (1, 200))
        self.assertIsNone(sz.garage_price("Miejsce postojowe: 300 zł kaucji"))

    def test_dodatkowa_oplata(self):
        self.assertEqual(sz.garage_paid("Miejsce postojowe za dodatkową opłatą dostępne na parkingu podziemnym."), 1)
        self.assertEqual(sz.garage_paid("Garaż w cenie. Dodatkowe opłaty: prąd."), 0)


if __name__ == "__main__":
    unittest.main()
