
"""NoseGuard - noeud Edge EMULE en Python (option E du cahier des charges).

Sert a prouver la securite (mots de passe, ACL, TLS), a tester les coupures
du broker et a generer de la charge SANS Wokwi.

Chaque execution possede un session_id unique.
Chaque mesure possede un event_id unique.
"""

import argparse
import json
import os
import re
import ssl
import time
import uuid
from pathlib import Path

import paho.mqtt.client as mqtt


HERE = Path(__file__).resolve().parent
ENVF = HERE.parent / "fog" / ".env"

if ENVF.exists():
    for line in ENVF.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.strip().startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


PREFIX = "m2i2a/equipe07/"
NAMES = ["excellent", "bon", "acceptable", "deteriore"]


# ------------------------------------------------------------
# Arguments
# ------------------------------------------------------------

ap = argparse.ArgumentParser()

ap.add_argument("--host", default="localhost")
ap.add_argument("--port", type=int, default=1883)
ap.add_argument("--tls", action="store_true",
                help="TLS avec l'AC locale (CA_FILE)")
ap.add_argument("--user", default=os.environ.get("EDGE_USER", "edge07"))
ap.add_argument("--password", default=os.environ.get("EDGE_PASS", ""))
ap.add_argument("--box", default="box01")
ap.add_argument("--derive", action="append", default=[], metavar="CAPTEUR:DECALAGE",
                help="simule une derive : ajoute DECALAGE aux valeurs brutes du capteur (ex. MQ135:+300 ; repetable)")
ap.add_argument("--derive-from", type=int, default=0, help="numero de message a partir duquel la derive s'applique")
ap.add_argument("--n", type=int, default=0,
                help="nombre de messages (0 = sans fin)")
ap.add_argument("--interval", type=float, default=1.0,
                help="secondes entre deux messages")
ap.add_argument("--start", type=int, default=0,
                help="ligne de depart dans test_data.h")
ap.add_argument(
    "--data",
    default=str(HERE.parents[1] / "02_Code_Source" /
                "edge" / "test_data.h")
)

a = ap.parse_args()

NOMS = ["MQ2", "MQ3", "MQ4", "MQ5", "MQ135", "MQ136", "MQ137", "MQ138"]
DERIVE = {}
for spec in a.derive:
    try:
        nom, off = spec.split(":")
        DERIVE[NOMS.index(nom.strip().upper())] = float(off)
    except ValueError:
        raise SystemExit(f"--derive attendu sous la forme CAPTEUR:DECALAGE (capteurs : {', '.join(NOMS)}), recu : {spec}")


# ------------------------------------------------------------
# Chargement des donnees
# ------------------------------------------------------------

def load_test_data(path):
    txt = Path(path).read_text(encoding="utf-8")

    match_x = re.search(
        r"X_TEST\[.*?\]\s*PROGMEM\s*=\s*\{(.*?)\n\};",
        txt,
        re.S
    )

    match_y = re.search(
        r"Y_PC\[.*?\]\s*PROGMEM\s*=\s*\{(.*?)\};",
        txt,
        re.S
    )

    if not match_x or not match_y:
        raise ValueError("Tableaux X_TEST ou Y_PC introuvables")

    xs = match_x.group(1)

    X = [
        [float(v) for v in re.findall(r"(-?\d+\.\d+)f", row)]
        for row in re.findall(r"\{(.*?)\}", xs)
    ]

    YPC = [int(v) for v in re.findall(r"\d+", match_y.group(1))]

    if not X or len(X) != len(YPC):
        raise ValueError("Donnees X_TEST et Y_PC invalides")

    return X, YPC


X, YPC = load_test_data(a.data)

if a.start < 0:
    raise ValueError("--start doit etre positif ou nul")

if a.interval < 0:
    raise ValueError("--interval doit etre positif ou nul")

if a.n < 0:
    raise ValueError("--n doit etre positif ou nul")


# ------------------------------------------------------------
# Identifiants uniques
# ------------------------------------------------------------

session_id = str(uuid.uuid4())

print(
    f"[EMU] {len(X)} lignes rejouables, "
    f"publication sur {a.host}:{a.port} (TLS={a.tls})"
)
print(f"[EMU] Session : {session_id}")


# ------------------------------------------------------------
# Client MQTT
# ------------------------------------------------------------

state = {
    "connected": False,
    "rc": None
}

cl = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id=f"noseguard-emu-{a.box}-{os.getpid()}"
)

cl.username_pw_set(a.user, a.password or None)

if a.tls:
    cl.tls_set(
        ca_certs=os.environ.get("CA_FILE") or None,
        tls_version=ssl.PROTOCOL_TLS_CLIENT
    )

cl.will_set(
    PREFIX + f"edge/{a.box}/status",
    json.dumps({"online": False}),
    qos=0,
    retain=True
)


def on_connect(c, ud, flags, rc, props=None):
    state["rc"] = rc
    state["connected"] = (rc == 0)

    print(f"[EMU] CONNACK : {rc}")

    if rc == 0:
        c.publish(
            PREFIX + f"edge/{a.box}/status",
            json.dumps({"online": True}),
            qos=0,
            retain=True
        )

        c.subscribe(PREFIX + "edge/commande/#", 1)


def on_message(c, ud, msg):
    print(
        f"[EMU] commande recue sur {msg.topic}: "
        f"{msg.payload.decode()}"
    )


cl.on_connect = on_connect
cl.on_message = on_message

cl.on_disconnect = lambda c, ud, flags, rc, props=None: print(
    f"[EMU] deconnecte ({rc}), reconnexion automatique"
)

cl.reconnect_delay_set(1, 2)


# ------------------------------------------------------------
# Connexion
# ------------------------------------------------------------

cl.connect(a.host, a.port, keepalive=20)
cl.loop_start()

t0 = time.time()

while state["rc"] is None and time.time() - t0 < 8:
    time.sleep(0.1)

if not state["connected"]:
    cl.loop_stop()
    raise SystemExit(
        f"[EMU] connexion refusee ou impossible (rc={state['rc']})"
    )


# ------------------------------------------------------------
# Publication des mesures
# ------------------------------------------------------------

seq = 0
prev = None
t_start = time.time()

try:
    while a.n == 0 or seq < a.n:

        row = (a.start + seq) % len(X)
        v = X[row]
        cls = YPC[row]

        # Identifiant unique pour chaque mesure
        mq_values = [int(round(q)) for q in v[:8]]
        if DERIVE and seq >= a.derive_from:                     # derive simulee (tache 6.4)
            for j, off in DERIVE.items():
                mq_values[j] = max(0, int(round(mq_values[j] + off)))
            if seq == a.derive_from:
                print(f"[EMU] DERIVE appliquee des seq={seq} : {a.derive}")
        event_id = str(uuid.uuid4())

        msg = {
            "event_id": event_id,
            "session_id": session_id,

            "box": a.box,
            "seq": seq,
            "row": row,

            "ts_ms": int((time.time() - t_start) * 1000),

            "cls": cls,
            "label": NAMES[cls],
            "t_inf_us": 40,

            "mq": mq_values,
            "temp": round(v[8], 1),
            "hum": round(v[9], 1),

            "dht_t": 31.5,
            "dht_h": 75.0
        }

        payload = json.dumps(msg, separators=(",", ":"))

        result = cl.publish(
            PREFIX + f"edge/{a.box}/inference",
            payload,
            qos=0
        )

        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            print(f"[EMU] Erreur publication seq={seq}")

        # Alerte locale
        if cls == 3 and prev != 3:
            alert = {
                "box": a.box,
                "session_id": session_id,
                "seq": seq,
                "cls": 3,
                "label": "deteriore"
            }

            cl.publish(
                PREFIX + "edge/alerte",
                json.dumps(alert),
                qos=1
            )

            print(f"[EMU] ALERTE seq={seq}")

        prev = cls

        print(
            f"[EMU] seq={seq} "
            f"ligne={row} "
            f"classe={NAMES[cls]} "
            f"event_id={event_id}"
        )

        seq += 1
        time.sleep(a.interval)

except KeyboardInterrupt:
    print("\n[EMU] Arret demande")


# ------------------------------------------------------------
# Deconnexion
# ------------------------------------------------------------

time.sleep(0.5)

cl.publish(
    PREFIX + f"edge/{a.box}/status",
    json.dumps({"online": False}),
    qos=0,
    retain=True
)

time.sleep(0.3)

cl.loop_stop()
cl.disconnect()

print(f"[EMU] Session terminee : {session_id}")
print(f"[EMU] {seq} messages envoyes")
