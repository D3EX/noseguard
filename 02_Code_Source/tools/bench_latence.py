"""NoseGuard - banc de mesure de latence (tache 7.1) : scenarios S2 (Fog) et S1 (Cloud).

  S2 : le noeud emule publie une mesure sur le broker local ; le Fog classe et republie sur
       fog/resultats ; on mesure le temps publication -> reception du resultat (aller-retour vu de l'Edge).
  S1 : POST de la mesure brute sur l'API Cloud /api/inferer ; temps requete -> reponse.
Pre-requis : broker, Cloud (modele enregistre) et fog_bridge.py en marche (pour S2). Tout tourne sur le meme PC :
ces latences n'incluent AUCUN delai Internet reel (limite a declarer). Resultats etiquetes [M].
Les mesures de test sont ajoutees a la base du Fog sous le noeud 'bench01'.

    python bench_latence.py --scenario both --n 100        -> ../../results/latency.csv
Identifiants lus dans ../fog/.env (EDGE_USER/EDGE_PASS) ; X-API-Key via CLOUD_API_KEY si defini.
"""
import argparse, csv, json, os, re, statistics, threading, time, uuid
from pathlib import Path
import paho.mqtt.client as mqtt
import requests

HERE = Path(__file__).resolve().parent
ENVF = HERE.parent / "fog" / ".env"
if ENVF.exists():
    for line in ENVF.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

P = "m2i2a/equipe07/"
ap = argparse.ArgumentParser()
ap.add_argument("--scenario", choices=["s1", "s2", "both"], default="both")
ap.add_argument("--n", type=int, default=100, help="repetitions par scenario (>= 100 demande par le guide)")
ap.add_argument("--host", default="localhost")
ap.add_argument("--port", type=int, default=1883)
ap.add_argument("--cloud", default=os.environ.get("CLOUD_URL", "http://localhost:8000"))   # essayer http://127.0.0.1:8000 si les temps sont longs sous Windows
ap.add_argument("--pause", type=float, default=0.05, help="secondes entre deux repetitions")
ap.add_argument("--timeout", type=float, default=5.0)
ap.add_argument("--warmup", type=int, default=5, help="mesures d'echauffement ecartees (chargement du modele, connexions)")
ap.add_argument("--data", default=str(HERE.parents[1] / "02_Code_Source" / "edge" / "test_data.h"))
ap.add_argument("--out", default=str(HERE.parents[1] / "results" / "latency.csv"))
a = ap.parse_args()


def load_test_data(path):
    txt = Path(path).read_text(encoding="utf-8")
    xs = re.search(r"X_TEST\[.*?\]\s*PROGMEM\s*=\s*\{(.*?)\n\};", txt, re.S).group(1)
    X = [[float(v) for v in re.findall(r"(-?\d+\.\d+)f", row)] for row in re.findall(r"\{(.*?)\}", xs)]
    yp = re.search(r"Y_PC\[.*?\]\s*PROGMEM\s*=\s*\{(.*?)\};", txt, re.S).group(1)
    return X, [int(v) for v in re.findall(r"\d+", yp)]


X, YPC = load_test_data(a.data)
rows = []


def bench_s2():
    got, ev = {}, threading.Event()
    cl = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"bench-{uuid.uuid4().hex[:8]}")
    cl.username_pw_set(os.environ.get("EDGE_USER", "edge07"), os.environ.get("EDGE_PASS") or None)

    def on_msg(c, ud, m):
        t = time.perf_counter()
        try:
            d = json.loads(m.payload)
        except ValueError:
            return
        if d.get("box") == "bench01":
            got[d.get("seq")] = (t, d)
            ev.set()
    cl.on_message = on_msg
    cl.connect(a.host, a.port, 30)
    cl.loop_start()
    cl.subscribe(P + "fog/resultats", 1)
    time.sleep(0.8)
    session = "bench-" + uuid.uuid4().hex[:8]
    lost = 0
    for i in range(a.n + a.warmup):                    # les `warmup` premieres mesures ne sont pas comptees
        k = i % len(X)
        v = X[k]
        msg = {"box": "bench01", "session_id": session, "event_id": f"{session}-{i}", "seq": i, "row": k,
               "ts_ms": int(time.time() * 1000) % 10**9, "cls": YPC[k], "mq": [int(round(q)) for q in v[:8]],
               "temp": round(v[8], 1), "hum": round(v[9], 1)}
        ev.clear()
        t0 = time.perf_counter()
        cl.publish(P + "edge/bench01/inference", json.dumps(msg, separators=(",", ":")), qos=0)
        deadline = t0 + a.timeout
        while i not in got and time.perf_counter() < deadline:
            ev.wait(0.01)
        if i in got:
            if i >= a.warmup:
                rows.append(("S2_fog", i - a.warmup, (got[i][0] - t0) * 1000.0))
            elif i == 0:
                print(f"  (echauffement S2 : premiere reponse en {(got[i][0] - t0) * 1000.0:.0f} ms, ecartee)")
        elif i >= a.warmup:
            lost += 1
        time.sleep(a.pause)
    cl.loop_stop(); cl.disconnect()
    return lost


def bench_s1():
    s = requests.Session()
    h = {"Content-Type": "application/json"}
    if os.environ.get("CLOUD_API_KEY"):
        h["X-API-Key"] = os.environ["CLOUD_API_KEY"]
    lost = 0
    for i in range(a.n + a.warmup):
        k = i % len(X)
        v = X[k]
        body = {"mq": [int(round(q)) for q in v[:8]], "temp": round(v[8], 1), "hum": round(v[9], 1)}
        t0 = time.perf_counter()
        try:
            r = s.post(a.cloud.rstrip("/") + "/api/inferer", json=body, headers=h, timeout=a.timeout)
            r.raise_for_status()
            dt = (time.perf_counter() - t0) * 1000.0
            if i >= a.warmup:
                rows.append(("S1_cloud", i - a.warmup, dt))
            elif i == 0:
                print(f"  (echauffement S1 : premiere reponse en {dt:.0f} ms, ecartee)")
        except requests.RequestException:
            if i >= a.warmup:
                lost += 1
        time.sleep(a.pause)
    return lost


def resume(name):
    v = sorted(r[2] for r in rows if r[0] == name)
    if not v:
        print(f"{name}: aucune mesure"); return
    p95 = v[min(len(v) - 1, int(0.95 * len(v)))]
    print(f"{name:9s} N={len(v):3d}  moyenne={statistics.mean(v):7.2f} ms  ecart-type={statistics.pstdev(v):6.2f}  "
          f"mediane={statistics.median(v):7.2f}  p95={p95:7.2f}  min={v[0]:6.2f}  max={v[-1]:7.2f}   [M]")


perdus = {}
if a.scenario in ("s2", "both"):
    perdus["S2_fog"] = bench_s2()
if a.scenario in ("s1", "both"):
    perdus["S1_cloud"] = bench_s1()
Path(a.out).parent.mkdir(parents=True, exist_ok=True)
with open(a.out, "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f); w.writerow(["scenario", "rep", "latency_ms"]); w.writerows(rows)
print(f"Resultats bruts : {a.out}")
for n in ("S2_fog", "S1_cloud"):
    if n in perdus:
        resume(n); print(f"          sans reponse (perdus/timeout) : {perdus[n]} / {a.n}")
