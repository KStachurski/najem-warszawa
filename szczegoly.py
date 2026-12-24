"""Szczegóły ofert (rok budowy, garaż, klima, balkon…), Żabki i siłownie z OpenStreetMap, ranking dopasowania."""
import html, json, math, re, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).parent
POI_FILE = ROOT / "data" / "poi_cache.json"
WARSAW_BBOX = (52.09, 20.85, 52.37, 21.28)

SCHEMA = """
CREATE TABLE IF NOT EXISTS details(
  id TEXT PRIMARY KEY, fetched TEXT, year INT, balcony INT, garage INT, garage_paid INT, ac INT,
  furnished INT, lift INT, floor INT, lat REAL, lon REAL, exact INT, desc TEXT);
"""
V = 5  # wersja schematu szczegółów – starsze wpisy są doczytywane ponownie
EXTRA_COLS = {"dishwasher": "INT", "washer": "INT", "free_from": "TEXT", "shower": "INT", "bath": "INT",
              "wallunit": "INT", "bright": "INT", "dark": "INT", "modern": "INT", "deposit": "REAL", "storage": "INT", "admin": "REAL", "building_type": "TEXT", "floors_total": "INT", "closed": "INT", "v": "INT", "district": "TEXT", "year_from": "TEXT"}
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


def _date_or_none(y, mo, d):
    import calendar
    try:
        return datetime(y, mo, min(max(d, 1), calendar.monthrange(y, mo)[1])).date().isoformat()
    except ValueError:
        return None


def text_free_from(text):
    t = text.lower()
    today = datetime.now().date()
    # najpierw konkretna data (pierwszeństwo przed „klucze od ręki po podpisaniu umowy”)
    m = re.search(r"(?:dostępn\w*|dostepn\w*|wolne|wprowadz\w*|najem|od)\s+(?:od\s+)?(?:dnia\s+)?(\d{1,2})[./](\d{1,2})(?:[./](20\d\d))?\b", t)
    if m and 1 <= int(m.group(2)) <= 12:
        y = int(m.group(3)) if m.group(3) else (today.year if int(m.group(2)) >= today.month or today.month - int(m.group(2)) <= 3 else today.year + 1)
        r = _date_or_none(y, int(m.group(2)), int(m.group(1)))
        if r:
            return r
    m = re.search(r"od\s+(20\d\d)-(\d{2})-(\d{2})", t)
    if m:
        return _date_or_none(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    # tylko pełne formy miesięcy („od marketu”, „od majowych” to nie daty)
    m = re.search(r"(?:dostępn\w*|dostepn\w*|wolne|wprowadz\w*|najem|od)\s+(?:od\s+)?(\d{1,2})?(?:-?go)?\s*\.?\s*"
                  r"(stycz(?:nia|eń|en)|lut(?:ego|y)|mar(?:ca|zec)|kwie(?:tnia|cień|cien)|maj(?:a)?|czerw(?:ca|iec)|lip(?:ca|iec)|"
                  r"sierp(?:nia|ień|ien)|wrze(?:śnia|snia|sień|sien)|paźdz(?:iernika|iernik)|pazdz(?:iernika|iernik)|"
                  r"listop(?:ada|ad)|grud(?:nia|zień|zien))\b(?:\s+(20\d\d))?", t)
    if m:
        mon = next(v for k, v in MONTHS.items() if m.group(2).startswith(k))
        day = int(m.group(1)) if m.group(1) else 1
        # „od listopada” napisane w listopadzie i czytane w grudniu = już dostępne (ten rok), nie listopad przyszłego roku
        year = int(m.group(3)) if m.group(3) else (today.year if mon >= today.month or (today.month - mon) <= 3 else today.year + 1)
        return _date_or_none(year, mon, day)
    if re.search(r"od\s+(zaraz|teraz|dziś|dzis|już|juz|ręki|reki)|dostępne\s+od\s+zaraz", t):
        return today.isoformat()
    return None


def fix_free_from(ff, today=None):
    """Poprawka zapisanych dat z błędnym przeskokiem roku: „od listopada” odczytane w grudniu jako listopad przyszłego roku."""
    if not ff:
        return ff
    today = today or datetime.now().date()
    try:
        d = datetime.strptime(ff[:10], "%Y-%m-%d").date()
    except ValueError:
        return ff
    if d.year == today.year + 1 and 0 < today.month - d.month <= 3:
        return d.replace(year=today.year).isoformat()
    return ff


def text_extras(text):
    d = {k: flag(k, text) for k in TEXT}
    d["free_from"] = text_free_from(text)
    # „Kaucja: 5000,00 zł”, „kaucja 3500,- zł”, „Kaucja w kwocie 3000 zł”, „Kaucja 2 x czynsz, tj. 7000 zł”
    m = re.search(r"kaucj\w*[^\n]{0,45}?(?<![\d])(\d{1,2}[ .\xa0]?\d{3})(?:[.,]\d{2}|,-)?\s*(?:zł|pln|złotych)", text, re.I)
    d["deposit"] = float(re.sub(r"[\s.\xa0]", "", m.group(1))) if m else None
    return d

# przeczenie przed cechą: „brak balkonu”, „bez windy”, „nie posiada balkonu”, „nie jest klimatyzowane”;
# słowa pomiędzy nie mogą być spójnikami ani innymi „bez …” („bez prowizji z balkonem” = balkon JEST)
NEG = (r"(?:brak|bez|nie\s+ma|nie\s+posiada|nie\s+jest|nie\s+został\w*)\s+"
       r"(?:(?!(?:prowizj\w*|zwierz\w*|pośredni\w*|posredni\w*|opłat\w*|kaucj\w*|z|ze|i|oraz|a|lub|ale)\b)\w+\s+){0,2}")
# przeczenie po etykiecie (tabele portali): „Winda: nie”, „Balkon: brak”, „Miejsce parkingowe – brak”
POST_NEG = r"\w*(?:\s+\w+)?\s*(?:[:\-–]\s*(?:nie|brak)\b|\s+brak\b)"
# cechy, które wyglądają na obecne, a nie są
NOT_PRESENT = {
    "ac": r"(?:przygotowan\w*|instalacj\w*|możliwoś\w*\s+montaż\w*|mozliwos\w*\s+montaz\w*)\s+(?:\w+\s+){0,2}(?:pod\s+)?klimatyzac",
    "furnished": r"nieumeblowan|bez\s+mebli|pust\w+\s+mieszkan",
    "garage": r"(?:bezpłatn\w*|darmow\w*|ogólnodostępn\w*)\s+(?:\w+\s+){0,2}(?:miejsc\w*|parking\w*)\s+(?:\w+\s+){0,2}ulic|parkowanie\s+na\s+ulicy",
}
FEATS = {
    "balcony": r"balkon|taras|loggi|logia|logii",
    "garage": r"garaż|garaz|miejsc\w*\s+(?:postojow|parkingow|w\s+garaż|w\s+hali)|hal\w*\s+garażow|parking\w*\s+podziemn",
    "ac": r"klimatyzac|klimatyzowan|\bklima\b",
    "furnished": r"(?<!nie)umeblowan|w\s+pełni\s+wyposażon|w\s+pelni\s+wyposazon",
    "lift": r"\bwind[aąy]\b",
}
PAID = re.compile(r"(?:opcjonaln\w*|\bopcj[aię]\b|dodatkow\w*\s+najm\w*|możliwoś\w*\s+(?:wynajęcia|wynajmu|dokupienia|wykupienia)|dodatkowo\s+płatn|płatn\w*\s+(?:dodatkowo|osobno|oddzielnie)|osobno\s+płatn|za\s+dopłatą|dopłat|(?:za|\()\s*dodatkow\w*\s+opłat|"
                  r"\+\s*\d{2,3}\s*(?:zł|pln)|za\s+\d{2,3}\s*(?:zł|pln)|koszt\w*\s+\d{2,3}\s*(?:zł|pln))", re.I)
# kwota za garaż / miejsce postojowe przy jego wzmiance: „miejsce postojowe płatne dodatkowo 300 PLN”, „garaż +250 zł/mies.”
GARAGE_AMOUNT = re.compile(r"(?<!\d)(?<!\d\s)(?<!\d\xa0)(?<!\d[.,])(\d{2,3})(?:[,.]\d{2})?\s*(?:zł|zl|pln|złotych)\b", re.I)
# stary, luźny wzorzec – łapał też daty („dostępne od 1 grudnia 2026 r.”, „remont w 2025 r.”); zostaje tylko do
# rozpoznania i wyczyszczenia lat zapisanych nim w bazie (patrz clean_year)
LOOSE_YEAR = re.compile(r"(?:rok\w*\s+budowy|wybudowan\w*|oddan\w*|z\s+(?:roku\s+)?|budyn\w*\s+z|w\s+)\s*(20[0-2]\d)|(20[0-2]\d)\s*(?:r\.|rok|roku)", re.I)
YEAR = LOOSE_YEAR  # zgodność wstecz
# rok budowy tylko w kontekście budynku: „rok budowy: 2015”, „budynek/blok/apartamentowiec/osiedle … z 2019 r.”,
# „wybudowany / wzniesiony / oddany (do użytku) w 2020”
BUILD_YEAR = re.compile(
    r"(?:rok\w*\s+budowy\s*:?|wybudowan\w*|wzniesion\w*|oddan\w*(?:\s+do\s+użytk\w*)?|"
    r"(?:budyn\w*|blok\w*|apartamentow\w*|kamienic\w*|osiedl\w*|inwestycj\w*)(?:\s+[\w\-ąćęłńóśźżĄĆĘŁŃÓŚŹŻ]+){0,3}?\s+z)"
    r"\s+(?:w\s+)?(?:roku\s+)?((?:18|19|20)\d\d)(?!\d)", re.I)
NOT_BUILD = re.compile(r"dostępn|woln[eya]|od\s+\d|remont|odśwież|odnowi", re.I)
# epoka budynku z opisu, gdy brak roku
OLD_ERA = [(re.compile(r"wielk\w*\s+płyt|\bprl\b|z\s+lat\s+(?:[5-8]0|pięćdziesiąt|sześćdziesiąt|siedemdziesiąt|osiemdziesiąt)|"
                       r"lat(?:ach)?\s+[5-8]0\.?(?:\s*-?\s*tych|-tych|\s+xx)", re.I), 1975, "opis: blok z PRL"),
           (re.compile(r"przedwojenn|w\s+(?:odnowionej\s+|zabytkowej\s+|przedwojennej\s+|klimatycznej\s+)?kamienicy|"
                       r"kamienica\s+z\s+(?:początku|lat|xix|xx)", re.I), 1930, "opis: kamienica"),
           (re.compile(r"z\s+lat\s+90|lat(?:ach)?\s+90\.?(?:\s*-?\s*tych|-tych)", re.I), 1995, "opis: lata 90.")]
# o TYM budynku (liczba pojedyncza): „w wielu nowych inwestycjach” to porównanie, nie dowód
NEW_ERA = re.compile(r"pierwsz\w+\s+najem|now(?:e|ym)\s+osiedl|now(?:a|ej|ą)\s+inwestycj|now(?:y|ym|ego)\s+(?:budyn\w*|blok\w*|apartamentow\w*)|"
                     r"nowo\s+wybudowan|świeżo\s+oddan", re.I)
NOT_NEW = re.compile(r"(?:niż|w\s+wielu|jak\s+w|od|w\s+przeciwieństwie\s+do)\s+(?:\w+\s+){0,2}$", re.I)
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
    np_ = NOT_PRESENT.get(key)
    if key == "furnished" and re.search(np_, text, re.I):
        return 0
    if re.search(NEG + "(?:" + pat + ")", text, re.I) or re.search("(?:" + pat + ")" + POST_NEG, text, re.I):
        return 0
    if np_:   # „przygotowanie pod klimatyzację”, „bezpłatne miejsca na ulicy” – nie liczymy jako cechy
        text = re.sub(np_, " ", text, flags=re.I)
    return 1 if re.search(pat, text, re.I) else None


# --- media ponad najem i czynsz -------------------------------------------------------------------
_MEDIA_KW = (r"(?:rycza[łl]t\w*(?:\s+(?:za|na))?\s+(?:media|prąd|energi\w+(?:\s+elektryczn\w+)?)|media\s*(?:\(?rycza[łl]t\w*\)?)"
             r"|zaliczk\w*\s+(?:na\s+poczet\s+(?:zużycia\s+)?|na\s+|za\s+)?(?:media|prąd\w*|energi\w+(?:\s+elektryczn\w+)?)"
             r"|(?:opłat\w*\s+za\s+)?media)")
MEDIA_AMOUNT = re.compile(r"(?<!\w)(" + _MEDIA_KW + r")(?:\s*\([^)\d]{0,90}\))?\s*(?:w\s+wysokości|wynos\w+)?\s*[:\-–=]?\s*(?:ok\.?\s*|około\s*)?"
                          r"(\d{1,2}[ \xa0.]\d{3}|\d{2,4})(?:,\d{2})?\s*(?:zł|pln)(?!\s*(?:/|co|za|na)\s*(?:2|dwa)\s*mies)", re.I)
MEDIA_FLAT = re.compile(r"rycza[łl]t|stał[aąey]\w*\s+(?:miesięczn\w+\s+)?(?:opłat|kwot|staw)", re.I)
MEDIA_METERED = re.compile(r"rozlicz|licznik|zużyci|zaliczk", re.I)
_ZL = re.compile(r"(\d{1,2}[ \xa0.]\d{3}|\d{3,4})(?:,\d{2})?\s*(?:zł|pln)", re.I)


def media_extra(text, price, admin):
    """Media ponad najem i czynsz podane w opisie: (kwota zł/mies., czy_ryczałt) albo (0, False).
    Ryczałt (stała opłata) wchodzi do pełnej ceny. Zaliczka rozliczana wg zużycia to tylko dopisek.
    Kwota już zawarta w czynszu z ogłoszenia (np. 800 + 100 = 900) nie liczy się drugi raz."""
    t = text or ""
    num_ = lambda x: int(re.sub(r"\D", "", x))
    amounts = {num_(x) for x in _ZL.findall(t)}
    for m in MEDIA_AMOUNT.finditer(t):
        v = num_(m.group(2))
        if not 50 <= v <= 1500:
            continue
        adm = round(admin or 0)
        if adm and (abs(adm - v) <= 5 or any(abs(a + v - adm) <= 5 for a in amounts)):
            return 0, False
        near = t[max(0, m.start() - 120): m.end() + 220]
        kw = m.group(1)
        flat = bool(re.search(r"rycza[łl]t", kw, re.I)) or (not MEDIA_METERED.search(kw) and bool(MEDIA_FLAT.search(near)))
        return v, flat
    return 0, False


def garage_price(text):
    """Miesięczna dopłata za garaż/miejsce podana w opisie (zł) albo None."""
    for m in re.finditer(FEATS["garage"], text or "", re.I):
        win = re.split(r"[.!?;]\s|\n", text[m.end(): m.end() + 90])[0]   # tylko to samo zdanie
        before = re.split(r"[.!?;]\s|\n", text[max(0, m.start() - 40): m.start()])[-1]
        for part, near_end in ((win, False), (before, True)):
            hits = list(GARAGE_AMOUNT.finditer(part))
            for a in (reversed(hits) if near_end else hits):   # przed słowem „garaż”: najbliższa kwota, nie pierwsza
                # „200 zł kaucji” to kaucja, ale „200 zł Kaucja: 3600 zł” to już następna pozycja listy
                if 50 <= int(a.group(1)) <= 800 and not re.search(r"kaucj|jednoraz|sprzeda|kupi", re.split(r"[,;]", part[:a.start()])[-1][-15:], re.I) \
                        and not re.search(r"kaucj[ięą]|jednoraz|sprzeda|kupi", part[a.end():a.end() + 12], re.I):
                    return int(a.group(1))
    return None


MONTHLY = re.compile(r"\d{2,3}(?:[,.]\d{2})?\s*(?:zł|pln|złotych)\s*(?:/\s*(?:mc|mies|m-c)|miesięcz|mies\.|za\s+miesiąc)", re.I)
# „w cenie 250 zł” to dopłata, „w cenie najmu” – wliczone
IN_PRICE = r"w\s+cenie(?!\s*:?\s*(?:ok\.?\s*|około\s*)?\d{2,3}(?:[,.]\d{2})?\s*(?:zł|zl|pln))"
INCLUDED = re.compile(IN_PRICE + r"|wliczon|w\s+czynsz|gratis|bez\s+dopłat|bezpłatn", re.I)


def garage_paid(text):
    # kwota miesięczna przy garażu („Garaż: 250 zł (opcja do ustalenia)”) = płatny osobno, chyba że wprost „w cenie”
    if garage_price(text) and not re.search(r"(?:" + FEATS["garage"] + r")[^.\n]{0,40}(?:" + IN_PRICE + r"|wliczon|gratis|bezpłatn)", text, re.I):
        return 1
    for m in re.finditer(FEATS["garage"], text, re.I):
        before = re.split(r"[.!?;]\s|\n", text[max(0, m.start() - 60): m.start()])[-1]
        after0 = re.split(r"[.!?;]\s|\n", text[m.start(): m.end() + 90])[0]
        if INCLUDED.search(after0[:60]):
            continue
        if PAID.search(before + after0):
            return 1
        after = re.split(r"[.!?;]\s|\n", text[m.end(): m.end() + 90])[0]   # „miejsce w garażu 200 zł miesięcznie”
        mm = MONTHLY.search(after)
        if mm and not INCLUDED.search(after[:mm.start()]):
            return 1
    return 0


def text_year(text):
    """Rok budowy z opisu – tylko gdy liczba stoi przy słowach o budynku (nie daty dostępności ani remontu)."""
    ys = []
    for m in BUILD_YEAR.finditer(text or ""):
        y = int(m.group(1))
        if NOT_BUILD.search(m.group(0)) or not 1850 <= y <= datetime.now().year + 3:
            continue
        ys.append(y)
    return max(set(ys), key=ys.count) if ys else None


def clean_year(year, text):
    """Rok zapisany w bazie starym, luźnym wzorcem z daty w opisie (np. „dostępne od 1.12.2026 r.”) – popraw.
    Rok, którego w opisie nie ma (pole „Rok budowy” portalu), zostawiamy."""
    strict = text_year(text)
    if year and year >= 2000:
        loose = {int(a or b) for a, b in LOOSE_YEAR.findall(text or "")}
        if year in loose and year != strict:
            return strict
    return year or strict


def era_from_text(text):
    """(przybliżony rok, opis) z epoki budynku w opisie albo None; „nowy” = (None, 'nowe')."""
    for pat, y, why in OLD_ERA:
        if pat.search(text or ""):
            return y, why
    for m in NEW_ERA.finditer(text or ""):
        if not NOT_NEW.search(text[max(0, m.start() - 30):m.start()]):
            return None, "nowe"
    return None


# ---------------------------------------------------------------- doczytywanie
def clean_text(t):
    """Encje HTML i twarde spacje w opisie („w cenie&nbsp;200 PLN”) -> zwykły tekst; inaczej wzorce kwot ich nie widzą."""
    return html.unescape(html.unescape(t)).replace("\xa0", " ") if t else t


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
    desc = clean_text(desc)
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
    bt = (tg.get("Building_type") or [None])[0]
    ex["building_type"] = {"apartment": "apartamentowiec", "block": "blok", "tenement": "kamienica", "house": "dom",
                           "loft": "loft", "infill": "plomba"}.get(bt, bt)
    ex["floors_total"] = int(tg["Building_floors_num"]) if str(tg.get("Building_floors_num", "")).isdigit() else None
    sec = set(tg.get("Security_types") or [])
    ex["closed"] = 1 if "closed_area" in sec or re.search(CLOSED, text, re.I) else 0
    return {
        **ex,
        "year": year,
        "year_from": "pole" if str(tg.get("Build_year", "")).isdigit() else ("opis" if year else None),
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
        "building_type": building_from_text(text), "floors_total": floors_from_text(text),
        "closed": 1 if re.search(CLOSED, text, re.I) else 0,
        "year": text_year(text),
        "year_from": "opis" if text_year(text) else None,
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


CLOSED = r"zamknięt\w*\s+osiedl|osiedl\w*\s+zamknięt|ogrodzon\w*\s+osiedl|ochron\w*\s+24|recepcj|concierge|portier"


def building_from_text(text):
    t = text.lower()
    m = re.search(r"typ budynku\s*:?\s*(apartamentowiec|blok|kamienica|dom|loft|plomba)", t)
    if m:
        return m.group(1)
    if re.search(r"apartamentow", t):
        return "apartamentowiec"
    if re.search(r"kamienic", t):
        return "kamienica"
    return None


def floors_from_text(text):
    m = re.search(r"Liczba pięter\w*\s*(?:w budynku)?\s*:?\s*(\d+)", text) or re.search(r"piętro\s*\d+\s*(?:/|z)\s*(\d+)", text, re.I)
    return int(m.group(1)) if m else None


def generic_detail(fetch, r):
    """Szczegóły z Morizon / nieruchomosci-online / Domiporta / Adresowo / LifeSpot."""
    import zrodla
    z = zrodla.detail(fetch, r)
    if not z:
        return None
    if z.get("gone"):
        return z
    text = f"{r['title']} {z['desc']} {z['table']}"
    ex = text_extras(text)
    return {
        **ex,
        "year": z["year"] or text_year(text),
        "year_from": "pole" if z["year"] else ("opis" if text_year(text) else None),
        "balcony": text_flag("balcony", text), "garage": text_flag("garage", text), "garage_paid": garage_paid(text),
        "ac": text_flag("ac", text), "furnished": text_flag("furnished", text), "lift": text_flag("lift", text),
        "floor": z["floor"] if z["floor"] is not None else r["floor"],
        "lat": z["lat"], "lon": z["lon"], "exact": 1 if z["lat"] else 0,
        "admin": z["admin"], "desc": z["desc"][:5000],
        "district": z.get("district") or ("" if r["source"] == "nieruchomosci-online" else None),
        "building_type": building_from_text(text), "floors_total": floors_from_text(text),
        "closed": 1 if re.search(CLOSED, text, re.I) else 0,
    }


def ensure_alive(c):
    c.execute("CREATE TABLE IF NOT EXISTS alive(id TEXT PRIMARY KEY, checked TEXT, gone INT)")


def mark_gone(c, id_, gone=1):
    ensure_alive(c)
    c.execute("INSERT OR REPLACE INTO alive VALUES(?,?,?)", (id_, datetime.now(timezone.utc).isoformat(timespec="seconds"), gone))
    if gone:
        c.execute("UPDATE listings SET active=0 WHERE id=?", (id_,))


def gone_ids(c, days=30):
    """Oferty potwierdzone jako zdjęte (ostatnie 30 dni) – lista z portalu potrafi je jeszcze pokazywać."""
    ensure_alive(c)
    old = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return {row[0] for row in c.execute("SELECT id FROM alive WHERE gone=1 AND checked>=?", (old,))}


def enrich(c, candidates, fetch, delay, max_age_days=7):
    ensure(c)
    old = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
    # nieruchomosci-online bez zapisanej dzielnicy (NULL = sprzed 30.11) => doczytaj raz ponownie; "" = strona jej nie podaje
    have = {row[0] for row in c.execute("SELECT id FROM details WHERE fetched >= ? AND v >= ? "
                                         "AND NOT (id LIKE 'nol:%' AND district IS NULL)", (old, V))}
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
        if d.get("gone"):  # ogłoszenie zdjęte – nie pokazuj go więcej
            mark_gone(c, r["id"])
            continue
        d["v"] = V
        cols = ["year", "balcony", "garage", "garage_paid", "ac", "furnished", "lift", "floor", "lat", "lon", "exact", "desc"] + list(EXTRA_COLS)
        c.execute(f"INSERT OR REPLACE INTO details(id, fetched, {','.join(cols)}) VALUES(?,?,{','.join('?' * len(cols))})",
                  [r["id"], datetime.now(timezone.utc).isoformat(timespec="seconds")] + [d.get(k) for k in cols])
        if i % 25 == 0:
            c.commit()
    c.commit()


# ---------------------------------------------------------------- Żabki i siłownie (OpenStreetMap)
# Sieci siłowni przyjmujące kartę Multisport (do potwierdzenia w wyszukiwarce Multisport – lista nie pochodzi
# z oficjalnego źródła; ich strona blokuje automatyczne pobieranie). Nadpisanie: config.json → criteria.multisport_chains.
MULTISPORT_CHAINS = ["Zdrofit", "Calypso", "Fitness Academy", "CityFit", "Total Fitness"]


def multisport_re(chains=None):
    chains = chains or MULTISPORT_CHAINS
    return re.compile("|".join(re.escape(x).replace(r"\ ", r"\s*") for x in chains), re.I)


def ms_gyms(pois, chains=None):
    """Siłownie z sieci przyjmujących Multisport (liczone raz na słownik POI)."""
    if "_ms" not in pois:
        rx = multisport_re(chains)
        pois["_ms"] = [g for g in pois.get("gym", []) if len(g) > 2 and rx.search(g[2] or "")]
    return pois["_ms"]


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
            nm, br = tg.get("name") or "", tg.get("brand") or ""
            if br and br.lower() not in nm.lower():   # marka sieci (np. Zdrofit) bywa tylko w tagu brand
                nm = f"{br} {nm}".strip()
            gym.append([lat, lon, nm or "siłownia"])
        elif tg.get("shop") in ("supermarket", "hypermarket") and "żabka" not in (tg.get("brand") or "").lower():
            shop.append([lat, lon, tg.get("brand") or tg.get("name") or "sklep"])
        else:
            zabka.append([lat, lon])
    p = {"ts": datetime.now().isoformat(timespec="seconds"), "zabka": zabka, "gym": gym, "shop": shop}
    POI_FILE.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
    print(f"  OpenStreetMap: {len(zabka)} Żabek, {len(gym)} siłowni, {len(shop)} supermarketów")
    return p


NOISE_FILE = ROOT / "data" / "noise_cache.json"


def load_noise(max_age_days=30):
    """Odcinki dużych ulic, torów i tramwajów w Warszawie (OpenStreetMap), siatka do szybkiego szukania."""
    if NOISE_FILE.exists():
        p = json.loads(NOISE_FILE.read_text(encoding="utf-8"))
        if datetime.fromisoformat(p["ts"]) > datetime.now() - timedelta(days=max_age_days):
            return p["grid"]
    s, w, n, e = WARSAW_BBOX
    q = (f'[out:json][timeout:180];(way["highway"~"^(motorway|trunk|primary)$"]({s},{w},{n},{e});'
         f'way["railway"~"^(rail|tram)$"]["service"!~"."]({s},{w},{n},{e}););out geom;')
    els = None
    for endpoint in ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
                     "https://maps.mail.ru/osm/tools/overpass/api/interpreter"):
        try:
            req = urllib.request.Request(endpoint, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "warsaw-rent-tracker/1.0"})
            els = json.loads(urllib.request.urlopen(req, timeout=240).read())["elements"]
            break
        except Exception as ex:
            print("  ! OpenStreetMap (hałas):", endpoint, ex)
    if els is None:
        return json.loads(NOISE_FILE.read_text(encoding="utf-8"))["grid"] if NOISE_FILE.exists() else {}
    grid = {}
    for el in els:
        g = el.get("geometry") or []
        for a, b in zip(g, g[1:]):
            seg = [round(a["lat"], 6), round(a["lon"], 6), round(b["lat"], 6), round(b["lon"], 6)]
            for key in {f"{int(a['lat'] * 200)}:{int(a['lon'] * 120)}", f"{int(b['lat'] * 200)}:{int(b['lon'] * 120)}"}:
                grid.setdefault(key, []).append(seg)
    NOISE_FILE.write_text(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"), "grid": grid}), encoding="utf-8")
    print(f"  OpenStreetMap: {len(els)} ulic/torów do oceny hałasu")
    return grid


def noise_dist(lat, lon, grid):
    """Odległość (m) do najbliższej dużej ulicy / torów; komórki siatki ok. 550 m."""
    gy, gx = int(lat * 200), int(lon * 120)
    best = None
    k = math.cos(math.radians(lat))
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            for a_lat, a_lon, b_lat, b_lon in grid.get(f"{gy + dy}:{gx + dx}", []):
                # rzut punktu na odcinek w układzie lokalnym (metry)
                ax, ay = (a_lon - lon) * 111320 * k, (a_lat - lat) * 110540
                bx, by = (b_lon - lon) * 111320 * k, (b_lat - lat) * 110540
                dx_, dy_ = bx - ax, by - ay
                L = dx_ * dx_ + dy_ * dy_
                t = 0 if L == 0 else max(0, min(1, -(ax * dx_ + ay * dy_) / L))
                d = math.hypot(ax + t * dx_, ay + t * dy_)
                best = d if best is None or d < best else best
    return round(best) if best is not None else None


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


# ---------------------------------------------------------------- rok budowy: czyszczenie i uzupełnianie
SAME_BUILDING_M = 30


def resolve_years(uniq, details, titles=None):
    """Poprawia rok w szczegółach (luźny wzorzec łapał daty) i uzupełnia brakujący: z kopii ogłoszenia na innym
    portalu, z innych ogłoszeń w tym samym budynku (±30 m, dokładne pinezki), z epoki w opisie. Zapisuje year_src."""
    titles = titles or {}
    for i, d in details.items():
        text = f"{titles.get(i, '')} {d.get('desc') or ''}"
        # „pole” = rok z formularza portalu (pewny); starsze wpisy (bez year_from) – czyścimy z dat w opisie
        y = d.get("year") if d.get("year_from") == "pole" else clean_year(d.get("year"), text)
        d["year"], d["year_src"] = y, ("ogłoszenie" if y else None)
    pts = sorted((d["lat"], d["lon"], d["year"]) for d in details.values()
                 if d.get("exact") and d.get("lat") and d.get("year"))
    lats = [p[0] for p in pts]
    import bisect
    for r in uniq:
        d = details.get(r["id"])
        if not d or d.get("year"):
            continue
        ys = [details[x["id"]]["year"] for x in r.get("dupes") or []
              if x.get("id") in details and details[x["id"]].get("year")]
        if ys:
            d["year"], d["year_src"] = max(set(ys), key=ys.count), "kopia ogłoszenia na innym portalu"
            continue
        if d.get("exact") and d.get("lat"):
            dl = SAME_BUILDING_M / 111000
            lo, hi = bisect.bisect_left(lats, d["lat"] - dl), bisect.bisect_right(lats, d["lat"] + dl)
            ys = sorted(p[2] for p in pts[lo:hi] if dist_m(d["lat"], d["lon"], p[0], p[1]) <= SAME_BUILDING_M)
            if ys and ys[-1] - ys[0] <= 3:
                d["year"], d["year_src"] = ys[len(ys) // 2], "inne ogłoszenia z tego budynku"
                continue
        era = era_from_text(f"{r.get('title') or ''} {d.get('desc') or ''}")
        if era and era[0]:
            d["year"], d["year_src"] = era[0], era[1]
        elif era:
            d["year_src"] = "opis: nowy budynek"


PHOTO_ERA = {"blok_prl": (1975, "zdjęcia: blok z PRL"), "kamienica": (1930, "zdjęcia: kamienica"),
             "lata_2000_2014": (2008, "zdjęcia: budynek z lat 2000–2014")}


def apply_photo_era(r):
    """Epoka budynku ze zdjęć: uzupełnia brakujący rok; przy znanym roku ≥2015 i „bloku z PRL” na zdjęciach – flaga."""
    b = (r.get("photo_ai") or {}).get("building")
    if not b:
        return
    if r.get("year") is None:
        if b in PHOTO_ERA:
            r["year"], r["year_src"] = PHOTO_ERA[b]
        elif b == "nowy_po_2015":
            r["year_src"] = "zdjęcia: nowy budynek"
    elif r["year"] >= 2015 and b in ("blok_prl", "kamienica"):
        r["year_doubt"] = b
    elif r["year"] >= 2020 and b == "lata_2000_2014":
        r["year_doubt"] = b


def new_building_evidence(r):
    return r.get("year_src") in ("opis: nowy budynek", "zdjęcia: nowy budynek")


def unknown_hidden(r, c):
    """Brak roku po wszystkich próbach: ukryj, gdy zdjęcia już ocenione (z polem „building”) i nic nie wskazuje na nowy budynek."""
    if not c.get("hide_unknown_year") or r.get("year") or new_building_evidence(r):
        return False
    return bool((r.get("photo_ai") or {}).get("building"))


# ---------------------------------------------------------------- dopasowanie do profilu
# 17.12: oferty z miejscowości pod Warszawą, które portal wrzuca do warszawskiej dzielnicy (np. „Ząbki ul. Skrajna” jako Praga-Płd.)
SUBURBS = (r"Ząbk\w*|Zabk\w*|Mark(?:i|ach|ów)|Łomian\w*|Lomian\w*|Piaseczn\w*|Pruszk\w*|Józefosław\w*|Jozefoslaw\w*|Konstancin\w*|"
           r"Raszyn\w*|Lesznow\w*|Kobyłk\w*|Kobylk\w*|Zielonk\w*|Legionow\w*|Jabłonn\w*|Jablonn\w*|Ożarów\w*|Ozarow\w*|"
           r"Stare\w*\s+Babic\w*|Michałowic\w*|Otwock\w*|Józef[oó]w\w*|Sulejów\w*|Sulejow\w*|Wołomin\w*|Wolomin\w*|"
           r"Nadarzyn\w*|Mysiad\w*|Jank(?:i|ach)|Opacz\w*|Izabelin\w*|Radzymin\w*|Nieporęt\w*|Halin[oó]w\w*|Grodzisk\w*\s+Maz\w*|Mińsk\w*\s+Maz\w*")
OUTSIDE_TITLE = re.compile(r"(?<!blisko )(?<!koło )(?<!obok )(?<!przy )(?<!granicy )(?<!do )(?<!z )(?<!granica )\b(?:" + SUBURBS + r")\b", re.I)


def outside_warsaw(r):
    """Miejscowość pod Warszawą w tytule albo w ulicy/okolicy podanej przez portal. Opis pomijam – „10 min do Ząbek” to nie Ząbki."""
    loc = " ".join(str(r.get(k) or "") for k in ("title", "street", "subdistrict", "city"))
    m = OUTSIDE_TITLE.search(loc)
    return m.group(0) if m else None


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
    if r["district"] in c.get("excluded_districts", []):
        return False
    if too_old(r, c) or unknown_hidden(r, c) or studio_open(r) or outside_warsaw(r):
        return False
    return True


def studio_open(r):
    """Kawalerka, w której łóżko stoi w salonie (zdjęcia) i opis nie mówi o oddzielonej sypialni – nie dla Ciebie (12.12)."""
    return r.get("rooms") == 1 and r.get("sleep_area") == "w_salonie" and not r.get("studio_sep")


def too_old(r, c):
    """Budynek starszy niż criteria.min_year (rok nieznany – nie ukrywamy, tylko kara w modelu wartości)."""
    return bool(c.get("min_year") and r.get("year") and r["year"] < c["min_year"])


def almost_reasons(r, c):
    """Co łamie oferta, jeśli łamie co najwyżej jeden warunek (w poluzowanych granicach). None = łamie więcej / za daleko."""
    if r["district"] in c.get("excluded_districts", []) or too_old(r, c) or unknown_hidden(r, c) or studio_open(r):
        return None
    if r["floor"] is not None and r["floor"] < c.get("min_floor", 0):
        return None
    if c.get("max_deposit_pln") and (r.get("deposit") or 0) > c["max_deposit_pln"] * (1 if c.get("deposit_hard") else 1.5):
        return None   # deposit_hard (12.12): kaucja ponad limit nie trafia nawet do „tuż obok”
    why = []
    hard_max = c.get("max_total_pln", 10 ** 6)
    if r["total"] > c.get("almost_max_total_pln", hard_max + 500):
        return None
    if r["total"] > hard_max:
        why.append(f"{r['total']:.0f} zł – {r['total'] - hard_max:.0f} zł ponad budżet")
    if r["area"] < c.get("min_area_m2", 0) - 4:
        return None
    if r["area"] < c.get("min_area_m2", 0):
        why.append(f"{r['area']:.0f} m² – mniej niż {c['min_area_m2']} m²")
    if c.get("rooms") and r["rooms"] not in c["rooms"]:
        if r["rooms"] and r["rooms"] == max(c["rooms"]) + 1:
            why.append(f"{r['rooms']} pokoje")
        else:
            return None
    for k in c.get("require", []):
        if r.get(k) == 0:
            why.append(f"brak: {LABELS[k]}")
    if c.get("max_deposit_pln") and (r.get("deposit") or 0) > c["max_deposit_pln"]:
        why.append(f"kaucja {r['deposit']:.0f} zł")
    return why if len(why) == 1 else None


INSTITUTIONAL = re.compile(r"resi4rent|heimstaden|afi home|afi europe|g city|nrep|lifespot|life spot|vantage rent|"
                           r"najem instytucjonaln|mieszkani\w* na abonament|w modelu subskrypc", re.I)

# siłownia / fitness w budynku albo na zamkniętym osiedlu (nie „siłownia 300 m od budynku”)
GYM_BUILDING = re.compile(
    r"(?:siłowni\w*|silowni\w*|fitness\w*|\bgym\b|sal\w*\s+ćwiczeń|strefa\s+sportu)[^.;\n]{0,40}?"
    r"(?:w\s+budynku|dla\s+mieszkańców|dla\s+mieszkancow|na\s+terenie\s+(?:budynku|osiedla|inwestycji)|w\s+inwestycji|w\s+części\s+wspóln|na\s+parterze|w\s+cenie)"
    r"|(?:w\s+budynku|dla\s+mieszkańców|dla\s+mieszkancow|na\s+terenie\s+(?:budynku|osiedla|inwestycji)|części\w*\s+wspóln\w*|udogodnie\w*|do\s+dyspozycji\s+mieszkańców)[^.;\n]{0,80}?"
    r"(?:siłowni\w*|silowni\w*|fitness\w*|\bgym\b)"
    r"|strefa\s+fitness|fitness\s+room|klub\s+fitness\s+dla|prywatn\w*\s+siłowni", re.I)

# suszarka do ubrań (nie stojak na pranie, nie do włosów)
DRYER = re.compile(
    r"pralko-?\s?suszark|pralka\s+z\s+(?:funkcją\s+)?suszeni|suszark\w*\s+(?:do\s+(?:ubrań|ubran|odzieży|prania\b(?!\s+na))|bębnow|bebnow|kondensacyjn|z\s+pomp)"
    r"|(?:pralk\w*|pralką)\s*(?:i|oraz|\+|,|z)\s*suszark\w*(?!\s+(?:na|do)\s+(?:pranie|włosów|wlosow))"
    r"|\bwasher[\s-]*dryer|\btumble\s+dryer|\bdryer\b", re.I)
# widok z opisu (luksusowe miejscówki – 12.12)
VIEW_DESC = re.compile(r"widok\w*\s+(?:na\s+)?(?:wisł|wisl|panoram|miast|skyline|stadion|park|zieleń|zielen|las\b|pałac|palac|centrum|całą\s+warszaw|cala\s+warszaw)"
                       r"|panoramiczn\w*\s+widok|widok\w*\s+panoramiczn|piękn\w*\s+widok|piekn\w*\s+widok|niezwykł\w*\s+widok", re.I)
# kawalerka typu studio z łóżkiem oddzielonym od części dziennej (z opisu)
STUDIO_SEP = re.compile(
    r"(?:oddzielon\w*|osobn\w*|wydzielon\w*)\s+(?:część\s+|czesc\s+|stref\w*\s+)?(?:sypialn|do\s+spania|nocn)"
    r"|(?:sypialn\w*|łóżk\w*|lozk\w*|strefa\s+(?:do\s+)?spania)[^.;\n]{0,40}?(?:oddzielon|za\s+ściank|za\s+sciank|za\s+przesuwn|za\s+szklan|we?\s+wnęce|we?\s+wnece|na\s+antresol)"
    r"|wnęk\w*\s+sypialn|wnek\w*\s+sypialn|antresol\w*|alkow\w*|studio\s+z\s+(?:oddzielon\w*\s+|osobn\w*\s+)?sypialni", re.I)

LABELS = {"garage": "garaż", "ac": "klima", "balcony": "balkon", "furnished": "umeblowanie", "lift": "winda"}


def apply(r, det, pois, crit):
    """Uzupełnia ofertę o cechy, odległości i wynik dopasowania („fit”)."""
    if det:
        for k in ("year", "balcony", "garage", "garage_paid", "ac", "lift", "dishwasher", "washer", "free_from", "shower", "bath", "wallunit", "bright", "dark", "modern", "deposit", "storage", "building_type", "floors_total", "closed"):
            r[k] = det[k]
        if det["furnished"] is not None:
            r["furnished"] = det["furnished"]
        if det["floor"] is not None:
            r["floor"] = det["floor"]
        r["year_src"] = det.get("year_src") or ("ogłoszenie" if det["year"] else None)
        r["free_from"] = fix_free_from(r.get("free_from"))
        lat, lon = det["lat"], det["lon"]
        r["loc_exact"] = bool(det["exact"])
        text = det["desc"] or r["desc"] or ""
        if not r["no_fee"] and re.search(r"bez\s+prowizji", text, re.I):
            r["no_fee"] = True
    else:
        for k in ("year", "balcony", "garage", "garage_paid", "ac", "lift", "dishwasher", "washer", "free_from", "shower", "bath", "wallunit", "bright", "dark", "modern", "deposit", "storage", "building_type", "floors_total", "closed"):
            r[k] = None
        lat, lon = r["lat"], r["lon"]
        r["loc_exact"] = False
    r["detailed"] = det is not None
    txt_all = f"{r.get('agency') or ''} {r['title']} {r.get('desc') or ''} {(det or {}).get('desc') or ''}"
    # płatny garaż i jego kwota – liczone z zapisanego opisu przy każdej analizie (bez ponownego pobierania)
    gtext = f"{r.get('desc') or ''} {(det or {}).get('desc') or ''}"
    if not r.get("garage_paid") and garage_paid(gtext):
        r["garage_paid"] = 1
    r["garage_price"] = garage_price(gtext) if r.get("garage_paid") else None
    # pełny koszt: płatny osobno garaż wliczony w „total” (kwota z ogłoszenia, a bez niej – szacunek z wag)
    r.setdefault("_base0", r.get("total_base", r["total"]))
    # stały ryczałt za media wliczony w koszt; przy szacowanym czynszu tylko dopisek (szacunek może już go obejmować)
    media, flat = media_extra(gtext, r["price"], r.get("admin"))
    flat = flat and r.get("admin_est") is None
    r["media_fixed"], r["media_advance"] = (media, 0) if flat else (0, media)
    r["total_base"] = r["_base0"] + r["media_fixed"]
    gc = (r["garage_price"] or {**DEFAULT_W, **(crit.get("value") or {})}["garage_cost"]) if r.get("garage_paid") else 0
    r["garage_cost"], r["garage_known"] = gc, bool(r["garage_price"])
    r["total"] = r["total_base"] + gc
    r["_risk_text"] = text_risk(f"{r['title']} {r.get('desc') or ''} {(det or {}).get('desc') or ''}")
    r["gym_building"] = bool(GYM_BUILDING.search(txt_all))
    m = INSTITUTIONAL.search(txt_all)
    r["institutional"] = (m.group(0).strip().title() if m else None) or ("LifeSpot" if r["source"] == "lifespot" else "Vantage Rent" if r["source"] == "vantage" else None)
    if r["institutional"]:
        r["no_fee"] = True
    r["dryer"], r["sleep_area"], r["view"] = None, None, None
    if r.get("_photo"):
        import zdjecia
        zdjecia.apply(r, r.pop("_photo"), {**DEFAULT_W, **(crit.get("value") or {})})
    r["view_desc"] = bool(VIEW_DESC.search(f"{r['title']} {gtext}"))
    if DRYER.search(gtext):
        r["dryer"] = 1
    # 12.12: „częściowo umeblowane” – bez plusa i bez kary za puste (brakować może np. TV albo szafki, które masz)
    r["furnished_partial"] = bool(re.search(r"częściowo\s+umeblowan|czesciowo\s+umeblowan|częściowo\s+wyposażon|niepełn\w*\s+umeblowan", gtext, re.I))
    r["studio_sep"] = bool(r.get("rooms") == 1 and (STUDIO_SEP.search(f"{r['title']} {gtext}")
                                                     or r.get("sleep_area") in ("oddzielone", "osobny_pokoj")))
    apply_photo_era(r)
    r["zabka_m"] = r["gym_m"] = r["gym_name"] = r["shop_m"] = r["shop_name"] = r["noise_m"] = None
    r["ms_m"] = r["ms_name"] = None
    if lat and lon:
        r["shop_m"], r["shop_name"] = nearest(lat, lon, pois.get("shop", []))
        r["noise_m"] = noise_dist(lat, lon, pois.get("noise") or {})
        r["zabka_m"], _ = nearest(lat, lon, pois.get("zabka", []))
        r["gym_m"], r["gym_name"] = nearest(lat, lon, pois.get("gym", []))
        if pois.get("gym"):
            r["ms_m"], r["ms_name"] = nearest(lat, lon, ms_gyms(pois, crit.get("multisport_chains")))

    ok = basic_ok(r, crit)
    req = crit.get("require", [])
    soft_unknown = set(crit.get("confirm_later", []))      # np. klima – rozstrzygną zdjęcia
    denied = [LABELS[k] for k in req if r.get(k) == 0]     # ogłoszenie mówi wprost, że nie ma
    missing = [LABELS[k] for k in req if r.get(k) is None and k not in soft_unknown]
    r["to_confirm"] = [LABELS[k] for k in req if r.get(k) is None and k in soft_unknown]
    if r.get("rooms") == 1 and not r.get("studio_sep"):
        r["to_confirm"].append("oddzielone łóżko")
    if not r.get("district") and crit.get("excluded_districts"):
        # nie wiemy, czy to nie wykluczona dzielnica – nie odrzucamy, ale wymagamy potwierdzenia adresu
        r["to_confirm"].append("dzielnica")
    r["missing"] = missing
    r["basic_ok"] = ok and not denied
    r["match"] = r["basic_ok"] and not missing
    r["near"] = r["basic_ok"] and len(missing) == 1
    aw = None if r["basic_ok"] else almost_reasons(r, crit)
    r["almost"] = bool(aw) and len(missing) == 0
    r["almost_why"] = aw if r["almost"] else None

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
    apply_value(r, crit, {**DEFAULT_W, **(crit.get("value") or {})})
    r["fit"] = r["surplus"]
    r["_over"] = over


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
    """Zwraca (plusy, minusy) – krótkie zdania prostym językiem, od najważniejszych.
    (Starszy opis punktowy; strona korzysta z plusów/minusów modelu wartości w apply_value.)"""
    pros, cons = [], []
    d = r["discount"]
    where = LOC.get(r["district"], "w okolicy")
    if r["suspect"]:
        cons.append((10, f"Aż o {d:.0f}% taniej niż rynek – to często błąd albo przynęta. Sprawdź dokładnie."))
    elif d >= 5:
        pros.append((d, f"O {d:.0f}% taniej niż podobne mieszkania {where}"))
    elif d <= -8:
        cons.append((-d / 2, f"O {-d:.0f}% drożej niż podobne mieszkania {where}"))
    y = r.get("year")
    if y and y >= 2018:
        pros.append((8 + (y - 2018), f"Nowy budynek ({y})"))
    elif y:
        cons.append((6 if y < 2012 else 3, f"Starszy budynek ({y})"))
    else:
        cons.append((1, "Brak roku budowy w ogłoszeniu"))
    if r["no_fee"]:
        pros.append((6, "Bez prowizji"))
    elif r.get("agency"):
        cons.append((4, "Pewnie z prowizją – ogłoszenie biura"))
    z = r.get("zabka_m")
    if z is not None and z <= 400:
        pros.append((5 - z / 100, f"Żabka {walk(z)} min pieszo"))
    g = r.get("gym_m")
    if g is not None and g <= 900:
        pros.append((4 - g / 300, f"Siłownia {walk(g)} min pieszo"))
    sh = r.get("shop_m")
    if sh is not None and sh <= 600:
        pros.append((2, f"{r.get('shop_name') or 'Supermarket'} {walk(sh)} min pieszo"))
    if r["floor"] is not None and r["floor"] >= 2:
        pros.append((2, f"{r['floor']}. piętro" if r["floor"] < 99 else "Ostatnie piętro"))
    elif r["floor"] == 1:
        cons.append((2, "1. piętro"))
    if r.get("furnished") == 1:
        pros.append((4, "Umeblowane"))
    elif r.get("furnished") == 0:
        cons.append((3, "Bez mebli"))
    eq = [n for k, n in (("dishwasher", "zmywarka"), ("washer", "pralka")) if r.get(k)]
    if eq:
        pros.append((2, " i ".join(eq).capitalize()))
    if r.get("shower"):
        pros.append((2, "Prysznic"))
    elif r.get("bath"):
        cons.append((2, "Wanna, o prysznicu ani słowa"))
    if r.get("bright"):
        pros.append((2, "Jasne, duże okna (wg opisu)"))
    if r.get("dark"):
        cons.append((5, "Ciemne (wg opisu)"))
    if r.get("wallunit"):
        cons.append((5, "Meblościanka"))
    if r.get("garage_paid"):
        cons.append((3, f"Garaż płatny osobno ({r['garage_price']} zł/mies. wg ogłoszenia) – wliczony w koszt"
                        if r.get("garage_price") else f"Garaż płatny osobno – w koszcie szacunkowo {r.get('garage_cost') or 250} zł"))
    if r["district"] in crit.get("disliked_districts", []):
        cons.append((4, f"{r['district']} – mniej lubiana okolica"))
    mv = crit.get("move_in") or {}
    ff = r.get("free_from")
    if ff and mv:
        if mv["from"] <= ff <= mv["to"]:
            pros.append((7, f"Wolne od {_fmt_date(ff)} – pasuje do Twojego terminu"))
        elif ff < mv["from"]:
            cons.append((2, "Wolne od zaraz – właściciel może nie czekać do stycznia"))
        else:
            cons.append((5, f"Wolne dopiero od {_fmt_date(ff)}"))
    if r.get("over_budget"):
        cons.append((6, f"{r['total'] - crit['max_total_pln']:.0f} zł ponad budżet – pokazuję, bo reszta jest bardzo dobra"))
    if r.get("admin_est") is not None:
        cons.append((1, f"Brak czynszu administracyjnego – przyjąłem ok. {r['admin_est']:.0f} zł"))
    for m in r.get("missing") or []:
        cons.append((5, f"Ogłoszenie nie wspomina o: {m} – dopytaj"))
    pros.sort(key=lambda x: -x[0])
    cons.sort(key=lambda x: -x[0])
    return [p[1] for p in pros], [c[1] for c in cons]


# ---------------------------------------------------------------- model „wartość dla Ciebie” (zł / miesiąc)
CENTER = (52.2319, 21.0067)  # Rondo ONZ / Centrum
RIGHT_BANK = {"Praga-Południe", "Praga-Północ", "Targówek", "Białołęka", "Rembertów", "Wawer", "Wesoła"}
DEFAULT_W = {
    "baseline": 3500,                 # punkt odniesienia: „przeciętne mieszkanie spełniające warunki”
    "year_from": 2010, "year_per": 45, "year_2000s": -100, "year_old": -300, "year_unknown": -50,
    "apartamentowiec": 120, "closed": 100, "kamienica": -150,
    "two_rooms": 600, "per_m2_over_30": 15,
    "floor_1": -120, "floor_high": 40, "top_floor": 80,
    "right_bank": -350, "km_free": 2, "per_km": -100, "km_cap": -800, "noise_near": -100, "noise_mid": -50,
    "modern": 250, "bright": 100, "dark": -250, "wallunit": -300,
    "furnished": 200, "unfurnished": -300, "dishwasher": 80, "washer": 60, "shower": 100, "bath": -100,
    "zabka_near": 60, "zabka_mid": 30, "gym_near": 60, "gym_mid": 30, "shop_near": 30,
    "fee_months": 12, "garage_cost": 250,
    "avail_now": -900, "avail_dec": -250, "avail_late": -400, "avail_unknown": -900,
    "ac_unknown": -150, "ac_not_seen": -100,
    "photo_values": {
        "interior": {"designerskie": 600, "dobre": 300, "przecietne": 0, "do_odswiezenia": -300, "zle": -600},
        "brightness": {"bardzo_jasne": 150, "jasne": 50, "srednie": 0, "ciemne": -250},
        "wall_unit": -300, "desk": {"ciasno": -150, "nie": -400}, "renders_only": -100, "red_flag": -100,
    },
}


MODERN_INTERIORS = {"luksusowe", "nowoczesne", "designerskie"}
PORT_PRASKI = (52.2450, 52.2555, 21.0260, 21.0400)  # 17.12: sam port nad wodą – Wybrzeże Helskie ↔ Sierakowskiego/Jagiellońska, Okrzei ↔ Panoramy; bez Ząbkowskiej/Markowskiej


def in_port_praski(r):
    lat, lon = r.get("lat"), r.get("lon")
    if lat and lon and r.get("loc_exact", 1):
        a, b, c_, d = PORT_PRASKI
        return a <= lat <= b and c_ <= lon <= d
    return bool(re.search(r"port\w* prask", (r.get("title") or "").lower()))


def prestige_spot(r, W):
    """17.12: prestiżowe kwartały (Koneser, Browary Warszawskie, Elektrownia Powiśle…) – tylko przy dokładnej lokalizacji."""
    lat, lon = r.get("lat"), r.get("lon")
    if not (lat and lon and r.get("loc_exact", 1)):
        return None
    for sp in W.get("prestige_spots") or []:
        if dist_m(lat, lon, sp["lat"], sp["lon"]) <= sp.get("r_m", 300):
            return sp["name"]
    return None


def km_to_center(lat, lon):
    return dist_m(lat, lon, *CENTER) / 1000 if lat and lon else None


def value_model(r, crit, W):
    """Zwraca listę (zł, opis) – składniki wartości mieszkania dla użytkownika."""
    parts = []
    add = lambda v, txt: parts.append((round(v), txt)) if round(v) else None
    y = r.get("year")
    modern_photos = (r.get("photo_ai") or {}).get("interior") in MODERN_INTERIORS or new_building_evidence(r)
    src = r.get("year_src")
    approx = src not in (None, "ogłoszenie")
    sfx = f" ({src})" if y and approx else ""
    if r.get("year_doubt"):
        look = {"blok_prl": "blok z PRL", "kamienica": "kamienicę", "lata_2000_2014": "budynek z lat 2000–2014"}[r["year_doubt"]]
        # rok z ogłoszenia nie zgadza się ze zdjęciami: bez premii za rok, kara jak za nieznany rok
        add(W.get("year_doubt", -500) if r["year_doubt"] != "lata_2000_2014" else W["year_unknown"],
            f"Rok budowy {y} wątpliwy – na zdjęciach wygląda na {look}, sprawdź")
        y = None
    elif y and crit.get("min_year", 0) <= y < W.get("year_soft_until", 0):
        add(W.get("year_soft", 0), f"Budynek z {y} r. (trochę starszy){sfx}")
    elif y and y >= W["year_from"]:
        add((y - W["year_from"]) * W["year_per"], f"Budynek z {y} r.{sfx}")
    elif y and y >= 2000:
        add(W["year_2000s"], f"Budynek z {y} r. (starszy){sfx}")
    elif y:
        add(W["year_old"], f"Stary budynek ({y} r.){sfx}")
    elif not r.get("year_doubt"):
        add(W.get("year_unknown_modern", W["year_unknown"]) if modern_photos else W["year_unknown"],
            "Ogłoszenie nie podaje roku budowy" + (f" ({src})" if new_building_evidence(r) else
                                                   " (zdjęcia: nowoczesne wnętrze)" if modern_photos else ""))
    bt = r.get("building_type")
    if bt == "apartamentowiec":
        add(W["apartamentowiec"], "Apartamentowiec")
    elif bt == "kamienica":
        add(W["kamienica"], "Kamienica")
    if r.get("closed"):
        add(W["closed"], "Zamknięte / strzeżone osiedle")
    if r.get("institutional"):
        add(W.get("institutional", 100), f"Najem instytucjonalny ({r['institutional']}) – bez prowizji, obsługa na miejscu")
    if r["rooms"] and r["rooms"] >= 2:
        add(W["two_rooms"], "Osobna sypialnia (2 pokoje)")
    if r["area"] and r["area"] > 30:
        add(min(r["area"] - 30, 25) * W["per_m2_over_30"], f"{r['area']:.0f} m² – więcej miejsca")
    if r["rooms"] == 1 and r.get("studio_sep"):
        parts.append((1, "Studio – łóżko oddzielone od części dziennej"))
    elif r["rooms"] == 1 and W.get("studio_unknown"):
        add(W["studio_unknown"], "Kawalerka – nie wiadomo, czy łóżko jest oddzielone od salonu, dopytaj")
    if r["rooms"] == 1 and r["area"] and r["area"] < W.get("small_studio_below", 0):
        add(W.get("small_studio", 0), f"Mała kawalerka ({r['area']:.0f} m²) – ciasno, trudno o osobną strefę do spania")
    f, ft = r.get("floor"), r.get("floors_total")
    if f == 1:
        add(W["floor_1"], "1. piętro")
    elif f is not None and ft and f >= ft and f >= 2:
        add(W["top_floor"], "Ostatnie piętro – nikt nad głową")
    elif f is not None and 4 <= f < 99 and W.get("floor_step"):
        add(min(W.get("floor_cap", 200), (f - 3) * W["floor_step"]), f"Wysoko ({f}. piętro)")
    elif f is not None and 6 <= f < 99:
        add(W["floor_high"], f"Wysoko ({f}. piętro)")
    # winda (12.12): wysoko bez windy to minus; widok: ze zdjęć, a bez oceny zdjęć – z opisu
    if r.get("lift") == 0 and f is not None and f >= 2 and W.get("no_lift"):
        add(W["no_lift"] if f >= 3 else W.get("no_lift_low", 0), f"Brak windy ({f}. piętro)")
    if W.get("view"):
        v = (W["view"] or {}).get(r.get("view") or "")
        if v:
            add(v, {"wyjatkowy": "Wyjątkowy widok (zdjęcia)", "dobry": "Ładny, otwarty widok (zdjęcia)",
                    "slaby": "Słaby widok – okno blisko innego budynku (zdjęcia)"}.get(r["view"], "Widok"))
        elif r.get("view_desc") and r.get("view") in (None, "nie_widac"):
            add(W.get("view_desc", 0), "Opis: ładny widok (Wisła / panorama / zieleń)")
    # lokalizacja: brzeg Wisły + odległość od centrum
    if r["district"] in RIGHT_BANK and not (in_port_praski(r) and W.get("port_praski")):
        add(W["right_bank"], f"Prawy brzeg ({r['district']})")
    spot = prestige_spot(r, W)
    if in_port_praski(r) and W.get("port_praski"):
        add(W["port_praski"], "Okolice Portu Praskiego")
    elif spot:
        add(W.get("prestige_spot", W.get("port_praski", 0)), f"Prestiżowe miejsce: {spot}")
    elif (W.get("district_bonus") or {}).get(r["district"]):
        v = W["district_bonus"][r["district"]]
        add(v, f"{'Lubiana' if v > 0 else 'Mniej lubiana'} dzielnica ({r['district']})")
    wk = W.get("work")
    if wk and r.get("lat") and r.get("lon"):
        kw = dist_m(r["lat"], r["lon"], wk["lat"], wk["lon"]) / 1000
        if kw <= wk.get("near_km", 3):
            add(wk.get("near", 0), f"Blisko pracy ({wk.get('name', 'praca')}, ok. {kw:.0f} km)")
        elif kw <= wk.get("mid_km", 6):
            add(wk.get("mid", 0), f"Niedaleko pracy ({wk.get('name', 'praca')}, ok. {kw:.0f} km)")
    fr = W.get("friends")
    km = None if fr else km_to_center(r.get("lat"), r.get("lon"))
    if fr and r.get("lat") and r.get("lon"):
        # 17.12: zamiast odległości od centrum – średnia odległość (autem, w linii prostej) do znajomych
        d = [dist_m(r["lat"], r["lon"], p["lat"], p["lon"]) / 1000 for p in fr["points"]]
        avg = sum(d) / len(d)
        if avg > fr.get("free_km", 7):
            add(max(fr.get("cap", -400), (avg - fr.get("free_km", 7)) * fr.get("per_km", -40)),
                f"Średnio ok. {avg:.0f} km do znajomych ({', '.join(p['name'] for p in fr['points'])})")
    if km is not None and km > W["km_free"]:
        add(max(W["km_cap"], (km - W["km_free"]) * W["per_km"]), f"{km:.0f} km od centrum")
    nm = r.get("noise_m")
    if nm is not None and r.get("loc_exact"):
        if nm <= W.get("noise_near_m", 50):
            add(W["noise_near"], f"Ruchliwa ulica / tory / tramwaj ok. {nm} m od budynku")
        elif nm <= W.get("noise_mid_m", 100):
            add(W["noise_mid"], f"Ruchliwa ulica / tory ok. {nm} m od budynku")
    # wnętrze (z opisu; po analizie zdjęć – z zdjęć)
    if r.get("photo_quality") is not None:
        add(r["photo_quality"], r.get("photo_quality_txt") or "Wnętrze ocenione na zdjęciach")
    else:
        if r.get("modern"):
            add(W["modern"], "Opis: nowoczesne / wysoki standard")
        if r.get("bright"):
            add(W["bright"], "Opis: jasne, duże okna")
        if r.get("dark"):
            add(W["dark"], "Opis: ciemne wnętrze")
        if r.get("wallunit"):
            add(W["wallunit"], "Meblościanka")
    if r.get("furnished_partial"):
        parts.append((1, "Częściowo umeblowane – dopytaj, czego brakuje (TV, szafka RTV i nocna są Twoje)"))
    elif r.get("furnished") == 1:
        add(W["furnished"], "Umeblowane")
    elif r.get("furnished") == 0:
        add(W["unfurnished"], "Nieumeblowane – trzeba kupić meble")
    if r.get("dishwasher"):
        add(W["dishwasher"], "Zmywarka")
    if r.get("dryer") and W.get("dryer"):
        add(W["dryer"], "Suszarka do ubrań (albo pralko-suszarka)")
    if r.get("washer"):
        add(W["washer"], "Pralka")
    if r.get("shower"):
        add(W["shower"], "Prysznic")
    elif r.get("bath"):
        add(W["bath"], "Wanna zamiast prysznica")
    z, g, sh = r.get("zabka_m"), r.get("gym_m"), r.get("shop_m")
    if z is not None:
        add(W["zabka_near"] if z <= 300 else W["zabka_mid"] if z <= 600 else 0, f"Żabka ok. {walk(z)} min pieszo")
    if r.get("gym_building") and W.get("gym_building"):
        add(W["gym_building"], "Siłownia w budynku / na osiedlu")
    elif g is not None:
        add(W["gym_near"] if g <= 500 else W["gym_mid"] if g <= 1000 else 0, f"Siłownia ok. {walk(g)} min pieszo")
    if sh is not None and sh <= 500:
        add(W["shop_near"], f"{r.get('shop_name') or 'Supermarket'} ok. {walk(sh)} min pieszo")
    # koszty, których nie widać w cenie
    if not r["no_fee"] and r.get("agency"):
        add(-r["price"] / W["fee_months"], f"Prowizja biura (ok. {r['price']:.0f} zł jednorazowo, rozłożona na rok)")
    # wycena wartości liczona na koszcie bez garażu (base) + osobne odjęcie garażu – jak przy kalibracji
    if r.get("garage_paid"):
        if r.get("garage_price"):
            add(-r["garage_price"], f"Garaż płatny osobno – {r['garage_price']} zł/mies. (z ogłoszenia)")
        else:
            add(-W["garage_cost"], f"Garaż płatny osobno (kwoty brak w ogłoszeniu – przyjmuję ok. {W['garage_cost']} zł)")
    # termin
    mv = crit.get("move_in") or {}
    ff = r.get("free_from")
    # (opisy muszą zawierać „dostępne” albo „terminu” – grupa „termin” w kalibracji)
    if not ff:
        add(W["avail_unknown"], "Brak terminu w ogłoszeniu – zakładam „od zaraz”, zapytaj o styczeń")
    elif mv and ff < mv.get("soft_from", mv["from"]):
        add(W["avail_now"], "Dostępne od zaraz – możesz dopłacić za część grudnia, albo wynegocjuj start ok. 1–5 stycznia")
    elif mv and ff < mv["from"]:
        add(W["avail_dec"], f"Dostępne od {_fmt_date(ff)} – kilka dni przed Twoim terminem")
    elif mv and ff > mv["to"]:
        late = (datetime.fromisoformat(ff[:10]) - datetime.fromisoformat(mv["to"])).days
        pen = max(W["avail_late"], -W["avail_late_per_day"] * late) if W.get("avail_late_per_day") else W["avail_late"]
        add(pen, f"Dostępne dopiero od {_fmt_date(ff)} – {late} dni po Twoim terminie, dopytaj o wcześniejszy start")
    elif mv:
        add(0, "")
        parts.append((1, f"Dostępne od {_fmt_date(ff)} – pasuje do Twojego terminu"))
    if stale_ad(r):
        add(W.get("stale_ad", -300), "Stare ogłoszenie – od terminu dostępności minęło dużo czasu, mogło już zostać wynajęte")
    # wymagane cechy, o których ogłoszenie milczy – realna szansa, że ich nie ma
    if "garage" in crit.get("require", []) and r.get("garage") is None:
        add(W.get("garage_unknown", 0), "Garaż / miejsce postojowe do potwierdzenia – ogłoszenie nie wspomina")
    if "balcony" not in crit.get("require", []) and W.get("balcony_plus") is not None:
        # 12.12: balkon to plus, nie wymóg
        if r.get("balcony") == 1:
            add(W["balcony_plus"], "Balkon / taras")
        elif r.get("balcony") == 0:
            add(W.get("balcony_none", 0), "Brak balkonu")
        else:
            add(W.get("balcony_unknown", 0), "Balkon do potwierdzenia – ogłoszenie nie wspomina")
    elif "balcony" in crit.get("require", []) and r.get("balcony") is None:
        add(W.get("balcony_unknown", 0), "Balkon do potwierdzenia – ogłoszenie nie wspomina")
    pa = r.get("photo_ai") or {}
    if r.get("ac") is None:
        if pa.get("ac") == "brak_na_zdjeciach":
            add(W["ac_unknown"] + W["ac_not_seen"], "Klimy nie widać na zdjęciach – raczej jej nie ma, dopytaj")
        else:
            add(W["ac_unknown"], "Klimatyzacja do potwierdzenia")
    return parts


GROUPS = [  # (grupa, wzorzec opisu składnika) – do kalibracji wag z ocen użytkownika
    ("rok_budowy", r"budynek|roku? budowy"), ("typ_budynku", r"apartamentowiec|kamienica|osiedle"),
    ("instytucjonalny", r"najem instytucjonalny"), ("pokoje", r"sypialnia"), ("metraz", r"m² – więcej|mała kawalerka"), ("pietro", r"piętro|wysoko"),
    ("lokalizacja", r"prawy brzeg|km od centrum|dzielnica|portu praskiego|pracy"), ("halas", r"ruchliwa"), ("wnetrze", r"zdjęcia:|opis:|meblościanka"),
    ("umeblowanie", r"umeblowane"), ("wyposazenie", r"zmywarka|pralka|prysznic|wanna"),
    ("okolica", r"żabka|siłownia|pieszo"), ("prowizja", r"prowizja"), ("termin", r"dostępne|terminu"),
    ("klima", r"klim"), ("garaz_koszt", r"garaż płatny"), ("oszustwo", r"serii"),
    ("wymagane_brak_info", r"ogłoszenie nie wspomina"),
]


def part_group(text):
    t = (text or "").lower()
    for g, pat in GROUPS:
        if re.search(pat, t):
            return g
    return "inne"


def apply_value(r, crit, W):
    scale = crit.get("group_scale") or {}
    parts = [(round(v * scale.get(part_group(t), 1)), t) for v, t in value_model(r, crit, W)]
    if r.get("scam_batch"):
        big = r["scam_batch"] >= 6
        # opis musi zawierać „serii” (grupa „oszustwo” w kalibracji)
        parts.append((W.get("scam_batch", -2000) if big else W.get("scam_batch_small", -800),
                      "Jedno z serii tanich ogłoszeń prywatnych dodanych w 45 min – "
                      + ("typowy schemat oszustwa" if big else "możliwe oszustwo, sprawdź ostrożnie")))
    bonus = sum(v for v, _ in parts)
    # cena: w budżecie liczy się słabiej (Twoje oceny: tańsze ≠ lepsze), każda złotówka ponad budżet – w pełni
    B = crit.get("max_total_pln") or W["baseline"]
    pw = W.get("price_weight_under_budget", 1.0)
    t = r.get("total_base", r["total"])
    cost = B + pw * (t - B) if t < B else t
    r["surplus"] = round(W["baseline"] + bonus - cost, -1)
    r["worth"] = round(t + r["surplus"], -1)
    r["parts"] = sorted(parts, key=lambda p: -abs(p[0]))
    r["pros"] = [f"{t} (+{v} zł)" if v > 1 else t for v, t in r["parts"] if v > 0 and t]
    r["cons"] = [f"{t} ({v} zł)" for v, t in r["parts"] if v < 0 and t]
    # informacje bez wyceny
    if r["suspect"]:
        r["cons"].insert(0, f"Cena aż o {r.get('discount') or 0:.0f}% niższa niż podobne mieszkania – to często błąd albo przynęta")
    if r.get("scam_batch"):
        n = r["scam_batch"]
        r["cons"].insert(0, f"Ryzyko oszustwa: {n} {plural(n, 'podobnie tanie ogłoszenie', 'podobnie tanie ogłoszenia', 'podobnie tanich ogłoszeń')} "
                            "bez biura w 45 minut. Nie płać nic przed obejrzeniem mieszkania i podpisaniem umowy.")
    if r.get("over_budget"):
        r["cons"].insert(0, f"{r['total'] - crit['max_total_pln']:.0f} zł ponad budżet – pokazuję, bo reszta jest bardzo dobra")
    if r.get("media_fixed"):
        r["cons"].append(f"Stały ryczałt za media {r['media_fixed']} zł/mies. – wliczony w koszt")
    if r.get("media_advance"):
        r["cons"].insert(0, f"Do tego zaliczka na media {r['media_advance']} zł/mies. (rozliczana, niewliczona) – co miesiąc zapłacisz {r['total'] + r['media_advance']:.0f} zł")
    for m in r.get("missing") or []:
        r["cons"].append(f"Ogłoszenie nie wspomina o: {m} – dopytaj")
    for f in (r.get("photo_ai") or {}).get("red_flags") or []:
        r["cons"].append(f"Na zdjęciach: {f}")
    if r.get("admin_est") is not None:
        r["cons"].append(f"Brak czynszu administracyjnego w ogłoszeniu – przyjąłem ok. {r['admin_est']:.0f} zł")
    # ryzyko i „dlaczego warto” – tylko informacja, nie zmienia wyceny (kalibracja zostaje bez zmian)
    assess_risk(r)
    _risk_to_cons(r)
    r["highlights"] = highlights(r, W)


def plural(n, one, few, many):
    """Polska odmiana: 1 ogłoszenie, 2–4 ogłoszenia, 5+ ogłoszeń (12–14 też „many”)."""
    if n == 1:
        return one
    return few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


# ---------------------------------------------------------------- ryzyko oszustwa
# Sygnały z tekstu ogłoszenia: (klucz, punkty, tylko_prywatne, opis). Poziom: ≥4 pkt = high, ≥2 = mid.
# „zaliczki na wodę / ogrzewanie” w czynszu są normalne – wzorce wymagają kontekstu płatności przed obejrzeniem.
_PAY = r"(?:zaliczk\w*|przedpłat\w*|przedplat\w*|wpłat\w*|wplat\w*|przelew\w*|przelać|przelac|kaucj\w*|opłat\w*\s+rezerwacyjn\w*|rezerwacj\w*)"
_BEFORE = (r"(?:przed\s+(?:obejrzeni\w*|oglądani\w*|ogladani\w*|wizyt\w*|przyjazd\w*|spotkani\w*|prezentacj\w*)|"
           r"bez\s+(?:oglądani\w*|ogladani\w*|obejrzeni\w*)|zanim\s+(?:obejrzy|zobaczy|przyjedzie))")
RISK_TEXT = [
    ("prepay", 3, False, "Prośba o wpłatę przed obejrzeniem mieszkania",
     re.compile(_PAY + r"[^.!?\n]{0,60}?" + _BEFORE + "|" + _BEFORE + r"[^.!?\n]{0,60}?" + _PAY + "|"
                r"(?:wpłać|wplac|przelej|wyślij|wyslij)\w*\s+(?:mi\s+)?(?:zaliczk|kaucj|przedpłat|przedplat|depozyt)", re.I)),
    ("transfer", 3, False, "Płatność przez Western Union / MoneyGram / za granicę",
     re.compile(r"western\s*union|money\s*gram|\bwesternunion\b|przelew\w*\s+(?:za\s+granic|zagraniczn|na\s+konto\s+zagraniczn)|"
                r"paysafecard|bitcoin|kryptowalut", re.I)),
    ("keys", 3, False, "Klucze „wysłane pocztą / kurierem” – bez spotkania",
     re.compile(r"klucz\w*[^.!?\n]{0,40}?(?:kurier\w*|poczt\w*|paczkomat\w*|\bdhl\b|inpost|wyśl\w*|wysl\w*|prześl\w*|przesl\w*)|"
                r"(?:wyśl|wysl|prześl|przesl|nadam)\w*[^.!?\n]{0,30}?klucz", re.I)),
    ("abroad", 2, True, "Właściciel pisze, że jest za granicą",
     re.compile(r"(?:jestem|przebywam|mieszkam|pracuję|pracuje|wyjechał\w*|wyjechal\w*|wyprowadził\w*|wyprowadzil\w*)\s+"
                r"(?:\w+\s+){0,2}(?:za\s+granic|z\s+polski|do\s+(?:niemiec|anglii|wielkiej\s+brytanii|hiszpanii|francji|holandii|"
                r"norwegii|usa|stanów|stanow|irlandii|szwecji|kanady|włoch|wloch)|w\s+(?:niemczech|anglii|wielkiej\s+brytanii|"
                r"hiszpanii|francji|holandii|norwegii|usa|stanach|irlandii|szwecji|kanadzie|londynie|berlinie))|"
                # „nie mieszkam w Warszawie i dojeżdżam” jest normalne – liczy się tylko Polska
                r"nie\s+(?:ma\s+mnie|przebywam|mieszkam)\s+(?:obecnie\s+|na\s+stałe\s+)?w\s+polsce|"
                r"\bi\s+(?:am|live|work)\s+(?:currently\s+|now\s+)?(?:abroad|outside\s+(?:of\s+)?poland)", re.I)),
    ("contact", 1, True, "Kontakt tylko przez WhatsApp / e-mail / SMS",
     re.compile(r"(?:kontakt\w*|piszcie|pisz|proszę\s+pisać|prosze\s+pisac)[\s:]*(?:tylko|wyłącznie|wylacznie|jedynie|najlepiej|"
                r"w\s+pierwszej\s+kolejności|w\s+pierwszej\s+kolejnosci)\s+(?:przez\s+|na\s+|poprzez\s+|drogą\s+|droga\s+)?"
                r"(?:whats\s*app\w*|e-?mail\w*|mail\w*|sms\w*|telegram\w*|viber\w*)|"
                r"(?:only|just)\s+(?:via\s+|by\s+|on\s+)?(?:whats\s*app|e-?mail)|nie\s+odbieram\s+telefon", re.I)),
    ("phone", 1, True, "Zagraniczny numer telefonu w ogłoszeniu",
     # +49 160… / 0049 160… (ale nie +48 ani kwoty typu „3 000 499”)
     re.compile(r"(?:\+|(?<![\d.,])00)(?!48)[1-9]\d{0,2}[\s-]?\d{2,4}[\s-]?\d{3}[\s-]?\d{2,4}")),
]


def _foreign_template(text):
    """Opis prawie bez polskich znaków, za to z angielskimi słowami (gotowy szablon) – typowe dla oszustw."""
    letters = sum(ch.isalpha() for ch in text)
    if letters < 300:
        return False
    pl = sum(ch in "ąćęłńóśźżĄĆĘŁŃÓŚŹŻ" for ch in text)
    en = len(re.findall(r"\b(?:the|and|apartment|flat|is|with|for|you|rent|deposit|please)\b", text, re.I))
    return pl / letters < 0.004 and en >= 15


def text_risk(text):
    """Sygnały ryzyka wykryte w tytule i opisie: lista kluczy (np. ["prepay", "contact"])."""
    text = text or ""
    keys = [k for k, _, _, _, rx in RISK_TEXT if rx.search(text)]
    if _foreign_template(text):
        keys.append("foreign")
    return keys


_RISK_INFO = {k: (pts, priv, txt) for k, pts, priv, txt, _ in RISK_TEXT}
_RISK_INFO["foreign"] = (1, True, "Opis w obcym języku, bez polskich znaków (szablon)")
CHEAP_RISK_PCT = 30


def assess_risk(r):
    """r["risk"] = {"level": low|mid|high, "reasons": [...]} – łączy sygnały ceny, serii ogłoszeń, tekstu i zdjęć."""
    if "_risk_text" not in r:
        r["_risk_text"] = text_risk(f"{r.get('title') or ''} {r.get('desc') or ''}")
    if r.get("institutional"):  # duzi zarządcy najmu – znani, z umową i biurem na miejscu
        r["risk"] = {"level": "low", "reasons": []}
        return r["risk"]
    private = not r.get("agency")
    sig = []                                   # (punkty, opis)
    d = r.get("discount") or 0
    if r.get("suspect"):
        sig.append((2, f"Cena o {d:.0f}% niższa niż podobne mieszkania w okolicy"))
    elif d >= CHEAP_RISK_PCT:
        sig.append((1, f"Cena o {d:.0f}% niższa niż mediana w dzielnicy"))
    sb = r.get("scam_batch")
    if sb:
        sig.append((3 if sb >= 6 else 2, f"{sb} podobnie tanich ogłoszeń prywatnych w 45 min" if sb >= 5
                    else f"{sb} podobnie tanie ogłoszenia prywatne w 45 min"))
    for k in r["_risk_text"]:
        pts, only_private, txt = _RISK_INFO[k]
        if private or not only_private:
            sig.append((pts, txt))
    if (r.get("photo_ai") or {}).get("renders_only"):
        sig.append((1, "Same wizualizacje zamiast prawdziwych zdjęć"))
    st = stale_ad(r)
    if st:
        sig.append((1, st.split(" – ")[0] + " – może być nieaktualne"))
    dup = r.get("_photo_dup")
    if dup:
        sig.append((2 if dup.get("conflict") else 1,
                    f"To samo zdjęcie w {dup['n']} ogłoszeniach" + (" z inną ceną / metrażem" if dup.get("conflict") else "")))
    score = sum(p for p, _ in sig)
    level = "high" if score >= 4 else "mid" if score >= 2 else "low"
    r["risk"] = {"level": level, "reasons": [t for _, t in sorted(sig, key=lambda s: -s[0])]}
    return r["risk"]


def stale_ad(r, today=None):
    """Stare ogłoszenie z minionym terminem dostępności (np. wystawione 05.2025, „wolne od 31.10.2025”) – często
    już wynajęte albo przynęta. Zwraca opis albo None."""
    today = today or datetime.now().date()
    try:
        created = datetime.fromisoformat((r.get("created") or "")[:10]).date()
        ff = datetime.fromisoformat((r.get("free_from") or "")[:10]).date()
    except ValueError:
        return None
    if (today - created).days > 150 and (today - ff).days > 45:
        return (f"Ogłoszenie wystawione {created.month:02d}.{created.year}, a termin „wolne od {ff.day}.{ff.month:02d}.{ff.year}” "
                f"dawno minął – może być nieaktualne, dopytaj przed wszystkim innym")
    return None


_RISK_CON = "Możliwe oszustwo"


def _risk_to_cons(r):
    """Dla ryzyka średniego / wysokiego dopisz na początek minusów jedno zdanie z powodami (bez dublowania)."""
    r["cons"] = [c for c in r.get("cons") or [] if not c.startswith(_RISK_CON)]
    risk = r.get("risk") or {}
    if risk.get("level") not in ("mid", "high"):
        return
    # cena i seria mają już własne zdania w minusach – tu tylko pozostałe powody
    rest = [x for x in risk["reasons"] if not re.search(r"niższa niż|w 45 min|nieaktualne", x)]
    if not rest:
        return
    head = f"{_RISK_CON} ({'wysokie' if risk['level'] == 'high' else 'średnie'} ryzyko): "
    r["cons"].insert(0, head + "; ".join(x[0].lower() + x[1:] for x in rest[:3]) + ". Nie płać nic przed obejrzeniem.")


def risk_batch(uniq):
    """Po przeliczeniu wszystkich ofert: to samo zdjęcie (URL) w kilku ogłoszeniach => kopiowane ogłoszenie.
    Wywołać w tracker.analyze po pętli (i po scam_batch). Uaktualnia r["risk"] i minusy."""
    by = {}
    for r in uniq:
        p = r.get("photo")
        if p and not r.get("institutional"):
            by.setdefault(p, []).append(r)
    for p, g in by.items():
        if len(g) < 2:
            continue
        # różna cena lub metraż przy tym samym zdjęciu = ktoś skopiował ogłoszenie; inaczej raczej ponowne wystawienie
        conflict = len({round(x["area"] or 0) for x in g}) > 1 or \
            max(x["price"] for x in g) > 1.1 * min(x["price"] for x in g)
        for r in g:
            r["_photo_dup"] = {"n": len(g), "conflict": conflict}
            assess_risk(r)
            _risk_to_cons(r)
    return uniq


# ---------------------------------------------------------------- „dlaczego warto” – do 3 krótkich haseł
def _fmt_date(iso):
    try:
        return datetime.fromisoformat(iso[:10]).strftime("%d.%m.%Y")
    except (ValueError, TypeError):
        return iso


def _short(g, t, r):
    """Krótka (≤40 znaków) etykieta dla dodatniego składnika wartości. Zwraca (klucz, etykieta) albo None."""
    if g == "rok_budowy":
        y = r.get("year")
        return ("year", f"Nowy budynek ({y})" if y and y >= 2018 else f"Budynek z {y} r.")
    if g == "typ_budynku":
        return ("bt:" + t, "Strzeżone osiedle" if "osiedle" in t.lower() else t)
    if g == "instytucjonalny":
        return ("inst", f"Najem instytucjonalny ({r['institutional']})"[:40] if r.get("institutional") else "Najem instytucjonalny")
    if g in ("pokoje", "metraz"):
        bits = []
        if (r.get("rooms") or 0) >= 2:
            bits.append(f"{r['rooms']} {plural(r['rooms'], 'pokój', 'pokoje', 'pokoi')}")
        if (r.get("area") or 0) > 30:
            bits.append(f"{r['area']:.0f} m²")
        return ("space", ", ".join(bits) or t)
    if g == "pietro":
        f = r.get("floor")
        return ("floor", "Ostatnie piętro" if t.startswith("Ostatnie") else f"Wysoko, {f}. piętro")
    if g == "wnetrze":
        if t.startswith("Zdjęcia") or r.get("photo_quality") is not None:
            return ("int", "Ładne wnętrze na zdjęciach")
        return ("int", "Jasne, nowoczesne wnętrze" if r.get("modern") and r.get("bright") else
                "Nowoczesne wnętrze" if r.get("modern") else "Jasne wnętrze, duże okna")
    if g == "umeblowanie":
        return ("furn", "Umeblowane")
    if g == "wyposazenie":
        eq = [n for k, n in (("dishwasher", "zmywarka"), ("washer", "pralka"), ("shower", "prysznic")) if r.get(k)]
        return ("eq", (", ".join(eq) or t).capitalize())
    if g == "okolica":
        return ("poi:" + t, t.replace(" ok. ", " ")[:40])
    return None


def highlights(r, W=None):
    """Do 3 krótkich haseł, dlaczego oferta jest warta uwagi – z największych plusów wyceny i prostych faktów."""
    W = W or DEFAULT_W
    cands, labels = {}, {}

    def put(key, label, v):
        cands[key] = cands.get(key, 0) + v
        labels[key] = label
    for v, t in r.get("parts") or []:
        if v <= 1 or not t:
            continue
        s = _short(part_group(t), t, r)
        if s:
            put(s[0], s[1], v)
    # fakty, które nie są dodatnim składnikiem wyceny (to brak minusa), ale warto je pokazać
    price = r.get("price") or 0
    if r.get("no_fee") and not r.get("institutional"):
        put("fee", "Bez prowizji", price / W.get("fee_months", 12))
    if r.get("garage") == 1 and not r.get("garage_paid"):
        put("garage", "Garaż w cenie", W.get("garage_cost", 250))
    if r.get("ac") == 1:
        put("ac", "Klimatyzacja potwierdzona", -W.get("ac_unknown", -150))
    d = r.get("discount") or 0
    if d >= 10 and not r.get("suspect") and (r.get("risk") or {}).get("level", "low") == "low":
        put("disc", f"O {d:.0f}% taniej niż podobne w okolicy", d / 100 * (r.get("total") or 0))
    if (r.get("price_drop") or 0) > 0:
        put("drop", f"Cena spadła o {r['price_drop']:.0f} zł", r["price_drop"])
    if any(v == 1 and "pasuje do Twojego terminu" in t for v, t in r.get("parts") or []):
        put("term", f"Wolne od {_fmt_date(r.get('free_from'))} – w Twoim terminie", -W.get("avail_unknown", -900) / 3)
    best = sorted(cands, key=lambda k: -cands[k])[:3]
    return [labels[k] if len(labels[k]) <= 40 else labels[k][:39] + "…" for k in best]
