import pandas as pd
df = pd.read_csv("data/raw/Beef quality 4 classes.csv")
df.columns = [c.strip().lower().replace("-", "").replace(" ", "_") for c in df.columns]
S = ["mq2","mq3","mq4","mq5","mq135","mq136","mq137","mq138"]
print(df.columns.tolist())
print("zeros per column:")
print((df[S + ["temperature", "humidity"]] == 0).sum())
bad = df[(df.temperature == 0) | (df.humidity == 0)]
print("temp/humidity zero rows:")
print(bad[["sl_no", "minutes", "temperature", "humidity", "class"]].to_string())
for c in S:
    z = df[df[c] == 0]
    if len(z):
        print(c, "zeros:", len(z), "minutes:", z.minutes.min(), "-", z.minutes.max(),
              "classes:", z["class"].unique().tolist(), "sl_no sample:", z.sl_no.head(5).tolist())
per_min = df.groupby("minutes").size()
print("rows per minute:")
print(per_min.value_counts().sort_index())
print("last minute:", per_min.index[-1], "rows:", per_min.iloc[-1])
print(df.groupby("class").agg(rows=("sl_no", "count"), min_minute=("minutes", "min"),
      max_minute=("minutes", "max"), tvc_min=("tvc", "min"), tvc_max=("tvc", "max")))
print("class monotone:", df["class"].is_monotonic_increasing,
      "| sl_no sequential:", bool((df.sl_no.diff().dropna() == 1).all()))
print("mean of first 5 minutes:")
print(df[df.minutes <= 5].groupby("minutes")[S].mean().round(0))