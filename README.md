# Tracker najmu – Warszawa

Zbiera oferty najmu mieszkań w Warszawie z **Otodom, OLX, Morizon/Gratka, nieruchomosci-online,
Domiporta, Adresowo** oraz najmu instytucjonalnego (**LifeSpot**, **Vantage Rent**; Heimstaden trafia
tu przez Otodom). Duplikaty łączy w jedną ofertę, trzyma historię cen w SQLite i publikuje stronę
(`site/index.html` + `site/data.json`) z mapą, rankingiem i wyjaśnieniami prostym językiem.

Pliki: `tracker.py` (Otodom, OLX, analiza, zdrowie źródeł, powiadomienia, strona), `zrodla.py` (pozostałe
serwisy), `szczegoly.py` (szczegóły ofert, OpenStreetMap, model „wartość dla Ciebie”), `zdjecia.py`
(ocena zdjęć przez AI), `strona.html` (strona), `config.json` (kryteria i limity), `tests/` (testy).

Cały stan jest w folderze **`data/`** (nie w repo): `rynek.db` (oferty, historia cen, przebiegi skanów,
wysłane powiadomienia), cache POI / hałasu / Vantage.

Wymaga Pythona 3 (biblioteka standardowa; `anthropic` + `pillow` tylko do analizy zdjęć).

## Uruchamianie

```sh
python tracker.py             # pełny skan całego rynku + strona
python tracker.py --quick     # najnowsze strony każdego serwisu – do częstego odświeżania
python tracker.py --report    # tylko przebuduj stronę z bazy
python tracker.py --only olx  # jedno źródło (albo --only details: tylko szczegóły + zdjęcia)
python -m unittest discover -s tests   # testy (bez sieci)
```

Na macOS, jeśli pojawia się błąd certyfikatu SSL: `SSL_CERT_FILE=/etc/ssl/cert.pem python3 tracker.py --report`.
Podgląd lokalnie: `python -m http.server -d site 8765` → http://localhost:8765.
`LIVE_DATA_URL= python3 tracker.py --report` wyłącza porównanie z opublikowaną stroną (patrz niżej).

## Jak liczone są okazje

- **Koszt** = najem + czynsz administracyjny (gdy go brak – szacunek z mediany zł/m²; łączny koszt
  podany w opisie ma pierwszeństwo).
- Mediana zł/m² porównywalnych ofert (dzielnica + metraż), rabat względem niej, a dla ofert
  spełniających warunki – **nadwyżka wartości** w zł/mies. względem typowej oferty (wagi w
  `szczegoly.py` → `DEFAULT_W`, nadpisania w `config.json` → `criteria.value`).
- To samo mieszkanie z kilku portali / od kilku pośredników = jedna pozycja (dzielnica+metraż+cena,
  współrzędne, ulica).
- Oferta, której nie było w pełnym skanie, jest oznaczana jako nieaktywna – **chyba że** skan danego
  źródła dał < 70% dotychczas aktywnych ofert (blokada, przerwana paginacja): wtedy nic nie jest zdejmowane.

## Kryteria – `config.json`

`criteria` to twarde warunki: budżet, metraż, pokoje, dzielnice / wykluczone dzielnice, `min_floor`,
`require` (`garage`, `ac`, `balcony`, `furnished`, `lift`), termin wprowadzenia, kaucja.
„Prawie” = brakuje jednej cechy obowiązkowej (często tylko brak informacji – warto dopytać).

## Automatycznie w chmurze (GitHub Actions)

`.github/workflows/skan.yml`: szybki skan co godzinę (7–23) i pełny ok. 5:40. Baza (`data/`) jest w cache
GitHub Actions, strona na GitHub Pages. Ręcznie: **Actions → Skan rynku → Run workflow**
(`quick` / `full` / `report` / `details`).

Wszystkie uruchomienia idą **jedną kolejką** – nigdy dwa naraz (inaczej później zapisany cache
nadpisałby zmiany drugiego). W kolejce czeka najwyżej jedno uruchomienie; nowsze je zastępuje.
Ręczne uruchomienie zlecone w trakcie długiego pełnego skanu może więc zostać zastąpione przez
następny godzinny – wtedy po prostu zleć je ponownie.

Ulubione i ukryte oferty zapisują się w przeglądarce (osobno na każdym urządzeniu).

## Zdrowie źródeł i ochrona danych

Po każdym skanie liczba ofert z każdego źródła jest porównywana z medianą ostatnich skanów w tym
samym trybie (szybki / pełny osobno). W logu pojawia się linia `Zdrowie źródeł: …`, a w `data.json`
pole `health`: `{źródło: {status: ok|warn|fail, count, expected, msg, last_ok}}`.
`fail` = 0 ofert, < 30% typowej liczby albo błąd bez ofert; `warn` = < 60%, złapany błąd lub brak
świeżego skanu (> 30 h).

Jeśli nowe dane wyglądają na zepsute (0 ofert na stronie, baza < 40% tego, co jest opublikowane, albo
prawie żadna oferta bez doczytanych szczegółów), skrypt pobiera aktualny
`https://kstachurski.github.io/najem-warszawa/data.json` i publikuje go ponownie z polami
`stale: true`, `stale_reason`, `stale_since` (oraz bieżącym `health`). Strona się nie „wyczyści”.

## Powiadomienia na telefon (Telegram, opcjonalnie)

Wiadomości idą **wyłącznie na Twój własny czat z botem** – nic nie jest wysyłane do wynajmujących.

1. W Telegramie napisz do `@BotFather` → `/newbot` → skopiuj **token**.
2. Napisz cokolwiek do swojego bota, otwórz `https://api.telegram.org/bot<TOKEN>/getUpdates`
   i odczytaj `"chat":{"id": …}`.
3. Na GitHubie: **Settings → Secrets and variables → Actions → New repository secret** – dodaj
   `TELEGRAM_BOT_TOKEN` i `TELEGRAM_CHAT_ID`. (Lokalnie: zmienne środowiskowe o tych nazwach albo
   `config.json` → `telegram`.)

Co przychodzi:
- przy pierwszym uruchomieniu – jedna wiadomość „Powiadomienia włączone” z obecnym top 5;
- **nowa oferta w Twoim top 10** (ranking: spełnia warunki lub brakuje jednej cechy, wg nadwyżki
  wartości) – z linkiem, kosztem łącznie z czynszem, dzielnicą i powodami;
- **obniżka ceny ≥ 5%** oferty z top 30;
- **awaria źródła** (status `fail`) – raz, oraz raz, gdy wróci do normy.

Każda wiadomość jest wysyłana tylko raz (tabela `alerts` w bazie). Gdy zmian jest dużo naraz,
przychodzi jedna zbiorcza wiadomość.

## Uwagi

- Skrypt odpytuje strony powoli (opóźnienie w `config.json`), żeby nie obciążać serwisów. Do
  własnych poszukiwań.
- Gdy serwis zmieni strukturę strony, zobaczysz to w `Zdrowie źródeł` (i w powiadomieniu o awarii).
