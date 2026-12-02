"""Testy zdjecia.py z udawanym klientem API – bez sieci i bez płatnych wywołań.

Uruchomienie:  python3 -m unittest discover -s tests -v   (działa też z pytest)
"""
import io, json, os, sqlite3, sys, types, unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# udawany moduł anthropic (prawdziwy nie jest potrzebny do testów)
if "anthropic" not in sys.modules:
    fake = types.ModuleType("anthropic")

    class APIStatusError(Exception):
        def __init__(self, msg="", status_code=400):
            super().__init__(msg); self.status_code = status_code

    class RateLimitError(APIStatusError):
        pass

    class APIConnectionError(Exception):
        pass

    fake.APIStatusError, fake.RateLimitError, fake.APIConnectionError = APIStatusError, RateLimitError, APIConnectionError
    fake.Anthropic = lambda: (_ for _ in ()).throw(AssertionError("prawdziwy klient nie może powstać w testach"))
    sys.modules["anthropic"] = fake

import zdjecia  # noqa: E402

GOOD = {"ac": "widoczna", "ac_evidence": "split w salonie", "interior": "dobre", "brightness": "jasne",
        "wall_unit": False, "bathroom": "prysznic", "desk": "tak_w_salonie", "renders_only": False,
        "red_flags": [], "summary": "Jasne, nowoczesne mieszkanie z klimą."}


def resp(stop="end_turn", text=None, tin=3000, tout=400, cw=0, cr=0, category=None):
    content = [NS(type="thinking", thinking="", signature="x")]
    if text is not None:
        content.append(NS(type="text", text=text))
    return NS(stop_reason=stop, content=content,
              stop_details=NS(type="refusal", category=category, explanation="") if stop == "refusal" else None,
              usage=NS(input_tokens=tin, output_tokens=tout, cache_creation_input_tokens=cw, cache_read_input_tokens=cr))


class FakeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        return self.responses.pop(0)


def jpeg(w=1600, h=1200, color=(200, 180, 160)):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), color).save(b, "JPEG")
    return b.getvalue()


IMAGES = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}]


def offer(i="otodom:1", surplus=100, photo="https://x/1.jpg"):
    return {"id": i, "url": "https://x/" + i, "source": "otodom", "title": "Mieszkanie", "area": 40, "rooms": 2,
            "surplus": surplus, "photo": photo}


class Base(unittest.TestCase):
    def setUp(self):
        self.c = sqlite3.connect(":memory:")
        zdjecia.ensure(self.c)
        self._orig = (zdjecia.image_urls, zdjecia.prepare_images, zdjecia.time.sleep)
        zdjecia.image_urls = lambda fetch, r, limit: ["https://x/%s/a.jpg" % r["id"]]
        zdjecia.prepare_images = lambda urls, cfg, getter=None: list(IMAGES)
        zdjecia.time.sleep = lambda s: None
        self.cfg = {"enabled": True, "delay_seconds": 0}

    def tearDown(self):
        zdjecia.image_urls, zdjecia.prepare_images, zdjecia.time.sleep = self._orig

    def row(self, i="otodom:1"):
        self.c.row_factory = sqlite3.Row
        r = self.c.execute("SELECT * FROM photo_ai WHERE id=?", (i,)).fetchone()
        self.c.row_factory = None
        return r


class TestAnalyzeOne(Base):
    def test_normal_result(self):
        cl = FakeClient([resp(text=json.dumps(GOOD), cw=900)])
        res, nimg, u, status, reason = zdjecia.analyze_one(cl, "claude-haiku-5-5", offer(), ["u"], self.cfg, IMAGES)
        self.assertEqual((res, nimg, status, reason), (GOOD, 1, "ok", None))
        self.assertEqual(u, {"in": 3000, "out": 400, "cw": 900, "cr": 0})
        kw = cl.calls[0]
        self.assertEqual(kw["model"], "claude-haiku-5-5")
        self.assertEqual(kw["output_config"]["effort"], "low")
        self.assertEqual(kw["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(kw["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("thinking", kw)          # domyślnie adaptive
        self.assertEqual(kw["messages"][-1]["role"], "user")  # bez prefillu
        self.assertGreaterEqual(kw["max_tokens"], 12000)

    def test_max_tokens_then_success(self):
        cl = FakeClient([resp(stop="max_tokens", tout=12000), resp(text=json.dumps(GOOD), tout=300)])
        res, _, u, status, _ = zdjecia.analyze_one(cl, "m", offer(), ["u"], self.cfg, IMAGES)
        self.assertEqual((res, status), (GOOD, "ok"))
        self.assertEqual(len(cl.calls), 2)
        self.assertGreater(cl.calls[1]["max_tokens"], cl.calls[0]["max_tokens"])
        self.assertEqual(cl.calls[1]["thinking"], {"type": "disabled"})
        self.assertEqual(u["out"], 12300)          # koszt obu prób jest liczony

    def test_max_tokens_twice(self):
        cl = FakeClient([resp(stop="max_tokens"), resp(stop="max_tokens")])
        res, _, _, status, reason = zdjecia.analyze_one(cl, "m", offer(), ["u"], self.cfg, IMAGES)
        self.assertIsNone(res)
        self.assertEqual(status, "max_tokens")
        self.assertEqual(len(cl.calls), 2)         # tylko jedna ponowna próba

    def test_refusal(self):
        cl = FakeClient([resp(stop="refusal", category="general_harms", tout=5)])
        res, _, _, status, reason = zdjecia.analyze_one(cl, "m", offer(), ["u"], self.cfg, IMAGES)
        self.assertIsNone(res)
        self.assertEqual(status, "refusal")
        self.assertIn("general_harms", reason)
        self.assertEqual(len(cl.calls), 1)         # odmowy nie ponawiamy

    def test_no_images(self):
        cl = FakeClient([])
        res, n, u, status, _ = zdjecia.analyze_one(cl, "m", offer(), ["u"], self.cfg, [])
        self.assertEqual((res, n, status), (None, 0, "no_images"))
        self.assertEqual(cl.calls, [])


class TestRun(Base):
    def test_run_stores_result_and_spend(self):
        cl = FakeClient([resp(text=json.dumps(GOOD), tin=5000, tout=1000)])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl)
        r = self.row()
        self.assertEqual(json.loads(r["result"]), GOOD)
        self.assertEqual((r["status"], r["attempts"]), ("ok", 0))
        usd = self.c.execute("SELECT SUM(usd) FROM photo_spend").fetchone()[0]
        self.assertAlmostEqual(usd, 5000 * 0.1e-6 + 1000 * 0.5e-6)
        self.assertAlmostEqual(zdjecia.month_spend(self.c), usd)

    def test_refusal_stored_and_not_retried(self):
        cl = FakeClient([resp(stop="refusal", category="cyber")])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl)
        r = self.row()
        self.assertIsNone(r["result"])
        self.assertEqual(r["status"], "refusal")
        self.assertIn("cyber", r["reason"])
        cl2 = FakeClient([])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl2)
        self.assertEqual(cl2.calls, [])

    def test_failed_retried_at_most_max_retries(self):
        cfg = {**self.cfg, "max_retries": 2}
        calls = 0
        for _ in range(5):
            cl = FakeClient([resp(stop="max_tokens"), resp(stop="max_tokens")])
            zdjecia.run(self.c, [offer()], None, cfg, 10, client=cl)
            calls += len(cl.calls) // 2
        self.assertEqual(calls, 3)                 # pierwsza próba + 2 ponowne
        self.assertEqual(self.row()["attempts"], 3)

    def test_legacy_null_row_gets_retry(self):
        self.c.execute("INSERT INTO photo_ai(id, analyzed, model, n_images, result, tokens_in, tokens_out) "
                       "VALUES('otodom:1', '2026-11-01T00:00:00+00:00', 'claude-haiku-5-5', 8, NULL, 6000, 8000)")
        cl = FakeClient([resp(text=json.dumps(GOOD))])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl)
        self.assertEqual(json.loads(self.row()["result"]), GOOD)

    def test_changed_photos_reanalyzed_unchanged_skipped(self):
        cl = FakeClient([resp(text=json.dumps(GOOD))])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl)
        self.c.execute("UPDATE photo_ai SET analyzed='2026-01-01T00:00:00+00:00'")
        cl2 = FakeClient([])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl2)   # te same zdjęcia
        self.assertEqual(cl2.calls, [])
        new = {**GOOD, "interior": "designerskie"}
        cl3 = FakeClient([resp(text=json.dumps(new))])
        zdjecia.image_urls = lambda fetch, r, limit: ["https://x/nowe/b.jpg"]
        zdjecia.run(self.c, [offer(photo="https://x/2.jpg")], None, self.cfg, 10, client=cl3)
        self.assertEqual(len(cl3.calls), 1)
        self.assertEqual(json.loads(self.row()["result"])["interior"], "designerskie")

    def test_budget_run_stop(self):
        cfg = {**self.cfg, "budget_usd_run": 0.004, "est_usd_offer": 0.0}
        # każda oferta kosztuje 0,0025 $ → po pierwszej szacunek kolejnej przekracza limit uruchomienia
        cl = FakeClient([resp(text=json.dumps(GOOD), tin=10000, tout=3000) for _ in range(5)])
        out = io.StringIO()
        stdout, sys.stdout = sys.stdout, out
        try:
            zdjecia.run(self.c, [offer("otodom:%d" % i, surplus=-i) for i in range(5)], None, cfg, 10, client=cl)
        finally:
            sys.stdout = stdout
        self.assertEqual(len(cl.calls), 1)
        log = out.getvalue()
        self.assertIn("budżet na uruchomienie", log)
        self.assertRegex(log, r"Zdjęcia: przeanalizowano 1 ofert, tokeny 10000 wej\. / 3000 wyj\., koszt ok\. 0\.00[23] \$")
        self.assertIn("w tym miesiącu ok.", log)

    def test_budget_month_stop(self):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        self.c.execute("INSERT INTO photo_spend VALUES(?,?,?,?,?,?,?,?)", (now, "x", "m", 0, 0, 0, 0, 7.01))
        self.c.execute("INSERT INTO photo_spend VALUES(?,?,?,?,?,?,?,?)",
                       ("2020-01-05T00:00:00+00:00", "y", "m", 0, 0, 0, 0, 100.0))  # stary miesiąc – nie liczy się
        self.assertAlmostEqual(zdjecia.month_spend(self.c), 7.01)
        cl = FakeClient([])
        zdjecia.run(self.c, [offer()], None, self.cfg, 10, client=cl)
        self.assertEqual(cl.calls, [])
        self.assertIsNone(self.row())

    def test_backfill_old_costs(self):
        c = sqlite3.connect(":memory:")
        c.execute("CREATE TABLE photo_ai(id TEXT PRIMARY KEY, analyzed TEXT, model TEXT, n_images INT, result TEXT, "
                  "tokens_in INT, tokens_out INT)")
        c.execute("INSERT INTO photo_ai VALUES('a', ?, 'm', 8, '{}', 59488, 9609)",
                  (datetime.now(timezone.utc).isoformat(timespec="seconds"),))
        zdjecia.ensure(c)
        self.assertAlmostEqual(zdjecia.month_spend(c), 59488 * 0.1e-6 + 9609 * 0.5e-6)
        zdjecia.ensure(c)  # drugi raz nie dubluje
        self.assertAlmostEqual(zdjecia.month_spend(c), 59488 * 0.1e-6 + 9609 * 0.5e-6)


class TestImages(unittest.TestCase):
    def test_downscale_dedupe_and_skip_icons(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("brak Pillow")
        a, b = jpeg(), jpeg(color=(10, 20, 30))
        data = {"https://x/a.jpg": a, "https://x/a.jpg?w=2": a, "https://x/kopia.jpg": a,
                "https://x/b.jpg": b, "https://x/ikona.jpg": jpeg(64, 64), "https://x/baner.jpg": jpeg(1600, 200)}
        blocks = zdjecia.prepare_images(list(data), {"max_px": 768}, getter=data.__getitem__)
        self.assertEqual(len(blocks), 2)
        from PIL import Image
        import base64
        im = Image.open(io.BytesIO(base64.b64decode(blocks[0]["source"]["data"])))
        self.assertEqual(max(im.size), 768)

    def test_floor_plan_kept(self):
        self.assertFalse(zdjecia.not_a_photo((1200, 900)))
        self.assertFalse(zdjecia.not_a_photo((700, 1000)))   # pionowy rzut
        self.assertTrue(zdjecia.not_a_photo((120, 90)))

    def test_cost(self):
        self.assertAlmostEqual(zdjecia.cost_usd(1_000_000, 1_000_000, 0, 0, {}), 0.60)
        self.assertAlmostEqual(zdjecia.cost_usd(0, 0, 1_000_000, 1_000_000, {}), 0.125 + 0.01)


if __name__ == "__main__":
    unittest.main()


class SecondOpinionAndTaste(unittest.TestCase):
    """Druga opinia mocniejszego modelu (czołówka) i gust najemcy – bez sieci."""

    def setUp(self):
        self._orig = zdjecia.prepare_images
        zdjecia.prepare_images = lambda urls, cfg, getter=None: [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "x"}}]
        self.c = sqlite3.connect(":memory:")
        zdjecia.ensure(self.c)
        zdjecia.save_gallery(self.c, "otodom:1", ["https://a/1.jpg", "https://a/2.jpg"])
        os.environ.setdefault("ANTHROPIC_API_KEY", "test")

    def tearDown(self):
        zdjecia.prepare_images = self._orig

    def cfg(self, **kw):
        return {"budget_usd_month": 7.0, "second": {"enabled": True, "top": 5, "budget_usd_run": 0.6, **kw}}

    def test_second_opinion_saved_with_sonnet_prices(self):
        res = {"interior": "nowoczesne", "taste": 8, "building": "nowy_po_2015", "layout": "duzy_salon",
               "verdict": "dobre", "why": "Ciepłe drewno, spójny projekt."}
        cl = FakeClient([resp(text=json.dumps(res), tin=6000, tout=400)])
        n = zdjecia.run_second(self.c, [{"id": "otodom:1", "surplus": 900, "title": "t", "area": 40, "rooms": 2}], self.cfg(), client=cl)
        self.assertEqual(n, 1)
        self.assertEqual(zdjecia.second_opinions(self.c)["otodom:1"]["taste"], 8)
        usd = self.c.execute("SELECT usd FROM photo_spend").fetchone()[0]
        self.assertAlmostEqual(usd, (6000 * 2.0 + 400 * 10.0) / 1e6, places=6)   # ceny Sonneta, nie Haiku
        self.assertEqual(cl.calls[0]["thinking"], {"type": "between_tools"})
        self.assertIn("GUST NAJEMCY", cl.calls[0]["system"][0]["text"])

    def test_disabled_or_no_gallery_does_nothing(self):
        cl = FakeClient([])
        self.assertEqual(zdjecia.run_second(self.c, [{"id": "otodom:1", "surplus": 1}], {"second": {"enabled": False}}, client=cl), 0)
        self.assertEqual(zdjecia.run_second(self.c, [{"id": "x:2", "surplus": 1}], self.cfg(), client=cl), 0)

    def test_taste_value(self):
        W = {"photo_values": {"interior": {"nowoczesne": 350}, "taste_per_point": 80}}
        base = {**GOOD, "interior": "nowoczesne"}
        a, b = {}, {}
        zdjecia.apply(a, {**base, "taste": 9}, W)
        zdjecia.apply(b, {**base, "taste": 3}, W)
        self.assertEqual(a["photo_quality"] - b["photo_quality"], 6 * 80)
        self.assertIn("w Twoim guście 9/10", a["photo_quality_txt"])

    def test_taste_prompt_only_when_enabled(self):
        self.assertNotIn("GUST NAJEMCY", zdjecia.system_prompt({}))
        p = zdjecia.system_prompt({"taste": {"enabled": True, "examples": [{"ok": False, "opis": "białe fronty, szare panele"}]}})
        self.assertIn("NIE PODOBAŁO SIĘ: białe fronty", p)
