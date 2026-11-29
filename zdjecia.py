"""Analiza zdjęć ofert przez Claude (vision): klimatyzacja, standard wnętrza, jasność, łazienka, miejsce na biurko.

Wymaga zmiennej środowiskowej ANTHROPIC_API_KEY (w GitHub Actions: sekret repozytorium).
Bez klucza moduł nic nie robi. Wyniki są zapamiętywane w tabeli photo_ai – każda oferta analizowana raz.
"""
import base64, io, json, os, re, time, urllib.request
from datetime import datetime, timezone

SCHEMA = """
CREATE TABLE IF NOT EXISTS photo_ai(
  id TEXT PRIMARY KEY, analyzed TEXT, model TEXT, n_images INT, result TEXT, tokens_in INT, tokens_out INT);
"""

PROMPT = """Jesteś doświadczonym agentem nieruchomości w Warszawie. Oceniasz zdjęcia jednego mieszkania na wynajem
dla najemcy, który pracuje zdalnie przy biurku 160×80 cm, chce nowoczesnego i jasnego wnętrza, prysznica zamiast wanny,
nie lubi meblościanek ani mebli w stylu PRL, a klimatyzacja jest dla niego warunkiem koniecznym.

Ogłoszenie: {title}
Metraż: {area} m², pokoje: {rooms}.

Na podstawie WYŁĄCZNIE zdjęć oceń:
- ac: "widoczna" tylko gdy widać jednostkę klimatyzacji (split na ścianie, kasetonowa w suficie, kratka klimatyzacji kanałowej, pilot do klimy);
  "brak_na_zdjeciach" gdy widać większość pomieszczeń i nigdzie jej nie ma; "nie_wiadomo" gdy zdjęć jest za mało.
  Grzejnik, wentylator ani rekuperator to nie klimatyzacja.
- interior: standard wykończenia i mebli – "designerskie" (wyraźnie nowe, spójny projekt), "dobre" (nowoczesne, zadbane),
  "przecietne" (czysto, ale zwyczajnie), "do_odswiezenia" (zużyte, stare meble), "zle" (zaniedbane).
- brightness: ilość światła dziennego i wielkość okien.
- wall_unit: czy jest meblościanka / ciężkie meble w stylu PRL.
- bathroom: co widać w łazience.
- desk: czy zmieści się biurko 160×80 z krzesłem bez przemeblowania (tak_w_salonie / tak_w_sypialni / ciasno / nie / nie_wiadomo).
- renders_only: true, jeśli zdjęcia to wizualizacje 3D, a nie prawdziwe zdjęcia.
- red_flags: tylko FIZYCZNE usterki lub wady widoczne na zdjęciach (np. wilgoć, grzyb, pęknięcia, odpadający tynk, uszkodzone płytki,
  okno na ścianę sąsiada). NIE wpisuj tu braku klimatyzacji, braku zdjęć jakiegoś pomieszczenia ani meblościanki – te rzeczy mają
  swoje pola. Pusta lista, jeśli brak usterek.
- summary: 1–2 zdania po polsku dla najemcy, konkretnie (co widać, co dobre, co słabe).
Nie zgaduj – jeśli czegoś nie widać, wybierz odpowiedź „nie wiadomo” / „nie_widac”."""

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "ac": {"type": "string", "enum": ["widoczna", "brak_na_zdjeciach", "nie_wiadomo"]},
        "ac_evidence": {"type": "string"},
        "interior": {"type": "string", "enum": ["designerskie", "dobre", "przecietne", "do_odswiezenia", "zle"]},
        "brightness": {"type": "string", "enum": ["bardzo_jasne", "jasne", "srednie", "ciemne"]},
        "wall_unit": {"type": "boolean"},
        "bathroom": {"type": "string", "enum": ["prysznic", "wanna", "wanna_i_prysznic", "nie_widac"]},
        "desk": {"type": "string", "enum": ["tak_w_salonie", "tak_w_sypialni", "ciasno", "nie", "nie_wiadomo"]},
        "renders_only": {"type": "boolean"},
        "red_flags": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["ac", "ac_evidence", "interior", "brightness", "wall_unit", "bathroom", "desk", "renders_only",
                 "red_flags", "summary"],
    "additionalProperties": False,
}

ICONS = re.compile(r"icon|logo|favicon|placeholder|avatar|blog|banner|sprite|static/img", re.I)


def ensure(c):
    c.executescript(SCHEMA)


# ---------------------------------------------------------------- adresy zdjęć z różnych serwisów
def image_urls(fetch, r, limit):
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
        }
        found = re.findall(pats.get(src, r"https://[^\"'\s<>\\]+?\.(?:jpe?g|webp)"), t)
        if src == "adresowo":  # to samo zdjęcie w kilku nazwach – zostaw jedno na identyfikator
            seen, uniq = set(), []
            for u in found:
                k = re.search(r"/(\d+_[0-9a-f]{4})_xbig", u)
                if k and k.group(1) not in seen:
                    seen.add(k.group(1)); uniq.append(u)
            found = uniq
        urls = [u for u in found if not ICONS.search(u)]
    urls = list(dict.fromkeys(urls))
    return urls[:limit]


def download(url, max_px=1024):
    """Pobiera zdjęcie i (jeśli jest Pillow) zmniejsza je do max_px – mniej tokenów, ta sama informacja."""
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0"})
    data = urllib.request.urlopen(req, timeout=30).read()
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((max_px, max_px))
        out = io.BytesIO()
        im.save(out, "JPEG", quality=82)
        return out.getvalue(), "image/jpeg"
    except ImportError:
        kind = "image/png" if data[:4] == b"\x89PNG" else "image/webp" if data[8:12] == b"WEBP" else "image/jpeg"
        return data, kind


# ---------------------------------------------------------------- wywołanie modelu
def analyze_one(client, model, r, urls):
    content = []
    for u in urls:
        try:
            data, mime = download(u)
        except Exception as e:
            print(f"    ! zdjęcie {u[:60]}: {e}")
            continue
        if len(data) > 4_500_000:
            continue
        content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                     "data": base64.standard_b64encode(data).decode()}})
    if not content:
        return None, 0, 0, 0
    content.append({"type": "text", "text": PROMPT.format(title=r["title"], area=r["area"], rooms=r["rooms"])})
    resp = client.messages.create(
        model=model,
        max_tokens=8000,
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA}},
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason in ("refusal", "max_tokens"):
        print(f"    ! {r['id']}: stop_reason={resp.stop_reason}")
        return None, len(content) - 1, resp.usage.input_tokens, resp.usage.output_tokens
    text = next((b.text for b in resp.content if b.type == "text"), None)
    return (json.loads(text) if text else None), len(content) - 1, resp.usage.input_tokens, resp.usage.output_tokens


def run(c, candidates, fetch, cfg, limit):
    """Analizuje zdjęcia kandydatów bez oceny (najlepsi wg rankingu najpierw)."""
    ensure(c)
    if not cfg.get("enabled"):
        return
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Zdjęcia: brak ANTHROPIC_API_KEY – pomijam analizę zdjęć")
        return
    try:
        import anthropic
    except ImportError:
        print("Zdjęcia: brak biblioteki anthropic (pip install anthropic) – pomijam")
        return
    done = {row[0] for row in c.execute("SELECT id FROM photo_ai")}
    todo = [r for r in sorted(candidates, key=lambda r: -(r.get("surplus") or 0)) if r["id"] not in done][:limit]
    if not todo:
        return
    client = anthropic.Anthropic()
    model = cfg.get("model", "claude-haiku-5-5")
    tin = tout = n = 0
    print(f"Zdjęcia: analizuję {len(todo)} ofert modelem {model}")
    for r in todo:
        try:
            urls = image_urls(fetch, r, cfg.get("max_images", 8))
            res, nimg, ti, to = analyze_one(client, model, r, urls)
        except anthropic.RateLimitError:
            print("  ! limit zapytań – kończę na teraz, reszta w następnym uruchomieniu")
            break
        except anthropic.APIStatusError as e:
            print(f"  ! {r['id']}: API {e.status_code}: {str(e)[:120]}")
            if e.status_code in (401, 403):
                break
            continue
        except anthropic.APIConnectionError as e:
            print(f"  ! {r['id']}: połączenie: {e}")
            continue
        except Exception as e:
            print(f"  ! {r['id']}: {type(e).__name__}: {e}")
            continue
        tin += ti; tout += to
        c.execute("INSERT OR REPLACE INTO photo_ai VALUES(?,?,?,?,?,?,?)",
                  (r["id"], datetime.now(timezone.utc).isoformat(timespec="seconds"), model, nimg,
                   json.dumps(res, ensure_ascii=False) if res else None, ti, to))
        n += 1
        if n % 20 == 0:
            c.commit()
            print(f"  {n}/{len(todo)}")
        time.sleep(cfg.get("delay_seconds", 0.5))
    c.commit()
    price = cfg.get("price_per_mtok", {"in": 0.10, "out": 0.50})
    cost = tin / 1e6 * price["in"] + tout / 1e6 * price["out"]
    print(f"Zdjęcia: przeanalizowano {n} ofert, tokeny {tin} wej. / {tout} wyj., koszt ok. {cost:.3f} $")


# ---------------------------------------------------------------- wynik → model wartości
def apply(r, res, W):
    """Przenosi ocenę zdjęć na cechy oferty i składnik wartości (zł/mies.)."""
    if not res:
        return
    r["photo"] = r.get("photo")
    r["photo_ai"] = res
    if res["ac"] == "widoczna":
        r["ac"] = 1
    if res["bathroom"] == "prysznic" or res["bathroom"] == "wanna_i_prysznic":
        r["shower"], r["bath"] = 1, 0
    elif res["bathroom"] == "wanna":
        r["shower"], r["bath"] = 0, 1
    pv = W.get("photo_values", {})
    q = pv.get("interior", {}).get(res["interior"], 0) + pv.get("brightness", {}).get(res["brightness"], 0)
    if res["wall_unit"]:
        q += pv.get("wall_unit", -300)
    q += pv.get("desk", {}).get(res["desk"], 0)
    if res["renders_only"]:
        q += pv.get("renders_only", -100)
    q += pv.get("red_flag", -100) * min(len(res["red_flags"]), 3)
    r["photo_quality"] = q
    labels = {"designerskie": "designerskie", "dobre": "dobre", "przecietne": "przeciętne",
              "do_odswiezenia": "do odświeżenia", "zle": "zaniedbane"}
    r["photo_quality_txt"] = f"Zdjęcia: wnętrze {labels[res['interior']]}, {res['brightness'].replace('_', ' ')}" \
        + (", meblościanka" if res["wall_unit"] else "") \
        + (", biurko: " + res["desk"].replace("_", " ") if res["desk"] not in ("tak_w_salonie", "tak_w_sypialni", "nie_wiadomo") else "")
