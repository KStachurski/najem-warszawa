"""Testy profilu „nowoczesne / prawie luksus” z 01.12: rok budowy, dzielnice, Port Praski, nowa skala wnętrz (bez sieci).
Uruchom: python -m unittest discover -s tests"""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import szczegoly as sz  # noqa: E402
import zdjecia  # noqa: E402

CFG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))
CRIT = CFG["criteria"]
W = {**sz.DEFAULT_W, **CRIT["value"]}


def offer(**kw):
    r = {"id": "x:1", "district": "Mokotów", "rooms": 2, "area": 38, "total": 3400, "price": 3000, "floor": 3,
         "floors_total": 6, "no_fee": 1, "deposit": 3000, "year": 2020, "lat": None, "lon": None, "title": ""}
    r.update(kw)
    return r


def parts(r):
    return {t: v for v, t in sz.value_model(r, CRIT, W)}


class Year(unittest.TestCase):
    def test_old_building_hidden(self):
        self.assertFalse(sz.basic_ok(offer(year=2010), CRIT))
        self.assertIsNone(sz.almost_reasons(offer(year=1975, total=3700), CRIT))
        self.assertFalse(sz.basic_ok(offer(year=2017), CRIT))   # od 12.12 (wieczór): minimum 2018
        self.assertTrue(sz.basic_ok(offer(year=2018), CRIT))
        self.assertTrue(sz.basic_ok(offer(year=None), CRIT))   # brak roku – nie ukrywamy

    def test_2015_2016_light_penalty(self):
        old = {**CRIT, "min_year": 2015}   # pasmo „trochę starszy” działa przy niższym progu roku
        p = {t: v for v, t in sz.value_model(offer(year=2016), old, W)}
        self.assertEqual(p["Budynek z 2016 r. (trochę starszy)"], W["year_soft"])
        self.assertGreater(parts(offer(year=2020))["Budynek z 2020 r."], 0)

    def test_unknown_year_unless_modern_photos(self):
        self.assertEqual(parts(offer(year=None))["Ogłoszenie nie podaje roku budowy"], W["year_unknown"])
        p = parts(offer(year=None, photo_ai={"interior": "luksusowe"}))
        self.assertEqual(p["Ogłoszenie nie podaje roku budowy (zdjęcia: nowoczesne wnętrze)"], -50)


class GymInBuilding(unittest.TestCase):
    def test_detect_and_bonus(self):
        self.assertTrue(sz.GYM_BUILDING.search("W budynku znajduje się siłownia dla mieszkańców."))
        self.assertTrue(sz.GYM_BUILDING.search("Udogodnienia: strefa fitness, recepcja"))
        self.assertFalse(sz.GYM_BUILDING.search("Siłownia 300 m od budynku, blisko Żabka."))
        p = parts(offer(gym_building=True, gym_m=200))
        self.assertEqual(p["Siłownia w budynku / na osiedlu"], 300)
        self.assertNotIn("Siłownia ok. 3 min pieszo", p)


class Districts(unittest.TestCase):
    def test_bonus_and_penalty(self):
        # 12.12: dzielnice neutralne, Praga bez kary za prawy brzeg, Ursus wykluczony
        self.assertFalse(any("dzielnica" in k for k in parts(offer())))
        self.assertFalse(any("dzielnica" in k for k in parts(offer(district="Bemowo"))))
        self.assertFalse(any(k.startswith("Prawy brzeg") for k in parts(offer(district="Praga-Południe"))))
        self.assertFalse(sz.basic_ok(offer(district="Ursus"), CRIT))
        self.assertEqual(sz.part_group("Lubiana dzielnica (Mokotów)"), "lokalizacja")

    def test_port_praski(self):
        p = parts(offer(district="Praga-Północ", lat=52.2490, lon=21.0330, loc_exact=True))
        self.assertEqual(p["Okolice Portu Praskiego"], W["port_praski"])
        self.assertNotIn("Prawy brzeg (Praga-Północ)", p)   # w Porcie Praskim bez kary za prawy brzeg
        p = parts(offer(district="Praga-Północ", lat=52.27, lon=21.06, loc_exact=True))
        self.assertNotIn("Okolice Portu Praskiego", p)
        self.assertIn("Okolice Portu Praskiego", parts(offer(district="Praga-Północ", title="Studio – Port Praski")))
        # 17.12: Markowska / Brzeska (Stara Praga, ~1 km od wody) to już nie port
        for lat, lon in ((52.25249, 21.044907), (52.251816, 21.043638)):
            self.assertNotIn("Okolice Portu Praskiego", parts(offer(district="Praga-Północ", lat=lat, lon=lon, loc_exact=True)))


class InteriorScale(unittest.TestCase):
    def test_new_scale_values(self):
        res = {"interior": "luksusowe", "brightness": "jasne", "wall_unit": False, "desk": "tak_w_salonie",
               "renders_only": False, "red_flags": [], "ac": "nie_wiadomo", "bathroom": "prysznic"}
        r = offer()
        zdjecia.apply(r, res, W)
        self.assertEqual(r["photo_quality"], 950)
        self.assertIn("luksusowe", r["photo_quality_txt"])

    def test_old_results_rescaled(self):
        self.assertTrue(zdjecia.old_scale(json.dumps({"interior": "dobre"})))
        self.assertFalse(zdjecia.old_scale(json.dumps({"interior": "nowoczesne", "building": "nie_wiadomo"})))
        self.assertTrue(zdjecia.old_scale(json.dumps({"interior": "nowoczesne"})))   # brak epoki budynku

    def test_rescale_plan_top_only_and_retry_limit(self):
        import sqlite3
        c = sqlite3.connect(":memory:")
        zdjecia.ensure(c)
        old = json.dumps({"interior": "dobre"})
        for i, att in [(1, 0), (2, 0), (3, 5)]:
            c.execute("INSERT INTO photo_ai(id, result, status, attempts) VALUES(?,?,?,?)", (f"x:{i}", old, "ok", att))
        cands = [{"id": f"x:{i}", "surplus": 1000 - i, "year": 2020} for i in (1, 2, 3)]
        todo = zdjecia.plan(c, cands, {"rescale_top": 1, "max_retries": 2}, 10)
        self.assertEqual([(r["id"], why) for r, why in todo], [("x:1", "nowa skala wnętrz")])
        todo = zdjecia.plan(c, cands, {"rescale_top": 3, "max_retries": 2}, 10)
        self.assertEqual([r["id"] for r, _ in todo], ["x:1", "x:2"])   # x:3 – wyczerpane próby


if __name__ == "__main__":
    unittest.main()
