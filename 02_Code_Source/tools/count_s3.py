"""NoseGuard - comptage du trafic Edge a partir du moniteur serie Wokwi (etude S3, tache 7.1).

Usage : python count_s3.py serie_s1.txt [serie_s3.txt]
Copier tout le contenu du moniteur serie dans un fichier texte (un par essai).
Compte : messages publies, mesures non emises (mode S3), octets sur le fil [M], etendue des seq.
"""
import re
import sys

def analyse(path):
    txt = open(path, encoding="utf-8", errors="replace").read().splitlines()
    pub = [int(m.group(1)) for l in txt if (m := re.search(r"publie m2i2a/\S+/inference \((\d+) o\)", l))]
    skip = sum(1 for l in txt if "S3 : mesure non emise" in l)
    seqs = [int(m.group(1)) for l in txt if (m := re.search(r"\[INF\] seq=(\d+) ligne=", l))]
    alert = sum(1 for l in txt if "ALERTE publiee" in l)
    # Chaque mesure produit UNE issue dans la tache de communication, dans l'ordre : publication,
    # "non emise" (S3) ou echec. La k-ieme issue correspond donc a la k-ieme mesure (sauf mesures perdues).
    infs = [(int(m.group(1)), int(m.group(2)), m.group(3)) for l in txt
            if (m := re.search(r"\[INF\] seq=(\d+) ligne=(\d+) -> (\w+)", l))]
    issues = [("pub" if "publie m2i2a/" in l else "skip" if "non emise" in l else "fail")
              for l in txt if ("publie m2i2a/" in l and "/inference" in l) or "S3 : mesure non emise" in l
              or "echec publication" in l]
    seq_pub = [infs[k] for k, t in enumerate(issues) if t == "pub" and k < len(infs)]
    stats = [l for l in txt if l.startswith("[STAT]")]
    dropped = int(m.group(1)) if stats and (m := re.search(r'"dropped":(\d+)', stats[-1])) else 0
    echecs = sum(1 for l in txt if "MQTT echec" in l)
    conn = [int(m.group(1)) for l in txt if (m := re.search(r"\[C-CONN\] (\d+) us", l))]
    sess = sorted({m.group(1) for l in txt if (m := re.search(r"Session : (wk-\w+)", l))})
    return {"fichier": path, "sessions": sess, "mesures_faites": len(seqs),
            "seq": (min(seqs), max(seqs)) if seqs else None,
            "messages_publies": len(pub), "non_emis_S3": skip,
            "octets_total": sum(pub), "octets_par_message": round(sum(pub) / len(pub), 1) if pub else 0,
            "seq_publies": [f"{a}(l{b}:{c})" for a, b, c in seq_pub] if len(seq_pub) <= 20 else "(trop long : S1/S2)",
            "alertes": alert, "mesures_perdues_file_pleine": dropped,
            "echecs_connexion_MQTT": echecs,
            "connexion_la_plus_longue_s": round(max(conn) / 1e6, 1) if conn else 0}

res = [analyse(p) for p in sys.argv[1:]]
for r in res:
    print(f"\n== {r['fichier']}")
    for k, v in r.items():
        if k != "fichier":
            print(f"  {k:20s}: {v}")
if len(res) == 2 and res[0]["octets_total"]:
    a, b = res
    print(f"\nReduction du trafic S3 / S1-S2 : messages {100*(1-b['messages_publies']/a['messages_publies']):.0f} %, "
          f"octets {100*(1-b['octets_total']/a['octets_total']):.0f} %")
    if a["mesures_perdues_file_pleine"] or b["mesures_perdues_file_pleine"]:
        print("ATTENTION : des mesures ont ete perdues (coupures MQTT) -> la comparaison est faussee ; "
              "refaire l'essai jusqu'a mesures_perdues_file_pleine = 0.")
    print("A comparer a nombre de mesures egal (mesures_faites) : "
          f"{a['mesures_faites']} vs {b['mesures_faites']}")
