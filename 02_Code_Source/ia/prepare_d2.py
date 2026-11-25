import numpy as np
import pandas as pd
from pathlib import Path

RAW = "data/raw/Beef quality 4 classes.csv"
OUT = Path("04_Donnees")
EDGE = Path("02_Code_Source/edge")
SENSORS = ["mq2", "mq3", "mq4", "mq5", "mq135", "mq136", "mq137", "mq138"]
FEATS = SENSORS + ["temperature", "humidity"]
WIN, BLK, GAP, N_OUT, CHUNK = 5, 120, 12, 500, 20
OUT.mkdir(exist_ok=True)
EDGE.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(RAW)
df.columns = [c.strip().lower().replace("-", "").replace(" ", "_") for c in df.columns]
n0 = len(df)
df = df[(df.temperature > 0) & (df.humidity > 0)]
df = df[df.minutes < df.minutes.max()].reset_index(drop=True)
print("rows:", n0, "->", len(df))

raw = df[FEATS].astype("float64")
sm = raw.rolling(WIN, min_periods=1).mean()
y = (df["class"] - 1).astype(int)

blk = np.arange(len(df)) // BLK
role = np.full(len(df), "train", dtype=object)
role[blk % 5 == 2] = "val"
role[blk % 5 == 4] = "test"
held = pd.Series((role != "train").astype(int))
near = (held.rolling(2 * GAP + 1, center=True, min_periods=1).max() > 0).to_numpy()
role[(role == "train") & near] = "drop"

ho = np.where((role == "val") | (role == "test"))[0]
tr = np.where(role == "train")[0]
p = np.searchsorted(ho, tr)
d1 = np.abs(tr - ho[np.clip(p, 0, len(ho) - 1)])
d2 = np.abs(tr - ho[np.clip(p - 1, 0, len(ho) - 1)])
assert np.minimum(d1, d2).min() > GAP

trn = role == "train"
lo = sm[trn].quantile(0.01).to_numpy()
hi = sm[trn].quantile(0.99).to_numpy()
Xn = ((sm - lo) / (hi - lo + 1e-6)).clip(0, 1)

for name in ["train", "val", "test"]:
    m = role == name
    out = pd.concat([df.loc[m, ["sl_no", "minutes"]], Xn[m].round(5), y[m].rename("label")], axis=1)
    out.to_csv(OUT / f"d2_{name}.csv", index=False)


def arr(a):
    return ", ".join(f"{v:.5f}f" for v in a)


(EDGE / "scaler.h").write_text(
    "#pragma once\n#define NF 10\n"
    f"const float FEAT_MIN[NF] = {{{arr(lo)}}};\n"
    f"const float FEAT_MAX[NF] = {{{arr(hi)}}};\n")

te = np.where(role == "test")[0]
sel = te[np.linspace(0, len(te) - 1, N_OUT).astype(int)]
rows = ",\n".join("{" + arr(r) + "}" for r in Xn.iloc[sel].to_numpy())
(EDGE / "test_data.h").write_text(
    "#pragma once\n#include <Arduino.h>\n#include \"scaler.h\"\n"
    f"#define NS {N_OUT}\n"
    f"const float X_TEST[NS][NF] PROGMEM = {{\n{rows}\n}};\n"
    f"const uint8_t Y_TEST[NS] PROGMEM = {{{', '.join(map(str, y.iloc[sel]))}}};\n")

rp = np.concatenate([te[q:q + CHUNK] for q in np.linspace(0, len(te) - CHUNK, N_OUT // CHUNK).astype(int)])
rrows = ",\n".join("{" + arr(r) + "}" for r in raw.iloc[rp].to_numpy())
(EDGE / "replay_data.h").write_text(
    "#pragma once\n#include <Arduino.h>\n#include \"scaler.h\"\n"
    f"#define N_REPLAY {len(rp)}\n"
    f"const float REPLAY[N_REPLAY][NF] PROGMEM = {{\n{rrows}\n}};\n"
    f"const uint8_t REPLAY_Y[N_REPLAY] PROGMEM = {{{', '.join(map(str, y.iloc[rp]))}}};\n")

print(pd.crosstab(pd.Series(role, name="role"), y.rename("class")))
print("scaler lo:", np.round(lo, 1))
print("scaler hi:", np.round(hi, 1))
print("test rows:", len(te), "| test_data.h samples:", len(sel), "| replay samples:", len(rp))