
"""NoseGuard - analyse du test de coupure du broker (tache 7.1).

Analyse :
- Session de l'emulateur
- Nombre de messages envoyes
- Deconnexion et reconnexion MQTT
- Duree de la coupure
- Messages recus par le Fog
- Messages perdus
"""

import argparse
import re
import sqlite3
from datetime import datetime


def extraire_heure(ligne):
    """Extrait l'horodatage PowerShell."""
    m = re.search(r"(\d{2}:\d{2}:\d{2}\.\d+)", ligne)
    if not m:
        return None

    return datetime.strptime(m.group(1), "%H:%M:%S.%f")


def analyser():
    ap = argparse.ArgumentParser()
    ap.add_argument("log")
    ap.add_argument("--db", default=None)
    args = ap.parse_args()

    with open(args.log, encoding="utf-8-sig",
              errors="replace") as f:
        lignes = f.read().splitlines()

    session = None
    sent = None
    last_seq = None
    events = []

    for ligne in lignes:
        t = extraire_heure(ligne)

        if t is None:
            continue

        # Session
        m = re.search(r"Session\s*:\s*([a-fA-F0-9-]+)", ligne)
        if m:
            session = m.group(1)

        # Derniere sequence observee
        m = re.search(r"\[EMU\]\s+seq=(\d+)", ligne)
        if m:
            last_seq = int(m.group(1))

        # Deconnexion
        if re.search(r"\[EMU\]\s*deconnecte", ligne, re.I):
            events.append(("deco", t, last_seq))

        # Reconnexion
        if re.search(r"\[EMU\]\s*CONNACK\s*:\s*Success", ligne, re.I):
            events.append(("conn", t, last_seq))

        # Nombre de messages
        m = re.search(
            r"\[EMU\]\s*(\d+)\s+messages envoyes",
            ligne,
            re.I
        )
        if m:
            sent = int(m.group(1))

    print("\n========== RAPPORT NOSEGUARD ==========")
    print(f"Session : {session}")
    print(f"Messages envoyes : {sent}")

    # Analyse des coupures
    ruptures = []
    pending = None

    for kind, t, seq in events:
        if kind == "deco" and pending is None:
            pending = (t, seq)

        elif kind == "conn" and pending is not None:
            ruptures.append((pending[0], t, pending[1], seq))
            pending = None

    if ruptures:
        for i, (t0, t1, s0, s1) in enumerate(ruptures, 1):
            duree = (t1 - t0).total_seconds()

            print(f"\nCoupure {i}")
            print(f"Deconnexion : {t0.time()}")
            print(f"Reconnexion : {t1.time()}")
            print(f"Duree : {duree:.2f} secondes")
            print(f"Sequence : {s0} -> {s1}")
    else:
        print("\nAucune paire de deconnexion/reconnexion detectee.")

    # Analyse de la base Fog
    if args.db and session and sent is not None:

        con = sqlite3.connect(args.db)

        try:
            rows = con.execute(
                "SELECT seq FROM mesures WHERE session_id=?",
                (session,)
            ).fetchall()

            sequences = {int(r[0]) for r in rows}

            recus = len(sequences)
            attendus = set(range(sent))
            manquants = sorted(attendus - sequences)
            supplementaires = sorted(sequences - attendus)

            print("\n========== ANALYSE FOG ==========")
            print(f"Messages recus : {recus} / {sent}")
            print(f"Messages perdus : {len(manquants)}")
            print(f"Messages supplementaires : {len(supplementaires)}")

            # Regroupement des sequences manquantes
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
                f"{x}-{y}" if x != y else str(x)
                for x, y in plages
            )

            print("Sequences perdues :", resultat or "Aucune")

            if sent > 0:
                taux = len(manquants) / sent * 100
                print(f"Taux de perte : {taux:.2f} %")

        except sqlite3.Error as e:
            print(f"Erreur SQLite : {e}")

        finally:
            con.close()

    elif args.db:
        print("\nAnalyse Fog impossible : session ou nombre de messages absent.")

    print("\n=======================================")


if __name__ == "__main__":
    analyser()
