"""Dodatkowe źródła ofert: Morizon (= Gratka), nieruchomosci-online, Domiporta, Adresowo, LifeSpot.

Każdy skaner zwraca listę ofert w tym samym formacie co Otodom/OLX w tracker.py.
Szczegóły (współrzędne, rok budowy, pełny opis) doczytuje funkcja detail(), tylko dla kandydatów.
"""
import base64, html as htmllib, json, re, time, unicodedata, urllib.error, urllib.parse, urllib.request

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
    "praga-poludnie": "Praga-Południe", "grochow": "Praga-Południe", "goclaw": "Praga-Południe", "goclawek": "Wawer",
    "saska-kepa": "Praga-Południe", "kamionek": "Praga-Południe", "praga-polnoc": "Praga-Północ", "nowa-praga": "Praga-Północ",
    "stara-praga": "Praga-Północ", "pelcowizna": "Praga-Północ", "targowek": "Targówek", "brodno": "Targówek", "zacisze": "Targówek",
    "elsnerow": "Targówek", "bialoleka": "Białołęka", "tarchomin": "Białołęka", "nowodwory": "Białołęka", "zeran": "Białołęka",
    "choszczowka": "Białołęka", "wawer": "Wawer", "anin": "Wawer", "falenica": "Wawer", "marysin": "Wawer", "miedzeszyn": "Wawer",
    "wesola": "Wesoła", "stara-milosna": "Wesoła", "rembertow": "Rembertów", "praga": "Praga-Północ",
    "miedzylesie": "Wawer", "radosc": "Wawer", "ostrobramska": "Praga-Południe", "pustelnicka": "Praga-Południe",
    "postepu": "Mokotów", "pohoskiego": "Mokotów", "bialej-floty": "Mokotów", "woronicza": "Mokotów", "tasmowa": "Mokotów",
    "centrum": "Śródmieście", "stare-miasto": "Śródmieście", "nowe-miasto": "Śródmieście", "suwak": "Mokotów", "sluzewska": "Mokotów", "domaniewska": "Mokotów", "wyczolki": "Ursynów", "zielona-bialoleka": "Białołęka", "kepa-zawadowska": "Wilanów",
    "praga-pld": "Praga-Południe", "praga-pln": "Praga-Północ",
}
# (uwaga: „stepkarska” usunięta – inwestycja Vantage przy Stępkarskiej jest w Gdańsku, nie na Mokotowie)

# odmiana nazw dzielnic i osiedli („na Mokotowie”, „w Śródmieściu”, „na Pradze-Południe”, „okolice Ursynowa”).
# Tylko formy jednoznaczne: „Woli” wyłącznie z „na” („do woli”), „Wesołej” tylko w polach lokalizacji,
# a sama „Praga” w odmianie („na Pradze”) nie wskazuje, o którą Pragę chodzi – pomijamy.
INFLECTED = {
    "mokotowie": "Mokotów", "mokotowa": "Mokotów", "na-woli": "Wola", "bielanach": "Bielany", "bielan": "Bielany",
    "srodmiesciu": "Śródmieście", "srodmiescia": "Śródmieście", "ursynowie": "Ursynów", "ursynowa": "Ursynów",
    "zoliborzu": "Żoliborz", "zoliborza": "Żoliborz", "ochocie": "Ochota", "bemowie": "Bemowo", "bemowa": "Bemowo",
    "targowku": "Targówek", "targowka": "Targówek", "bialolece": "Białołęka", "bialoleki": "Białołęka",
    "wawrze": "Wawer", "wawra": "Wawer", "wilanowie": "Wilanów", "wilanowa": "Wilanów", "wlochach": "Włochy",
    "ursusie": "Ursus", "ursusa": "Ursus", "wesolej": "Wesoła", "rembertowie": "Rembertów", "rembertowa": "Rembertów",
    "pradze-poludnie": "Praga-Południe", "pragi-poludnie": "Praga-Południe", "pradze-pld": "Praga-Południe",
    "pragi-pld": "Praga-Południe", "pradze-polnoc": "Praga-Północ", "pragi-polnoc": "Praga-Północ",
    "pradze-pln": "Praga-Północ", "pragi-pln": "Praga-Północ", "nowej-pradze": "Praga-Północ", "starej-pradze": "Praga-Północ",
    # osiedla
    "goclawiu": "Praga-Południe", "grochowie": "Praga-Południe", "saskiej-kepie": "Praga-Południe", "saskiej-kepy": "Praga-Południe",
    "kamionku": "Praga-Południe", "kabatach": "Ursynów", "natolinie": "Ursynów", "imielinie": "Ursynów",
    "tarchominie": "Białołęka", "sadybie": "Mokotów", "stegnach": "Mokotów", "sluzewcu": "Mokotów", "sluzewie": "Mokotów",
    "wierzbnie": "Mokotów", "ksawerowie": "Mokotów", "muranowie": "Śródmieście", "powislu": "Śródmieście",
    "mirowie": "Wola", "ulrychowie": "Wola", "odolanach": "Wola", "marymoncie": "Żoliborz", "mlocinach": "Bielany",
    "chomiczowce": "Bielany", "wawrzyszewie": "Bielany", "jelonkach": "Bemowo", "brodnie": "Targówek",
    "aninie": "Wawer", "falenicy": "Wawer", "miedzylesiu": "Wawer", "skoroszach": "Ursus", "okeciu": "Włochy",
    "szczesliwicach": "Ochota", "rakowcu": "Ochota",
}
LOOKUP = {**AREAS, **INFLECTED}


def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("ł", "l"))
    return re.sub(r"[^a-z0-9]+", "-", "".join(c for c in s if not unicodedata.combining(c))).strip("-")


# słowa, które w zwykłym tekście znaczą co innego („koło metra”, „czyste mieszkanie”, „blisko centrum”) –
# liczą się tylko w polach lokalizacji (loose=True) i adresach URL, nie w tytułach i opisach
AMBIGUOUS = {"zacisze", "kolo", "czyste", "radosc", "piaski", "filtry", "centrum", "praga", "zeran", "gorce", "rakow", "solec", "wesolej"}


def district_from(*texts, loose=False):
    """Pierwsze pole (URL, lokalizacja, tytuł, opis…), które wskazuje dzielnicę; w nim wygrywa nazwa,
    która pada najwcześniej (przy remisie dłuższa: praga-poludnie przed praga)."""
    for t in texts:
        if not t:
            continue
        n = "-" + norm(t) + "-"
        lo = loose or " " not in t.strip()   # pole lokalizacji albo adres URL / slug
        best = None
        for key, val in LOOKUP.items():
            if key in AMBIGUOUS and not lo:
                continue
            i = n.find(f"-{key}-")
            if i >= 0 and (best is None or (i, -len(key)) < best[0]):
                best = ((i, -len(key)), val)
        if best:
            return best[1]
    return None


# nazwy dzielnic (z odmianą) – do sprawdzenia, czy tytuł wprost podaje dzielnicę
_DFORMS = {norm(d): d for d in DISTRICTS}
_DFORMS.update({k: v for k, v in INFLECTED.items() if norm(v)[:4] == k.replace("na-", "")[:4]
                or k.startswith(("pradze", "pragi"))})
_DFORMS.update({"wawrze": "Wawer", "wawra": "Wawer", "na-woli": "Wola"})
_DFORMS.pop("wesolej", None)
# „Wola Park”, „Mokotów One” itp. to nazwy galerii i budynków, nie dzielnica ogłoszenia
_NOT_PLACE = {"park", "plaza", "point", "one", "tower", "towers", "business", "center", "centre", "city", "office", "square"}


def explicit_district(text):
    """Dzielnica podana w tekście wprost nazwą (nie osiedlem); None, gdy brak albo padają dwie różne."""
    n = "-" + norm(text) + "-"
    found = set()
    for key, val in _DFORMS.items():
        for m in re.finditer(f"-{key}-", n):
            if n[m.end():].split("-", 1)[0] not in _NOT_PLACE:
                found.add(val)
    # „Praga-Południe” zawiera też „…-poludnie”; wystarczy, że dzielnice są różne
    return found.pop() if len(found) == 1 else None


# ulice w całości leżące w jednej dzielnicy – tylko do uzupełnienia BRAKUJĄCEJ dzielnicy.
# Klucz = ostatni człon nazwy (jak tracker.street_key). Ulice przechodzące przez kilka dzielnic
# (Grzybowska, Puławska, Aleje Jerozolimskie, Czerniakowska, Wilanowska, Górczewska…) celowo pominięte.
STREETS = {d: k.split() for d, k in {
    "Mokotów": "bacha batuty bukowinska cybernetyki domaniewska dworkowa konstruktorska korsykanska lukowa mozarta "
               "noskowskiego postepu wiktorska wielicka wynalazek wyscigowa chodkiewicza jazgarzewska wislicka rewolucyjnej "
               "neseberska bluszczanska woronicza suwak tasmowa pohoskiego floty odynca pyjasa cybulskiego kazimierzowska "
               "bartycka belwederska sobieskiego magazynowa sandomierska rakowiecka madalinskiego narbutta malczewskiego "
               "idzikowskiego czerska chelmska sielecka beethovena",
    "Ursynów": "polinezyjska belgradzka lanciego roentgena puszczyka wasowskiego dereniowa gandhiego pileckiego "
               "stryjenskich kazury narodowej",
    "Praga-Południe": "czapelska majdanska meissnera uminskiego meksykanska ostrobramska rodziewiczowny lizbonska mladzka "
                      "komorska zupnicza waszyngtona francuska zjednoczonych grenadierow fieldorfa abrahama jugoslowianska "
                      "kinowa kwiatkowskiego nobla zwyciezcow paryska walecznych egipska afrykanska komorowskiego nasielska "
                      "lukowska pustelnicka szaserow skalskiego",
    "Wola": "kasprzaka ordona plocka okocimska burakowska siedmiogrodzka gibalskiego leszno zytnia kolejowa wolska "
            "olbrachta guminska czorsztynska lucka krochmalna",
    "Śródmieście": "chmielna zlota foksal freta kopernika kredytowa mokotowska plater tamka twarda wyzwolenia nowogrodzka "
                   "kruczkowskiego zakroczymska dobra bagno krucza hoza wilcza marszalkowska nalewki podwale swietokrzyska "
                   "smolna ludna mazowiecka szpitalna poznanska wspolna lwowska koszykowa swiat slominskiego",
    "Bemowo": "lazurowa szeligowska coopera lokuciewskiego raginisa narwik swietlikow",
    "Ursus": "skoroszewska konotopska giserska habicha",
    "Bielany": "sokratesa wrzeciono szegedynska agorze petofiego conrada zeromskiego literacka",
    "Targówek": "rembielinska malborska krasnobrodzka wyspowa kondratowicza plosa oliwska",
    "Białołęka": "callas swiatowida marywilska berensona strumykowa geodezyjna dionizosa aluzyjna krzyzowki warzelnicza",
    "Wilanów": "sarmacka hlonda rzeczypospolitej syta bruzdowa janina klimczaka",
    "Włochy": "szczesna przedpole sabaly urwana",
    "Ochota": "opaczewska wlodarzewska banacha barska mianowskiego grojecka",
    "Żoliborz": "krasinskiego mickiewicza rydygiera przasnyska potocka",
    "Wesoła": "krokusow",
    "Praga-Północ": "stalowa targowa zabkowska listopada inzynierska okrzei ratuszowa",
}.items()}
STREETS = {s: d for d, lst in STREETS.items() for s in lst}
_STREET_SKIP = {"ul", "ulica", "al", "aleja", "aleje", "pl", "plac", "os", "osiedle", "gen", "ks", "sw", "marsz", "prof", "dr",
                "rondo", "warszawa", "im", "bp", "kard", "mjr", "plk", "kpt", "inz", "por"}


def street_district(street):
    """Dzielnica z nazwy ulicy (tylko ulice z listy STREETS), np. „ul. Polinezyjska 5” -> Ursynów."""
    words = [w for w in norm(street or "").split("-")
             if len(w) >= 3 and not any(ch.isdigit() for ch in w) and w not in _STREET_SKIP]
    return STREETS.get(words[-1]) if words else None


ROOM_AD = re.compile(r"\bpok[oó]j\w*\s+(?:do\s+wynaj|na\s+wynaj|w\s+\d[\s-]*pok|dla\s+(?:jednej|1)\s+os)|"
                     r"\bpokoje\s+(?:\w+\s+){0,3}do\s+wynaj|wsp[oó]łlokator|wspollokator|\bstancj", re.I)


def is_room_ad(title, desc, area):
    """Ogłoszenie pokoju w mieszkaniu (nie całego mieszkania): opis/tytuł mówi o pokoju, a metraż ≤ 20 m²
    (sama fraza nie wystarcza – w ofertach mieszkań też pada „pokój do pracy”)."""
    return bool(area and area <= 20 and ROOM_AD.search(f"{title or ''} {(desc or '')[:300]}"))


_ROOM_WORDS = {"jedno": 1, "dwu": 2, "trzy": 3, "cztero": 4, "piecio": 5}


def rooms_from_title(title):
    """Liczba pokoi z tytułu: „kawalerka”/„studio” = 1, „2-pokojowe”, „3 pokoje”, „dwupokojowe”."""
    n = "-" + norm(title) + "-"
    if re.search(r"-(kawalerk\w*|garsonier\w*|studio)-", n):
        return 1
    m = re.search(r"-([1-6])-?(?:pok|pokoj\w*|pokoi)-", n) or re.search(r"-(jedno|dwu|trzy|cztero|piecio)-?pokoj\w*-", n)
    if not m:
        return None
    return int(m.group(1)) if m.group(1).isdigit() else _ROOM_WORDS[m.group(1)]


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
    return fix(base)


def fix(a):
    """Wspólne poprawki dla wszystkich źródeł (także Otodom/OLX w tracker.py)."""
    # czynsz równy cenie (lub wyższy) = wpisano czynsz najmu w pole czynszu administracyjnego → nieznany
    if a.get("admin") and a.get("price") and a["admin"] >= 0.95 * a["price"]:
        a["admin"] = None
    if not a.get("rooms"):
        a["rooms"] = rooms_from_title(a.get("title"))
    if not a.get("district"):
        a["district"] = street_district(a.get("street"))
    return a


def keep(ads):
    """Odrzuca ogłoszenia pokoi (nie całych mieszkań)."""
    return [a for a in ads if not is_room_ad(a.get("title"), a.get("desc"), a.get("area"))]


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
                floor=floor_from(n.get("floorFormatted")),
                # część ofert ma w lokalizacji tylko „Warszawa” – wtedy dzielnica z tytułu/opisu (bez słów dwuznacznych)
                district=district_from(*(loc[2:] or [""]), loose=True) or (loc[2] if len(loc) > 2 else None)
                or district_from(n.get("advertisementText") or n.get("title"), (n.get("description") or "")[:600]),
                subdistrict=loc[3] if len(loc) > 3 else None, street=(n.get("location") or {}).get("street"),
                private=0 if company.get("type") == "AGENCY" else 1, agency=company.get("name") if company.get("type") == "AGENCY" else None,
                photo=photo, created=n.get("addedAt"), desc=n.get("description")))
        log(f"  Morizon str. {page}/{pages}: {len(out)} ofert")
        page += 1
        time.sleep(delay)
    return keep(out)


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
    return keep(out)


# ---------------------------------------------------------------- Domiporta
def domiporta_meta(t):
    """Dane kafelków Domiporty: {id: {admin, loc: [dzielnica, osiedle…], street}} – JSON-LD nie ma czynszu ani osiedla."""
    out = {}
    for part in re.split(r'<article class="sneakpeak[^"]*"\s+data-detail-id="', t)[1:]:
        i = part[:part.find('"')]
        part = part[:part.find("</article>")]
        d = {}
        fee = re.search(r'sneakpeak__price_fee">([^<]*)', part)
        if fee and "czynsz" in fee.group(1):
            d["admin"] = num(htmllib.unescape(fee.group(1)))
        ti = re.search(r'<a title="([^"]*)"', part)
        if ti:
            # „mieszkanie na wynajem 54m2 mieszkanie Warszawa, Praga-Południe, Saska Kępa, al. Stanów Zjednoczonych”
            m = re.search(r"Warszawa((?:,\s*[^,]+)*)\s*$", htmllib.unescape(ti.group(1)))
            parts = [x.strip() for x in (m.group(1) if m else "").split(",") if x.strip()]
            d["loc"] = parts[:-1]      # ostatni człon to ulica
            d["street"] = parts[-1] if parts else None
        out[i] = d
    return out


def domiporta(fetch, max_pages, delay, log=print):
    out, page = [], 1
    while page <= max_pages:
        t = fetch("https://www.domiporta.pl/mieszkanie/wynajme/mazowieckie/warszawa?SortType=DataDesc" + (f"&PageNumber={page}" if page > 1 else ""))
        if not t:
            break
        meta = domiporta_meta(t)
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
                    mt = meta.get(m.group(1), {})
                    loc = mt.get("loc") or []
                    out.append(ad(id=f"domiporta:{m.group(1)}", source="domiporta", url=url, title=it.get("name"),
                                  price=num(of.get("price")), area=num((io.get("floorSize") or {}).get("value")),
                                  admin=mt.get("admin"),
                                  rooms=io.get("numberOfRooms"), street=(io.get("address") or {}).get("streetAddress") or mt.get("street"),
                                  district=district_from(url.split("/")[-2]) or district_from(*loc, loose=True),
                                  subdistrict=loc[1] if len(loc) > 1 and loc[1] != loc[0] else None, photo=it.get("image"),
                                  created=it.get("datePosted"), desc=it.get("description")))
        log(f"  Domiporta str. {page}: {len(out)} ofert")
        if not found or f"PageNumber={page + 1}" not in t:
            break
        page += 1
        time.sleep(delay)
    return keep(out)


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
            second = spans[1] if len(spans) > 1 else None
            sub = loc.replace("Warszawa", "").strip() or None
            # „Warszawa · Kabaty” – gdy brak ulicy, drugi wiersz to dzielnica/osiedle, nie ulica
            if second and not sub and not re.match(r"(ul|al|pl|os|aleja|aleje|plac|rondo)\b\.?", second, re.I) \
                    and district_from(second, loose=True):
                sub, second = second, None
            out.append(ad(id=f"adresowo:{slug.rsplit('-', 1)[-1]}", source="adresowo", url="https://adresowo.pl" + m.group(1),
                          title=" · ".join(x for x in [loc.replace("Warszawa ", ""), spans[1] if len(spans) > 1 else ""] if x) or "Mieszkanie",
                          price=num(price.group(1)) if price else None, area=num(area.group(1)) if area else None,
                          rooms=int(rooms.group(1)) if rooms else None, district=district_from(slug, loc, sub or "", loose=True),
                          subdistrict=sub, street=second, private=1, photo=img.group(1) if img else None, desc=desc))
        log(f"  Adresowo str. {page}: {len(out)} ofert")
        if not seen or f"_l{page + 1}" not in t:
            break
        page += 1
        time.sleep(delay)
    return keep(out)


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


# ---------------------------------------------------------------- Sprzedajemy.pl (dużo ofert prywatnych)
def sprzedajemy_parse(t):
    out = []
    for c in re.findall(r'<article class="element[^"]*">(.*?)</article>', t, re.S):
        m = re.search(r'<h2 class="title[^"]*">\s*<a href="(/[^"]+-nr(\d+))"[^>]*>(.*?)</a>', c, re.S)
        if not m:
            continue
        price = re.search(r'<span class="price[^"]*">\s*([\d\s\xa0]+)\s*zł', c)
        area = re.search(r"Pow\.:\s*</span>\s*([\d.,]+)\s*m", c)
        prec = re.search(r'<span class="precinct">([^<]+)</span>', c)
        city = re.search(r'<strong class="city">\s*([^<]+?)\s*</strong>', c)
        if city and "Warszawa" not in city.group(1):
            continue
        img = re.search(r'<img src="(https://thumbs\.img-sprzedajemy\.pl/[^"]+)"', c)
        when = re.search(r'<time class="time" datetime="([^"]+)"', c)
        title = strip_html(m.group(3))
        sub = strip_html(prec.group(1)) if prec else None
        private = 1 if "seller-type-info--private" in c else 0
        out.append(ad(id=f"sprzedajemy:{m.group(2)}", source="sprzedajemy", url="https://sprzedajemy.pl" + m.group(1),
                      title=title, price=num(price.group(1)) if price else None, area=num(area.group(1)) if area else None,
                      district=district_from(sub or "", title, m.group(1), loose=True), subdistrict=sub,
                      private=private, agency=None if private else "firma (Sprzedajemy)",
                      photo=img.group(1).replace("/350x250c/", "/1000x901c/") if img else None,
                      created=when.group(1).replace(" ", "T") if when else None))
    return out


def sprzedajemy(fetch, max_pages, delay, log=print):
    out, seen = [], set()
    for page in range(max_pages):
        t = fetch(f"https://sprzedajemy.pl/warszawa/nieruchomosci/mieszkania/wynajem?offset={page * 30}")
        if not t:
            break
        got = [a for a in sprzedajemy_parse(t) if a["id"] not in seen]
        seen.update(a["id"] for a in got)
        out += got
        log(f"  Sprzedajemy str. {page + 1}: {len(out)} ofert")
        if not got or f"offset={(page + 1) * 30}" not in t:
            break
        time.sleep(delay)
    return keep(out)


# ---------------------------------------------------------------- Szybko.pl (współrzędne i rok budowy już na liście)
SZYBKO_LIST = "https://szybko.pl/l/na-wynajem/lokal-mieszkalny/Warszawa?price_max_rent=6000&sort=newest"


def szybko_parse(t):
    out = []
    for c in re.split(r'<div id="asset-\d+"', t)[1:]:
        m = re.search(r'href="(/o/na-wynajem/lokal-mieszkalny/[^"]+/oferta-(\d+))"', c)
        if not m:
            continue
        price = re.search(r'listing-price">\s*([\d\s\xa0]+)\s*(?:PLN|zł)', c)
        title = re.search(r'listing-title-heading[^>]*>\s*(.*?)\s*</a>', c, re.S)
        addr = re.search(r'data-lat="(5[12]\.\d+)"\s+data-lon="(2[01]\.\d+)".*?</i>\s*(.*?)\s*</a>', c, re.S)
        area = re.search(r'asset-feature area">\s*([\d.,]+)\s*m', c)
        rooms = re.search(r'asset-feature rooms">\s*(\d+)', c)
        year = re.search(r'asset-feature year_built">\s*(\d{4})', c)
        img = re.search(r'<img class="img-responsive[^"]*" src="(https://mediaproxy\.szybko\.pl/[^"]+)"', c)
        snippet = re.search(r'<p class="listing-desc[^"]*">(.*?)</p>', c, re.S) or re.search(r"<p>(.*?)</p>", c, re.S)
        loc = strip_html(addr.group(3)) if addr else ""
        dm = re.match(r"Warszawa\s*\(([^)]+)\)\s*,?\s*(.*)", loc)
        sub = dm.group(1).strip() if dm else None
        street = (dm.group(2).strip() or None) if dm else None
        org = re.search(r'data-orgId="(\d*)"', c)
        out.append(ad(id=f"szybko:{m.group(2)}", source="szybko", url="https://szybko.pl" + m.group(1),
                      title=strip_html(title.group(1)) if title else "Mieszkanie", price=num(price.group(1)) if price else None,
                      area=num(area.group(1)) if area else None, rooms=int(rooms.group(1)) if rooms else None,
                      district=district_from(sub or "", loc, m.group(1), loose=True), subdistrict=sub, street=street,
                      lat=float(addr.group(1)) if addr else None, lon=float(addr.group(2)) if addr else None,
                      private=0 if org and org.group(1) else 1, agency="biuro (Szybko.pl)" if org and org.group(1) else None,
                      photo=img.group(1).replace("/375x284/", "/1180x600/") if img else None,
                      desc=(f"Rok budowy: {year.group(1)}. " if year else "") + (strip_html(snippet.group(1)) if snippet else "")))
    return out


def szybko(fetch, max_pages, delay, log=print):
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        t = fetch(SZYBKO_LIST + (f"&strona={page}" if page > 1 else ""))
        if not t:
            break
        got = [a for a in szybko_parse(t) if a["id"] not in seen]
        seen.update(a["id"] for a in got)
        out += got
        if page % 10 == 0 or not got:
            log(f"  Szybko.pl str. {page}: {len(out)} ofert")
        if not got or f"strona={page + 1}" not in t:
            break
        time.sleep(delay)
    log(f"  Szybko.pl: {len(out)} ofert")
    return keep(out)


SOURCES = {"morizon": morizon, "nieruchomosci-online": nol, "domiporta": domiporta, "adresowo": adresowo, "lifespot": lifespot,
           "sprzedajemy": sprzedajemy, "szybko": szybko}


# ---------------------------------------------------------------- szczegóły ofert z tych portali
GONE_RE = re.compile(r"To ogłoszenie nie jest już dostępne|To ogłoszenie (?:wygasło|zostało zakończone)|"
                     r"Ogłoszenie (?:jest )?(?:nieaktualne|wygasło)\b|Oferta (?:jest )?nieaktualna\b", re.I)


def is_gone(html):
    """Strona ogłoszenia mówi, że oferta zdjęta (tylko widoczny tekst – bez skryptów z tłumaczeniami interfejsu)."""
    t = re.sub(r"<script\b.*?</script>|<form\b.*?</form>", " ", html or "", flags=re.S | re.I)
    return bool(GONE_RE.search(t))


def detail(fetch, r):
    """Zwraca słownik {desc, table, lat, lon, admin, year, floor, district} albo None ({"gone": True} gdy zdjęte)."""
    if r["source"] == "gratka":
        return gratka_detail(r)
    if r["source"] in ("lett", "mapawynajmu"):
        return new_detail(fetch, r)
    t = fetch(r["url"])
    if not t:
        return None
    if is_gone(t):
        return {"gone": True}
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
    if not desc and r["source"] == "szybko":
        i = t.find('<div class="show-more">')
        if i >= 0:
            j = t.find('<h3 class="desc-headline', i)
            desc = strip_html(t[i: j if j > i else i + 20000])
    page = strip_html(t)
    table = " ".join(re.findall(r"(?:Rok budowy|Piętro|Parking|Cechy oferty|Czynsz[^\n]{0,20}|Kaucja|Dostępne od|Winda|Miejsce parkingowe|Parking|Typ budynku|Liczba pięter[^\n]{0,12}|Stan nieruchomości|Typ kuchni|Liczba łazienek)\s*:?\s*[^\n]{1,40}", page))[:2000]
    if not desc:
        desc = page[:3000]
    year = re.search(r"Rok budowy\s*:?\s*(\d{4})", page)
    admin = re.search(r"Czynsz\s+(?:administracyjny|dla\s+administracji|adm\.?)\s*:?\s*([\d\s]{2,6})\s*zł", page)
    # pola czynszu właściwe dla portalu (na stronach są też kafelki podobnych ofert z ich własnym czynszem –
    # dlatego tylko pola z części głównej, nie „+ czynsz” z kafelków)
    if not admin and r["source"] == "adresowo":
        admin = re.search(r"\+\s*opłaty\s+([\d\s]{2,6})(?:[.,]\d{2})?\s*(?:zł|pln|złotych)", page) or re.search(r"\bOpłaty\s*\n\s*([\d\s]{2,6})(?:[.,]\d{2})?\s*(?:zł|pln|złotych)\s*/\s*miesiąc", page)
    if not admin and r["source"] == "nieruchomosci-online":
        admin = re.search(r"Opłaty uzupełniające\s*:?\s*([\d\s]{2,6})(?:[.,]\d{2})?\s*(?:zł|pln|złotych)", page)
    if not admin and r["source"] == "domiporta":
        m = re.search(r'features__item_name">\s*Czynsz[^<]*</span>(.{0,200}?)</span>', t, re.S)
        admin = re.search(r"(\d[\d\s]{1,6})\s*zł", strip_html(m.group(1))) if m else None
    if lat is None:
        # Vantage (i inne strony z mapą Google): znacznik w JSON-ie strony
        m = re.search(r'"marker":\{"lat":"(5[0-4]\.\d+)","lng":"(1[4-9]\.\d+|2[0-4]\.\d+)"', t)
        if m:
            lat, lon = float(m.group(1)), float(m.group(2))
        elif r.get("lat"):
            lat, lon = r["lat"], r.get("lon")
    floor = re.search(r"Piętro\s*:?\s*(parter|\d+)", page, re.I)
    adm = num(admin.group(1)) if admin else None
    # nieruchomosci-online: dzielnica z danych strony (pewniejsza niż zgadywanie z opisu na liście)
    dist = None
    if r["source"] == "nieruchomosci-online":
        m = re.search(r'"rlocqtn":"((?:[^"\\]|\\.)*)"', t)
        dist = district_from(json.loads('"' + m.group(1) + '"'), loose=True) if m else None
        if not dist:
            m = re.search(r"<title>[^<]*Warszawa,\s*([^<|]+)", t)
            dist = district_from(m.group(1), loose=True) if m else None
        if not dist:  # „Wyposażone M2 na Białołęce Warszawa”
            m = re.search(r"<title>([^<]*)", t)
            dist = district_from(m.group(1)) if m else None
    return {"desc": desc[:5000], "table": table, "lat": lat, "lon": lon, "district": dist,
            "admin": adm if adm and adm < 5000 else None, "year": int(year.group(1)) if year else None,
            "floor": floor_from(floor.group(1)) if floor else None}


# ---------------------------------------------------------------- Vantage Rent (najem instytucjonalny) – przez publiczną sitemapę
VANTAGE_CACHE = None  # ustawiane przez tracker: ścieżka do vantage_cache.json
VANTAGE_CACHE_V = 2   # v2: miasto ze współrzędnych znacznika (v1 zgadywało z tekstu i np. Stępkarską/Gdańsk brało za Kraków)
MONTHS_PL = {"stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6, "lipca": 7, "sierpnia": 8,
             "września": 9, "października": 10, "listopada": 11, "grudnia": 12}
VANTAGE_CITIES = "Warszawa|Kraków|Wrocław|Poznań|Gdańsk|Łódź|Katowice|Gdynia"
# przybliżone granice miast (lat_min, lat_max, lon_min, lon_max) – wystarczą do odróżnienia Warszawy od reszty
CITY_BOX = {"Warszawa": (52.09, 52.37, 20.85, 21.28), "Kraków": (49.97, 50.13, 19.79, 20.22),
            "Wrocław": (51.04, 51.21, 16.80, 17.18), "Poznań": (52.29, 52.51, 16.73, 17.07),
            "Łódź": (51.68, 51.86, 19.32, 19.64), "Gdynia": (54.45, 54.60, 18.43, 18.58),
            "Gdańsk": (54.27, 54.45, 18.43, 18.95), "Katowice": (50.20, 50.30, 18.90, 19.10)}


def city_from_coords(lat, lon):
    if lat is None or lon is None:
        return None
    for city, (a, b, c, d) in CITY_BOX.items():
        if a <= lat <= b and c <= lon <= d:
            return city
    return "inne"


def vantage_parse(url, t):
    """Strona lokalu Vantage. Dwa układy strony: stary („Warszawa, ul. Taśmowa 2 Opłata za lokal 3399 PLN/MC…
    Liczba pomieszczeń”) i nowy („Łódź, Polesie 2221 PLN/MC Cena bez opłat… Liczba pokoi… Opłata eksploatacyjna”)."""
    x = re.sub(r"\s+", " ", strip_html(t))
    i = x.find("Strona główna Lokale")
    if i < 0:
        return None   # m.in. strona „Oooops! Coś poszło nie tak” (lokal zdjęty, HTTP 404)
    x = x[i:i + 6000]
    co = re.search(r'"marker":\{"lat":"(5\d\.\d+)","lng":"(1\d\.\d+|2\d\.\d+)"', t) \
        or re.search(r'data-lat="(5\d\.\d+)"[^>]*data-lng="(\d\d\.\d+)"', t) or re.search(r'"lat":\s*"?(5\d\.\d+)"?,\s*"lng":\s*"?(\d\d\.\d+)', t)
    lat, lon = (float(co.group(1)), float(co.group(2))) if co else (None, None)
    head = re.search(r"Strona główna Lokale \S+ (.+?) (" + VANTAGE_CITIES + r")(?:,\s*([^O]{2,50}?))?\s+(?:Opłata za lokal|\d[\d ]* PLN)", x)
    city = city_from_coords(lat, lon) or (head.group(2) if head else None)
    price = re.search(r"Opłata za lokal (\d[\d ]{2,6}) PLN", x) or re.search(r"(\d[\d ]{2,6}) PLN/MC", x)
    if not city or not price:
        return {"city": city}
    area = re.search(r"Metraż: ([\d.,]+)", x)
    rooms = re.search(r"Liczba (?:pomieszczeń|pokoi): (\d+)", x)
    floor = re.search(r"Piętro: (-?\d+)", x)
    avail = re.search(r"Dostępny od:? (Od zaraz|Już wkrótce|\d{1,2} \w+ \d{4})", x)
    admin = re.search(r"Opłata (?:administracyjna|eksploatacyjna) (\d[\d ]{1,5})", x)
    desc = re.search(r"Opis lokalu (.*?)(?:Kalkulator Prezentowany|Zapytaj doradcę|$)", x[x.find("Opis lokalu") + 1:] if "Opis lokalu" in x else "")
    og = re.search(r'<meta property="og:image" content="(https://[^"]+)"', t)
    free = None
    if avail:
        a = avail.group(1)
        if a == "Od zaraz":
            free = time.strftime("%Y-%m-%d")
        elif a != "Już wkrótce":
            d, mon, y = a.split()
            if mon in MONTHS_PL:
                free = f"{y}-{MONTHS_PL[mon]:02d}-{int(d):02d}"
    title = head.group(1) if head else (re.search(r"Strona główna Lokale \S+ (\S+ \S+)", x) or [None, None])[1]
    rest = (head.group(3) or "").strip() if head else ""
    if re.match(r"(?:ul\.|al\.|pl\.|os\.)", rest) or re.search(r"\d", rest):
        street, sub = re.sub(r"^(?:ul\.|al\.|pl\.|os\.)\s*", "", rest), None
    else:   # nowy układ: po mieście jest osiedle/dzielnica, ulica tylko w tytule („Rembielińskiego 6/37A”)
        street, sub = (re.sub(r"/\S+$", "", title) if title else None), rest or None
    return {"city": city, "street": street or None, "sub": sub, "price": num(price.group(1)), "admin": num(admin.group(1)) if admin else None,
            "area": num(area.group(1)) if area else None, "rooms": int(rooms.group(1)) if rooms else None,
            "floor": int(floor.group(1)) if floor else None,
            "avail": avail.group(1) if avail else None, "free_from": free, "photo": og.group(1) if og else None,
            "lat": lat, "lon": lon, "title": title, "desc": (desc.group(1) if desc else "")[:2000]}


def vantage(fetch, max_pages, delay, log=print):
    """max_pages tutaj = limit pobranych stron lokali w jednym uruchomieniu (reszta w kolejnych).
    Najpierw ustalamy miasto każdej inwestycji (prefiks adresu lokalu, np. „tasmowa”), potem pobieramy lokale z Warszawy."""
    cache = {}
    if VANTAGE_CACHE and VANTAGE_CACHE.exists():
        cache = json.loads(VANTAGE_CACHE.read_text(encoding="utf-8"))
    if cache.get("v") != VANTAGE_CACHE_V:
        cache = {"v": VANTAGE_CACHE_V, "units": cache.get("units") or {}}   # miasta z v1 bywały błędne – ustal od nowa
    units_c, cities = cache.setdefault("units", {}), cache.setdefault("cities", {})
    expired = lambda: getattr(fetch, "expired", False)
    idx = fetch("https://vantagerent.pl/sitemap_index.xml") or ""
    units = []
    for m in re.findall(r"<loc>([^<]+local-sitemap[^<]*)</loc>", idx):
        units += re.findall(r"<url>\s*<loc>([^<]+)</loc>\s*<lastmod>([^<]+)</lastmod>", fetch(m) or "")
    if not units:
        log("  ! Vantage: pusta sitemapa")
        return []
    pref = lambda u: re.sub(r"-\d.*$", "", u.rstrip("/").split("/")[-1])
    budget = max_pages * 10
    # na ustalanie miast najwyżej połowa limitu – reszta na lokale (wcześniej szybki skan zużywał wszystko na miasta)
    discover = max(10, budget // 2)
    now = time.time()
    # 1) miasto dla nowych inwestycji: najnowsze lokale (część adresów z sitemapy to już 404), max 3 próby
    groups = {}
    for u, l in units:
        groups.setdefault(pref(u), []).append((l, u))
    # najpierw prefiksy wyglądające na warszawskie ulice (z AREAS/STREETS) – w szybkim skanie liczą się najbardziej
    order = sorted(groups, key=lambda p: (not (p in AREAS or street_district(p)), -len(groups[p])))
    tried = 0
    for p in order:
        if discover <= 0 or expired():
            break
        known = cities.get(p)
        if isinstance(known, str):
            continue  # miasto ustalone
        if isinstance(known, (int, float)) and now - known < 86400:
            continue  # nie udało się ustalić dziś – jutro spróbujemy innych lokali
        cand = [(l, u) for l, u in sorted(groups[p], reverse=True) if not (units_c.get(u) or {}).get("gone")]
        for l, u in cand[:3]:
            t = fetch(u)
            if t is None and expired():
                break
            budget -= 1
            discover -= 1
            tried += 1
            time.sleep(delay)
            d = vantage_parse(u, t) if t else None
            if not d:   # lokal zdjęty (404) – zapamiętaj, żeby następnym razem sprawdzić inne
                units_c[u] = {"lastmod": l, "checked": now, "live": False, "gone": True, "d": None}
            if d and d.get("city"):
                cities[p] = d["city"]
                if d.get("price"):   # strona już pobrana – od razu zapisz lokal
                    units_c[u] = {"lastmod": l, "checked": now, "live": True, "d": d}
                break
        else:
            cities[p] = now
    # 2) lokale w Warszawie: nowe / zmienione / dawno sprawdzone (dostępne co 2 dni, niedostępne co 7, zdjęte co 14)
    todo = []
    for u, l in units:
        if cities.get(pref(u)) != "Warszawa":
            continue
        c = units_c.get(u)
        age = now - (c or {}).get("checked", 0)
        every = 2 if (c or {}).get("live") else 14 if (c or {}).get("gone") else 7
        if not c or c.get("lastmod") != l or age > every * 86400:
            todo.append((0 if not c else 1 if c.get("lastmod") != l else 2, -age, u, l))
    todo.sort()
    fetched = 0
    for _, _, u, l in todo:
        if budget <= 0 or expired():
            break
        t = fetch(u)
        if t is None and expired():
            break   # limit czasu źródła – nie oznaczaj lokalu jako zdjętego
        budget -= 1
        fetched += 1
        d = vantage_parse(u, t) if t else None
        live = bool(d and d.get("price"))
        units_c[u] = {"lastmod": l, "checked": now, "live": live, "gone": not d, "d": d if live else None}
        time.sleep(delay)
    if VANTAGE_CACHE:
        VANTAGE_CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    out = []
    for u, c in units_c.items():
        d = c.get("d")
        if not c.get("live") or not d or d.get("city") != "Warszawa":
            continue
        slug = u.rstrip("/").split("/")[-1]
        extra = "Dostępne „już wkrótce” – zapytaj o dokładny termin. " if d.get("avail") == "Już wkrótce" else ""
        out.append(ad(id=f"vantage:{slug}", source="vantage", url=u, title=f"Vantage Rent · {d.get('title') or d['street'] or slug} · {d['area']} m²",
                      price=d["price"], admin=d.get("admin"), area=d["area"], rooms=d["rooms"], floor=d["floor"],
                      district=district_from(d.get("sub") or "", loose=True) or district_from(d["street"] or "", slug),
                      subdistrict=d.get("sub"), street=d["street"], private=1,
                      agency="Vantage Rent (najem instytucjonalny)", photo=d.get("photo"), lat=d.get("lat"), lon=d.get("lon"),
                      desc=f"Najem instytucjonalny Vantage Rent – bez prowizji. {extra}{d.get('desc') or ''}"))
    left = len(todo) - fetched
    log(f"  Vantage: {len(out)} wolnych lokali w Warszawie (miasta: sprawdzono {tried} stron; lokale: {fetched} stron, "
        f"w kolejce {max(0, left)}; inwestycje w Warszawie: {sorted(p for p, c in cities.items() if c == 'Warszawa')}, "
        f"nieustalone: {sum(1 for p in groups if not isinstance(cities.get(p), str))})")
    return out


SOURCES["vantage"] = vantage


# ---------------------------------------------------------------- Gratka (publiczne API GraphQL, z którego korzysta ich strona)
# Te same zapytania, które wysyła strona gratka.pl w przeglądarce – bez tokenu i logowania. Przy 403 nie obchodzimy blokady.
GRATKA_API = "https://gratka.pl/api-gratka"
GRATKA_HEADERS = {"Content-Type": "application/json", "Accept": "application/json", "Origin": "https://gratka.pl",
                  "Referer": "https://gratka.pl/", "X-MZN-Client": "GRATKA", "X-MZN-Type": "GRATKA",
                  "Accept-Language": "pl-PL,pl;q=0.9",
                  "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
GRATKA_LIST = "https://gratka.pl/nieruchomosci/mieszkania/warszawa/wynajem"
GRATKA_SEARCH_Q = """query q($url: String!) { searchProperties(url: $url) { properties { totalCount nodes {
  idOnFrontend title advertisementText url addedAt area numberOfRooms floorFormatted price { amount }
  location { location street map { center { latitude longitude } } } contact { company { name type } } } } } }"""
GRATKA_DETAIL_Q = """query q($url: String!) { getProperty(url: $url) { floor area description price { amount }
  buildingDetailedInformation { label value } detailedInformation { label value } photos { id } } }"""
_gratka_cache = {}


def gratka_gql(query, variables, tries=3, post=None):
    """Dane z API Gratki albo None (błąd sieci / blokada). post – podmiana wysyłki w testach."""
    body = json.dumps({"query": query, "variables": variables}).encode()
    for i in range(tries):
        try:
            if post:
                d = post(body)
            else:
                req = urllib.request.Request(GRATKA_API, data=body, headers=GRATKA_HEADERS)
                d = json.loads(urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "replace"))
            if d.get("errors") and not d.get("data"):
                print(f"  ! Gratka API: {d['errors'][0].get('message', '')[:120]}")
                return None
            return d.get("data") or {}
        except urllib.error.HTTPError as e:
            print(f"  ! Gratka API: HTTP {e.code}")
            if e.code == 403:   # blokada – nie obchodzimy
                return None
            time.sleep(5 * (i + 1))
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            print(f"  ! Gratka API: {e}")
            time.sleep(5 * (i + 1))
    return None


def gratka_ad(n):
    loc = (n.get("location") or {}).get("location") or []
    if len(loc) < 2 or loc[1] != "Warszawa" or not n.get("url"):
        return None
    center = (((n.get("location") or {}).get("map") or {}).get("center") or {})
    company = (n.get("contact") or {}).get("company") or {}
    title = n.get("advertisementText") or n.get("title")
    return ad(id=f"gratka:{n['idOnFrontend']}", source="gratka", url="https://gratka.pl" + n["url"], title=title,
              price=num((n.get("price") or {}).get("amount")), area=num(n.get("area")),
              rooms=int(num(n.get("numberOfRooms")) or 0) or None, floor=floor_from(n.get("floorFormatted")),
              district=district_from(*(loc[2:] or [""]), loose=True) or (loc[2] if len(loc) > 2 else None) or district_from(title or ""),
              subdistrict=loc[3] if len(loc) > 3 else None, street=(n.get("location") or {}).get("street"),
              private=0 if company.get("type") == "AGENCY" else 1,
              agency=company.get("name") if company.get("type") == "AGENCY" else None,
              created=n.get("addedAt"), lat=center.get("latitude"), lon=center.get("longitude"), desc=title)


def gratka(fetch, max_pages, delay, log=print, gql=None):
    gql = gql or gratka_gql
    out, page, pages = [], 1, 1
    while page <= min(max_pages, pages):
        if getattr(fetch, "expired", False):
            break
        d = gql(GRATKA_SEARCH_Q, {"url": f"{GRATKA_LIST}?sort=newest&page={page}"})
        props = (((d or {}).get("searchProperties") or {}).get("properties")) or {}
        if not props.get("nodes"):
            log(f"  ! Gratka: brak danych na stronie {page}")
            break
        pages = -(-int(props.get("totalCount") or 0) // 35)
        out += [a for a in (gratka_ad(n) for n in props["nodes"]) if a]
        if page % 10 == 0 or page == min(max_pages, pages):
            log(f"  Gratka str. {page}/{pages}: {len(out)} ofert")
        page += 1
        time.sleep(delay)
    return keep(out)


def gratka_property(url, gql=None):
    """Szczegóły oferty z API: dict, False = oferta zdjęta (API zwraca null), None = nie wiadomo (błąd sieci)."""
    path = urllib.parse.urlparse(url).path
    if path in _gratka_cache:
        return _gratka_cache[path]
    d = (gql or gratka_gql)(GRATKA_DETAIL_Q, {"url": path})
    if d is None:
        return None
    p = d.get("getProperty") or False
    _gratka_cache[path] = p
    return p


def gratka_photos(p):
    urls = []
    for x in (p or {}).get("photos") or []:
        try:
            urls.append(base64.b64decode(x["id"] + "==").decode())
        except (ValueError, KeyError, TypeError):
            pass
    return [u for u in urls if u.startswith("https://")]


def gratka_detail(r, gql=None):
    p = gratka_property(r["url"], gql)
    if p is None:
        return None
    if p is False:
        return {"gone": True}
    info = (p.get("detailedInformation") or []) + (p.get("buildingDetailedInformation") or [])
    table = " ".join(f"{x.get('label')}: {x.get('value')}" for x in info if x.get("label"))[:2000]
    desc = strip_html(p.get("description") or "")
    year = re.search(r"Rok budowy:\s*(\d{4})", table)
    admin = re.search(r"Czynsz[^:]*:\s*([\d\s]{2,6})", table) or \
        re.search(r"czynsz\w*\s+(?:administracyjn\w*|do\s+(?:administracji|wspólnoty|spółdzielni))[^\d\n]{0,20}(\d[\d\s]{1,5})\s*zł", desc, re.I)
    adm = num(admin.group(1)) if admin else None
    return {"desc": desc[:5000], "table": table, "lat": r.get("lat"), "lon": r.get("lon"), "district": None,
            "admin": adm if adm and 50 <= adm < 5000 else None, "year": int(year.group(1)) if year else None,
            "floor": p.get("floor")}


SOURCES["gratka"] = gratka


# ---------------------------------------------------------------- nowe źródła (deep research 12.12.2026)
MONTHS_GEN = {"stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6, "lipca": 7, "sierpnia": 8,
              "września": 9, "października": 10, "listopada": 11, "grudnia": 12, "styczniu": 1, "lutym": 2}


def _txt(t):
    return re.sub(r"\s+", " ", strip_html(re.sub(r"<script\b.*?</script>|<style\b.*?</style>", " ", t or "", flags=re.S | re.I)))


# Domplace.pl – portal (właściciele, biura, deweloperzy); dane ofert w __NUXT_DATA__ strony wyników, 24 na stronę
DOMPLACE_LIST = "https://domplace.pl/wyniki/wynajem/mieszkanie/mazowieckie/warszawa/warszawa"


def domplace_listings(root):
    """Lista ofert (dict z title/description/price/areaM2) z rozpakowanego __NUXT_DATA__."""
    def walk(o, depth=0):
        if depth > 14:
            return None
        if isinstance(o, list) and o and isinstance(o[0], dict) and "areaM2" in o[0] and "title" in o[0]:
            return o
        for v in (o.values() if isinstance(o, dict) else o if isinstance(o, list) else []):
            r = walk(v, depth + 1)
            if r:
                return r
        return None
    return walk(root) or []


def domplace_ad(x):
    if not x.get("id") or not x.get("price") or x.get("isHidden") or x.get("isDemo"):
        return None
    loc = [p.strip() for p in (x.get("location") or "").split(",")]
    if not loc or loc[0].lower() != "warszawa":
        return None
    dist = district_from(loc[1] if len(loc) > 1 else "", loose=True) or (loc[1].title() if len(loc) > 1 else None)
    street = re.sub(r"^(?:ul\.|al\.|pl\.|os\.)\s*", "", loc[2]) if len(loc) > 2 else None
    photos = x.get("photos") or x.get("images") or []
    main = next((p for p in photos if isinstance(p, dict) and p.get("isMain")), photos[0] if photos else None)
    extra = []
    if x.get("buildYear"):
        extra.append(f"Rok budowy: {x['buildYear']}.")
    if x.get("hasBalcony") or x.get("hasTerrace"):
        extra.append("Balkon / taras.")
    if x.get("hasGarage") or x.get("garageType"):
        extra.append("Miejsce parkingowe w garażu.")
    if x.get("hasElevator"):
        extra.append("Winda.")
    if x.get("availableFrom"):
        extra.append(f"Dostępne od: {str(x['availableFrom'])[:10]}.")
    slug = norm(x.get("title") or "mieszkanie")[:60]
    agent = x.get("ownerCompanyType") == "agent"
    return ad(id=f"domplace:{x['id']}", source="domplace", url=f"https://domplace.pl/ogloszenie/{slug}-{x['id']}",
              title=x.get("title"), price=num(x.get("price")), area=num(x.get("areaM2")), rooms=x.get("rooms"),
              floor=x.get("floor"), district=dist, street=street, private=0 if agent else 1,
              agency=x.get("ownerCompanyName") if agent else None,
              photo=("https://domplace.pl/api" + main["url"]) if main and str(main.get("url", "")).startswith("/") else None,
              created=x.get("createdAt"), lat=x.get("latitude"), lon=x.get("longitude"),
              desc=" ".join(extra) + " " + strip_html(x.get("description") or ""))


def domplace(fetch, max_pages, delay, log=print):
    out, seen = [], set()
    for page in range(1, max_pages + 1):
        if getattr(fetch, "expired", False):
            break
        t = fetch(DOMPLACE_LIST + (f"?strona={page}" if page > 1 else ""))
        if not t:
            break
        got = [a for a in (domplace_ad(x) for x in domplace_listings(nuxt(t))) if a and a["id"] not in seen]
        seen.update(a["id"] for a in got)
        out += got
        total = re.search(r'"numberOfItems":(\d+)', t)
        if not got or (total and page * 24 >= int(total.group(1))):
            break
        time.sleep(delay)
    log(f"  Domplace: {len(out)} ofert")
    return keep(out)


SOURCES["domplace"] = domplace


# Mapawynajmu.pl (Warsaw Digital) – mapa ofert z całej Polski na stronie głównej; Warszawa: szczegóły z każdej strony oferty
MAPAWYNAJMU = "https://mapawynajmu.pl"


def mapawynajmu_parse(url, t):
    x = _txt(t)
    m = re.search(r"Mieszkanie na wynajem Warszawa\s*-\s*([^\d]{3,40}?)\s+\d.*?([\d.,]+) m 2 (\d[\d ]{2,6}?) (?:\d\d )?zł /MC", x)
    if not m:
        return None
    dist_txt, area, price = m.groups()
    rooms = re.search(r"(\d+) pok(?:ój|oje|oi)", x)
    floor = re.search(r"(\d+|parter) piętro|Parter", x)
    avail = re.search(r'\\"availabilityDate\\":\\"(\d{4}-\d\d-\d\d)', t)
    lat = re.search(r'\\"latitude\\":(5[12]\.\d+)', t)
    lon = re.search(r'\\"longitude\\":(2[01]\.\d+)', t)
    i = x.find("Zalety")
    j = x.find("Dla wynajmujących", i if i > 0 else 0)
    desc = x[i:j] if i > 0 else x[m.end():m.end() + 3000]
    adm = re.search(r"(\d[\d ]{1,5})\s*zł\s*(?:\+\s*)?(?:czynsz|opłat\w*)\s*(?:administracyjn|do\s+(?:spółdzielni|wspólnoty|administracji))", desc, re.I) \
        or re.search(r"czynsz\w*\s+administracyjn\w*\D{0,15}(\d[\d ]{1,5})\s*zł", desc, re.I)
    photos = list(dict.fromkeys(re.findall(r"https://warsawlease\.s3[^\"' )\\]+?\.(?:png|jpe?g|webp)", t)))
    a = num(adm.group(1)) if adm else None
    return {"district": district_from(dist_txt, loose=True) or dist_txt.strip(), "area": num(area.replace(",", ".")), "price": num(price),
            "rooms": int(rooms.group(1)) if rooms else None, "floor": floor_from(floor.group(0)) if floor else None,
            "free_from": avail.group(1) if avail else None, "lat": float(lat.group(1)) if lat else None,
            "lon": float(lon.group(1)) if lon else None, "desc": desc[:4000], "admin": a if a and 50 <= a < 3000 else None,
            "photo": photos[0] if photos else None}


def mapawynajmu(fetch, max_pages, delay, log=print):
    """max_pages = limit stron ofert pobieranych w jednym uruchomieniu."""
    t = fetch(MAPAWYNAJMU) or ""
    links = list(dict.fromkeys(re.findall(r'href="(/(\d+)-mieszkanie-na-wynajem-warszawa[^"]*)"', t)))
    out = []
    for path, id_ in links[: max(1, max_pages)]:
        if getattr(fetch, "expired", False):
            break
        u = MAPAWYNAJMU + path
        d = mapawynajmu_parse(u, fetch(u) or "")
        time.sleep(delay)
        if not d or not d["price"]:
            continue
        out.append(ad(id=f"mapawynajmu:{id_}", source="mapawynajmu", url=u,
                      title=f"Mieszkanie {d['area']} m² · {d['district']}" + (f" · {d['rooms']} pok." if d["rooms"] else ""),
                      price=d["price"], admin=d["admin"], area=d["area"], rooms=d["rooms"], floor=d["floor"],
                      district=d["district"], private=1, photo=d["photo"], lat=d["lat"], lon=d["lon"],
                      desc=(f"Dostępne od: {d['free_from']}. " if d["free_from"] else "") + d["desc"]))
    log(f"  Mapawynajmu: {len(out)} ofert z Warszawy (linków {len(links)})")
    return keep(out)


SOURCES["mapawynajmu"] = mapawynajmu


# Lett (NREP, zarządca Hamilton May) – mieszkania na abonament: cena z mediami, czynszem i internetem; fitness w budynku
LETT = "https://www.lett.pl"


def lett_parse(url, t):
    x = _txt(t)
    price = re.search(r"\b(\d{1,2} \d{3}|\d{3,5}) PLN / mies\.", x)
    area = re.search(r"Metraż ([\d.,]+) m²", x)
    if not price or not area:
        return None
    rooms = re.search(r"Pokoje (\d+) pok", x)
    studio = re.search(r"Pokoje Studio", x)
    floor = re.search(r"Piętro (\d+|parter)", x, re.I)
    av = re.search(r"Dostępne od (zaraz|(\w+) (\d{4}))", x)
    free = None
    if av:
        if av.group(1) == "zaraz":
            free = time.strftime("%Y-%m-%d")
        elif av.group(2) and av.group(2).lower() in MONTHS_GEN:
            free = f"{av.group(3)}-{MONTHS_GEN[av.group(2).lower()]:02d}-01"
    later = re.search(r"potem (\d{1,2} \d{3}|\d{3,5}) PLN", x)
    i = x.find("O lokalu")
    desc = x[i:i + 3500] if i >= 0 else ""
    photos = list(dict.fromkeys(re.findall(r"https://hamiltonmay\.s3\.amazonaws\.com/[^\"' )\\]+?\.(?:jpe?g|webp|png)", t)))
    head = re.search(r"<title>([^<|–]+)", t)
    amen = x[x.find("Udogodnienia budynku"):x.find("Udogodnienia budynku") + 300] if "Udogodnienia budynku" in x else ""
    slug = url.rstrip("/").split("/")[-1]
    return {"price": num((later or price).group(1)), "price_now": num(price.group(1)), "area": num(area.group(1).replace(",", ".")),
            "rooms": 1 if studio else int(rooms.group(1)) if rooms else None, "floor": floor_from(floor.group(1)) if floor else None,
            "free_from": free, "desc": desc, "photo": photos[0] if photos else None,
            "title": (head.group(1).strip() if head else slug.replace("-", " ")),
            "district": district_from(slug.replace("-", " "), desc, loose=True), "fitness": "Fitness" in amen}


def lett(fetch, max_pages, delay, log=print):
    t = fetch(LETT + "/apartamenty-na-abonament") or ""
    links = sorted(set(re.findall(r'href="(/apartamenty-na-abonament/[^"?#]+)"', t)))
    out = []
    for path in links[: max(1, max_pages) * 20]:
        if getattr(fetch, "expired", False):
            break
        u = LETT + path
        d = lett_parse(u, fetch(u) or "")
        time.sleep(delay)
        if not d:
            continue
        promo = f"Promocja: {d['price_now']} zł przy podpisaniu do końca roku, potem {d['price']} zł. " if d["price_now"] != d["price"] else ""
        out.append(ad(id=f"lett:{path.rsplit('-', 1)[-1]}", source="lett", url=u, title=f"Lett · {d['title']}",
                      price=d["price"], admin=0, area=d["area"], rooms=d["rooms"], floor=d["floor"], district=d["district"],
                      private=1, agency="Lett (najem instytucjonalny)", furnished=1, photo=d["photo"],
                      desc=(f"Dostępne od: {d['free_from']}. " if d["free_from"] else "") + "Najem instytucjonalny na abonament – bez prowizji; "
                           "media, czynsz administracyjny i internet wliczone w cenę. " + ("Fitness w budynku dla mieszkańców. " if d["fitness"] else "") + promo + d["desc"]))
    log(f"  Lett: {len(out)} lokali (linków {len(links)})")
    return out


SOURCES["lett"] = lett


def new_detail(fetch, r):
    """Szczegóły z Lett / Mapawynajmu – ten sam parser co lista (strona oferty = źródło danych)."""
    t = fetch(r["url"])
    if t is None:
        return None
    d = (lett_parse if r["source"] == "lett" else mapawynajmu_parse)(r["url"], t)
    if not d:
        return {"gone": True} if t == "" or "404" in t[:3000] or is_gone(t) else None
    return {"desc": d["desc"][:5000], "table": "", "lat": d.get("lat") or r.get("lat"), "lon": d.get("lon") or r.get("lon"),
            "district": None, "admin": d.get("admin"), "year": None, "floor": d.get("floor")}
