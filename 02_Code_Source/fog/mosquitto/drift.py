"""NoseGuard - moniteur de derive des capteurs MQ (Fog, tache 6.4).

Pour chaque noeud, accumule des fenetres de N mesures brutes ; a la fin d'une fenetre, calcule le SPE moyen
(erreur de reconstruction ACP, voir ia/make_baseline_derive.py) et renvoie un evenement :
  {"sensor": capteur qui contribue le plus, "spe": SPE moyen, "indice": spe / seuil}
indice >= 1 : derive suspectee. Desactive (update renvoie None) si la base de reference est absente.
"""
import json
from pathlib import Path
import numpy as np


class DriftMonitor:
    def __init__(self, path):
        self.ok = False
        p = Path(path)
        if not p.exists():
            return
        b = json.loads(p.read_text(encoding="utf-8"))
        self.names = b["features"]
        self.mean, self.scale = np.array(b["mean"]), np.array(b["scale"])
        self.center, self.P = np.array(b["center"]), np.array(b["components"])
        self.window, self.seuil = int(b["window"]), float(b["seuil"])
        self.buf = {}
        self.ok = True

    def update(self, node, mq):
        if not self.ok or len(mq) != len(self.names):
            return None
        z = (np.array(mq, dtype=float) - self.mean) / self.scale
        r = (z - self.center) - (z - self.center) @ self.P.T @ self.P
        b = self.buf.setdefault(node, [])
        b.append(r ** 2)
        if len(b) < self.window:
            return None
        contrib = np.mean(b, axis=0)
        self.buf[node] = []
        spe = float(contrib.sum())
        return {"sensor": self.names[int(np.argmax(contrib))], "spe": round(spe, 3), "indice": round(spe / self.seuil, 3)}
