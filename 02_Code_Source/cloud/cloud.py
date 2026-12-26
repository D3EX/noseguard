
"""
NoseGuard - Cloud (taches 4.2 et 5.1) : API REST FastAPI.

Lancement depuis 02_Code_Source/cloud :
    uvicorn cloud:app --host 0.0.0.0 --port 8000

Variables :
    CLOUD_DB       : chemin de la base SQLite (defaut cloud.db)
    CLOUD_API_KEY  : cle API optionnelle
"""

import json
import os
import sqlite3
import time
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse


HERE = Path(__file__).resolve().parent

DB = os.environ.get(
    "CLOUD_DB",
    str(HERE / "cloud.db")
)

REGISTRY = HERE / "models" / "registry.json"

API_KEY = os.environ.get("CLOUD_API_KEY", "")

app = FastAPI(
    title="NoseGuard Cloud",
    version="1.1"
)


# ------------------------------------------------------------------
# BASE DE DONNEES
# ------------------------------------------------------------------

def db():

    c = sqlite3.connect(DB, timeout=15)
    c.execute("PRAGMA busy_timeout=15000")

    c.row_factory = sqlite3.Row

    return c


def init():

    c = db()
    c.execute("PRAGMA journal_mode=WAL")   # lectures et ecritures concurrentes

    # Creation des tables existantes
    c.executescript(
        (HERE / "schema.sql").read_text(encoding="utf-8")
    )

    # Migration automatique de la table mesures
    columns = {
        row["name"]
        for row in c.execute(
            "PRAGMA table_info(mesures)"
        ).fetchall()
    }

    if "event_id" not in columns:
        c.execute(
            "ALTER TABLE mesures ADD COLUMN event_id TEXT"
        )

    if "session_id" not in columns:
        c.execute(
            "ALTER TABLE mesures ADD COLUMN session_id TEXT"
        )

    # Un event_id ne peut apparaitre qu'une seule fois.
    # Les anciennes lignes avec event_id NULL sont conservees.
    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_cloud_event_id
        ON mesures(event_id)
        WHERE event_id IS NOT NULL
    """)

    # Synchronisation du registre JSON vers SQLite
    if REGISTRY.exists():

        reg = json.loads(
            REGISTRY.read_text(encoding="utf-8")
        )

        for v in reg.get("versions", []):

            c.execute(
                """
                INSERT OR REPLACE INTO modeles
                VALUES (?,?,?,?)
                """,
                (
                    v["version"],
                    v["created"],
                    v["f1"],
                    v["path"]
                )
            )

    c.commit()

    c.close()


init()


# ------------------------------------------------------------------
# SECURITE API
# ------------------------------------------------------------------

def check_key(x_api_key: str = Header(default="")):

    if API_KEY and x_api_key != API_KEY:

        raise HTTPException(
            status_code=401,
            detail="cle API invalide"
        )


# ------------------------------------------------------------------
# SANTE DU CLOUD
# ------------------------------------------------------------------

@app.get("/api/sante")
def sante():

    return {
        "ok": True,
        "ts": int(time.time())
    }


# ------------------------------------------------------------------
# RECEPTION DES MESURES FOG -> CLOUD
# ------------------------------------------------------------------

@app.post(
    "/api/mesures",
    dependencies=[Depends(check_key)]
)
def recevoir(m: dict):
    """
    Recoit une mesure et la decision du Fog.

    event_id permet d'eviter l'enregistrement plusieurs fois
    de la meme mesure.
    """

    if "mq" not in m and "payload" not in m:

        raise HTTPException(
            status_code=422,
            detail="champ 'mq' ou 'payload' attendu"
        )

    event_id = m.get("event_id")

    if not isinstance(event_id, str) or not event_id.strip():

        raise HTTPException(
            status_code=422,
            detail="champ 'event_id' obligatoire"
        )

    session_id = m.get("session_id")

    node = m.get("box") or m.get("node")

    recu = int(time.time())

    c = db()

    try:

        cursor = c.execute(
            """
            INSERT OR IGNORE INTO mesures(
                recu,
                ts,
                node,
                seq,
                cls_edge,
                cls_fog,
                payload,
                event_id,
                session_id
            )
            VALUES (?,?,?,?,?,?,?,?,?)
            """,
            (
                recu,
                m.get("ts"),
                node,
                m.get("seq"),
                m.get("cls_edge"),
                m.get("cls_fog"),
                json.dumps(m),
                event_id,
                session_id
            )
        )

        c.commit()

        inserted = cursor.rowcount > 0

    except sqlite3.Error as e:

        c.rollback()

        raise HTTPException(
            status_code=500,
            detail=f"erreur SQLite : {str(e)}"
        )

    finally:

        c.close()

    return {
        "ok": True,
        "inserted": inserted,
        "event_id": event_id
    }


# ------------------------------------------------------------------
# STATISTIQUES DES MESURES
# ------------------------------------------------------------------

@app.get("/api/mesures/stats")
def stats():

    c = db()

    total = c.execute(
        """
        SELECT COUNT(*)
        FROM mesures
        """
    ).fetchone()[0]

    total_idempotents = c.execute(
        """
        SELECT COUNT(*)
        FROM mesures
        WHERE event_id IS NOT NULL
        """
    ).fetchone()[0]

    par_classe = {
        str(r["cls_fog"]): r["n"]
        for r in c.execute(
            """
            SELECT cls_fog, COUNT(*) AS n
            FROM mesures
            WHERE event_id IS NOT NULL
            GROUP BY cls_fog
            """
        ).fetchall()
    }

    c.close()

    return {
        "total": total,
        "total_idempotents": total_idempotents,
        "par_classe_fog": par_classe
    }


# ------------------------------------------------------------------
# MESURES RECENTES
# ------------------------------------------------------------------

@app.get("/api/mesures/recent")
def recent(limit: int = 50):

    limit = max(1, min(limit, 500))

    c = db()

    rows = [
        dict(r)
        for r in c.execute(
            """
            SELECT
                id,
                recu,
                node,
                seq,
                cls_edge,
                cls_fog,
                event_id,
                session_id
            FROM mesures
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,)
        )
    ]

    c.close()

    return rows


# ------------------------------------------------------------------
# VERSION DU MODELE
# ------------------------------------------------------------------

# ----------------------------------------------------------------------------------
# Scenario S1 (tout-Cloud) : l'Edge envoie les mesures brutes, le Cloud infere
# ----------------------------------------------------------------------------------
_model_cache = {"mtime": None, "obj": None}


def _modele_cloud():
    p = HERE / "models" / "model_fog_latest.joblib"
    if not p.exists():
        raise HTTPException(status_code=404, detail="aucun modele enregistre (register_model.py)")
    mt = p.stat().st_mtime
    if _model_cache["mtime"] != mt:           # recharge si une nouvelle version a ete enregistree
        import joblib
        _model_cache["obj"] = joblib.load(p)
        _model_cache["mtime"] = mt
    return _model_cache["obj"]


try:                      # precharge le modele au demarrage : evite un premier appel tres lent (S1)
    _modele_cloud()
except Exception:
    pass


@app.post("/api/inferer", dependencies=[Depends(check_key)])
def inferer(m: dict):
    """S1 : classe 0..3 a partir de {"mq": [8 valeurs brutes], "temp": .., "hum": ..} (meme modele que le Fog)."""
    import numpy as np
    try:
        mq = [float(v) for v in m["mq"]]
        x = np.array([[*mq, float(m["temp"]), float(m["hum"])]])
        if len(mq) != 8:
            raise ValueError("8 valeurs MQ attendues")
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=422, detail="champs attendus : mq (8 valeurs), temp, hum")
    proba = _modele_cloud().predict_proba(x)[0]
    cls = int(np.argmax(proba))
    return {"cls_cloud": cls, "proba": round(float(proba[cls]), 3)}


@app.get("/api/modele/version")
def version():

    if not REGISTRY.exists():

        raise HTTPException(
            status_code=404,
            detail="aucun modele enregistre (register_model.py)"
        )

    try:

        data = json.loads(
            REGISTRY.read_text(encoding="utf-8")
        )

        return data["latest"]

    except (ValueError, KeyError):

        raise HTTPException(
            status_code=500,
            detail="registre du modele invalide"
        )


# ------------------------------------------------------------------
# TELECHARGEMENT DU DERNIER MODELE
# ------------------------------------------------------------------

@app.get("/api/modele/latest")
def modele():

    p = HERE / "models" / "model_fog_latest.joblib"

    if not p.exists():

        raise HTTPException(
            status_code=404,
            detail="aucun modele enregistre"
        )

    return FileResponse(
        p,
        media_type="application/octet-stream",
        filename="model_fog.joblib"
    )


# ------------------------------------------------------------------
# ENREGISTREMENT DE LA DERIVE
# ------------------------------------------------------------------

@app.post(
    "/api/derive",
    dependencies=[Depends(check_key)]
)
def derive(d: dict):

    c = db()

    try:

        c.execute(
            """
            INSERT INTO derive(
                ts,
                node,
                sensor,
                baseline_shift
            )
            VALUES (?,?,?,?)
            """,
            (
                int(time.time()),
                d.get("node"),
                d.get("sensor"),
                d.get("baseline_shift")
            )
        )

        c.commit()

    finally:

        c.close()

    return {
        "ok": True
    }


# ------------------------------------------------------------------
# LISTE DES DERIVES
# ------------------------------------------------------------------

@app.get("/api/derive")
def derive_liste():

    c = db()

    rows = [
        dict(r)
        for r in c.execute(
            """
            SELECT *
            FROM derive
            ORDER BY ts DESC
            LIMIT 200
            """
        ).fetchall()
    ]

    c.close()

    return rows


# ----------------------------------------------------------------------------------
# Critere de re-entrainement (tache 6.4) : choisi par l'equipe, reglable par variables d'environnement
# ----------------------------------------------------------------------------------
DRIFT_INDEX_MAX = float(os.environ.get("DRIFT_INDEX_MAX", "1.0"))   # indice de derive = SPE de fenetre / seuil
DRIFT_CONFIRM = int(os.environ.get("DRIFT_CONFIRM", "2"))          # fenetres au-dessus du seuil parmi les 3 dernieres
AGREE_MIN = float(os.environ.get("AGREE_MIN", "0.85"))             # accord Edge/Fog minimal (indicateur sans etiquettes)
AGREE_WINDOW = int(os.environ.get("AGREE_WINDOW", "100"))          # nombre de mesures recentes pour l'accord


def needs_retrain(indices, accord):
    """Renvoie (decision, raisons). indices : derniers indices de derive (3 ; le plus recent d'abord) ;
    accord : part de mesures recentes ou la classe Edge egale la classe Fog (None si trop peu de mesures)."""
    raisons = []
    if len(indices) >= 3 and sum(1 for i in indices if i >= DRIFT_INDEX_MAX) >= DRIFT_CONFIRM:
        raisons.append(f"derive : {sum(1 for i in indices if i >= DRIFT_INDEX_MAX)} fenetres sur 3 au-dessus de {DRIFT_INDEX_MAX}")
    if accord is not None and accord < AGREE_MIN:
        raisons.append(f"accord Edge/Fog {accord:.2f} < {AGREE_MIN}")
    return bool(raisons), raisons


@app.get("/api/reentrainement")
def reentrainement():
    """Evalue le critere de re-entrainement a partir du journal de derive et de l'accord Edge/Fog recent."""
    c = db()
    der = [dict(r) for r in c.execute("SELECT node, sensor, baseline_shift FROM derive ORDER BY rowid DESC LIMIT 3")]
    rows = c.execute("SELECT cls_edge, cls_fog FROM mesures WHERE cls_edge IS NOT NULL AND cls_fog IS NOT NULL "
                     "ORDER BY id DESC LIMIT ?", (AGREE_WINDOW,)).fetchall()
    c.close()
    accord = (sum(1 for r in rows if r[0] == r[1]) / len(rows)) if len(rows) >= 30 else None
    indices = [float(d["baseline_shift"]) for d in der]
    decision, raisons = needs_retrain(indices, accord)
    version = None
    if REGISTRY.exists():
        version = json.loads(REGISTRY.read_text(encoding="utf-8"))["latest"]["version"]
    return {"needs_retrain": decision, "raisons": raisons, "model_version": version,
            "derive_recente": der, "accord_edge_fog_recent": None if accord is None else round(accord, 3),
            "seuils": {"indice_derive": DRIFT_INDEX_MAX, "fenetres_confirmees": DRIFT_CONFIRM, "accord_min": AGREE_MIN,
                       "fenetre_accord": AGREE_WINDOW}}
