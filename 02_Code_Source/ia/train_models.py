"""
NoseGuard - T15 / T16 : baseline, modele avance (Fog) et modele compact (Edge).

A lancer depuis la racine du depot :
    python 02_Code_Source/ia/train_models.py

Entree   : 04_Donnees/d2_propre.csv (nettoye par preparation_d2.ipynb, ordre temporel)
Sorties  : 02_Code_Source/ia/models/
              results.csv            moyenne +/- ecart-type par modele (validation croisee)
              results_par_pli.csv    scores de chaque pli
              confusion_<modele>.csv matrice de confusion cumulee sur les plis
              model_fog.joblib       pipeline Fog (accepte les valeurs BRUTES)
              baseline.joblib
              pc_pred_test_data.csv  reference PC pour la concordance PC / ESP32
              labels.json
           02_Code_Source/edge/scaler.h, model.h, test_data.h
           04_Donnees/scaler.json, 04_Donnees/sorties/plis.png

Protocole d'evaluation : validation croisee par blocs temporels, purgee.
- Dans D2 la classe est definie par la duree de stockage : les classes se
  suivent dans le temps et les mesures voisines sont tres correlees.
- Un decoupage unique train/val/test donne des scores qui varient de 0,78 a 1,00
  selon la seule position des blocs (peu de blocs par classe). On fait donc :
    * chaque classe est coupee en blocs de 15 min ;
    * les blocs sont repartis sur 5 plis a tour de role (chaque pli couvre
      toute la duree de chaque classe) ;
    * purge : les mesures d'entrainement a moins de 5 min d'un bloc de test
      sont retirees de l'entrainement du pli.
- On rapporte moyenne +/- ecart-type sur les 5 plis ; la selection des modeles
  se fait sur ces moyennes. Le scaler est reajuste dans chaque pli (pas de fuite).
- Les modeles exportes sont ensuite reentraines sur toutes les donnees.
"""
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.base import clone
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix, f1_score, recall_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.tree import DecisionTreeClassifier

try:
    from micromlgen import port
except ImportError:
    sys.exit("micromlgen manquant : pip install micromlgen")

# --------------------------------------------------------------------------- parametres
ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "04_Donnees"
EDGE = ROOT / "02_Code_Source" / "edge"
OUT = ROOT / "02_Code_Source" / "ia" / "models"
OUT.mkdir(parents=True, exist_ok=True)
(DATA / "sorties").mkdir(parents=True, exist_ok=True)

FEATURES = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138",
            "temperature", "humidity"]
CLASS_NAMES = {1: "excellent", 2: "bon", 3: "acceptable", 4: "deteriore"}
SEED = 42
K = 5               # plis
BLOCK_MIN = 15      # taille d'un bloc (minutes)
PURGE_MIN = 5       # tampon retire de l'entrainement autour des blocs de test
NS_EDGE = 500       # echantillons rejoues sur l'ESP32
H1_MAX_GAP = 0.05
H1_MIN_RECALL = 0.90
FOG_MIN_GAIN = 0.03

# --------------------------------------------------------------------------- donnees
src = DATA / "d2_propre.csv"
if not src.exists():
    sys.exit(f"Fichier introuvable : {src}")
df = pd.read_csv(src).reset_index(drop=True)
for col in FEATURES + ["class", "minute"]:
    if col not in df.columns:
        sys.exit(f"Colonne '{col}' absente de d2_propre.csv : {list(df.columns)}")

X_raw = df[FEATURES].to_numpy(dtype=np.float64)
labels = sorted(df["class"].unique())
cls_to_id = {c: i for i, c in enumerate(labels)}
y = df["class"].map(cls_to_id).to_numpy()
DET = cls_to_id[4]
classmap = {i: CLASS_NAMES.get(c, str(c)) for c, i in cls_to_id.items()}

# --------------------------------------------------------------------------- plis
rel_min = df["minute"] - df.groupby("class")["minute"].transform("min")
block = (rel_min // BLOCK_MIN).astype(int)
fold = (block % K).to_numpy()


def fold_indices(k):
    test = np.where(fold == k)[0]
    keep = np.ones(len(df), dtype=bool)
    keep[test] = False
    for c in labels:  # purge : meme classe, a moins de PURGE_MIN d'un bloc de test
        in_c = (df["class"] == c).to_numpy()
        t_blocks = np.unique(block[in_c & (fold == k)])
        r = rel_min.to_numpy()
        for b in t_blocks:
            lo, hi = b * BLOCK_MIN - PURGE_MIN, (b + 1) * BLOCK_MIN + PURGE_MIN
            keep &= ~(in_c & (r >= lo) & (r < hi))
    return np.where(keep)[0], test


FOLDS = [fold_indices(k) for k in range(K)]
print(f"Validation croisee : {K} plis, blocs de {BLOCK_MIN} min, purge {PURGE_MIN} min")
for k, (tr, te) in enumerate(FOLDS):
    counts = np.bincount(y[te], minlength=len(labels))
    print(f"  pli {k}: train {len(tr):5d}  test {len(te):5d}  "
          + " ".join(f"{classmap[i][:4]}={n}" for i, n in enumerate(counts)))

# --------------------------------------------------------------------------- modeles
def lr():
    return LogisticRegression(max_iter=3000, class_weight="balanced", random_state=SEED)


CANDIDATES = {"baseline": {"LogisticRegression": lr()},
              "fog": {"RandomForest_300": RandomForestClassifier(
                          n_estimators=300, class_weight="balanced", n_jobs=-1, random_state=SEED),
                      "HistGradientBoosting": HistGradientBoostingClassifier(
                          class_weight="balanced", random_state=SEED)},
              "edge": {}}
for d in (4, 6, 8):
    CANDIDATES["edge"][f"DecisionTree_d{d}"] = DecisionTreeClassifier(
        max_depth=d, class_weight="balanced", random_state=SEED)
for n in (5, 10):
    for d in (4, 6):
        CANDIDATES["edge"][f"RandomForest_{n}x_d{d}"] = RandomForestClassifier(
            n_estimators=n, max_depth=d, class_weight="balanced", n_jobs=-1, random_state=SEED)


def n_nodes(m):
    if hasattr(m, "estimators_"):
        return int(sum(e.tree_.node_count for e in m.estimators_))
    if hasattr(m, "tree_"):
        return int(m.tree_.node_count)
    return None


# --------------------------------------------------------------------------- validation croisee
per_fold, summary, conf = [], [], {}
print("\nScores par modele (moyenne +/- ecart-type sur les plis) :")
for layer, models in CANDIDATES.items():
    for name, proto in models.items():
        f1s, recs, cm = [], [], np.zeros((len(labels), len(labels)), dtype=int)
        for k, (tr, te) in enumerate(FOLDS):
            sc = StandardScaler().fit(X_raw[tr])
            m = clone(proto).fit(sc.transform(X_raw[tr]).astype(np.float32), y[tr])
            p = m.predict(sc.transform(X_raw[te]).astype(np.float32))
            f1 = f1_score(y[te], p, average="macro")
            rec = recall_score(y[te], p, labels=[DET], average="macro", zero_division=0)
            f1s.append(f1); recs.append(rec)
            cm += confusion_matrix(y[te], p, labels=range(len(labels)))
            per_fold.append({"couche": layer, "modele": name, "pli": k,
                             "f1_macro": round(f1, 4), "rappel_det": round(rec, 4)})
        conf[name] = cm
        summary.append({"couche": layer, "modele": name,
                        "f1_macro_moy": np.mean(f1s), "f1_macro_std": np.std(f1s),
                        "rappel_det_moy": np.mean(recs), "rappel_det_std": np.std(recs),
                        "f1_min": np.min(f1s), "noeuds": n_nodes(m)})
        print(f"  {layer:8s} {name:22s} F1 = {np.mean(f1s):.3f} +/- {np.std(f1s):.3f}"
              f"   rappel det = {np.mean(recs):.3f} +/- {np.std(recs):.3f}"
              f"   noeuds = {n_nodes(m)}")

res = pd.DataFrame(summary)
folds_df = pd.DataFrame(per_fold)

# --------------------------------------------------------------------------- selection
fog_row = res[res.couche == "fog"].sort_values("f1_macro_moy").iloc[-1]
edge_res = res[res.couche == "edge"]
best = edge_res.f1_macro_moy.max()
edge_row = edge_res[edge_res.f1_macro_moy >= best - 0.01].sort_values("noeuds").iloc[0]
base_row = res[res.couche == "baseline"].iloc[0]
res["retenu"] = res.modele.isin([fog_row.modele, edge_row.modele, base_row.modele])
print(f"\nRetenus : Fog = {fog_row.modele} | Edge = {edge_row.modele} "
      "(le plus petit a 0,01 du meilleur F1)")

for name in (base_row.modele, fog_row.modele, edge_row.modele):
    pd.DataFrame(conf[name], index=[f"vrai_{classmap[i]}" for i in range(len(labels))],
                 columns=[f"pred_{classmap[i]}" for i in range(len(labels))]) \
        .to_csv(OUT / f"confusion_{name}.csv")
    print(f"\n  Confusion cumulee {name} (lignes = vrai) :")
    for i, line in enumerate(conf[name]):
        print(f"    {classmap[i]:10s}" + "".join(f"{v:7d}" for v in line))


def fold_scores(name):
    return folds_df[folds_df.modele == name].sort_values("pli")


f_fog = fold_scores(fog_row.modele).f1_macro.to_numpy()
f_edge = fold_scores(edge_row.modele).f1_macro.to_numpy()
f_base = fold_scores(base_row.modele).f1_macro.to_numpy()

# --------------------------------------------------------------------------- modeles finaux
scaler = StandardScaler().fit(X_raw)
MEAN, SCALE = scaler.mean_, scaler.scale_
X = scaler.transform(X_raw).astype(np.float32)

fog = clone(CANDIDATES["fog"][fog_row.modele]).fit(X, y)
edge = clone(CANDIDATES["edge"][edge_row.modele]).fit(X, y)
base = clone(CANDIDATES["baseline"][base_row.modele]).fit(X, y)

fog_pipe = Pipeline([("scaler", scaler), ("clf", fog)])
joblib.dump(fog_pipe, OUT / "model_fog.joblib", compress=3)
joblib.dump(Pipeline([("scaler", scaler), ("clf", base)]), OUT / "baseline.joblib", compress=3)


def latency_us(m, reps=200):
    x = X[:1]
    m.predict(x)
    t = time.perf_counter()
    for _ in range(reps):
        m.predict(x)
    return (time.perf_counter() - t) / reps * 1e6


res["latence_pc_us"] = None
for name, m in ((fog_row.modele, fog), (edge_row.modele, edge), (base_row.modele, base)):
    res.loc[res.modele == name, "latence_pc_us"] = round(latency_us(m), 1)

# scaler.h / scaler.json (memes noms qu'avant : le firmware ne change pas)
def c_array(vals):
    rows = [", ".join(f"{v:.6f}f" for v in vals[i:i + 4]) for i in range(0, len(vals), 4)]
    return "{\n  " + ",\n  ".join(rows) + ",\n}"


(EDGE / "scaler.h").write_text("\n".join([
    "#pragma once",
    "// Genere par 02_Code_Source/ia/train_models.py - StandardScaler (toutes les donnees)",
    "// Normalisation : x_norm = (x - SCALER_MEAN[i]) / SCALER_SCALE[i]",
    f"const int N_FEATURES = {len(FEATURES)};",
    "const char* FEATURE_NAMES[] = {" + ", ".join(f'"{f}"' for f in FEATURES) + "};",
    "", f"const float SCALER_MEAN[] = {c_array(MEAN)};",
    "", f"const float SCALER_SCALE[] = {c_array(SCALE)};", ""]), encoding="utf-8")
(DATA / "scaler.json").write_text(json.dumps(
    {"type": "StandardScaler", "features": FEATURES,
     "mean": MEAN.tolist(), "scale": SCALE.tolist()}, indent=2), encoding="utf-8")

# model.h
header = ("// Genere par 02_Code_Source/ia/train_models.py - ne pas modifier a la main\n"
          f"// Modele : {edge_row.modele} | entrees : {len(FEATURES)} variables normalisees "
          "avec scaler.h, ordre FEATURE_NAMES\n"
          f"// Sortie : indice de classe {classmap}\n")
(EDGE / "model.h").write_text(header + port(edge, classmap=classmap), encoding="utf-8")
model_h_kb = (EDGE / "model.h").stat().st_size / 1024

# test_data.h : 500 mesures BRUTES reparties sur tout le jeu (concordance PC / ESP32).
# Le modele exporte a vu ces mesures : elles servent a verifier que l'ESP32 donne
# les MEMES predictions que le PC, pas a mesurer la generalisation (= validation croisee).
idx = np.unique(np.linspace(0, len(df) - 1, NS_EDGE).round().astype(int))
# Reference PC calculee comme sur l'ESP32 : float32, normalisation puis arbre
x32 = ((X_raw[idx].astype(np.float32) - MEAN.astype(np.float32)) / SCALE.astype(np.float32))
y_pc = edge.predict(x32)
lines = ["// Genere par 02_Code_Source/ia/train_models.py - ne pas modifier a la main",
         "// Valeurs BRUTES : normaliser avec scaler.h avant clf.predict().",
         "// Usage : concordance PC / ESP32 (cible 100 %) et mesure de latence.",
         "#pragma once",
         f"#define TEST_NS {len(idx)}",
         f"#define TEST_NF {len(FEATURES)}",
         "const float X_TEST[TEST_NS][TEST_NF] PROGMEM = {"]
lines += ["  {" + ", ".join(f"{v:.4f}f" for v in X_raw[i]) + "}," for i in idx]
lines += ["};", "const uint8_t Y_TEST[TEST_NS] PROGMEM = {",
          "  " + ", ".join(str(int(v)) for v in y[idx]), "};",
          "// Predictions du meme modele calculees sur PC (reference de concordance)",
          "const uint8_t Y_PC[TEST_NS] PROGMEM = {",
          "  " + ", ".join(str(int(v)) for v in y_pc), "};", ""]
(EDGE / "test_data.h").write_text("\n".join(lines), encoding="utf-8")

pd.DataFrame({"i": range(len(idx)), "y_true": y[idx], "y_pred_edge_pc": y_pc}) \
    .to_csv(OUT / "pc_pred_test_data.csv", index=False)

res.loc[res.modele == edge_row.modele, "taille_source_ko"] = round(model_h_kb, 1)
res.loc[res.modele == fog_row.modele, "taille_source_ko"] = round(
    (OUT / "model_fog.joblib").stat().st_size / 1024, 1)
res.round(4).to_csv(OUT / "results.csv", index=False)
folds_df.to_csv(OUT / "results_par_pli.csv", index=False)
(OUT / "labels.json").write_text(json.dumps(
    {"classes": classmap, "deteriore": DET, "features": FEATURES}, indent=2), encoding="utf-8")

# Figure : repartition des plis dans le temps
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(11, 2.4))
    sc_ = ax.scatter(df["minute"], df["class"], c=fold, cmap="tab10", s=2, vmin=0, vmax=9)
    ax.set_xlabel("minute de stockage")
    ax.set_ylabel("classe")
    ax.set_yticks(labels)
    ax.set_title(f"Plis de validation croisee : blocs de {BLOCK_MIN} min, "
                 f"{K} plis, purge {PURGE_MIN} min")
    fig.tight_layout()
    fig.savefig(DATA / "sorties" / "plis.png", dpi=150)
except ImportError:
    pass

# --------------------------------------------------------------------------- criteres
print("\nCriteres de la fiche projet (moyennes sur les plis) :")
gain = f_fog - f_base
gap = f_fog - f_edge
print(f"  Fog - baseline >= {FOG_MIN_GAIN} : {gain.mean():+.3f} (par pli : "
      f"{', '.join(f'{v:+.3f}' for v in gain)}) -> "
      f"{'OK' if gain.mean() >= FOG_MIN_GAIN else 'NON'}")
print(f"  H1 ecart Fog - Edge <= {H1_MAX_GAP} : {gap.mean():+.3f} (par pli : "
      f"{', '.join(f'{v:+.3f}' for v in gap)}) -> "
      f"{'OK' if gap.mean() <= H1_MAX_GAP else 'NON'}")
print(f"  H1 rappel det Edge >= {H1_MIN_RECALL} : {edge_row.rappel_det_moy:.3f} -> "
      f"{'OK' if edge_row.rappel_det_moy >= H1_MIN_RECALL else 'NON'}")
print(f"  model.h : {model_h_kb:.1f} Ko de source (taille reelle = compilation Wokwi)")
print(f"\nFichiers ecrits dans {OUT.relative_to(ROOT)} et {EDGE.relative_to(ROOT)}")
