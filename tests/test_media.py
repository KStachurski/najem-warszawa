import unittest
import szczegoly as sz


class Media(unittest.TestCase):
    def test_flat(self):
        t = "Opłata podstawowa: 3 200 PLN/ miesiąc + 650 PLN opłata eksploatacyjna + media 620 PLN Łącznie: 4470 PLN Jest to stała miesięczna opłata"
        self.assertEqual(sz.media_extra(t, 3200, 650), (620, True))
        self.assertEqual(sz.media_extra("Czynsz 3000 zł, ryczałt za media 400 zł", 3000, 500), (400, True))

    def test_advance(self):
        self.assertEqual(sz.media_extra("Czynsz administracyjny: 772,25 zł. Zaliczka na media: 300 zł.", 3000, 772), (300, False))
        self.assertEqual(sz.media_extra("zaliczka na poczet zużycia prądu w wysokości 200 zł płatna wraz z czynszem", 2850, 1140), (200, False))
        self.assertEqual(sz.media_extra("Zaliczka na media: 300 zł/mies. (prąd, woda), z rozliczeniem według rzeczywistego zużycia", 2600, 900), (300, False))

    def test_already_in_admin(self):
        self.assertEqual(sz.media_extra("Zaliczki na media: 450 zł/miesiąc", 3250, 450), (0, False))
        self.assertEqual(sz.media_extra("Czynsz administracyjny – 800 zł Zaliczka na energię elektryczną – 100 zł", 3000, 900), (0, False))
        self.assertEqual(sz.media_extra("części wspólne: 430,00 PLN/miesiąc Opłaty za media (prąd, woda): 360,00 PLN/miesiąc", 2710, 790), (0, False))

    def test_not_media_amount(self):
        for t in ("Media płatne według zużycia, kaucja: 4 000 zł", "Media: prąd płatny według zużycia (ok. 300 zł co 2 miesiące)",
                  "media według wskazań liczników", "multimedia 500 zł"):
            self.assertEqual(sz.media_extra(t, 3000, 600), (0, False), t)


if __name__ == "__main__":
    unittest.main()
