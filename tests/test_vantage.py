"""Vantage Rent: parser stron lokali (dwa układy strony, 404) i przebieg skanu na sztucznej sitemapie."""
import json, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FX = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(ROOT))
import zrodla  # noqa: E402

fx = lambda n: (FX / n).read_text(encoding="utf-8")


class TestVantageParse(unittest.TestCase):
    def test_warszawa_old_layout(self):
        d = zrodla.vantage_parse("", fx("vantage_tasmowa-2-159.html"))
        self.assertEqual(d["city"], "Warszawa")
        self.assertEqual((d["price"], d["admin"], d["area"], d["rooms"], d["floor"]), (3399, 477, 42.02, 2, 3))
        self.assertEqual(d["street"], "Taśmowa 2")
        self.assertAlmostEqual(d["lat"], 52.1778, places=3)

    def test_new_layout_other_city(self):
        d = zrodla.vantage_parse("", fx("vantage_rembielinskiego-6-37a.html"))
        self.assertEqual(d["city"], "Łódź")      # Rembielińskiego jest też w Warszawie – liczy się znacznik mapy
        self.assertEqual((d["price"], d["admin"], d["rooms"]), (2221, 266, 2))
        self.assertEqual((d["street"], d["sub"]), ("Rembielińskiego 6", "Polesie"))

    def test_city_from_coords_not_text(self):
        # brak miasta w nagłówku; stary parser brał pierwsze miasto ze stopki („Kraków”) – to Gdańsk
        self.assertEqual(zrodla.vantage_parse("", fx("vantage_stepkarska-6b-12c.html"))["city"], "Gdańsk")

    def test_404(self):
        self.assertIsNone(zrodla.vantage_parse("", fx("vantage_404.html")))

    def test_city_boxes(self):
        c = zrodla.city_from_coords
        self.assertEqual(c(52.2297, 21.0122), "Warszawa")
        self.assertEqual(c(51.1079, 17.0385), "Wrocław")
        self.assertEqual(c(54.3520, 18.6466), "Gdańsk")
        self.assertEqual(c(50.0, 15.0), "inne")
        self.assertIsNone(c(None, None))


class TestVantageScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        zrodla.VANTAGE_CACHE = Path(self.tmp.name) / "vantage_cache.json"
        base = "https://vantagerent.pl/lokal/"
        self.pages = {
            "https://vantagerent.pl/sitemap_index.xml": "<loc>https://vantagerent.pl/local-sitemap.xml</loc>",
            base + "tasmowa-2-159/": fx("vantage_tasmowa-2-159.html"),
            base + "tasmowa-2-160/": fx("vantage_tasmowa-2-159.html").replace("Taśmowa–2/159", "Taśmowa–2/160"),
            base + "rembielinskiego-6-37a/": fx("vantage_rembielinskiego-6-37a.html"),
            base + "stepkarska-6b-12c/": fx("vantage_stepkarska-6b-12c.html"),
        }
        urls = [(base + "tasmowa-2-161/", "2026-11-29"),   # 404 – najnowszy, ale zdjęty
                (base + "tasmowa-2-159/", "2026-11-28"), (base + "tasmowa-2-160/", "2026-11-20"),
                (base + "rembielinskiego-6-37a/", "2026-11-29"), (base + "stepkarska-6b-12c/", "2026-11-27")]
        self.pages["https://vantagerent.pl/local-sitemap.xml"] = "".join(
            f"<url><loc>{u}</loc><lastmod>{l}</lastmod></url>" for u, l in urls)
        self.calls = []

    def tearDown(self):
        zrodla.VANTAGE_CACHE = None
        self.tmp.cleanup()

    def fetch(self, u):
        self.calls.append(u)
        return self.pages.get(u)

    def test_scan(self):
        ads = zrodla.vantage(self.fetch, 2, 0, log=lambda *a: None)
        self.assertEqual(sorted(a["id"] for a in ads), ["vantage:tasmowa-2-159", "vantage:tasmowa-2-160"])
        a = next(a for a in ads if a["id"] == "vantage:tasmowa-2-159")
        self.assertEqual((a["district"], a["price"], a["admin"], a["rooms"]), ("Mokotów", 3399, 477, 2))
        cache = json.loads(zrodla.VANTAGE_CACHE.read_text())
        self.assertEqual(cache["v"], zrodla.VANTAGE_CACHE_V)
        self.assertEqual(cache["cities"], {"tasmowa": "Warszawa", "rembielinskiego": "Łódź", "stepkarska": "Gdańsk"})
        self.assertTrue(cache["units"]["https://vantagerent.pl/lokal/tasmowa-2-161/"]["gone"])
        # drugi przebieg: nic nowego do pobrania poza sitemapą
        self.calls.clear()
        ads2 = zrodla.vantage(self.fetch, 2, 0, log=lambda *a: None)
        self.assertEqual(len(ads2), 2)
        self.assertEqual([u for u in self.calls if "/lokal/" in u], [])

    def test_old_cache_is_reset(self):
        zrodla.VANTAGE_CACHE.write_text(json.dumps({"units": {}, "cities": {"stepkarska": "Kraków", "tasmowa": "Kraków"}}))
        ads = zrodla.vantage(self.fetch, 2, 0, log=lambda *a: None)
        self.assertEqual(len(ads), 2)   # błędne miasta z v1 nie blokują Taśmowej

    def test_timeout_does_not_mark_units_gone(self):
        n = [0]

        def fetch(u):
            n[0] += 1
            if n[0] > 3:            # sitemapy + jedna strona, potem limit czasu
                fetch.expired = True
                return None
            return self.pages.get(u)
        fetch.expired = False
        zrodla.vantage(fetch, 2, 0, log=lambda *a: None)
        cache = json.loads(zrodla.VANTAGE_CACHE.read_text())
        self.assertFalse(any(c.get("gone") for u, c in cache["units"].items() if "tasmowa-2-16" not in u and "159" not in u))
        self.assertNotIn("https://vantagerent.pl/lokal/tasmowa-2-160/", cache["units"])


if __name__ == "__main__":
    unittest.main()
