"""Tracker rynku najmu mieszkań w Warszawie (Otodom + OLX).

Użycie:
    python tracker.py            # pełny skan + dashboard
    python tracker.py --quick    # tylko najnowsze strony (szybkie odświeżenie)
    python tracker.py --report   # tylko przebuduj dashboard z bazy
"""
import json, os, re, sqlite3, statistics, sys, time, html, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import szczegoly as sz
import zrodla
import zdjecia
import teczka
import straz
STATE = Path(__file__).parent / "data"   # cały stan (baza, cache) w jednym folderze – stały klucz cache w GitHub Actions
STATE.mkdir(exist_ok=True)
zrodla.VANTAGE_CACHE = STATE / "vantage_cache.json"

ROOT = Path(__file__).parent
DB = STATE / "rynek.db"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def apply_month_override(cfg, month=None):
    """photos.budget_month_override {"RRRR-MM": limit} – jednorazowo wyższy limit AI na dany miesiąc.
    Podnosi o tyle samo próg rynku (market.until_usd_month), żeby zapas na listę i teczki został ten sam."""
    pc = cfg.get("photos") or {}
    new = (pc.get("budget_month_override") or {}).get(month or time.strftime("%Y-%m"))
    if not isinstance(new, (int, float)):
        return cfg
    base = float(pc.get("budget_usd_month", 7.0))
    pc["budget_usd_month"] = float(new)
    mk = pc.get("market")
    if isinstance(mk, dict) and "until_usd_month" in mk:
        mk["until_usd_month"] = round(float(mk["until_usd_month"]) + float(new) - base, 2)
    return cfg


apply_month_override(CFG)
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
# „bezpośrednio” tylko jako sposób wynajmu („oferta bezpośrednio”, „BEZPOŚREDNIO!”, „bezpośrednio od właściciela”),
# a nie „bezpośrednio do metra / do kuchni”
NO_FEE = re.compile(r"bez\s+prowizji|(?:oferta|wynajem|najem|wynajmę|wynajme|ogłoszenie)\s+bezpo[śs]redni|"
                    r"bezpo[śs]rednio\s*(?:[!:|/]|od\s+w[łl]a[śs]ciciel|-\s)|^\W*bezpo[śs]rednio\b|"
                    r"(?<!nie\s)od\s+w[łl]a[śs]ciciela", re.I | re.M)
# czynsz administracyjny wliczony w cenę – nie doliczaj szacunku
ADMIN_INCLUDED = re.compile(r"czynsz\w*[^.\n]{0,40}(?:w\s+cen|wliczon)|cena\s+zawiera[^.\n]{0,30}czynsz|"
                            r"(?:w\s+cen\w*|wliczon\w*)[^.\n]{0,20}czynsz|"
                            # „3 000 zł z czynszem”, „razem z czynszem”, „łącznie z czynszem” (ale nie „+ czynsz”)
                            r"(?:\d\s*(?:zł|pln|,-)|razem|wraz|łącznie|lacznie)\s*z\s+czynszem\b(?!\s*(?:administracyjnym\s*)?(?:w\s+wysoko|\d|ok))", re.I)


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


def probe(url):
    """True = ogłoszenie zdjęte (404/410, przekierowanie poza ogłoszenie, komunikat portalu), False = działa, None = nie wiadomo."""
    try:
        resp = urllib.request.urlopen(urllib.request.Request(url, headers=HEADERS), timeout=30)
        t, final = resp.read().decode("utf-8", "replace"), resp.geturl()
    except urllib.error.HTTPError as e:
        return True if e.code in (404, 410) else None
    except Exception:
        return None
    seg = urllib.parse.urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    if final != url and seg and seg not in final:
        return True
    return zrodla.is_gone(t)


ADMIN_WORDS = r"(?:czynsz\w*|opłat\w*)\s+(?:administracyjn\w*|eksploatacyjn\w*|dla\s+(?:administracji|wspólnoty|spółdzielni)|do\s+(?:administracji|wspólnoty|spółdzielni))|zaliczk\w*\s+(?:na\s+)?media|opłaty\s+za\s+media"
ADMIN_AFTER = re.compile(r"(?:" + ADMIN_WORDS + r")[^\d\n]{0,25}?(\d[\d\s\xa0]{1,5})(?:[.,]\d{2})?\s*(?:zł|pln|złotych)", re.I)
ADMIN_BEFORE = re.compile(r"\+\s*(\d[\d\s\xa0]{1,5})(?:[.,]\d{2})?\s*(?:zł|pln)?\s*(?:" + ADMIN_WORDS + r")", re.I)


def admin_from_text(text, price):
    """Czynsz administracyjny / zaliczki na media podane w opisie (zł/mies.) albo None."""
    for rx in (ADMIN_BEFORE, ADMIN_AFTER):
        for m in rx.finditer(text or ""):
            ctx = text[max(0, m.start() - 25): m.start()] + text[m.end(): m.end() + 15]
            if re.search(r"kaucj|wspóln\w*\s+(?:kaucj)|jednoraz", ctx, re.I):
                continue
            v = int(re.sub(r"\D", "", m.group(1)))
            if 100 <= v <= 1500 and v < price:
                return v
    return None


def price_changed(old_price, old_admin, price, admin):
    """Nowy punkt historii: zmiana najmu albo zmiana czynszu (gdy oba znane – brak czynszu w jednym skanie to nie zmiana)."""
    return old_price != price or (old_admin is not None and admin is not None and old_admin != admin)


def cost_history(raw, price, total):
    """[(data, najem, czynsz)] -> [[data, najem, koszt całkowity]]. Koszt w punkcie = obecny koszt minus różnica najmu
    i różnica czynszu (czynsz nieznany w danym skanie = ostatni znany). Ostatni punkt zawsze równy obecnemu kosztowi."""
    pts = [p for p in raw if p[1]]
    if not pts or not price or total is None:
        return [[d, p] for d, p, *_ in pts]
    adm, carry = [], None
    for _, _, a in pts:
        carry = a if a is not None else carry
        adm.append(carry)
    first = next((a for a in adm if a is not None), None)
    adm = [a if a is not None else first for a in adm]
    cur_adm = adm[-1]
    out = []
    for (d, p, _), a in zip(pts, adm):
        t = total - (price - p) - ((cur_adm - a) if a is not None and cur_adm is not None else 0)
        out.append([d, p, round(t)])
    return out


def demote_stretch(r, over, crit):
    """Ponad budżet (w granicy stretch), ale bez dużej nadwyżki wartości: zamiast znikać ze strony trafia do „Tuż obok”,
    o ile budżet to jedyny złamany warunek (brak wymaganych cech = dwa problemy => ukryta, jak w almost_reasons)."""
    if over <= 0 or r["surplus"] >= crit.get("stretch_min_surplus", 10 ** 6):
        return
    was_ok = r["basic_ok"]
    r["match"] = r["near"] = r["basic_ok"] = False
    if was_ok and not r.get("missing"):
        r["almost"] = True
        r["almost_why"] = [f"{r['total']:.0f} zł – {over:.0f} zł ponad budżet"]


def check_alive(c, uniq, n=400, max_age_h=20, minutes=12, delay=0.8, checker=None):
    """Czy linki do czołówki rankingu jeszcze działają – zdjęte ogłoszenia znikają ze strony
    (a gdy to samo mieszkanie jest na innym portalu, pokazuje się tamto ogłoszenie). Ta sama metoda i to samo
    podwójne potwierdzenie co strażnik (straz.py)."""
    sz.ensure_alive(c)
    straz.ensure(c)
    checker = checker or straz.check
    old = (datetime.now(timezone.utc) - timedelta(hours=max_age_h)).isoformat()
    recent = {row[0] for row in c.execute("SELECT id FROM alive WHERE checked>=?", (old,))} | \
        {row[0] for row in c.execute("SELECT id FROM watch WHERE checked>=?", (old,))}
    # wszystko, co może trafić do turnieju „Finaliści” (match / near / almost), od najlepszych
    top = sorted([r for r in uniq if r.get("match") or r.get("near") or r.get("almost")], key=lambda r: -r["surplus"])[:n]
    deadline, n_chk, gone = time.time() + minutes * 60, 0, []
    for r in top:
        if r["id"] in recent or time.time() > deadline:
            continue
        out = straz.record(c, r["id"], r["url"], checker(r["url"], r["source"]))
        time.sleep(delay)
        if out == "unknown":
            continue
        n_chk += 1
        if out == "gone":
            gone.append(r["id"])
    c.commit()
    print(f"Linki: sprawdzono {n_chk} z {len(top)} kandydatów, zdjętych {len(gone)}" + (f" ({', '.join(gone[:5])})" if gone else ""))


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
    a = {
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
    # wspólne poprawki: czynsz = cena => nieznany, pokoje z tytułu, dzielnica z ulicy (gdy brak)
    a = zrodla.fix(a)
    return None if zrodla.is_room_ad(a["title"], "", a["area"]) else a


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
    # dzielnicę na OLX wybiera ogłoszeniodawca i często się myli („…Gibalskiego 19 Wola” z dzielnicą Śródmieście);
    # gdy tytuł wprost podaje jedną dzielnicę (nie „Wola Park” itp.), ufamy tytułowi
    district = zrodla.explicit_district(a.get("title") or "") or loc.get("districtName")
    ad = {
        "id": f"olx:{a['id']}",
        "source": "olx",
        "url": a["url"],
        "title": a.get("title") or "",
        "price": price,
        "admin": _num(g("rent")),
        "area": _num(g("m")),
        "rooms": rooms,
        "floor": floor,
        "district": district,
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
    ad = zrodla.fix(ad)
    return None if zrodla.is_room_ad(ad["title"], ad["desc"], ad["area"]) else ad


# ---------------------------------------------------------------- baza
SCHEMA = """
CREATE TABLE IF NOT EXISTS listings(
  id TEXT PRIMARY KEY, source TEXT, url TEXT, title TEXT, price REAL, admin REAL, area REAL, rooms INT,
  floor INT, district TEXT, subdistrict TEXT, street TEXT, private INT, agency TEXT, pets INT, furnished INT,
  photo TEXT, created TEXT, lat REAL, lon REAL, desc TEXT,
  first_seen TEXT, last_seen TEXT, active INT DEFAULT 1, notified INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS price_history(id TEXT, ts TEXT, price REAL, admin REAL);
CREATE TABLE IF NOT EXISTS runs(ts TEXT, source TEXT, count INT, full INT);
CREATE TABLE IF NOT EXISTS alerts(key TEXT PRIMARY KEY, ts TEXT, info TEXT);
"""
COLS = ["id", "source", "url", "title", "price", "admin", "area", "rooms", "floor", "district", "subdistrict", "street",
        "private", "agency", "pets", "furnished", "photo", "created", "lat", "lon", "desc"]


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    # migracja: tryb skanu i błąd źródła w tabeli runs (do oceny zdrowia źródeł)
    have = {x[1] for x in c.execute("PRAGMA table_info(runs)")}
    for col in ("mode", "err"):
        if col not in have:
            c.execute(f"ALTER TABLE runs ADD COLUMN {col} TEXT")
    c.commit()
    return c


def guard_cfg():
    return {"min_full_ratio": 0.7, "min_total_ratio": 0.4, "min_detailed_share": 0.1,
            "live_url": "https://kstachurski.github.io/najem-warszawa/data.json", **(CFG.get("guard") or {})}


def log_run(c, source, count, full, mode=None, err=None, ts=None):
    c.execute("INSERT INTO runs(ts, source, count, full, mode, err) VALUES(?,?,?,?,?,?)",
              (ts or now(), source, count, int(bool(full)), mode or ("full" if full else "quick"), err))
    c.commit()


def store(c, ads, source, full, mode=None, err=None):
    ts = now()
    active_before = c.execute("SELECT COUNT(*) FROM listings WHERE source=? AND active=1", (source,)).fetchone()[0]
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
            if price_changed(old["price"], old["admin"], ad["price"], ad["admin"]):
                c.execute("INSERT INTO price_history VALUES(?,?,?,?)", (ad["id"], ts, ad["price"], ad["admin"]))
                changed += 1
            sets = ",".join(f"{k}=?" for k in COLS[1:])
            c.execute(f"UPDATE listings SET {sets}, last_seen=?, active=1 WHERE id=?", [ad[k] for k in COLS[1:]] + [ts, ad["id"]])
    if full and ads:
        # oferty, których nie było w pełnym skanie, uznajemy za zdjęte – chyba że skan przyniósł podejrzanie mało
        # (blokada portalu, przerwana paginacja): wtedy nie ruszamy reszty, żeby nie „wyczyścić” bazy
        ratio = guard_cfg()["min_full_ratio"]
        if active_before >= 20 and len(seen) < ratio * active_before:
            msg = (f"pełny skan dał tylko {len(seen)} z {active_before} aktywnych ofert – "
                   f"nie oznaczam pozostałych jako zdjętych")
            print(f"  ! {source}: {msg}")
            err = f"{err}; {msg}" if err else msg
        else:
            c.execute("UPDATE listings SET active=0 WHERE source=? AND last_seen<?", (source, ts))
    c.commit()
    log_run(c, source, len(seen), full, mode, err, ts)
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
                    keep["dupes"] = keep.get("dupes", []) + [{"source": q["source"], "url": q["url"], "id": q["id"]}] + q.get("dupes", [])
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

TOTAL_RE = re.compile(r"(?:całkowit\w*\s+(?:miesięczn\w*\s+)?(?:koszt\w*|kwot\w*|opłat\w*)|łączn\w*\s+(?:miesięczn\w*\s+)?(?:koszt\w*|kwot\w*|opłat\w*)|"
                      r"łącznie(?:\s+z\s+(?:opłat\w*|czynsz\w*|mediami))?|(?:razem|wraz)\s+z\s+czynsz\w*(?:\s+administracyjn\w*)?|koszt\s+całkowit\w*|"
                      r"(?:cena|czynsz\s+najmu|najem)\s+z\s+(?:czynsz\w*|opłat\w*)(?:\s+administracyjn\w*)?|"
                      r"all\s+inclusive|total\s+(?:cost|price|rent))"
                      r"[^\d\n]{0,25}?(\d{1,2}[ .\u00a0]?\d{3}(?:,\d{1,2})?)\s*(?:zł|pln|,-)", re.I)


def street_from_title(title):
    """„… | ul. Wiktorska | …” / „Stańczyka 5, Wola, …” -> nazwa ulicy z tytułu albo None."""
    m = re.search(r"\b(?:ul\.|ulica|al\.|aleja)\s+([A-ZŁŚŻŹĆÓ][\wąćęłńóśźż.-]+(?:\s+[A-ZŁŚŻŹĆÓ][\wąćęłńóśźż-]+)?)", title or "")
    return m.group(1) if m else None


def pin_check(uniq, details, radius_km=1.2, k=6):
    """Pinezka vs dzielnica: gdy wszyscy najbliżsi sąsiedzi (dokładne lokalizacje) leżą w innej dzielnicy,
    a ulica jednoznacznie wskazuje dzielnicę z ogłoszenia – pinezka jest zła (np. Rembielińska na Bemowie):
    pokazuj lokalizację jako przybliżoną. Gdy ulica wskazuje dzielnicę sąsiadów – popraw dzielnicę."""
    pts = [(details[r["id"]]["lat"], details[r["id"]]["lon"], r["district"], r["id"]) for r in uniq
           if (d := details.get(r["id"])) and d["exact"] and d["lat"] and r["district"]]
    if len(pts) < 50:
        return
    for r in uniq:
        d = details.get(r["id"])
        if not d or not d["exact"] or not d["lat"] or not r["district"]:
            continue
        near = sorted(((((p[0] - d["lat"]) * 111) ** 2 + ((p[1] - d["lon"]) * 68) ** 2) ** .5, p[2]) for p in pts if p[3] != r["id"])[:k]
        if len(near) < k or near[-1][0] > radius_km:
            continue
        ds = {x[1] for x in near}
        if len(ds) != 1 or r["district"] in ds:
            continue
        other = ds.pop()
        by_street = zrodla.street_district(r.get("street")) or zrodla.street_district(street_from_title(r["title"]))
        if by_street == r["district"]:
            details[r["id"]] = {**d, "exact": 0}
        elif by_street == other:
            r["district"] = other


def total_from_text(text, price):
    """Łączny miesięczny koszt (najem + czynsz) wprost z opisu, jeśli jest wiarygodny względem ceny najmu."""
    for m in TOTAL_RE.finditer(text or ""):
        v = float(m.group(1).replace(" ", "").replace(".", "").replace("\u00a0", "").replace(",", "."))
        if price < v <= price * 1.8 and v - price >= 100:
            return v
    return None


DISABLED = set(CFG.get("scraping", {}).get("disabled_sources") or [])   # np. Gratka = te same ogłoszenia co Morizon


def analyze(c, with_pois=True):
    rows = [dict(r) for r in c.execute("SELECT * FROM listings WHERE active=1") if r["source"] not in DISABLED]
    hist = {}
    for h in c.execute("SELECT id, ts, price, admin FROM price_history ORDER BY ts"):
        hist.setdefault(h["id"], []).append((h["ts"][:10], h["price"], h["admin"]))
    gone = sz.gone_ids(c)
    rows = [r for r in rows if r["id"] not in gone]
    for r in rows:  # czynsz ≈ cena najmu = wpisano najem w pole czynszu (także w starszych wpisach bazy)
        if r["admin"] and r["price"] and r["admin"] >= 0.95 * r["price"]:
            r["admin"] = None
    rows = [r for r in rows if r["area"] and r["price"] and 10 <= r["area"] <= 400 and 800 <= r["price"] <= 60000
            and not ROOM_AD.search(r["title"]) and not SHORT_TERM.search(r["title"])
            and not zrodla.is_room_ad(r["title"], r["desc"], r["area"])]

    # deduplikacja: ta sama dzielnica, metraż, pokoje i cena => jedno mieszkanie z wieloma ogłoszeniami
    groups = {}
    for r in rows:
        key = (r["district"], round(r["area"]), r["rooms"], round(r["price"], -1))
        groups.setdefault(key, []).append(r)
    uniq = []
    split = []
    for g in groups.values():  # różne znane ulice => różne mieszkania (np. Wynalazek i Pyjasa przy tej samej cenie)
        by_st = {}
        for r in g:
            by_st.setdefault(street_key(r.get("street")) or street_key(street_from_title(r["title"])), []).append(r)
        named = [v for k, v in by_st.items() if k]
        if len(named) <= 1:
            split.append(g)
            continue
        named.sort(key=len, reverse=True)
        named[0] += by_st.get(None, [])   # oferty bez ulicy dołącz do największej grupy
        split += named
    # dwa ogłoszenia z TEGO SAMEGO portalu to dwa różne mieszkania (np. dwa lokale 40 m² po 3300 zł w jednym budynku)
    split2 = []
    for g in split:
        buckets = []
        for r in sorted(g, key=lambda r: r["first_seen"]):
            b = next((b for b in buckets if all(x["source"] != r["source"] for x in b)), None)
            (b.append(r) if b is not None else buckets.append([r]))
        split2 += buckets
    split = split2
    for g in split:
        g.sort(key=lambda r: (r["source"] != "otodom", r["first_seen"]))
        best = g[0]
        best["dupes"] = [{"source": x["source"], "url": x["url"], "id": x["id"]} for x in g[1:]]
        best["first_seen"] = min(x["first_seen"] for x in g)
        uniq.append(best)

    # uzupełnij czynsz i dzielnicę ze szczegółów (portale, które nie podają ich na liście)
    sz.ensure(c)
    details = {d["id"]: dict(d) for d in c.execute("SELECT * FROM details")}
    for x in [*details.values(), *rows]:   # opisy zapisane wcześniej z „&nbsp;”
        x["desc"] = sz.clean_text(x.get("desc"))
    zdjecia.ensure(c)
    photo_res = {p["id"]: json.loads(p["result"]) for p in c.execute("SELECT id, result FROM photo_ai WHERE result IS NOT NULL")}
    gal = zdjecia.gallery(c)
    ai2 = zdjecia.second_opinions(c)
    dos = teczka.dossiers(c)   # teczka (Sonnet) zastępuje drugą opinię – ma te same pola
    for i, d in dos.items():
        ai2[i] = {k: d[k] for k in ("interior", "taste", "building", "layout", "verdict", "why", "model") if k in d}
    area_ai = teczka.areas(c)
    anchors = [(d["lat"], d["lon"], r["district"]) for r in uniq if (d := details.get(r["id"])) and d["exact"] and d["lat"] and r["district"]]
    for r in uniq:
        d = details.get(r["id"])
        if not d:
            continue
        if r["admin"] is None and d.get("admin"):
            r["admin"] = d["admin"]
        if d.get("district") and d["district"] != r["district"]:
            r["district"] = d["district"]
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
                keep["dupes"] = keep.get("dupes", []) + [{"source": lose["source"], "url": lose["url"], "id": lose["id"]}] + lose.get("dupes", [])
                drop.add(lose["id"])
                if lose is r:
                    break
    uniq = [r for r in uniq if r["id"] not in drop]
    uniq = dedup_street(uniq)

    pin_check(uniq, details)
    titles = {r["id"]: r["title"] for r in rows}
    sz.resolve_years(uniq, details, titles)

    # łączny koszt podany w opisie („całkowity koszt: 2 584 zł + prąd”) ma pierwszeństwo przed szacunkiem czynszu
    for r in uniq:
        if r["source"] in ALL_INCLUSIVE or (r["admin"] or 0) >= 100:
            continue
        d = details.get(r["id"]) or {}
        tot = total_from_text(f"{r['desc'] or ''} {d.get('desc') or ''}", r["price"])
        if tot:
            r["admin"] = round(tot - r["price"])
            r["total_stated"] = tot

    # czynsz administracyjny podany tylko w opisie („+ 860 czynsz administracyjny”, „Zaliczki na media: 450 zł”)
    for r in uniq:
        if r["source"] in ALL_INCLUSIVE or (r["admin"] or 0) >= 100:
            continue
        d = details.get(r["id"]) or {}
        a = admin_from_text(f"{r['desc'] or ''} {d.get('desc') or ''}", r["price"])
        if a:
            r["admin"] = a

    # czynsz administracyjny: brak / symboliczny => przyjmij medianę zł/m² z ofert, które go podają (ostrożnie)
    known = [r["admin"] / r["area"] for r in uniq if r["admin"] and r["admin"] >= 100]
    admin_ppm = statistics.median(known) if known else 12
    for r in uniq:
        r["admin_est"] = None
        if r["source"] in ALL_INCLUSIVE or ((r["admin"] is None or r["admin"] < 100) and ADMIN_INCLUDED.search(f"{r['title']} {r.get('desc') or ''}")):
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
    seen_from = CFG["criteria"].get("seen_from") or ""
    # pierwszy skan danego źródła to „baza” – nie oznaczamy go jako nowości ("~" > każdy znak ISO)
    first_run = {s: ts + "~" for s, ts in c.execute("SELECT source, MIN(ts) FROM runs GROUP BY source")}
    for r in uniq:
        m, n = by_dist_area.get((r["district"], area_bucket(r["area"])), (None, 0))
        if n < min_n:
            m, n = by_area[area_bucket(r["area"])]
        r["median_ppm"] = m
        r["discount"] = round((m - r["ppm"]) / m * 100, 1) if m else 0
        r["fair_total"] = round(m * r["area"]) if m else None
        h = [(d, p) for d, p, _ in hist.get(r["id"], [])]
        r["_hist_raw"] = hist.get(r["id"], [])
        r["history"] = h
        r["price_drop"] = round(h[0][1] - h[-1][1]) if len(h) > 1 and h[-1][1] < h[0][1] else 0
        # nowe = opublikowane w ostatnich 24h (data z portalu), albo wykryte w tym czasie, ale nie w pierwszym skanie
        created = parse_ts(r["created"])
        r["is_new"] = bool(created and created >= cutoff_dt) or (r["first_seen"] >= cutoff and r["first_seen"] > first_run.get(r["source"], ""))
        if seen_from and r["first_seen"] < seen_from:   # wszystko sprzed punktu startowego = już widziane
            r["is_new"] = False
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
        r["photo_ai2"] = ai2.get(r["id"])
        if r["_photo"] and r["photo_ai2"]:   # druga, dokładniejsza opinia ma pierwszeństwo co do wnętrza i gustu
            r["_photo"] = {**r["_photo"], **{k: r["photo_ai2"][k] for k in ("interior", "taste", "layout") if k in r["photo_ai2"]}}
        r["dossier"] = dos.get(r["id"])
        r["photos"] = gal.get(r["id"]) or next((gal[d["id"]] for d in r.get("dupes") or [] if d.get("id") in gal), None)
        sz.apply(r, details.get(r["id"]), pois, crit)
    for r in uniq:   # przewodnik po okolicy (kratka ~110×70 m)
        r["area_ai"] = area_ai.get(teczka.cell(r["lat"], r["lon"])) if r.get("lat") and r.get("lon") and r.get("loc_exact") else None
    # seria tanich ofert „od osoby prywatnej” dodanych w krótkim czasie = typowy schemat oszustwa
    scam_batch(uniq)
    W = {**sz.DEFAULT_W, **(crit.get("value") or {})}
    for r in uniq:
        if r.get("scam_batch"):
            sz.apply_value(r, crit, W)
    sz.risk_batch(uniq)   # to samo zdjęcie w kilku ogłoszeniach => sygnał ryzyka

    # nadwyżka liczona względem typowej oferty spełniającej podstawowe warunki (0 = typowa)
    pool = [r["surplus"] for r in uniq if r["basic_ok"]]
    med = statistics.median(pool) if pool else 0
    for r in uniq:
        r["surplus"] = round(r["surplus"] - med, -1)
        r["worth"] = r.get("total_base", r["total"]) + r["surplus"]
        r["fit"] = r["surplus"]
        demote_stretch(r, r.pop("_over", 0), crit)
    for r in uniq:   # historia kosztu całkowitego (najem + czynsz + stałe dopłaty), liczona względem obecnego kosztu
        r["history"] = cost_history(r.pop("_hist_raw", []), r["price"], r["total"])
    stats = {
        "districts": sorted(
            [{"name": k or "?", "median_ppm": round(v[0], 1), "n": v[1],
              "median_total": round(statistics.median([r["total"] for r in uniq if r["district"] == k]))}
             for k, v in by_dist.items()], key=lambda x: -x["median_ppm"]),
        "total": len(uniq), "raw": len(rows),
    }
    return uniq, stats


# ---------------------------------------------------------------- zdrowie źródeł
HEALTH_DEFAULTS = {"fail_ratio": 0.3, "warn_ratio": 0.6, "history": 14, "stale_hours": 30}
STATUS_PL = {"ok": "OK", "warn": "UWAGA", "fail": "AWARIA"}
TIMEOUT_MSG = "przerwano limitem czasu"


def health_cfg():
    return {**HEALTH_DEFAULTS, **(CFG.get("health") or {})}


def _mode(r):
    return r.get("mode") or ("full" if r.get("full") else "quick")


def compute_health(runs, sources=(), now_dt=None, cfg=None):
    """Stan źródeł z tabeli runs (lista słowników ts/source/count/full/mode/err). Ostatnie uruchomienie źródła
    porównujemy z medianą poprzednich udanych uruchomień w tym samym trybie (szybki i pełny osobno):
    0 ofert albo < fail_ratio mediany = fail, < warn_ratio = warn; złapany błąd = co najmniej warn."""
    cfg = {**HEALTH_DEFAULTS, **(cfg or {})}
    now_dt = now_dt or datetime.now(timezone.utc)
    by = {}
    for r in sorted(runs, key=lambda r: r["ts"]):
        by.setdefault(r["source"], []).append(r)
    out = {}
    for src in list(sources) + [s for s in by if s not in sources]:
        rs = by.get(src) or []
        if not rs:
            out[src] = {"status": "warn", "count": None, "expected": None, "msg": "jeszcze nie skanowane", "last_ok": None}
            continue
        cur, mode = rs[-1], _mode(rs[-1])
        prev = [r["count"] for r in rs[:-1] if _mode(r) == mode and (r["count"] or 0) > 0][-cfg["history"]:]
        expected = round(statistics.median(prev)) if prev else None
        count, err = cur["count"] or 0, cur.get("err")
        hard_err = bool(err) and not err.startswith(TIMEOUT_MSG)
        msgs = []
        if expected:
            ratio = count / expected
            status = "fail" if count == 0 or ratio < cfg["fail_ratio"] else "warn" if ratio < cfg["warn_ratio"] else "ok"
            if status != "ok":
                msgs.append(f"{count} ofert zamiast typowych ~{expected}")
        else:
            status = "ok" if count > 0 else "warn"
            if count == 0:
                msgs.append("brak ofert (brak historii do porównania)")
        if err:
            msgs.append(err)
            if hard_err:
                status = "fail" if count == 0 else max(status, "warn", key=["ok", "warn", "fail"].index)
        age_h = (now_dt - (parse_ts(cur["ts"]) or now_dt)).total_seconds() / 3600
        if age_h > cfg["stale_hours"]:
            msgs.append(f"ostatni skan {age_h:.0f} h temu")
            status = max(status, "warn", key=["ok", "warn", "fail"].index)
        thr = (expected or 0) * cfg["warn_ratio"]
        oks = [r["ts"] for r in rs if (r["count"] or 0) > 0 and (_mode(r) != mode or r["count"] >= thr)]
        out[src] = {"status": status, "count": count, "expected": expected, "mode": mode,
                    "msg": "; ".join(msgs) or "w normie", "last_ok": oks[-1] if oks else None, "checked": cur["ts"]}
    return out


def health_line(health):
    parts = []
    for src, h in health.items():
        exp = f"/~{h['expected']}" if h.get("expected") else ""
        cnt = h["count"] if h["count"] is not None else "–"
        parts.append(f"{SOURCE_NAMES.get(src, src)} {STATUS_PL[h['status']]} ({cnt}{exp})")
    bad = [SOURCE_NAMES.get(s, s) for s, h in health.items() if h["status"] == "fail"]
    return "Zdrowie źródeł: " + ", ".join(parts) + (f" – AWARIA: {', '.join(bad)}" if bad else "")


# ---------------------------------------------------------------- ochrona przed pustą / zepsutą stroną
def degenerate_reason(payload, live, cfg=None):
    """Powód (tekst), gdy nowe dane wyglądają na zepsute (np. portale zablokowały skan), albo None."""
    cfg = {**guard_cfg(), **(cfg or {})}
    ads = payload.get("ads") or []
    if not ads:
        return "0 ofert na stronie"
    if not live or not live.get("ads"):
        return None
    lads = live["ads"]
    ltot = (live.get("stats") or {}).get("total") or 0
    tot = (payload.get("stats") or {}).get("total") or 0
    if ltot >= 50 and tot < cfg["min_total_ratio"] * ltot:
        return f"tylko {tot} mieszkań w bazie zamiast ~{ltot}"
    # (liczby ofert na stronie nie porównujemy – zależy od kryteriów, które użytkownik może zmienić)
    if len(ads) >= 20 and all("detailed" in a for a in ads):
        share = sum(1 for a in ads if a["detailed"]) / len(ads)
        lshare = sum(1 for a in lads if a.get("detailed")) / len(lads) if any("detailed" in a for a in lads) else None
        if share < cfg["min_detailed_share"] and (lshare is None or lshare >= 0.5):
            return f"tylko {share:.0%} ofert ma doczytane szczegóły"
    return None


def fetch_live(url):
    """Aktualnie opublikowany data.json (GitHub Pages) – punkt odniesienia dla ochrony przed zepsutą stroną."""
    if not url:
        return None
    try:
        req = urllib.request.Request(f"{url}{'&' if '?' in url else '?'}t={int(time.time())}", headers=HEADERS)
        return json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    except Exception as e:  # brak strony / sieci – zostają tylko kryteria bezwzględne
        print(f"  (nie udało się pobrać opublikowanych danych: {type(e).__name__})")
        return None


# ---------------------------------------------------------------- powiadomienia
def telegram_cfg():
    tg = CFG.get("telegram") or {}
    return (os.environ.get("TELEGRAM_BOT_TOKEN") or tg.get("bot_token") or "",
            os.environ.get("TELEGRAM_CHAT_ID") or tg.get("chat_id") or "")


def notify_cfg():
    return {"top_n": 10, "drop_top_n": 30, "drop_pct": 5, "drop_days": 3, "max_messages": 6, **(CFG.get("notify") or {})}


def ranking(uniq):
    """Ranking użytkownika: oferty spełniające warunki (lub bez jednej cechy), od największej nadwyżki wartości."""
    pool = [r for r in uniq if (r.get("match") or r.get("near")) and not r.get("suspect") and not r.get("scam_batch")]
    return sorted(pool, key=lambda r: (-(r.get("surplus") or 0), -(r.get("score") or 0), r["id"]))


def _zl(x):
    return f"{x:,.0f}".replace(",", " ") + " zł"


def _texts(v):
    if not v:
        return []
    if isinstance(v, str):
        return [v.strip()]
    if isinstance(v, dict):
        v = [v]
    return [x if isinstance(x, str) else (x.get("text") or x.get("label") or "") if isinstance(x, dict) else str(x)
            for x in v]


def _why(r, n=3):
    items = [x for x in _texts(r.get("highlights")) if x] or [x for x in _texts(r.get("pros")) if x]
    return "; ".join(items[:n])


def offer_message(r, reasons):
    est = " (czynsz szacowany)" if r.get("admin_est") is not None else ""
    lines = [" · ".join(reasons),
             f"{r.get('district') or '?'} · {r.get('rooms') or '?'} pok. · {(r.get('area') or 0):.0f} m²",
             f"{_zl(r['total'])}/mies. łącznie z czynszem{' i garażem' if r.get('garage_paid') else ''}{est}"]
    if r.get("surplus"):
        lines.append(f"Wartość ponad typową ofertę: {'+' if r['surplus'] > 0 else '−'}{_zl(abs(r['surplus']))}/mies.")
    why = _why(r)
    if why:
        lines.append(f"Dlaczego: {why}")
    risk = "; ".join(x for x in _texts(r.get("risk")) if x)
    if risk:
        lines.append(f"Uwaga: {risk}")
    lines += [r.get("title") or "", r["url"]]
    return "\n".join(x for x in lines if x)


def select_offer_alerts(uniq, sent, cfg=None, today=None):
    """[(klucze, wiadomość)]: nowe wejścia do top N i obniżki ≥ drop_pct % w top M. `sent` = klucze już wysłane
    (tabela alerts). Czysta funkcja – bez sieci i bazy."""
    cfg = {**notify_cfg(), **(cfg or {})}
    today = today or datetime.now().date()
    out = []
    for i, r in enumerate(ranking(uniq)[:max(cfg["top_n"], cfg["drop_top_n"])]):
        keys, reasons = [], []
        if i < cfg["top_n"] and f"top:{r['id']}" not in sent:
            keys.append(f"top:{r['id']}")
            reasons.append(f"🏠 Nowa w Twoim top {cfg['top_n']} (#{i + 1})")
        h = [p for p in (r.get("history") or []) if p[1]]
        if i < cfg["drop_top_n"] and len(h) >= 2:
            prev, day, cur = h[-2][1], h[-1][0], h[-1][1]
            try:
                recent = (today - datetime.strptime(str(day)[:10], "%Y-%m-%d").date()).days <= cfg["drop_days"]
            except ValueError:
                recent = False
            pct = (prev - cur) / prev * 100
            k = f"drop:{r['id']}:{round(cur)}"
            if pct >= cfg["drop_pct"] and recent and k not in sent:
                keys.append(k)
                reasons.append(f"📉 Obniżka najmu o {pct:.0f}%: {_zl(prev)} → {_zl(cur)} (#{i + 1} w rankingu)")
        if keys:
            out.append((keys, offer_message(r, reasons)))
    return out


def select_health_alerts(health, sent):
    """[(klucze_dodać, klucze_usunąć, wiadomość)]: alarm raz, gdy źródło przechodzi w „fail”, i raz, gdy wróci."""
    out = []
    for src, h in health.items():
        k, name = f"health:{src}", SOURCE_NAMES.get(src, src)
        if h["status"] == "fail" and k not in sent:
            out.append(([k], [], f"⚠️ Źródło {name} nie działa: {h['msg']}. Ostatnio OK: {h.get('last_ok') or 'nigdy'}"))
        elif h["status"] != "fail" and k in sent:
            out.append(([], [k], f"✅ Źródło {name} znowu działa ({h['count']} ofert)"))
    return out


def telegram_send(token, chat, text):
    data = urllib.parse.urlencode({"chat_id": chat, "text": text[:4000], "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", data, timeout=20).read()
        return True
    except (urllib.error.URLError, TimeoutError) as e:
        print("  ! Telegram:", getattr(e, "code", "") or type(e).__name__)  # bez URL – zawiera token
        return False


def notify(c, uniq, health=None, offers=True, send=None):
    """Powiadomienia tylko na własny czat użytkownika (Telegram); powtórki blokuje tabela alerts."""
    token, chat = telegram_cfg()
    if send is None:
        if not token or not chat:
            print("Powiadomienia: brak TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID – pomijam")
            return
        send = lambda text: telegram_send(token, chat, text)
    sent = {x[0] for x in c.execute("SELECT key FROM alerts")}
    ts = now()

    def mark(add=(), rem=()):
        c.executemany("INSERT OR REPLACE INTO alerts VALUES(?,?,?)", [(k, ts, None) for k in add])
        c.executemany("DELETE FROM alerts WHERE key=?", [(k,) for k in rem])
        c.commit()
    n = 0
    for add, rem, text in select_health_alerts(health or {}, sent):
        if send(text):
            mark(add, rem)
            n += 1
    if offers:
        cfg = notify_cfg()
        if "init" not in sent:
            # pierwsze uruchomienie z powiadomieniami: bez zalewu – zapamiętaj stan i wyślij jedno podsumowanie
            sel = select_offer_alerts(uniq, set(), cfg)
            text = "✅ Powiadomienia o mieszkaniach włączone. Teraz najlepsze:\n" + "\n".join(
                f"{i + 1}. {r.get('district') or '?'} · {(r.get('area') or 0):.0f} m² · {_zl(r['total'])} – {r['url']}"
                for i, r in enumerate(ranking(uniq)[:5]))
            if send(text):
                mark(["init"] + [k for keys, _ in sel for k in keys])
                n += 1
        else:
            sel = select_offer_alerts(uniq, sent, cfg)
            if len(sel) > cfg["max_messages"]:  # dużo naraz (np. po przerwie) – jedna zbiorcza wiadomość
                short = [t.split("\n")[0] + "\n" + t.split("\n")[-1] for _, t in sel]
                if send(f"🏠 {len(sel)} zmian w Twoim rankingu:\n\n" + "\n\n".join(short)):
                    mark([k for keys, _ in sel for k in keys])
                    n += 1
            else:
                for keys, text in sel:
                    if send(text):
                        mark(keys)
                        n += 1
    print(f"Powiadomienia: wysłano {n}")


# ---------------------------------------------------------------- przegląd rynku (Twój segment)
def in_segment(r, crit, max_area=60):
    """Twój segment rynku: pokoje z kryteriów, metraż od minimum do ~60 m², poza wykluczonymi dzielnicami."""
    rooms, area = r.get("rooms"), r.get("area")
    if not area or not r.get("price"):
        return False
    if crit.get("rooms") and rooms not in crit["rooms"]:
        return False
    if not (crit.get("min_area_m2", 0) <= area <= max_area):
        return False
    return (r.get("district") or "") not in set(crit.get("excluded_districts") or [])


def _med(xs):
    xs = [x for x in xs if x]
    return round(statistics.median(xs)) if xs else None


def market_stats(c, uniq, crit, days=21, today=None):
    """Statystyki do zakładki „Centrum”: dzielnice, budżet i trend dzień po dniu dla Twojego segmentu.
    Liczone z całej bazy (nie tylko z ofert pokazanych na stronie)."""
    seg = [r for r in uniq if in_segment(r, crit)]
    mv_to = ((crit.get("move_in") or {}).get("to") or "")[:10]
    on_time = lambda r: not r.get("free_from") or not mv_to or str(r["free_from"])[:10] <= mv_to
    # dzielnice
    by = {}
    for r in seg:
        by.setdefault(r.get("district") or "?", []).append(r)
    districts = []
    for d, rs in by.items():
        g = [r for r in rs if r.get("garage") == 1]
        districts.append({"name": d, "n": len(rs), "med_total": _med([r["total"] for r in rs]),
                          "med_ppm": round(statistics.median([r["total"] / r["area"] for r in rs]), 1),
                          "n_garage": len(g), "med_total_garage": _med([r["total"] for r in g])})
    districts.sort(key=lambda x: -x["n"])
    # budżet: z garażem i terminem do Twojego „do” (nieznany termin też się liczy – trzeba zapytać)
    ok = [r for r in seg if r.get("garage") == 1 and on_time(r)]
    limits = sorted({int(crit.get("max_total_pln") or 3500), int(crit.get("stretch_total_pln") or 3800), 4000})
    budget = {"limits": limits, "segment": len(seg), "garage_on_time": len(ok),
              "garage_on_time_known": sum(1 for r in ok if r.get("free_from")),
              "counts": {str(l): sum(1 for r in ok if r["total"] <= l) for l in limits},
              "counts_any": {str(l): sum(1 for r in seg if r["total"] <= l) for l in limits},
              "med_total": _med([r["total"] for r in seg]), "med_total_garage": _med([r["total"] for r in ok])}
    # trend dzień po dniu (ogłoszenia z bazy, także zdjęte; duplikaty między portalami liczone osobno)
    today = today or datetime.now(timezone.utc).date()
    rows = [dict(r) for r in c.execute("SELECT id, source, price, admin, area, rooms, district, first_seen, last_seen, active FROM listings")]
    rows = [r for r in rows if in_segment(r, crit)]
    ids = {r["id"] for r in rows}
    first_run = {src: ts[:10] for src, ts in c.execute("SELECT source, MIN(ts) FROM runs GROUP BY source")}
    hist = {}
    for h in c.execute("SELECT id, ts, price, admin FROM price_history ORDER BY ts"):
        if h["id"] in ids:
            hist.setdefault(h["id"], []).append((h["ts"][:10], (h["price"] or 0) + (h["admin"] or 0)))
    start = min([v for v in first_run.values() if v] or [today.isoformat()])
    d0 = max(datetime.fromisoformat(start).date(), today - timedelta(days=days - 1))
    trend = []
    for i in range((today - d0).days + 1):
        d = (d0 + timedelta(days=i)).isoformat()
        act, costs, new, gone, drops, rises = 0, [], 0, 0, 0, 0
        for r in rows:
            fs, ls = (r["first_seen"] or "")[:10], (r["last_seen"] or "")[:10]
            if fs and fs <= d and (r["active"] or ls >= d):
                act += 1
                h = [v for t, v in hist.get(r["id"], []) if t <= d]
                costs.append(h[-1] if h else (r["price"] or 0) + (r["admin"] or 0))
            if fs == d and d > first_run.get(r["source"], ""):
                new += 1
            if not r["active"] and ls == d:
                gone += 1
        for hs in hist.values():
            for (t0, v0), (t1, v1) in zip(hs, hs[1:]):
                if t1 == d and v1 != v0:
                    drops += v1 < v0
                    rises += v1 > v0
        trend.append({"d": d, "active": act, "new": new, "gone": gone, "drops": drops, "rises": rises, "med": _med(costs)})
    return {"segment": {"rooms": crit.get("rooms"), "min_area": crit.get("min_area_m2"), "max_area": 60},
            "districts": districts, "budget": budget, "trend": trend}


def new_enough(r, crit):
    """Bez PRL i starszych: rok budowy od criteria.min_year; bez roku – tylko gdy opis/zdjęcia wskazują nowy budynek."""
    y = r.get("year")
    if y:
        return y >= (crit.get("min_year") or 2015)
    p = r.get("photo_ai2") or r.get("photo_ai") or {}
    return sz.new_building_evidence(r) or p.get("building") == "nowy_po_2015"


AI_FILTER = {"interior": ["zwykle", "do_odswiezenia", "zle", "przecietne"], "building": ["blok_prl", "kamienica", "lata_2000_2014"]}


def ai_old(r, crit):
    """Odsiew AI: zdjęcia pokazują zwykłe / zniszczone wnętrze albo stary budynek (PRL, kamienica, 2000–2014).
    Bez oceny AI – None (nie wiadomo)."""
    p = r.get("photo_ai2") or r.get("photo_ai") or {}
    if not p:
        return None
    f = crit.get("ai_filter") or AI_FILTER
    # 12.12: rok z ogłoszenia (≥ min_year) wygrywa z epoką budynku na zdjęciach – wtedy tylko minus „sprawdź rok”
    year_ok = bool(r.get("year") and crit.get("min_year") and r["year"] >= crit["min_year"])
    return p.get("interior") in f.get("interior", []) or (not year_ok and p.get("building") in f.get("building", []))


def ai_near(uniq, crit, limit=15):
    """„Blisko, ale AI ukryło” (24.12): spełnia wszystkie twarde warunki (cena, metraż, rok ≥ min_year), a odpadło
    wyłącznie za „zwykłe” wnętrze. Stare budynki, brak roku, wnętrza zniszczone i podejrzane oferty – dalej ukryte."""
    out = []
    for r in uniq:
        p = r.get("photo_ai2") or r.get("photo_ai") or {}
        if not (r.get("ai_old") and r.get("basic_ok") and p.get("interior") == "zwykle") or r.get("watched") or r.get("suspect"):
            continue
        if not r.get("year") or r["year"] < (crit.get("min_year") or 0) or sz.outside_warsaw(r):
            continue
        r["ai_why"] = p.get("why") or p.get("taste_why") or p.get("summary") or (r.get("photo_ai") or {}).get("taste_why") or ""
        out.append(r)
    return sorted(out, key=lambda r: -(r.get("surplus") or 0))[:limit]


def market_pool(uniq, crit, max_total=4000):
    """Oferty spoza listy (nie przechodzą podstawowych warunków), ale w Twoim segmencie: garaż, termin, do ~4000 zł.
    Dla nich AI ocenia zdjęcia, żeby wyłapać nowoczesne wnętrza, które dziś odpadają (np. lekko powyżej budżetu)."""
    mv_to = ((crit.get("move_in") or {}).get("to") or "")[:10]
    return [r for r in uniq if not (r.get("basic_ok") or r.get("almost")) and in_segment(r, crit) and new_enough(r, crit)
            and r.get("garage") == 1 and (r.get("total") or 0) <= max_total and not r.get("suspect")
            and (not r.get("free_from") or not mv_to or str(r["free_from"])[:10] <= mv_to)]


def mark_market_picks(uniq, crit):
    """„💎 Nowoczesne z rynku”: oferty z puli rynkowej, które AI oceniło jako nowoczesne lub luksusowe."""
    for r in market_pool(uniq, crit):
        p = r.get("photo_ai2") or r.get("photo_ai") or {}
        if p.get("interior") in ("nowoczesne", "luksusowe"):
            r["mkt_pick"] = True


# ---------------------------------------------------------------- dashboard
UI_FIELDS = ["id", "source", "url", "title", "price", "admin", "admin_est", "total", "area", "rooms", "floor", "district",
             "subdistrict", "street", "agency", "photo", "first_seen", "created", "discount", "fair_total", "price_drop",
             "is_new", "no_fee", "suspect", "match", "near", "fit", "pros", "cons", "missing", "year", "lat", "lon",
             "loc_exact", "zabka_m", "gym_m", "shop_m", "free_from", "deposit", "dupes", "over_budget", "garage",
             "surplus", "worth", "parts", "to_confirm", "noise_m", "photo_ai", "photos", "photo_ai2", "scam_batch", "almost", "almost_why", "institutional", "building_type", "floors_total", "closed",
             "garage_paid", "ac", "balcony", "furnished", "dishwasher", "washer", "lift", "history", "total_stated", "detailed",
             "highlights", "risk", "ms_m", "ms_name", "dossier", "area_ai", "mkt_pick",
             "total_base", "media_fixed", "media_advance", "garage_cost", "garage_known", "watched", "ai_old", "ai_why", "gym_building", "dryer", "sleep_area", "studio_sep", "view", "view_desc", "furnished_partial"]
SOURCE_NAMES = {"otodom": "Otodom", "olx": "OLX", "morizon": "Morizon", "gratka": "Gratka", "nieruchomosci-online": "Nieruchomości-online",
                "domiporta": "Domiporta", "adresowo": "Adresowo", "lifespot": "LifeSpot", "vantage": "Vantage Rent",
                "sprzedajemy": "Sprzedajemy", "szybko": "Szybko.pl",
                "domplace": "Domplace", "mapawynajmu": "Mapawynajmu", "lett": "Lett"}


_WATCH = None


def watch_targets():
    """Twoje obserwowane oferty: statusy z gista (sekret GIST_TOKEN) albo ostatnia kopia + finaliści z config."""
    global _WATCH
    if _WATCH is None:
        st = straz.load_statuses(STATE / "gist_statuses.json")
        _WATCH = straz.watched(st, ((CFG.get("photos") or {}).get("dossier") or {}).get("priority") or [])
    return dict(_WATCH)


def report(c):
    uniq, stats = analyze(c)
    # na stronę trafiają oferty, które przechodzą podstawowe warunki (cena, metraż, pokoje, piętro) – reszta to statystyki
    mark_market_picks(uniq, CFG["criteria"])
    # Twoje obserwowane oferty są zawsze na stronie (także ponad limitem) – inaczej wyglądałyby na zdjęte
    try:
        mine = watch_targets()
    except Exception as e:
        print(f"  ! obserwowane: {type(e).__name__}: {e}")
        mine = {}
    for r in uniq:
        r["watched"] = r["id"] in mine or any(d.get("id") in mine for d in r.get("dupes") or [])
    # odsiew AI: stare / zwykłe znika ze strony; Twoje obserwowane zostają (z flagą ai_old – strona decyduje)
    for r in uniq:
        r["ai_old"] = ai_old(r, CFG["criteria"])
    shown = [r for r in uniq if ((r["basic_ok"] or r.get("almost") or r.get("mkt_pick")) and not r["ai_old"]
                                 and not sz.outside_warsaw(r)) or r["watched"]]
    near = ai_near(uniq, CFG["criteria"])

    def ui(r):
        d = {k: r.get(k) for k in UI_FIELDS}
        d["fit"] = round(r["fit"])
        if d["photo"] and not str(d["photo"]).startswith("https://"):
            d["photo"] = None
        return d
    data = [ui(r) for r in shown]
    runs = [dict(x) for x in c.execute("SELECT source, MAX(ts) ts, MAX(count) count FROM runs GROUP BY source")]
    per_source = {}
    for r in uniq:
        per_source[r["source"]] = per_source.get(r["source"], 0) + 1
    health = compute_health([dict(x) for x in c.execute("SELECT * FROM runs") if x["source"] not in DISABLED],
                            ["otodom", "olx", *(n for n in zrodla.SOURCES if n not in DISABLED)], cfg=health_cfg())
    print(health_line(health))
    try:
        stats["market"] = market_stats(c, uniq, CFG["criteria"])
    except Exception as e:   # przegląd rynku to dodatek – nie może zatrzymać strony
        print(f"Przegląd rynku: błąd {e!r}")
    payload = {"ads": data, "ai_near": [ui(r) for r in near], "stats": stats, "criteria": CFG["criteria"], "runs": runs, "sources": SOURCE_NAMES,
               "per_source": per_source, "health": health, "stale": False,
               "watch": straz.snapshot(c, set(mine) | {r["id"] for r in shown + near}),
               "generated": datetime.now().strftime("%Y-%m-%d %H:%M")}
    # ochrona: zepsuty skan (blokada portali, pusta baza) nie może podmienić dobrej strony na pustą
    live = fetch_live(os.environ.get("LIVE_DATA_URL", guard_cfg()["live_url"]))  # LIVE_DATA_URL= wyłącza
    why = degenerate_reason(payload, live)
    if why:
        if live and live.get("ads"):
            print(f"  ! Nowe dane wyglądają na zepsute ({why}) – publikuję poprzednią wersję strony (stale)")
            payload = {**live, "health": health, "stale": True, "stale_reason": why,
                       "stale_since": live.get("stale_since") or live.get("generated"),
                       "attempted": payload["generated"]}
        else:
            print(f"  ! Nowe dane wyglądają na zepsute ({why}) – brak poprzedniej wersji, publikuję mimo to")
            payload["stale_reason"] = why
    (ROOT / "site").mkdir(exist_ok=True)
    (ROOT / "site" / "data.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (ROOT / "site" / "index.html").write_text((ROOT / "strona.html").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"Strona: {ROOT / 'site'}  ({stats['total']} unikalnych mieszkań z {len(per_source)} źródeł, na stronie {len(data)}, blisko, ale ukryte przez AI: {len(near)}, "
          f"spełnia wszystkie warunki: {sum(1 for r in uniq if r['match'])}, brakuje 1 cechy: {sum(1 for r in uniq if r['near'])})")
    return uniq, health, bool(why)


def main():
    args = sys.argv[1:]
    c = db()
    if "--report" not in args and "--photo-sample" not in args:
        quick = "--quick" in args
        sc = CFG["scraping"]
        only = args[args.index("--only") + 1] if "--only" in args else None
        mode = "quick" if quick else "full"
        portals = [("otodom", "Otodom", lambda: scrape_otodom(5 if quick else sc["otodom_max_pages"])),
                   ("olx", "OLX", lambda: scrape_olx(3 if quick else sc["olx_max_pages"]))]
        for name, label, run in portals:
            if only not in (None, name):
                continue
            print(f"{label}…")
            try:
                store(c, run(), name, not quick, mode)
            except Exception as e:  # zmiana struktury strony / blokada – reszta źródeł działa dalej
                print(f"  ! {name}: {type(e).__name__}: {e}")
                log_run(c, name, 0, not quick, mode, f"błąd: {type(e).__name__}: {str(e)[:120]}")
        for name, fn in zrodla.SOURCES.items():
            if only not in (None, name) or name in DISABLED:
                continue
            print(f"{name}…")
            pages = sc.get("quick_pages", {}).get(name, 2) if quick else sc.get("max_pages", {}).get(name, 50)
            minutes = sc.get("source_minutes", {}).get(name, sc.get("source_minutes_default", 15))
            try:
                tf = timed_fetch(minutes)
                ads = fn(tf, pages, sc["delay_seconds"])
                # pełny skan przerwany limitem czasu nie może oznaczać reszty ofert jako zdjętych
                store(c, ads, name, not quick and not tf.expired, mode,
                      f"{TIMEOUT_MSG} ({minutes} min)" if tf.expired else None)
            except Exception as e:  # jedno zepsute źródło nie może zatrzymać reszty
                print(f"  ! {name}: {type(e).__name__}: {e}")
                log_run(c, name, 0, not quick, mode, f"błąd: {type(e).__name__}: {str(e)[:120]}")
        # doczytaj szczegóły ofert, które przechodzą podstawowe filtry (cena, metraż, pokoje, piętro)
        uniq, _ = analyze(c, with_pois=False)
        crit_ = CFG["criteria"]
        sz.enrich(c, [r for r in uniq if r["basic_ok"] or sz.almost_reasons(r, crit_) is not None],
                  timed_fetch(CFG["scraping"].get("details_minutes", 60)), CFG["scraping"]["delay_seconds"])
        # strażnik: strony Twoich ofert i spełniających warunki – status i cena prosto z ogłoszenia
        try:
            tg = watch_targets()
            for r in uniq:
                if r.get("match") or r.get("near"):
                    tg.setdefault(r["id"], ("match", r["url"]))
            straz.run(c, tg, minutes=CFG["scraping"].get("watch_minutes", 12),
                      delay=CFG["scraping"].get("watch_delay", 0.8))
        except Exception as e:
            print(f"  ! strażnik: {type(e).__name__}: {e}")
        # zdjęcia: oceniamy oferty, które przechodzą twarde warunki (najlepsze najpierw)
        pc = CFG.get("photos") or {}
        uniq, _ = analyze(c)
        # zdjęcia: także „prawie” (są na liście, a bez zdjęć nie wiemy nic o wnętrzu ani epoce budynku)
        zdjecia.run(c, [r for r in uniq if r["basic_ok"] or r.get("almost")], fetch, pc,
                    pc.get("per_run_quick", 80) if quick else pc.get("per_run_full", 700))
        # galeria zdjęć na stronie (bez kosztu AI – same adresy zdjęć z ogłoszeń)
        try:
            u2, _ = analyze(c)
            zdjecia.fill_gallery(c, [r for r in u2 if r["basic_ok"] or r.get("almost")], fetch,
                                 minutes=pc.get("gallery_minutes", 8))
        except Exception as e:
            print(f"  ! galeria: {type(e).__name__}: {e}")
        # teczki AI dla czołówki (zastępują drugą opinię; wymagają galerii) i przewodnik po okolicy
        try:
            u3, _ = analyze(c)
            if (pc.get("second") or {}).get("enabled"):
                zdjecia.run_second(c, [r for r in u3 if r["match"] or r["near"]], pc)
            teczka.run_dossiers(c, u3, pc)
        except Exception as e:
            print(f"  ! teczki AI: {type(e).__name__}: {e}")
        try:
            teczka.run_areas(c, analyze(c)[0], pc)
        except Exception as e:
            print(f"  ! okolice AI: {type(e).__name__}: {e}")
        # ocena wnętrz w całym segmencie rynku (tylko pełny skan / details; osobny limit, na końcu kolejki budżetu)
        mk = pc.get("market") or {}
        if mk.get("enabled") and not quick:
            try:
                u4, _ = analyze(c, with_pois=False)
                pool = market_pool(u4, CFG["criteria"], mk.get("max_total", 4000))
                if zdjecia.month_spend(c) < float(mk.get("until_usd_month", 6.3)):
                    print(f"Rynek: {len(pool)} ofert w puli (garaż, termin, ≤{mk.get('max_total', 4000)} zł) – szczegóły i zdjęcia")
                    sz.enrich(c, pool, timed_fetch(mk.get("details_minutes", 25)), CFG["scraping"]["delay_seconds"])
                    u4, _ = analyze(c, with_pois=False)
                    pool = market_pool(u4, CFG["criteria"], mk.get("max_total", 4000))
                    zdjecia.run(c, pool, fetch, {**pc, "budget_usd_month": float(mk.get("until_usd_month", 6.3)),
                                                 "budget_usd_run": float(mk.get("budget_usd_run", 0.8))},
                                int(mk.get("per_run", 400)))
                    zdjecia.fill_gallery(c, [r for r in pool], fetch, minutes=mk.get("gallery_minutes", 6))
                else:
                    print("Rynek: pomijam ocenę wnętrz – osiągnięty próg budżetu miesięcznego")
            except Exception as e:
                print(f"  ! rynek (wnętrza): {type(e).__name__}: {e}")
        # czy linki do czołówki jeszcze działają (zdjęte ogłoszenie => pokaż kopię z innego portalu albo ukryj)
        try:
            check_alive(c, analyze(c)[0])
        except Exception as e:
            print(f"  ! sprawdzanie linków: {type(e).__name__}: {e}")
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
    uniq, health, stale = report(c)
    try:
        # przy zepsutych danych tylko alarmy o źródłach – bez fałszywych „nowości” w rankingu
        notify(c, uniq, health, offers=not stale)
    except Exception as e:  # powiadomienia nie mogą wywrócić skanu (baza i strona są już zapisane)
        print(f"  ! Powiadomienia: {type(e).__name__}: {e}")


if __name__ == "__main__":
    main()
