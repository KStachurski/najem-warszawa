# Tracker najmu – Warszawa

**Osobisty asystent do szukania mieszkania na wynajem w Warszawie.** Zamiast codziennie przeglądać
kilka portali, dostajesz jedną stronę z listą mieszkań ułożonych od najlepiej pasujących – razem
z wyjaśnieniem *dlaczego*, mapą i ostrzeżeniami. Strona: <https://kstachurski.github.io/najem-warszawa/>.

## Co robi – w skrócie

1. **Zbiera oferty z całego rynku:** Otodom, OLX, Morizon/Gratka, nieruchomosci-online, Domiporta, Adresowo
   oraz najem instytucjonalny (LifeSpot, Vantage Rent). To samo mieszkanie wystawione w kilku miejscach
   (albo przez kilku pośredników) pokazuje jako **jedną** ofertę.
2. **Czyta ogłoszenia jak człowiek:** wyciąga z opisu łączny koszt (najem + czynsz), rok budowy, garaż i jego
   cenę, klimatyzację, balkon, kaucję, termin dostępności – także z zapisów typu „Winda: nie” czy
   „czynsz w cenie”. Gdy czegoś brakuje, pisze to wprost („do potwierdzenia”).
3. **Ogląda zdjęcia (AI):** ocenia standard wnętrza, epokę budynku (nowy / blok z PRL / kamienica),
   jasność, proporcje pokoi, czy widać klimatyzację i czy zmieści się biurko.
4. **Wycenia, ile mieszkanie jest warte *dla Ciebie*:** każda cecha to plus albo minus w zł miesięcznie
   (np. „budynek z 2024 r. +360 zł”, „prawy brzeg −350 zł”), a na karcie widać, co zaważyło najbardziej.
5. **Pilnuje ryzyk:** podejrzanie tanie oferty i serie ogłoszeń-wydmuszek, zdjęte ogłoszenia, stare
   ogłoszenia z minionym terminem, rok budowy niezgodny ze zdjęciami.
6. **Uczy się Twojego gustu:** w zakładce **„Oceń”** oceniasz mieszkania (ogólnie i – opcjonalnie – po
   częściach: lokalizacja, budynek, wnętrze, kuchnia i łazienka, układ, cena). Z tych ocen poprawiane są
   wagi modelu (`kalibracja.py`), tak by ranking coraz lepiej odpowiadał temu, co naprawdę lubisz.

## Jak korzystać ze strony

- **Dla Ciebie** – spełniają wszystkie warunki; **Warte sprawdzenia** – brakuje informacji o jednej cesze;
  **Tuż obok** – łamią jeden warunek (np. trochę ponad budżet), ale są bardzo dobre.
- Na karcie: koszt łącznie z czynszem, „wartość dla Ciebie”, najważniejsze plusy i minusy, „do potwierdzenia”.
- Statusy (zapisane / napisałem / oglądam / odpada) trzymasz w zakładce **Moje**; filtr **tylko nowoczesne**
  zostawia budynki od 2015 r.
- **Oceń** – rundy po 30 świeżych propozycji; oceny można pobrać do pliku i wczytać na innym urządzeniu
  (albo synchronizować przez prywatny Gist na GitHubie).
- Nic nie jest wysyłane do właścicieli ofert – kontakt zawsze robisz sam.

## Jak to działa technicznie

Python (biblioteka standardowa) zbiera dane i zapisuje je w SQLite (`data/rynek.db`, poza repo); GitHub Actions
uruchamia skan i publikuje statyczną stronę (`site/index.html` + `site/data.json`) na GitHub Pages.

Pliki: `tracker.py` (Otodom, OLX, analiza, zdrowie źródeł, powiadomienia, strona), `zrodla.py` (pozostałe
serwisy), `szczegoly.py` (szczegóły ofert, OpenStreetMap, model „wartość dla Ciebie”), `zdjecia.py`
(ocena zdjęć przez AI – Claude Haiku, z miesięcznym limitem kosztów), `kalibracja.py` (wagi z Twoich ocen),
`strona.html` (strona), `config.json` (kryteria, wagi i limity), `tests/` (testy, bez sieci).

Wymaga Pythona 3 (`anthropic` + `pillow` tylko do analizy zdjęć).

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

## Kalibracja z Twoich ocen

```sh
python3 kalibracja.py --plik oceny.json [--plik oceny-telefon.json]   # pokazuje proponowane wagi, nic nie zapisuje
python3 kalibracja.py --plik oceny.json --zapisz                      # zapisuje mnożniki do config.json
```

Pokazuje zgodność kolejności modelu z Twoimi ocenami oraz – dla ocen części – czy model dobrze
rozpoznaje lokalizację, budynek, wnętrze itd., czy ocenia je inaczej niż Ty.

## Jak liczone są okazje

- **Koszt** = najem + czynsz administracyjny (gdy go brak – szacunek z mediany zł/m²; łączny koszt
  podany w opisie ma pierwszeństwo; „czynsz w cenie” = bez doliczania).
- **Wartość dla Ciebie** = suma plusów i minusów cech minus cena. Cena w budżecie liczy się słabiej
  (`price_weight_under_budget`), bo tańsze nie znaczy lepsze; każda złotówka ponad budżet – w pełni.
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

`.github/workflows/skan.yml`: szybki skan co godzinę (7–23) i pełny ok. 5:40 – harmonogram GitHuba bywa
jednak zawodny, więc w praktyce skan uruchamia się też ręcznie (`gh workflow run skan.yml -f mode=quick`). Baza (`data/`) jest w cache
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
