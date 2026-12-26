
"""NoseGuard - Analyse du test de coupure du broker MQTT (tache 7.1)."""

import argparse
import re
import sqlite3
from datetime import datetime


def extraire_heure(ligne):
    """Extrait l'heure du journal."""
    m = re.search(r"(\d{2}:\d{2}:\d{2}\.\d+)", ligne)
    if not m:
        return None
    return datetime.strptime(m.group(1), "%H:%M:%S.%f")


def analyser():
    parser = argparse.ArgumentParser(
        description="Analyse du test de coupure NoseGuard"
    )
    parser.add_argument("log", help="Fichier journal")
    parser.add_argument("--db", default=None, help="Base SQLite Fog")
    args = parser.parse_args()

    with open(args.log, encoding="utf-16", errors="replace") as f:
      lignes = f.read().splitlines()

    session = None
    sent = None
    last_seq = None
    erreurs_publication = set()
    events = []

    # Lecture du journal
    for ligne in lignes:
        heure = extraire_heure(ligne)

        # Identifiant de session
        m = re.search(
            r"\[EMU\]\s+Session\s*:\s*([a-fA-F0-9-]+)",
            ligne,
            re.I
        )
        if m:
            session = m.group(1)

        # Nombre de messages traités par l'émulateur
        m = re.search(
            r"\[EMU\]\s*(\d+)\s+messages\s+envoyes",
            ligne,
            re.I
        )
        if m:
            sent = int(m.group(1))

        # Erreurs de publication
        m = re.search(r"Erreur publication seq=(\d+)", ligne, re.I)
        if m:
            erreurs_publication.add(int(m.group(1)))

        if heure is None:
            continue

        # Dernière séquence observée
        m = re.search(r"\[EMU\]\s+seq=(\d+)", ligne)
        if m:
            last_seq = int(m.group(1))

        # Déconnexion MQTT
        if re.search(r"\[EMU\]\s+deconnecte", ligne, re.I):
            events.append(("deco", heure, last_seq))

        # Reconnexion MQTT réussie
        if re.search(
            r"\[EMU\]\s+CONNACK\s*:\s*Success",
            ligne,
            re.I
        ):
            events.append(("conn", heure, last_seq))

    print("\n========== RAPPORT NOSEGUARD ==========")
    print("Session :", session if session else "NON DETECTEE")
    print("Messages traites :", sent if sent is not None else "NON DETECTE")
    print("Erreurs de publication :", len(erreurs_publication))

    # Analyse des coupures
    ruptures = []
    pending = None

    for kind, heure, seq in events:
        if kind == "deco":
            if pending is None:
                pending = (heure, seq)

        elif kind == "conn" and pending is not None:
            debut, seq_debut = pending
            duree = (heure - debut).total_seconds()

            if duree < 0:
                duree += 24 * 3600

            ruptures.append((debut, heure, duree, seq_debut, seq))
            pending = None

    print("\n========== ANALYSE MQTT ==========")

    if ruptures:
        for i, (debut, fin, duree, seq_debut, seq_fin) in enumerate(
            ruptures, 1
        ):
            print(f"\nCoupure {i}")
            print("Déconnexion :", debut.time())
            print("Reconnexion :", fin.time())
            print(f"Durée : {duree:.2f} secondes")
            print("Dernière séquence avant reconnexion :", seq_fin)
    else:
        print("Aucune paire déconnexion/reconnexion détectée.")

    # Analyse de la base Fog
    if not args.db:
        print("\nBase Fog non fournie.")
        print("\n=======================================")
        return

    if not session or sent is None:
        print("\nAnalyse Fog impossible : session ou nombre de messages absent.")
        print("\n=======================================")
        return

    try:
        con = sqlite3.connect(args.db)

        colonnes = {
            row[1] for row in con.execute(
                "PRAGMA table_info(mesures)"
            ).fetchall()
        }

        if "session_id" not in colonnes or "seq" not in colonnes:
            print("\nErreur : colonnes session_id ou seq absentes.")
            return

        rows = con.execute(
            """
            SELECT DISTINCT seq
            FROM mesures
            WHERE session_id = ?
            AND seq IS NOT NULL
            """,
            (session,)
        ).fetchall()

        sequences = {int(row[0]) for row in rows}

        attendus = set(range(sent))
        recus = sequences & attendus
        manquants = sorted(attendus - sequences)
        supplementaires = sorted(sequences - attendus)

        print("\n========== ANALYSE FOG ==========")
        print("Session analysée :", session)
        print(f"Messages reçus par Fog : {len(recus)} / {sent}")
        print(f"Messages manquants : {len(manquants)}")
        print(f"Séquences supplémentaires : {len(supplementaires)}")

        # Regroupement des séquences manquantes
        plages = []

        if manquants:
            debut = precedent = manquants[0]

            for seq in manquants[1:]:
                if seq == precedent + 1:
                    precedent = seq
                else:
                    plages.append((debut, precedent))
                    debut = precedent = seq

            plages.append((debut, precedent))

        resultat = ", ".join(
            f"{a}-{b}" if a != b else str(a)
            for a, b in plages
        )

        print("Séquences manquantes :", resultat or "Aucune")

        taux = len(manquants) / sent * 100 if sent else 0
        print(f"Taux de perte : {taux:.2f} %")

        print("\n=======================================")

    except sqlite3.Error as e:
        print("\nErreur SQLite :", e)

    finally:
        if "con" in locals():
            con.close()


if __name__ == "__main__":
    analyser()
