# NoseGuard - nez électronique Edge-Fog-Cloud (Équipe OSMION 07)

Module Systèmes Embarqués et IoT - Master 2 I2A - UMBB 2026-2027
Encadrant : Dr. Djerbi - Voie Recherche

NoseGuard classe la fraîcheur de la viande de bœuf en 4 classes (excellent, bon,
acceptable, détérioré) à partir de 8 capteurs de gaz MQ et d'un capteur
température/humidité (jeu de données D2, Mendeley). L'inférence tourne sur un ESP32
simulé (Edge), les résultats passent par MQTT vers le Fog (passerelle locale), qui les
stocke, les classe avec un modèle plus lourd et les envoie au Cloud par REST ; le Cloud
conserve les mesures et versionne les modèles.

> **NoseGuard est un prototype de recherche d'estimation de fraîcheur réalisé en
> simulation. Ce n'est pas un instrument certifié de sécurité alimentaire.**

## État d'avancement (au 01/01/2027)

| Tâche | Contenu | État |
|---|---|---|
| 1.1 / 1.2 / 1.3 | Fiche projet, état de l'art, Gantt initial (Jalon 1) | Fait |
| 2.1 / 2.2 / 2.3 | Exigences, architecture Edge-Fog-Cloud, outils (rapport Jalon 2, dossier `01_Rapport`) | Fait |
| 3.1 / 3.2 | Firmware ESP32 FreeRTOS (3 tâches, files, timer + interruption bouton) | Fait : validé sous Wokwi (auto-test 500/500) |
| 4.1 | Broker Mosquitto (Docker Compose) | Fait |
| 4.2 | Topics, QoS et interface REST (API FastAPI du Cloud) | Fait |
| 4.3 | Sécurité du broker : mots de passe, ACL, TLS | Fait : `tools/test_security.py` 15/15 cas conformes |
| 5.1 | Bases de données SQLite (Fog avec tampon, Cloud avec registre des modèles) | Fait |
| 5.2 | Tableau de bord Streamlit (onglets Fog et Cloud) | Fait |
| Liaison Edge → Fog → Cloud | Service d'inférence du Fog, envoi au Cloud, commande de modèle retenue | Fait : `tools/check_chain.py` 8/8 (nœud Wokwi et nœud émulé) |
| 6.1 / 6.2 / 6.3 | Nettoyage de D2, modèles, compression et export pour l'Edge | Fait |
| 6.4 | Déploiement des modèles, dérive, ré-entraînement | Fait : livraison Cloud → Fog → Edge, détection de dérive, critère et `retrain.py` testés de bout en bout (voir `docs/`) |
| 7.1 / 7.2 | Banc de mesure, étude comparative S1/S2/S3 | Terminé le 01/01/2027 : voir `01_Rapport/NoseGuard_Taches_7-1_7-2.pdf` (énergie et coûts estimés, aucun matériel réel) |
| 8.1 | Rapport final | Rédigé et complété avec les résultats 7.1/7.2 (`01_Rapport/Rapport_NoseGuard_Equipe07.docx`) ; reste la relecture, les commits et l'export PDF |
| 8.2 / 8.3 / 10.1 | ZIP, vidéo, soutenance | À faire |

Planning détaillé : `05_Planification/` (Gantt à jour, avec la liste de ce qui reste).

## Structure du dépôt

```
00_Equipe/                                          fiche d'équipe, contributions, déclaration IA
01_Rapport/                                         rapports : Jalons 1 et 2, tâches 7.1 et 7.2, rapport final (Word et PDF)
02_Code_Source/
  edge/    sketch.ino, diagram.json, libraries.txt  firmware Wokwi
           scaler.h, model.h, test_data.h           générés par train_models.py
  fog/     docker-compose.yml, setup_security.sh    broker Mosquitto sécurisé
           mosquitto/config/ (mosquitto.conf, acl)  mots de passe, ACL, TLS (secrets générés, non versionnés)
           fog_bridge.py, schema.sql                service d'inférence du Fog, base locale, tampon
  cloud/   cloud.py, schema.sql, register_model.py  API FastAPI, base Cloud, registre des modèles
  dashboard/ dashboard.py                           tableau de bord Streamlit
  tools/   edge_emulator.py                         nœud Edge émulé en Python (option E)
           test_security.py, check_chain.py         preuves de sécurité et de bout en bout
           count_s3.py, bench_latence.py, energie_estimee.py   mesures de l'étude 7.1 / 7.2
           analyse_coupure.py, graphiques_7_2.py              coupure du broker, graphiques 7.2
  ia/      train_models.py                          entraînement + exports
           precision.py                             précision des trois modèles (ne modifie aucun fichier)
           make_baseline_derive.py                  base de référence de la détection de dérive
           models/                                  modèles, scores, matrices de confusion
03_Simulation/                                      preuves (journaux série, captures, sorties de scripts), liens
04_Donnees/
  brut/d2.csv                                       jeu D2 original
  preparation_d2.ipynb                              nettoyage
  d2_propre.csv                                     jeu nettoyé (20 807 lignes)
  scaler.json, sorties/                             paramètres de normalisation, journaux, figures
05_Planification/                                   Gantt (xlsx et PDF), reste à faire
```

Les dossiers `06_Presentation`, `07_Video`, `08_Startup` (optionnel) et `09_Materiel_reel`
seront créés pour l'archive finale (arborescence imposée par le cahier des charges).

## 1. Prérequis

- Python 3.10 ou plus (essais faits sous Python 3.13) : `pip install -r requirements.txt` dans un
  environnement virtuel (`python -m venv .venv`). Le fichier liste uniquement les bibliothèques
  réellement importées par le code : pandas, numpy, scikit-learn, joblib, matplotlib, micromlgen,
  paho-mqtt (2.x), fastapi, uvicorn, requests, streamlit. **La version de scikit-learn doit être celle
  qui a créé `model_fog.joblib`** (1.8.x) : `python -c "import sklearn; print(sklearn.__version__)"`.
  Pour figer l'environnement exact d'un rendu : `pip freeze > requirements-lock.txt`.
- Docker Desktop (pour le Fog)
- `bash` (Git Bash ou WSL2 sous Windows) pour `setup_security.sh`, et `openssl`
- Un navigateur pour Wokwi (https://wokwi.com)

Les scripts lisent `02_Code_Source/fog/.env` (identifiants et chemin de l'autorité de
certification). **Ce fichier, `passwd`, les clés `*.key`, les bases `*.db`, `*.db-wal`,
`*.db-shm` ne doivent jamais être commités** (voir `.gitignore`) ni mis dans le projet Wokwi.
Sous Windows, `CA_FILE` doit être un chemin Windows (`C:\...\ca.crt`), pas un chemin WSL.

## 2. Lancer le Fog

### 2.1 Broker Mosquitto sécurisé (tâche 4.3)

```bash
cd 02_Code_Source/fog
bash setup_security.sh          # crée passwd, l'autorité de certification, le certificat serveur et .env
docker compose up -d
docker compose logs mosquitto   # doit montrer les ports 1883 et 8883
python ../tools/test_security.py
```

Le broker refuse les connexions anonymes. Deux utilisateurs : `edge07` (écrit ses mesures,
alertes et statut ; lit les commandes du Fog) et `fog07` (lit et écrit tout sous
`m2i2a/equipe07/`). Port 1883 : mot de passe, port 8883 : TLS. `test_security.py` exécute 15 cas
(accès accepté et refusé, ACL, message retenu, TLS) et écrit un journal horodaté dans
`03_Simulation/preuves/`. Le cas 11 efface la commande retenue : relancer le Fog ensuite.

### 2.2 Topics et QoS (tâche 4.2)

Préfixe d'équipe `m2i2a/equipe07/`, aucune donnée personnelle.

| Topic | Sens | QoS | Retenu | Justification |
|---|---|---|---|---|
| `edge/box01/inference` | Edge → Fog | 0 | non | télémétrie toutes les 5 s : une perte isolée est tolérable |
| `edge/box01/status` | Edge → Fog | 0 | oui (+ testament) | l'état en ligne est connu dès l'abonnement ; le testament signale une chute |
| `edge/alerte` | Edge → Fog | 1 prévu (0 en pratique) | non | une alerte ne doit pas être perdue |
| `fog/resultats` | Fog → tous | 1 | non | consommé par le tableau de bord |
| `edge/commande/modele` | Fog → Edge | 1 | **oui** | le nœud reçoit les derniers paramètres dès sa connexion |

La bibliothèque PubSubClient du firmware ne publie pas en QoS 1 : l'alerte du nœud Wokwi est
donc en QoS 0 (le QoS 1 est appliqué par le nœud émulé et par le Fog). Format d'un message
`inference` (≈ 244 octets ; exemple, valeurs illustratives) :

```json
{"box":"box01","session_id":"wk-741481c81b0d9baf","event_id":"wk-741481c81b0d9baf-12","seq":12,
 "row":12,"ts_ms":60250,"cls":0,"label":"excellent","t_inf_us":42,
 "mq":[1702,926,99,2347,48,317,754,61],"temp":29.3,"hum":62.4,"dht_t":31.5,"dht_h":75.0}
```

`session_id` change à chaque démarrage du nœud ; `event_id` (session + numéro de séquence)
sert à la déduplication au Fog et au Cloud. Les classes sont numérotées de 0 à 3 (D2 : 1 à 4).

### 2.3 Service d'inférence du Fog (liaison Edge → Fog)

`fog_bridge.py` s'abonne aux mesures de l'Edge, applique le modèle Fog (`model_fog.joblib`),
stocke dans `fog.db` avec un marqueur d'envoi (tampon si le Cloud est coupé), republie le
résultat sur `fog/resultats`, renvoie les mesures au Cloud et recharge le modèle quand le Cloud
en publie une nouvelle version (puis publie la commande retenue sur `edge/commande/modele`).

```bash
cd 02_Code_Source/fog
# Mode A : noeud Wokwi -> broker public HiveMQ -> Fog (aucune variable à définir)
python fog_bridge.py
# Mode B : noeud émulé sur le Mosquitto local sécurisé
SRC_HOST=localhost python fog_bridge.py          # PowerShell : $env:SRC_HOST="localhost"; python fog_bridge.py
```

Les messages sans `event_id` (ancien firmware) sont acceptés avec un identifiant `legacy-...`
fabriqué par le Fog (`ALLOW_LEGACY=0` pour les refuser) ; ils ne sont alors pas dédupliqués.
Le Fog démarre **avant** Wokwi : la télémétrie est en QoS 0 avec session propre.

Pour observer le broker public : `docker run --rm eclipse-mosquitto:2 mosquitto_sub -h broker.hivemq.com -t "m2i2a/equipe07/#" -v`

## 3. Lancer le Cloud et le tableau de bord

```bash
cd 02_Code_Source/cloud
python register_model.py                          # enregistre model_fog.joblib comme version N
python retrain.py --check                         # critère de ré-entraînement (--run pour ré-entraîner)
uvicorn cloud:app --host 127.0.0.1 --port 8000      # documentation : http://localhost:8000/docs

cd ../dashboard
streamlit run dashboard.py                        # http://localhost:8501
```

| Endpoint | Rôle |
|---|---|
| `POST /api/mesures` | reçoit une mesure et la décision du Fog (idempotent par `event_id`) |
| `POST /api/inferer` | scénario S1 : le Cloud infère à partir des mesures brutes (`mq`, `temp`, `hum`) |
| `GET /api/modele/version`, `GET /api/modele/latest` | version et téléchargement du modèle |
| `GET /api/mesures/stats`, `GET /api/mesures/recent` | supervision |
| `POST /api/derive`, `GET /api/derive` | journal de dérive (indice par fenêtre de 12 mesures, capteur dominant) |
| `GET /api/reentrainement` | critère de ré-entraînement (dérive confirmée ou accord Edge/Fog < 0,85) |

Les bases SQLite sont en mode WAL (le tableau de bord lit pendant que le Fog écrit) : ne pas
copier `fog.db` pendant que le Fog tourne. `CLOUD_API_KEY` (optionnel) protège les `POST`.

## 4. Lancer l'Edge

Projet Wokwi : **https://wokwi.com/projects/483859191851300865**

Pour recréer le projet :
1. Générer les en-têtes : `python 02_Code_Source/ia/train_models.py` (voir section 5).
2. Sur Wokwi, créer un projet ESP32, puis y coller `sketch.ino`, `diagram.json` et
   `libraries.txt`.
3. Ajouter `scaler.h`, `model.h` et `test_data.h` comme fichiers du projet.
4. Lancer la simulation (le moniteur série affiche l'auto-test puis `[COM] MQTT connecte`).

Pour un nœud sans Wokwi : `python 02_Code_Source/tools/edge_emulator.py --n 150 --interval 0.05`
(rejoue `test_data.h`, publie le même format ; option `--port 8883 --tls`).

### Architecture du firmware

| Élément | Rôle | Priorité / cœur |
|---|---|---|
| Timer matériel (ISR) | déclenche une acquisition toutes les 5 s (cadence de D2) | - |
| Interruption bouton (GPIO 4) | mesure immédiate à la demande (anti-rebond 250 ms) | - |
| `TaskAcquisition` | lit le DHT22, rejoue une ligne de D2, normalise avec `scaler.h` | 3 / cœur 1 |
| `TaskInference` | forêt aléatoire de `model.h`, chronométrage, LED rouge (détérioré) / verte (frais) | 2 / cœur 1 |
| `TaskCommunication` | WiFi + MQTT, reconnexion, publication JSON, alerte, commande du Fog, supervision | 1 / cœur 0 |

Les tâches communiquent par files FreeRTOS. L'acquisition n'attend jamais : si une
file est pleine, la mesure est comptée comme perdue (`dropped` dans `status`).

Ajouts du Jalon 3 :
- **Identifiants** : `session_id` aléatoire à chaque démarrage et `event_id` par mesure.
- **Alerte** : message sur `edge/alerte` à chaque passage à la classe « détérioré ».
- **Commande du Fog** : abonnement à `edge/commande/modele` ; les valeurs reçues (`v`,
  `alert_threshold`) sont validées avant application. Le seuil est **informatif** : les arbres
  n'ont pas de seuil de probabilité. Un broker public n'authentifie pas les commandes.
- **Mode S3** (`#define S3_MODE`, 0 par défaut) : n'émet l'inférence que sur changement de
  classe ou après 60 s sans émission, pour l'étude comparative.

### Auto-test au démarrage

Avant de lancer les tâches, le firmware passe les 500 lignes de `test_data.h` dans
le modèle et affiche sur le moniteur série :
- la concordance PC / ESP32 : prédictions de l'ESP32 comparées à celles calculées
  sur PC (`Y_PC`), avec une cible de 100 % ;
- la latence normalisation + inférence (moyenne, min, max) ;
- la mémoire (tas libre, taille du sketch).

Vérification préalable : `model.h` compilé en C++ (float32) sur PC donne les mêmes
prédictions que Python sur les 500 lignes (500/500).

### Résultats de la simulation (Wokwi)

Étiquettes : [M] mesurée, [I] indicative (chronométrage du simulateur), [E] estimée par calcul.

| Mesure | Valeur | Étiquette |
|---|---|---|
| Concordance PC / ESP32 sur `test_data.h` | 500/500 (100 %) | [M] |
| Latence normalisation + inférence (auto-test, 500 lignes) | moyenne ≈ 102 µs, min 3 µs, max 155 à 171 µs | [I] |
| Durée d'inférence seule dans `TaskInference` | 26 à 76 µs, ≈ 42-43 µs en général | [I] |
| Flash du sketch (binaire complet, pile WiFi/MQTT incluse) | 944 144 o (935 776 o avant les ajouts du Jalon 3) | [M] |
| Tas libre en fonctionnement | ≈ 209 à 216 Ko | [M] |
| Pile libre par tâche (acq / inf / com) | ≈ 2 530 / 1 660 / 4 700 o | [M] |
| Taille d'un message `inference` | ≈ 240 à 245 o (≈ 172 o avant les identifiants) | [M] |
| Durée de la connexion MQTT initiale (8 démarrages) | 2,5 à 33,6 s, médiane ≈ 3,9 s | [I] |
| Mesures perdues (`dropped`) en fonctionnement normal | 0 | [M] |

La cible de S3 (décision locale sous 100 ms) est largement tenue en simulation, à confirmer sur
une vraie carte. L'exactitude de 96,4 % (482/500) affichée par l'auto-test porte sur des lignes
vues à l'entraînement : c'est un contrôle, pas une mesure de généralisation.

Comportement observé sur le broker public `broker.hivemq.com` : le nœud se reconnecte seul
après une perte de connexion (`rc=-2` ou `-4`). Deux coupures fortuites ont été relevées :
76,8 s (7 mesures perdues, la file de 8 résultats s'est remplie) et 28,6 s (aucune perte) ; le
nœud a continué à mesurer et classer pendant la coupure. Le test de coupure volontaire de 60 s du
broker local a été fait avec le nœud émulé, sans tampon (145 mesures perdues sur 200) : l'hypothèse H2 est
**partiellement** confirmée.

### Étude du scénario S3 : trafic réseau [M]

61 mesures consécutives (300 s simulées), sans coupure ni mesure perdue :

| Essai | Messages | Octets sur le fil | Réduction |
|---|---|---|---|
| S1/S2 : chaque mesure émise | 61 | 14 869 | référence |
| S3, classe constante (lignes 0 à 60) | 5 | 1 218 | 91,8 % |
| S3, avec 3 changements de classe (lignes 69 à 129) | 8 | 1 928 | 87,0 % |

Le cas « classe constante » est le **meilleur cas** (le maintien toutes les 60 s est le seul
message). En S3 le Fog ne reçoit qu'environ une mesure par minute hors changements : le gain
de trafic se paie en résolution temporelle. Le maintien observé était de 65 s avant correction
(heure relevée après la publication) ; il est de 60 s en régime établi après correction, le
premier maintien pouvant arriver une mesure plus tard selon la durée de la connexion initiale.
Détails, énergie estimée [E] et protocole : `01_Rapport/NoseGuard_Taches_7-1_7-2.pdf`.
Commandes : `python tools/count_s3.py serie_s1.txt serie_s3.txt` (journaux série copiés dans des
fichiers texte), `python tools/energie_estimee.py`, `python tools/bench_latence.py --scenario both --n 100`.

### Étude 7.1 / 7.2 : résultats principaux

Toutes les valeurs sont détaillées, avec leurs étiquettes [M] mesurée, [I] indicative et [E] estimée, dans
`01_Rapport/NoseGuard_Taches_7-1_7-2.pdf`. Le projet est entièrement simulé : aucun matériel n'a été acheté.

| Mesure | Résultat |
|---|---|
| Qualité (validation croisée purgée) | F1 macro 0,918 ± 0,062 (Fog, 300 arbres) contre 0,904 ± 0,054 (Edge, 5 arbres) : la compression coûte 0,014 [M] |
| Précision macro (mêmes plis) | 0,927 ± 0,060 (Fog) contre 0,904 ± 0,047 (Edge) ; classe « détérioré » 0,970 et 0,980 [M] |
| Latence S3 (61 inférences) | 47,3 ± 9,8 µs, médiane 43 µs, p95 63 µs (Wokwi) [I] |
| Latence S1 / S2 sur un même PC (5 essais de 100) | médianes 114–142 ms (Cloud) et 118–163 ms (Fog) ; le calcul du modèle seul dure 104,6 ms [M] |
| Première requête S1 | 2,1 à 2,4 s avec `localhost`, 155 ms avec `127.0.0.1` : utiliser `--cloud http://127.0.0.1:8000` sous Windows |
| Trafic S3 contre S1/S2 (61 mesures) | −91,8 % (classe constante, meilleur cas) et −87,0 % (avec changements de classe) [M] |
| Coupure du Cloud | 76 mesures gardées par le Fog puis toutes renvoyées, 0 en attente [M] |
| Coupure du broker, 60 s (nœud émulé sans tampon) | 145 mesures perdues sur 200 ; le firmware garde 8 résultats (≈ 40 s) [M] |
| Énergie du nœud | chauffage des 8 capteurs ≈ 1 383 à 1 510 mA (manuels Winsen) : 95,7 à 96,8 % du total ; écart S1/S2 contre S3 < 1 % [E] |
| Coût indicatif (annonces algériennes, sans achat) | nœud ≈ 21 900 DA (alimentation et câblage compris) dont 13 500 DA de prix de capteurs non confirmés ; hybride ≈ 79 600 DA la première année [E] |

### Limites de la simulation

- Les capteurs MQ n'existent pas dans Wokwi. Leurs valeurs sont rejouées depuis D2
  (`test_data.h`, mesures brutes).
- La température et l'humidité utilisées pour l'inférence viennent aussi de D2 :
  le modèle a été appris sur la plage de D2 (29-33 °C, 60-90 %). Le DHT22 est lu
  et publié comme mesure ambiante (`dht_t`, `dht_h`) ; il reste fixe (31,5 °C, 75 %) tant
  qu'on ne modifie pas le composant, et ces valeurs n'agissent pas sur le modèle.
- D2 a été acquis avec un DHT11, le prototype simulé utilise un DHT22. Les valeurs
  étant rejouées, cela n'affecte pas les résultats.
- Si la lecture du DHT22 échoue, `dht_t` et `dht_h` valent `-99` (« pas de lecture »)
  au lieu de `nan`, qui n'est pas du JSON valide.
- Les durées viennent du simulateur : elles sont indicatives et peuvent différer fortement
  d'un vrai ESP32. Wokwi ralentit si l'onglet n'est pas au premier plan.
- D2 a été acquis sur un seul type de viande (bœuf), en une seule série, à environ
  30 °C : la généralisation à d'autres pièces ou à une chambre froide n'est pas démontrée.
- Le broker public `broker.hivemq.com` est partagé, sans TLS ni ACL maîtrisés (et ses
  coupures ne sont pas provoquées) : les topics sont préfixés `m2i2a/equipe07/` et aucune donnée
  personnelle n'est publiée. La sécurité (E5) est démontrée sur le Mosquitto local.
- Les latences S1 et S2 ont été mesurées sur un même PC : elles n'incluent aucun délai Internet réel.
- L'énergie est une estimation [E] : les chauffages des capteurs MQ dominent (≈ 95 à 97 %), ce qui
  rend le placement de l'inférence presque neutre pour l'énergie du nœud. La durée d'une émission Wi-Fi
  ne peut pas être mesurée sous Wokwi : elle est traitée par une analyse de sensibilité (0,01 à 0,3 s).
- Les coûts en dinars sont des annonces relevées en ligne (trois prix de capteurs à confirmer) ; aucun
  matériel n'a été acheté.

## 5. Reproduire les résultats

```bash
# 1. Nettoyage (crée 04_Donnees/d2_propre.csv)
#    exécuter 04_Donnees/preparation_d2.ipynb jusqu'à la sauvegarde de d2_propre.csv

# 2. Entraînement, évaluation et exports
python 02_Code_Source/ia/train_models.py
```

### Nettoyage de D2

Le jeu passe de 20 815 à 20 807 lignes : une ligne avec le DHT11 à zéro et la
dernière minute (incomplète) sont supprimées. Journal dans
`04_Donnees/sorties/journal_nettoyage.txt`.

### Protocole d'évaluation

Dans D2, la classe est définie par la durée de stockage : les quatre classes se
suivent dans le temps et les mesures voisines sont très corrélées. Les découpages
simples échouent :

| Découpage | Problème observé |
|---|---|
| 70/15/15 global (version initiale) | validation et test 100 % « détérioré », F1 macro sans objet |
| Test en fin de chaque classe | le test touche la classe suivante, F1 test ≈ 0,3 |
| Un seul découpage en blocs entrelacés | F1 de 0,78 à 1,00 selon la seule position des blocs |

Protocole retenu : **validation croisée par blocs temporels, purgée**.
- Chaque classe est coupée en blocs de 15 min, répartis sur 5 plis à tour de rôle.
  Chaque pli couvre ainsi toute la durée de chaque classe.
- Les mesures d'entraînement à moins de 5 min d'un bloc de test sont retirées de
  l'entraînement de ce pli.
- Le scaler est réajusté dans chaque pli.
- On rapporte la moyenne et l'écart-type sur les 5 plis, et les modèles sont
  choisis sur ces moyennes.
- Les modèles exportés sont ensuite réentraînés sur toutes les données.

Figure des plis : `04_Donnees/sorties/plis.png`.

### Résultats (5 plis)

| Couche | Modèle | F1 macro | Rappel « détérioré » | Taille |
|---|---|---|---|---|
| Baseline | Régression logistique | 0,927 ± 0,058 | 0,976 ± 0,024 | - |
| Fog | Forêt aléatoire, 300 arbres | 0,918 ± 0,062 | 0,983 ± 0,024 | ~94 000 nœuds |
| Edge | Forêt aléatoire, 5 arbres, profondeur 6 | 0,904 ± 0,054 | 0,961 ± 0,017 | 261 nœuds, `model.h` ≈ 41 Ko de source |

Valeurs détaillées : `02_Code_Source/ia/models/results.csv`, `results_par_pli.csv`,
`confusion_*.csv`.

| Critère de la fiche projet | Résultat | Verdict |
|---|---|---|
| H1 : écart F1 Fog − Edge ≤ 0,05 | +0,014 en moyenne ; par pli : −0,043, +0,058, +0,013, +0,032, +0,008 | Validé en moyenne ; un pli au-dessus du seuil |
| H1 : rappel « détérioré » de l'Edge ≥ 0,90 | 0,961 ± 0,017 | Validé |
| F1 Fog ≥ F1 baseline + 0,03 | −0,009 | Non atteint |

Lecture des résultats :
- D2 est presque linéairement séparable sur une mesure isolée : un grand modèle
  n'apporte rien par rapport à la régression logistique.
- Ajouter au Fog un historique des capteurs sur 15 min (moyenne, écart-type,
  pente) porte son F1 à 0,945 ± 0,047. Cela reste sous le seuil de +0,03.
- L'intérêt du Fog tient donc au contexte temporel, à l'agrégation de plusieurs
  boîtes et à la détection de dérive, pas à un classifieur plus gros.
- La plupart des erreurs se situent aux frontières entre classes (bon ↔ excellent,
  acceptable ↔ détérioré). C'est attendu : les étiquettes sont coupées dans le temps.

### Fichiers produits par `train_models.py`

| Fichier | Usage |
|---|---|
| `edge/scaler.h`, `04_Donnees/scaler.json` | moyennes et écarts-types (`N_FEATURES`, `SCALER_MEAN`, `SCALER_SCALE`) |
| `edge/model.h` | modèle Edge en C (micromlgen), entrées normalisées |
| `edge/test_data.h` | 500 mesures brutes (`X_TEST`), vraies classes (`Y_TEST`), prédictions PC (`Y_PC`) |
| `ia/models/model_fog.joblib` | pipeline Fog (scaler inclus), accepte les valeurs brutes du JSON MQTT |
| `ia/models/pc_pred_test_data.csv` | référence PC pour la concordance |

`test_data.h` sert à vérifier que l'ESP32 reproduit le PC. Ces lignes ont été vues
à l'entraînement : la généralisation se mesure par la validation croisée.

## 6. Tests et preuves

| Test | Commande | Résultat attendu |
|---|---|---|
| Sécurité du broker | `python tools/test_security.py` | 15/15 cas conformes, journal dans `03_Simulation/preuves/` |
| Chaîne Edge → Fog → Cloud | `python tools/check_chain.py` | 8/8 contrôles (mesures, tampon vide, Cloud = Fog, modèle, commande retenue) |
| Trafic S1/S2/S3 | `python tools/count_s3.py serie_s1.txt serie_s3.txt` | messages, octets, `seq` publiés |

`check_chain.py` signale volontairement un manque de séquences après une coupure du broker ou en
mode S3 : ce sont les messages perdus ou non émis. Preuves de l'équipe : `03_Simulation/preuves/`.

## 7. Liens vers fichiers lourds

Aucun pour l'instant : le jeu D2 (≈ 1,2 Mo) et les modèles (quelques Mo) sont dans le dépôt.
L'archive finale ne doit contenir ni `.venv`, ni secrets, ni bases `*.db` (20 Mo maximum).

## 8. Reste à faire

Détail, dates et responsables : `05_Planification/` (feuille « Reste à faire »).

- **Fait le 01/01/2027** : tâches 7.1 et 7.2, preuves rangées dans `03_Simulation/preuves/`, Gantt mis à jour.
- **Rapport final** : relecture par l'équipe, contributions réelles (commits Git), mise à jour de la table des
  matières, export en PDF.
- **8.2** : créer les dossiers `06_Presentation`, `07_Video`, `08_Startup` (optionnel) et `09_Materiel_reel`,
  construire `SEI2027_Equipe-07.zip` (20 Mo maximum, sans secrets ni `.venv` ni bases de données), le tester dans un
  dossier vide et passer la liste de contrôle de l'Annexe D. Envoi unique le 03/01/2027 avant 23h59.
- **8.3** : vidéo de démonstration (3 à 5 min). **10.1** : diaporama et répétition (démonstrations du 10 au 14/01/2027).

## 9. Déclaration d'usage de l'IA

Un assistant IA (Claude, Anthropic) a été utilisé : pour l'entraînement et l'export des modèles
(Jalon 2), puis pour le service d'inférence du Fog, l'API du Cloud, le tableau de bord, la
sécurisation du broker, les scripts de test et de mesure, les ajouts du firmware du Jalon 3
(identifiants, alerte, commande, mode S3), le Gantt et la mise en forme des rapports.

Toutes les commandes ont été exécutées par l'équipe, et les résultats ci-dessus
proviennent de ces exécutions. L'équipe a vérifié le code et reste responsable de
son contenu ; chaque membre doit pouvoir expliquer et modifier le code présenté. La déclaration
complète figure dans `00_Equipe/fiche_equipe.txt`.
