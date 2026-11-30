"""Testy rankingu: „dlaczego warto” (highlights), ryzyko oszustwa i ochrona kalibracji modelu wartości.

Uruchom:  python3 -m unittest discover -s tests -v
"""
import json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import szczegoly as sz

CRIT = {  # kopia istotnych pól z config.json → criteria (test nie zależy od zmian w configu)
    "max_total_pln": 3500, "min_area_m2": 30, "rooms": [1, 2], "min_floor": 1,
    "require": ["garage", "ac", "balcony"], "confirm_later": ["ac"], "stretch_total_pln": 3800,
    "move_in": {"soft_from": "2026-12-20", "from": "2027-01-01", "to": "2027-02-28"},
    "max_deposit_pln": 4500, "excluded_districts": ["Białołęka", "Wawer", "Wesoła", "Rembertów", "Targówek"],
    "value": {},
}
W = {**sz.DEFAULT_W, **CRIT["value"]}


def offer(**kw):
    base = dict(id="t:1", source="otodom", title="Mieszkanie 2 pokoje", desc="", agency="Biuro X", price=3000.0, total=3400.0,
                area=42.0, rooms=2, floor=3, floors_total=3, district="Mokotów", lat=52.19, lon=21.02, loc_exact=True,
                no_fee=False, suspect=False, discount=8.0, is_new=False, year=2019, building_type="apartamentowiec",
                closed=1, institutional=None, modern=1, bright=1, dark=0, wallunit=0, furnished=1, dishwasher=1, washer=1,
                shower=1, bath=0, zabka_m=210, gym_m=700, shop_m=450, shop_name="Lidl", noise_m=40, garage=1, garage_paid=1,
                ac=None, balcony=1, free_from="2027-01-15", storage=1, photo_ai=None, missing=[], over_budget=False,
                admin_est=None, photo=None, price_drop=0)
    base.update(kw)
    return base


def run(**kw):
    r = offer(**kw)
    sz.apply_value(r, CRIT, W)
    return r


# Wynik modelu wartości sprzed zmian (commit 245a7ea): worth + (zł, grupa kalibracji) każdego składnika.
# Jeśli ten test się sypie, zmieniła się wycena – a to unieważnia ręczną kalibrację na 13 parach z wywiadu.
GOLDEN = json.loads("""{
"t:1": {"worth": 4870, "parts": [[600, "pokoje"], [405, "rok_budowy"], [-275, "lokalizacja"], [250, "wnetrze"], [-250, "prowizja"], [-250, "garaz_koszt"], [200, "umeblowanie"], [180, "metraz"], [-150, "klima"], [120, "typ_budynku"], [100, "typ_budynku"], [-100, "halas"], [100, "wnetrze"], [100, "wyposazenie"], [80, "pietro"], [80, "wyposazenie"], [60, "wyposazenie"], [60, "okolica"], [30, "okolica"], [30, "okolica"], [1, "termin"]]},
"t:2": {"worth": 360, "parts": [[-900, "termin"], [-442, "lokalizacja"], [-350, "lokalizacja"], [-300, "wnetrze"], [-300, "umeblowanie"], [-250, "wnetrze"], [-250, "klima"], [-150, "typ_budynku"], [-120, "pietro"], [-100, "rok_budowy"], [-100, "wyposazenie"], [80, "wyposazenie"], [60, "wyposazenie"], [-50, "halas"], [30, "okolica"]]},
"t:3": {"worth": 3680, "parts": [[-900, "termin"], [600, "pokoje"], [-300, "rok_budowy"], [300, "wnetrze"], [-275, "lokalizacja"], [-250, "garaz_koszt"], [200, "umeblowanie"], [180, "metraz"], [120, "typ_budynku"], [100, "typ_budynku"], [100, "instytucjonalny"], [-100, "halas"], [100, "wyposazenie"], [80, "wyposazenie"], [60, "wyposazenie"], [60, "okolica"], [40, "pietro"], [30, "okolica"], [30, "okolica"]]},
"t:4": {"worth": 4040, "parts": [[600, "pokoje"], [-275, "lokalizacja"], [250, "wnetrze"], [-250, "prowizja"], [-250, "garaz_koszt"], [-250, "termin"], [200, "umeblowanie"], [180, "metraz"], [-150, "klima"], [100, "typ_budynku"], [-100, "halas"], [100, "wnetrze"], [100, "wyposazenie"], [80, "pietro"], [80, "wyposazenie"], [60, "wyposazenie"], [60, "okolica"], [-50, "rok_budowy"], [30, "okolica"], [30, "okolica"]]},
"t:5": {"worth": 2470, "parts": [[-2000, "oszustwo"], [600, "pokoje"], [405, "rok_budowy"], [-400, "termin"], [-275, "lokalizacja"], [250, "wnetrze"], [-250, "prowizja"], [-250, "garaz_koszt"], [200, "umeblowanie"], [180, "metraz"], [-150, "klima"], [120, "typ_budynku"], [100, "typ_budynku"], [-100, "halas"], [100, "wnetrze"], [100, "wyposazenie"], [80, "pietro"], [80, "wyposazenie"], [60, "wyposazenie"], [60, "okolica"], [30, "okolica"], [30, "okolica"]]},
"t:6": {"worth": 4070, "parts": [[-800, "oszustwo"], [600, "pokoje"], [405, "rok_budowy"], [-275, "lokalizacja"], [250, "wnetrze"], [-250, "prowizja"], [-250, "garaz_koszt"], [200, "umeblowanie"], [180, "metraz"], [-150, "klima"], [120, "typ_budynku"], [100, "typ_budynku"], [-100, "halas"], [100, "wnetrze"], [100, "wyposazenie"], [80, "pietro"], [80, "wyposazenie"], [60, "wyposazenie"], [60, "okolica"], [30, "okolica"], [30, "okolica"], [1, "termin"]]}
}""")

GOLDEN_OFFERS = {
    "t:1": {},
    "t:2": dict(agency=None, no_fee=True, year=2005, building_type="kamienica", closed=0, rooms=1, area=29.0, floor=1,
                district="Praga-Południe", lat=52.24, lon=21.10, noise_m=80, modern=0, bright=0, dark=1, wallunit=1,
                furnished=0, shower=0, bath=1, free_from=None, photo_ai={"ac": "brak_na_zdjeciach"}, garage_paid=0,
                zabka_m=500, gym_m=1200, shop_m=900),
    "t:3": dict(institutional="Resi4Rent", no_fee=True, year=1995, floor=8, floors_total=12, free_from="2026-12-01", ac=1,
                photo_quality=300, photo_quality_txt="Zdjęcia: wnętrze dobre, jasne"),
    "t:4": dict(free_from="2026-12-25", year=None, building_type=None),
    "t:5": dict(free_from="2027-04-01", scam_batch=7, suspect=True),
    "t:6": dict(free_from="2027-01-05", scam_batch=4),
}


class CalibrationGuard(unittest.TestCase):
    def test_value_unchanged(self):
        for oid, kw in GOLDEN_OFFERS.items():
            with self.subTest(oid):
                r = run(id=oid, **kw)
                self.assertEqual(r["worth"], GOLDEN[oid]["worth"])
                self.assertEqual([[v, sz.part_group(t)] for v, t in r["parts"]], GOLDEN[oid]["parts"])

    def test_default_weights_untouched(self):
        self.assertEqual(sz.DEFAULT_W["baseline"], 3500)
        self.assertEqual(sz.DEFAULT_W["avail_now"], -900)
        self.assertEqual(sz.DEFAULT_W["two_rooms"], 600)

    def test_risk_does_not_change_value(self):
        a = run()
        b = run(desc="Jestem za granicą, klucze wyślę kurierem po wpłacie zaliczki przed obejrzeniem.")
        self.assertEqual(a["worth"], b["worth"])
        self.assertEqual(a["parts"], b["parts"])


class Highlights(unittest.TestCase):
    def test_max_three_short(self):
        for kw in GOLDEN_OFFERS.values():
            h = run(**kw)["highlights"]
            self.assertLessEqual(len(h), 3)
            for x in h:
                self.assertLessEqual(len(x), 40, x)
                self.assertTrue(x)

    def test_biggest_parts_first(self):
        h = run()["highlights"]
        self.assertEqual(h[0], "2 pokoje, 42 m²")          # 600 + 180 zł
        self.assertEqual(h[1], "Nowy budynek (2019)")       # 405 zł
        self.assertEqual(h[2], "Jasne, nowoczesne wnętrze")  # 250 + 100 zł

    def test_facts(self):
        r = run(rooms=1, area=30.0, year=2011, building_type=None, closed=0, modern=0, bright=0, furnished=None,
                dishwasher=0, washer=0, shower=0, agency=None, no_fee=True, price=3600.0, garage_paid=0, ac=1,
                discount=20.0, total=3500.0, zabka_m=None, gym_m=None, shop_m=None, floor=3, floors_total=10)
        h = r["highlights"]
        self.assertIn("O 20% taniej niż podobne w okolicy", h)  # 700 zł
        self.assertIn("Bez prowizji", h)                        # 300 zł
        self.assertIn("Wolne od 15.01.2027 – w Twoim terminie", h)  # 300 zł

    def test_garage_and_zabka(self):
        r = run(rooms=1, area=30.0, year=None, building_type=None, closed=0, modern=0, bright=0, furnished=None,
                dishwasher=0, washer=0, shower=0, garage_paid=0, free_from="2026-12-01", zabka_m=240, gym_m=None,
                shop_m=None, floor=3, floors_total=10)
        self.assertEqual(r["highlights"], ["Garaż w cenie", "Żabka 3 min pieszo"])

    def test_no_discount_highlight_when_suspect(self):
        h = run(discount=50.0, suspect=True)["highlights"]
        self.assertFalse(any("taniej" in x for x in h))


class Risk(unittest.TestCase):
    def level(self, **kw):
        return run(**kw)["risk"]

    def test_plain_offer_low(self):
        self.assertEqual(self.level(), {"level": "low", "reasons": []})

    def test_utility_advances_are_not_prepayment(self):
        r = self.level(agency=None, desc="Czynsz administracyjny 650 zł zawiera zaliczki na wodę i ogrzewanie. "
                                         "Kaucja zwrotna 3000 zł płatna przy podpisaniu umowy, przed przekazaniem kluczy.")
        self.assertEqual(r["level"], "low", r)

    def test_prepayment_before_viewing(self):
        r = self.level(agency=None, desc="W celu rezerwacji proszę o przelew zaliczki 1000 zł przed obejrzeniem mieszkania.")
        self.assertEqual(r["level"], "mid")
        self.assertIn("Prośba o wpłatę przed obejrzeniem mieszkania", r["reasons"])

    def test_classic_scam_high(self):
        r = run(agency=None, discount=35.0, desc="Hello, I am currently abroad. Jestem obecnie za granicą, klucze wyślę "
                                                 "kurierem po wpłacie kaucji. Kontakt tylko przez WhatsApp +49 160 935 78208.")
        self.assertEqual(r["risk"]["level"], "high")
        self.assertTrue(any(c.startswith("Możliwe oszustwo (wysokie ryzyko)") for c in r["cons"]))
        self.assertIn("Zagraniczny numer telefonu w ogłoszeniu", r["risk"]["reasons"])

    def test_suspect_and_batch(self):
        self.assertEqual(self.level(suspect=True, discount=50.0)["level"], "mid")
        self.assertEqual(self.level(scam_batch=4)["level"], "mid")
        self.assertEqual(self.level(scam_batch=7, suspect=True, discount=50.0)["level"], "high")
        self.assertEqual(self.level(discount=33.0)["level"], "low")  # samo „tanio” to za mało

    def test_institutional_always_low(self):
        r = self.level(institutional="Resi4Rent", suspect=True, discount=50.0, scam_batch=7,
                       desc="Przelew zaliczki przed obejrzeniem.")
        self.assertEqual(r, {"level": "low", "reasons": []})

    def test_agency_contact_and_abroad_ignored(self):
        r = self.level(agency="Biuro X", desc="Właściciel mieszka za granicą. Kontakt wyłącznie mailowo.")
        self.assertEqual(r["level"], "low")
        r = self.level(agency=None, desc="Właściciel mieszka w Niemczech, jestem za granicą. Kontakt wyłącznie przez e-mail.")
        self.assertEqual(r["level"], "mid")

    def test_prices_are_not_phones(self):
        self.assertEqual(sz.text_risk("Cena 3 000 499 zł, kaucja 4 000 zł, +48 600 100 200, +200 zł za garaż"), [])
        self.assertEqual(sz.text_risk("tel. 0044 7700 900 123"), ["phone"])

    def test_renders_only(self):
        r = self.level(agency=None, photo_ai={"renders_only": True}, discount=31.0)
        self.assertEqual(r["level"], "mid")

    def test_foreign_template(self):
        en = ("Beautiful apartment for rent in the center. The flat is with balcony and you will love it. Please send the "
              "deposit and the first rent, and the apartment is yours. The rent is low for you because I am honest and the "
              "deposit is refundable. Write to me and I will send you the contract for the apartment and the keys. ") * 2
        self.assertIn("foreign", sz.text_risk(en))
        self.assertNotIn("foreign", sz.text_risk("Piękne mieszkanie, świetna lokalizacja. " * 20))

    def test_commuting_owner_is_not_abroad(self):
        self.assertEqual(sz.text_risk("Ponieważ nie mieszkam w Warszawie i dojeżdżam, prezentacja w weekendy."), [])
        self.assertEqual(sz.text_risk("Obecnie nie mieszkam w Polsce."), ["abroad"])

    def test_risk_batch_duplicate_photo(self):
        a = run(id="a", agency=None, photo="https://x/1.jpg", price=2500.0, area=40.0)
        b = run(id="b", agency=None, photo="https://x/1.jpg", price=3200.0, area=55.0)
        c = run(id="c", agency=None, photo="https://x/2.jpg")
        sz.risk_batch([a, b, c])
        self.assertEqual(a["risk"]["level"], "mid")
        self.assertIn("To samo zdjęcie w 2 ogłoszeniach z inną ceną / metrażem", a["risk"]["reasons"])
        self.assertEqual(c["risk"]["level"], "low")
        self.assertTrue(a["cons"][0].startswith("Możliwe oszustwo"))
        sz.risk_batch([a, b, c])  # ponowne wywołanie nie dubluje minusów
        self.assertEqual(sum(x.startswith("Możliwe oszustwo") for x in a["cons"]), 1)

    def test_same_photo_same_offer_is_weak(self):
        a = run(id="a", agency=None, photo="https://x/1.jpg")
        b = run(id="b", agency=None, photo="https://x/1.jpg")
        sz.risk_batch([a, b])
        self.assertEqual(a["risk"]["level"], "low")


class Texts(unittest.TestCase):
    def test_plural(self):
        self.assertEqual([sz.plural(n, "a", "b", "c") for n in (1, 2, 4, 5, 12, 22, 25)], ["a", "b", "b", "c", "c", "b", "c"])

    def test_explain_runs(self):
        r = offer(over_budget=True, total=3600.0, admin_est=400, missing=["garaż"])
        pros, cons = sz.explain(r, {**CRIT, "disliked_districts": []})
        self.assertIn("Pewnie z prowizją – ogłoszenie biura", cons)
        self.assertTrue(any("ponad budżet" in c for c in cons))
        self.assertTrue(any("Wolne od 15.01.2027" in p for p in pros))


if __name__ == "__main__":
    unittest.main()
