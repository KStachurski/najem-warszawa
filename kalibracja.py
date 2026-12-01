"""Kalibracja wag modelu „wartość dla Ciebie” na podstawie ocen użytkownika z zakładki „Oceń”.

Oceny są w sekretnym Gist użytkownika (plik najem-warszawa-statusy.json, klucze „r:<id>”).
Użycie:
    python kalibracja.py                 # pobiera oceny przez `gh` i pokazuje proponowane wagi
    python kalibracja.py --plik oceny.json [--plik oceny2.json …]   # kilka plików (np. z dwóch urządzeń) – łączy, nowsza ocena wygrywa
    python kalibracja.py --zapisz        # zapisuje proponowane mnożniki do config.json (criteria.group_scale)
    python kalibracja.py --sucho         # tylko podsumowanie: ile ocen, które grupy mają ich za mało (nic nie zapisuje)
                                         # (to samo: --dry-run)

Model: dla każdej oceny liczymy sumę składników wartości w każdej grupie (z chwili oceny), a potem
dopasowujemy mnożnik każdej grupy tak, by „wartość − cena” jak najlepiej porządkowała oferty zgodnie z ocenami
(regresja porządkowa, z łagodnym ściąganiem mnożników do 1, żeby przy małej liczbie ocen nie przesadzić).
"""
import json, math, os, shutil, subprocess, sys, collections
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import szczegoly as sz

GIST_FILE = "najem-warszawa-statusy.json"
MIN_PER_GROUP = 10   # poniżej tylu ocen z niezerowym składnikiem mnożnik grupy to raczej szum


def find_gh():
    """Ścieżka do GitHub CLI (`gh`) na Windows / macOS / Linux albo None."""
    p = shutil.which("gh")
    if p:
        return p
    # PATH bywa okrojony (np. uruchomienie z launchd / Harmonogramu zadań) – sprawdź typowe miejsca
    for c in (r"C:\Program Files\GitHub CLI\gh.exe", r"C:\Program Files (x86)\GitHub CLI\gh.exe",
              "/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh", "/snap/bin/gh",
              os.path.expanduser("~/.local/bin/gh")):
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def gh_api(gh, path):
    try:
        res = subprocess.run([gh, "api", path], capture_output=True, text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        sys.exit(f"Nie udało się uruchomić GitHub CLI ({gh}): {e}")
    if res.returncode != 0:
        err = (res.stderr or "").strip()
        if "auth login" in err or "401" in err or "authenticat" in err.lower():
            sys.exit("GitHub CLI nie jest zalogowany. Zaloguj się poleceniem:  gh auth login\n"
                     "(albo pobierz oceny ze strony i użyj:  python3 kalibracja.py --plik oceny.json)")
        sys.exit(f"GitHub CLI zwrócił błąd przy {path}:\n  {err or res.returncode}")
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        sys.exit(f"GitHub CLI zwrócił niezrozumiałą odpowiedź dla {path}.")


def load_ratings(path=None):
    paths = path if isinstance(path, list) else ([path] if path else [])
    if paths:
        data = {}
        for pth in paths:
            try:
                d = json.loads(Path(pth).read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as e:
                sys.exit(f"Nie mogę wczytać pliku z ocenami {pth}: {e}")
            for k, v in d.items():   # to samo mieszkanie ocenione na dwóch urządzeniach – nowsza ocena
                if isinstance(v, dict) and (k not in data or (v.get("t") or 0) > (data[k].get("t") or 0)):
                    data[k] = v
    else:
        gh = find_gh()
        if not gh:
            sys.exit("Nie znalazłem GitHub CLI (`gh`). Zainstaluj go (macOS: brew install gh, Linux: pakiet „gh”, "
                     "Windows: winget install GitHub.cli), zaloguj się (gh auth login)\n"
                     "albo podaj plik z ocenami:  python3 kalibracja.py --plik oceny.json")
        gists = gh_api(gh, "/gists?per_page=100")
        g = next((x for x in gists if GIST_FILE in (x.get("files") or {})), None)
        if not g:
            sys.exit(f"Ocen: 0 – na koncie GitHub nie ma Gista z plikiem {GIST_FILE}.\n"
                     "Włącz synchronizację na stronie (token z uprawnieniem „gist”) i oceń kilka ofert w zakładce „Oceń”.")
        full = gh_api(gh, f"/gists/{g['id']}")
        f = full["files"][GIST_FILE]
        content = f.get("content") or "{}"
        if f.get("truncated") and f.get("raw_url"):  # duży plik: API ucina treść, pełna jest pod raw_url
            import urllib.request
            content = urllib.request.urlopen(f["raw_url"], timeout=60).read().decode("utf-8")
        data = json.loads(content)
    out = []
    for k, v in data.items():
        if k.startswith("r:") and isinstance(v, dict) and v.get("r") is not None and v.get("snap") \
                and v["snap"].get("parts") is not None:
            out.append(v)
    return out


def features(v, groups):
    x = dict.fromkeys(groups, 0.0)
    for val, txt in v["snap"]["parts"]:
        g = sz.part_group(txt)
        if g in x:
            x[g] += val
    return x


def fit(ratings, groups, lam=8.0, iters=4000, lr=0.02):
    """Regresja porządkowa: P(ocena ≥ k) = σ((U − c_k) / s), U = Σ θ_g·x_g − cena. Parametry: θ, c (3 progi), s."""
    X = [features(v, groups) for v in ratings]
    price = [v["snap"]["total"] for v in ratings]
    y = [v["r"] for v in ratings]           # -1, 0, 1, 2
    theta = {g: 1.0 for g in groups}
    mu = sum(sum(x.values()) - p for x, p in zip(X, price)) / len(X)
    c = [mu - 400, mu, mu + 400]            # progi między -1|0, 0|1, 1|2
    log_s = math.log(400.0)
    sig = lambda z: 1 / (1 + math.exp(-max(-30, min(30, z))))

    def loss_and_grad():
        s = math.exp(log_s)
        L = 0.0
        gt = dict.fromkeys(groups, 0.0); gc = [0.0, 0.0, 0.0]; gs = 0.0
        for x, p, yy in zip(X, price, y):
            U = sum(theta[g] * x[g] for g in groups) - p
            k = yy + 1                       # 0..3
            up = sig((U - c[k - 1]) / s) if k >= 1 else 1.0          # P(ocena ≥ yy)
            lo = sig((U - c[k]) / s) if k <= 2 else 0.0              # P(ocena ≥ yy+1)
            pr = max(1e-9, up - lo)
            L -= math.log(pr)
            dup = up * (1 - up) / s if k >= 1 else 0.0
            dlo = lo * (1 - lo) / s if k <= 2 else 0.0
            dU = -(dup - dlo) / pr
            for g in groups:
                gt[g] += dU * x[g]
            if k >= 1:
                gc[k - 1] += dup / pr
            if k <= 2:
                gc[k] -= dlo / pr
            zu = (U - c[k - 1]) if k >= 1 else 0.0
            zl = (U - c[k]) if k <= 2 else 0.0
            gs += -((-dup * zu) - (-dlo * zl)) / pr
        for g in groups:                     # ściąganie do 1 (prior: obecne wagi)
            L += lam * (theta[g] - 1) ** 2
            gt[g] += 2 * lam * (theta[g] - 1)
        return L, gt, gc, gs

    for it in range(iters):
        L, gt, gc, gs = loss_and_grad()
        for g in groups:
            theta[g] = max(0.0, min(4.0, theta[g] - lr * gt[g] / 1000))
        for i in range(3):
            c[i] -= lr * 50 * gc[i]
        c.sort()
        log_s -= lr * gs * 0.01
    return theta, c, math.exp(log_s), L


def concordance(ratings, theta, groups):
    X = [features(v, groups) for v in ratings]
    U = [sum(theta[g] * x[g] for g in groups) - v["snap"]["total"] for x, v in zip(X, ratings)]
    ok = tot = 0
    for i in range(len(ratings)):
        for j in range(len(ratings)):
            if ratings[i]["r"] > ratings[j]["r"]:
                tot += 1
                ok += U[i] > U[j]
    return ok / tot if tot else float("nan")


# sekcje z karty oceny → grupy składników modelu, które za nie odpowiadają
SECTIONS = {"lok": ("Lokalizacja", ["lokalizacja", "okolica", "halas"]), "bud": ("Budynek", ["rok_budowy", "typ_budynku"]),
            "wne": ("Wnętrze", ["wnetrze", "umeblowanie"]), "kl": ("Kuchnia i łazienka", ["wyposazenie"]),
            "ukl": ("Układ", ["pokoje", "metraz", "pietro"]), "cena": ("Cena za to, co dostajesz", [])}


def section_report(ratings, groups):
    """Dla każdej sekcji: czy składniki modelu z tej grupy idą w parze z Twoją oceną sekcji (👎 −1 / 😐 0 / 👍 1)."""
    rows = [v for v in ratings if isinstance(v.get("sec"), dict) and v["sec"]]
    if not rows:
        return
    print(f"\nOceny części ({len(rows)} mieszkań z ocenami sekcji):")
    print(f"{'sekcja':26} {'ocen':>4}  {'zgodność':>8}   co z tego wynika")
    for key, (name, gs) in SECTIONS.items():
        pts = []
        for v in rows:
            s = v["sec"].get(key)
            if s is None:
                continue
            x = features(v, groups)
            # „cena za to, co dostajesz” = wartość wg modelu względem ceny; pozostałe – suma składników ich grup
            val = sum(x.values()) - v["snap"]["total"] if key == "cena" else sum(x.get(g, 0) for g in gs)
            pts.append((val, s))
        if len(pts) < 5:
            print(f"{name:26} {len(pts):>4}  {'–':>8}   za mało ocen (min. 5)")
            continue
        ok = tot = 0
        for a, sa in pts:
            for b, sb in pts:
                if sa > sb:
                    tot += 1
                    ok += (a > b) + 0.5 * (a == b)
        c = ok / tot if tot else float("nan")
        up = [a for a, s in pts if s > 0]
        dn = [a for a, s in pts if s < 0]
        gap = (sum(up) / len(up) - sum(dn) / len(dn)) if up and dn else None
        msg = ("model dobrze to rozpoznaje" if c >= 0.7 else "model trochę się myli" if c >= 0.55
               else "model ocenia to inaczej niż Ty – do poprawy")
        if gap is not None:
            msg += f" (👍 vs 👎: {gap:+.0f} zł w modelu)"
        print(f"{name:26} {len(pts):>4}  {c:8.0%}   {msg}")


RATING_NAMES = {-1: "nie", 0: "raczej nie", 1: "może", 2: "biorę"}  # przyciski w zakładce „Oceń”


def group_counts(ratings, groups):
    """Ile ocen ma w danej grupie niezerowy składnik (tylko takie oceny mówią coś o mnożniku grupy)."""
    n = dict.fromkeys(groups, 0)
    for v in ratings:
        x = features(v, groups)
        for g in groups:
            n[g] += abs(x[g]) > 0
    return n


def dry_run(ratings, groups):
    print("\nTryb na sucho – nic nie zapisuję.\n")
    n = group_counts(ratings, groups)
    print(f"{'grupa':16} {'ocen':>5}   stan")
    for g in sorted(groups, key=lambda g: -n[g]):
        state = "brak danych – mnożnik zostanie 1" if n[g] == 0 else \
            f"za mało (min. {MIN_PER_GROUP}) – mnożnik niepewny" if n[g] < MIN_PER_GROUP else "OK"
        print(f"{g:16} {n[g]:5}   {state}")
    few = [g for g in groups if 0 < n[g] < MIN_PER_GROUP]
    none = [g for g in groups if n[g] == 0]
    print()
    if few:
        print("Za mało ocen w grupach: " + ", ".join(few))
    if none:
        print("Bez żadnych ocen: " + ", ".join(none))
    if not few and not none:
        print("Każda grupa ma wystarczająco ocen.")


def main():
    args = sys.argv[1:]
    files = [args[i + 1] for i, a in enumerate(args) if a == "--plik" and i + 1 < len(args)]
    ratings = load_ratings(files or None)
    dist = collections.Counter(v["r"] for v in ratings)
    print(f"Ocen: {len(ratings)}  (rozkład: " + ", ".join(f"{RATING_NAMES.get(k, k)}: {dist[k]}" for k in sorted(dist)) + ")")
    if len(ratings) < 20:
        print("Za mało ocen do sensownej kalibracji – zbierz przynajmniej 20–30 (najlepiej 100).")
    groups = [g for g, _ in sz.GROUPS]
    if "--sucho" in args or "--dry-run" in args:
        dry_run(ratings, groups)
        return
    if len({v["r"] for v in ratings}) < 2:
        sys.exit("Do kalibracji potrzeba ocen o co najmniej dwóch różnych poziomach – na razie nie ma czego dopasować.")
    used = [g for g in groups if any(abs(features(v, groups)[g]) > 0 for v in ratings)]
    theta, c, s, L = fit(ratings, used)
    before = concordance(ratings, {g: 1.0 for g in used}, used)
    after = concordance(ratings, theta, used)
    print(f"\nZgodność kolejności z Twoimi ocenami: teraz {before:.0%} → po kalibracji {after:.0%}")
    print(f"(skala niepewności ≈ {s:.0f} zł – tyle mniej więcej „szumu” mają Twoje oceny w przeliczeniu na złotówki)\n")
    print(f"{'grupa':14} {'mnożnik':>8}   co to znaczy")
    for g in sorted(used, key=lambda g: -abs(theta[g] - 1)):
        t = theta[g]
        msg = "bez zmian" if abs(t - 1) < 0.1 else (f"ważniejsze niż zakładałem (×{t:.1f})" if t > 1 else f"mniej ważne (×{t:.1f})")
        print(f"{g:14} {t:8.2f}   {msg}")
    section_report(ratings, used)
    why = collections.Counter(w for v in ratings for w in v.get("why") or [])
    if why:
        print("\nNajczęstsze powody w Twoich ocenach:", ", ".join(f"{w} ({n})" for w, n in why.most_common(8)))
    if "--zapisz" in args:
        cfg_path = ROOT / "config.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["criteria"]["group_scale"] = {g: round(theta[g], 2) for g in used if abs(theta[g] - 1) >= 0.1}
        cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        print("\nZapisano mnożniki do config.json → criteria.group_scale")


if __name__ == "__main__":
    main()
