"""Kalibracja wag modelu „wartość dla Ciebie” na podstawie ocen użytkownika z zakładki „Oceń”.

Oceny są w sekretnym Gist użytkownika (plik najem-warszawa-statusy.json, klucze „r:<id>”).
Użycie:
    python kalibracja.py                 # pobiera oceny przez `gh` i pokazuje proponowane wagi
    python kalibracja.py --plik oceny.json
    python kalibracja.py --zapisz        # zapisuje proponowane mnożniki do config.json (criteria.group_scale)

Model: dla każdej oceny liczymy sumę składników wartości w każdej grupie (z chwili oceny), a potem
dopasowujemy mnożnik każdej grupy tak, by „wartość − cena” jak najlepiej porządkowała oferty zgodnie z ocenami
(regresja porządkowa, z łagodnym ściąganiem mnożników do 1, żeby przy małej liczbie ocen nie przesadzić).
"""
import json, math, subprocess, sys, collections
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import szczegoly as sz

GIST_FILE = "najem-warszawa-statusy.json"
GH = r"C:\Program Files\GitHub CLI\gh.exe" if sys.platform == "win32" else "gh"


def load_ratings(path=None):
    if path:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    else:
        gists = json.loads(subprocess.run([GH, "api", "/gists?per_page=100"], capture_output=True, text=True, check=True).stdout)
        g = next((x for x in gists if GIST_FILE in (x.get("files") or {})), None)
        if not g:
            sys.exit("Nie znalazłem Gista z ocenami – czy synchronizacja jest włączona na stronie?")
        full = json.loads(subprocess.run([GH, "api", f"/gists/{g['id']}"], capture_output=True, text=True, check=True).stdout)
        data = json.loads(full["files"][GIST_FILE]["content"] or "{}")
    out = []
    for k, v in data.items():
        if k.startswith("r:") and v.get("r") is not None and v.get("snap") and v["snap"].get("parts") is not None:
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


def main():
    args = sys.argv[1:]
    ratings = load_ratings(args[args.index("--plik") + 1] if "--plik" in args else None)
    print(f"Ocen: {len(ratings)}  (rozkład: {dict(collections.Counter(v['r'] for v in ratings))})")
    if len(ratings) < 20:
        print("Za mało ocen do sensownej kalibracji – zbierz przynajmniej 20–30 (najlepiej 100).")
    groups = [g for g, _ in sz.GROUPS]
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
