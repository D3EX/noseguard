"""NoseGuard - graphiques de l'etude comparative (tache 7.2) a partir de results/latency.csv.

    python graphiques_7_2.py [--csv ../../results/latency.csv] [--s3-us 43]
Trace la latence moyenne ± ecart-type de S2 (Fog) et S1 (Cloud) ; --s3-us ajoute la duree d'inference locale de S3
(en microsecondes, valeur [I] lue sur le moniteur serie) comme repere. Ecrit le PNG a cote du CSV et affiche un tableau.
"""
import argparse
import csv
import statistics
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ap = argparse.ArgumentParser()
ap.add_argument("--csv", nargs="+", default=[str(Path(__file__).resolve().parents[2] / "results" / "latency.csv")],
                help="un ou plusieurs CSV (les essais sont regroupes) ; bench_latence.py --out pour garder chaque essai")
ap.add_argument("--barres", choices=["moyenne", "mediane"], default="moyenne",
                help="graphique de gauche : moyenne ± ecart-type (demande par le guide) ou mediane avec 5e-95e percentiles (robuste)")
ap.add_argument("--s3-us", type=float, default=None, help="duree d'inference locale S3 (µs), [I]")
a = ap.parse_args()
data = {}
for f_ in a.csv:
    for r in csv.DictReader(open(f_, encoding="utf-8")):
        data.setdefault(r["scenario"], []).append(float(r["latency_ms"]))
order = [k for k in ("S1_cloud", "S2_fog") if k in data]
if not order:
    raise SystemExit("aucune donnee S1_cloud / S2_fog dans le CSV")
names, means, stds, meds, p5s, p95s = [], [], [], [], [], []
print("| Scenario | N | moyenne (ms) | ecart-type | mediane | p95 | min | max |\n|---|---|---|---|---|---|---|---|")
for k in order:
    v = sorted(data[k]); p95 = v[min(len(v) - 1, int(0.95 * len(v)))]
    names.append(k.replace("_", " ")); means.append(statistics.mean(v)); stds.append(statistics.pstdev(v))
    meds.append(statistics.median(v)); p5s.append(v[int(0.05 * (len(v) - 1))]); p95s.append(p95)
    print(f"| {k} | {len(v)} | {means[-1]:.2f} | {stds[-1]:.2f} | {statistics.median(v):.2f} | {p95:.2f} | {v[0]:.2f} | {v[-1]:.2f} |")
if a.s3_us is not None:
    names.append("S3 edge\n(inférence locale [I])"); means.append(a.s3_us / 1000.0); stds.append(0.0)
    meds.append(a.s3_us / 1000.0); p5s.append(a.s3_us / 1000.0); p95s.append(a.s3_us / 1000.0)
    print(f"| S3 (local, [I]) | - | {a.s3_us / 1000:.3f} | - | - | - | - | - |")
fig, (ax, ax2) = plt.subplots(1, 2, figsize=(9.2, 3.6), gridspec_kw={"width_ratios": [1.15, 1]})
cols = ["#1F4E5F", "#5B9AA0", "#E0A030"][:len(names)]
if a.barres == "moyenne":
    centre, bas, haut = means, [min(s, m) for m, s in zip(means, stds)], stds        # barre basse limitee a 0
    ax.set_title("Moyenne ± écart-type (barre basse limitée à 0)", fontsize=9)
else:
    centre, bas, haut = meds, [m - p for m, p in zip(meds, p5s)], [p - m for m, p in zip(meds, p95s)]
    ax.set_title("Médiane, barres : 5e à 95e percentile", fontsize=9)
bars = ax.bar(names, centre, yerr=[bas, haut], capsize=6, color=cols, width=0.55)
for b_, m, h in zip(bars, centre, haut):
    ax.text(b_.get_x() + b_.get_width() / 2, m + h, f"{m:.1f} ms" if m >= 1 else f"{m:.3f} ms", ha="center", va="bottom", fontsize=8)
ax.set_ylim(bottom=0); ax.set_ylabel("latence (ms)")
ax.spines[["top", "right"]].set_visible(False)
ax2.boxplot([sorted(data[k]) for k in order], showfliers=True, whis=(5, 95))
ax2.set_xticks(range(1, len(order) + 1))
ax2.set_xticklabels([k.replace("_", " ") for k in order])   # compatible avec toutes les versions de matplotlib
ax2.set_yscale("log"); ax2.set_ylabel("latence (ms, échelle log)")
ax2.set_title("Médiane, quartiles, 5e-95e percentiles et extrêmes", fontsize=9)
ax2.spines[["top", "right"]].set_visible(False)
fig.suptitle("Latence de décision par scénario (même PC, sans délai Internet)", fontsize=10)
fig.tight_layout(); out = Path(a.csv[0]).with_name("latence_s1_s2_s3.png"); fig.savefig(out, dpi=200)
print("\nFigure :", out)
