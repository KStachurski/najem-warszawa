import unittest
import szczegoly as sz
import tracker


class GarazOpcja(unittest.TestCase):
    def test_kwota_z_opcja(self):
        self.assertEqual(sz.garage_paid("Najem: 3000 zł Czynsz: 800 zł Garaż: 250 zł (opcja do ustalenia) Prąd: wg zużycia"), 1)

    def test_opcjonalnie(self):
        self.assertEqual(sz.garage_paid("Prąd według zużycia\nOpcjonalnie miejsce postojowe w garażu: 200 zł"), 1)

    def test_dodatkowy_najem(self):
        self.assertEqual(sz.garage_paid("W budynku są oferty dodatkowego najmu miejsca parkingowego w garażu podziemnym."), 1)

    def test_najblizsza_kwota(self):
        self.assertEqual(sz.garage_price("Cena wynajmu 2600 zł plus Czynsz 700 zł +200zl garaz plus energia"), 200)

    def test_tysiace_z_kropka(self):
        self.assertIsNone(sz.garage_price("Cena najmu wraz z garażem - 2.400 zł. Koszty administracyjne - ok 850 zł"))

    def test_w_cenie(self):
        self.assertEqual(sz.garage_paid("Miejsce postojowe w garażu w cenie najmu."), 0)


class CzynszZOpisu(unittest.TestCase):
    def test_plus_przed(self):
        self.assertEqual(tracker.admin_from_text("Czynsz najmu: 2 999 zł  + 860 czynsz administracyjny", 2999), 860)

    def test_zaliczki_media(self):
        self.assertEqual(tracker.admin_from_text("Czynsz najmu: 3 250 zł/miesiąc. Zaliczki na media: 450 zł/miesiąc", 3250), 450)

    def test_kaucja_nie(self):
        self.assertIsNone(tracker.admin_from_text("Kaucja: 3 900 zł.", 3250))


if __name__ == "__main__":
    unittest.main()


class PonadBudzet(unittest.TestCase):
    """Oferta 3500–3800 z małą nadwyżką nie może znikać ze strony – ma trafić do „Tuż obok” (np. Bokserska 73)."""
    C = {"stretch_min_surplus": 700}

    def r(self, **kw):
        base = {"total": 3750.0, "surplus": 200.0, "basic_ok": True, "match": True, "near": False,
                "almost": False, "almost_why": None, "missing": []}
        return {**base, **kw}

    def test_trafia_do_tuz_obok(self):
        import tracker
        r = self.r()
        tracker.demote_stretch(r, 250, self.C)
        self.assertFalse(r["match"] or r["near"] or r["basic_ok"])
        self.assertTrue(r["almost"])
        self.assertEqual(r["almost_why"], ["3750 zł – 250 zł ponad budżet"])

    def test_dwa_problemy_ukryta(self):
        import tracker
        r = self.r(match=False, near=True, missing=["garaż"])
        tracker.demote_stretch(r, 250, self.C)
        self.assertFalse(r["almost"] or r["near"])

    def test_duza_nadwyzka_zostaje(self):
        import tracker
        r = self.r(surplus=900.0)
        tracker.demote_stretch(r, 250, self.C)
        self.assertTrue(r["match"])
