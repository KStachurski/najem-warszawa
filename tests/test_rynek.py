import sqlite3
import unittest
from datetime import date

import tracker

CRIT = {"rooms": [1, 2], "min_area_m2": 30, "excluded_districts": ["Białołęka"],
        "max_total_pln": 3500, "stretch_total_pln": 3800, "move_in": {"to": "2027-01-05"}}


def mkdb():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.executescript(tracker.SCHEMA)
    c.execute("INSERT INTO runs VALUES('2026-12-01T05:00:00+00:00','otodom',100,1)")
    rows = [
        # id, price, admin, area, rooms, district, first_seen, last_seen, active
        ("a", 3000, 500, 35, 1, "Mokotów", "2026-12-01T05:00", "2026-12-04T05:00", 1),   # baza (pierwszy skan)
        ("b", 3200, 600, 40, 2, "Wola", "2026-12-02T05:00", "2026-12-03T05:00", 0),      # nowe 2.12, znika po 3.12
        ("c", 3100, 400, 33, 1, "Mokotów", "2026-12-03T05:00", "2026-12-04T05:00", 1),   # nowe 3.12
        ("x", 3000, 500, 80, 3, "Mokotów", "2026-12-02T05:00", "2026-12-04T05:00", 1),   # poza segmentem
        ("y", 3000, 500, 35, 1, "Białołęka", "2026-12-02T05:00", "2026-12-04T05:00", 1), # wykluczona dzielnica
    ]
    for r in rows:
        c.execute("INSERT INTO listings(id,source,price,admin,area,rooms,district,first_seen,last_seen,active) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (r[0], "otodom", *r[1:]))
    c.execute("INSERT INTO price_history VALUES('a','2026-12-01T05:00',3200,500)")
    c.execute("INSERT INTO price_history VALUES('a','2026-12-03T05:00',3000,500)")   # obniżka 3.12
    c.execute("INSERT INTO price_history VALUES('c','2026-12-03T05:00',3100,400)")
    c.execute("INSERT INTO price_history VALUES('c','2026-12-04T05:00',3150,400)")   # podwyżka 4.12
    return c


def ad(id, total, area, rooms, district, garage, free_from=None):
    return {"id": id, "price": total - 500, "total": total, "area": area, "rooms": rooms, "district": district,
            "garage": garage, "free_from": free_from}


class Rynek(unittest.TestCase):
    def test_segment(self):
        self.assertTrue(tracker.in_segment({"price": 1, "area": 35, "rooms": 1, "district": "Wola"}, CRIT))
        self.assertFalse(tracker.in_segment({"price": 1, "area": 25, "rooms": 1, "district": "Wola"}, CRIT))
        self.assertFalse(tracker.in_segment({"price": 1, "area": 35, "rooms": 3, "district": "Wola"}, CRIT))
        self.assertFalse(tracker.in_segment({"price": 1, "area": 35, "rooms": 1, "district": "Białołęka"}, CRIT))

    def test_trend(self):
        m = tracker.market_stats(mkdb(), [], CRIT, today=date(2026, 12, 4))
        t = {x["d"]: x for x in m["trend"]}
        self.assertEqual(list(t), ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04"])
        self.assertEqual(t["2026-12-01"]["new"], 0)            # pierwszy skan to baza, nie „nowe”
        self.assertEqual(t["2026-12-02"]["new"], 1)
        self.assertEqual(t["2026-12-03"]["new"], 1)
        self.assertEqual(t["2026-12-03"]["gone"], 1)           # „b” widziane ostatni raz 3.12
        self.assertEqual(t["2026-12-03"]["drops"], 1)
        self.assertEqual(t["2026-12-04"]["rises"], 1)
        self.assertEqual(t["2026-12-03"]["active"], 3)
        self.assertEqual(t["2026-12-04"]["active"], 2)
        self.assertEqual(t["2026-12-01"]["med"], 3700)          # koszt z historii z tamtego dnia (3200+500)

    def test_budzet_i_dzielnice(self):
        uniq = [ad("1", 3400, 35, 1, "Mokotów", 1, "2027-01-01"), ad("2", 3700, 40, 2, "Mokotów", 1),
                ad("3", 3300, 35, 1, "Wola", 0), ad("4", 3600, 35, 1, "Wola", 1, "2027-02-01"),   # za późno
                ad("5", 3000, 70, 3, "Wola", 1)]                                                   # poza segmentem
        m = tracker.market_stats(mkdb(), uniq, CRIT, today=date(2026, 12, 4))
        b = m["budget"]
        self.assertEqual(b["segment"], 4)
        self.assertEqual(b["garage_on_time"], 2)
        self.assertEqual(b["counts"], {"3500": 1, "3800": 2, "4000": 2})
        self.assertEqual(b["counts_any"]["3500"], 2)
        d = {x["name"]: x for x in m["districts"]}
        self.assertEqual(d["Mokotów"]["n_garage"], 2)
        self.assertEqual(d["Wola"]["n"], 2)
        self.assertEqual(m["districts"][0]["name"], "Mokotów")   # remis n=2 – kolejność stabilna, oba po 2


if __name__ == "__main__":
    unittest.main()
