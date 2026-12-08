"""Teczka AI (dossier) i przewodnik po okolicy – mocniejszy model (Sonnet) dla czołówki ofert.

Teczka: cały opis + do 12 zdjęć z galerii → ukryte koszty, czerwone flagi, pytania do właściciela, argumenty do
negocjacji, werdykt. Zastępuje „drugą opinię” (ma te same pola interior/taste/layout/building/verdict), więc
oferta z teczką nie jest oceniana drugi raz. Teczka powstaje ponownie tylko, gdy zmieni się cena, opis albo zdjęcia.

Okolica: opis okolicy na podstawie danych z OpenStreetMap (metro, tramwaje, kolej, parki, sklepy, hałas, odległość
do centrum). Wynik jest zapamiętywany dla kratki ok. 110×70 m, więc sąsiednie oferty płacą raz.

Koszty liczą się do tego samego miesięcznego limitu co analiza zdjęć (tabela photo_spend, budget_usd_month).
Bez ANTHROPIC_API_KEY moduł nic nie robi.
"""
import hashlib, json, math, os, urllib.parse, urllib.request
from datetime import datetime
from pathlib import Path

import zdjecia
import szczegoly as sz

ROOT = Path(__file__).parent
AREA_POI_FILE = ROOT / "data" / "area_poi_cache.json"
CENTRUM = (52.2310, 21.0110)   # Rondo Dmowskiego / metro Centrum

SCHEMA = """
CREATE TABLE IF NOT EXISTS dossier(id TEXT PRIMARY KEY, analyzed TEXT, model TEXT, key TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS area_ai(cell TEXT PRIMARY KEY, analyzed TEXT, model TEXT, result TEXT);
"""


def ensure(c):
    zdjecia.ensure(c)
    c.executescript(SCHEMA)


def _client_ok(client):
    if client is not None:
        return True
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _text(resp):
    return next((b.text for b in resp.content if getattr(b, "type", None) == "text"), None)


def _json(resp):
    out = _text(resp)
    if not out or resp.stop_reason in ("refusal", "max_tokens"):
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def _call(client, model, cfg, system, schema, content, max_tokens):
    return client.messages.create(
        model=model, max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        output_config={"effort": cfg.get("effort", "low"), "format": {"type": "json_schema", "schema": schema}},
        thinking={"type": "between_tools"},   # jak w drugiej opinii: bez myślenia przed odpowiedzią (effort ≤ high)
        messages=[{"role": "user", "content": content}])


# ---------------------------------------------------------------- teczka
DOSSIER_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["swietne", "dobre", "srednie", "slabe"]},
        "why": {"type": "string"},
        "interior": {"type": "string", "enum": ["luksusowe", "nowoczesne", "zwykle", "do_odswiezenia", "zle"]},
        "taste": {"type": "integer"},
        "building": {"type": "string", "enum": ["nowy_po_2015", "lata_2000_2014", "blok_prl", "kamienica", "nie_wiadomo"]},
        "layout": {"type": "string", "enum": ["duzy_salon", "rowne", "duza_sypialnia_maly_salon", "duza_kuchnia", "kawalerka", "nie_wiadomo"]},
        "hidden_costs": {"type": "array", "items": {"type": "string"}},
        "red_flags": {"type": "array", "items": {"type": "string"}},
        "questions": {"type": "array", "items": {"type": "string"}},
        "negotiation": {"type": "array", "items": {"type": "string"}},
        "good": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "why", "interior", "taste", "building", "layout", "hidden_costs", "red_flags", "questions",
                 "negotiation", "good"],
    "additionalProperties": False,
}

DOSSIER_RULES = """

TECZKA OFERTY. Dostajesz zdjęcia, fakty z ogłoszenia i pełny opis. Najemca: wyprowadza się do 5 stycznia 2027,
budżet ok. 3500 zł łącznie z czynszem administracyjnym i miejscem w garażu (dla najlepszych do ok. 4000 zł),
MUSI mieć miejsce w garażu (ma samochód), chce klimatyzację i balkon, pracuje zdalnie, woli nowoczesne wnętrze.
Wypełnij:
- interior, taste, building, layout: jak w instrukcji wyżej (oceniaj surowo, ze zdjęć).
- verdict: czy warto dzwonić i jechać obejrzeć (swietne / dobre / srednie / slabe); why: 1–2 zdania, co przesądza.
- hidden_costs: koszty, których nie widać w cenie: płatny garaż (kwota, jeśli jest), media/prąd/internet osobno,
  kaucja wyższa niż 1 czynsz, prowizja agencji, opłata za sprzątanie/zwierzę, najem okazjonalny (notariusz ok. 300–600 zł),
  czynsz adm. „+ liczniki”. Tylko to, co wynika z opisu lub jest typowe i trzeba dopytać (wtedy napisz „dopytać: …”). Do 5.
- red_flags: sygnały ostrzegawcze z opisu i zdjęć (np. sprzeczne dane, cena podejrzanie niska, wizualizacje zamiast zdjęć,
  „tylko dla kobiet/studentów”, termin wolny dopiero po 5.01, brak garażu mimo deklaracji, remont w budynku, parter od ulicy).
  Pusta lista, jeśli nic. Do 5.
- questions: 5 najważniejszych pytań do właściciela przez telefon, krótko, w kolejności (najpierw to, co może wykluczyć ofertę:
  termin, garaż i jego koszt, łączny koszt miesięczny, klimatyzacja; potem reszta).
- negotiation: 2–4 konkretne argumenty do negocjacji ceny lub warunków (np. długo wisi, brak X, wyższa kaucja, gotowość do
  podpisania od 1.01 na 12+ mies.). Bez wymyślania faktów.
- good: 2–4 największe plusy.
Wszystko po polsku, każda pozycja do ~15 słów. Nie zgaduj faktów, których nie ma w opisie ani na zdjęciach."""

DOSSIER_TEXT = """Ogłoszenie: {title}
Portal: {source}{agency}
Adres: {where}
Cena najmu: {price} zł, czynsz adm.: {admin}, łącznie szac.: {total} zł/mies.
Metraż: {area} m², pokoje: {rooms}, piętro: {floor}, rok budowy: {year}
Garaż: {garage}; klimatyzacja: {ac}; balkon: {balcony}
Wolne od: {free_from}; kaucja: {deposit}
Na portalu od: {first_seen}

Opis z ogłoszenia:
{desc}

Przygotuj teczkę tej oferty."""


def _yn(v):
    return {1: "tak", 0: "nie"}.get(v, "nie wiadomo")


def dossier_key(r, desc, urls):
    raw = json.dumps([r.get("price"), r.get("admin"), len(desc or ""), (desc or "")[:200], zdjecia.photos_key(urls) if urls else ""])
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def _desc(c, r):
    row = c.execute("SELECT desc FROM details WHERE id=?", (r["id"],)).fetchone()
    d2 = (row[0] if row else None) or ""
    d1 = r.get("desc") or ""
    txt = d2 if len(d2) >= len(d1) else d1
    return " ".join(txt.split())[:7000]


def dossier_text(r, desc):
    g = r.get("garage")
    garage = "tak" if g == 1 else "nie" if g == 0 else "nie wiadomo"
    if g == 1 and r.get("garage_paid"):
        garage += f", płatny osobno ok. {r.get('garage_cost') or r.get('garage_price') or '?'} zł (już wliczony w koszt łączny)"
    admin = f"{r['admin']} zł" if r.get("admin") else (f"brak danych (szac. {r['admin_est']} zł)" if r.get("admin_est") else "0 / wliczony")
    where = ", ".join(x for x in [r.get("street"), r.get("subdistrict"), r.get("district")] if x) or "nie podano"
    return DOSSIER_TEXT.format(
        title=r.get("title"), source=r.get("source"),
        agency=f", ogłoszeniodawca: {r['agency']}" if r.get("agency") else "", where=where,
        price=r.get("price"), admin=admin, total=r.get("total"), area=r.get("area"), rooms=r.get("rooms"),
        floor=r.get("floor") if r.get("floor") is not None else "?", year=r.get("year") or "?",
        garage=garage, ac=_yn(r.get("ac")), balcony=_yn(r.get("balcony")),
        free_from=r.get("free_from") or "nie podano", deposit=f"{r['deposit']} zł" if r.get("deposit") else "nie podano",
        first_seen=(r.get("first_seen") or "")[:10], desc=desc or "(brak opisu)")


def dossiers(c):
    ensure(c)
    out = {}
    for i, m, a, res in c.execute("SELECT id, model, analyzed, result FROM dossier WHERE result IS NOT NULL"):
        try:
            out[i] = {**json.loads(res), "model": m, "analyzed": a[:10]}
        except ValueError:
            pass
    return out


def pick_dossier(rows, priority, top):
    """Najpierw oferty z listy priority (finaliści), potem najlepsze „spełnia / brakuje 1” wg rankingu."""
    by = {r["id"]: r for r in rows}
    out = [by[i] for i in priority if i in by]
    seen = {r["id"] for r in out}
    rest = sorted([r for r in rows if (r.get("match") or r.get("near")) and not r.get("suspect") and r["id"] not in seen],
                  key=lambda r: -(r.get("surplus") or 0))
    return (out + rest)[:max(top, len(out))]


def run_dossiers(c, rows, cfg, client=None, getter=None):
    """cfg = config.json → photos (budżet miesięczny), z podsekcją dossier. Zwraca liczbę nowych teczek."""
    dc = cfg.get("dossier") or {}
    if not dc.get("enabled") or not _client_ok(client):
        return 0
    ensure(c)
    model = dc.get("model", "claude-sonnet-5-5")
    pcfg = {**cfg, "price_per_mtok": dc.get("price_per_mtok") or {"in": 2.0, "out": 10.0}}
    budget_month = float(dc.get("budget_usd_month", cfg.get("budget_usd_month", 7.0)))
    budget_run = float(dc.get("budget_usd_run", 1.2))
    gal = zdjecia.gallery(c)
    prev = {i: k for i, k in c.execute("SELECT id, key FROM dossier")}   # nieudane też: bez ponawiania, póki oferta się nie zmieni
    todo = []
    for r in pick_dossier(rows, dc.get("priority") or [], int(dc.get("top", 40))):
        urls = (gal.get(r["id"]) or [])[:int(dc.get("max_images", 12))]
        desc = _desc(c, r)
        if not urls and not desc:
            continue
        key = dossier_key(r, desc, urls)
        if prev.get(r["id"]) != key:
            todo.append((r, urls, desc, key))
    if not todo:
        return 0
    client = client or __import__("anthropic").Anthropic()
    spent_month, spent_run, n = zdjecia.month_spend(c), 0.0, 0
    est = float(dc.get("est_usd_offer", 0.05))
    system = zdjecia.system_prompt({**cfg, "taste": {**(cfg.get("taste") or {}), "enabled": True}}) + DOSSIER_RULES
    print(f"Teczki AI ({model}): do {len(todo)} ofert (budżet: miesiąc {spent_month:.3f}/{budget_month:.2f} $, uruchomienie {budget_run:.2f} $)")
    for r, urls, desc, key in todo:
        if spent_month + est > budget_month or spent_run + est > budget_run:
            print("Teczki AI: STOP – limit budżetu; reszta w kolejnym uruchomieniu")
            break
        images = (zdjecia.prepare_images(urls, cfg, getter) if getter else zdjecia.prepare_images(urls, cfg)) if urls else []
        content = images + [{"type": "text", "text": dossier_text(r, desc)}]
        try:
            resp = _call(client, model, dc, system, DOSSIER_SCHEMA, content, int(dc.get("max_tokens", 6000)))
        except Exception as e:
            print(f"  ! teczka {r['id']}: {type(e).__name__}: {str(e)[:120]}")
            if getattr(e, "status_code", None) in (401, 403, 404):
                break
            continue
        usd = zdjecia.record_spend(c, r["id"], model, zdjecia._usage(resp), pcfg)
        spent_run += usd; spent_month += usd; n += 1
        est = max(spent_run / n * 1.3, 0.01)
        res = _json(resp)
        if res and isinstance(res.get("taste"), int):
            res["taste"] = max(1, min(10, res["taste"]))
        c.execute("INSERT OR REPLACE INTO dossier(id, analyzed, model, key, result) VALUES(?,?,?,?,?)",
                  (r["id"], zdjecia._now(), model, key, json.dumps(res, ensure_ascii=False) if res else None))
        c.commit()
    print(f"Teczki AI: {n} ofert, koszt ok. {spent_run:.3f} $ (w tym miesiącu ok. {spent_month:.3f} $ z {budget_month:.2f} $)")
    return n


# ---------------------------------------------------------------- okolica: dane z OpenStreetMap
def load_area_pois(max_age_days=30):
    if AREA_POI_FILE.exists():
        p = json.loads(AREA_POI_FILE.read_text(encoding="utf-8"))
        if datetime.fromisoformat(p["ts"]) > datetime.now() - __import__("datetime").timedelta(days=max_age_days):
            return p
    s, w, n, e = sz.WARSAW_BBOX
    bb = f"({s},{w},{n},{e})"
    q = (f'[out:json][timeout:120];('
         f'nwr["railway"="station"]["station"="subway"]{bb};'
         f'nwr["railway"~"^(station|halt)$"]["station"!="subway"]{bb};'
         f'node["railway"="tram_stop"]{bb};'
         f'nwr["leisure"="park"]["name"]{bb};'
         f');out center tags;')
    els = None
    for endpoint in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
                     "https://maps.mail.ru/osm/tools/overpass/api/interpreter"):
        try:
            req = urllib.request.Request(endpoint, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "warsaw-rent-tracker/1.0"})
            els = json.loads(urllib.request.urlopen(req, timeout=180).read())["elements"]
            break
        except Exception as ex:
            print("  ! OpenStreetMap (okolica):", endpoint, ex)
    if els is None:
        return json.loads(AREA_POI_FILE.read_text(encoding="utf-8")) if AREA_POI_FILE.exists() else {}
    p = {"metro": [], "train": [], "tram": [], "park": []}
    for el in els:
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None:
            continue
        tg = el.get("tags", {})
        nm = tg.get("name") or ""
        if tg.get("railway") == "station" and tg.get("station") == "subway":
            p["metro"].append([lat, lon, nm])
        elif tg.get("railway") in ("station", "halt"):
            p["train"].append([lat, lon, nm])
        elif tg.get("railway") == "tram_stop":
            p["tram"].append([lat, lon, nm])
        elif tg.get("leisure") == "park":
            p["park"].append([lat, lon, nm])
    p["ts"] = datetime.now().isoformat(timespec="seconds")
    AREA_POI_FILE.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    print(f"  OpenStreetMap (okolica): metro {len(p['metro'])}, kolej {len(p['train'])}, tramwaj {len(p['tram'])}, parki {len(p['park'])}")
    return p


def cell(lat, lon):
    return f"{round(lat, 3)}:{round(lon, 3)}"


def _within(lat, lon, pts, m):
    names = set()
    for p in pts:
        if abs(p[0] - lat) < 0.01 and sz.dist_m(lat, lon, p[0], p[1]) <= m:
            names.add(p[2] or "?")
    return sorted(names)


def area_facts(r, ap):
    lat, lon = r["lat"], r["lon"]
    f = {"district": r.get("district"), "subdistrict": r.get("subdistrict"), "street": r.get("street"),
         "km_to_centrum": round(sz.dist_m(lat, lon, *CENTRUM) / 1000, 1)}
    for k, lab in (("metro", "metro"), ("train", "kolej"), ("park", "park")):
        d, nm = sz.nearest(lat, lon, ap.get(k) or [])
        f[k] = f"{nm} ({d} m)" if d is not None and d <= 2500 else "brak w promieniu 2,5 km"
    tram = _within(lat, lon, ap.get("tram") or [], 600)
    f["tram_stops_600m"] = ", ".join(tram[:6]) if tram else "brak"
    for k, lab in (("shop_m", "shop_name"), ("zabka_m", None), ("noise_m", None), ("ms_m", "ms_name")):
        v = r.get(k)
        f[k] = (f"{r.get(lab)} ({v} m)" if lab and r.get(lab) else f"{v} m") if v is not None else "brak danych"
    return f


AREA_SCHEMA = {
    "type": "object",
    "properties": {
        "vibe": {"type": "string"},
        "commute": {"type": "string"},
        "daily": {"type": "string"},
        "green": {"type": "string"},
        "noise": {"type": "string"},
        "parking": {"type": "string"},
        "pros": {"type": "array", "items": {"type": "string"}},
        "cons": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["vibe", "commute", "daily", "green", "noise", "parking", "pros", "cons"],
    "additionalProperties": False,
}

AREA_SYSTEM = """Jesteś warszawiakiem i doradcą najemcy, który słabo zna większość dzielnic Warszawy.
Opisujesz OKOLICĘ konkretnego adresu (nie mieszkanie). Najemca: pracuje zdalnie, ma samochód (będzie miał miejsce
w garażu), lubi siłownię (karta Multisport), ceni spokój i nowoczesne otoczenie.
Opieraj się NAJPIERW na podanych danych z mapy (odległości są w linii prostej), a swoją wiedzę o Warszawie dodawaj tylko,
gdy jesteś jej pewien (charakter osiedla, typowa zabudowa, główne arterie, korki). Nie wymyślaj nazw lokali ani ulic.
Jeśli czegoś nie wiesz – napisz ogólniej. Bez ocen ludzi i bez stereotypów o mieszkańcach.
Pola (po polsku, każde 1–2 zdania, konkretnie):
- vibe: jaki to rejon (zabudowa, klimat, czy ruchliwy, czy osiedle nowe/stare).
- commute: dojazd do centrum komunikacją i autem w typowej porze (szacunek w minutach) + najbliższe metro/tramwaj/kolej.
- daily: zakupy i codzienne sprawy, siłownia z Multisport w pobliżu (jeśli jest w danych).
- green: parki i zieleń w zasięgu spaceru.
- noise: hałas (duże ulice, tory, tramwaje – wg odległości z danych).
- parking: jak z parkowaniem dla gości / wyjazdem autem z okolicy w godzinach szczytu.
- pros, cons: po 3 krótkie punkty (do 10 słów)."""

AREA_TEXT = """Adres: {street}{sub}, dzielnica {district}
Odległość do centrum (metro Centrum): {km_to_centrum} km w linii prostej
Najbliższe metro: {metro}
Najbliższa stacja kolejowa (SKM/KM): {train}
Przystanki tramwajowe do 600 m: {tram_stops_600m}
Najbliższy park: {park}
Supermarket: {shop_m}; Żabka: {zabka_m}
Siłownia z sieci przyjmującej Multisport: {ms_m}
Najbliższa duża ulica / tory / tramwaj: {noise_m}

Opisz okolicę."""


def areas(c):
    ensure(c)
    out = {}
    for k, res in c.execute("SELECT cell, result FROM area_ai WHERE result IS NOT NULL"):
        try:
            out[k] = json.loads(res)
        except ValueError:
            pass
    return out


def run_areas(c, rows, cfg, client=None, ap=None):
    """Przewodnik po okolicy dla top N ofert z dokładną lokalizacją (kratka ~110×70 m liczona raz)."""
    ac = cfg.get("area") or {}
    if not ac.get("enabled") or not _client_ok(client):
        return 0
    ensure(c)
    priority = (cfg.get("dossier") or {}).get("priority") or []
    cand = pick_dossier(rows, priority, int(ac.get("top", 60)))
    done = set(areas(c))
    todo, seen = [], set()
    for r in cand:
        if not (r.get("lat") and r.get("lon") and r.get("loc_exact")):
            continue
        k = cell(r["lat"], r["lon"])
        if k in done or k in seen:
            continue
        seen.add(k)
        todo.append((k, r))
    if not todo:
        return 0
    ap = ap if ap is not None else load_area_pois()
    client = client or __import__("anthropic").Anthropic()
    model = ac.get("model", "claude-sonnet-5-5")
    pcfg = {**cfg, "price_per_mtok": ac.get("price_per_mtok") or {"in": 2.0, "out": 10.0}}
    budget_month = float(ac.get("budget_usd_month", cfg.get("budget_usd_month", 7.0)))
    budget_run = float(ac.get("budget_usd_run", 0.4))
    spent_month, spent_run, n = zdjecia.month_spend(c), 0.0, 0
    est = float(ac.get("est_usd_offer", 0.015))
    print(f"Okolice AI ({model}): do {len(todo)} miejsc (budżet: miesiąc {spent_month:.3f}/{budget_month:.2f} $, uruchomienie {budget_run:.2f} $)")
    for k, r in todo:
        if spent_month + est > budget_month or spent_run + est > budget_run:
            print("Okolice AI: STOP – limit budżetu; reszta w kolejnym uruchomieniu")
            break
        f = area_facts(r, ap)
        text = AREA_TEXT.format(**{**f, "street": f["street"] or "ulica nieznana",
                                   "sub": f", {f['subdistrict']}" if f.get("subdistrict") else "",
                                   "district": f["district"] or "?"})
        try:
            resp = _call(client, model, ac, AREA_SYSTEM, AREA_SCHEMA, [{"type": "text", "text": text}],
                         int(ac.get("max_tokens", 3000)))
        except Exception as e:
            print(f"  ! okolica {r['id']}: {type(e).__name__}: {str(e)[:120]}")
            if getattr(e, "status_code", None) in (401, 403, 404):
                break
            continue
        usd = zdjecia.record_spend(c, r["id"], model, zdjecia._usage(resp), pcfg)
        spent_run += usd; spent_month += usd; n += 1
        est = max(spent_run / n * 1.3, 0.004)
        res = _json(resp)
        if res:
            res["facts"] = {"metro": f["metro"], "km": f["km_to_centrum"], "tram": f["tram_stops_600m"], "park": f["park"]}
            c.execute("INSERT OR REPLACE INTO area_ai(cell, analyzed, model, result) VALUES(?,?,?,?)",
                      (k, zdjecia._now(), model, json.dumps(res, ensure_ascii=False)))
            c.commit()
    print(f"Okolice AI: {n} miejsc, koszt ok. {spent_run:.3f} $ (w tym miesiącu ok. {spent_month:.3f} $ z {budget_month:.2f} $)")
    return n
