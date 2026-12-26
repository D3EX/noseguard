"""NoseGuard - tableau de bord (tache 5.2) : onglet Fog (local) + onglet Cloud (global).

    streamlit run dashboard.py
Variables : FOG_DB (defaut ../fog/fog.db), CLOUD_URL (defaut http://localhost:8000),
BROKER_HOST / BROKER_PORT (test de l'etat du broker local).
"""
import json
import os
import socket
import sqlite3
import time
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

HERE = Path(__file__).resolve().parent
DB = os.environ.get("FOG_DB", str(HERE.parent / "fog" / "fog.db"))
CLOUD = os.environ.get("CLOUD_URL", "http://localhost:8000").rstrip("/")
BHOST, BPORT = os.environ.get("BROKER_HOST", "localhost"), int(os.environ.get("BROKER_PORT", "1883"))
LABELS = ["Excellent", "Bon", "Acceptable", "Deteriore"]
SENSORS = ["MQ2", "MQ3", "MQ4", "MQ5", "MQ135", "MQ136", "MQ137", "MQ138"]

st.set_page_config(page_title="NoseGuard", layout="wide")
st.title("NoseGuard - tableau de bord")
st.caption("Prototype de recherche : estimation de fraicheur, pas un instrument certifie de securite alimentaire.")

refresh = st.sidebar.slider("Rafraichissement (s)", 2, 30, 5)
auto = st.sidebar.checkbox("Rafraichir automatiquement", value=False)
nmax = st.sidebar.slider("Dernieres mesures affichees", 50, 1000, 300, 50)


def broker_up():
    try:
        with socket.create_connection((BHOST, BPORT), timeout=1):
            return True
    except OSError:
        return False


tab_fog, tab_cloud = st.tabs(["Fog (local)", "Cloud (global)"])

with tab_fog:
    up = broker_up()
    st.metric("Broker local", "en ligne" if up else "HORS LIGNE")
    if not Path(DB).exists():
        st.warning(f"Base Fog introuvable : {DB}. Lancer fog_bridge.py.")
    else:
        con = sqlite3.connect(DB, timeout=15)
        con.execute("PRAGMA busy_timeout=15000")
        try:
            df = pd.read_sql(f"SELECT id, ts, node, seq, payload, cls_edge, cls_fog, proba_fog, sent_cloud "
                             f"FROM mesures ORDER BY id DESC LIMIT {int(nmax)}", con)
            if df.empty:
                st.info("Aucune mesure recue pour l'instant.")
            else:
                last = df.iloc[0]
                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Classe actuelle (Fog)", LABELS[int(last.cls_fog)])
                c2.metric("Classe Edge", LABELS[int(last.cls_edge)] if pd.notna(last.cls_edge) else "?")
                c3.metric("Mesures en base", int(con.execute("SELECT COUNT(*) FROM mesures").fetchone()[0]))
                c4.metric("En attente d'envoi au Cloud", int(con.execute("SELECT COUNT(*) FROM mesures WHERE sent_cloud=0").fetchone()[0]))
                if int(last.cls_fog) == 3:
                    st.error("ALERTE : produit deteriore")
                m = pd.json_normalize(df["payload"].apply(json.loads))
                curves = pd.DataFrame(m["mq"].tolist(), columns=SENSORS).iloc[::-1].reset_index(drop=True)
                st.subheader("Capteurs MQ (valeurs brutes, plus ancien -> recent)")
                st.line_chart(curves)
                a, b = st.columns(2)
                with a:
                    st.subheader("Repartition des classes (Fog)")
                    st.bar_chart(df["cls_fog"].map(lambda i: LABELS[int(i)]).value_counts())
                with b:
                    agree = (df["cls_edge"] == df["cls_fog"]).mean() * 100
                    st.subheader("Accord Edge / Fog")
                    st.metric("Meme classe sur la fenetre", f"{agree:.1f} %")
                st.subheader("Alertes recentes")
                al = pd.read_sql("SELECT ts, node, payload FROM alertes ORDER BY id DESC LIMIT 10", con)
                if len(al):
                    st.dataframe(al)
                else:
                    st.write("Aucune alerte.")
                st.subheader("Dernier statut du noeud")
                sts = pd.read_sql("SELECT ts, node, payload FROM statuts ORDER BY id DESC LIMIT 1", con)
                if len(sts):
                    st.json(json.loads(sts.payload.iloc[0]))
                else:
                    st.write("Aucun statut recu.")
        except (sqlite3.OperationalError, pd.errors.DatabaseError) as e:
            # base momentanement occupee par le Fog : on n'interrompt pas la page, on reessaie au prochain rafraichissement
            st.warning(f"Base Fog momentanement occupee ({e}). Nouvel essai au prochain rafraichissement.")
        finally:
            con.close()

with tab_cloud:
    try:
        v = requests.get(CLOUD + "/api/modele/version", timeout=3)
        s = requests.get(CLOUD + "/api/mesures/stats", timeout=3).json()
        c1, c2, c3 = st.columns(3)
        c1.metric("API Cloud", "en ligne")
        c2.metric("Version du modele", v.json()["version"] if v.ok else "aucune")
        c3.metric("Mesures recues", s["total"])
        if v.ok:
            st.write("Registre :", v.json())
        if s["par_classe_fog"]:
            st.bar_chart(pd.Series({LABELS[int(k)]: n for k, n in s["par_classe_fog"].items()}))
        st.subheader("Dernieres mesures recues par le Cloud")
        st.dataframe(pd.DataFrame(requests.get(CLOUD + "/api/mesures/recent?limit=20", timeout=3).json()))
        st.subheader("Journal de derive")
        st.dataframe(pd.DataFrame(requests.get(CLOUD + "/api/derive", timeout=3).json()))
    except requests.RequestException:
        st.error(f"API Cloud injoignable ({CLOUD}). Les mesures restent en tampon au Fog.")

if auto:
    time.sleep(refresh)
    st.rerun()
