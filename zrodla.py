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
    "postepu": "Mokotów", "pohoskiego": "Mokotów", "bialej-floty": "Mokotów", "woronicza": "Mokotów", "tasmowa": "Mokotów",
    "centrum": "Śródmieście", "stare-miasto": "Śródmieście", "nowe-miasto": "Śródmieście", "suwak": "Mokotów", "stepkarska": "Mokotów", "sluzewska": "Mokotów", "domaniewska": "Mokotów", "wyczolki": "Ursynów", "zielona-bialoleka": "Białołęka", "kepa-zawadowska": "Wilanów",
}


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("ł", "l"))
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in s if not unicodedata.combining(c))).strip("-")


# słowa, które w zwykłym tekście znaczą co innego („koło metra”, „czyste mieszkanie”, „blisko centrum”) –
# liczą się tylko w polach lokalizacji (loose=True) i adresach URL, nie w tytułach i opisach
AMBIGUOUS = {"kolo", "czyste", "radosc", "piaski", "filtry", "centrum", "praga", "zeran", "gorce", "rakow", "solec"}


def district_from(*texts, loose=False):
    """Pierwsze pole (URL, lokalizacja, tytuł, opis…), które wskazuje dzielnicę; w nim wygrywa nazwa,
    która pada najwcześniej (przy remisie dłuższa: praga-poludnie przed praga)."""
    for t in texts:
        if not t:
            continue
        n = "-" + norm(t) + "-"
        lo = loose or " " not in t.strip()   # pole lokalizacji albo adres URL / slug
        best = None
        for key, val in AREAS.items():
            if key in AMBIGUOUS and not lo:
                continue
            i = n.find(f"-{key}-")
            if i >= 0 and (best is None or (i, -len(key)) < best[0]):
                best = ((i, -len(key)), val)
        if best:
            return best[1]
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
                floor=floor_from(n.get("floorFormatted")), district=district_from(*(loc[2:] or [""]), loose=True) or (loc[2] if len(loc) > 2 else None),
                subdistrict=loc[3] if len(loc) > 3 else None, street=(n.get("location") or {}).get("street"),
                private=0 if company.get("type") == "AGENCY" else 1, agency=company.get("name") if company.get("type") == "AGENCY" else None,
                photo=photo, created=n.get("addedAt"), desc=n.get("description")))
        log(f"  Morizon str. {page}/{pages}: {len(out)} ofert")
        page += 1
        time.sleep(delay)
    return out


# ---------------------------------------------------------------- nieruchomosci-online
def nol_meta(t):
    """Dane kafelków z nieruchomosci-online: {id: {loc, street, prc, rsur, title}} (dzielnica/osiedle jest tylko tu)."""
    out = {}
    for m in re.finditer(r'"a(\d{6,})":(\{"rccata"[^{}]*\})', t):
        try:
            d = json.loads(m.group(2))
        except ValueError:
            continue
        out[m.group(1)] = {"loc": d.get("rlocqtn"), "street": d.get("rlocstsn"),
                           "prc": num(d.get("prc")), "rsur": num(d.get("rsur"))}
    for m in re.finditer(r'/(\d{6,})\.html"[^>]*id="tertiary-name_\d+">([^<]{5,200})<', t):
        out.setdefault(m.group(1), {})["title"] = htmllib.unescape(m.group(2)).strip()
    return out


def nol(fetch, max_pages, delay, log=print):
    out, page = [], 1
    while page <= max_pages:
        t = fetch("https://warszawa.nieruchomosci-online.pl/mieszkania,wynajem/" + (f"?p={page}" if page > 1 else ""))
        if not t:
            break
        items = []
        meta = nol_meta(t)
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
            mt = meta.get(m.group(1), {}) if m else {}
            price = num(o.get("price")) or mt.get("prc")   # część ofert ma pustą cenę w JSON-LD
            if not m or not price:
                continue
            addr = io.get("address") or {}
            text = f"{o.get('name', '')} {io.get('description', '')}"
            # dzielnica/osiedle z danych kafelka (JSON-LD ma tylko ulicę); opis tylko w ostateczności
            district = district_from(mt.get("loc") or "", loose=True) or district_from(url, text)
            out.append(ad(id=f"nol:{m.group(1)}", source="nieruchomosci-online", url=url, title=mt.get("title") or o.get("name"),
                          price=price, area=num((io.get("floorSize") or {}).get("value")) or mt.get("rsur"),
                          rooms=int(io["numberOfRooms"]) if str(io.get("numberOfRooms", "")).isdigit() else None,
                          street=addr.get("streetAddress") or mt.get("street"), district=district,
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
    table = " ".join(re.findall(r"(?:Rok budowy|Piętro|Czynsz[^\n]{0,20}|Kaucja|Dostępne od|Winda|Miejsce parkingowe|Parking|Typ budynku|Liczba pięter[^\n]{0,12}|Stan nieruchomości|Typ kuchni|Liczba łazienek)\s*:?\s*[^\n]{1,40}", page))[:2000]
    if not desc:
        desc = page[:3000]
    year = re.search(r"Rok budowy\s*:?\s*(\d{4})", page)
    admin = re.search(r"Czynsz\s+(?:administracyjny|dla\s+administracji|adm\.?)\s*:?\s*([\d\s]{2,6})\s*zł", page)
    floor = re.search(r"Piętro\s*:?\s*(parter|\d+)", page, re.I)
    return {"desc": desc[:5000], "table": table, "lat": lat, "lon": lon,
            "admin": num(admin.group(1)) if admin else None, "year": int(year.group(1)) if year else None,
            "floor": floor_from(floor.group(1)) if floor else None}


# ---------------------------------------------------------------- Vantage Rent (najem instytucjonalny) – przez publiczną sitemapę
VANTAGE_CACHE = None  # ustawiane przez tracker: ścieżka do vantage_cache.json
MONTHS_PL = {"stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6, "lipca": 7, "sierpnia": 8,
             "września": 9, "października": 10, "listopada": 11, "grudnia": 12}


def vantage_parse(url, t):
    x = re.sub(r"\s+", " ", strip_html(t))
    i = x.find("Strona główna Lokale")
    if i < 0:
        return None
    x = x[i:i + 6000]
    city = re.search(r"\s(Warszawa|Kraków|Wrocław|Poznań|Gdańsk|Łódź|Katowice|Gdynia),\s*(?:ul\.|al\.|pl\.|os\.)?\s*([^O]{2,50}?) Opłata", x)         or re.search(r"\s(Warszawa|Kraków|Wrocław|Poznań|Gdańsk|Łódź|Katowice|Gdynia)()\b", x)
    price = re.search(r"Opłata za lokal (\d[\d ]{2,6}) PLN", x)
    if not city or not price:
        return {"city": city.group(1) if city else None}
    area = re.search(r"Metraż: ([\d.,]+)", x)
    rooms = re.search(r"Liczba pomieszczeń: (\d+)", x)
    floor = re.search(r"Piętro: (-?\d+)", x)
    avail = re.search(r"Dostępny od:? (Od zaraz|Już wkrótce|\d{1,2} \w+ \d{4})", x)
    admin = re.search(r"Opłata administracyjna (\d[\d ]{1,5})", x)
    desc = re.search(r"Opis lokalu (.*?)(?:Kalkulator Prezentowany|Zapytaj doradcę|$)", x[x.find("Opis lokalu") + 1:] if "Opis lokalu" in x else "")
    og = re.search(r'<meta property="og:image" content="(https://[^"]+)"', t)
    lat = re.search(r'data-lat="(5\d\.\d+)"[^>]*data-lng="(\d\d\.\d+)"', t) or re.search(r'"lat":\s*"?(5\d\.\d+)"?,\s*"lng":\s*"?(\d\d\.\d+)', t)
    free = None
    if avail:
        a = avail.group(1)
        if a == "Od zaraz":
            free = time.strftime("%Y-%m-%d")
        elif a != "Już wkrótce":
            d, mon, y = a.split()
            if mon in MONTHS_PL:
                free = f"{y}-{MONTHS_PL[mon]:02d}-{int(d):02d}"
    title = re.search(r"Strona główna Lokale \S+ (.+?) " + city.group(1), x)
    return {"city": city.group(1), "street": (city.group(2) or "").strip() or None, "price": num(price.group(1)), "admin": num(admin.group(1)) if admin else None,
            "area": num(area.group(1)), "rooms": int(rooms.group(1)) if rooms else None, "floor": int(floor.group(1)) if floor else None,
            "avail": avail.group(1) if avail else None, "free_from": free, "photo": og.group(1) if og else None,
            "lat": float(lat.group(1)) if lat else None, "lon": float(lat.group(2)) if lat else None,
            "title": re.sub(r"^\S+–\S+\s+", "", title.group(1)) if title else None, "desc": (desc.group(1) if desc else "")[:2000]}


def vantage(fetch, max_pages, delay, log=print):
    """max_pages tutaj = limit pobranych stron lokali w jednym uruchomieniu (reszta w kolejnych)."""
    cache = {}
    if VANTAGE_CACHE and VANTAGE_CACHE.exists():
        cache = json.loads(VANTAGE_CACHE.read_text(encoding="utf-8"))
    units_c, cities = cache.setdefault("units", {}), cache.setdefault("cities", {})
    idx = fetch("https://vantagerent.pl/sitemap_index.xml") or ""
    units = []
    for m in re.findall(r"<loc>([^<]+local-sitemap[^<]*)</loc>", idx):
        units += re.findall(r"<url>\s*<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>", fetch(m) or "")
    if not units:
        log("  ! Vantage: pusta sitemapa")
        return []
    pref = lambda u: re.sub(r"-\d.*$", "", u.rstrip("/").split("/")[-1])
    budget = max_pages * 10
    now = time.time()
    # 1) rozpoznaj miasto dla nowych ulic (sprawdź kilka najnowszych lokali)
    groups = {}
    for u, l in units:
        groups.setdefault(pref(u), []).append((l, u))
    for p, lst in groups.items():
        if budget <= 0:
            break
        known = cities.get(p)
        if isinstance(known, str):
            continue  # miasto ustalone
        if isinstance(known, (int, float)) and now - known < 7 * 86400:
            continue  # nie udało się ustalić niedawno – spróbuj za tydzień
        cities[p] = now
        for l, u in sorted(lst, reverse=True)[:8]:
            t = fetch(u)
            budget -= 1
            time.sleep(delay)
            d = vantage_parse(u, t) if t else None
            if d and d.get("city"):
                cities[p] = d["city"]
                break
    # 2) lokale w Warszawie: pobierz nowe / zmienione / dawno sprawdzone (dostępne co 2 dni, niedostępne co 7)
    todo = []
    for u, l in units:
        if cities.get(pref(u)) != "Warszawa":
            continue
        c = units_c.get(u)
        age = now - (c or {}).get("checked", 0)
        if not c or c.get("lastmod") != l or age > (2 if c.get("live") else 7) * 86400:
            todo.append((0 if not c else 1 if c.get("lastmod") != l else 2, -age, u, l))
    todo.sort()
    fetched = 0
    for _, _, u, l in todo:
        if budget <= 0:
            break
        t = fetch(u)
        budget -= 1
        fetched += 1
        d = vantage_parse(u, t) if t else None
        units_c[u] = {"lastmod": l, "checked": now, "live": bool(d and d.get("price")), "d": d if d and d.get("price") else None}
        time.sleep(delay)
    if VANTAGE_CACHE:
        VANTAGE_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    out = []
    for u, c in units_c.items():
        d = c.get("d")
        if not c.get("live") or not d:
            continue
        slug = u.rstrip("/").split("/")[-1]
        extra = "Dostępne „już wkrótce” – zapytaj o dokładny termin. " if d.get("avail") == "Już wkrótce" else ""
        out.append(ad(id=f"vantage:{slug}", source="vantage", url=u, title=f"Vantage Rent · {d.get('title') or d['street'] or slug} · {d['area']} m²",
                      price=d["price"], admin=d.get("admin"), area=d["area"], rooms=d["rooms"], floor=d["floor"],
                      district=district_from(d["street"] or "", slug), street=d["street"], private=1,
                      agency="Vantage Rent (najem instytucjonalny)", photo=d.get("photo"), lat=d.get("lat"), lon=d.get("lon"),
                      desc=f"Najem instytucjonalny Vantage Rent – bez prowizji. {extra}{d.get('desc') or ''}"))
    left = sum(1 for x in todo) - fetched
    log(f"  Vantage: {len(out)} wolnych lokali w Warszawie (sprawdzono {fetched} stron, w kolejce {max(0, left)}; "
        f"ulice w Warszawie: {sorted(p for p, c in cities.items() if c == 'Warszawa')})")
    return out


SOURCES["vantage"] = vantage
