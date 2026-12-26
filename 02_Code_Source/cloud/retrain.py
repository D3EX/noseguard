"""NoseGuard - ré-entrainement du modele Fog declenche par le critere du Cloud (tache 6.4).

    python retrain.py --check                 affiche le critere (GET /api/reentrainement)
    python retrain.py --run                   si le critere est vrai : ré-entraine, evalue, enregistre une nouvelle version
    python retrain.py --run --force           ré-entraine meme si le critere est faux (demonstration)
    python retrain.py --run --extra-csv X.csv ajoute des donnees ETIQUETEES (memes colonnes que d2_propre.csv)

Le modele est ré-entraine comme dans ia/train_models.py (StandardScaler + RandomForest 300 arbres, classes
equilibrees) et evalue par la validation croisee par blocs temporels purgee (5 plis, blocs de 15 min, purge 5 min).
ATTENTION : en exploitation il n'y a pas d'etiquettes. Sans --extra-csv, le jeu est D2 seul : le nouveau modele est
(presque) identique au precedent ; la valeur de cette etape est de faire fonctionner toute la chaine
declenchement -> entrainement -> evaluation -> registre -> livraison au Fog -> commande a l'Edge.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import requests
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import f1_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
ap = argparse.ArgumentParser()
ap.add_argument("--cloud", default=os.environ.get("CLOUD_URL", "http://localhost:8000"))
ap.add_argument("--check", action="store_true")
ap.add_argument("--run", action="store_true")
ap.add_argument("--force", action="store_true")
ap.add_argument("--extra-csv", default=None)
ap.add_argument("--no-cv", action="store_true", help="saute la validation croisee (test rapide ; F1 non evalue)")
a = ap.parse_args()

F = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138", "temperature", "humidity"]
SEED, K, BLOCK_MIN, PURGE_MIN = 42, 5, 15, 5


def critere():
    r = requests.get(a.cloud.rstrip("/") + "/api/reentrainement", timeout=10)
    r.raise_for_status()
    return r.json()


def pipeline():
    return Pipeline([("scaler", StandardScaler()),
                     ("clf", RandomForestClassifier(n_estimators=300, class_weight="balanced", n_jobs=-1, random_state=SEED))])


def cv_f1(df, y):
    rel = df["minute"] - df.groupby("class")["minute"].transform("min")
    block = (rel // BLOCK_MIN).astype(int)
    fold = (block % K).to_numpy()
    X = df[F].to_numpy(float)
    scores = []
    for k in range(K):
        test = np.where(fold == k)[0]
        keep = np.ones(len(df), bool); keep[test] = False
        for c in sorted(df["class"].unique()):
            in_c = (df["class"] == c).to_numpy()
            for b in np.unique(block[in_c & (fold == k)]):
                lo, hi = b * BLOCK_MIN - PURGE_MIN, (b + 1) * BLOCK_MIN + PURGE_MIN
                keep &= ~(in_c & (rel.to_numpy() >= lo) & (rel.to_numpy() < hi))
        m = pipeline().fit(X[keep], y[keep])
        scores.append(f1_score(y[test], m.predict(X[test]), average="macro"))
        print(f"  pli {k}: F1 macro = {scores[-1]:.3f}")
    return float(np.mean(scores)), float(np.std(scores))


c = critere()
print("Critere :", "RE-ENTRAINEMENT NECESSAIRE" if c["needs_retrain"] else "pas necessaire", "|", "; ".join(c["raisons"]) or "aucune raison")
print(f"  version du modele : {c['model_version']} ; accord Edge/Fog recent : {c['accord_edge_fog_recent']} ; derive recente : "
      + ", ".join(f"{d['sensor']}={d['baseline_shift']}" for d in c["derive_recente"]))
if not a.run:
    sys.exit(0)
if not (c["needs_retrain"] or a.force):
    sys.exit("Critere faux : rien a faire (utiliser --force pour une demonstration).")

df = pd.read_csv(ROOT / "04_Donnees" / "d2_propre.csv")
if a.extra_csv:
    ex = pd.read_csv(a.extra_csv)
    off = df["minute"].max() + 1000
    ex["minute"] = ex["minute"] + off if "minute" in ex.columns else np.arange(len(ex)) + off
    df = pd.concat([df, ex[df.columns.intersection(ex.columns)]], ignore_index=True)
    print(f"Donnees ajoutees : {len(ex)} lignes (total {len(df)})")
labels = sorted(df["class"].unique()); y = df["class"].map({c_: i for i, c_ in enumerate(labels)}).to_numpy()
f1m, f1s = (0.0, 0.0) if a.no_cv else cv_f1(df, y)
print(f"F1 macro (validation croisee purgee) : {f1m:.3f} ± {f1s:.3f}" if not a.no_cv else "Validation croisee sautee (F1 = 0)")
model = pipeline().fit(df[F].to_numpy(float), y)
tmp = Path(tempfile.gettempdir()) / "model_fog_retrain.joblib"
joblib.dump(model, tmp, compress=3)
r = subprocess.run([sys.executable, str(HERE / "register_model.py"), str(tmp), "--f1", f"{f1m:.4f}"], capture_output=True, text=True)
print(r.stdout.strip() or r.stderr.strip())
print("Le Fog charge la nouvelle version au prochain controle (MODEL_CHECK_S, 30 s) et publie la commande retenue sur l'Edge.")
