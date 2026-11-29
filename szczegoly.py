"""Szczegóły ofert (rok budowy, garaż, klima, balkon…), Żabki i siłownie z OpenStreetMap, ranking dopasowania."""
import json, math, re, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
POI_FILE = ROOT / "poi_cache.json"
WARSAW_BBOX = (52.09, 20.85, 52.37, 21.28)

SCHEMA = """
CREATE TABLE IF NOT EXISTS details(
  id TEXT PRIMARY KEY, fetched TEXT, year INT, balcony INT, garage INT, garage_paid INT, ac INT,
  furnished INT, lift INT, floor INT, lat REAL, lon REAL, exact INT, desc TEXT);
"""
V = 3  # wersja schematu szczegółów – starsze wpisy są doczytywane ponownie
EXTRA_COLS = {"dishwasher": "INT", "washer": "INT", "free_from": "TEXT", "shower": "INT", "bath": "INT",
              "wallunit": "INT", "bright": "INT", "dark": "INT", "modern": "INT", "deposit": "REAL", "storage": "INT", "admin": "REAL", "v": "INT"}
MONTHS = {"stycz": 1, "lut": 2, "mar": 3, "kwie": 4, "maj": 5, "czerw": 6, "lip": 7, "sierp": 8, "wrze": 9,
          "paźdz": 10, "pazdz": 10, "listop": 11, "grud": 12}
TEXT = {
    "dishwasher": r"zmywark",
    "washer": r"pralk|pralko-?suszark",
    "shower": r"prysznic|kabin\w*\s+prysznic|deszczownic|walk-?in",
    "bath": r"\bwann",
    "wallunit": r"meblościank|meblosciank|segment\w*\s+meblow",
    "bright": r"jasn\w*|słoneczn\w*|sloneczn\w*|duże\s+okna|duze\s+okna|przeszklen|doświetlon|doswietlon|panoramiczn",
    "dark": r"\bciemn\w*\s+(?:mieszkan|pok)",
    "storage": r"komórk\w*\s+lokator|komork\w*\s+lokator|piwnic|schowek\s+lokator",
    "modern": r"nowoczesn|wysoki\s+standard|apartamentow|designersk|po\s+remoncie|nowe\s+wykończ|nowe\s+wykoncz",
}


def flag(key, text):
    if re.search(NEG + "(?:" + TEXT[key] + ")", text, re.I):
        return 0
    return 1 if re.search(TEXT[key], text, re.I) else 0


def text_free_from(text):
    t = text.lower()
    if re.search(r"od\s+(zaraz|teraz|dziś|dzis|już|juz|ręki|reki)|od\s+zaraz|dostępne\s+od\s+zaraz", t):
        return datetime.now().date().isoformat()
    m = re.search(r"(?:dostępn\w*|dostepn\w*|wolne|wprowadz\w*|najem|od)\s+(?:od\s+)?(\d{1,2})?\s*\.?\s*"
                  r"(stycz\w*|lut\w*|mar\w*|kwie\w*|maj\w*|czerw\w*|lip\w*|sierp\w*|wrze\w*|paźdz\w*|pazdz\w*|listop\w*|grud\w*)", t)
    if m:
        mon = next(v for k, v in MONTHS.items() if m.group(2).startswith(k))
        day = int(m.group(1)) if m.group(1) else 1
        today = datetime.now().date()
        year = today.year if mon >= today.month else today.year + 1
        try:
            return datetime(year, mon, min(day, 28)).date().isoformat()
        except ValueError:
            return None
    m = re.search(r"od\s+(\d{1,2})\.(\d{1,2})\.(20\d\d)", t)
    if m:
        return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}"
    return None


def text_extras(text):
    d = {k: flag(k, text) for k in TEXT}
    d["free_from"] = text_free_from(text)
    m = re.search(r"kaucj\w*(?:\s+zwrotn\w*)?\s*(?:w\s+wysokości|wynosi|:|-|–)?\s*(\d[\d\s.]{2,7})\s*(?:zł|pln)", text, re.I)
    d["deposit"] = float(re.sub(r"[\s.]", "", m.group(1))) if m else None
    return d

NEG = r"(?:brak|bez|nie\s+ma)\s+(?:\w+\s+){0,2}"
FEATS = {
    "balcony": r"balkon|taras|loggi|logia|logii",
    "garage": r"garaż|garaz|miejsc\w*\s+(?:postojow|parkingow|w\s+garaż|w\s+hali)|hal\w*\s+garażow|parking\w*\s+podziemn",
    "ac": r"klimatyzac|klimatyzowan|\bklima\b",
    "furnished": r"umeblowan|w\s+pełni\s+wyposażon|w\s+pelni\s+wyposazon",
    "lift": r"\bwind[aąy]\b",
}
PAID = re.compile(r"(?:dodatkowo\s+płatn|płatn\w*\s+(?:dodatkowo|osobno|oddzielnie)|osobno\s+płatn|za\s+dopłatą|dopłat|"
                  r"\+\s*\d{2,3}\s*zł|za\s+\d{2,3}\s*zł|koszt\w*\s+\d{2,3}\s*zł)", re.I)
YEAR = re.compile(r"(?:rok\w*\s+budowy|wybudowan\w*|oddan\w*|z\s+(?:roku\s+)?|budyn\w*\s+z|w\s+)\s*(20[0-2]\d)|(20[0-2]\d)\s*(?:r\.|rok|roku)", re.I)
FLOOR = {"ground_floor": 0, "cellar": -1, "garret": 99, "floor_higher_10": 11}


def ensure(c):
    c.executescript(SCHEMA)
    have = {r[1] for r in c.execute("PRAGMA table_info(details)")}
    for col, typ in EXTRA_COLS.items():
        if col not in have:
            c.execute(f"ALTER TABLE details ADD COLUMN {col} {typ}")
    c.commit()


def text_flag(key, text):
    """1 = jest, 0 = wyraźnie brak, None = nie wiadomo."""
    pat = FEATS[key]
    if re.search(NEG + "(?:" + pat + ")", text, re.I):
        return 0
    return 1 if re.search(pat, text, re.I) else None


def garage_paid(text):
    for m in re.finditer(FEATS["garage"], text, re.I):
        if PAID.search(text[max(0, m.start() - 60): m.end() + 90]):
            return 1
    return 0


def text_year(text):
    ys = [int(a or b) for a, b in YEAR.findall(text)]
    ys = [y for y in ys if 2000 <= y <= datetime.now().year + 1]
    return max(ys) if ys else None


# ---------------------------------------------------------------- doczytywanie
def otodom_detail(fetch, url):
    t = fetch(url)
    if not t:
        return None
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
    if not m:
        return None
    ad = (json.loads(m.group(1))["props"]["pageProps"] or {}).get("ad")
    if not ad:
        return None  # oferta zdjęta
    tg = ad.get("target") or {}
    extras = set(tg.get("Extras_types") or []) | set(tg.get("Equipment_types") or [])
    desc = re.sub(r"<[^>]+>", " ", ad.get("description") or "")
    desc = desc.replace("&gt;", ">").replace("&lt;", "<").replace("&amp;", "&")
    text = f"{ad.get('title', '')} {desc}"
    co = (ad.get("location") or {}).get("coordinates") or {}

    def feat(key, codes):
        if extras & codes:
            return 1
        return text_flag(key, text)

    year = int(tg["Build_year"]) if str(tg.get("Build_year", "")).isdigit() else text_year(text)
    floor_raw = (tg.get("Floor_no") or [None])[0]
    floor = None
    if floor_raw:
        floor = FLOOR.get(floor_raw) if floor_raw in FLOOR else (int(floor_raw.split("_")[1]) if floor_raw.startswith("floor_") else None)
    ch = {x["key"]: x.get("value") for x in ad.get("characteristics") or []}
    ex = text_extras(text)
    ex["dishwasher"] = 1 if "dishwasher" in extras else ex["dishwasher"]
    ex["washer"] = 1 if "washing_machine" in extras else ex["washer"]
    if ch.get("free_from"):
        ex["free_from"] = ch["free_from"][:10]
    if str(ch.get("deposit") or "").replace(".", "").isdigit():
        ex["deposit"] = float(ch["deposit"])
    if extras & {"basement", "usable_room"}:
        ex["storage"] = 1
    return {
        **ex,
        "year": year,
        "balcony": feat("balcony", {"balcony", "terrace", "loggia"}),
        "garage": feat("garage", {"garage"}),
        "garage_paid": garage_paid(text),
        "ac": feat("ac", {"air_conditioning"}),
        "furnished": 1 if "furniture" in extras else text_flag("furnished", text),
        "lift": 1 if "lift" in extras else text_flag("lift", text),
        "floor": floor,
        "lat": co.get("latitude"), "lon": co.get("longitude"), "exact": 1,
        "desc": desc[:5000],
    }


def olx_detail(r):
    text = f"{r['title']} {r['desc'] or ''}"
    return {
        **text_extras(text),
        "year": text_year(text),
        "balcony": text_flag("balcony", text),
        "garage": text_flag("garage", text),
        "garage_paid": garage_paid(text),
        "ac": text_flag("ac", text),
        "furnished": r["furnished"] if r["furnished"] is not None else text_flag("furnished", text),
        "lift": text_flag("lift", text),
        "floor": r["floor"],
        "lat": r["lat"], "lon": r["lon"], "exact": 0,  # OLX podaje lokalizację przybliżoną
        "desc": None,
    }


def generic_detail(fetch, r):
    """Szczegóły z Morizon / nieruchomosci-online / Domiporta / Adresowo / LifeSpot."""
    import zrodla
    z = zrodla.detail(fetch, r)
    if not z:
        return None
    text = f"{r['title']} {z['desc']} {z['table']}"
    ex = text_extras(text)
    return {
        **ex,
        "year": z["year"] or text_year(text),
        "balcony": text_flag("balcony", text), "garage": text_flag("garage", text), "garage_paid": garage_paid(text),
        "ac": text_flag("ac", text), "furnished": text_flag("furnished", text), "lift": text_flag("lift", text),
        "floor": z["floor"] if z["floor"] is not None else r["floor"],
        "lat": z["lat"], "lon": z["lon"], "exact": 1 if z["lat"] else 0,
        "admin": z["admin"], "desc": z["desc"][:5000],
    }


def enrich(c, candidates, fetch, delay, max_age_days=7):
    ensure(c)
    old = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    have = {row[0] for row in c.execute("SELECT id FROM details WHERE fetched >= ? AND v >= ?", (old, V))}
    todo = [r for r in candidates if r["id"] not in have]
    oto = [r for r in todo if r["source"] == "otodom"]
    print(f"Szczegóły: {len(candidates)} kandydatów, do pobrania {len(todo)} (Otodom {len(oto)})")
    for i, r in enumerate(todo, 1):
        if r["source"] == "otodom":
            d = otodom_detail(fetch, r["url"])
            time.sleep(delay)
            if i % 25 == 0:
                print(f"  {i}/{len(todo)}")
        elif r["source"] == "olx":
            d = olx_detail(r)
        else:
            d = generic_detail(fetch, r)
            time.sleep(delay)
        if not d:
            continue
        d["v"] = V
        cols = ["year", "balcony", "garage", "garage_paid", "ac", "furnished", "lift", "floor", "lat", "lon", "exact", "desc"] + list(EXTRA_COLS)
        c.execute(f"INSERT OR REPLACE INTO details(id, fetched, {','.join(cols)}) VALUES(?,?,{','.join('?' * len(cols))})",
                  [r["id"], datetime.now(timezone.utc).isoformat(timespec="seconds")] + [d.get(k) for k in cols])
        if i % 25 == 0:
            c.commit()
    c.commit()


# ---------------------------------------------------------------- Żabki i siłownie (OpenStreetMap)
def load_pois(max_age_days=14):
    if POI_FILE.exists():
        p = json.loads(POI_FILE.read_text(encoding="utf-8"))
        if "shop" in p and datetime.fromisoformat(p["ts"]) > datetime.now() - timedelta(days=max_age_days):
            return p
    s, w, n, e = WARSAW_BBOX
    bb = f"({s},{w},{n},{e})"
    q = (f'[out:json][timeout:120];(nwr["brand"~"Żabka",i]{bb};nwr["name"~"^Żabka",i]["shop"]{bb};'
         f'nwr["leisure"="fitness_centre"]{bb};nwr["leisure"="sports_centre"]["sport"~"fitness"]{bb};'
         f'nwr["shop"~"supermarket|hypermarket"]["brand"~"Lidl|Biedronka|Kaufland|Auchan|Carrefour|Aldi|Netto|Dino|Stokrotka|Polomarket",i]{bb};'
         f');out center tags;')
    els = None
    for endpoint in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
                     "https://maps.mail.ru/osm/tools/overpass/api/interpreter"):
      try:
        req = urllib.request.Request(endpoint,
                                     data=urllib.parse.urlencode({"data": q}).encode(),
                                     headers={"User-Agent": "warsaw-rent-tracker/1.0"})
        els = json.loads(urllib.request.urlopen(req, timeout=180).read())["elements"]
        break
      except Exception as ex:  # Overpass przeciążony – spróbuj kolejnego serwera
        print("  ! OpenStreetMap:", endpoint, ex)
        els = None
    if els is None:  # żaden serwer nie odpowiedział – użyj starej kopii, jeśli jest
        return json.loads(POI_FILE.read_text(encoding="utf-8")) if POI_FILE.exists() else {"zabka": [], "gym": []}
    zabka, gym, shop = [], [], []
    for el in els:
        lat = el.get("lat") or (el.get("center") or {}).get("lat")
        lon = el.get("lon") or (el.get("center") or {}).get("lon")
        if lat is None:
            continue
        tg = el.get("tags", {})
        if tg.get("leisure") in ("fitness_centre", "sports_centre"):
            gym.append([lat, lon, tg.get("name") or "siłownia"])
        elif tg.get("shop") in ("supermarket", "hypermarket") and "żabka" not in (tg.get("brand") or "").lower():
            shop.append([lat, lon, tg.get("brand") or tg.get("name") or "sklep"])
        else:
            zabka.append([lat, lon])
    p = {"ts": datetime.now().isoformat(timespec="seconds"), "zabka": zabka, "gym": gym, "shop": shop}
    POI_FILE.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    print(f"  OpenStreetMap: {len(zabka)} Żabek, {len(gym)} siłowni, {len(shop)} supermarketów")
    return p


def dist_m(a_lat, a_lon, b_lat, b_lon):
    k = math.pi / 180
    x = (b_lon - a_lon) * k * math.cos((a_lat + b_lat) / 2 * k)
    y = (b_lat - a_lat) * k
    return 6371000 * math.hypot(x, y)


def nearest(lat, lon, pts):
    best, name = None, None
    for p in pts:
        if abs(p[0] - lat) > 0.03:
            continue
        d = dist_m(lat, lon, p[0], p[1])
        if best is None or d < best:
            best, name = d, (p[2] if len(p) > 2 else None)
    return (round(best), name) if best is not None else (None, None)


# ---------------------------------------------------------------- dopasowanie do profilu
def basic_ok(r, c):
    limit = c.get("stretch_total_pln") or c.get("max_total_pln")
    if limit and r["total"] > limit:
        return False
    if c.get("min_area_m2") and r["area"] < c["min_area_m2"]:
        return False
    if c.get("rooms") and r["rooms"] not in c["rooms"]:
        return False
    if c.get("districts") and r["district"] not in c["districts"]:
        return False
    if r["floor"] is not None and r["floor"] < c.get("min_floor", 0):
        return False
    if c.get("private_only") and not r["no_fee"]:
        return False
    if c.get("pets_required") and r["pets"] == 0:
        return False
    if c.get("max_deposit_pln") and (r.get("deposit") or 0) > c["max_deposit_pln"]:
        return False
    return True


LABELS = {"garage": "garaż", "ac": "klima", "balcony": "balkon", "furnished": "umeblowanie", "lift": "winda"}


def apply(r, det, pois, crit):
    """Uzupełnia ofertę o cechy, odległości i wynik dopasowania („fit”)."""
    if det:
        for k in ("year", "balcony", "garage", "garage_paid", "ac", "lift", "dishwasher", "washer", "free_from", "shower", "bath", "wallunit", "bright", "dark", "modern", "deposit", "storage"):
            r[k] = det[k]
        if det["furnished"] is not None:
            r["furnished"] = det["furnished"]
        if det["floor"] is not None:
            r["floor"] = det["floor"]
        lat, lon = det["lat"], det["lon"]
        r["loc_exact"] = bool(det["exact"])
        text = det["desc"] or r["desc"] or ""
        if not r["no_fee"] and re.search(r"bez\s+prowizji", text, re.I):
            r["no_fee"] = True
    else:
        for k in ("year", "balcony", "garage", "garage_paid", "ac", "lift", "dishwasher", "washer", "free_from", "shower", "bath", "wallunit", "bright", "dark", "modern", "deposit", "storage"):
            r[k] = None
        lat, lon = r["lat"], r["lon"]
        r["loc_exact"] = False
    r["detailed"] = det is not None
    r["zabka_m"] = r["gym_m"] = r["gym_name"] = r["shop_m"] = r["shop_name"] = None
    if lat and lon:
        r["shop_m"], r["shop_name"] = nearest(lat, lon, pois.get("shop", []))
        r["zabka_m"], _ = nearest(lat, lon, pois.get("zabka", []))
        r["gym_m"], r["gym_name"] = nearest(lat, lon, pois.get("gym", []))

    ok = basic_ok(r, crit)
    missing = [LABELS[k] for k in crit.get("require", []) if r.get(k) != 1]
    r["missing"] = missing
    r["basic_ok"] = ok
    r["match"] = ok and not missing
    r["near"] = ok and len(missing) == 1

    # wynik dopasowania 0–100+: im wyżej, tym lepiej pasuje do profilu
    f, why = 50.0, []
    def add(pts, label):
        nonlocal f
        f += pts
        if pts:
            why.append(f"{'+' if pts > 0 else ''}{pts:g} {label}")
    disc = max(-20, min(20, r["discount"]))
    add(round(disc * 0.6, 1), "cena vs rynek")
    y = r.get("year")
    if y:
        add(round(6 + (y - 2018) * 1.2, 1) if y >= 2018 else (-5 if y >= 2012 else -10), f"budynek {y}")
    else:
        add(-3, "rok budowy nieznany")
    if r["floor"] is not None and r["floor"] >= 2:
        add(4, "piętro 2+")
    elif r["floor"] == 1:
        add(-2, "1. piętro")
    add(5 if r["furnished"] == 1 else (-4 if r["furnished"] == 0 else 0), "umeblowanie")
    add(6 if r["no_fee"] else -5, "bez prowizji" if r["no_fee"] else "prawdopodobnie z prowizją")
    if r["district"] in crit.get("disliked_districts", []):
        add(-6, f"{r['district']} (mniej preferowana)")
    add(1 if r.get("storage") else 0, "komórka lokatorska")
    z = r["zabka_m"]
    if z is not None:
        add(6 if z <= 150 else 4 if z <= 300 else 2 if z <= 500 else (-2 if z > 1000 else 0), f"Żabka {z} m")
    g = r["gym_m"]
    if g is not None:
        add(5 if g <= 400 else 3 if g <= 800 else 1 if g <= 1500 else 0, f"siłownia {g} m")
    add(3 if r["rooms"] == 2 else 0, "2 pokoje (kąt do pracy)")
    add(-2 if r.get("garage_paid") else 0, "garaż płatny osobno")
    add(2 if r["is_new"] else 0, "nowe")
    add(-15 if r["suspect"] else 0, "podejrzanie tanio")
    add(3 if r.get("dishwasher") else 0, "zmywarka")
    add(2 if r.get("washer") else 0, "pralka")
    sh = r.get("shop_m")
    if sh is not None:
        add(3 if sh <= 400 else 1 if sh <= 800 else 0, f"{r['shop_name']} {sh} m")
    # zdjęciowe preferencje – na podstawie opisu
    add(3 if r.get("bright") else 0, "jasne / duże okna")
    add(2 if r.get("modern") else 0, "nowoczesne / wysoki standard")
    add(-6 if r.get("dark") else 0, "ciemne")
    add(-6 if r.get("wallunit") else 0, "meblościanka")
    add(3 if r.get("shower") else (-3 if r.get("bath") else 0), "prysznic" if r.get("shower") else "wanna")
    # dostępność vs termin przeprowadzki
    mv = crit.get("move_in") or {}
    ff = r.get("free_from")
    if ff and mv:
        if mv["from"] <= ff <= mv["to"]:
            add(6, f"dostępne od {ff}")
        elif ff < mv["from"]:
            # wolne wcześniej – właściciel raczej nie poczeka; im bliżej terminu, tym mniejsza kara
            add(-1 if ff >= mv.get("soft_from", mv["from"]) else -3, f"dostępne już od {ff}")
        else:
            add(-6, f"dostępne dopiero od {ff}")
    # ponad budżet: tylko dla świetnych ofert
    over = r["total"] - crit.get("max_total_pln", r["total"])
    if over > 0:
        add(-round(over / 50, 1), f"+{over:.0f} zł ponad budżet")
    r["fit"] = round(f, 1)
    r["fit_why"] = why
    r["over_budget"] = over > 0
    r["lat"], r["lon"] = lat, lon
    r["pros"], r["cons"] = explain(r, crit)
    if over > 0 and r["fit"] < crit.get("stretch_min_fit", 999):
        r["match"] = r["near"] = r["basic_ok"] = False


# ---------------------------------------------------------------- wyjaśnienia prostym językiem
def walk(m):
    """Metry -> minuty pieszo (ok. 80 m/min)."""
    return max(1, round(m / 80))


LOC = {"Bemowo": "na Bemowie", "Białołęka": "na Białołęce", "Bielany": "na Bielanach", "Mokotów": "na Mokotowie",
       "Ochota": "na Ochocie", "Praga-Południe": "na Pradze-Południe", "Praga-Północ": "na Pradze-Północ",
       "Rembertów": "w Rembertowie", "Śródmieście": "w Śródmieściu", "Targówek": "na Targówku", "Ursus": "w Ursusie",
       "Ursynów": "na Ursynowie", "Wawer": "w Wawrze", "Wesoła": "w Wesołej", "Wilanów": "w Wilanowie",
       "Włochy": "we Włochach", "Wola": "na Woli", "Żoliborz": "na Żoliborzu"}


def explain(r, crit):
    """Zwraca (plusy, minusy) – krótkie zdania, od najważniejszych."""
    pros, cons = [], []
    d = r["discount"]
    where = LOC.get(r["district"], "w okolicy")
    if r["suspect"]:
        cons.append((10, f"Cena aż {d:.0f}% niższa od rynku – to często błąd albo przynęta. Sprawdź dokładnie."))
    elif d >= 5:
        pros.append((d, f"Tańsze o {d:.0f}% niż podobne mieszkania {where}"))
    elif d <= -8:
        cons.append((-d / 2, f"Droższe o {-d:.0f}% niż podobne mieszkania {where}"))
    y = r.get("year")
    if y and y >= 2018:
        pros.append((8 + (y - 2018), f"Nowy budynek ({y} r.)"))
    elif y:
        cons.append((6 if y < 2012 else 3, f"Starszy budynek ({y} r.)"))
    else:
        cons.append((1, "Ogłoszenie nie podaje roku budowy"))
    if r["no_fee"]:
        pros.append((6, "Bez prowizji dla pośrednika"))
    elif r.get("agency"):
        cons.append((4, "Prawdopodobnie z prowizją (ogłoszenie biura)"))
    z = r.get("zabka_m")
    if z is not None and z <= 400:
        pros.append((5 - z / 100, f"Żabka ok. {walk(z)} min pieszo"))
    g = r.get("gym_m")
    if g is not None and g <= 900:
        pros.append((4 - g / 300, f"Siłownia ok. {walk(g)} min pieszo"))
    sh = r.get("shop_m")
    if sh is not None and sh <= 600:
        pros.append((2, f"{r.get('shop_name') or 'Supermarket'} ok. {walk(sh)} min pieszo"))
    if r["floor"] is not None and r["floor"] >= 2:
        pros.append((2, f"{r['floor']}. piętro" if r["floor"] < 99 else "Ostatnie piętro"))
    elif r["floor"] == 1:
        cons.append((2, "1. piętro"))
    if r.get("furnished") == 1:
        pros.append((4, "Umeblowane"))
    elif r.get("furnished") == 0:
        cons.append((3, "Nieumeblowane"))
    eq = [n for k, n in (("dishwasher", "zmywarka"), ("washer", "pralka")) if r.get(k)]
    if eq:
        pros.append((2, "W wyposażeniu: " + " i ".join(eq)))
    if r.get("shower"):
        pros.append((2, "Prysznic"))
    elif r.get("bath"):
        cons.append((2, "Wanna (bez wzmianki o prysznicu)"))
    if r.get("bright"):
        pros.append((2, "Opis wspomina o jasnym wnętrzu / dużych oknach"))
    if r.get("dark"):
        cons.append((5, "Opis wspomina, że jest ciemno"))
    if r.get("wallunit"):
        cons.append((5, "Meblościanka w opisie"))
    if r.get("garage_paid"):
        cons.append((3, "Garaż płatny osobno – doliczy się do kosztu"))
    if r["district"] in crit.get("disliked_districts", []):
        cons.append((4, f"{r['district']} – mniej preferowana lokalizacja"))
    mv = crit.get("move_in") or {}
    ff = r.get("free_from")
    if ff and mv:
        if mv["from"] <= ff <= mv["to"]:
            pros.append((7, f"Dostępne od {ff} – pasuje do Twojego terminu"))
        elif ff < mv["from"]:
            cons.append((2, "Dostępne od zaraz – właściciel może nie chcieć czekać do stycznia"))
        else:
            cons.append((5, f"Dostępne dopiero od {ff}"))
    if r.get("over_budget"):
        cons.append((6, f"{r['total'] - crit['max_total_pln']:.0f} zł ponad budżet (pokazuję, bo reszta jest bardzo dobra)"))
    if r.get("admin_est") is not None:
        cons.append((1, f"Ogłoszenie nie podaje czynszu administracyjnego – przyjąłem ok. {r['admin_est']:.0f} zł"))
    for m in r.get("missing") or []:
        cons.append((5, f"Ogłoszenie nie wspomina o: {m} – dopytaj"))
    pros.sort(key=lambda x: -x[0])
    cons.sort(key=lambda x: -x[0])
    return [p[1] for p in pros], [c[1] for c in cons]
