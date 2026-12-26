
"""
NoseGuard - verification de la chaine complete Edge -> Fog -> Cloud.

Lancement :
    python check_chain.py
    python check_chain.py --min 20

Verifications :
  1. Base Fog alimentee.
  2. Classes Fog calculees.
  3. Accord Edge/Fog.
  4. Absence de trous de sequence par session.
  5. Tampon Fog vide.
  6. Correspondance exacte Fog -> Cloud par event_id.
  7. Version du modele enregistree dans Cloud.
  8. Commande retenue recue par l'Edge.
"""

import argparse
import os
import sqlite3
import ssl
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt
import requests


HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent

FOG = SOURCE / "fog"
CLOUD_DB_DEFAULT = SOURCE / "cloud" / "cloud.db"

# ------------------------------------------------------------------
# CONFIGURATION
# ------------------------------------------------------------------

if (FOG / ".env").exists():

    for line in (FOG / ".env").read_text(
        encoding="utf-8"
    ).splitlines():

        if "=" in line and not line.strip().startswith("#"):

            k, v = line.split("=", 1)

            os.environ.setdefault(k.strip(), v.strip())


ap = argparse.ArgumentParser()

ap.add_argument(
    "--db",
    default=os.environ.get("FOG_DB", str(FOG / "fog.db"))
)

ap.add_argument(
    "--cloud-db",
    default=str(CLOUD_DB_DEFAULT),
    help="Chemin vers la base SQLite du Cloud"
)

ap.add_argument(
    "--cloud",
    default=os.environ.get("CLOUD_URL", "http://localhost:8000")
)

ap.add_argument(
    "--host",
    default="localhost"
)

ap.add_argument(
    "--port",
    type=int,
    default=1883
)

ap.add_argument(
    "--min",
    type=int,
    default=20,
    help="Nombre minimal de mesures attendues"
)

a = ap.parse_args()

res = []


# ------------------------------------------------------------------
# AFFICHAGE DES RESULTATS
# ------------------------------------------------------------------

def case(name, ok, detail=""):

    res.append(ok)

    status = "PASS" if ok else "FAIL"

    print(
        f"[{status}] {name}"
        + (f"  -> {detail}" if detail else "")
    )


# ------------------------------------------------------------------
# CONNEXION BASES DE DONNEES
# ------------------------------------------------------------------

try:

    con = sqlite3.connect(a.db)

    con.execute(
        "ATTACH DATABASE ? AS cloud",
        (a.cloud_db,)
    )

except sqlite3.Error as e:

    print("[ERREUR] Connexion aux bases impossible :", e)

    sys.exit(1)


# Vérification des colonnes nécessaires.

fog_columns = {
    r[1]
    for r in con.execute(
        "PRAGMA table_info(mesures)"
    ).fetchall()
}

cloud_columns = {
    r[1]
    for r in con.execute(
        "PRAGMA cloud.table_info(mesures)"
    ).fetchall()
}

required = {
    "event_id",
    "session_id",
    "sent_cloud",
    "cls_fog",
    "cls_edge",
    "seq"
}

if not required.issubset(fog_columns):

    print("[ERREUR] Colonnes manquantes dans la base Fog.")

    sys.exit(1)

if not {"event_id", "session_id"}.issubset(cloud_columns):

    print("[ERREUR] Colonnes event_id/session_id manquantes dans Cloud.")

    sys.exit(1)


# ------------------------------------------------------------------
# 1. BASE FOG ALIMENTEE
# ------------------------------------------------------------------

n = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures
    """
).fetchone()[0]

case(
    f"Base Fog alimentee (>= {a.min} mesures)",
    n >= a.min,
    f"{n} mesures"
)


# ------------------------------------------------------------------
# 2. CLASSES FOG CALCULEES
# ------------------------------------------------------------------

nf = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures
    WHERE cls_fog IS NOT NULL
    """
).fetchone()[0]

case(
    "Chaque mesure a une classe Fog",
    nf == n,
    f"{nf}/{n}"
)


# ------------------------------------------------------------------
# 3. ACCORD EDGE / FOG
# ------------------------------------------------------------------

ag = con.execute(
    """
    SELECT AVG(cls_edge = cls_fog)
    FROM mesures
    WHERE cls_edge IS NOT NULL
      AND cls_fog IS NOT NULL
    """
).fetchone()[0]

case(
    "Accord Edge/Fog calcule",
    ag is not None,
    (
        f"{ag * 100:.1f} % "
        "(indicatif : le Fog n'est pas cense etre identique)"
        if ag is not None else "aucune comparaison disponible"
    )
)


# ------------------------------------------------------------------
# 4. TROUS DE SEQUENCE PAR SESSION
# ------------------------------------------------------------------

sessions = con.execute(
    """
    SELECT
        session_id,
        MIN(seq),
        MAX(seq),
        COUNT(DISTINCT seq)
    FROM mesures
    WHERE event_id IS NOT NULL
      AND session_id IS NOT NULL
      AND seq IS NOT NULL
    GROUP BY session_id
    """
).fetchall()

total_trous = 0
total_sequences = 0

for session_id, minimum, maximum, distinct_count in sessions:

    trous = (maximum - minimum + 1) - distinct_count

    total_trous += trous
    total_sequences += distinct_count

case(
    "Trous de sequence par session",
    bool(sessions) and total_trous == 0,
    f"{total_trous} manquant(s) sur {total_sequences} sequences, {len(sessions)} session(s)"
)


# ------------------------------------------------------------------
# 5. TAMPON FOG VIDE
# ------------------------------------------------------------------

pend = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures
    WHERE sent_cloud=0
      AND event_id IS NOT NULL
      AND TRIM(event_id) != ''
    """
).fetchone()[0]

case(
    "Tampon Fog vide (mesures identifiees)",
    pend == 0,
    f"{pend} en attente"
)


# ------------------------------------------------------------------
# 6. CORRESPONDANCE EXACTE FOG -> CLOUD
# ------------------------------------------------------------------

# Mesures Fog identifiees et marquees comme envoyees.

fog_sent = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures
    WHERE sent_cloud=1
      AND event_id IS NOT NULL
      AND TRIM(event_id) != ''
    """
).fetchone()[0]


# Mesures identifiees dans Cloud.

cloud_total = con.execute(
    """
    SELECT COUNT(*)
    FROM cloud.mesures
    WHERE event_id IS NOT NULL
      AND TRIM(event_id) != ''
    """
).fetchone()[0]


# Identifiants Fog absents du Cloud.

fog_missing = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures f
    LEFT JOIN cloud.mesures c
        ON f.event_id = c.event_id
    WHERE f.sent_cloud=1
      AND f.event_id IS NOT NULL
      AND TRIM(f.event_id) != ''
      AND c.event_id IS NULL
    """
).fetchone()[0]


# Identifiants Cloud absents des mesures envoyees par Fog.

cloud_missing = con.execute(
    """
    SELECT COUNT(*)
    FROM cloud.mesures c
    LEFT JOIN mesures f
        ON c.event_id = f.event_id
       AND f.sent_cloud=1
    WHERE c.event_id IS NOT NULL
      AND TRIM(c.event_id) != ''
      AND f.event_id IS NULL
    """
).fetchone()[0]


# Doublons event_id dans Fog.

fog_duplicates = con.execute(
    """
    SELECT COUNT(*)
    FROM (
        SELECT event_id
        FROM mesures
        WHERE event_id IS NOT NULL
          AND TRIM(event_id) != ''
        GROUP BY event_id
        HAVING COUNT(*) > 1
    )
    """
).fetchone()[0]


# Doublons event_id dans Cloud.

cloud_duplicates = con.execute(
    """
    SELECT COUNT(*)
    FROM (
        SELECT event_id
        FROM cloud.mesures
        WHERE event_id IS NOT NULL
          AND TRIM(event_id) != ''
        GROUP BY event_id
        HAVING COUNT(*) > 1
    )
    """
).fetchone()[0]


# Correspondances exactes.

identical = con.execute(
    """
    SELECT COUNT(*)
    FROM mesures f
    INNER JOIN cloud.mesures c
        ON f.event_id = c.event_id
    WHERE f.sent_cloud=1
      AND f.event_id IS NOT NULL
      AND TRIM(f.event_id) != ''
    """
).fetchone()[0]


cloud_ok = (
    fog_sent == cloud_total
    and fog_missing == 0
    and cloud_missing == 0
    and fog_duplicates == 0
    and cloud_duplicates == 0
    and identical == fog_sent
)

case(
    "Cloud : correspondance exacte par event_id",
    cloud_ok,
    (
        f"fog_sent={fog_sent}, "
        f"cloud_identifiees={cloud_total}, "
        f"identiques={identical}, "
        f"fog_absents={fog_missing}, "
        f"cloud_absents={cloud_missing}, "
        f"doublons_fog={fog_duplicates}, "
        f"doublons_cloud={cloud_duplicates}"
    )
)


# ------------------------------------------------------------------
# 7. MODELE ENREGISTRE DANS CLOUD
# ------------------------------------------------------------------

try:

    r = requests.get(
        a.cloud.rstrip("/") + "/api/modele/version",
        timeout=5
    )

    r.raise_for_status()

    v = r.json()

    case(
        "Cloud : un modele est enregistre",
        "version" in v,
        str(v)
    )

except (
    requests.RequestException,
    ValueError
) as e:

    case(
        "Cloud : un modele est enregistre",
        False,
        str(e)
    )


# ------------------------------------------------------------------
# 8. COMMANDE RETENUE RECUE PAR EDGE
# ------------------------------------------------------------------

got = []

c = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id=f"chk-{os.getpid()}"
)

c.username_pw_set(
    os.environ.get("EDGE_USER", "edge07"),
    os.environ.get("EDGE_PASS") or None
)

if a.port == 8883:

    c.tls_set(
        ca_certs=os.environ.get("CA_FILE") or None,
        tls_version=ssl.PROTOCOL_TLS_CLIENT
    )


def on_message(cl, ud, msg):

    got.append(msg.payload.decode(errors="replace"))


c.on_message = on_message

try:

    c.connect(
        a.host,
        a.port,
        10
    )

    c.loop_start()

    c.subscribe(
        "m2i2a/equipe07/edge/commande/#",
        qos=1
    )

    time.sleep(2)

    c.disconnect()
    c.loop_stop()

    command = any(
        "alert_threshold" in g
        for g in got
    )

    case(
        "Commande retenue recue par l'Edge",
        command,
        got[0] if got else "aucune commande recue"
    )

except (
    OSError,
    mqtt.MqttError
) as e:

    case(
        "Commande retenue recue par l'Edge",
        False,
        str(e)
    )

    try:
        c.loop_stop()
        c.disconnect()
    except Exception:
        pass


# ------------------------------------------------------------------
# BILAN FINAL
# ------------------------------------------------------------------

print()
print(f"=== {sum(res)}/{len(res)} controles OK ===")

con.close()

raise SystemExit(
    0 if all(res) else 1
)
