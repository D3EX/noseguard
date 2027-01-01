"""NoseGuard : precision des 3 modeles, meme protocole que train_models.py.
Ne modifie AUCUN fichier : lit d2_propre.csv et affiche les resultats.
A placer dans 02_Code_Source/ia/ puis lancer : python 02_Code_Source/ia/precision.py
"""
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score, precision_score, recall_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138",
            "temperature", "humidity"]
SEED, K, BLOCK_MIN, PURGE_MIN = 42, 5, 15, 5

df = pd.read_csv(ROOT / "04_Donnees" / "d2_propre.csv").reset_index(drop=True)
X = df[FEATURES].to_numpy(dtype=np.float64)
labels = sorted(df["class"].unique())
y = df["class"].map({c: i for i, c in enumerate(labels)}).to_numpy()
DET = labels.index(4)

rel = df["minute"] - df.groupby("class")["minute"].transform("min")
block = (rel // BLOCK_MIN).astype(int)
fold = (block % K).to_numpy()


def split(k):
    test = np.where(fold == k)[0]
    keep = np.ones(len(df), dtype=bool)
    keep[test] = False
    for c in labels:
        in_c = (df["class"] == c).to_numpy()
        for b in np.unique(block[in_c & (fold == k)]):
            lo, hi = b * BLOCK_MIN - PURGE_MIN, (b + 1) * BLOCK_MIN + PURGE_MIN
            keep &= ~(in_c & (rel.to_numpy() >= lo) & (rel.to_numpy() < hi))
    return np.where(keep)[0], test


MODELS = {
    "Regression logistique": lambda: LogisticRegression(
        max_iter=3000, class_weight="balanced", random_state=SEED),
    "Foret 300 arbres (Fog)": lambda: RandomForestClassifier(
        n_estimators=300, class_weight="balanced", n_jobs=-1, random_state=SEED),
    "Foret 5 arbres prof. 6 (Edge)": lambda: RandomForestClassifier(
        n_estimators=5, max_depth=6, class_weight="balanced", n_jobs=-1,
        random_state=SEED),
}

for name, make in MODELS.items():
    scores = []
    for k in range(K):
        tr, te = split(k)
        sc = StandardScaler().fit(X[tr])
        m = make().fit(sc.transform(X[tr]).astype(np.float32), y[tr])
        p = m.predict(sc.transform(X[te]).astype(np.float32))
        scores.append([
            precision_score(y[te], p, average="macro", zero_division=0),
            precision_score(y[te], p, labels=[DET], average="macro", zero_division=0),
            recall_score(y[te], p, labels=[DET], average="macro", zero_division=0),
            f1_score(y[te], p, average="macro"),
        ])
    mean, std = np.mean(scores, axis=0), np.std(scores, axis=0)
    print(f"\n{name}")
    for i, title in enumerate(["Precision macro", "Precision deteriore",
                               "Rappel deteriore", "F1 macro"]):
        print(f"  {title:20s} {mean[i]:.3f} +/- {std[i]:.3f}")
