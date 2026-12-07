import unittest
import zrodla

SPRZ = '''<article class="element ">
<h2 class="title "><a href="/kawalerka-wola-warszawa-4-1b8e55-nr73933648" class="offerLink">Nowa kawalerka | Wola</a></h2>
<span class="price ">3 200 zł</span>
<span class="attribute first"><span>Pow.: </span>34 m²</span>
<div class="seller-type-info seller-type-info--private"><span class="seller-type-info__label ">OSOBA PRYWATNA</span></div>
<time class="time" datetime="2026-12-07 19:47:16">Dzisiaj</time>
<a class="location" href="#"><strong class="city">Warszawa</strong><span class="precinct">Wola</span></a>
</article>
<article class="element "><h2 class="title "><a href="/x-nr1">Mieszkanie</a></h2><span class="price ">2 000 zł</span>
<strong class="city">Piaseczno</strong></article>'''

SZYBKO = '''<div id="asset-1" data-assetid="16012783" data-orgId="">
<a href="/o/na-wynajem/lokal-mieszkalny/Warszawa+Ursus/oferta-16012783" class="listing-img-container">
<span class="listing-price">2 900 PLN</span></a>
<a href="/o/na-wynajem/lokal-mieszkalny/Warszawa+Ursus/oferta-16012783" itemprop="url" class="listing-title-heading hide-overflow-text">
 Mieszkanie 2 pokojowe </a>
<a href="#" class="mapClassClick" data-lat="52.1925612" data-lon="20.9026712" data-assetid="16012783"><i class="fa fa-map-marker"></i>
 Warszawa (Ursus), ul. Skoroszewska </a>
<li class="asset-feature area">56m<sup>2</sup></li><li class="asset-feature rooms">2 <i></i></li>
<li class="asset-feature year_built">2003 <i></i></li>
</div>
<div id="asset-2" data-assetid="2" data-orgId="6736">
<a href="/o/na-wynajem/lokal-mieszkalny/Warszawa+Wola/oferta-2" class="listing-title-heading">Studio</a>
<span class="listing-price">3 100 PLN</span></div>'''


class Sprzedajemy(unittest.TestCase):
    def test_lista(self):
        a = zrodla.sprzedajemy_parse(SPRZ)
        self.assertEqual(len(a), 1)   # Piaseczno odpada
        x = a[0]
        self.assertEqual((x["id"], x["price"], x["area"], x["district"], x["private"]), ("sprzedajemy:73933648", 3200, 34, "Wola", 1))
        self.assertEqual(x["created"], "2026-12-07T19:47:16")


class Szybko(unittest.TestCase):
    def test_lista(self):
        a = zrodla.szybko_parse(SZYBKO)
        self.assertEqual(len(a), 2)
        x = a[0]
        self.assertEqual((x["id"], x["price"], x["area"], x["rooms"], x["district"], x["street"]),
                         ("szybko:16012783", 2900, 56, 2, "Ursus", "ul. Skoroszewska"))
        self.assertAlmostEqual(x["lat"], 52.1925612)
        self.assertEqual(x["private"], 1)
        self.assertEqual(a[1]["private"], 0)   # biuro (orgId)


class Zdjete(unittest.TestCase):
    def test_formularz_zgloszenia_to_nie_zdjecie(self):
        t = '<form id="reportForm"><label>Oferta nieaktualna</label></form><p>Mieszkanie do wynajęcia</p>'
        self.assertFalse(zrodla.is_gone(t))
        self.assertTrue(zrodla.is_gone("<p>To ogłoszenie nie jest już dostępne</p>"))
