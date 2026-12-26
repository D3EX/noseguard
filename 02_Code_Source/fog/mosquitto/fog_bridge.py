
"""
NoseGuard - service d'inference du Fog (taches 4.2, 5.1 et liaison Edge -> Fog).

Role :
  1. s'abonne aux mesures de l'Edge sur le broker SOURCE ;
  2. applique le modele Fog ;
  3. stocke les mesures dans SQLite avec sent_cloud ;
  4. republie le resultat sur le Mosquitto LOCAL ;
  5. transmet au Cloud les mesures non envoyees ;
  6. verifie la version du modele au Cloud.

Identifiants :
  event_id   : identifiant unique de chaque mesure.
  session_id : identifiant de la session de l'Edge.
"""

import json
import os
import sqlite3
import ssl
import sys
import threading
import uuid
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drift import DriftMonitor
import joblib
import numpy as np
import paho.mqtt.client as mqtt
import requests


HERE = Path(__file__).resolve().parent


def load_env(path):
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env(HERE / ".env")
E = os.environ.get

PREFIX = "m2i2a/equipe07/"

_src_host = E("SRC_HOST", "broker.hivemq.com")
_src_local = _src_host in ("localhost", "127.0.0.1")

SRC = dict(
    host=_src_host,
    port=int(E("SRC_PORT", "1883")),
    user=E("SRC_USER", E("FOG_USER", "fog07") if _src_local else ""),
    pw=E("SRC_PASS", E("FOG_PASS", "") if _src_local else ""),
    tls=E("SRC_TLS", "0") == "1"
)

DST = dict(
    host=E("DST_HOST", "localhost"),
    port=int(E("DST_PORT", "1883")),
    user=E("DST_USER", E("FOG_USER", "fog07")),
    pw=E("DST_PASS", E("FOG_PASS", ""))
)

DST["ca"] = E("CA_FILE", "")
DST["use_tls"] = E(
    "DST_TLS",
    "1" if DST["port"] == 8883 else "0"
) == "1"

CLOUD = E("CLOUD_URL", "http://localhost:8000").rstrip("/")
CLOUD_KEY = E("CLOUD_API_KEY", "")

DB_PATH = E("FOG_DB", str(HERE / "fog.db"))

MODEL_PATH = Path(
    E(
        "MODEL_PATH",
        str(HERE.parent / "ia" / "models" / "model_fog.joblib")
    )
)

FLUSH_S = float(E("FLUSH_S", "5"))
BASELINE_PATH = E("BASELINE_PATH", str(HERE.parent.parent / "04_Donnees" / "baseline_derive.json"))
MODEL_CHECK_S = float(E("MODEL_CHECK_S", "30"))

LABELS = ["excellent", "bon", "acceptable", "deteriore"]

lock = threading.Lock()

model = joblib.load(MODEL_PATH)

model_version = 0
alert_threshold = 0.62

stats = {
    "recus": 0,
    "classes": 0,
    "rejetes": 0,
    "doublons": 0,
    "envoyes_cloud": 0
}


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------
# BASE DE DONNEES
# ------------------------------------------------------------------

db = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=15)

# Mode WAL : le tableau de bord (lecture) et le Fog (ecriture) ne se bloquent plus mutuellement.
db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=NORMAL")
db.execute("PRAGMA busy_timeout=15000")
db.execute("""CREATE TABLE IF NOT EXISTS derive_fog(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, node TEXT, sensor TEXT, indice REAL, spe REAL, sent_cloud INTEGER DEFAULT 0)""")
db.commit()
drift = DriftMonitor(BASELINE_PATH)

db.executescript(
    (HERE / "schema.sql").read_text(encoding="utf-8")
)

# Migration automatique pour les anciennes bases Fog.
columns = {
    row[1]
    for row in db.execute("PRAGMA table_info(mesures)").fetchall()
}

if "event_id" not in columns:
    db.execute("ALTER TABLE mesures ADD COLUMN event_id TEXT")

if "session_id" not in columns:
    db.execute("ALTER TABLE mesures ADD COLUMN session_id TEXT")

# Un event_id ne peut etre enregistre qu'une seule fois.
db.execute("""
    CREATE UNIQUE INDEX IF NOT EXISTS idx_fog_event_id
    ON mesures(event_id)
    WHERE event_id IS NOT NULL
""")

db.commit()


# ------------------------------------------------------------------
# MQTT
# ------------------------------------------------------------------

def make_client(cid, c, on_connect=None, on_message=None):

    cl = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=cid
    )

    if c.get("user"):
        cl.username_pw_set(
            c["user"],
            c.get("pw") or None
        )

    if c.get("tls"):
        cl.tls_set()

    elif c.get("use_tls") and c.get("ca"):
        cl.tls_set(
            ca_certs=c["ca"],
            tls_version=ssl.PROTOCOL_TLS_CLIENT
        )

    cl.reconnect_delay_set(1, 3)

    if on_connect:
        cl.on_connect = on_connect

    if on_message:
        cl.on_message = on_message

    return cl


def features(m):

    mq = m["mq"]

    if len(mq) != 8:
        raise ValueError("8 valeurs MQ attendues")

    return np.array(
        [[*mq, m["temp"], m["hum"]]],
        dtype=float
    )


def on_src_connect(cl, ud, flags, rc, props=None):

    log(
        f"[SRC] connecte {SRC['host']}:{SRC['port']} rc={rc}"
    )

    if rc == 0:
        cl.subscribe([
            (PREFIX + "edge/+/inference", 0),
            (PREFIX + "edge/alerte", 1),
            (PREFIX + "edge/+/status", 0)
        ])


# ------------------------------------------------------------------
# RECEPTION EDGE -> FOG
# ------------------------------------------------------------------

def on_src_message(cl, ud, msg):

    global model

    try:
        m = json.loads(msg.payload)

    except (ValueError, TypeError):
        stats["rejetes"] += 1
        log("[REJET] JSON invalide")
        return

    if not isinstance(m, dict):
        stats["rejetes"] += 1
        log("[REJET] Le message JSON doit etre un objet")
        return

    now = int(time.time())

    topic_parts = msg.topic.split("/")

    node = m.get("box")

    if not node:
        node = topic_parts[-2] if len(topic_parts) >= 2 else "inconnu"

    # Alertes
    if msg.topic.endswith("/alerte"):

        with lock:
            db.execute(
                """
                INSERT INTO alertes(ts,node,payload)
                VALUES (?,?,?)
                """,
                (now, node, json.dumps(m))
            )
            db.commit()

        log(f"[ALERTE] {node} {m}")
        return

    # Statuts
    if msg.topic.endswith("/status"):

        with lock:
            db.execute(
                """
                INSERT INTO statuts(ts,node,payload)
                VALUES (?,?,?)
                """,
                (now, node, json.dumps(m))
            )
            db.commit()

        return

    # Mesure
    stats["recus"] += 1

    # --------------------------------------------------------------
    # VERIFICATION DES IDENTIFIANTS ENVOYES PAR EDGE
    # --------------------------------------------------------------

    event_id = m.get("event_id")
    session_id = m.get("session_id")

    # Firmware Wokwi actuel : pas d'identifiants. Le Fog en fabrique (mode "legacy") pour ne pas
    # rejeter ces mesures ; il n'y a alors pas de deduplication possible pour elles.
    if not isinstance(event_id, str) or not event_id.strip():
        if E("ALLOW_LEGACY", "1") == "1":
            event_id = "legacy-" + str(uuid.uuid4())
        else:
            stats["rejetes"] += 1
            log(f"[REJET] event_id manquant : session_id={session_id}")
            return
    if not isinstance(session_id, str) or not session_id.strip():
        if E("ALLOW_LEGACY", "1") == "1":
            session_id = f"legacy-{node}"
        else:
            stats["rejetes"] += 1
            log(f"[REJET] session_id manquant : event_id={event_id}")
            return

    event_id = event_id.strip()
    session_id = session_id.strip()

    m["event_id"] = event_id
    m["session_id"] = session_id

    # --------------------------------------------------------------
    # VERIFICATION DES DOUBLONS AVANT L'INFERENCE
    # --------------------------------------------------------------

    with lock:

        exists = db.execute(
            """
            SELECT 1
            FROM mesures
            WHERE event_id=?
            LIMIT 1
            """,
            (event_id,)
        ).fetchone()

    if exists:

        stats["doublons"] += 1

        log(
            f"[DOUBLON] event_id={event_id} deja enregistre"
        )

        return

    # --------------------------------------------------------------
    # VERIFICATION DU MODELE
    # --------------------------------------------------------------

    try:

        x = features(m)

        proba = model.predict_proba(x)[0]

        cls_fog = int(np.argmax(proba))

    except Exception as e:

        stats["rejetes"] += 1

        log("[REJET] Erreur inference :", e)

        return

    stats["classes"] += 1

    cls_edge = m.get("cls")

    # --------------------------------------------------------------
    # ENREGISTREMENT SQLITE
    # --------------------------------------------------------------

    with lock:

        cursor = db.execute(
            """
            INSERT OR IGNORE INTO mesures(
                ts,
                node,
                seq,
                payload,
                cls_edge,
                cls_fog,
                proba_fog,
                event_id,
                session_id
            )
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                now,
                node,
                m.get("seq"),
                json.dumps(m),
                cls_edge,
                cls_fog,
                float(proba[cls_fog]),
                event_id,
                session_id
            )
        )

        db.commit()

        inserted = cursor.rowcount > 0

    # Doublon detecte
    if not inserted:

        stats["doublons"] += 1

        log(
            f"[DOUBLON] event_id={event_id} deja enregistre"
        )

        return

    # --------------------------------------------------------------
    # PUBLICATION DU RESULTAT FOG
    # --------------------------------------------------------------

    res = {
        "box": node,
        "seq": m.get("seq"),
        "event_id": event_id,
        "session_id": session_id,
        "cls_edge": cls_edge,
        "cls_fog": cls_fog,
        "label_fog": LABELS[cls_fog],
        "proba": round(float(proba[cls_fog]), 3),
        "agree": cls_edge == cls_fog,
        "model_v": model_version,
        "ts": now
    }

    dst_client.publish(
        PREFIX + "fog/resultats",
        json.dumps(res),
        qos=1
    )

    log(
        f"[FOG] {node} seq={m.get('seq')} "
        f"event_id={event_id} "
        f"edge={cls_edge} fog={cls_fog} "
        f"({LABELS[cls_fog]}, p={proba[cls_fog]:.2f})"
    )

    # --------------------------------------------------------------
    # DETECTION DE DERIVE DES CAPTEURS (tache 6.4)
    # --------------------------------------------------------------
    ev = drift.update(node, m["mq"])
    if ev is not None:
        with lock:
            db.execute("INSERT INTO derive_fog(ts,node,sensor,indice,spe) VALUES (?,?,?,?,?)",
                       (now, node, ev["sensor"], ev["indice"], ev["spe"]))
            db.commit()
        if ev["indice"] >= 1.0:
            log(f"[DERIVE] {node} indice={ev['indice']:.2f} (>= 1 : derive suspectee) capteur dominant : {ev['sensor']}")


# ------------------------------------------------------------------
# CONNEXION DESTINATION
# ------------------------------------------------------------------

def on_dst_connect(cl, ud, flags, rc, props=None):

    log(
        f"[DST] connecte {DST['host']}:{DST['port']} rc={rc}"
    )

    if rc == 0 and model_version:
        publish_model_command()


def publish_model_command():

    msg = {
        "v": model_version,
        "alert_threshold": alert_threshold
    }

    dst_client.publish(
        PREFIX + "edge/commande/modele",
        json.dumps(msg),
        qos=1,
        retain=True
    )

    where = "local"

    if (SRC["host"], SRC["port"]) != (
        DST["host"],
        DST["port"]
    ):

        src_client.publish(
            PREFIX + "edge/commande/modele",
            json.dumps(msg),
            qos=1,
            retain=True
        )

        where = "local + source"

    log(
        f"[CMD] parametres v{model_version} "
        f"publies (retenus, {where})"
    )


# ------------------------------------------------------------------
# CLOUD : TAMPON + MODELE
# ------------------------------------------------------------------

def headers():

    h = {
        "Content-Type": "application/json"
    }

    if CLOUD_KEY:
        h["X-API-Key"] = CLOUD_KEY

    return h


def flush_to_cloud():

    with lock:

        rows = db.execute(
            """
            SELECT
                id,
                payload,
                cls_edge,
                cls_fog,
                ts,
                event_id,
                session_id
            FROM mesures
            WHERE sent_cloud=0
              AND event_id IS NOT NULL
              AND session_id IS NOT NULL
            ORDER BY id
            LIMIT 200
            """
        ).fetchall()

    for (i, p, ce, cf, ts, event_id, session_id) in rows:

        # Ne pas transmettre les anciennes mesures sans identifiants.
        if (
            not isinstance(event_id, str)
            or not event_id.strip()
            or not isinstance(session_id, str)
            or not session_id.strip()
        ):

            log(
                f"[CLOUD] mesure historique id={i} "
                f"ignoree : identifiants manquants"
            )

            continue

        try:

            body = json.loads(p)

            body.update({
                "cls_edge": ce,
                "cls_fog": cf,
                "ts": ts,
                "event_id": event_id,
                "session_id": session_id
            })

            response = requests.post(
                CLOUD + "/api/mesures",
                json=body,
                headers=headers(),
                timeout=(3, 20)
            )

            response.raise_for_status()

            result = response.json()

        except (
            requests.RequestException,
            ValueError,
            TypeError
        ) as e:

            log("[CLOUD] envoi impossible :", e)

            return False

        # Marquer comme envoye seulement apres confirmation HTTP.
        with lock:

            db.execute(
                """
                UPDATE mesures
                SET sent_cloud=1
                WHERE id=?
                """,
                (i,)
            )

            db.commit()

        if result.get("inserted", True):
            stats["envoyes_cloud"] += 1

        log(
            f"[CLOUD] event_id={event_id} "
            f"inserted={result.get('inserted', 'inconnu')}"
        )

    return True


def flush_derive():
    """Envoie les indices de derive au Cloud (POST /api/derive) ; garde en tampon si le Cloud est coupe."""
    with lock:
        rows = db.execute("SELECT id,node,sensor,indice FROM derive_fog WHERE sent_cloud=0 ORDER BY id LIMIT 100").fetchall()
    for (i, node, sensor, indice) in rows:
        try:
            requests.post(CLOUD + "/api/derive", json={"node": node, "sensor": sensor, "baseline_shift": indice},
                          headers=headers(), timeout=5).raise_for_status()
        except requests.RequestException:
            return
        with lock:
            db.execute("UPDATE derive_fog SET sent_cloud=1 WHERE id=?", (i,))
            db.commit()


def check_model():

    global model, model_version

    try:

        r = requests.get(
            CLOUD + "/api/modele/version",
            timeout=5
        )

        r.raise_for_status()

        v = r.json()["version"]

        if v != model_version:

            r = requests.get(
                CLOUD + "/api/modele/latest",
                timeout=30
            )

            r.raise_for_status()

            tmp = HERE / "model_fog_cloud.joblib"

            tmp.write_bytes(r.content)

            new_model = joblib.load(tmp)

            model = new_model

            model_version = v

            log(
                f"[MODELE] version {v} chargee depuis le Cloud"
            )

            publish_model_command()

    except (
        requests.RequestException,
        KeyError,
        ValueError,
        OSError
    ) as e:

        log("[MODELE] Cloud indisponible ou modele non charge :", e)


# ------------------------------------------------------------------
# THREADS
# ------------------------------------------------------------------

def worker():

    last_model = 0

    while True:

        try:
            flush_to_cloud()
            flush_derive()

        except Exception as e:
            log("[WORKER] Erreur transmission Cloud :", e)

        if time.time() - last_model > MODEL_CHECK_S:

            check_model()

            last_model = time.time()

        time.sleep(FLUSH_S)


def reporter():

    while True:

        time.sleep(30)

        with lock:

            pend = db.execute(
                """
                SELECT COUNT(*)
                FROM mesures
                WHERE sent_cloud=0
                AND event_id IS NOT NULL
                """
            ).fetchone()[0]

            total = db.execute(
                """
                SELECT COUNT(*)
                FROM mesures
                """
            ).fetchone()[0]

            total_identifie = db.execute(
                """
                SELECT COUNT(*)
                FROM mesures
                WHERE event_id IS NOT NULL
                """
            ).fetchone()[0]

        log(
            f"[BILAN] recus={stats['recus']} "
            f"classes={stats['classes']} "
            f"rejetes={stats['rejetes']} "
            f"doublons={stats['doublons']} "
            f"total_fog={total} "
            f"identifiees={total_identifie} "
            f"cloud={stats['envoyes_cloud']} "
            f"en_attente={pend} "
            f"modele_v={model_version}"
        )


# ------------------------------------------------------------------
# DEMARRAGE
# ------------------------------------------------------------------

if __name__ == "__main__":

    dst_client = make_client(
        "noseguard-fog07-dst",
        DST,
        on_connect=on_dst_connect
    )

    src_client = make_client(
        "noseguard-fog07-src",
        SRC,
        on_connect=on_src_connect,
        on_message=on_src_message
    )

    try:

        dst_client.connect(
            DST["host"],
            DST["port"],
            keepalive=30
        )

        src_client.connect(
            SRC["host"],
            SRC["port"],
            keepalive=30
        )

    except OSError as e:

        sys.exit(
            f"Connexion MQTT impossible : {e}"
        )

    dst_client.loop_start()

    src_client.loop_start()

    threading.Thread(
        target=worker,
        daemon=True
    ).start()

    threading.Thread(
        target=reporter,
        daemon=True
    ).start()

    log("Fog demarre. Ctrl+C pour arreter.")

    try:

        while True:
            time.sleep(1)

    except KeyboardInterrupt:

        log("Arret.")

        src_client.loop_stop()
        dst_client.loop_stop()

        src_client.disconnect()
        dst_client.disconnect()

        with lock:
            db.close()
