"""Strażnik ofert: przy każdym skanie otwiera strony obserwowanych ofert i sprawdza, czy są aktywne i ile kosztują.

Źródło prawdy to samo ogłoszenie (dane strony oferty), a nie lista wyników:
  - Otodom: __NEXT_DATA__ → ad.status, cena i czynsz,
  - OLX: __PRERENDERED_STATE__ → ad.status / isActive, cena i czynsz (tekst „nieaktualne” bywa w tłumaczeniach
    interfejsu na każdej stronie – nie wolno go brać za sygnał),
  - Gratka: API (getProperty = null => zdjęta),
  - pozostałe: komunikat portalu w widocznej treści strony.
„Zdjęta” dopiero po dwóch potwierdzeniach z rzędu; błąd sieci / blokada / 403 => „nie wiadomo”, nigdy „zdjęta”.

Obserwowane = Twoje statusy z gista (zapisane, napisałem, oglądam, finaliści – bez „odpada”) + spełniające warunki.
"""
import json, os, re, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone
from pathlib import Path

import szczegoly as sz
import zrodla

GIST_FILE = "najem-warszawa-statusy.json"
WATCH_STATUSES = ("saved", "wrote", "viewing")
CONFIRM = 2   # tyle kolejnych „zdjęta”, żeby uznać ofertę za zdjętą
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure(c):
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='watch'").fetchone():
        # jednorazowo: dawne „zdjęte” po jednym sprawdzeniu (bez potwierdzenia) wracają do ponownej weryfikacji
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='alive'").fetchone():
            n = c.execute("UPDATE alive SET gone=0 WHERE gone=1").rowcount
            if n:
                print(f"Strażnik: {n} ofert oznaczonych wcześniej jako zdjęte (bez potwierdzenia) – do ponownego sprawdzenia")
    c.execute("""CREATE TABLE IF NOT EXISTS watch(id TEXT PRIMARY KEY, url TEXT, checked TEXT, status TEXT,
                 price REAL, admin REAL, streak INT DEFAULT 0, gone_at TEXT, active_at TEXT, why TEXT)""")


# ---------------------------------------------------------------- statusy z gista
def _gh(path, token, opener=None):
    req = urllib.request.Request("https://api.github.com" + path, headers={
        "Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "najem-warszawa"})
    return json.loads((opener or urllib.request.urlopen)(req, timeout=30).read().decode("utf-8"))


def load_statuses(cache_path, token=None, opener=None):
    """Statusy z prywatnego gista (ten sam, do którego synchronizuje strona). Bez tokenu / przy błędzie – ostatnia kopia."""
    token = token if token is not None else os.environ.get("GIST_TOKEN", "")
    cache = Path(cache_path)
    if token:
        try:
            gist = None
            for page in range(1, 6):
                lst = _gh(f"/gists?per_page=100&page={page}", token, opener)
                gist = next((g for g in lst if GIST_FILE in (g.get("files") or {})), None)
                if gist or len(lst) < 100:
                    break
            if gist:
                f = _gh(f"/gists/{gist['id']}", token, opener)["files"][GIST_FILE]
                content = f.get("content") or ""
                if f.get("truncated") and f.get("raw_url"):
                    req = urllib.request.Request(f["raw_url"], headers={"Authorization": "Bearer " + token, "User-Agent": "najem-warszawa"})
                    content = (opener or urllib.request.urlopen)(req, timeout=30).read().decode("utf-8")
                st = json.loads(content or "{}")
                cache.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
                print(f"Strażnik: statusy z gista ({sum(1 for v in st.values() if isinstance(v, dict) and v.get('s'))} ofert ze statusem)")
                return st
            print("Strażnik: nie znalazłem gista ze statusami – używam ostatniej kopii")
        except Exception as e:   # token wygasł / brak sieci – nie zatrzymuj skanu
            print(f"Strażnik: gist niedostępny ({type(e).__name__}) – używam ostatniej kopii")
    try:
        return json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def watched(statuses, priority=(), finalists=False):
    """{id: (powód, url z migawki)} – zapisane / napisałem / oglądam / finaliści (lv>0), bez odrzuconych."""
    out = {}
    rejected = set()
    for id_, v in (statuses or {}).items():
        if id_ in ("fin", "zones") or id_.startswith("r:") or not isinstance(v, dict):
            continue
        if v.get("s") == "rejected":
            rejected.add(id_)
        elif v.get("s") in WATCH_STATUSES:
            out[id_] = (v["s"], (v.get("snap") or {}).get("url"))
    if not finalists:   # 17.12: finaliści wyłączeni – zostają tylko statusy z Centrum (zapisane / napisałem / oglądam)
        return out
    fin = ((statuses or {}).get("fin") or {}).get("lv") or {}
    for id_, lv in fin.items():
        if isinstance(lv, (int, float)) and lv > 0 and id_ not in rejected:
            out.setdefault(id_, ("fin", ((statuses.get(id_) or {}).get("snap") or {}).get("url")))
    for id_ in priority or ():
        if id_ not in rejected:
            out.setdefault(id_, ("fin", None))
    return out


# ---------------------------------------------------------------- sprawdzenie jednej oferty
def get(url, opener=None):
    """(kod HTTP, adres końcowy, treść) – kod 0 = błąd sieci."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pl-PL,pl;q=0.9",
                                                   "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
        resp = (opener or urllib.request.urlopen)(req, timeout=40)
        return resp.status if hasattr(resp, "status") else 200, resp.geturl(), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, url, ""
    except Exception:
        return 0, url, ""


def parse_otodom(html):
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html or "", re.S)
    if not m:
        return None
    try:
        ad = (json.loads(m.group(1)).get("props") or {}).get("pageProps", {}).get("ad")
    except ValueError:
        return None
    if not ad:
        return None
    t = ad.get("target") or {}
    st = str(ad.get("status") or "").lower()
    return {"status": "active" if st == "active" else "gone" if st else "unknown",
            "price": zrodla.num(t.get("Price")), "admin": zrodla.num(t.get("Rent")), "why": f"otodom:{st or '?'}"}


def parse_olx(html):
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:\\.|[^"\\])*")', html or "")
    if not m:
        return None
    try:
        ad = (json.loads(json.loads(m.group(1))).get("ad") or {}).get("ad") or {}
    except ValueError:
        return None
    if not ad.get("id"):
        return None
    st = str(ad.get("status") or "").lower()
    active = st == "active" and ad.get("isActive") is not False
    rent = next((p.get("normalizedValue") for p in ad.get("params") or [] if p.get("key") == "rent"), None)
    price = (((ad.get("price") or {}).get("regularPrice")) or {}).get("value")
    return {"status": "active" if active else "gone", "price": zrodla.num(price), "admin": zrodla.num(rent),
            "why": f"olx:{st or '?'}"}


def _offer_path_kept(url, final):
    """Przekierowanie z ogłoszenia na listę / stronę główną = ogłoszenie zdjęte."""
    if not final or final == url:
        return True
    seg = urllib.parse.urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
    return bool(seg) and seg in final


def check(url, source, opener=None, gql=None):
    """{"status": active|gone|unknown, "price", "admin", "why"}"""
    if source == "gratka":
        p = zrodla.gratka_property(url, gql)
        if p is None:
            return {"status": "unknown", "why": "gratka:api"}
        if p is False:
            return {"status": "gone", "why": "gratka:null"}
        return {"status": "active", "price": zrodla.num((p.get("price") or {}).get("amount")), "admin": None, "why": "gratka:ok"}
    code, final, html = get(url, opener)
    if code in (404, 410):
        return {"status": "gone", "why": f"http:{code}"}
    if code != 200 or not html:
        return {"status": "unknown", "why": f"http:{code}"}
    if not _offer_path_kept(url, final):
        return {"status": "gone", "why": "redirect"}
    if source == "otodom":
        r = parse_otodom(html)
    elif source == "olx":
        r = parse_olx(html)
    else:
        r = {"status": "gone" if zrodla.is_gone(html) else "active", "why": "tekst"}
    return r or {"status": "unknown", "why": f"{source}:brak danych"}


# ---------------------------------------------------------------- zapis wyniku
def record(c, id_, url, res, ts=None):
    """Zapisuje wynik; „zdjęta” dopiero po CONFIRM kolejnych potwierdzeniach. Aktywna => wraca na stronę,
    zmiana ceny/czynszu => punkt w historii cen. Zwraca 'active' | 'gone' | 'pending' | 'unknown'."""
    ensure(c)
    ts = ts or now()
    old = c.execute("SELECT streak, gone_at, active_at, status, checked FROM watch WHERE id=?", (id_,)).fetchone()
    streak = (old[0] if old else 0) or 0
    st = res.get("status")
    if st == "active":
        sz.mark_gone(c, id_, 0)
        row = c.execute("SELECT price, admin FROM listings WHERE id=?", (id_,)).fetchone()
        c.execute("UPDATE listings SET active=1, last_seen=? WHERE id=?", (ts, id_))
        p, a = res.get("price"), res.get("admin")
        if row and p and 300 <= p <= 60000:
            a = a if a and a < 0.95 * p else (row[1] if a is None else None)
            if row[0] != p or (row[1] is not None and a is not None and row[1] != a):
                c.execute("INSERT INTO price_history VALUES(?,?,?,?)", (id_, ts, p, a))
                c.execute("UPDATE listings SET price=?, admin=COALESCE(?, admin) WHERE id=?", (p, a, id_))
        c.execute("INSERT OR REPLACE INTO watch VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (id_, url, ts, "active", p, res.get("admin"), 0, None, ts, res.get("why")))
        return "active"
    if st == "gone":
        # drugie potwierdzenie liczy się dopiero w kolejnym skanie (≥ 30 min później), nie w tym samym uruchomieniu
        recent = old and old[3] == "pending" and old[4] and \
            (datetime.fromisoformat(ts) - datetime.fromisoformat(old[4])).total_seconds() < 1800
        streak += 0 if recent else 1
        confirmed = streak >= CONFIRM
        gone_at = (old[1] if old and old[1] else ts) if confirmed else None
        if confirmed:
            sz.mark_gone(c, id_, 1)
        c.execute("INSERT OR REPLACE INTO watch VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (id_, url, ts, "gone" if confirmed else "pending", None, None, streak, gone_at,
                   old[2] if old else None, res.get("why")))
        return "gone" if confirmed else "pending"
    # nie wiadomo: nie ruszaj licznika ani stanu oferty, tylko zanotuj próbę
    if old:
        c.execute("UPDATE watch SET checked=?, why=? WHERE id=?", (ts, res.get("why"), id_))
    else:
        c.execute("INSERT INTO watch(id, url, checked, status, streak, why) VALUES(?,?,?,?,0,?)",
                  (id_, url, ts, "unknown", res.get("why")))
    return "unknown"


def run(c, targets, minutes=12, delay=0.8, checker=None):
    """targets: {id: (powód, url)} – url z bazy (albo z migawki w giście). Najpierw Twoje, potem reszta."""
    ensure(c)
    checker = checker or check
    deadline = time.time() + minutes * 60
    known = {r[0]: (r[1], r[2]) for r in c.execute("SELECT id, url, source FROM listings")}
    order = sorted(targets.items(), key=lambda kv: kv[1][0] == "match")
    stats = {"active": 0, "gone": 0, "pending": 0, "unknown": 0}
    changed = []
    for id_, (why, snap_url) in order:
        if time.time() > deadline:
            print(f"  ! Strażnik: limit czasu ({minutes} min) – reszta przy następnym skanie")
            break
        url, source = known.get(id_, (snap_url, id_.split(":", 1)[0]))
        if not url:
            continue
        before = c.execute("SELECT price FROM listings WHERE id=?", (id_,)).fetchone()
        res = checker(url, source)
        out = record(c, id_, url, res)
        stats[out] += 1
        after = c.execute("SELECT price FROM listings WHERE id=?", (id_,)).fetchone()
        if before and after and before[0] != after[0]:
            changed.append(f"{id_} {before[0]:.0f}→{after[0]:.0f}")
        if source != "gratka":
            time.sleep(delay)
    c.commit()
    print(f"Strażnik: sprawdzono {sum(stats.values())} z {len(targets)} – aktywne {stats['active']}, "
          f"zdjęte (potwierdzone) {stats['gone']}, do potwierdzenia {stats['pending']}, nie wiadomo {stats['unknown']}"
          + (f"; zmiany ceny: {', '.join(changed[:8])}" if changed else ""))
    return stats


def snapshot(c, ids):
    """Stan obserwowanych ofert dla strony: {id: {st, at, price, admin, gone_at}}."""
    ensure(c)
    out = {}
    for row in c.execute("SELECT id, checked, status, price, admin, gone_at, active_at FROM watch"):
        if row[0] in ids:
            out[row[0]] = {"st": row[2], "at": row[1], "price": row[3], "admin": row[4], "gone_at": row[5], "active_at": row[6]}
    return out
