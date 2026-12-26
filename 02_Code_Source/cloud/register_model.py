"""Enregistre un modele Fog dans le registre du Cloud (versionnement).

    python register_model.py [chemin_model.joblib] [--f1 0.918]
Par defaut : ../ia/models/model_fog.joblib ; le F1 est lu dans ../ia/models/results.csv.
Chaque appel cree une nouvelle version (v1, v2, ...) et met a jour 'latest'.
"""
import argparse
import csv
import json
import shutil
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS = HERE / "models"
REG = MODELS / "registry.json"
ap = argparse.ArgumentParser()
ap.add_argument("model", nargs="?", default=str(HERE.parent / "ia" / "models" / "model_fog.joblib"))
ap.add_argument("--f1", type=float, default=None)
a = ap.parse_args()

src = Path(a.model)
if not src.exists():
    raise SystemExit(f"modele introuvable : {src}")
f1 = a.f1
if f1 is None:
    res = HERE.parent / "ia" / "models" / "results.csv"
    if res.exists():
        for r in csv.DictReader(res.open(encoding="utf-8")):
            if r["couche"] == "fog" and r["retenu"] == "True":
                f1 = float(r["f1_macro_moy"])
f1 = round(f1 if f1 is not None else 0.0, 4)

MODELS.mkdir(exist_ok=True)
reg = json.loads(REG.read_text(encoding="utf-8")) if REG.exists() else {"latest": None, "versions": []}
v = max([x["version"] for x in reg["versions"]], default=0) + 1
dst = MODELS / f"model_fog_v{v}.joblib"
shutil.copy2(src, dst)
shutil.copy2(src, MODELS / "model_fog_latest.joblib")
entry = {"version": v, "f1": f1, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "path": dst.name}
reg["versions"].append(entry)
reg["latest"] = entry
REG.write_text(json.dumps(reg, indent=2), encoding="utf-8")
print(f"Modele enregistre : version {v}, F1 macro {f1}")
