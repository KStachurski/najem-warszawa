# Tracker najmu – Warszawa

Zbiera oferty najmu mieszkań w Warszawie z **Otodom, OLX, Morizon/Gratka, nieruchomosci-online,
Domiporta, Adresowo** i z najmu instytucjonalnego (**LifeSpot**; Vantage Rent i Heimstaden trafiają
tu przez Otodom). Duplikaty łączy w jedną ofertę, trzyma historię w SQLite (`rynek.db`) i publikuje
stronę (`site/index.html` + `site/data.json`) z mapą, rankingiem i wyjaśnieniami prostym językiem.

Pliki: `tracker.py` (Otodom, OLX, analiza, raport), `zrodla.py` (pozostałe serwisy),
`szczegoly.py` (doczytywanie szczegółów, Żabki/siłownie z OpenStreetMap, ranking i opisy),
`strona.html` (strona), `config.json` (kryteria).

Wymaga tylko Pythona 3 (bez dodatkowych bibliotek).

## Uruchamianie

```powershell
python tracker.py            # pełny skan całego rynku (~25–40 min przy pierwszym razie) + strona
python tracker.py --quick    # najnowsze ~400 ofert (ok. 30 s) – do częstego odświeżania
python tracker.py --report   # tylko przebuduj stronę
```

Podgląd lokalnie: `python -m http.server -d site 8765` i otwórz http://localhost:8765.

## Jak liczone są okazje

- **Koszt** = najem + czynsz administracyjny.
- Dla każdego mieszkania liczona jest **mediana zł/m²** porównywalnych ofert (ta sama dzielnica +
  podobny metraż; gdy za mało danych – cała Warszawa w tym metrażu).
- **Okazja** = cena za m² co najmniej `min_discount_pct` % poniżej tej mediany.
- **Wynik** = rabat % + bonus za brak prowizji, świeżość i obniżkę ceny; minus kara, gdy czynsz
  administracyjny nie jest podany (OLX często go pomija – rabat może być pozorny).
- To samo mieszkanie wystawione kilka razy (Otodom + OLX, kilku pośredników) jest łączone w jedną pozycję.
- Oferta, która zniknęła w pełnym skanie, jest oznaczana jako nieaktywna.

## Kryteria – `config.json`

`criteria` to **twarde warunki**: budżet (najem + czynsz), min. metraż, pokoje, dzielnice
(np. `["Mokotów", "Wola"]`, puste = cała Warszawa), `min_floor` (1 = bez parteru) i `require`
(cechy obowiązkowe: `garage`, `ac`, `balcony`, `furnished`, `lift`).

Dla ofert przechodzących podstawowe filtry skrypt doczytuje stronę ogłoszenia (Otodom: rok budowy,
udogodnienia, dokładne współrzędne; OLX: analiza opisu, lokalizacja przybliżona) i liczy odległość
do najbliższej Żabki i siłowni (OpenStreetMap, odświeżane co 2 tygodnie).

**Wynik dopasowania** (zakładka „Dla mnie”) zaczyna od 50 pkt i dodaje/odejmuje za: cenę vs rynek,
rok budowy (2018+ i im nowszy tym lepiej), piętro 2+, umeblowanie, brak prowizji, Żabkę i siłownię
blisko, 2 pokoje, płatny osobno garaż. Najedź na „pkt”, żeby zobaczyć rozbicie. Wagi są w
`szczegoly.py` → `apply`.

„Prawie” = spełnia wszystko poza jedną cechą obowiązkową – często to tylko brak informacji w
ogłoszeniu, warto dopytać.

## Automatyczne odświeżanie – w chmurze (GitHub Actions)

`.github/workflows/skan.yml` uruchamia szybki skan co godzinę (7–23) i pełny skan ok. 5:40.
Baza ofert jest przechowywana w cache GitHub Actions (nie w repo), a strona publikowana na
GitHub Pages – działa na każdym urządzeniu. Ręczne uruchomienie: zakładka **Actions → Skan rynku →
Run workflow** (tryb `quick` / `full` / `report`).

Ulubione i ukryte oferty zapisują się w przeglądarce – osobno na każdym urządzeniu.

Zmiana kryteriów: edytuj `config.json` (np. bezpośrednio na github.com) – następny skan je uwzględni.

Alternatywnie lokalnie na Windows: `zaplanuj.ps1` tworzy te same zadania w Harmonogramie zadań.

## Powiadomienia na telefon (opcjonalnie)

1. W Telegramie napisz do `@BotFather` → `/newbot` → skopiuj token.
2. Napisz cokolwiek do swojego bota, potem otwórz
   `https://api.telegram.org/bot<TOKEN>/getUpdates` i odczytaj `chat.id`.
3. Wpisz oba do `config.json` → `telegram`.

Dostaniesz wiadomość o każdej **nowej** okazji spełniającej Twoje kryteria.

## Uwagi

- Skrypt odpytuje strony powoli (opóźnienie w `config.json`), żeby nie obciążać serwisów. Używaj do
  własnych poszukiwań.
- Jeśli serwis zmieni strukturę strony, parser może przestać działać – w logu pojawi się komunikat.
