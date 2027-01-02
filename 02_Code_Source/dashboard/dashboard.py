"""NoseGuard - tableau de bord (tache 5.2) : onglet Fog (local) + onglet Cloud (global).

    streamlit run dashboard.py
Variables : FOG_DB (defaut ../fog/fog.db), CLOUD_URL (defaut http://127.0.0.1:8000),
BROKER_HOST / BROKER_PORT (test de l'etat du broker local).
"""
import html
import json
import os
import socket
import sqlite3
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import requests
import streamlit as st

HERE = Path(__file__).resolve().parent
DB = os.environ.get("FOG_DB", str(HERE.parent / "fog" / "fog.db"))
CLOUD = os.environ.get("CLOUD_URL", "http://127.0.0.1:8000").rstrip("/")
BHOST, BPORT = os.environ.get("BROKER_HOST", "localhost"), int(os.environ.get("BROKER_PORT", "1883"))
LABELS = ["Excellent", "Bon", "Acceptable", "Détérioré"]
COLORS = ["#34D399", "#A3E635", "#FBBF24", "#F87171"]
SENSORS = ["MQ2", "MQ3", "MQ4", "MQ5", "MQ135", "MQ136", "MQ137", "MQ138"]

st.set_page_config(page_title="NoseGuard", layout="wide")
dark = st.session_state.get("dark", True)
THEME = dict(bg="#0B0F17", card="#141A26", line="#263042", text="#EEF1F7", muted="#95A0B4", off="#263042") if dark else \
    dict(bg="#EEF5F4", card="#FFFFFF", line="#DBE7E5", text="#0F2422", muted="#556B69", off="#E3ECEB")
ROOT = ":root{" + "".join(f"--{k}:{v};" for k, v in THEME.items()) + "}"
# habillage du mode clair : fond teinte, bandeau colore, cartes en relief
LIGHT = """
.stApp{background:radial-gradient(1100px 520px at 8% -8%,#CDEDE7 0%,transparent 62%),
radial-gradient(900px 480px at 100% 0%,#DCEBFA 0%,transparent 60%),var(--bg);background-attachment:fixed}
.card,[class*="st-key-chart"]{box-shadow:0 1px 2px rgba(15,60,55,.05),0 8px 24px -12px rgba(15,60,55,.18)}
.st-key-bar{background:linear-gradient(115deg,#0A4A45,#0F766E 60%,#14948A);border:0;box-shadow:0 12px 28px -14px rgba(10,74,69,.65)}
.st-key-bar .brand{color:#FFFFFF}.st-key-bar .sub{color:#CFEDE8}
.st-key-bar [data-testid="stWidgetLabel"] p{color:#FFFFFF}
.st-key-bar .mark{background:#FFFFFF;border-radius:10px;padding:2px;width:44px;height:44px;display:flex;align-items:center;justify-content:center}
.st-key-nav [data-testid="stBaseButton-primary"] p{color:#0F766E!important}
"""

st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap');
html,body,.stApp,.stApp p,.stApp button,.ng{font-family:'IBM Plex Sans',sans-serif;font-variant-numeric:tabular-nums}
.stApp{background:var(--bg);color:var(--text)}
header[data-testid="stHeader"],[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],footer{display:none}
.block-container{max-width:1200px;padding:24px 24px 48px}
[data-testid="stVerticalBlock"],[data-testid="stHorizontalBlock"]{gap:16px}
.ng p,.ng{margin:0}[data-testid="stMarkdownContainer"]{margin-bottom:0}
.card,[class*="st-key-chart"],.st-key-bar{background:var(--card);border:1px solid var(--line);border-radius:10px}
.card{padding:20px}[class*="st-key-chart"]{padding:20px 20px 8px}.st-key-bar{padding:12px 20px}
.logo{display:flex;align-items:center;gap:12px}
.mark{width:40px;height:40px;flex:none;line-height:0}
.brand{font-size:17px;font-weight:600;color:var(--text);line-height:1.3}
.sub,.muted{color:var(--muted);font-size:13px}
.head{font-size:15px;font-weight:600;color:var(--text);line-height:1.35;letter-spacing:-.005em}
.title{display:flex;align-items:center;gap:12px;margin-bottom:6px}
.chip{width:36px;height:36px;border-radius:10px;flex:none;display:flex;align-items:center;justify-content:center;
color:#14A89A;background:rgba(20,168,154,.13);border:1px solid rgba(20,168,154,.28)}
.strip{display:grid;grid-template-columns:1.4fr 1fr 1fr 1fr;padding:0}
.cell{padding:20px;border-left:1px solid var(--line)}.cell:first-child{border-left:0}
.val{font-size:28px;font-weight:600;line-height:36px;margin:6px 0 2px;color:var(--text)}
.cell.state{background:linear-gradient(135deg,color-mix(in srgb,var(--c) 20%,var(--card)),var(--card) 85%);
box-shadow:inset 5px 0 0 var(--c);border-radius:9px 0 0 9px}
.now{display:flex;align-items:center;gap:14px;margin:12px 0 16px}
.badge{width:52px;height:52px;border-radius:50%;background:var(--c);display:flex;align-items:center;justify-content:center;flex:none;
box-shadow:0 0 0 6px color-mix(in srgb,var(--c) 22%,transparent)}
.state .val{margin:0;line-height:32px}.advice{font-size:13px;color:var(--muted)}
.steps{display:grid;grid-template-columns:repeat(4,1fr);gap:4px}
.step i{display:block;height:7px;border-radius:4px;background:var(--c);opacity:.25}
.step span{display:block;margin-top:6px;font-size:11px;color:var(--muted);text-align:center}
.step.on i{opacity:1}.step.on span{color:var(--text);font-weight:600}
.dot{display:inline-block;width:7px;height:7px;border-radius:50%;margin-right:7px}
.pills{display:flex;justify-content:flex-end;gap:20px;font-size:13px;color:var(--muted)}
.bar{display:grid;grid-template-columns:90px 1fr 40px;gap:12px;align-items:center;margin-top:14px;font-size:13px}
.bar b{text-align:right;font-weight:500}.track{background:var(--off);height:6px}.track i{display:block;height:100%}
.ng table{width:100%;border-collapse:collapse;font-size:13px;margin:0}
.ng th,.ng td{border:0;border-bottom:1px solid var(--line);padding:10px 12px;text-align:left;vertical-align:middle}
.ng tr:last-child td{border-bottom:0}.ng th{color:var(--muted);font-weight:500}
.ng .num{text-align:right}.ng td.num{font-size:14px}.scroll{overflow:auto;max-height:520px}
[data-testid="stWidgetLabel"] p,[data-testid="stExpander"] summary p{color:var(--text)}
[data-testid="stPopover"] button,[data-testid="stBaseButton-secondary"]{background:var(--card);border:1px solid var(--line);border-radius:8px;color:var(--text)}
[data-testid="stPopover"] button p,[data-testid="stBaseButton-secondary"] p{color:var(--text)}
[data-testid="stPopoverBody"]{background:var(--card);border:1px solid var(--line)}
.st-key-nav{border-bottom:1px solid var(--line)}
.st-key-nav button{background:transparent!important;border:0!important;border-bottom:2px solid transparent!important;border-radius:0}
.st-key-nav [data-testid="stBaseButton-primary"]{border-bottom-color:#0F766E!important}
.st-key-nav button p{color:var(--muted)!important}.st-key-nav [data-testid="stBaseButton-primary"] p{color:var(--text)!important;font-weight:600}
.st-key-bell_hot [data-testid="stPopover"] button{border-color:#DC2626}
.st-key-bell_hot [data-testid="stPopover"] button p,.st-key-bell_hot [data-testid="stPopover"] button span{color:#DC2626!important;font-weight:600}
.st-key-banner{border:1px solid #DC2626;border-left-width:4px;background:rgba(220,38,38,.08);border-radius:8px;padding:6px 8px 6px 16px;color:var(--text);font-weight:500}
.st-key-banner [data-testid="stBaseButton-secondary"]{background:transparent;border:0;float:right}
.st-key-banner [data-testid="stHorizontalBlock"]{flex-wrap:nowrap}.st-key-banner [data-testid="stColumn"]:last-child{flex:0 0 48px;min-width:48px}
.st-key-banner [data-testid="stColumn"]:first-child{flex:1 1 0;min-width:0}
.note{border-left:3px solid #DC2626;padding:6px 12px;margin-bottom:8px;color:var(--text);font-size:13px}
[data-testid="stExpander"] details{background:var(--card);border-color:var(--line)}
[data-testid="stJson"]{background:#fff;border-radius:8px;padding:8px}
@media(max-width:800px){.strip{grid-template-columns:1fr 1fr}.pills{justify-content:flex-start}}
.ng table,.ng tr{border:0!important}.ng th,.ng td{border-width:0 0 1px 0!important;border-style:solid!important;border-color:var(--line)!important;padding:5px 12px}
[class*="st-key-chart"] [data-testid="stElementContainer"]{margin:0}
.st-key-chart_classes,.dist{min-height:330px}
.strip.cloud{grid-template-columns:repeat(4,1fr)}
@media(max-width:800px){.cell.state{grid-column:1/-1;border-radius:9px 9px 0 0}}
.st-key-chart_drift,.pair{min-height:254px}
.scroll th{position:sticky;top:0;background:var(--card)}
.empty{padding:32px 0;text-align:center}
@media(max-width:800px){.strip.cloud{grid-template-columns:1fr 1fr}}
</style>""".replace("<style>", "<style>" + ROOT).replace("</style>", ("" if dark else LIGHT) + "</style>"),
            unsafe_allow_html=True)


def render(markup):
    st.markdown(f'<div class="ng">{markup}</div>', unsafe_allow_html=True)


def up(host, port):
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def get(path):
    try:
        r = requests.get(CLOUD + path, timeout=3)
        return r.json() if r.ok else None
    except (requests.RequestException, ValueError):
        return None


def heure(ts):
    ts = float(ts)
    return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts).strftime("%H:%M:%S")


def status(name, ok):
    color = COLORS[0] if ok else COLORS[3]
    return f'<span class="dot" style="background:{color}"></span>{name} {"en ligne" if ok else "hors ligne"}'


def table(columns, rows, empty):
    if not rows:
        return f'<div class="muted">{empty}</div>'
    th = "".join(f"<th>{html.escape(str(c))}</th>" for c in columns)
    tr = "".join("<tr>" + "".join(f"<td>{html.escape(str(v))}</td>" for v in r) + "</tr>" for r in rows)
    return f'<div class="scroll"><table><tr>{th}</tr>{tr}</table></div>'


def bars(counts):
    total = sum(counts.values()) or 1
    return "".join(
        f'<div class="bar"><span>{name}</span><div class="track"><i style="width:{counts.get(i, 0) / total:.0%};'
        f'background:{COLORS[i]}"></i></div><b>{counts.get(i, 0)}</b></div>'
        for i, name in enumerate(LABELS))


GASES = {"MQ2": ("GPL et fumée", "#60A5FA"), "MQ3": ("Alcool", "#A78BFA"), "MQ4": ("Méthane", "#34D399"),
         "MQ5": ("Gaz naturel et GPL", "#FBBF24"), "MQ135": ("Qualité de l'air", "#F472B6"),
         "MQ136": ("Sulfure d'hydrogène", "#F87171"), "MQ137": ("Ammoniac", "#22D3EE"),
         "MQ138": ("Composés organiques", "#FB923C")}


def sensor_table(series):
    body = ""
    for i, name in enumerate(SENSORS):
        v = [m[i] for m in series]
        low, high = min(v), max(v)
        step = 240 / max(len(v) - 1, 1)
        pts = " ".join(f"{k * step:.1f},{28 - (x - low) / ((high - low) or 1) * 24:.1f}" for k, x in enumerate(v))
        line = ('<svg viewBox="0 0 240 32" preserveAspectRatio="none" width="100%" height="26">'
                f'<polyline points="{pts}" fill="none" stroke="#0F9488" stroke-width="1.5" '
                'vector-effect="non-scaling-stroke"/></svg>')
        body += (f'<tr><td><b>{name}</b></td><td class="muted">{GASES[name][0]}</td>'
                 f'<td style="width:34%">{line}</td><td class="num">{v[-1]:.0f}</td>'
                 f'<td class="num">{v[-1] - v[0]:+.0f}</td><td class="num muted">{low:.0f} à {high:.0f}</td></tr>')
    title = heading("Capteurs de gaz", f"{len(SENSORS)} capteurs MQ, sur {len(series)} mesures")
    return (f'<div class="card">{title}<div class="scroll"><table>'
            '<tr><th>Capteur</th><th>Gaz visé</th><th>Tendance</th><th class="num">Valeur</th>'
            f'<th class="num">Variation</th><th class="num">Plage</th></tr>{body}</table></div></div>')


TITLE_ICONS = {
    "Évolution de la fraîcheur": "M3 17l6-6 4 4 8-8M15 7h6v6",
    "Répartition des classes": "M5 21V10M12 21V3M19 21v-7",
    "Capteurs de gaz": "M3 8h10a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h7",
    "Confiance du Fog": "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6zM8.5 12l2.5 2.5 4.5-5",
    "Inférence ESP32": "M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4",
    "Température": "M14 14.8V5a2 2 0 0 0-4 0v9.8a4 4 0 1 0 4 0zM12 9v8",
    "Humidité": "M12 3c3.5 4.5 6 7.7 6 11a6 6 0 0 1-12 0c0-3.3 2.5-6.5 6-11z",
    "Indice de dérive": "M3 12h4l3-8 4 16 3-8h4",
    "Dernières mesures": "M12 7v5l3 2M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z",
    "Journal de dérive": "M6 3h12v18H6zM9 8h6M9 12h6M9 16h4"}


def heading(title, hint=""):
    """Titre de carte : pictogramme dans une pastille, titre et sous-titre."""
    icon = ('<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{TITLE_ICONS[title]}"/></svg>')
    sub = f'<div class="muted">{hint}</div>' if hint else ""
    return f'<div class="title"><div class="chip">{icon}</div><div><div class="head">{title}</div>{sub}</div></div>'


def panel(key, title, hint, chart, height=220):
    chart = (chart.properties(height=height, background="transparent")
             .configure_view(strokeWidth=0)
             .configure_axis(labelColor=THEME["muted"], titleColor=THEME["muted"], gridColor=THEME["line"],
                             domainColor=THEME["line"], tickColor=THEME["line"])
             .configure_legend(labelColor=THEME["text"], orient="top", title=None))
    with st.container(key=f"chart_{key}"):
        render(heading(title, hint))
        st.altair_chart(chart, width="stretch", theme=None)


def classe(c):
    return LABELS[c] if c in range(4) else ""


def export(label, data, name):
    """Bouton CSV au format Excel francais (separateur ;, virgule decimale, UTF-8 avec BOM)."""
    if not data:
        return
    # un texte venu du reseau qui commence par = + - @ serait lu comme une formule par un tableur
    safe = [{k: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
             for k, v in d.items()} for d in data]
    csv = pd.DataFrame(safe).to_csv(index=False, sep=";", decimal=",").encode("utf-8-sig")
    st.download_button(label, csv, file_name=name, mime="text/csv", key=name, icon=":material/download:", width="stretch")


ADVICE = ["Aucun signe de dégradation", "Produit encore frais", "À surveiller de près", "Retirer et contrôler"]
ICONS = ["M5 12.5l4.5 4.5L19 7.5", "M5 12.5l4.5 4.5L19 7.5", "M12 6v7M12 17.5v.5", "M12 6v7M12 17.5v.5"]


def state_cell(ts, cls):
    """Carte d'etat : pastille, classe, conseil et echelle de fraicheur legendee."""
    steps = "".join(f'<div class="step{" on" if i == cls else ""}" style="--c:{COLORS[i]}"><i></i><span>{name}</span></div>'
                    for i, name in enumerate(LABELS))
    icon = ('<svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0B1F1D" stroke-width="2.6" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="{ICONS[cls]}"/></svg>')
    return (f'<div class="cell state" style="--c:{COLORS[cls]}"><div class="muted">État du produit à {heure(ts)}</div>'
            f'<div class="now"><div class="badge">{icon}</div><div><div class="val">{LABELS[cls]}</div>'
            f'<div class="advice">{ADVICE[cls]}</div></div></div><div class="steps">{steps}</div></div>')


def history(rows):
    data = []
    for n, (_, payload, edge, fog, proba) in enumerate(reversed(rows), 1):
        p = json.loads(payload)
        data.append(dict(n=n, edge=edge, fog=fog, proba=None if proba is None else proba * 100,
                         temp=p.get("temp"), hum=p.get("hum"), latency=p.get("t_inf_us"), mq=p["mq"]))
    df = pd.DataFrame(data)
    x = alt.X("n:Q", title="Mesure", axis=alt.Axis(tickMinStep=1, tickCount=8, grid=False), scale=alt.Scale(nice=False))

    names = "['Excellent','Bon','Acceptable','Détérioré'][datum.value]"
    classes = df.melt("n", ["fog", "edge"], "source", "classe").dropna()
    classes["source"] = classes.source.map({"fog": "Fog", "edge": "Edge"})
    left, right = st.columns([2, 1])
    with left:
        panel("classes", "Évolution de la fraîcheur", "Classe décidée à chaque mesure, Edge et Fog",
          alt.Chart(classes).mark_line(interpolate="step-after", strokeWidth=2.5).encode(
              x=x, y=alt.Y("classe:Q", title=None, scale=alt.Scale(domain=[0, 3], reverse=True),
                           axis=alt.Axis(values=[0, 1, 2, 3], labelExpr=names)),
              color=alt.Color("source:N", scale=alt.Scale(domain=["Fog", "Edge"], range=["#60A5FA", "#F59E0B"])),
              strokeDash=alt.StrokeDash("source:N", scale=alt.Scale(domain=["Fog", "Edge"], range=[[1, 0], [6, 4]]),
                                        legend=None),
              tooltip=["n", "source", "classe"]))
    with right:
        counts = {k: sum(r[3] == k for r in rows) for k in range(4)}
        render(f'<div class="card dist">{heading("Répartition des classes", f"Sur {len(rows)} mesures")}{bars(counts)}</div>')
    render(sensor_table(df.mq.tolist()))

    def curve(column, color):
        return alt.Chart(df).mark_line(color=color, strokeWidth=1.8).encode(
            x=alt.X("n:Q", title=None, axis=alt.Axis(tickCount=4, tickMinStep=1), scale=alt.Scale(nice=False)),
            y=alt.Y(f"{column}:Q", title=None, scale=alt.Scale(zero=False), axis=alt.Axis(tickCount=4)),
            tooltip=["n", column])

    small = [("proba", "Confiance du Fog", "En %", "#0F9488"), ("latency", "Inférence ESP32", "En µs, simulateur", "#0F9488"),
             ("temp", "Température", "En °C, jeu D2", "#64748B"), ("hum", "Humidité", "En %, jeu D2", "#64748B")]
    for col, (key, title, hint, color) in zip(st.columns(4), small):
        with col:
            panel(key, title, hint, curve(key, color), height=120)


def dismiss(episode):
    st.session_state.dismissed = episode


def banner(ts, episode):
    """Alerte fermable : reste masquee jusqu'a ce qu'un nouvel episode de deterioration commence."""
    if st.session_state.get("dismissed") == episode:
        return
    with st.container(key="banner"):
        text, close = st.columns([20, 1], vertical_alignment="center")
        with text:
            render(f'<div role="alert">Produit détérioré détecté à {heure(ts)}. Retirez-le et contrôlez la viande.</div>')
        close.button("", icon=":material/close:", key="close_banner", help="Masquer cette alerte",
                     on_click=dismiss, args=(episode,))


def fog_view(nmax):
    if not Path(DB).exists():
        st.info(f"Pas encore de base Fog ({DB}). Lancez fog_bridge.py.")
        return
    con = sqlite3.connect(DB, timeout=15)
    try:
        rows = con.execute("SELECT ts, payload, cls_edge, cls_fog, proba_fog FROM mesures "
                           "ORDER BY id DESC LIMIT ?", (nmax,)).fetchall()
        if not rows:
            st.info("Aucune mesure reçue. Démarrez la simulation Wokwi.")
            return
        total, waiting = con.execute("SELECT COUNT(*), COALESCE(SUM(sent_cloud=0),0) FROM mesures").fetchone()
        # dernier id non deteriore : identifie l'episode de deterioration en cours
        episode = con.execute("SELECT COALESCE(MAX(id), 0) FROM mesures WHERE cls_fog IS NOT 3").fetchone()[0]
        node = con.execute("SELECT payload FROM statuts ORDER BY id DESC LIMIT 1").fetchone()
    except sqlite3.OperationalError:
        st.warning("Base Fog occupée, nouvel essai au prochain rafraîchissement.")
        return
    finally:
        con.close()

    ts, _, edge, cls, proba = rows[0]
    pairs = [r[2] == r[3] for r in rows if r[2] is not None]
    agree = f"{sum(pairs) / len(pairs):.0%}" if pairs else "-"
    kpis = [("Accord Edge / Fog", agree, f"Sur {len(pairs)} mesures"),
            ("Confiance du Fog", f"{proba:.0%}" if proba is not None else "-",
             f"Décision Edge : {LABELS[edge] if edge is not None else '-'}"),
            ("Mesures en base", total, f"{waiting} en attente du Cloud")]
    cells = "".join(f'<div class="cell"><div class="muted">{k}</div><div class="val">{v}</div>'
                    f'<div class="muted">{d}</div></div>' for k, v, d in kpis)
    if cls == 3:
        banner(ts, episode)
    render(f'<div class="card strip">{state_cell(ts, cls)}{cells}</div>')

    history(rows)

    if node:
        with st.expander("Dernier statut du nœud"):
            st.json(json.loads(node[0]))


def moment(ts):
    ts = float(ts)
    return datetime.fromtimestamp(ts / 1000 if ts > 1e11 else ts).strftime("%d/%m %H:%M:%S")


def badge(cls):
    if cls not in range(4):
        return '<span class="muted">-</span>'
    return f'<span class="dot" style="background:{COLORS[cls]}"></span>{LABELS[cls]}'


def card(title, hint, columns, rows, empty):
    """Carte avec tableau ; les cellules de rows sont du HTML deja echappe."""
    if rows:
        th = "".join(f"<th>{c}</th>" for c in columns)
        tr = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in r) + "</tr>" for r in rows)
        body = f'<div class="scroll"><table><tr>{th}</tr>{tr}</table></div>'
    else:
        body = f'<div class="empty muted">{empty}</div>'
    return f'<div class="card">{heading(title, hint)}{body}</div>'


def cloud_view():
    stats = get("/api/mesures/stats")
    if stats is None:
        st.error(f"API Cloud injoignable ({CLOUD}). Les mesures restent en tampon au Fog.")
        return
    model = get("/api/modele/version")
    retrain = get("/api/reentrainement") or {}
    recent = get("/api/mesures/recent?limit=50") or []
    drift = get("/api/derive") or []
    counts = {int(k): n for k, n in stats["par_classe_fog"].items() if k in ("0", "1", "2", "3")}

    agree = retrain.get("accord_edge_fog_recent")
    need = retrain.get("needs_retrain")
    limits = retrain.get("seuils", {})
    decision = "-" if need is None else "Nécessaire" if need else "Non requis"
    color = "var(--text)" if need is None else COLORS[3] if need else COLORS[0]
    reasons = "; ".join(retrain.get("raisons", [])) or "Aucun critère atteint"
    kpis = [("Mesures reçues", stats["total"], f"Dernière le {moment(recent[0]['recu'])}" if recent else "Aucune", ""),
            ("Accord Edge / Fog", "-" if agree is None else f"{agree:.0%}",
             f"Minimum attendu : {limits['accord_min']:.0%}" if "accord_min" in limits else "Mesures récentes", ""),
            ("Version du modèle", f"v{model['version']}" if model else "-",
             f"F1 macro {model['f1']:.3f}" if model else "Aucun modèle enregistré", ""),
            ("Ré-entraînement", decision, html.escape(reasons) if retrain else "Indisponible", f"color:{color}")]
    cells = "".join(f'<div class="cell"><div class="muted">{k}</div><div class="val" style="{css}">{v}</div>'
                    f'<div class="muted">{d}</div></div>' for k, v, d, css in kpis)
    render(f'<div class="card strip cloud">{cells}</div>')

    left, right = st.columns([1, 1])
    with left:
        title = heading("Répartition des classes", f"Décisions du Fog, sur {sum(counts.values())} mesures")
        render(f'<div class="card pair">{title}{bars(counts)}</div>')
    with right:
        limit = limits.get("indice_derive", 1.0)
        if drift:
            df = pd.DataFrame([dict(date=datetime.fromtimestamp(d["ts"]).isoformat(), indice=d["baseline_shift"],
                                    capteur=d["sensor"]) for d in drift])
            base = alt.Chart(df).encode(x=alt.X("date:T", title=None, axis=alt.Axis(format="%H:%M", tickCount=5)),
                                        y=alt.Y("indice:Q", title=None))
            line = base.mark_line(color="#60A5FA", strokeWidth=2)
            points = base.mark_circle(size=60, opacity=1).encode(
                color=alt.condition(alt.datum.indice >= limit, alt.value(COLORS[3]), alt.value("#60A5FA")),
                tooltip=[alt.Tooltip("date:T", format="%d/%m %H:%M:%S"), "capteur", "indice"])
            rule = alt.Chart(pd.DataFrame({"seuil": [limit]})).mark_rule(
                color=COLORS[3], strokeDash=[6, 4]).encode(y="seuil:Q")
            panel("drift", "Indice de dérive", f"Seuil d'alerte : {limit:g}", line + rule + points, height=160)
        else:
            render(f'<div class="card pair">{heading("Indice de dérive")}'
                   '<div class="empty muted">Aucune dérive détectée.</div></div>')

    rows = []
    for m in recent:
        edge, fog = m["cls_edge"], m["cls_fog"]
        match = "-" if edge is None or fog is None else "Oui" if edge == fog else f'<b style="color:{COLORS[2]}">Non</b>'
        rows.append([moment(m["recu"]), html.escape(str(m["node"] or "-")), html.escape(str(m["seq"])),
                     badge(edge), badge(fog), match])
    render(card("Dernières mesures", f"Les {len(rows)} plus récentes",
                ["Reçue le", "Nœud", "N°", "Edge", "Fog", "Accord"], rows, "Aucune mesure."))
    render(card("Journal de dérive", f"{len(drift)} événements",
                ["Date", "Nœud", "Capteur", "Indice"],
                [[moment(d["ts"]), html.escape(str(d["node"] or "-")), html.escape(str(d["sensor"] or "-")),
                  f'{d["baseline_shift"]:.2f}' if d["baseline_shift"] is not None else "-"] for d in drift],
                "Aucune dérive détectée."))


NOSE = ('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 48 48"><path d="M24 2 43 9v14c0 11-7.500 19-19 23C12.500 42 5 34 5 23V9Z" fill="#0F766E"/>'
        '<g fill="none" stroke="#FFFFFF" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M25 11c0 7 9 14 9 18.500 0 3.500-4 4.500-7 3-1.500 2-4.500 2.500-6.500 1"/></g><g fill="none" stroke="#5EEAD4" stroke-width="2.400" stroke-linecap="round"><path d="M11 20c2.500-2 4.500 2 7 0"/><path d="M11 26.500c2.500-2 4.500 2 7 0"/></g></svg>')

with st.container(key="bar"):
    left, middle, bell_slot, export_slot, right = st.columns([4.4, 1.2, .9, 1, 1], vertical_alignment="center")
    with left:
        render(f'<div class="logo"><div class="mark">{NOSE}</div><div><div class="brand">NoseGuard</div>'
               '<div class="sub">Nez électronique Edge-Fog-Cloud. Prototype de recherche, non certifié.</div></div></div>')
    with middle:
        st.toggle("Mode sombre", value=True, key="dark")
    with right:
        with st.popover("Réglages", width="stretch"):
            auto = st.toggle("Actualisation auto", value=True)
            refresh = st.slider("Intervalle (s)", 2, 30, 5)
            nmax = st.slider("Mesures affichées", 50, 1000, 300, 50)


def read_alerts():
    if not Path(DB).exists():
        return [], 0
    con = sqlite3.connect(DB, timeout=5)
    try:
        latest = con.execute("SELECT id, ts, node FROM alertes ORDER BY id DESC LIMIT 8").fetchall()
        seen = st.session_state.get("seen", 0)
        unread = con.execute("SELECT COUNT(*) FROM alertes WHERE id > ?", (seen,)).fetchone()[0]
        return latest, unread
    except sqlite3.OperationalError:
        return [], 0
    finally:
        con.close()


def mark_read(last_id):
    st.session_state.seen = last_id


@st.fragment(run_every=refresh if auto else None)
def bell():
    latest, unread = read_alerts()
    with st.container(key="bell_hot" if unread else "bell_ok"):
        icon = ":material/notifications_active:" if unread else ":material/notifications:"
        with st.popover(f"{unread}" if unread else "Alertes", icon=icon, width="stretch"):
            if not latest:
                render('<div class="muted">Aucune alerte.</div>')
                return
            render("".join(f'<div class="note"><b>Produit détérioré</b><br>{heure(t)}, {html.escape(str(n))}</div>'
                           for _, t, n in latest))
            st.button("Marquer comme lues", on_click=mark_read, args=(latest[0][0],), disabled=not unread)


with bell_slot:
    bell()


def stamp(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def fog_rows(limit):
    if not Path(DB).exists():
        return []
    con = sqlite3.connect(DB, timeout=5)
    try:
        rows = con.execute("SELECT ts, payload, cls_edge, cls_fog, proba_fog FROM mesures "
                           "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        con.close()
    data = []
    for t, payload, edge, fog, proba in reversed(rows):
        m = json.loads(payload)
        data.append({"date": stamp(t), "edge": classe(edge), "fog": classe(fog), "confiance_fog": proba,
                     "temperature": m.get("temp"), "humidite": m.get("hum"), "inference_us": m.get("t_inf_us"),
                     **dict(zip(SENSORS, m["mq"]))})
    return data


@st.fragment(run_every=refresh if auto else None)
def exports():
    with st.popover("Exporter", icon=":material/download:", width="stretch"):
        fog = fog_rows(nmax)
        cloud = [{"recue_le": stamp(m["recu"]), "noeud": m["node"], "numero": m["seq"],
                  "edge": classe(m["cls_edge"]), "fog": classe(m["cls_fog"]), "event_id": m["event_id"],
                  "session_id": m["session_id"]} for m in get("/api/mesures/recent?limit=500") or []]
        drift = [{"date": stamp(d["ts"]), "noeud": d["node"], "capteur": d["sensor"],
                  "indice": d["baseline_shift"]} for d in get("/api/derive") or []]
        export(f"Mesures Fog ({len(fog)})", fog, "noseguard_fog_mesures.csv")
        export(f"Mesures Cloud ({len(cloud)})", cloud, "noseguard_cloud_mesures.csv")
        export(f"Journal de dérive ({len(drift)})", drift, "noseguard_derive.csv")
        if not (fog or cloud or drift):
            render('<div class="muted">Rien à exporter.</div>')


with export_slot:
    exports()


def show(name):
    st.session_state.view = name


@st.fragment(run_every=refresh if auto else None)
def page():
    view = st.session_state.get("view", "Fog")
    with st.container(key="nav"):
        for col, name, label in zip(st.columns(2), ["Fog", "Cloud"], ["Fog (local)", "Cloud (global)"]):
            col.button(label, on_click=show, args=(name,), width="stretch",
                       type="primary" if view == name else "secondary")
    render(f'<div class="pills"><span class="pill">{status("Broker", up(BHOST, BPORT))}</span>'
           f'<span class="pill">{status("Cloud", get("/api/sante") is not None)}</span></div>')
    if view == "Cloud":
        cloud_view()
    else:
        fog_view(nmax)


page()