"""Testy zdrowia źródeł, ochrony przed zepsutą stroną i wyboru powiadomień (bez sieci).
Uruchom: python -m unittest discover -s tests"""
import sqlite3
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker as t  # noqa: E402

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)


def run(h, src, count, mode="quick", err=None):
    return {"ts": (NOW - timedelta(hours=h)).isoformat(), "source": src, "count": count,
            "full": int(mode == "full"), "mode": mode, "err": err}


def ad(i, surplus, match=True, near=False, history=None, **kw):
    return {"id": f"otodom:{i}", "url": f"https://example.invalid/{i}", "title": f"Mieszkanie {i}", "district": "Wola",
            "rooms": 2, "area": 45.0, "total": 3400.0, "admin_est": None, "surplus": surplus, "score": 0,
            "match": match, "near": near, "suspect": False, "scam_batch": None,
            "history": history or [["2026-11-29", 3000.0]], **kw}


class HealthTest(unittest.TestCase):
    def health(self, runs, **kw):
        return t.compute_health(runs, ["otodom"], now_dt=NOW, **kw)["otodom"]

    def test_ok_against_median(self):
        runs = [run(10 - i, "otodom", 300 + i) for i in range(5)] + [run(0, "otodom", 290)]
        h = self.health(runs)
        self.assertEqual(h["status"], "ok")
        self.assertEqual(h["expected"], 302)
        self.assertEqual(h["last_ok"], runs[-1]["ts"])

    def test_warn_and_fail_thresholds(self):
        base = [run(10 - i, "otodom", 300) for i in range(5)]
        self.assertEqual(self.health(base + [run(0, "otodom", 150)])["status"], "warn")   # 50%
        self.assertEqual(self.health(base + [run(0, "otodom", 60)])["status"], "fail")    # 20%
        h = self.health(base + [run(0, "otodom", 0)])
        self.assertEqual(h["status"], "fail")
        self.assertIn("~300", h["msg"])
        self.assertEqual(h["last_ok"], base[-1]["ts"])

    def test_quick_and_full_compared_separately(self):
        runs = [run(30, "otodom", 7000, "full"), run(20, "otodom", 300), run(10, "otodom", 310),
                run(0, "otodom", 6800, "full")]
        h = self.health(runs)
        self.assertEqual((h["status"], h["expected"], h["mode"]), ("ok", 7000, "full"))
        # szybki skan z 300 ofertami nie jest „awarią” względem pełnego
        h = self.health(runs + [run(-1, "otodom", 305)])
        self.assertEqual((h["status"], h["expected"]), ("ok", 305))

    def test_old_rows_without_mode_use_full_flag(self):
        runs = [{"ts": run(5, "otodom", 0)["ts"], "source": "otodom", "count": 7000, "full": 1, "mode": None, "err": None},
                run(0, "otodom", 100, "full")]
        self.assertEqual(self.health(runs)["status"], "fail")

    def test_errors(self):
        base = [run(5, "otodom", 300), run(4, "otodom", 300)]
        self.assertEqual(self.health(base + [run(0, "otodom", 0, err="błąd: KeyError")])["status"], "fail")
        self.assertEqual(self.health(base + [run(0, "otodom", 290, err="błąd: x")])["status"], "warn")
        # przerwanie limitem czasu samo w sobie nie jest błędem
        self.assertEqual(self.health(base + [run(0, "otodom", 290, err=t.TIMEOUT_MSG + " (15 min)")])["status"], "ok")

    def test_no_history_and_never_scanned(self):
        self.assertEqual(self.health([run(0, "otodom", 0)])["status"], "warn")
        self.assertEqual(self.health([run(0, "otodom", 5)])["status"], "ok")
        self.assertEqual(self.health([])["status"], "warn")

    def test_stale_source(self):
        h = self.health([run(50, "otodom", 300), run(40, "otodom", 300)])
        self.assertEqual(h["status"], "warn")
        self.assertIn("h temu", h["msg"])

    def test_summary_line(self):
        line = t.health_line(t.compute_health([run(1, "otodom", 300), run(0, "otodom", 0)], ["otodom"], now_dt=NOW))
        self.assertTrue(line.startswith("Zdrowie źródeł:"))
        self.assertIn("AWARIA", line)


class DegenerateTest(unittest.TestCase):
    live = {"ads": [{"detailed": True}] * 50, "stats": {"total": 10000}}

    def test_empty(self):
        self.assertIsNotNone(t.degenerate_reason({"ads": [], "stats": {"total": 0}}, None))

    def test_market_collapse_vs_live(self):
        self.assertIsNotNone(t.degenerate_reason({"ads": [{"detailed": True}], "stats": {"total": 800}}, self.live))
        self.assertIsNone(t.degenerate_reason({"ads": [{"detailed": True}], "stats": {"total": 9000}}, self.live))
        self.assertIsNone(t.degenerate_reason({"ads": [{"detailed": True}], "stats": {"total": 800}}, None))

    def test_no_details(self):
        self.assertIsNotNone(t.degenerate_reason({"ads": [{"detailed": False}] * 40, "stats": {"total": 9000}}, self.live))
        self.assertIsNone(t.degenerate_reason({"ads": [{"detailed": True}] * 40, "stats": {"total": 9000}}, self.live))


class OfferAlertsTest(unittest.TestCase):
    today = date(2026, 11, 30)

    def test_only_new_entries_to_top10(self):
        uniq = [ad(i, 1000 - i * 10) for i in range(15)]
        sel = t.select_offer_alerts(uniq, set(), today=self.today)
        self.assertEqual([k for keys, _ in sel for k in keys], [f"top:otodom:{i}" for i in range(10)])
        sent = {k for keys, _ in sel for k in keys}
        self.assertEqual(t.select_offer_alerts(uniq, sent, today=self.today), [])
        uniq.append(ad(99, 5000))  # nowa najlepsza oferta
        sel = t.select_offer_alerts(uniq, sent, today=self.today)
        self.assertEqual([keys for keys, _ in sel], [["top:otodom:99"]])
        self.assertIn("#1", sel[0][1])

    def test_pool_excludes_non_matching_suspect_scam(self):
        uniq = [ad(1, 900, match=False), ad(2, 800, match=False, near=True), ad(3, 700, suspect=True),
                ad(4, 600, scam_batch=5), ad(5, 500)]
        self.assertEqual([r["id"] for r in t.ranking(uniq)], ["otodom:2", "otodom:5"])

    def test_price_drop_in_top30(self):
        hist = [["2026-11-25", 3000.0], ["2026-11-29", 2800.0]]  # −6,7%
        uniq = [ad(i, 1000 - i) for i in range(40)]
        uniq[25] = ad(25, 1000 - 25, history=hist)
        uniq[35] = ad(35, 1000 - 35, history=hist)  # poza top 30
        sent = {f"top:otodom:{i}" for i in range(40)}
        sel = t.select_offer_alerts(uniq, sent, today=self.today)
        self.assertEqual([keys for keys, _ in sel], [["drop:otodom:25:2800"]])
        self.assertIn("Obniżka", sel[0][1])
        self.assertEqual(t.select_offer_alerts(uniq, sent | {"drop:otodom:25:2800"}, today=self.today), [])

    def test_small_or_old_drop_ignored(self):
        sent = {"top:otodom:1"}
        small = [ad(1, 100, history=[["2026-11-28", 3000.0], ["2026-11-29", 2900.0]])]
        old = [ad(1, 100, history=[["2026-11-01", 3000.0], ["2026-11-10", 2000.0]])]
        self.assertEqual(t.select_offer_alerts(small, sent, today=self.today), [])
        self.assertEqual(t.select_offer_alerts(old, sent, today=self.today), [])

    def test_message_content(self):
        r = ad(1, 600, highlights=["Garaż w cenie", "Nowe budownictwo"], risk="kaucja 2×", admin_est=500)
        msg = t.offer_message(r, ["🏠 Nowa w Twoim top 10 (#1)"])
        for part in ("Wola", "3 400 zł", "czynsz szacowany", "Garaż w cenie", "kaucja 2×", r["url"], "+600 zł"):
            self.assertIn(part, msg)
        self.assertIn("Garaż (+300 zł)", t.offer_message(ad(2, 0, pros=["Garaż (+300 zł)"]), ["x"]))


class HealthAlertsTest(unittest.TestCase):
    def test_fail_once_then_recovery(self):
        fail = {"olx": {"status": "fail", "count": 0, "msg": "0 ofert", "last_ok": None}}
        ok = {"olx": {"status": "ok", "count": 100, "msg": "w normie", "last_ok": "x"}}
        a = t.select_health_alerts(fail, set())
        self.assertEqual(a[0][0], ["health:olx"])
        self.assertEqual(t.select_health_alerts(fail, {"health:olx"}), [])
        r = t.select_health_alerts(ok, {"health:olx"})
        self.assertEqual(r[0][1], ["health:olx"])
        self.assertEqual(t.select_health_alerts(ok, set()), [])


class NotifyDbTest(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        self.c.executescript(t.SCHEMA)
        self.out = []
        self.send = lambda text: self.out.append(text) or True

    def test_bootstrap_then_incremental(self):
        uniq = [ad(i, 1000 - i * 10) for i in range(12)]
        t.notify(self.c, uniq, {}, send=self.send)
        self.assertEqual(len(self.out), 1)  # jedno podsumowanie zamiast 10 wiadomości
        self.assertIn("włączone", self.out[0])
        t.notify(self.c, uniq, {}, send=self.send)
        self.assertEqual(len(self.out), 1)
        uniq.append(ad(50, 9999))
        t.notify(self.c, uniq, {}, send=self.send)
        self.assertEqual(len(self.out), 2)
        self.assertIn("otodom/50", self.out[-1].replace("example.invalid/", "otodom/"))

    def test_failed_send_is_retried(self):
        t.notify(self.c, [ad(1, 10)], {}, send=lambda text: False)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], 0)

    def test_offers_disabled_still_sends_health(self):
        fail = {"olx": {"status": "fail", "count": 0, "msg": "0 ofert", "last_ok": None}}
        t.notify(self.c, [ad(1, 10)], fail, offers=False, send=self.send)
        self.assertEqual(len(self.out), 1)
        self.assertIn("OLX", self.out[0])

    def test_many_changes_aggregated(self):
        self.c.execute("INSERT INTO alerts VALUES('init', 'x', NULL)")
        t.notify(self.c, [ad(i, 1000 - i) for i in range(10)], {}, send=self.send)
        self.assertEqual(len(self.out), 1)
        self.assertIn("10 zmian", self.out[0])


class StoreGuardTest(unittest.TestCase):
    def test_partial_full_scan_does_not_deactivate(self):
        c = sqlite3.connect(":memory:")
        c.row_factory = sqlite3.Row
        c.executescript(t.SCHEMA)
        c.execute("ALTER TABLE runs ADD COLUMN mode TEXT")
        c.execute("ALTER TABLE runs ADD COLUMN err TEXT")
        mk = lambda i: {k: None for k in t.COLS} | {"id": f"x:{i}", "source": "x", "price": 3000, "title": ""}
        ticks = iter(f"2026-11-30T10:00:{s:02d}+00:00" for s in range(60))
        orig, t.now = t.now, lambda: next(ticks)
        self.addCleanup(setattr, t, "now", orig)
        t.store(c, [mk(i) for i in range(100)], "x", False)
        t.store(c, [mk(i) for i in range(10)], "x", True)  # blokada: tylko 10 ze 100
        self.assertEqual(c.execute("SELECT COUNT(*) FROM listings WHERE active=1").fetchone()[0], 100)
        self.assertIn("nie oznaczam", c.execute("SELECT err FROM runs ORDER BY rowid DESC").fetchone()[0])
        t.store(c, [mk(i) for i in range(90)], "x", True)  # normalny pełny skan
        self.assertEqual(c.execute("SELECT COUNT(*) FROM listings WHERE active=1").fetchone()[0], 90)


if __name__ == "__main__":
    unittest.main()
