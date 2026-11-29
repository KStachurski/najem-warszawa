"""Dodatkowe źródła ofert: Morizon (= Gratka), nieruchomosci-online, Domiporta, Adresowo, LifeSpot.

Każdy skaner zwraca listę ofert w tym samym formacie co Otodom/OLX w tracker.py.
Szczegóły (współrzędne, rok budowy, pełny opis) doczytuje funkcja detail(), tylko dla kandydatów.
"""
import base64, html as htmllib, json, re, time, unicodedata

DISTRICTS = ["Bemowo", "Białołęka", "Bielany", "Mokotów", "Ochota", "Praga-Południe", "Praga-Północ", "Rembertów",
             "Śródmieście", "Targówek", "Ursus", "Ursynów", "Wawer", "Wesoła", "Wilanów", "Włochy", "Wola", "Żoliborz"]
# osiedla / rejony → dzielnica (najczęstsze w ogłoszeniach)
AREAS = {
    "mokotow": "Mokotów", "stegny": "Mokotów", "sadyba": "Mokotów", "sluzew": "Mokotów", "sluzewiec": "Mokotów", "wierzbno": "Mokotów",
    "czerniakow": "Mokotów", "ksawerow": "Mokotów", "wola": "Wola", "mirow": "Wola", "muranow": "Śródmieście", "powisle": "Śródmieście",
    "srodmiescie": "Śródmieście", "solec": "Śródmieście", "mlynow": "Wola", "odolany": "Wola", "czyste": "Wola", "kolo": "Wola",
    "ulrychow": "Wola", "nowolipki": "Wola", "ochota": "Ochota", "szczesliwice": "Ochota", "rakowiec": "Ochota", "filtry": "Ochota",
    "zoliborz": "Żoliborz", "sady-zoliborskie": "Żoliborz", "marymont": "Żoliborz", "bielany": "Bielany", "mlociny": "Bielany",
    "chomiczowka": "Bielany", "wawrzyszew": "Bielany", "piaski": "Bielany", "slodowiec": "Bielany", "bemowo": "Bemowo",
    "jelonki": "Bemowo", "chrzanow": "Bemowo", "gorce": "Bemowo", "boernerowo": "Bemowo", "fort-bema": "Bemowo",
    "ursus": "Ursus", "skorosze": "Ursus", "szamoty": "Ursus", "niedzwiadek": "Ursus", "wlochy": "Włochy", "okecie": "Włochy",
    "rakow": "Włochy", "salomea": "Włochy", "ursynow": "Ursynów", "kabaty": "Ursynów", "natolin": "Ursynów", "imielin": "Ursynów",
    "stoklosy": "Ursynów", "pyry": "Ursynów", "wilanow": "Wilanów", "miasteczko-wilanow": "Wilanów", "powsin": "Wilanów",
    "praga-poludnie": "Praga-Południe", "grochow": "Praga-Południe", "goclaw": "Praga-Południe", "goclawek": "Praga-Południe",
    "saska-kepa": "Praga-Południe", "kamionek": "Praga-Południe", "praga-polnoc": "Praga-Północ", "nowa-praga": "Praga-Północ",
    "stara-praga": "Praga-Północ", "pelcowizna": "Praga-Północ", "targowek": "Targówek", "brodno": "Targówek", "zacisze": "Targówek",
    "elsnerow": "Targówek", "bialoleka": "Białołęka", "tarchomin": "Białołęka", "nowodwory": "Białołęka", "zeran": "Białołęka",
    "choszczowka": "Białołęka", "wawer": "Wawer", "anin": "Wawer", "falenica": "Wawer", "marysin": "Wawer", "miedzeszyn": "Wawer",
    "wesola": "Wesoła", "stara-milosna": "Wesoła", "rembertow": "Rembertów", "praga": "Praga-Północ",
    "miedzylesie": "Wawer", "radosc": "Wawer", "ostrobramska": "Praga-Południe", "pustelnicka": "Praga-Południe",
    "postepu": "Mokotów", "wyczolki": "Ursynów", "zielona-bialoleka": "Białołęka", "kepa-zawadowska": "Wilanów",
}


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("ł", "l"))
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in s if not unicodedata.combining(c))).strip("-")


def district_from(*texts):
    for t in texts:
        n = "-" + norm(t) + "-"
        # dłuższe nazwy najpierw (praga-poludnie przed praga)
        for key in sorted(AREAS, key=len, reverse=True):
            if f"-{key}-" in n:
                return AREAS[key]
    return None


def num(s):
    if s is None:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", str(s).replace("\xa0", "").replace(" ", ""))
    return float(m.group().replace(",", ".")) if m else None


def lds(t):
    out = []
    for b in re.findall(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', t, re.S):
        try:
            out.append(json.loads(b))
        except ValueError:
            pass
    return out


def strip_html(t):
    t = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", t, flags=re.S)
    t = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", t)
    return re.sub(r"[ \t\r\f\v]+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def ad(**kw):
    base = {k: None for k in ["id", "source", "url", "title", "price", "admin", "area", "rooms", "floor", "district",
                              "subdistrict", "street", "private", "agency", "pets", "furnished", "photo", "created",
                              "lat", "lon", "desc"]}
    base.update(kw)
    base["desc"] = (base["desc"] or "")[:4000]
    return base


def floor_from(s):
    if not s:
        return None
    s = str(s).lower()
    if "parter" in s:
        return 0
    m = re.search(r"-?\d+", s)
    return int(m.group()) if m else None


# ---------------------------------------------------------------- Nuxt (Morizon / Gratka)
def devalue(arr):
    memo = {}

    def h(i):
        if not isinstance(i, int) or i < 0:
            return None
        if i in memo:
            return memo[i]
        v = arr[i]
        if isinstance(v, list):
            if v and isinstance(v[0], str) and v[0] in ("ShallowReactive", "Reactive", "Ref", "ShallowRef"):
                r = h(v[1]) if len(v) > 1 else None
            elif v and isinstance(v[0], str) and v[0] in ("EmptyRef", "EmptyShallowRef", "null"):
                r = None
            elif v and isinstance(v[0], str) and v[0] == "Date":
                r = v[1]
            elif v and isinstance(v[0], str) and v[0] == "Set":
                r = [h(x) for x in v[1:]]
            elif v and isinstance(v[0], str) and v[0] == "Map":
                r = {str(h(v[k])): h(v[k + 1]) for k in range(1, len(v) - 1, 2)}
            else:
                r = []
                memo[i] = r
                r.extend(h(x) for x in v)
                return r
        elif isinstance(v, dict):
            r = {}
            memo[i] = r
            for k, x in v.items():
                r[k] = h(x)
            return r
        else:
            r = v
        memo[i] = r
        return r
    return h(0)


def nuxt(t):
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', t, re.S)
    return devalue(json.loads(m.group(1))) if m else None


def find_key(o, key, depth=0):
    if depth > 12:
        return None
    if isinstance(o, dict):
        if key in o:
            return o
        for v in o.values():
            r = find_key(v, key, depth + 1)
            if r is not None:
                return r
    elif isinstance(o, list):
        for v in o:
            r = find_key(v, key, depth + 1)
            if r is not None:
                return r
    return None


def morizon(fetch, max_pages, delay, log=print):
    out, page, pages = [], 1, 1
    while page <= min(max_pages, pages):
        t = fetch("https://www.morizon.pl/do-wynajecia/mieszkania/najnowsze/warszawa/" + (f"?page={page}" if page > 1 else ""))
        root = nuxt(t) if t else None
        if not root:
            log(f"  ! Morizon: brak danych na stronie {page}")
            break
        pl = next((v for k, v in (root.get("data") or {}).items() if k.startswith("property-listing-data")), None)
        sr = ((pl or {}).get("data") or {}).get("searchResult") or {}
        props = sr.get("properties") or {}
        pages = -(-int(props.get("totalCount") or 0) // 35)
        for n in props.get("nodes") or []:
            loc = (n.get("location") or {}).get("location") or []
            if len(loc) < 2 or loc[1] != "Warszawa":
                continue
            company = (n.get("contact") or {}).get("company") or {}
            photo = None
            if n.get("photos"):
                try:
                    photo = base64.b64decode(n["photos"][0]["id"] + "==").decode()
                except (ValueError, KeyError, TypeError):
                    photo = None
            out.append(ad(
                id=f"morizon:{n['id']}", source="morizon", url="https://www.morizon.pl" + n["url"],
                title=n.get("advertisementText") or n.get("title"), price=num((n.get("price") or {}).get("amount")),
                area=num(n.get("area")), rooms=int(num(n.get("numberOfRooms")) or 0) or None,
                floor=floor_from(n.get("floorFormatted")), district=district_from(*(loc[2:] or [""])) or (loc[2] if len(loc) > 2 else None),
                subdistrict=loc[3] if len(loc) > 3 else None, street=(n.get("location") or {}).get("street"),
                private=0 if company.get("type") == "AGENCY" else 1, agency=company.get("name") if company.get("type") == "AGENCY" else None,
                photo=photo, created=n.get("addedAt"), desc=n.get("description")))
        log(f"  Morizon str. {page}/{pages}: {len(out)} ofert")
        page += 1
        time.sleep(delay)
    return out


# ---------------------------------------------------------------- nieruchomosci-online
def nol(fetch, max_pages, delay, log=print):
    out, page = [], 1
    while page <= max_pages:
        t = fetch("https://warszawa.nieruchomosci-online.pl/mieszkania,wynajem/" + (f"?p={page}" if page > 1 else ""))
        if not t:
            break
        items = []
        for g in lds(t):
            if g.get("@type") == "CollectionPage":
                for agg in (g.get("mainEntity") or {}).get("offers") or []:
                    items += agg.get("offers") or [] if isinstance(agg, dict) else []
        if not items:
            break
        for o in items:
            url = o.get("url") or ""
            m = re.search(r"/(\d{6,})\.html", url)
            io = o.get("itemOffered") or {}
            if not m or not o.get("price"):
                continue
            addr = io.get("address") or {}
            text = f"{o.get('name', '')} {io.get('description', '')}"
            out.append(ad(id=f"nol:{m.group(1)}", source="nieruchomosci-online", url=url, title=o.get("name"),
                          price=num(o.get("price")), area=num((io.get("floorSize") or {}).get("value")),
                          rooms=int(io["numberOfRooms"]) if str(io.get("numberOfRooms", "")).isdigit() else None,
                          street=addr.get("streetAddress"), district=district_from(url, text),
                          photo=o.get("image"), desc=io.get("description")))
        log(f"  nieruchomosci-online str. {page}: {len(out)} ofert")
        if f"?p={page + 1}" not in t:
            break
        page += 1
        time.sleep(delay)
    return out


# ---------------------------------------------------------------- Domiporta
def domiporta(fetch, max_pages, delay, log=print):
    out, page = [], 1
    while page <= max_pages:
        t = fetch("https://www.domiporta.pl/mieszkanie/wynajme/mazowieckie/warszawa?SortType=DataDesc" + (f"&PageNumber={page}" if page > 1 else ""))
        if not t:
            break
        found = 0
        for g in lds(t):
            for node in g.get("@graph", [g]) if isinstance(g, dict) else []:
                for li in (node.get("itemListElement") or []) if isinstance(node, dict) else []:
                    it = li.get("item") or {}
                    of = it.get("offers") or {}
                    io = of.get("itemOffered") or {}
                    url = it.get("url") or ""
                    m = re.search(r"/(\d{6,})$", url)
                    if not m or not of.get("price"):
                        continue
                    found += 1
                    out.append(ad(id=f"domiporta:{m.group(1)}", source="domiporta", url=url, title=it.get("name"),
                                  price=num(of.get("price")), area=num((io.get("floorSize") or {}).get("value")),
                                  rooms=io.get("numberOfRooms"), street=(io.get("address") or {}).get("streetAddress"),
                                  district=district_from(url.split("/")[-2]), photo=it.get("image"),
                                  created=it.get("datePosted"), desc=it.get("description")))
        log(f"  Domiporta str. {page}: {len(out)} ofert")
        if not found or f"PageNumber={page + 1}" not in t:
            break
        page += 1
        time.sleep(delay)
    return out


# ---------------------------------------------------------------- Adresowo (bez pośredników)
def adresowo(fetch, max_pages, delay, log=print):
    out, page = [], 1
    while page <= max_pages:
        t = fetch("https://adresowo.pl/mieszkania-wynajem/warszawa/" + (f"_l{page}" if page > 1 else ""))
        if not t:
            break
        seen = set()
        for c in t.split("<picture>")[1:]:
            m = re.search(r'href="(/o/(mieszkanie-wynajem-warszawa-[^"]+))"', c)
            if not m or m.group(1) in seen:
                continue
            seen.add(m.group(1))
            head = strip_html(c[:c.index(m.group(0))])
            slug = m.group(2)
            price = re.search(r"(\d[\d\s]{2,7})\s*zł", head)
            area = re.search(r"(\d+(?:[.,]\d+)?)\s*m²", head)
            rooms = re.search(r"(\d+)\s*pok", head)
            img = re.search(r'<img[^>]+src="(https://[^"]+)"', c)
            spans = [strip_html(x) for x in re.findall(r'<span class="line-clamp-1[^"]*">(.*?)</span>', c)]
            snippet = re.search(r'<p class="mb-3[^"]*">(.*?)</p>', c, re.S)
            desc = strip_html(snippet.group(1)) if snippet else ""
            loc = spans[0] if spans else ""
            out.append(ad(id=f"adresowo:{slug.rsplit('-', 1)[-1]}", source="adresowo", url="https://adresowo.pl" + m.group(1),
                          title=" · ".join(x for x in [loc.replace("Warszawa ", ""), spans[1] if len(spans) > 1 else ""] if x) or "Mieszkanie",
                          price=num(price.group(1)) if price else None, area=num(area.group(1)) if area else None,
                          rooms=int(rooms.group(1)) if rooms else None, district=district_from(slug, loc),
                          subdistrict=loc.replace("Warszawa", "").strip() or None,
                          street=spans[1] if len(spans) > 1 else None, private=1, photo=img.group(1) if img else None, desc=desc))
        log(f"  Adresowo str. {page}: {len(out)} ofert")
        if not seen or f"_l{page + 1}" not in t:
            break
        page += 1
        time.sleep(delay)
    return out


# ---------------------------------------------------------------- LifeSpot (najem instytucjonalny – typy mieszkań)
LIFESPOT_WAW = ["https://lifespot.pl/inwestycja/lifespot-ostrobramska/", "https://lifespot.pl/inwestycja/warszawa-postepu/",
                "https://lifespot.pl/inwestycja/pustelnicka/"]


def lifespot(fetch, max_pages, delay, log=print):
    out = []
    for u in LIFESPOT_WAW:
        t = fetch(u)
        if not t:
            continue
        text = re.sub(r"\s+", " ", strip_html(t))
        addr = re.search(r"LifeSpot [A-ZŁŚŻ][\wąćęłńóśźż]+ ([^,]{3,40}), Warszawa", text)
        last = 0
        for m in re.finditer(r"od (\d[\d ]{2,5}) PLN ok\. (\d+) m 2 (.{0,40}?) ‹ › (.{2,30}?) (\d) pok\S* od", text):
            price, area, extra, kind, rooms = m.groups()
            unavailable = "Aktualnie niedostępne" in text[last:m.start()]
            last = m.end()
            if unavailable:
                continue
            name = u.rstrip("/").split("/")[-1]
            out.append(ad(id=f"lifespot:{norm(name)}-{norm(kind)}-{area}", source="lifespot", url=u,
                          title=f"LifeSpot {name.replace('lifespot-', '').replace('warszawa-', '').title()} · {kind.strip()} ok. {area} m²",
                          price=num(price), admin=0, area=float(area), rooms=int(rooms),
                          district=district_from(name, addr.group(1) if addr else ""), street=addr.group(1) if addr else None,
                          private=1, agency="LifeSpot (najem instytucjonalny)",
                          desc=f"Najem instytucjonalny – bez prowizji. Cena „od” to całkowity koszt z mediami. {extra}"))
        time.sleep(delay)
    log(f"  LifeSpot: {len(out)} dostępnych typów mieszkań")
    return out


SOURCES = {"morizon": morizon, "nieruchomosci-online": nol, "domiporta": domiporta, "adresowo": adresowo, "lifespot": lifespot}


# ---------------------------------------------------------------- szczegóły ofert z tych portali
def detail(fetch, r):
    """Zwraca słownik {desc, table, lat, lon, admin, year, floor} albo None."""
    t = fetch(r["url"])
    if not t:
        return None
    lat = lon = None
    desc = ""
    if r["source"] == "morizon":
        root = nuxt(t)
        g = find_key(root, "latitude")
        if g:
            lat, lon = g.get("latitude"), g.get("longitude")
        d = find_key(root, "description")
        desc = strip_html(d.get("description") or "") if d else ""
    for g in lds(t):
        s = json.dumps(g, ensure_ascii=False)
        if not desc:
            m = re.search(r'"description":\s*"((?:[^"\\]|\\.){200,})"', s)
            if m:
                desc = strip_html(json.loads('"' + m.group(1) + '"'))
        if lat is None:
            m = re.search(r'"latitude":\s*"?(5[12]\.\d+)"?,\s*"longitude":\s*"?(2[01]\.\d+)', s)
            if m:
                lat, lon = float(m.group(1)), float(m.group(2))
    if lat is None:
        m = re.search(r'itemprop="latitude"\s+content="(5[12]\.\d+)".*?itemprop="longitude"\s+content="(2[01]\.\d+)"', t, re.S) \
            or re.search(r'data-lat(?:itude)?="(5[12]\.\d+)"[^>]*data-(?:lng|lon)(?:gitude)?="(2[01]\.\d+)"', t)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
    page = strip_html(t)
    table = " ".join(re.findall(r"(?:Rok budowy|Piętro|Czynsz[^\n]{0,20}|Kaucja|Dostępne od|Winda|Miejsce parkingowe|Parking)\s*:?\s*[^\n]{1,40}", page))[:1500]
    if not desc:
        desc = page[:3000]
    year = re.search(r"Rok budowy\s*:?\s*(\d{4})", page)
    admin = re.search(r"Czynsz\s+(?:administracyjny|dla\s+administracji|adm\.?)\s*:?\s*([\d\s]{2,6})\s*zł", page)
    floor = re.search(r"Piętro\s*:?\s*(parter|\d+)", page, re.I)
    return {"desc": desc[:5000], "table": table, "lat": lat, "lon": lon,
            "admin": num(admin.group(1)) if admin else None, "year": int(year.group(1)) if year else None,
            "floor": floor_from(floor.group(1)) if floor else None}
