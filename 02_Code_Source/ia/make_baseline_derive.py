"""NoseGuard - base de reference pour la detection de derive des capteurs MQ (tache 6.4).

Methode (sans etiquettes, applicable en exploitation) : ACP sur les 8 capteurs MQ normalises de D2.
Les capteurs evoluent ensemble quand la viande se degrade (composantes principales). Un capteur qui
derive seul sort de cette structure : l'erreur de reconstruction (SPE) augmente. On moyenne le SPE sur une
fenetre de N mesures et on le compare a un seuil fixe sur D2 SANS derive (maximum observe).
Ecrit : 04_Donnees/baseline_derive.json     Usage : python 02_Code_Source/ia/make_baseline_derive.py
"""
import json
import time
from pathlib import Path
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "04_Donnees"
S = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138"]
K, N = 4, 12                 # composantes conservees ; taille de la fenetre (12 mesures = 1 min a 5 s)

df = pd.read_csv(DATA / "d2_propre.csv")
sc = json.loads((DATA / "scaler.json").read_text(encoding="utf-8"))
mean, scale = np.array(sc["mean"][:8]), np.array(sc["scale"][:8])
Z = (df[S].to_numpy(dtype=float) - mean) / scale
center = Z.mean(0)
_, _, Vt = np.linalg.svd(Z - center, full_matrices=False)
P = Vt[:K]


def spe(Zx):
    R = (Zx - center) - (Zx - center) @ P.T @ P
    return (R ** 2).sum(1)


def fenetres(Zx, step=6):
    s = spe(Zx)
    return np.array([s[i:i + N].mean() for i in range(0, len(s) - N + 1, step)])


w0 = fenetres(Z)
seuil = float(np.ceil(w0.max() * 10) / 10)          # maximum observe sur D2 sans derive, arrondi au dixieme
stats = {"fenetres": int(len(w0)), "p50": float(np.median(w0)), "p99": float(np.quantile(w0, .99)),
         "p999": float(np.quantile(w0, .999)), "max": float(w0.max())}
sens = {}
for j, name in enumerate(S):
    sens[name.upper()] = {}
    for mult in (1.0, 2.0, 3.0):                   # decalage en ecarts-types globaux du capteur
        Y = Z.copy(); Y[:, j] += mult
        sens[name.upper()][str(mult)] = round(float((fenetres(Y) > seuil).mean() * 100), 1)

out = {"features": [x.upper() for x in S], "mean": mean.tolist(), "scale": scale.tolist(), "center": center.tolist(),
       "components": P.tolist(), "k": K, "window": N, "seuil": seuil, "stats": stats,
       "sensibilite_pct_fenetres_detectees": sens, "cree": time.strftime("%Y-%m-%d %H:%M:%S"),
       "note": "seuil = maximum du SPE moyen de fenetre sur D2 sans derive (reglage sur les memes donnees : "
               "faux positifs hors echantillon non mesures) ; detecte un saut de ligne de base, pas une derive lente"}
(DATA / "baseline_derive.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
print(f"ACP k={K} : variance expliquee = {1 - ((Z - center - (Z - center) @ P.T @ P) ** 2).sum() / ((Z - center) ** 2).sum():.3f}")
print(f"SPE moyen de fenetre ({N} mesures) sur D2 sans derive : p50={stats['p50']:.2f} p99={stats['p99']:.2f} max={stats['max']:.2f}  ->  seuil = {seuil}")
print("\nSensibilite : % de fenetres detectees pour un decalage de 1, 2 et 3 ecarts-types du capteur")
print(f"{'capteur':8s} {'1 ec.':>7s} {'2 ec.':>7s} {'3 ec.':>7s}")
for k_, v in sens.items():
    print(f"{k_:8s} {v['1.0']:7.1f} {v['2.0']:7.1f} {v['3.0']:7.1f}")
print(f"\nEcrit : {DATA / 'baseline_derive.json'}")
