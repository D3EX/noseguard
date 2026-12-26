"""NoseGuard - estimation de l'energie du noeud Edge [E] (tache 7.1, hypothese H3).

Aucune mesure electrique : c'est un CALCUL a partir de valeurs des manuels Winsen (alimentation du chauffage 5 V)
et de la fiche de l'ESP32. Deux hypotheses sur le chauffage :
  - nominal : I = 5 V / RH (resistance du chauffage a temperature ambiante, valeur centrale) ;
  - maximal : I = PH / 5 V (puissance maximale de chauffage donnee par le fabricant).
La duree d'une emission Wi-Fi (T_TX) ne peut pas etre mesuree sous Wokwi : on fait varier T_TX (analyse de sensibilite).
Usage : python energie_estimee.py
"""
# capteur : (RH nominale en ohms, PH maximale en mW, source) - manuels Winsen, consultes le 23/12/2026
SENSORS = {
    "MQ-2":   (30, 950,  "winsen-sensor.com/d/files/manual/mq-2.pdf, v1.6 (2021-07-01)"),
    "MQ-3":   (29, 900,  "manuel Winsen MQ-3 v1.3 (2014-05-01), copie Mouser ; d'autres copies donnent 31 ohms"),
    "MQ-4":   (28, 1000, "winsen-sensor.com/d/files/manual/mq-4.pdf, v1.6 (PH <= 1 W ; la v1.4 donnait 26 ohms, 950 mW)"),
    "MQ-5":   (26, 950,  "manuel Winsen MQ-5 v1.5 (2018-04-01), copie SparkFun"),
    "MQ-135": (30, 950,  "winsen-sensor.com/manual/mq135.html (cite au Jalon 2, [16])"),
    "MQ-136": (29, 900,  "manuel Winsen MQ-136 v1.4, copie SparkFun"),
    "MQ-137": (30, 950,  "winsen-sensor.com/d/files/manual/mq137.pdf"),
    "MQ-138": (30, 950,  "winsen-sensor.com/d/files/manual/mq138.pdf, v1.6 (2021-07-01)"),
}
I_TX = 240.0      # mA pendant une emission Wi-Fi (fiche ESP32 [14])
I_IDLE = 50.0     # mA hors emission (plage 30-68 mA a 240 MHz, radio inactive)
FENETRE_S = 300.0 # 61 mesures x 5 s
# nombre de messages emis sur la fenetre, MESURE sous Wokwi (count_s3.py)
SCENARIOS = {"S1/S2 (chaque mesure)": 61, "S3 classe constante": 5, "S3 avec changements": 8}
T_TX_VALEURS = (0.01, 0.05, 0.3)    # secondes : 0,3 s = hypothese du rapport Jalon 2 (prudente)

heat_nominal = sum(5.0 / rh * 1000 for rh, _, _ in SENSORS.values())      # mA
heat_max = sum(ph / 5.0 for _, ph, _ in SENSORS.values())                 # mA


def esp32_ma(n_msg, t_tx):
    t = n_msg * t_tx
    return (t * I_TX + (FENETRE_S - t) * I_IDLE) / FENETRE_S


if __name__ == "__main__":
    print("Chauffage des 8 capteurs MQ (5 V) :")
    for k, (rh, ph, src) in SENSORS.items():
        print(f"  {k:7s} RH={rh:2d} ohm -> {5000 / rh:5.1f} mA nominal ; PH<={ph:4d} mW -> {ph / 5:5.1f} mA maximal   [{src}]")
    print(f"  TOTAL : nominal {heat_nominal:.0f} mA ; maximal {heat_max:.0f} mA\n")
    for t_tx in T_TX_VALEURS:
        print(f"== T_TX = {t_tx} s par emission")
        print(f"{'scenario':24s} {'ESP32 mA':>9s} | {'total nominal':>14s} {'mAh/j':>7s} | {'total maximal':>14s} {'mAh/j':>7s} | {'chauffage %':>11s} {'ecart vs S1/S2':>15s}")
        ref_n = ref_h = None
        for name, n in SCENARIOS.items():
            e = esp32_ma(n, t_tx); tn, th = heat_nominal + e, heat_max + e
            ref_n = ref_n or tn; ref_h = ref_h or th
            print(f"{name:24s} {e:9.2f} | {tn:14.1f} {tn * 24:7.0f} | {th:14.1f} {th * 24:7.0f} | "
                  f"{100 * heat_nominal / tn:5.1f}-{100 * heat_max / th:4.1f}% {100 * (tn - ref_n) / ref_n:6.2f}/{100 * (th - ref_h) / ref_h:5.2f}%")
        print()
    print("H3 (seuils du rapport Jalon 2) : chauffage > 90 % de l'energie ET ecart S1/S2 vs S3 < 5 %.")
