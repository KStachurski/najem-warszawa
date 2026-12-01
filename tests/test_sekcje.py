"""Oceny sekcji (karta „Oceń”) w kalibracji i proporcje pomieszczeń z AI zdjęć (bez sieci)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import kalibracja  # noqa: E402
import szczegoly as sz  # noqa: E402
import zdjecia  # noqa: E402

CRIT = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text(encoding="utf-8"))["criteria"]


def rating(i, r, sec, year, t=0):
    return {"r": r, "t": t, "why": [], "sec": sec,
            "snap": {"total": 3400, "parts": [[(year - 2015) * 40, f"Budynek z {year} r."], [-200, "5 km od centrum"]]}}


class Sections(unittest.TestCase):
    def test_report_reads_sections(self):
        rs = [rating(i, 0, {"bud": 1 if y > 2015 else -1}, y) for i, y in enumerate([2010, 2018, 2024, 2012, 2020, 2016])]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            kalibracja.section_report(rs, [g for g, _ in sz.GROUPS])
        line = next(x for x in out.getvalue().splitlines() if x.startswith("Budynek"))
        self.assertIn("100%", line)

    def test_two_files_newer_wins(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = Path(d, "a.json"), Path(d, "b.json")
            a.write_text(json.dumps({"r:x:1": rating(1, -1, {}, 2020, t=1)}))
            b.write_text(json.dumps({"r:x:1": rating(1, 2, {}, 2020, t=5)}))
            rs = kalibracja.load_ratings([str(a), str(b)])
        self.assertEqual([v["r"] for v in rs], [2])


class Layout(unittest.TestCase):
    def test_big_living_room_bonus(self):
        W = {**sz.DEFAULT_W, **CRIT["value"]}
        base = {"interior": "nowoczesne", "brightness": "srednie", "wall_unit": False, "desk": "tak_w_salonie",
                "renders_only": False, "red_flags": [], "ac": "nie_wiadomo", "bathroom": "prysznic"}
        a, b, c = {}, {}, {}
        zdjecia.apply(a, {**base, "layout": "duzy_salon"}, W)
        zdjecia.apply(b, {**base, "layout": "duza_sypialnia_maly_salon"}, W)
        zdjecia.apply(c, base, W)   # starsza analiza bez pola layout
        self.assertGreater(a["photo_quality"], c["photo_quality"])
        self.assertLess(b["photo_quality"], c["photo_quality"])
        self.assertIn("duży salon", a["photo_quality_txt"])


if __name__ == "__main__":
    unittest.main()
