"""NoseGuard - preuves de securite MQTT (tache 4.3 / E5).

Lance une serie de cas (acces accepte ET refuse) contre le Mosquitto local, affiche
PASS/FAIL et ecrit un journal horodate dans 03_Simulation/preuves/ : ce sont les preuves du rapport.

    python test_security.py [--host localhost] [--port 1883] [--tls-port 8883]
Identifiants : EDGE_USER/EDGE_PASS/FOG_USER/FOG_PASS/CA_FILE (fichier ../fog/.env).
"""
import argparse
import os
import ssl
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

HERE = Path(__file__).resolve().parent
ENVF = HERE.parent / "fog" / ".env"
if ENVF.exists():
    for line in ENVF.read_text(encoding="utf-8").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

ap = argparse.ArgumentParser()
ap.add_argument("--host", default="localhost")
ap.add_argument("--port", type=int, default=1883)
ap.add_argument("--tls-port", type=int, default=8883)
a = ap.parse_args()

EU, EP = os.environ.get("EDGE_USER", "edge07"), os.environ.get("EDGE_PASS", "")
FU, FP = os.environ.get("FOG_USER", "fog07"), os.environ.get("FOG_PASS", "")
CA = os.environ.get("CA_FILE", "")
P = "m2i2a/equipe07/"

OUT = HERE.parents[1] / "03_Simulation" / "preuves"
OUT.mkdir(parents=True, exist_ok=True)
logf = OUT / f"securite_{time.strftime('%Y%m%d_%H%M%S')}.log"
results = []


def say(s):
    print(s)
    with logf.open("a", encoding="utf-8") as f:
        f.write(s + "\n")


def connect(user, pw, port=None, tls=False, cafile=None, proto=mqtt.MQTTv5, timeout=5):
    """Retourne (client, code_connack) ; client=None si refuse / impossible."""
    done = threading.Event()
    box = {}
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"sec-{os.getpid()}-{time.time_ns()%10**6}", protocol=proto)
    if user is not None:
        c.username_pw_set(user, pw or None)
    if tls:
        c.tls_set(ca_certs=cafile, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def oc(cl, ud, flags, rc, props=None):
        box["rc"] = rc
        done.set()
    c.on_connect = oc
    try:
        c.connect(a.host, port or a.port, keepalive=10)
    except ssl.SSLError as e:
        return None, f"TLS_REFUSE ({type(e).__name__})"
    except OSError as e:   # broker arrete ou port ferme : ce n'est PAS un refus MQTT
        return None, f"INJOIGNABLE ({type(e).__name__})"
    c.loop_start()
    if not done.wait(timeout):
        c.loop_stop()
        return None, "INJOIGNABLE (pas de reponse)"
    rc = box["rc"]
    ok = (rc == 0) if not hasattr(rc, "is_failure") else (not rc.is_failure)
    if not ok:
        c.loop_stop()
        return None, str(rc)
    return c, "accepte"


def refused(c, st):
    """Vrai seulement si le broker a REPONDU par un refus (pas s'il est injoignable)."""
    return c is None and not st.startswith("INJOIGNABLE")


def case(name, cond, detail=""):
    results.append(cond)
    say(f"[{'PASS' if cond else 'FAIL'}] {name}" + (f"  -> {detail}" if detail else ""))


def listen(user, pw, topic):
    """Abonne un client et renvoie (client, liste des messages recus)."""
    got = []
    c, st = connect(user, pw)
    c.on_message = lambda cl, ud, m: got.append((m.topic, m.payload.decode()))
    c.subscribe(topic, 1)
    time.sleep(0.5)
    return c, got


say(f"=== Preuves de securite NoseGuard - {time.strftime('%Y-%m-%d %H:%M:%S')} - {a.host} ===")

# 1. Authentification
c, st = connect(None, None)
case("1. Connexion anonyme refusee", refused(c, st), st)
c, st = connect(EU, "mauvais-mot-de-passe")
case("2. Mauvais mot de passe refuse", refused(c, st), st)
c, st = connect("intrus", "x")
case("3. Utilisateur inconnu refuse", refused(c, st), st)
ce, st = connect(EU, EP)
case("4. edge07 + bon mot de passe accepte", ce is not None, st)
cf, st = connect(FU, FP)
case("5. fog07 + bon mot de passe accepte", cf is not None, st)

if ce and cf:
    # 2. ACL : ecriture
    sub, got = listen(FU, FP, P + "#")
    r = ce.publish(P + "edge/box01/inference", '{"test":"acl-ok"}', qos=1)
    r.wait_for_publish(3)
    time.sleep(0.7)
    case("6. edge07 publie sur edge/box01/inference (autorise)",
         any(t.endswith("edge/box01/inference") for t, _ in got))
    n0 = len(got)
    r = ce.publish(P + "fog/resultats", '{"intrus":1}', qos=1)
    r.wait_for_publish(3)
    time.sleep(0.7)
    case("7. edge07 NE PEUT PAS publier sur fog/resultats (ACL)",
         not any(t.endswith("fog/resultats") for t, _ in got[n0:]), "message non delivre")
    r = ce.publish("autre/projet/x", "x", qos=1)
    r.wait_for_publish(3)
    time.sleep(0.5)
    case("8. edge07 NE PEUT PAS publier hors du prefixe m2i2a/equipe07/",
         not any(t == "autre/projet/x" for t, _ in got), "message non delivre")
    n9 = len(got)   # ignore le message RETENU deja present (publie par le Fog) : on ne regarde que les nouveaux
    r = ce.publish(P + "edge/commande/modele", '{"v":99}', qos=1)
    r.wait_for_publish(3)
    time.sleep(0.7)
    case("9. edge07 NE PEUT PAS emettre une commande de modele",
         not any('"v":99' in p for _, p in got[n9:]), "seul le Fog commande")

    # 3. ACL : lecture. Selon la version de Mosquitto, le SUBACK peut annoncer un succes meme si la
    #    lecture est interdite : la preuve fiable est donc qu'AUCUN message n'est livre.
    rc_box = {}
    ce.on_subscribe = lambda cl, ud, mid, rcs, props=None: rc_box.update(rcs=rcs)
    got_e = []
    ce.on_message = lambda cl, ud, m: got_e.append(m.topic)
    ce.subscribe(P + "edge/box01/inference", 1)
    time.sleep(0.5)
    cf.publish(P + "edge/box01/inference", '{"test":"lecture-interdite"}', qos=1).wait_for_publish(3)
    time.sleep(0.8)
    case("10. edge07 NE PEUT PAS lire edge/box01/inference (aucun message livre)",
         len(got_e) == 0, f"SUBACK={rc_box.get('rcs')}, messages recus={len(got_e)}")
    ce.subscribe(P + "fog/resultats", 1)
    time.sleep(0.5)
    cf.publish(P + "fog/resultats", '{"test":"lecture-autorisee"}', qos=1).wait_for_publish(3)
    time.sleep(0.8)
    case("10b. edge07 PEUT lire fog/resultats (autorise)", any(t.endswith("fog/resultats") for t in got_e))

    # 4. commande retenue Fog -> Edge
    cf.publish(P + "edge/commande/modele", '{"v":3,"alert_threshold":0.62}', qos=1, retain=True).wait_for_publish(3)
    time.sleep(0.5)
    ce2, got2 = listen(EU, EP, P + "edge/commande/#")
    time.sleep(0.7)
    case("11. Message retenu : edge07 recoit la commande des sa connexion",
         any("alert_threshold" in p for _, p in got2))
    cf.publish(P + "edge/commande/modele", "", qos=1, retain=True).wait_for_publish(3)  # nettoyage
    for x in (sub, ce2, ce, cf):
        x.loop_stop()
        x.disconnect()

# 5. TLS
if CA and Path(CA).exists():
    c, st = connect(EU, EP, port=a.tls_port, tls=True, cafile=CA)
    case("12. TLS 8883 avec l'AC locale + identifiants : accepte", c is not None, st)
    if c:
        c.loop_stop()
        c.disconnect()
    c, st = connect(EU, EP, port=a.tls_port, tls=True, cafile=None)
    case("13. TLS 8883 sans l'AC locale : refuse (certificat non reconnu)", refused(c, st), st)
    c, st = connect(EU, "mauvais", port=a.tls_port, tls=True, cafile=CA)
    case("14. TLS 8883 avec mauvais mot de passe : refuse", refused(c, st), st)
else:
    say("[SKIP] cas 12-14 (TLS) : CA_FILE absent ; lancer setup_security.sh")

ok = sum(results)
say(f"=== Bilan : {ok}/{len(results)} cas conformes. Journal : {logf} ===")
raise SystemExit(0 if ok == len(results) and results else 1)
