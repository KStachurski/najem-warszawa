"""Analiza zdjęć ofert przez Claude (vision): klimatyzacja, standard wnętrza, jasność, łazienka, miejsce na biurko.

Wymaga zmiennej środowiskowej ANTHROPIC_API_KEY (w GitHub Actions: sekret repozytorium).
Bez klucza moduł nic nie robi. Wyniki są zapamiętywane w tabeli photo_ai – oferta jest analizowana ponownie tylko,
gdy poprzednia próba się nie udała (najwyżej max_retries razy) albo zmieniły się jej zdjęcia.
Każde wywołanie modelu zapisuje koszt w tabeli photo_spend; analiza staje po przekroczeniu budżetu
miesięcznego (budget_usd_month) lub na jedno uruchomienie (budget_usd_run).
"""
import base64, hashlib, io, json, os, re, time, urllib.request
from datetime import datetime, timedelta, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS photo_ai(
  id TEXT PRIMARY KEY, analyzed TEXT, model TEXT, n_images INT, result TEXT, tokens_in INT, tokens_out INT);
CREATE TABLE IF NOT EXISTS photo_spend(
  ts TEXT, id TEXT, model TEXT, tokens_in INT, tokens_out INT, cache_write INT, cache_read INT, usd REAL);
CREATE INDEX IF NOT EXISTS photo_spend_ts ON photo_spend(ts);
CREATE TABLE IF NOT EXISTS gallery(id TEXT PRIMARY KEY, urls TEXT, fetched TEXT);
"""
GALLERY_MAX = 12   # zdjęć w galerii na stronie (AI ogląda pierwsze max_images)
# kolumny dopisane później (stare bazy dostają je przez ALTER TABLE)
EXTRA_COLS = {"status": "TEXT", "reason": "TEXT", "attempts": "INT", "first_photo": "TEXT", "photos_key": "TEXT"}

# Część stała – idzie w prompt systemowy z cache_control (dla Haiku 5.5 minimum to 512 tokenów; razem
# ze schematem JSON z output_config prefiks je przekracza, a jeśli nie – cache po prostu się nie zapisze).
SYSTEM_PROMPT = """Jesteś doświadczonym agentem nieruchomości w Warszawie. Oceniasz zdjęcia jednego mieszkania na wynajem
dla najemcy, który pracuje zdalnie przy biurku 160×80 cm, szuka nowoczesnego mieszkania o standardzie apartamentowym
(„prawie luksus”) i jasnego wnętrza, prysznica zamiast wanny,
nie lubi meblościanek ani mebli w stylu PRL, a klimatyzacja jest dla niego warunkiem koniecznym.

Na podstawie WYŁĄCZNIE zdjęć oceń:
- ac: "widoczna" tylko gdy widać jednostkę klimatyzacji (split na ścianie, kasetonowa w suficie, kratka klimatyzacji kanałowej, pilot do klimy);
  "brak_na_zdjeciach" gdy widać większość pomieszczeń i nigdzie jej nie ma; "nie_wiadomo" gdy zdjęć jest za mało.
  Grzejnik, wentylator ani rekuperator to nie klimatyzacja.
- ac_evidence: krótko (do 15 słów), na którym zdjęciu i co widać – albo pusty tekst.
- interior: standard wykończenia i mebli. Oceniaj SUROWO – większość ofert na rynku to "zwykle".
  "luksusowe": wnętrze jak z katalogu architekta – spójny projekt, drogie materiały (duże płyty, kamień/spiek, fornir, mosiądz/czarna
    armatura), zabudowa na wymiar, przemyślane oświetlenie (listwy LED, lampy designerskie), nowa łazienka z prysznicem walk-in;
  "nowoczesne": wyraźnie nowe i ładne, spójne kolory, dobre meble, ale bez wysokiej klasy materiałów i projektu na wymiar;
  "zwykle": czyste i zadbane, ale typowe – meble z sieciówki bez pomysłu, przypadkowe dodatki, standard deweloperski, łazienka „jakaś”;
  "do_odswiezenia": zużyte, stare meble, starsza łazienka/kuchnia; "zle": zaniedbane.
  Jeśli wahasz się między dwiema ocenami – wybierz niższą.
- building: z jakiej epoki jest BUDYNEK – patrz na elewację, klatkę schodową, okna, balustrady balkonów, grzejniki, wysokość
  i kształt pomieszczeń, drzwi, windę: "nowy_po_2015" (nowoczesna elewacja, duże okna, szklane balustrady, nowa klatka i winda),
  "lata_2000_2014" (apartamentowiec z lat 2000., starsza „deweloperka”), "blok_prl" (wielka płyta / blok z lat 50–80:
  niskie pomieszczenia, żeberkowe grzejniki, ślepa kuchnia, lastryko lub stare płytki na klatce, typowe okna i balkony bloku),
  "kamienica" (wysokie sufity, sztukaterie, stare kamienicowe okna/klatka), "nie_wiadomo" (z tych zdjęć nie da się ocenić).
  Odnowione wnętrze w bloku z PRL to nadal "blok_prl". Jeśli wahasz się – "nie_wiadomo".
- layout: proporcje pomieszczeń (najemca woli duży salon / część dzienną, a sypialnia może być mała):
  "duzy_salon" (salon wyraźnie największy, sypialnia mała albo wnęka), "rowne" (pokoje podobnej wielkości),
  "duza_sypialnia_maly_salon" (sypialnia większa niż część dzienna albo salon to wąski aneks), "kawalerka" (jedno pomieszczenie),
  "duza_kuchnia" (kuchnia / wyspa zajmuje dużą część niewielkiego mieszkania kosztem salonu), "nie_wiadomo".
  Rzut mieszkania (jeśli jest) jest tu najlepszym źródłem. Najemca woli zwartą kuchnię, wyspa w małym mieszkaniu to minus.
- brightness: ilość światła dziennego i wielkość okien.
- wall_unit: czy jest meblościanka / ciężkie meble w stylu PRL.
- bathroom: co widać w łazience.
- desk: czy zmieści się biurko 160×80 z krzesłem bez przemeblowania (tak_w_salonie / tak_w_sypialni / ciasno / nie / nie_wiadomo).
  Rzut mieszkania (jeśli jest) pomaga ocenić wymiary pokoi.
- sleep_area: gdzie stoi łóżko. "osobny_pokoj" (sypialnia za ścianą z drzwiami), "oddzielone" (łóżko we wnęce, za ścianką,
  przesuwnymi drzwiami, szklaną ścianką, regałem-przegrodą albo na antresoli – wyraźnie oddzielone od części dziennej),
  "w_salonie" (łóżko albo rozkładana kanapa do spania stoi w tym samym otwartym pomieszczeniu co część dzienna),
  "nie_wiadomo" (nie widać łóżka albo nie da się ocenić).
- washer: "widoczna" gdy widać pralkę albo pralko-suszarkę; inaczej "nie_widac".
- dryer: "widoczna" gdy widać suszarkę bębnową, pralko-suszarkę albo kolumnę pralka + suszarka; suszarka na pranie
  (stojak) i do włosów się nie liczą; inaczej "nie_widac".
- view: widok z okien / balkonu, tylko jeśli widać go na zdjęciach. "wyjatkowy" (panorama miasta z wysoka, Wisła,
  duży park, skyline), "dobry" (otwarta przestrzeń, zieleń, daleki widok), "zwykly" (podwórko, sąsiednie bloki w rozsądnej
  odległości), "slaby" (okno na ścianę sąsiada / bardzo blisko innego budynku, parter na chodnik), "nie_widac".
- renders_only: true, jeśli zdjęcia to wizualizacje 3D, a nie prawdziwe zdjęcia.
- red_flags: tylko FIZYCZNE usterki lub wady widoczne na zdjęciach (np. wilgoć, grzyb, pęknięcia, odpadający tynk, uszkodzone płytki,
  okno na ścianę sąsiada). NIE wpisuj tu braku klimatyzacji, braku zdjęć jakiegoś pomieszczenia ani meblościanki – te rzeczy mają
  swoje pola. Pusta lista, jeśli brak usterek; najwyżej 5 pozycji, każda w kilku słowach.
- summary: 1–2 zdania po polsku dla najemcy, konkretnie (co widać, co dobre, co słabe).
Nie zgaduj – jeśli czegoś nie widać, wybierz odpowiedź „nie wiadomo” / „nie_widac”. Odpowiadaj zwięźle."""

# część zmienna – po zdjęciach, w wiadomości użytkownika
OFFER_PROMPT = """Ogłoszenie: {title}
Metraż: {area} m², pokoje: {rooms}.
Oceń zdjęcia powyżej ({n} szt.)."""

# zgodność wstecz (stary pojedynczy prompt)
PROMPT = SYSTEM_PROMPT

# gust najemcy – z wywiadu i ocen „Wnętrze” (config.json → photos.taste); dopisywany do instrukcji
TASTE_DEFAULT = """GUST NAJEMCY (pole taste 1–10 = jak bardzo to wnętrze trafi w JEGO gust, nie ogólny standard):
Lubi: jasne ciepłe drewno (parkiet, dąb), ciemną elegancję (grafit, czerń, mosiądz, kamień/spiek), hotelowy minimalizm
(gładkie fronty, zabudowa na wymiar, nic zbędnego), ciepłe przemyślane oświetlenie, materiały z charakterem (marmur, lastryko,
beton architektoniczny), prysznic walk-in, spójny projekt „jak od architekta”.
Nie lubi: „deweloperki” bez charakteru (białe ściany + białe fronty + szare panele, pusto, przypadkowe meble), dziwnych kolorów
i dodatków (bordowe/zielone fronty, krzykliwe płytki, ozdóbki), starych łazienek i kuchni, wanny, ciemnych wnętrz z małymi
oknami, szaf lustrzanych i tanich mebli z sieciówki, kuchni/wyspy zabierającej salon w małym mieszkaniu.
Skala: 9–10 = zachwyci go, 7–8 = podoba się, 5–6 = poprawne, ale bez wyrazu, 3–4 = nie w jego guście, 1–2 = odrzuci.
Typowe nowe mieszkanie z białą kuchnią i szarymi panelami to najwyżej 5. taste_why: do 15 słów, konkretnie (co widać)."""


def system_prompt(cfg=None):
    t = ((cfg or {}).get("taste") or {})
    if not t.get("enabled"):
        return SYSTEM_PROMPT
    ex = "\n".join(f"- {'PODOBAŁO SIĘ' if e.get('ok') else 'NIE PODOBAŁO SIĘ'}: {e['opis']}" for e in t.get("examples") or [])
    return SYSTEM_PROMPT + "\n\n" + (t.get("text") or TASTE_DEFAULT) + (f"\nPrzykłady jego ocen (opisy wnętrz):\n{ex}" if ex else "")

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ac": {"type": "string", "enum": ["widoczna", "brak_na_zdjeciach", "nie_wiadomo"]},
        "ac_evidence": {"type": "string"},
        "interior": {"type": "string", "enum": ["luksusowe", "nowoczesne", "zwykle", "do_odswiezenia", "zle"]},
        "building": {"type": "string", "enum": ["nowy_po_2015", "lata_2000_2014", "blok_prl", "kamienica", "nie_wiadomo"]},
        "taste": {"type": "integer"},
        "taste_why": {"type": "string"},
        "layout": {"type": "string", "enum": ["duzy_salon", "rowne", "duza_sypialnia_maly_salon", "duza_kuchnia", "kawalerka", "nie_wiadomo"]},
        "brightness": {"type": "string", "enum": ["bardzo_jasne", "jasne", "srednie", "ciemne"]},
        "wall_unit": {"type": "boolean"},
        "bathroom": {"type": "string", "enum": ["prysznic", "wanna", "wanna_i_prysznic", "nie_widac"]},
        "desk": {"type": "string", "enum": ["tak_w_salonie", "tak_w_sypialni", "ciasno", "nie", "nie_wiadomo"]},
        "sleep_area": {"type": "string", "enum": ["osobny_pokoj", "oddzielone", "w_salonie", "nie_wiadomo"]},
        "washer": {"type": "string", "enum": ["widoczna", "nie_widac"]},
        "dryer": {"type": "string", "enum": ["widoczna", "nie_widac"]},
        "view": {"type": "string", "enum": ["wyjatkowy", "dobry", "zwykly", "slaby", "nie_widac"]},
        "renders_only": {"type": "boolean"},
        "red_flags": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["ac", "ac_evidence", "interior", "taste", "taste_why", "building", "layout", "brightness", "wall_unit", "bathroom", "desk",
                 "sleep_area", "washer", "dryer", "view", "renders_only", "red_flags", "summary"],
    "additionalProperties": False,
}

ICONS = re.compile(r"icon|logo|favicon|placeholder|avatar|blog|banner|sprite|static/img", re.I)

# Limity odpowiedzi. Haiku 5.5 domyślnie myśli (adaptive), a myślenie liczy się do max_tokens – stąd zapas.
# Druga próba (po stop_reason=max_tokens) ma większy limit i wyłączone myślenie (dozwolone przy effort ≤ high),
# więc cały budżet idzie na JSON. Oba limity < ~21 tys., żeby SDK nie wymagał streamingu.
MAX_TOKENS = 12000
MAX_TOKENS_RETRY = 20000

DEFAULT_PRICE = {"in": 0.10, "out": 0.50}


def ensure(c):
    c.executescript(SCHEMA)
    have = {row[1] for row in c.execute("PRAGMA table_info(photo_ai)")}
    for col, typ in EXTRA_COLS.items():
        if col not in have:
            c.execute(f"ALTER TABLE photo_ai ADD COLUMN {col} {typ}")
    # jednorazowo: Adresowo – zdjęcia z literami w identyfikatorze były odrzucane („nie udało się pobrać żadnego zdjęcia”);
    # skasuj nieudane próby i puste galerie, żeby oferty dostały ocenę AI
    c.execute("CREATE TABLE IF NOT EXISTS fixes(name TEXT PRIMARY KEY, ts TEXT)")
    if not c.execute("SELECT 1 FROM fixes WHERE name='adresowo_photo_ids'").fetchone():
        c.execute("DELETE FROM photo_ai WHERE id LIKE 'adresowo:%' AND result IS NULL")
        c.execute("DELETE FROM gallery WHERE id LIKE 'adresowo:%' AND (urls IS NULL OR urls IN ('', '[]'))")
        c.execute("INSERT INTO fixes VALUES('adresowo_photo_ids', datetime('now'))")
    # jednorazowo: przenieś koszty starych analiz do rejestru wydatków (żeby suma miesięczna była prawdziwa)
    if not c.execute("SELECT 1 FROM photo_spend LIMIT 1").fetchone():
        rows = c.execute("SELECT id, analyzed, model, tokens_in, tokens_out FROM photo_ai "
                         "WHERE analyzed IS NOT NULL AND (tokens_in > 0 OR tokens_out > 0)").fetchall()
        for pid, ts, model, ti, to in rows:
            c.execute("INSERT INTO photo_spend VALUES(?,?,?,?,?,?,?,?)",
                      (ts, pid, model, ti or 0, to or 0, 0, 0, cost_usd(ti or 0, to or 0, 0, 0, {})))


# ---------------------------------------------------------------- koszty i budżet
def prices(cfg):
    p = {**DEFAULT_PRICE, **((cfg or {}).get("price_per_mtok") or {})}
    p.setdefault("cache_write", p["in"] * 1.25)   # zapis do cache 5 min = 1,25× ceny wejścia
    p.setdefault("cache_read", p["in"] * 0.10)    # odczyt z cache = 0,1× ceny wejścia
    return p


def cost_usd(tin, tout, cw, cr, cfg):
    p = prices(cfg)
    return (tin * p["in"] + tout * p["out"] + cw * p["cache_write"] + cr * p["cache_read"]) / 1e6


def month_start(now=None):
    now = now or datetime.now(timezone.utc)
    return now.strftime("%Y-%m-01")


def month_spend(c, now=None):
    """Wydatki (USD) od początku bieżącego miesiąca kalendarzowego (UTC)."""
    row = c.execute("SELECT COALESCE(SUM(usd), 0) FROM photo_spend WHERE ts >= ?", (month_start(now),)).fetchone()
    return float(row[0] or 0)


def record_spend(c, pid, model, u, cfg):
    usd = cost_usd(u["in"], u["out"], u["cw"], u["cr"], cfg)
    c.execute("INSERT INTO photo_spend VALUES(?,?,?,?,?,?,?,?)",
              (_now(), pid, model, u["in"], u["out"], u["cw"], u["cr"], usd))
    return usd


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _usage(resp):
    u = getattr(resp, "usage", None)
    g = lambda k: int(getattr(u, k, 0) or 0) if u is not None else 0
    return {"in": g("input_tokens"), "out": g("output_tokens"),
            "cw": g("cache_creation_input_tokens"), "cr": g("cache_read_input_tokens")}


def _add(a, b):
    return {k: a[k] + b[k] for k in a}


ZERO = {"in": 0, "out": 0, "cw": 0, "cr": 0}


# ---------------------------------------------------------------- polityka ponownej analizy
def norm_url(u):
    """Adres bez parametrów zapytania i rozmiaru – żeby podpisane/skalowane warianty tego samego zdjęcia były równe."""
    if not u:
        return ""
    u = str(u).split("?")[0].split("#")[0].replace(":443", "")
    return re.sub(r";s=\d+x\d+.*$", "", u)


def photos_key(urls):
    return hashlib.sha1("\n".join(sorted(norm_url(u) for u in urls)).encode()).hexdigest()[:16]


def plan(c, candidates, cfg, limit):
    """Lista (oferta, powód) do analizy: nowe, ze zmienionymi zdjęciami, nieudane (z limitem prób)."""
    max_retries = int(cfg.get("max_retries", 2))
    redo_days = float(cfg.get("reanalyze_days", 7))
    prev = {row[0]: row for row in c.execute(
        "SELECT id, result, status, attempts, first_photo, analyzed FROM photo_ai")}
    cutoff = (datetime.now(timezone.utc) - timedelta(days=redo_days)).isoformat(timespec="seconds")
    fresh, retry = [], []
    for r in sorted(candidates, key=lambda r: -(r.get("surplus") or 0)):
        p = prev.get(r["id"])
        if p is None:
            fresh.append((r, "nowa"))
            continue
        _, result, status, attempts, first_photo, analyzed = p
        changed = bool(r.get("photo") and first_photo and norm_url(r["photo"]) != norm_url(first_photo))
        if changed and (analyzed or "") < cutoff:
            fresh.append((r, "zmienione zdjęcia"))
        elif result is None and status != "refusal" and (attempts if attempts is not None else 1) <= max_retries:
            retry.append((r, "ponowna próba"))
    # nowa (surowsza) skala wnętrz: przelicz wyniki ze starą skalą – tylko czołówka, najlepsi najpierw
    # oferty bez roku budowy najpierw (epoka budynku ze zdjęć decyduje, czy je pokazać), potem czołówka
    ranked = sorted(candidates, key=lambda r: -(r.get("surplus") or 0))
    top = int(cfg.get("rescale_top", 0))
    pick = ([r for r in ranked if not r.get("year")] + ranked[:top]) if top else []
    rescale, seen = [], set()
    for r in pick:
        p = prev.get(r["id"])
        if r["id"] in seen or not (p and p[1] and old_scale(p[1])) or (p[3] or 0) > int(cfg.get("max_retries", 2)):
            continue
        seen.add(r["id"])
        rescale.append((r, "nowa skala wnętrz"))
    # kawalerki ocenione przed 12.12: czy łóżko jest oddzielone od salonu (decyduje, czy w ogóle je pokazać)
    for r in ranked:
        p = prev.get(r["id"])
        if r.get("rooms") == 1 and r["id"] not in seen and p and p[1] and needs_studio_check(p[1]) \
                and (p[3] or 0) <= int(cfg.get("max_retries", 2)):
            seen.add(r["id"])
            rescale.append((r, STUDIO_REDO))
    return (fresh + retry + rescale)[:limit]


STUDIO_REDO = "kawalerka: czy łóżko oddzielone"


def needs_studio_check(result_json):
    try:
        return "sleep_area" not in json.loads(result_json)
    except (ValueError, AttributeError, TypeError):
        return False


TASTE_ON = False   # ustawiane w run() z config.photos.taste.enabled
NEW_INTERIORS = {"luksusowe", "nowoczesne", "zwykle", "do_odswiezenia", "zle"}


def old_scale(result_json):
    try:
        res = json.loads(result_json)
        return res.get("interior") not in NEW_INTERIORS or "building" not in res or (TASTE_ON and "taste" not in res)
    except (ValueError, AttributeError):
        return False


def save(c, r, model, nimg, res, u, status, reason, urls, attempts):
    c.execute("INSERT OR REPLACE INTO photo_ai(id, analyzed, model, n_images, result, tokens_in, tokens_out, "
              "status, reason, attempts, first_photo, photos_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (r["id"], _now(), model, nimg, json.dumps(res, ensure_ascii=False) if res else None,
               u["in"] + u["cw"] + u["cr"], u["out"], status, reason, attempts,
               r.get("photo") or (urls[0] if urls else None), photos_key(urls) if urls else None))


# ---------------------------------------------------------------- adresy zdjęć z różnych serwisów
def image_urls(fetch, r, limit):
    if r["source"] == "gratka":   # zdjęcia z API (strona to aplikacja JS)
        import zrodla
        return zrodla.gratka_photos(zrodla.gratka_property(r["url"]))[:limit]
    t = fetch(r["url"]) or ""
    src = r["source"]
    urls = []
    if src == "otodom":
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
        ad = (json.loads(m.group(1))["props"]["pageProps"] or {}).get("ad") if m else None
        imgs = (ad or {}).get("images") or []
        rooms = [i["url"] for i in imgs if i.get("url") and not i.get("isFloorPlan") and not i.get("isExterior")]
        plans = [i["url"] for i in imgs if i.get("url") and i.get("isFloorPlan")]
        urls = rooms[: limit - 1] + plans[:1] if plans else rooms[:limit]
    elif src == "olx":
        ids = list(dict.fromkeys(re.findall(r"apollo\.olxcdn\.com(?::443)?/v1/files/([a-z0-9]+-PL)/image", t)))
        urls = [f"https://ireland.apollo.olxcdn.com/v1/files/{i}/image;s=1000x0" for i in ids]
    elif src == "morizon":
        import zrodla
        ph = zrodla.find_key(zrodla.nuxt(t), "photos") or {}
        for p in ph.get("photos") or []:
            try:
                urls.append(base64.b64decode(p["id"] + "==").decode())
            except (ValueError, KeyError, TypeError):
                pass
    else:
        pats = {
            "nieruchomosci-online": r"https://i\.st-nieruchomosci-online\.pl/[a-z0-9]+/[^\"'\s<>]+?\.jpg",
            "domiporta": r"https://galeria\.domiporta\.pl/pictures/big/[^\"'\s<>]+?\.jpg",
            "adresowo": r"https://s\d\.adresowa\.pl/oi/[^\"'\s<>]+?_xbig[^\"'\s<>]*?\.jpg",
            "sprzedajemy": r"https://thumbs\.img-sprzedajemy\.pl/1000x901c/[^\"'\s<>]+?\.jpg",
            "szybko": r"https://mediaproxy\.szybko\.pl/1180x600/photo/asset/[^\"'\s<>]+",
            "domplace": r"https://domplace\.pl/api/uploads/listings/\d+/[^\"'\s<>\\]+?\.(?:webp|jpe?g|png)",
            "mapawynajmu": r"https://warsawlease\.s3[^\"'\s<>\\)]+?/announcements/\d+/[^\"'\s<>\\)]+?\.(?:png|jpe?g|webp)",
            "lett": r"https://hamiltonmay\.s3\.amazonaws\.com/[^\"'\s<>\\)%]+?\.(?:jpe?g|webp|png)",
        }
        found = re.findall(pats.get(src, r"https://[^\"'\s<>\\]+?\.(?:jpe?g|webp)"), t)
        if src in ("domplace", "mapawynajmu"):   # tylko zdjęcia tej oferty (na stronie są też kafelki innych)
            oid = r["id"].split(":", 1)[1]
            found = [u for u in found if f"/{oid}/" in u]
        if src == "adresowo":  # to samo zdjęcie w kilku nazwach – zostaw jedno na identyfikator
            seen, uniq = set(), []
            for u in found:
                k = re.search(r"/([0-9a-z]+_[0-9a-z]{4})_xbig", u)
                if k and k.group(1) not in seen:
                    seen.add(k.group(1)); uniq.append(u)
            found = uniq
        urls = [u for u in found if not ICONS.search(u)]
    urls = list(dict.fromkeys(urls))
    return urls[:limit]


def save_gallery(c, id_, urls):
    if urls:
        c.execute("INSERT OR REPLACE INTO gallery(id, urls, fetched) VALUES(?,?,?)",
                  (id_, json.dumps(urls[:GALLERY_MAX]), _now()))


def gallery(c):
    """id -> lista adresów zdjęć (galeria na stronie)."""
    ensure(c)
    return {i: json.loads(u) for i, u in c.execute("SELECT id, urls FROM gallery") if u}


def fill_gallery(c, rows, fetch, minutes=8, max_age_days=5, delay=0.6):
    """Adresy zdjęć do galerii dla ofert na liście (bez AI – samo pobranie strony ogłoszenia). Najlepsze najpierw."""
    ensure(c)
    old = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat(timespec="seconds")
    have = {i for (i,) in c.execute("SELECT id FROM gallery WHERE fetched >= ?", (old,))}
    todo = [r for r in sorted(rows, key=lambda r: -(r.get("surplus") or 0)) if r["id"] not in have and r.get("url")]
    t0, n, fails = time.time(), 0, {}
    for r in todo:
        if time.time() - t0 > minutes * 60:
            break
        if fails.get(r["source"], 0) >= 3:   # serwis blokuje / nie odpowiada – nie marnuj czasu na kolejne jego oferty
            continue
        try:
            urls = image_urls(fetch, r, GALLERY_MAX)
        except Exception as e:   # zmiana układu strony itp. – galeria to dodatek, nie przerywamy skanu
            print(f"  ! galeria {r['id']}: {type(e).__name__}: {e}")
            continue
        if urls:
            save_gallery(c, r["id"], urls); n += 1; fails[r["source"]] = 0
        else:
            fails[r["source"]] = fails.get(r["source"], 0) + 1
        if n % 25 == 0:
            c.commit()
        time.sleep(delay)
    c.commit()
    print(f"Galeria: zapisano zdjęcia {n} ofert (do zrobienia było {len(todo)})")


def fetch_bytes(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"})
    return urllib.request.urlopen(req, timeout=30).read()


def shrink(data, max_px=768):
    """Zmniejsza zdjęcie do max_px (dłuższy bok), jeśli jest Pillow. Zwraca (bajty, mime, (szer, wys) | None).

    Koszt obrazu to ok. szer×wys/750 tokenów: 1024×768 ≈ 1050, 768×576 ≈ 590 – przy 8 zdjęciach to ~3,7 tys.
    tokenów mniej na ofertę, a klimatyzator, meblościanka czy wanna są nadal dobrze widoczne."""
    try:
        from PIL import Image
    except ImportError:
        kind = "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
        return data, kind, None
    im = Image.open(io.BytesIO(data))
    size = im.size
    im = im.convert("RGB")
    im.thumbnail((max_px, max_px))
    out = io.BytesIO()
    im.save(out, "JPEG", quality=80)
    return out.getvalue(), "image/jpeg", size


def download(url, max_px=768):
    """Pobiera zdjęcie i (jeśli jest Pillow) zmniejsza je do max_px – mniej tokenów, ta sama informacja."""
    data, mime, _ = shrink(fetch_bytes(url), max_px)
    return data, mime


def not_a_photo(size, min_px=200):
    """Ikony, logotypy, banery: bardzo małe albo bardzo wydłużone obrazki. Rzuty mieszkań przechodzą (są przydatne)."""
    if not size:
        return False
    w, h = size
    return min(w, h) < min_px or max(w, h) / max(min(w, h), 1) > 3.2


def prepare_images(urls, cfg, getter=None):
    """Pobiera, zmniejsza, odrzuca nie-zdjęcia i duplikaty. Zwraca listę bloków image dla API."""
    getter = getter or fetch_bytes
    max_px = int(cfg.get("max_px", 768))
    blocks, seen_url, seen_raw, seen_out = [], set(), set(), set()
    for u in urls:
        nu = norm_url(u)
        if nu in seen_url:
            continue
        seen_url.add(nu)
        try:
            raw = getter(u)
        except Exception as e:
            print(f"    ! zdjęcie {u[:60]}: {e}")
            continue
        h = hashlib.sha1(raw).digest()
        if h in seen_raw:
            continue
        seen_raw.add(h)
        try:
            data, mime, size = shrink(raw, max_px)
        except Exception as e:  # uszkodzony plik / nie-obraz
            print(f"    ! zdjęcie {u[:60]}: {type(e).__name__}")
            continue
        if not_a_photo(size, int(cfg.get("min_px", 200))) or len(data) > 4_500_000:
            continue
        h2 = hashlib.sha1(data).digest()  # to samo zdjęcie w dwóch rozdzielczościach daje często ten sam wynik
        if h2 in seen_out:
            continue
        seen_out.add(h2)
        blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                    "data": base64.standard_b64encode(data).decode()}})
    return blocks


# ---------------------------------------------------------------- wywołanie modelu
def _request(client, model, cfg, content, retry):
    kw = dict(
        model=model,
        max_tokens=int(cfg.get("max_tokens_retry", MAX_TOKENS_RETRY) if retry else cfg.get("max_tokens", MAX_TOKENS)),
        system=[{"type": "text", "text": system_prompt(cfg), "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": cfg.get("effort", "low"),
                       "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        messages=[{"role": "user", "content": content}],
    )
    if retry:  # po ucięciu: bez myślenia, cały limit na odpowiedź (Haiku 5.5 pozwala na to przy effort ≤ high)
        kw["thinking"] = {"type": "disabled"}
    return client.messages.create(**kw)


def analyze_one(client, model, r, urls, cfg=None, images=None):
    """Zwraca (wynik | None, liczba zdjęć, zużycie tokenów, status, powód).

    status: ok / refusal / max_tokens / no_images / bad_json."""
    cfg = cfg or {}
    images = prepare_images(urls, cfg) if images is None else images
    if not images:
        return None, 0, dict(ZERO), "no_images", "nie udało się pobrać żadnego zdjęcia"
    text = OFFER_PROMPT.format(title=r.get("title"), area=r.get("area"), rooms=r.get("rooms"), n=len(images))
    content = images + [{"type": "text", "text": text}]
    usage = dict(ZERO)
    for attempt in (0, 1):
        resp = _request(client, model, cfg, content, retry=attempt == 1)
        usage = _add(usage, _usage(resp))
        if resp.stop_reason == "refusal":
            sd = getattr(resp, "stop_details", None)
            cat = getattr(sd, "category", None) if sd else None
            print(f"    ! {r['id']}: model odmówił oceny (kategoria: {cat or 'brak'}) – zapisuję bez wyniku")
            return None, len(images), usage, "refusal", f"odmowa: {cat or 'brak kategorii'}"
        if resp.stop_reason == "max_tokens":
            if attempt == 0:
                print(f"    ! {r['id']}: stop_reason=max_tokens – ponawiam z większym limitem, bez myślenia")
                continue
            print(f"    ! {r['id']}: stop_reason=max_tokens także w drugiej próbie")
            return None, len(images), usage, "max_tokens", "odpowiedź ucięta (max_tokens) dwukrotnie"
        out = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        try:
            res = json.loads(out) if out else None
        except ValueError:
            res = None
        if not res:
            return None, len(images), usage, "bad_json", f"brak poprawnego JSON (stop_reason={resp.stop_reason})"
        return res, len(images), usage, "ok", None
    return None, len(images), usage, "max_tokens", "odpowiedź ucięta"  # nieosiągalne


def run(c, candidates, fetch, cfg, limit, client=None):
    """Analizuje zdjęcia kandydatów (najlepsi wg rankingu najpierw) w granicach budżetu."""
    ensure(c)
    global TASTE_ON
    TASTE_ON = bool((cfg.get("taste") or {}).get("enabled"))
    if not cfg.get("enabled"):
        return
    try:
        import anthropic
    except ImportError:
        print("Zdjęcia: brak biblioteki anthropic (pip install anthropic) – pomijam")
        return
    if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("Zdjęcia: brak ANTHROPIC_API_KEY – pomijam analizę zdjęć")
        return
    budget_month = float(cfg.get("budget_usd_month", 7.0))
    budget_run = float(cfg.get("budget_usd_run", 1.5))
    spent_month = month_spend(c)
    if spent_month >= budget_month:
        print(f"Zdjęcia: budżet miesięczny wyczerpany ({spent_month:.3f} $ z {budget_month:.2f} $) – pomijam analizę")
        return
    todo = plan(c, candidates, cfg, limit)
    if not todo:
        return
    prev = {row[0]: row for row in c.execute("SELECT id, attempts, photos_key, status, result FROM photo_ai")}
    client = client or anthropic.Anthropic()
    model = cfg.get("model", "claude-haiku-5-5")
    tin = tout = n = 0
    spent_run = 0.0
    est_next = float(cfg.get("est_usd_offer", 0.002))  # zapas na kolejną ofertę, póki nie znamy średniej
    stop = None
    print(f"Zdjęcia: analizuję do {len(todo)} ofert modelem {model} "
          f"(budżet: miesiąc {spent_month:.3f}/{budget_month:.2f} $, uruchomienie {budget_run:.2f} $)")
    for r, why in todo:
        if spent_month + est_next > budget_month:
            stop = f"budżet miesięczny ({spent_month:.3f} $ z {budget_month:.2f} $)"
            break
        if spent_run + est_next > budget_run:
            stop = f"budżet na uruchomienie ({spent_run:.3f} $ z {budget_run:.2f} $)"
            break
        p = prev.get(r["id"])
        base_attempts = 0 if (p is None or why == "zmienione zdjęcia") else (p[1] if p[1] is not None else 1)
        urls, u = [], dict(ZERO)
        try:
            all_urls = image_urls(fetch, r, max(GALLERY_MAX, cfg.get("max_images", 8)))
            save_gallery(c, r["id"], all_urls)
            urls = all_urls[:cfg.get("max_images", 8)]
            if why == "zmienione zdjęcia" and p is not None and urls and p[2] == photos_key(urls):
                # adres miniatury się zmienił, ale zestaw zdjęć ten sam – nie płacimy drugi raz
                c.execute("UPDATE photo_ai SET first_photo=? WHERE id=?", (r.get("photo"), r["id"]))
                continue
            res, nimg, u, status, reason = analyze_one(client, model, r, urls, cfg)
        except anthropic.RateLimitError:
            print("  ! limit zapytań – kończę na teraz, reszta w następnym uruchomieniu")
            break
        except anthropic.APIStatusError as e:
            print(f"  ! {r['id']}: API {e.status_code}: {str(e)[:120]}")
            if e.status_code in (401, 403):
                break
            if e.status_code >= 500:  # chwilowa awaria – nie liczymy próby
                continue
            res, nimg, status, reason = None, 0, "error", f"API {e.status_code}"
        except anthropic.APIConnectionError as e:
            print(f"  ! {r['id']}: połączenie: {e}")
            continue
        except Exception as e:
            print(f"  ! {r['id']}: {type(e).__name__}: {e}")
            res, nimg, status, reason = None, 0, "error", f"{type(e).__name__}: {str(e)[:100]}"
        if any(u.values()):
            usd = record_spend(c, r["id"], model, u, cfg)
            spent_run += usd
            spent_month += usd
        tin += u["in"] + u["cw"] + u["cr"]; tout += u["out"]
        attempts = 0 if status == "ok" else base_attempts + 1
        if status not in ("ok", "refusal") and attempts > int(cfg.get("max_retries", 2)):
            print(f"    {r['id']}: {reason} – wyczerpany limit prób ({attempts})")
        if status != "ok" and why in ("zmienione zdjęcia", "nowa skala wnętrz", STUDIO_REDO) and p is not None and p[4]:
            # nowa analiza się nie udała – zostaw poprzedni wynik, tylko zapamiętaj nowe zdjęcie
            print(f"    {r['id']}: ponowna analiza nieudana ({reason}) – zostawiam poprzedni wynik")
            c.execute("UPDATE photo_ai SET first_photo=?, attempts=? WHERE id=?",
                      (r.get("photo"), attempts if why in ("nowa skala wnętrz", STUDIO_REDO) else p[1], r["id"]))
        else:
            save(c, r, model, nimg, res, u, status, reason, urls, attempts)
        n += 1
        est_next = max(spent_run / n * 1.5, 0.0005)
        if n % 20 == 0:
            c.commit()
            print(f"  {n}/{len(todo)}")
        time.sleep(cfg.get("delay_seconds", 0.5))
    c.commit()
    if stop:
        print(f"Zdjęcia: STOP – osiągnięty {stop}; reszta w kolejnym uruchomieniu")
    cost = spent_run
    print(f"Zdjęcia: przeanalizowano {n} ofert, tokeny {tin} wej. / {tout} wyj., koszt ok. {cost:.3f} $"
          f" (w tym miesiącu ok. {spent_month:.3f} $ z {budget_month:.2f} $)")


# ---------------------------------------------------------------- wynik → model wartości
def apply(r, res, W):
    """Przenosi ocenę zdjęć na cechy oferty i składnik wartości (zł/mies.)."""
    if not res:
        return
    r["photo"] = r.get("photo")
    r["photo_ai"] = res
    if res["ac"] == "widoczna":
        r["ac"] = 1
    if res.get("washer") == "widoczna":   # starsze analizy nie mają pól washer / dryer / sleep_area
        r["washer"] = 1
    if res.get("dryer") == "widoczna":
        r["dryer"] = 1
    if res.get("sleep_area"):
        r["sleep_area"] = res["sleep_area"]
    if res.get("view"):
        r["view"] = res["view"]
    if res["bathroom"] == "prysznic" or res["bathroom"] == "wanna_i_prysznic":
        r["shower"], r["bath"] = 1, 0
    elif res["bathroom"] == "wanna":
        r["shower"], r["bath"] = 0, 1
    pv = W.get("photo_values", {})
    q = pv.get("interior", {}).get(res["interior"], 0) + pv.get("brightness", {}).get(res["brightness"], 0)
    if res["wall_unit"]:
        q += pv.get("wall_unit", -300)
    q += pv.get("desk", {}).get(res["desk"], 0)
    q += pv.get("layout", {}).get(res.get("layout"), 0)   # starsze analizy nie mają tego pola
    if isinstance(res.get("taste"), int):   # gust najemcy 1–10 (5,5 = neutralnie); schemat nie wymusza zakresu
        res["taste"] = max(1, min(10, res["taste"]))
        q += round((res["taste"] - 5.5) * pv.get("taste_per_point", 0))
    if res["renders_only"]:
        q += pv.get("renders_only", -100)
    q += pv.get("red_flag", -100) * min(len(res["red_flags"]), 3)
    r["photo_quality"] = q
    labels = {"luksusowe": "luksusowe", "nowoczesne": "nowoczesne", "zwykle": "zwykłe",
              "designerskie": "designerskie", "dobre": "dobre", "przecietne": "przeciętne",
              "do_odswiezenia": "do odświeżenia", "zle": "zaniedbane"}
    lay = {"duzy_salon": ", duży salon", "duza_sypialnia_maly_salon": ", mały salon", "duza_kuchnia": ", kuchnia kosztem salonu"}.get(res.get("layout"), "")
    tst = f", w Twoim guście {res['taste']}/10" if isinstance(res.get("taste"), int) else ""
    r["photo_quality_txt"] = f"Zdjęcia: wnętrze {labels[res['interior']]}{tst}, {res['brightness'].replace('_', ' ')}{lay}" \
        + (", meblościanka" if res["wall_unit"] else "") \
        + (", biurko: " + res["desk"].replace("_", " ") if res["desk"] not in ("tak_w_salonie", "tak_w_sypialni", "nie_wiadomo") else "")


# ---------------------------------------------------------------- druga opinia mocniejszego modelu (czołówka)
SECOND_SCHEMA = {
    "type": "object",
    "properties": {
        "interior": {"type": "string", "enum": ["luksusowe", "nowoczesne", "zwykle", "do_odswiezenia", "zle"]},
        "taste": {"type": "integer"},
        "building": {"type": "string", "enum": ["nowy_po_2015", "lata_2000_2014", "blok_prl", "kamienica", "nie_wiadomo"]},
        "layout": {"type": "string", "enum": ["duzy_salon", "rowne", "duza_sypialnia_maly_salon", "duza_kuchnia", "kawalerka", "nie_wiadomo"]},
        "verdict": {"type": "string", "enum": ["swietne", "dobre", "srednie", "slabe"]},
        "why": {"type": "string"},
    },
    "required": ["interior", "taste", "building", "layout", "verdict", "why"],
    "additionalProperties": False,
}
SECOND_TEXT = """Ogłoszenie: {title}
Metraż: {area} m², pokoje: {rooms}. Na zdjęciach ({n} szt.) oceń mieszkanie jako DRUGA, dokładniejsza opinia:
interior, taste (gust najemcy 1–10), building, layout jak w instrukcji; verdict = czy warto jechać obejrzeć
(swietne / dobre / srednie / slabe); why = 1–2 zdania po polsku: co przesądza (konkretnie, co widać)."""


def ensure2(c):
    c.execute("CREATE TABLE IF NOT EXISTS photo_ai2(id TEXT PRIMARY KEY, analyzed TEXT, model TEXT, result TEXT)")


def second_opinions(c):
    ensure2(c)
    out = {}
    for i, m, res in c.execute("SELECT id, model, result FROM photo_ai2 WHERE result IS NOT NULL"):
        try:
            out[i] = {**json.loads(res), "model": m}
        except ValueError:
            pass
    return out


def run_second(c, rows, cfg, client=None, getter=None):
    """Mocniejszy model (np. Sonnet) dla czołówki: najlepsze wg rankingu bez drugiej opinii (albo starszej niż N dni).
    Budżet: ten sam miesięczny limit co zdjęcia + osobny limit na uruchomienie. Zwraca liczbę ocenionych ofert."""
    sc = cfg.get("second") or {}
    if not sc.get("enabled"):
        return 0
    ensure(c); ensure2(c)
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return 0
    if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
        print("Druga opinia: brak ANTHROPIC_API_KEY – pomijam")
        return 0
    model = sc.get("model", "claude-sonnet-5-5")
    pcfg = {**cfg, "price_per_mtok": sc.get("price_per_mtok") or {"in": 2.0, "out": 10.0}}
    budget_month = float(cfg.get("budget_usd_month", 7.0))
    budget_run = float(sc.get("budget_usd_run", 0.6))
    redo = (datetime.now(timezone.utc) - timedelta(days=float(sc.get("redo_days", 21)))).isoformat(timespec="seconds")
    done = {i for (i,) in c.execute("SELECT id FROM photo_ai2 WHERE analyzed >= ?", (redo,))}
    gal = gallery(c)
    top = sorted(rows, key=lambda r: -(r.get("surplus") or 0))[:int(sc.get("top", 40))]
    todo = [r for r in top if r["id"] not in done and gal.get(r["id"])]
    if not todo:
        return 0
    client = client or __import__("anthropic").Anthropic()
    spent_month, spent_run, n = month_spend(c), 0.0, 0
    est = float(sc.get("est_usd_offer", 0.03))
    print(f"Druga opinia ({model}): do {len(todo)} ofert z czołówki (budżet: miesiąc {spent_month:.3f}/{budget_month:.2f} $, uruchomienie {budget_run:.2f} $)")
    for r in todo:
        if spent_month + est > budget_month or spent_run + est > budget_run:
            print("Druga opinia: STOP – limit budżetu; reszta w kolejnym uruchomieniu")
            break
        images = prepare_images(gal[r["id"]][:int(cfg.get("max_images", 8))], cfg, getter) if getter else \
            prepare_images(gal[r["id"]][:int(cfg.get("max_images", 8))], cfg)
        if not images:
            continue
        text = SECOND_TEXT.format(title=r.get("title"), area=r.get("area"), rooms=r.get("rooms"), n=len(images))
        kw = dict(model=model, max_tokens=int(sc.get("max_tokens", 4000)),
                  system=[{"type": "text", "text": system_prompt({**cfg, "taste": {**(cfg.get("taste") or {}), "enabled": True}}),
                           "cache_control": {"type": "ephemeral"}}],
                  output_config={"effort": sc.get("effort", "low"), "format": {"type": "json_schema", "schema": SECOND_SCHEMA}},
                  thinking={"type": "between_tools"},   # Sonnet 5.5: wyłączenie myślenia przy effort ≤ high
                  messages=[{"role": "user", "content": images + [{"type": "text", "text": text}]}])
        try:
            resp = client.messages.create(**kw)
        except Exception as e:
            print(f"  ! druga opinia {r['id']}: {type(e).__name__}: {str(e)[:120]}")
            if getattr(e, "status_code", None) in (401, 403, 404):
                break
            continue
        u = _usage(resp)
        usd = record_spend(c, r["id"], model, u, pcfg)
        spent_run += usd; spent_month += usd; n += 1
        est = max(spent_run / n * 1.3, 0.005)
        out = next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)
        try:
            res = json.loads(out) if out and resp.stop_reason != "refusal" else None
        except ValueError:
            res = None
        c.execute("INSERT OR REPLACE INTO photo_ai2(id, analyzed, model, result) VALUES(?,?,?,?)",
                  (r["id"], _now(), model, json.dumps(res, ensure_ascii=False) if res else None))
        c.commit()
    print(f"Druga opinia: oceniono {n} ofert, koszt ok. {spent_run:.3f} $ (w tym miesiącu ok. {spent_month:.3f} $ z {budget_month:.2f} $)")
    return n
