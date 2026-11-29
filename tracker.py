"""Tracker rynku najmu mieszkań w Warszawie (Otodom + OLX).

Użycie:
    python tracker.py            # pełny skan + dashboard
    python tracker.py --quick    # tylko najnowsze strony (szybkie odświeżenie)
    python tracker.py --report   # tylko przebuduj dashboard z bazy
"""
import json, re, sqlite3, statistics, sys, time, html, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import szczegoly as sz
import zrodla
import zdjecia
STATE = Path(__file__).parent / "data"   # cały stan (baza, cache) w jednym folderze – stały klucz cache w GitHub Actions
STATE.mkdir(exist_ok=True)
zrodla.VANTAGE_CACHE = STATE / "vantage_cache.json"

ROOT = Path(__file__).parent
DB = STATE / "rynek.db"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept-Language": "pl-PL,pl;q=0.9",
    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
}
ROOMS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10, "MORE": 10}
FLOORS = {"CELLAR": -1, "GROUND": 0, "FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4, "FIFTH": 5, "SIXTH": 6,
          "SEVENTH": 7, "EIGHTH": 8, "NINTH": 9, "TENTH": 10, "ABOVE_TENTH": 11, "GARRET": 99}
ROOM_AD = re.compile(r"\bpok[oó]j\s+(w|do|dla|jedno|dwu|z)\b|\b(room|stancja|miejsce\s+w|współlokator|wspollokator)\b", re.I)
SHORT_TERM = re.compile(r"\b(na\s+doby|doba|nocleg|krótkoterminow|krotkoterminow|apartament\s+na\s+dni|na\s+tydzień|tygodniowo)\b|"
                        r"посуточно|по\s*суткам|понедельно|подобово|щотижня|short[\s-]*term|\bdaily\b|\bweekly\b", re.I)
NO_FEE = re.compile(r"bez\s+prowizji|bezpośrednio|bezposrednio|od\s+właściciela|od\s+wlasciciela", re.I)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def timed_fetch(minutes):
    """fetch z limitem czasu dla jednego źródła – po terminie od razu zwraca None (źródło kończy pracę)."""
    deadline = time.time() + minutes * 60
    fails = [0]

    def f(url, tries=3, encoding="utf-8"):
        if time.time() > deadline:
            if not f.expired:
                print(f"  ! limit czasu ({minutes} min) – kończę to źródło, resztę zrobię przy następnym uruchomieniu")
            f.expired = True
            return None
        out = fetch(url, tries=1 if fails[0] >= 3 else tries, encoding=encoding)
        fails[0] = 0 if out is not None else fails[0] + 1
        return out
    f.expired = False
    return f


def fetch(url, tries=3, encoding="utf-8"):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            return urllib.request.urlopen(req, timeout=40).read().decode(encoding, "replace")
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):  # oferta zdjęta – nie ponawiaj
                return None
            print(f"  ! {e} ({url[:80]}) próba {i + 1}")
            time.sleep(5 * (i + 1))
        except (urllib.error.URLError, TimeoutError) as e:
            print(f"  ! {e} ({url[:80]}) próba {i + 1}")
            time.sleep(5 * (i + 1))
    return None


# ---------------------------------------------------------------- Otodom
def scrape_otodom(max_pages):
    base = "https://www.otodom.pl/pl/wyniki/wynajem/mieszkanie/mazowieckie/warszawa/warszawa/warszawa"
    out, page, total_pages = [], 1, 1
    while page <= min(max_pages, total_pages):
        t = fetch(f"{base}?limit=72&page={page}&by=LATEST&direction=DESC")
        if not t:
            break
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
        if not m:
            print("  ! Otodom: brak danych na stronie", page)
            break
        sa = json.loads(m.group(1))["props"]["pageProps"]["data"]["searchAds"]
        total_pages = sa["pagination"]["totalPages"]
        for it in sa["items"]:
            ad = parse_otodom(it)
            if ad:
                out.append(ad)
        print(f"  Otodom str. {page}/{total_pages}: {len(out)} ofert")
        page += 1
        time.sleep(CFG["scraping"]["delay_seconds"])
    return out


def parse_otodom(it):
    if it.get("hidePrice") or not it.get("totalPrice"):
        return None
    district = sub = None
    for loc in (it.get("location") or {}).get("reverseGeocoding", {}).get("locations", []):
        if loc["locationLevel"] == "district":
            district = loc["name"]
        elif loc["locationLevel"] == "residential":
            sub = loc["name"]
    street = (((it.get("location") or {}).get("address") or {}).get("street") or {}).get("name")
    agency = it.get("agency")
    imgs = it.get("images") or []
    return {
        "id": f"otodom:{it['id']}",
        "source": "otodom",
        "url": "https://www.otodom.pl/pl/oferta/" + it["slug"],
        "title": it.get("title") or "",
        "price": it["totalPrice"]["value"],
        "admin": (it.get("rentPrice") or {}).get("value"),
        "area": it.get("areaInSquareMeters"),
        "rooms": ROOMS.get(it.get("roomsNumber")),
        "floor": FLOORS.get(it.get("floorNumber")),
        "district": district,
        "subdistrict": sub,
        "street": street,
        "private": 1 if it.get("isPrivateOwner") else 0,
        "agency": agency["name"] if agency else None,
        "pets": None,
        "furnished": None,
        "photo": imgs[0]["url"] if imgs else None,
        "created": it.get("createdAtFirst") or it.get("dateCreated"),
        "lat": None, "lon": None,
        "desc": "",
    }


# ---------------------------------------------------------------- OLX
def scrape_olx(max_pages):
    base = "https://www.olx.pl/nieruchomosci/mieszkania/wynajem/warszawa/"
    out, page, total_pages = [], 1, 1
    while page <= min(max_pages, total_pages):
        q = urllib.parse.urlencode({"search[order]": "created_at:desc", "page": page})
        t = fetch(f"{base}?{q}")
        if not t:
            break
        try:
            i = t.index("window.__PRERENDERED_STATE__")
            raw, _ = json.JSONDecoder().raw_decode(t[t.index('"', i):])
            L = json.loads(raw)["listing"]["listing"]
        except (ValueError, KeyError) as e:
            print("  ! OLX: nie udało się odczytać strony", page, e)
            break
        total_pages = L.get("totalPages") or 1
        if page > 1 and L.get("pageNumber") != page - 1:  # OLX numeruje strony od 0
            print("  ! OLX zignorował paginację – przerywam")
            break
        for a in L["ads"]:
            ad = parse_olx(a)
            if ad:
                out.append(ad)
        print(f"  OLX str. {page}/{total_pages}: {len(out)} ofert")
        page += 1
        time.sleep(CFG["scraping"]["delay_seconds"])
    return out


def _num(s):
    if s is None:
        return None
    s = str(s).replace(" ", "").replace(",", ".")
    m = re.search(r"\d+(\.\d+)?", s)
    return float(m.group()) if m else None


def parse_olx(a):
    if "otodom.pl" in (a.get("url") or "") or a.get("externalUrl"):
        return None  # crosslisty z Otodom mamy już z pierwszego źródła
    price = ((a.get("price") or {}).get("regularPrice") or {}).get("value")
    if not price:
        return None
    p = {x["key"]: x for x in a.get("params", [])}
    g = lambda k: (p.get(k) or {}).get("normalizedValue") or (p.get(k) or {}).get("value")
    rooms_raw = g("rooms")
    rooms_map = {"one": 1, "two": 2, "three": 3, "four": 4}
    rooms = rooms_map.get(str(rooms_raw).lower()) or (int(_num(rooms_raw)) if _num(rooms_raw) else None)
    floor_raw = g("floor_select") or ""
    floor = None
    if "floor_" in floor_raw:
        f = floor_raw.split("_")[1]
        floor = 11 if f.startswith("1") and len(f) > 1 else (int(f) if f.isdigit() else None)
    loc = a.get("location") or {}
    desc = re.sub(r"<[^>]+>", " ", a.get("description") or "")
    photos = a.get("photos") or []
    return {
        "id": f"olx:{a['id']}",
        "source": "olx",
        "url": a["url"],
        "title": a.get("title") or "",
        "price": price,
        "admin": _num(g("rent")),
        "area": _num(g("m")),
        "rooms": rooms,
        "floor": floor,
        "district": loc.get("districtName"),
        "subdistrict": None,
        "street": None,
        "private": 0 if a.get("isBusiness") else 1,
        "agency": None if not a.get("isBusiness") else ((a.get("user") or {}).get("company_name") or "firma"),
        "pets": {"Tak": 1, "Nie": 0}.get((p.get("pets") or {}).get("value")),
        "furnished": {"yes": 1, "no": 0}.get(g("furniture")),
        "photo": photos[0].replace(":443", "") if photos else None,
        "created": a.get("createdTime"),
        "lat": (a.get("map") or {}).get("lat"), "lon": (a.get("map") or {}).get("lon"),
        "desc": desc[:4000],
    }


# ---------------------------------------------------------------- baza
SCHEMA = """
CREATE TABLE IF NOT EXISTS listings(
  id TEXT PRIMARY KEY, source TEXT, url TEXT, title TEXT, price REAL, admin REAL, area REAL, rooms INT,
  floor INT, district TEXT, subdistrict TEXT, street TEXT, private INT, agency TEXT, pets INT, furnished INT,
  photo TEXT, created TEXT, lat REAL, lon REAL, desc TEXT,
  first_seen TEXT, last_seen TEXT, active INT DEFAULT 1, notified INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS price_history(id TEXT, ts TEXT, price REAL, admin REAL);
CREATE TABLE IF NOT EXISTS runs(ts TEXT, source TEXT, count INT, full INT);
"""
COLS = ["id", "source", "url", "title", "price", "admin", "area", "rooms", "floor", "district", "subdistrict", "street",
        "private", "agency", "pets", "furnished", "photo", "created", "lat", "lon", "desc"]


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    return c


def store(c, ads, source, full):
    ts = now()
    new = changed = 0
    seen = set()
    for ad in ads:
        if ad["id"] in seen:
            continue
        seen.add(ad["id"])
        old = c.execute("SELECT price, admin FROM listings WHERE id=?", (ad["id"],)).fetchone()
        if old is None:
            c.execute(f"INSERT INTO listings({','.join(COLS)},first_seen,last_seen) VALUES({','.join('?' * len(COLS))},?,?)",
                      [ad[k] for k in COLS] + [ts, ts])
            c.execute("INSERT INTO price_history VALUES(?,?,?,?)", (ad["id"], ts, ad["price"], ad["admin"]))
            new += 1
        else:
            if old["price"] != ad["price"]:
                c.execute("INSERT INTO price_history VALUES(?,?,?,?)", (ad["id"], ts, ad["price"], ad["admin"]))
                changed += 1
            sets = ",".join(f"{k}=?" for k in COLS[1:])
            c.execute(f"UPDATE listings SET {sets}, last_seen=?, active=1 WHERE id=?", [ad[k] for k in COLS[1:]] + [ts, ad["id"]])
    if full and ads:
        # oferty, których nie było w pełnym skanie, uznajemy za zdjęte
        c.execute("UPDATE listings SET active=0 WHERE source=? AND last_seen<?", (source, ts))
    c.execute("INSERT INTO runs VALUES(?,?,?,?)", (ts, source, len(seen), int(full)))
    c.commit()
    print(f"  {source}: {len(seen)} ofert, nowych {new}, zmian ceny {changed}")


# ---------------------------------------------------------------- analiza
ALL_INCLUSIVE = {"lifespot"}  # cena zawiera już wszystkie opłaty


def parse_ts(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def area_bucket(a):
    for lo, hi in [(0, 30), (30, 40), (40, 50), (50, 65), (65, 85), (85, 9999)]:
        if lo <= a < hi:
            return f"{lo}-{hi if hi < 9999 else '+'}"
    return "?"


def scam_batch(uniq, window_min=45, min_count=4, min_discount=15):
    """Oznacza oferty z serii: ≥4 tanie ogłoszenia bez biura z jednego serwisu dodane w ciągu 45 min."""
    by_src = {}
    for r in uniq:
        t = parse_ts(r.get("created"))
        if t and not r.get("agency") and r["discount"] >= min_discount:
            by_src.setdefault(r["source"], []).append((t, r))
    for lst in by_src.values():
        lst.sort(key=lambda x: x[0])
        for i, (t0, _) in enumerate(lst):
            group = [r for t, r in lst[i:] if (t - t0).total_seconds() <= window_min * 60]
            if len(group) >= min_count:
                for r in group:
                    r["scam_batch"] = max(r.get("scam_batch", 0), len(group))


STREET_SKIP = {"ul", "ulica", "al", "aleja", "aleje", "pl", "plac", "os", "osiedle", "gen", "ks", "sw", "marsz", "prof", "dr",
               "rondo", "warszawa", "im", "bp", "kard", "mjr", "plk", "kpt", "inz", "por"}


def street_key(s):
    """„gen. Stanisława Skalskiego 21A” -> „skalskiego” (ostatni człon nazwy, bez numeru i skrótów)."""
    words = [w for w in zrodla.norm(s or "").split("-") if w and not any(ch.isdigit() for ch in w) and w not in STREET_SKIP]
    words = [w for w in words if len(w) >= 3]
    return words[-1] if words else None


def dedup_street(uniq):
    """Trzeci etap deduplikacji (bez współrzędnych): ta sama ulica, pokoje, metraż ±1,5 m² i cena ±3% na innych
    portalach => to samo mieszkanie, nawet gdy portale podają inną dzielnicę albo nie podają jej wcale."""
    by = {}
    for r in uniq:
        k = street_key(r.get("street"))
        if k and r["rooms"]:
            by.setdefault((k, r["rooms"]), []).append(r)
    drop = set()
    for g in by.values():
        g.sort(key=lambda r: (r["source"] != "otodom", r["first_seen"]))
        for i, keep in enumerate(g):
            if keep["id"] in drop:
                continue
            for q in g[i + 1:]:
                if q["id"] in drop or q["source"] == keep["source"]:
                    continue
                srcs = {keep["source"]} | {x["source"] for x in keep.get("dupes", [])}
                if q["source"] in srcs:
                    continue
                if abs(q["area"] - keep["area"]) <= 1.5 and abs(q["price"] - keep["price"]) <= 0.03 * keep["price"] \
                        and (not keep["district"] or not q["district"] or keep["district"] == q["district"]
                             or {keep["district"], q["district"]} <= NEIGHBOURS.get(keep["district"], set()) | {keep["district"]}):
                    keep["dupes"] = keep.get("dupes", []) + [{"source": q["source"], "url": q["url"]}] + q.get("dupes", [])
                    keep["first_seen"] = min(keep["first_seen"], q["first_seen"])
                    keep["district"] = keep["district"] or q["district"]
                    drop.add(q["id"])
    return [r for r in uniq if r["id"] not in drop]


# sąsiednie dzielnice – portale często różnią się przy granicach (np. Podleśna: Bielany / Żoliborz)
_NB = [("Bielany", "Żoliborz"), ("Bielany", "Bemowo"), ("Żoliborz", "Wola"), ("Żoliborz", "Śródmieście"), ("Wola", "Śródmieście"),
       ("Wola", "Ochota"), ("Wola", "Bemowo"), ("Ochota", "Śródmieście"), ("Ochota", "Mokotów"), ("Ochota", "Włochy"),
       ("Mokotów", "Śródmieście"), ("Mokotów", "Ursynów"), ("Mokotów", "Wilanów"), ("Ursynów", "Wilanów"), ("Włochy", "Ursus"),
       ("Bemowo", "Ursus"), ("Bemowo", "Włochy"), ("Praga-Północ", "Praga-Południe"), ("Praga-Północ", "Targówek"),
       ("Praga-Południe", "Wawer"), ("Praga-Południe", "Rembertów"), ("Targówek", "Białołęka"), ("Targówek", "Rembertów"),
       ("Praga-Północ", "Białołęka"), ("Wawer", "Wesoła"), ("Rembertów", "Wesoła"), ("Wola", "Włochy")]
NEIGHBOURS = {}
for _a, _b in _NB:
    NEIGHBOURS.setdefault(_a, set()).add(_b)
    NEIGHBOURS.setdefault(_b, set()).add(_a)

TOTAL_RE = re.compile(r"(?:całkowit\w*\s+(?:koszt\w*|kwot\w*|opłat\w*)|łączn\w*\s+(?:koszt\w*|kwot\w*|opłat\w*)|"
                      r"łącznie(?:\s+z\s+(?:opłat\w*|czynsz\w*|mediami))?|(?:razem|wraz)\s+z\s+czynsz\w*(?:\s+administracyjn\w*)?|koszt\s+całkowit\w*|"
                      r"(?:cena|czynsz\s+najmu|najem)\s+z\s+(?:czynsz\w*|opłat\w*)(?:\s+administracyjn\w*)?|"
                      r"all\s+inclusive|total\s+(?:cost|price|rent))"
                      r"[^\d\n]{0,25}?(\d{1,2}[ .\u00a0]?\d{3}(?:,\d{1,2})?)\s*(?:zł|pln|,-)", re.I)


def total_from_text(text, price):
    """Łączny miesięczny koszt (najem + czynsz) wprost z opisu, jeśli jest wiarygodny względem ceny najmu."""
    for m in TOTAL_RE.finditer(text or ""):
        v = float(m.group(1).replace(" ", "").replace(".", "").replace("\u00a0", "").replace(",", "."))
        if price < v <= price * 1.8 and v - price >= 100:
            return v
    return None


def analyze(c, with_pois=True):
    rows = [dict(r) for r in c.execute("SELECT * FROM listings WHERE active=1")]
    hist = {}
    for h in c.execute("SELECT id, ts, price FROM price_history ORDER BY ts"):
        hist.setdefault(h["id"], []).append((h["ts"][:10], h["price"]))
    rows = [r for r in rows if r["area"] and r["price"] and 10 <= r["area"] <= 400 and 800 <= r["price"] <= 60000
            and not ROOM_AD.search(r["title"]) and not SHORT_TERM.search(r["title"])]

    # deduplikacja: ta sama dzielnica, metraż, pokoje i cena => jedno mieszkanie z wieloma ogłoszeniami
    groups = {}
    for r in rows:
        key = (r["district"], round(r["area"]), r["rooms"], round(r["price"], -1))
        groups.setdefault(key, []).append(r)
    uniq = []
    for g in groups.values():
        g.sort(key=lambda r: (r["source"] != "otodom", r["first_seen"]))
        best = g[0]
        best["dupes"] = [{"source": x["source"], "url": x["url"]} for x in g[1:]]
        best["first_seen"] = min(x["first_seen"] for x in g)
        uniq.append(best)

    # uzupełnij czynsz i dzielnicę ze szczegółów (portale, które nie podają ich na liście)
    sz.ensure(c)
    details = {d["id"]: dict(d) for d in c.execute("SELECT * FROM details")}
    zdjecia.ensure(c)
    photo_res = {p["id"]: json.loads(p["result"]) for p in c.execute("SELECT id, result FROM photo_ai WHERE result IS NOT NULL")}
    anchors = [(d["lat"], d["lon"], r["district"]) for r in uniq if (d := details.get(r["id"])) and d["exact"] and d["lat"] and r["district"]]
    for r in uniq:
        d = details.get(r["id"])
        if not d:
            continue
        if r["admin"] is None and d.get("admin"):
            r["admin"] = d["admin"]
        if not r["district"] and d["lat"] and anchors:
            near = sorted(anchors, key=lambda a: (a[0] - d["lat"]) ** 2 + ((a[1] - d["lon"]) * 0.61) ** 2)[:7]
            r["district"] = max(set(x[2] for x in near), key=[x[2] for x in near].count)
        # drugi etap deduplikacji: te same współrzędne (±70 m), pokoje i metraż (±1,5 m²) => to samo mieszkanie
    geo = sorted([r for r in uniq if (d := details.get(r["id"])) and d["exact"] and d["lat"]], key=lambda r: details[r["id"]]["lat"])
    drop = set()
    for i, r in enumerate(geo):
        if r["id"] in drop:
            continue
        a = details[r["id"]]
        for q in geo[i + 1:]:
            b = details[q["id"]]
            if b["lat"] - a["lat"] > 0.0007:
                break
            if q["id"] in drop or q["source"] == r["source"] or q["rooms"] != r["rooms"]:
                continue
            if abs(b["lon"] - a["lon"]) < 0.001 and abs((q["area"] or 0) - (r["area"] or 0)) <= 1.5                     and abs(q["price"] - r["price"]) <= 0.08 * r["price"]:
                keep, lose = (r, q) if (r["source"] == "otodom" or q["source"] != "otodom") else (q, r)
                keep["dupes"] = keep.get("dupes", []) + [{"source": lose["source"], "url": lose["url"]}] + lose.get("dupes", [])
                drop.add(lose["id"])
                if lose is r:
                    break
    uniq = [r for r in uniq if r["id"] not in drop]
    uniq = dedup_street(uniq)

    # łączny koszt podany w opisie („całkowity koszt: 2 584 zł + prąd”) ma pierwszeństwo przed szacunkiem czynszu
    for r in uniq:
        if r["source"] in ALL_INCLUSIVE or (r["admin"] or 0) >= 100:
            continue
        d = details.get(r["id"]) or {}
        tot = total_from_text(f"{r['desc'] or ''} {d.get('desc') or ''}", r["price"])
        if tot:
            r["admin"] = round(tot - r["price"])
            r["total_stated"] = tot

    # czynsz administracyjny: brak / symboliczny => przyjmij medianę zł/m² z ofert, które go podają (ostrożnie)
    known = [r["admin"] / r["area"] for r in uniq if r["admin"] and r["admin"] >= 100]
    admin_ppm = statistics.median(known) if known else 12
    for r in uniq:
        r["admin_est"] = None
        if r["source"] in ALL_INCLUSIVE:
            r["admin"] = 0
        elif r["admin"] is None or r["admin"] < 100:
            r["admin_est"] = round(admin_ppm * r["area"] / 10) * 10
        r["total"] = r["price"] + (r["admin_est"] if r["admin_est"] is not None else r["admin"])
        r["ppm"] = r["total"] / r["area"]

    # mediany zł/m² w podziale: dzielnica × przedział metrażu, z fallbackiem do samego przedziału metrażu
    def med(keyf):
        d = {}
        for r in uniq:
            d.setdefault(keyf(r), []).append(r["ppm"])
        return {k: (statistics.median(v), len(v)) for k, v in d.items()}
    by_dist_area = med(lambda r: (r["district"], area_bucket(r["area"])))
    by_area = med(lambda r: area_bucket(r["area"]))
    by_dist = med(lambda r: r["district"])
    min_n = CFG["deal"]["min_group_size"]

    crit = CFG["criteria"]
    pois = sz.load_pois() if with_pois else {}
    if with_pois:
        pois = {**pois, "noise": sz.load_noise()}
    cutoff_dt = datetime.now(timezone.utc) - timedelta(hours=24)
    cutoff = cutoff_dt.isoformat()
    # pierwszy skan danego źródła to „baza” – nie oznaczamy go jako nowości ("~" > każdy znak ISO)
    first_run = {s: ts + "~" for s, ts in c.execute("SELECT source, MIN(ts) FROM runs GROUP BY source")}
    for r in uniq:
        m, n = by_dist_area.get((r["district"], area_bucket(r["area"])), (None, 0))
        if n < min_n:
            m, n = by_area[area_bucket(r["area"])]
        r["median_ppm"] = m
        r["discount"] = round((m - r["ppm"]) / m * 100, 1) if m else 0
        r["fair_total"] = round(m * r["area"]) if m else None
        h = hist.get(r["id"], [])
        r["history"] = h
        r["price_drop"] = round(h[0][1] - h[-1][1]) if len(h) > 1 and h[-1][1] < h[0][1] else 0
        # nowe = opublikowane w ostatnich 24h (data z portalu), albo wykryte w tym czasie, ale nie w pierwszym skanie
        created = parse_ts(r["created"])
        r["is_new"] = bool(created and created >= cutoff_dt) or (r["first_seen"] >= cutoff and r["first_seen"] > first_run.get(r["source"], ""))
        text = f"{r['title']} {r['desc']}"
        r["no_fee"] = bool(r["private"]) or bool(NO_FEE.search(text))
        # wynik okazji: rabat względem rynku + bonusy
        score = r["discount"]
        score += 6 if r["no_fee"] else 0
        score += min(r["price_drop"] / r["total"] * 100, 10) if r["price_drop"] else 0
        score += 3 if r["is_new"] else 0
        # skrajnie tanio = zwykle przynęta, błąd w ogłoszeniu albo coś „nie tak” – nie licz jako okazja
        r["suspect"] = r["discount"] >= CFG["deal"]["suspect_discount_pct"]
        if r["suspect"]:
            score = CFG["deal"]["min_discount_pct"] - 1
        r["score"] = round(score, 1)
        r["deal"] = CFG["deal"]["min_discount_pct"] <= r["discount"] and not r["suspect"]
        r["_photo"] = photo_res.get(r["id"])
        sz.apply(r, details.get(r["id"]), pois, crit)
    # seria tanich ofert „od osoby prywatnej” dodanych w krótkim czasie = typowy schemat oszustwa
    scam_batch(uniq)
    W = {**sz.DEFAULT_W, **(crit.get("value") or {})}
    for r in uniq:
        if r.get("scam_batch"):
            sz.apply_value(r, crit, W)

    # nadwyżka liczona względem typowej oferty spełniającej podstawowe warunki (0 = typowa)
    pool = [r["surplus"] for r in uniq if r["basic_ok"]]
    med = statistics.median(pool) if pool else 0
    for r in uniq:
        r["surplus"] = round(r["surplus"] - med, -1)
        r["worth"] = r["total"] + r["surplus"]
        r["fit"] = r["surplus"]
        if r.pop("_over", 0) > 0 and r["surplus"] < crit.get("stretch_min_surplus", 10 ** 6):
            r["match"] = r["near"] = r["basic_ok"] = False
    stats = {
        "districts": sorted(
            [{"name": k or "?", "median_ppm": round(v[0], 1), "n": v[1],
              "median_total": round(statistics.median([r["total"] for r in uniq if r["district"] == k]))}
             for k, v in by_dist.items()], key=lambda x: -x["median_ppm"]),
        "total": len(uniq), "raw": len(rows),
    }
    return uniq, stats


# ---------------------------------------------------------------- powiadomienia
def notify(c, uniq):
    tg = CFG.get("telegram") or {}
    if not tg.get("bot_token") or not tg.get("chat_id"):
        return
    picks = [r for r in uniq if r["match"] and (r["is_new"] or r["price_drop"])]
    done = {x["id"] for x in c.execute("SELECT id FROM listings WHERE notified=1")}
    for r in sorted(picks, key=lambda r: -r["fit"]):
        if r["id"] in done:
            continue
        msg = (f"🏠 {r['title']}\n{r['district']} · {r['area']:.0f} m² · {r['rooms']} pok.\n"
               f"{r['total']:.0f} zł/mies. (rynek ≈ {r['fair_total']} zł, −{r['discount']}%)\n{r['url']}")
        data = urllib.parse.urlencode({"chat_id": tg["chat_id"], "text": msg}).encode()
        try:
            urllib.request.urlopen(f"https://api.telegram.org/bot{tg['bot_token']}/sendMessage", data, timeout=20)
            c.execute("UPDATE listings SET notified=1 WHERE id=?", (r["id"],))
        except urllib.error.URLError as e:
            print("  ! Telegram:", e)
    c.commit()


# ---------------------------------------------------------------- dashboard
UI_FIELDS = ["id", "source", "url", "title", "price", "admin", "admin_est", "total", "area", "rooms", "floor", "district",
             "subdistrict", "street", "agency", "photo", "first_seen", "created", "discount", "fair_total", "price_drop",
             "is_new", "no_fee", "suspect", "match", "near", "fit", "pros", "cons", "missing", "year", "lat", "lon",
             "loc_exact", "zabka_m", "gym_m", "shop_m", "free_from", "deposit", "dupes", "over_budget", "garage",
             "surplus", "worth", "parts", "to_confirm", "noise_m", "photo_ai", "scam_batch", "almost", "almost_why", "institutional", "building_type", "floors_total", "closed",
             "garage_paid", "ac", "balcony", "furnished", "dishwasher", "washer", "lift"]
SOURCE_NAMES = {"otodom": "Otodom", "olx": "OLX", "morizon": "Morizon/Gratka", "nieruchomosci-online": "Nieruchomości-online",
                "domiporta": "Domiporta", "adresowo": "Adresowo", "lifespot": "LifeSpot", "vantage": "Vantage Rent"}


def report(c):
    uniq, stats = analyze(c)
    # na stronę trafiają oferty, które przechodzą podstawowe warunki (cena, metraż, pokoje, piętro) – reszta to statystyki
    shown = [r for r in uniq if r["basic_ok"] or r.get("almost")]
    data = []
    for r in shown:
        d = {k: r.get(k) for k in UI_FIELDS}
        d["fit"] = round(r["fit"])

        if d["photo"] and not str(d["photo"]).startswith("https://"):
            d["photo"] = None
        data.append(d)
    runs = [dict(x) for x in c.execute("SELECT source, MAX(ts) ts, MAX(count) count FROM runs GROUP BY source")]
    per_source = {}
    for r in uniq:
        per_source[r["source"]] = per_source.get(r["source"], 0) + 1
    payload = {"ads": data, "stats": stats, "criteria": CFG["criteria"], "runs": runs, "sources": SOURCE_NAMES,
               "per_source": per_source, "generated": datetime.now().strftime("%Y-%m-%d %H:%M")}
    (ROOT / "site").mkdir(exist_ok=True)
    (ROOT / "site" / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (ROOT / "site" / "index.html").write_text((ROOT / "strona.html").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Strona: {ROOT / 'site'}  ({stats['total']} unikalnych mieszkań z {len(per_source)} źródeł, na stronie {len(data)}, "
          f"spełnia wszystkie warunki: {sum(1 for r in uniq if r['match'])}, brakuje 1 cechy: {sum(1 for r in uniq if r['near'])})")
    return uniq


def main():
    args = sys.argv[1:]
    c = db()
    if "--report" not in args and "--photo-sample" not in args:
        quick = "--quick" in args
        sc = CFG["scraping"]
        only = args[args.index("--only") + 1] if "--only" in args else None
        if only in (None, "otodom"):
            print("Otodom…")
            store(c, scrape_otodom(5 if quick else sc["otodom_max_pages"]), "otodom", not quick)
        if only in (None, "olx"):
            print("OLX…")
            store(c, scrape_olx(3 if quick else sc["olx_max_pages"]), "olx", not quick)
        for name, fn in zrodla.SOURCES.items():
            if only not in (None, name):
                continue
            print(f"{name}…")
            pages = sc.get("quick_pages", {}).get(name, 2) if quick else sc.get("max_pages", {}).get(name, 50)
            minutes = sc.get("source_minutes", {}).get(name, sc.get("source_minutes_default", 15))
            try:
                tf = timed_fetch(minutes)
                ads = fn(tf, pages, sc["delay_seconds"])
                # pełny skan przerwany limitem czasu nie może oznaczać reszty ofert jako zdjętych
                store(c, ads, name, not quick and not tf.expired)
            except Exception as e:  # jedno zepsute źródło nie może zatrzymać reszty
                print(f"  ! {name}: {type(e).__name__}: {e}")
        # doczytaj szczegóły ofert, które przechodzą podstawowe filtry (cena, metraż, pokoje, piętro)
        uniq, _ = analyze(c, with_pois=False)
        crit_ = CFG["criteria"]
        sz.enrich(c, [r for r in uniq if r["basic_ok"] or sz.almost_reasons(r, crit_) is not None],
                  timed_fetch(CFG["scraping"].get("details_minutes", 60)), CFG["scraping"]["delay_seconds"])
        # zdjęcia: oceniamy oferty, które przechodzą twarde warunki (najlepsze najpierw)
        pc = CFG.get("photos") or {}
        uniq, _ = analyze(c)
        zdjecia.run(c, [r for r in uniq if r["basic_ok"]], fetch, pc,
                    pc.get("per_run_quick", 80) if quick else pc.get("per_run_full", 700))
    if "--photo-sample" in args:
        n = int(args[args.index("--photo-sample") + 1])
        uniq, _ = analyze(c)
        cand = sorted([r for r in uniq if r["basic_ok"]], key=lambda r: -r["surplus"])
        # próbka: najlepsze oferty z różnych źródeł
        sample, srcs = [], {}
        for r in cand:
            if srcs.get(r["source"], 0) < 3:
                sample.append(r); srcs[r["source"]] = srcs.get(r["source"], 0) + 1
            if len(sample) >= n:
                break
        zdjecia.run(c, sample, fetch, {**(CFG.get("photos") or {}), "enabled": True}, n)
        for r in sample:
            row = c.execute("SELECT result, n_images FROM photo_ai WHERE id=?", (r["id"],)).fetchone()
            print("PROBKA", json.dumps({"id": r["id"], "url": r["url"], "title": r["title"], "n_images": row["n_images"] if row else 0,
                                        "result": json.loads(row["result"]) if row and row["result"] else None}, ensure_ascii=False))
    uniq = report(c)
    notify(c, uniq)


if __name__ == "__main__":
    main()
