# NoseGuard - nez électronique Edge-Fog-Cloud (Équipe OSMION 07)

Module Systèmes Embarqués et IoT - Master 2 I2A - UMBB 2026-2027
Encadrant : Dr. Djerbi - Voie Recherche

NoseGuard classe la fraîcheur de la viande de bœuf en 4 classes (excellent, bon,
acceptable, détérioré) à partir de 8 capteurs de gaz MQ et d'un capteur
température/humidité (jeu de données D2, Mendeley). L'inférence tourne sur un ESP32
simulé (Edge), les résultats passent par MQTT vers le Fog, et le Cloud gère
l'entraînement et la détection de dérive.

> **NoseGuard est un prototype de recherche d'estimation de fraîcheur réalisé en
> simulation. Ce n'est pas un instrument certifié de sécurité alimentaire.**

## État d'avancement

| Tâche | Contenu | État |
|---|---|---|
| 1.1 / 1.2 | Fiche projet, état de l'art (Jalon 1) | Fait |
| 2.1 / 2.2 / 2.3 | Exigences, architecture Edge-Fog-Cloud, outils (rapport Jalon 2, dossier `01_Rapport`) | Fait |
| 6.1 (T07) | Nettoyage de D2, normalisation, export des en-têtes C | Fait |
| T15 / T16 | Baseline, modèle Fog, modèle Edge compact, validation croisée | Fait |
| 3.1 / 3.2 (T08, T09) | Firmware ESP32 FreeRTOS (3 tâches, timer + interruption bouton) | Fait : validé sous Wokwi (auto-test 500/500, publication MQTT stable) |
| 4.1 (T10) | Broker Mosquitto (Docker Compose) | Fait |
| Fog (service d'inférence, Node-RED) | Abonnement MQTT, modèle Fog, tableau de bord | À faire (Jalon 3) |
| Sécurité du broker (E5), base de données (E6) | Mots de passe, ACL, TLS, SQLite | À faire (Jalon 3) |
| Cloud | API, réentraînement, détection de dérive | À faire (Jalon 3) |
| Étude comparative S1/S2/S3 | Seul S3 fonctionne pour l'instant | À faire |

## Structure du dépôt

```
00_Equipe/                                          fiche d'équipe, contributions, déclaration IA
01_Rapport/                                         rapports (PDF)
02_Code_Source/
  edge/   sketch.ino, diagram.json, libraries.txt   firmware Wokwi
          scaler.h, model.h, test_data.h            générés par train_models.py
  fog/    docker-compose.yml, mosquitto/config/     broker MQTT local
  ia/     train_models.py                           entraînement + exports
          models/                                   modèles, scores, matrices de confusion
03_Simulation/                                      captures (moniteur série, mosquitto_sub), liens
04_Donnees/
  brut/d2.csv                                       jeu D2 original
  preparation_d2.ipynb                              nettoyage
  d2_propre.csv                                     jeu nettoyé (20 807 lignes)
  scaler.json, sorties/                             paramètres de normalisation, journaux, figures
05_Planification/                                   Gantt
```

## 1. Prérequis

- Python 3.10+ : `pip install -r requirements.txt` (pandas, scikit-learn, joblib,
  matplotlib, micromlgen ; voir le fichier pour la liste complète et les versions)
- Docker Desktop (pour le Fog)
- Un navigateur pour Wokwi (https://wokwi.com)

## 2. Lancer le Fog

```bash
cd 02_Code_Source/fog
docker compose up -d
```

Le broker local écoute sur le port 1883. Wokwi ne peut pas joindre le `localhost`
de la machine hôte. Pour la chaîne complète, l'ESP32 simulé publie donc sur le
broker public `broker.hivemq.com`, avec le préfixe imposé par l'Annexe F.2 :

| Topic | Contenu |
|---|---|
| `m2i2a/equipe07/edge/box01/inference` | classe prédite, mesures brutes, latence d'inférence (JSON) |
| `m2i2a/equipe07/edge/box01/status` | en ligne/hors ligne, mémoire libre, pile libre par tâche, mesures perdues (toutes les 30 s, retenu) |

Pour observer les messages :

```bash
docker run --rm eclipse-mosquitto:2 mosquitto_sub -h broker.hivemq.com -t "m2i2a/equipe07/#" -v
```

**Liaison Edge → Fog (prévue pour le Jalon 3).** Le Mosquitto local n'est pas encore
alimenté par le nœud Wokwi. Le service d'inférence du Fog s'abonnera au broker public
`broker.hivemq.com` (option A de l'Annexe F.4), appliquera le modèle Fog, puis
republiera les résultats sur le Mosquitto local. La sécurité (mots de passe, ACL,
TLS) et les tests de coupure seront réalisés sur le Mosquitto local avec le nœud
émulé en Python (option E de l'Annexe F.4), car un broker public ne peut pas être
arrêté ni configuré.

## 3. Lancer le Cloud

À venir (Jalon 3) : API FastAPI, réentraînement à partir de `train_models.py` et
détection de dérive.

## 4. Lancer l'Edge

Projet Wokwi : **https://wokwi.com/projects/481694099590198273**

Pour recréer le projet :
1. Générer les en-têtes : `python 02_Code_Source/ia/train_models.py` (voir section 5).
2. Sur Wokwi, créer un projet ESP32, puis y coller `sketch.ino`, `diagram.json` et
   `libraries.txt`.
3. Ajouter `scaler.h`, `model.h` et `test_data.h` comme fichiers du projet.
4. Lancer la simulation.

### Architecture du firmware

| Élément | Rôle | Priorité / cœur |
|---|---|---|
| Timer matériel (ISR) | déclenche une acquisition toutes les 5 s (cadence de D2) | - |
| Interruption bouton (GPIO 4) | mesure immédiate à la demande (anti-rebond 250 ms) | - |
| `TaskAcquisition` | lit le DHT22, rejoue une ligne de D2, normalise avec `scaler.h` | 3 / cœur 1 |
| `TaskInference` | forêt aléatoire de `model.h`, chronométrage, LED rouge (détérioré) / verte (frais) | 2 / cœur 1 |
| `TaskCommunication` | WiFi + MQTT, reconnexion, publication JSON, supervision | 1 / cœur 0 |

Les tâches communiquent par files FreeRTOS. L'acquisition n'attend jamais : si une
file est pleine, la mesure est comptée comme perdue (`dropped` dans `status`).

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

Étiquettes : [M] mesurée, [I] indicative (chronométrage du simulateur).

| Mesure | Valeur | Étiquette |
|---|---|---|
| Concordance PC / ESP32 sur `test_data.h` | 500/500 (100 %) | [M] |
| Latence normalisation + inférence (auto-test, 500 lignes) | moyenne ≈ 102 µs, min 3 µs, max ≈ 163 µs | [I] |
| Durée d'inférence seule dans `TaskInference` (`clf.predict()`) | 7 à 45 µs, ≈ 40 µs en général | [I] |
| Flash du sketch (binaire complet, pile WiFi/MQTT incluse) | 935 776 o | [M] |
| Tas libre en fonctionnement | ≈ 216 Ko | [M] |
| Pile libre par tâche (acq / inf / com) | ≈ 3 300 / 1 600 / 4 800 o | [M] |
| Taille d'un message `inference` | ≈ 170 à 176 o | [M] |
| Mesures perdues (`dropped`) | 0 | [M] |

La latence de l'auto-test (≈ 0,1 ms) inclut la normalisation, alors que la durée
d'inférence seule est de l'ordre de 40 µs. Dans les deux cas, la cible de S3
(décision locale sous 100 ms) est largement tenue en simulation, à confirmer sur
une vraie carte.

L'exactitude de 96,4 % (482/500) affichée par l'auto-test porte sur des lignes vues à
l'entraînement : c'est un contrôle, pas une mesure de généralisation.

Comportement observé sur le broker public `broker.hivemq.com` : la première connexion
MQTT peut échouer (`rc=-4`, délai dépassé), puis le nœud se reconnecte seul après 2 s,
sans plantage. Une reconnexion spontanée a aussi été observée en cours de
simulation. Les délais de connexion (3 s) évitent que la tâche de communication ne
bloque le watchdog. Le test formel de robustesse (coupure du broker de 60 s, hypothèse
H2) reste à faire.

### Limites de la simulation

- Les capteurs MQ n'existent pas dans Wokwi. Leurs valeurs sont rejouées depuis D2
  (`test_data.h`, mesures brutes).
- La température et l'humidité utilisées pour l'inférence viennent aussi de D2 :
  le modèle a été appris sur la plage de D2 (29-33 °C, 60-90 %). Le DHT22 est lu
  et publié comme mesure ambiante (`dht_t`, `dht_h`).
- D2 a été acquis avec un DHT11, le prototype simulé utilise un DHT22. Les valeurs
  étant rejouées, cela n'affecte pas les résultats.
- Si la lecture du DHT22 échoue, `dht_t` et `dht_h` valent `-99` (« pas de lecture »)
  au lieu de `nan`, qui n'est pas du JSON valide.
- Les durées d'inférence viennent du simulateur : elles sont indicatives et peuvent
  différer fortement d'un vrai ESP32.
- D2 a été acquis sur un seul type de viande (bœuf), en une seule série, à environ
  30 °C : la généralisation à d'autres pièces ou à une chambre froide n'est pas
  démontrée.
- Le broker public `broker.hivemq.com` est partagé et ne permet ni TLS ni ACL maîtrisés :
  les topics sont préfixés `m2i2a/equipe07/` et aucune donnée personnelle n'est publiée.
  La sécurisation (E5) sera démontrée sur un Mosquitto local.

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

## 6. Liens vers fichiers lourds

Aucun pour l'instant : le jeu D2 (≈ 1,2 Mo) et les modèles (< 1 Mo) sont dans le dépôt.

## 7. Déclaration d'usage de l'IA

Un assistant IA (Claude, Anthropic) a été utilisé pour :
- relire le dépôt et le README ;
- écrire `train_models.py` (protocole de validation croisée purgée, exports) ;
- écrire le firmware `sketch.ino` et le schéma Wokwi ;
- corriger le firmware après les essais sous Wokwi (délais de connexion MQTT, lecture DHT22) ;
- relire le rapport du Jalon 2 (cohérence, calculs, formulations).

Toutes les commandes ont été exécutées par l'équipe, et les résultats ci-dessus
proviennent de ces exécutions. L'équipe a vérifié le code et reste responsable de
son contenu. La déclaration complète figure dans `00_Equipe/fiche_equipe.txt`.