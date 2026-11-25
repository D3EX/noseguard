from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, f1_score, recall_score
from sklearn.tree import DecisionTreeClassifier

DATA = Path("04_Donnees")
MODELS = Path("02_Code_Source/ia/models")
EDGE = Path("02_Code_Source/edge")
MODELS.mkdir(exist_ok=True)
FEATS = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138", "temperature", "humidity"]
GAS = FEATS[:8]
DET = 3

tr = pd.read_csv(DATA / "d2_train.csv")
va = pd.read_csv(DATA / "d2_val.csv")
te = pd.read_csv(DATA / "d2_test.csv")


def score(model, df, cols):
    p = model.predict(df[cols])
    y = df["label"]
    return {
        "acc": accuracy_score(y, p),
        "f1_macro": f1_score(y, p, average="macro"),
        "recall_det": recall_score(y, p, labels=[DET], average=None)[0],
    }


def make_models():
    m = {
        "baseline_logreg": LogisticRegression(max_iter=3000, class_weight="balanced"),
        "decision_tree": DecisionTreeClassifier(max_depth=6, class_weight="balanced", random_state=0),
        "random_forest": RandomForestClassifier(n_estimators=100, max_depth=12, class_weight="balanced", n_jobs=-1, random_state=0),
        "edge_rf_8x6": RandomForestClassifier(n_estimators=8, max_depth=6, class_weight="balanced", random_state=0),
    }
    try:
        from xgboost import XGBClassifier
        m["xgboost"] = XGBClassifier(n_estimators=200, max_depth=4, learning_rate=0.1, n_jobs=-1, random_state=0)
    except ImportError:
        print("xgboost not installed, skipped")
    return m


rows = []
fitted = {}
for name, model in make_models().items():
    model.fit(tr[FEATS], tr["label"])
    fitted[name] = model
    for split, df in [("val", va), ("test", te)]:
        rows.append({"model": name, "features": "all10", "split": split, **score(model, df, FEATS)})

for name, model in make_models().items():
    if name in ("random_forest", "edge_rf_8x6", "baseline_logreg"):
        model.fit(tr[GAS], tr["label"])
        rows.append({"model": name, "features": "gas8_only", "split": "test", **score(model, te, GAS)})

res = pd.DataFrame(rows).round(4)
res.to_csv(MODELS / "results.csv", index=False)
print(res.to_string(index=False))

fog_candidates = [n for n in ("random_forest", "xgboost") if n in fitted]
best = max(fog_candidates, key=lambda n: f1_score(va["label"], fitted[n].predict(va[FEATS]), average="macro"))
joblib.dump(fitted[best], MODELS / "model_fog.joblib", compress=3)
size_fog = (MODELS / "model_fog.joblib").stat().st_size / 1024
print(f"\nFog model: {best}, file size {size_fog:.0f} KB")

edge = fitted["edge_rf_8x6"]
f1_fog = f1_score(te["label"], fitted[best].predict(te[FEATS]), average="macro")
f1_edge = f1_score(te["label"], edge.predict(te[FEATS]), average="macro")
print(f"Test F1 macro: fog={f1_fog:.4f} edge={f1_edge:.4f} loss={f1_fog - f1_edge:.4f}")
print("Edge confusion matrix on test (rows=true, cols=pred):")
print(confusion_matrix(te["label"], edge.predict(te[FEATS])))

try:
    from micromlgen import port
    code = port(edge)
    (EDGE / "model.h").write_text(code)
    print(f"model.h written: {len(code) / 1024:.1f} KB source")
except Exception as e:
    print("micromlgen export failed:", e)

idx = np.linspace(0, len(te) - 1, 500).astype(int)
sub = te.iloc[idx]
pd.DataFrame({"i": range(500), "pred": edge.predict(sub[FEATS]), "truth": sub["label"].to_numpy()}).to_csv(MODELS / "pc_pred_test_data.csv", index=False)
print("pc_pred_test_data.csv written")