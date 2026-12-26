/*
 * NoseGuard - Edge (ESP32 simule sous Wokwi) - Equipe OSMION (07)
 *
 * Chaine : timer materiel (ISR) -> TaskAcquisition -> file -> TaskInference
 *          -> file -> TaskCommunication -> MQTT (broker.hivemq.com)
 *
 * Capteurs :
 *  - DHT22 (GPIO 15) : lu a chaque cycle, publie comme mesure "ambiante".
 *  - 8 capteurs MQ : absents de Wokwi -> rejeu des mesures BRUTES de D2
 *    (test_data.h). La temperature/humidite d'inference viennent aussi de D2,
 *    car le modele a ete appris sur la plage de D2 (29-33 degC, 60-90 %).
 *
 * Interruptions :
 *  - Timer materiel 0 : periode d'acquisition ACQ_PERIOD_MS (5 s = cadence D2).
 *  - Bouton (GPIO 4, front descendant) : mesure immediate a la demande.
 *
 * Au demarrage : AUTO-TEST de concordance PC / ESP32 sur les 500 lignes de
 * test_data.h (cible 100 %) + latence d'inference + memoire. Resultats sur le
 * moniteur serie, a capturer pour 03_Simulation/.
 *
 * Mesure des temps d'execution C (analyse d'ordonnancabilite, [I]) :
 *  - [C-ACQ]  : duree du corps de TaskAcquisition (hors affichage serie)
 *  - [C-INF]  : duree du corps de TaskInference (hors affichage serie)
 *  - [C-COM]  : duree de la preparation + publication d'un message inference
 *  - [C-CONN] : duree bloquee a (re)connecter WiFi/MQTT (pire cas)
 *  Les maxima sont aussi publies dans le champ "c_us" du topic status.
 *
 * Fichiers generes par 02_Code_Source/ia/train_models.py :
 *   scaler.h, model.h, test_data.h  (ne pas modifier a la main)
 */
#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "DHTesp.h"

#include "scaler.h"
#include "model.h"
#include "test_data.h"

// ------------------------------------------------------------------ configuration
#define PIN_DHT        15
#define PIN_BUTTON     4
#define PIN_LED_ALERT  2     // LED rouge : viande deterioree
#define PIN_LED_OK     5     // LED verte : excellent / bon

static const uint32_t ACQ_PERIOD_MS = 5000;   // 12 mesures/min, comme D2
static const char* WIFI_SSID   = "Wokwi-GUEST";
static const char* WIFI_PASS   = "";
static const char* MQTT_HOST   = "broker.hivemq.com";
static const uint16_t MQTT_PORT = 1883;
static const char* BOX_ID      = "box01";
// Annexe F.2 : prefixe obligatoire m2i2a/equipeXX/ sur broker public
static const char* TOPIC_INF   = "m2i2a/equipe07/edge/box01/inference";
static const char* TOPIC_STAT  = "m2i2a/equipe07/edge/box01/status";
static const char* TOPIC_ALRT  = "m2i2a/equipe07/edge/alerte";
static const char* TOPIC_CMD   = "m2i2a/equipe07/edge/commande/modele";   // commande retenue publiee par le Fog

// Scenario S3 (etude comparative) : 1 = n'emettre l'inference que sur changement de classe
// ou toutes les S3_KEEPALIVE_MS ; 0 = emettre chaque mesure (comportement S1/S2).
#define S3_MODE 0
static const uint32_t S3_KEEPALIVE_MS = 60000;

static const char* CLASS_NAMES[] = {"excellent", "bon", "acceptable", "deteriore"};

// Priorites : l'acquisition ne doit jamais rater un tick, la communication
// (WiFi/MQTT, bloquante) est la moins prioritaire.
#define PRIO_ACQ   3
#define PRIO_INF   2
#define PRIO_COM   1
#define STACK_ACQ  4096
#define STACK_INF  4096
#define STACK_COM  8192

// ------------------------------------------------------------------ types
struct Sample {
  uint32_t seq;
  uint16_t row;            // ligne de test_data.h rejouee
  float raw[TEST_NF];      // valeurs brutes (8 MQ + temp + hum de D2)
  float x[TEST_NF];        // valeurs normalisees (scaler.h)
  float dhtT, dhtH;        // DHT22 ambiant
  uint32_t tAcqMs;
};

struct Result {
  Sample s;
  uint8_t cls;
  uint32_t tInfUs;
};

// ------------------------------------------------------------------ objets globaux
static Eloquent::ML::Port::RandomForest clf;
static DHTesp dht;
static WiFiClient wifiClient;
static PubSubClient mqtt(wifiClient);

static QueueHandle_t qSamples;
static QueueHandle_t qResults;
static SemaphoreHandle_t semAcq;
static hw_timer_t* acqTimer = nullptr;
static TaskHandle_t hAcq, hInf, hCom;

static volatile uint32_t isrTicks = 0;
static volatile uint32_t lastButtonMs = 0;
static uint32_t droppedSamples = 0;

// Identifiants (deduplication cote Fog/Cloud) et parametres recus du Fog
static char gSessionId[20];                 // "wk-" + 16 hex, tire au hasard a chaque demarrage
static volatile float gAlertThr = 0.62f;    // parametre recu (non utilise par les arbres : informatif)
static volatile int   gModelV   = 0;
static uint32_t gSkipped = 0;               // mesures non emises (mode S3)

// Maxima des temps d'execution C observes (microsecondes) : [I] simulateur
static volatile uint32_t gCAcqMaxUs  = 0;
static volatile uint32_t gCInfMaxUs  = 0;
static volatile uint32_t gCComMaxUs  = 0;
static volatile uint32_t gCConnMaxUs = 0;

// ------------------------------------------------------------------ utilitaires
static inline void normalize(const float* raw, float* x) {
  for (int i = 0; i < N_FEATURES; i++) {
    x[i] = (raw[i] - SCALER_MEAN[i]) / SCALER_SCALE[i];
  }
}

static inline float readTest(int row, int col) {
  return pgm_read_float(&X_TEST[row][col]);
}

// ------------------------------------------------------------------ interruptions
void IRAM_ATTR onAcqTimer() {
  BaseType_t woken = pdFALSE;
  isrTicks++;
  xSemaphoreGiveFromISR(semAcq, &woken);
  if (woken) portYIELD_FROM_ISR();
}

void IRAM_ATTR onButton() {
  uint32_t now = millis();
  if (now - lastButtonMs < 250) return;          // anti-rebond
  lastButtonMs = now;
  BaseType_t woken = pdFALSE;
  xSemaphoreGiveFromISR(semAcq, &woken);
  if (woken) portYIELD_FROM_ISR();
}

// ------------------------------------------------------------------ auto-test
static void selfTest() {
  Serial.println(F("\n=== AUTO-TEST : concordance PC / ESP32 sur test_data.h ==="));
  float raw[TEST_NF], x[TEST_NF];
  int agree = 0, correct = 0;
  uint32_t tMin = UINT32_MAX, tMax = 0;
  uint64_t tSum = 0;

  for (int r = 0; r < TEST_NS; r++) {
    for (int c = 0; c < TEST_NF; c++) raw[c] = readTest(r, c);
    uint32_t t0 = micros();
    normalize(raw, x);
    int p = clf.predict(x);
    uint32_t dt = micros() - t0;
    tSum += dt; tMin = min(tMin, dt); tMax = max(tMax, dt);

    uint8_t pc = pgm_read_byte(&Y_PC[r]);
    uint8_t yt = pgm_read_byte(&Y_TEST[r]);
    if (p == pc) agree++;
    else Serial.printf("  DIVERGENCE ligne %d : ESP32=%d PC=%d\n", r, p, pc);
    if (p == yt) correct++;
  }
  Serial.printf("Concordance PC/ESP32 : %d/%d (%.1f %%)\n", agree, TEST_NS, 100.0 * agree / TEST_NS);
  Serial.printf("Exactitude vs verite : %d/%d (%.1f %%)  [lignes vues a l'entrainement :"
                " controle, pas une mesure de generalisation]\n",
                correct, TEST_NS, 100.0 * correct / TEST_NS);
  Serial.printf("Latence normalisation+inference : moy %.1f us | min %u us | max %u us\n",
                (double)tSum / TEST_NS, tMin, tMax);
  Serial.printf("Memoire : tas libre %u o | tas min %u o | flash sketch %u o\n",
                ESP.getFreeHeap(), ESP.getMinFreeHeap(), ESP.getSketchSize());
  Serial.println(F("=== FIN AUTO-TEST ===\n"));
}

// ------------------------------------------------------------------ taches
void TaskAcquisition(void*) {
  uint32_t seq = 0;
  uint16_t row = 0;
  for (;;) {
    xSemaphoreTake(semAcq, portMAX_DELAY);       // debloquee par le timer ou le bouton
    uint32_t tc0 = micros();                     // debut du corps de la tache (C)

    Sample s;
    s.seq = seq++;
    s.row = row;
    for (int c = 0; c < TEST_NF; c++) s.raw[c] = readTest(row, c);
    normalize(s.raw, s.x);

    TempAndHumidity th = dht.getTempAndHumidity();
    s.dhtT = isnan(th.temperature) ? -99.0f : th.temperature;   // -99 = pas de lecture
    s.dhtH = isnan(th.humidity)    ? -99.0f : th.humidity;
    s.tAcqMs = millis();

    if (xQueueSend(qSamples, &s, 0) != pdTRUE) droppedSamples++;  // jamais bloquer ici
    row = (row + 1) % TEST_NS;

    uint32_t c = micros() - tc0;                 // fin du corps de la tache
    if (c > gCAcqMaxUs) gCAcqMaxUs = c;
    Serial.printf("[C-ACQ] %lu us (max %lu us)\n", (unsigned long)c, (unsigned long)gCAcqMaxUs);
  }
}

void TaskInference(void*) {
  Sample s;
  for (;;) {
    xQueueReceive(qSamples, &s, portMAX_DELAY);
    uint32_t tc0 = micros();                     // debut du corps de la tache (C)
    Result r;
    r.s = s;
    uint32_t t0 = micros();
    r.cls = (uint8_t)clf.predict(s.x);
    r.tInfUs = micros() - t0;

    digitalWrite(PIN_LED_ALERT, r.cls == 3 ? HIGH : LOW);
    digitalWrite(PIN_LED_OK, r.cls <= 1 ? HIGH : LOW);

    if (xQueueSend(qResults, &r, 0) != pdTRUE) droppedSamples++;

    uint32_t c = micros() - tc0;                 // fin du corps de la tache (hors affichage)
    if (c > gCInfMaxUs) gCInfMaxUs = c;

    Serial.printf("[INF] seq=%lu ligne=%u -> %s (%u us) | DHT22 %.1f degC %.1f %%\n",
                  (unsigned long)s.seq, s.row, CLASS_NAMES[r.cls], r.tInfUs, s.dhtT, s.dhtH);
    Serial.printf("[C-INF] %lu us (max %lu us)\n", (unsigned long)c, (unsigned long)gCInfMaxUs);
  }
}

// Commande retenue du Fog : {"v": 3, "alert_threshold": 0.62}. Un broker public n'est pas
// authentifie : on valide les valeurs avant de les appliquer.
static void onCommand(char* topic, byte* payload, unsigned int len) {
  char b[96];
  if (len >= sizeof(b)) len = sizeof(b) - 1;
  memcpy(b, payload, len);
  b[len] = 0;
  float thr = gAlertThr;
  int v = gModelV;
  bool found = false;
  const char* p = strstr(b, "\"alert_threshold\":");
  if (p) { thr = atof(p + 18); found = true; }
  p = strstr(b, "\"v\":");
  if (p) { v = atoi(p + 4); found = true; }
  if (!found || thr < 0.0f || thr > 1.0f || v < 0) {
    Serial.println(F("[COM] commande ignoree (valeurs invalides)"));
    return;
  }
  gAlertThr = thr;
  gModelV = v;
  Serial.printf("[COM] commande recue : modele v%d, seuil %.2f\n", v, (double)thr);
}

static void ensureConnected() {
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.begin(WIFI_SSID, WIFI_PASS, 6);
    while (WiFi.status() != WL_CONNECTED) vTaskDelay(pdMS_TO_TICKS(250));
    Serial.printf("[COM] WiFi OK, IP %s\n", WiFi.localIP().toString().c_str());
  }
  while (!mqtt.connected()) {
    String id = String("noseguard-07-") + String((uint32_t)ESP.getEfuseMac(), HEX);
    if (mqtt.connect(id.c_str(), TOPIC_STAT, 0, true, "{\"online\":false}")) {
      mqtt.publish(TOPIC_STAT, "{\"online\":true}", true);
      mqtt.subscribe(TOPIC_CMD, 1);            // le message retenu arrive des l'abonnement
      Serial.println(F("[COM] MQTT connecte"));
    } else {
      Serial.printf("[COM] MQTT echec rc=%d, nouvel essai dans 2 s\n", mqtt.state());
      vTaskDelay(pdMS_TO_TICKS(2000));
    }
  }
}

void TaskCommunication(void*) {
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setCallback(onCommand);
  mqtt.setBufferSize(768);
  mqtt.setSocketTimeout(3);      // s : evite de bloquer la tache (watchdog)
  wifiClient.setTimeout(3);      // s
  char buf[700];
  Result r;
  uint32_t lastStatus = 0;
  uint8_t prevCls = 255;          // pour l'alerte : une seule fois a chaque passage a "deteriore"
  uint8_t lastPubCls = 255;       // mode S3
  uint32_t lastPubMs = 0;

  for (;;) {
    // Temps bloque a (re)connecter : pire cas de la tache (inclut les attentes)
    bool wasUp = (WiFi.status() == WL_CONNECTED) && mqtt.connected();
    uint32_t tConn0 = micros();
    ensureConnected();
    if (!wasUp) {
      uint32_t cc = micros() - tConn0;
      if (cc > gCConnMaxUs) gCConnMaxUs = cc;
      Serial.printf("[C-CONN] %lu us (max %lu us)\n", (unsigned long)cc, (unsigned long)gCConnMaxUs);
    }
    mqtt.loop();

    if (xQueueReceive(qResults, &r, pdMS_TO_TICKS(200)) == pdTRUE) {
      uint32_t tc0 = micros();                   // debut preparation + publication (C)
      const float* v = r.s.raw;
      int n = snprintf(buf, sizeof(buf),
        "{\"box\":\"%s\",\"session_id\":\"%s\",\"event_id\":\"%s-%lu\","
        "\"seq\":%lu,\"row\":%u,\"ts_ms\":%lu,"
        "\"cls\":%u,\"label\":\"%s\",\"t_inf_us\":%lu,"
        "\"mq\":[%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f,%.0f],"
        "\"temp\":%.1f,\"hum\":%.1f,\"dht_t\":%.1f,\"dht_h\":%.1f}",
        BOX_ID, gSessionId, gSessionId, (unsigned long)r.s.seq,
        (unsigned long)r.s.seq, r.s.row, (unsigned long)r.s.tAcqMs,
        r.cls, CLASS_NAMES[r.cls], (unsigned long)r.tInfUs,
        v[0], v[1], v[2], v[3], v[4], v[5], v[6], v[7], v[8], v[9],
        r.s.dhtT, r.s.dhtH);
      bool doSend = true;
      uint32_t nowMs = millis();     // instant de la decision (avant la publication)
#if S3_MODE
      // marge de 500 ms : l'echantillonnage est a 5 s, sans marge le maintien tombait a 65 s au lieu de 60 s
      doSend = (lastPubMs == 0) || (r.cls != lastPubCls) || (nowMs - lastPubMs >= S3_KEEPALIVE_MS - 500);
#endif
      bool ok = false;
      if (doSend) {
        ok = (n > 0 && n < (int)sizeof(buf) && mqtt.publish(TOPIC_INF, buf));
        if (ok) { lastPubCls = r.cls; lastPubMs = nowMs; }
      } else {
        gSkipped++;
      }
      uint32_t c = micros() - tc0;               // fin preparation + publication
      if (c > gCComMaxUs) gCComMaxUs = c;

      if (!doSend) {
        Serial.println(F("[COM] S3 : mesure non emise (classe inchangee)"));
      } else if (ok) {
        Serial.printf("[COM] publie %s (%d o)\n", TOPIC_INF, n);
      } else {
        Serial.println(F("[COM] echec publication"));
      }
      Serial.printf("[C-COM] %lu us (max %lu us)\n", (unsigned long)c, (unsigned long)gCComMaxUs);

      if (r.cls == 3 && prevCls != 3) {          // alerte a chaque passage a "deteriore"
        char a[160];
        int na = snprintf(a, sizeof(a),
          "{\"box\":\"%s\",\"session_id\":\"%s\",\"seq\":%lu,\"cls\":3,\"label\":\"deteriore\"}",
          BOX_ID, gSessionId, (unsigned long)r.s.seq);
        if (na > 0 && na < (int)sizeof(a) && mqtt.publish(TOPIC_ALRT, a)) {   // PubSubClient : QoS 0
          Serial.println(F("[COM] ALERTE publiee"));
        }
      }
      prevCls = r.cls;
    }

    if (millis() - lastStatus > 30000) {          // supervision : memoire, piles, temps C
      lastStatus = millis();
      snprintf(buf, sizeof(buf),
        "{\"online\":true,\"uptime_s\":%lu,\"heap\":%u,\"heap_min\":%u,"
        "\"stack_free\":{\"acq\":%u,\"inf\":%u,\"com\":%u},\"ticks\":%lu,\"dropped\":%lu,"
        "\"skipped\":%lu,\"model_v\":%d,\"thr\":%.2f,\"session\":\"%s\","
        "\"c_us\":{\"acq\":%lu,\"inf\":%lu,\"com\":%lu,\"conn\":%lu}}",
        millis() / 1000, ESP.getFreeHeap(), ESP.getMinFreeHeap(),
        uxTaskGetStackHighWaterMark(hAcq), uxTaskGetStackHighWaterMark(hInf),
        uxTaskGetStackHighWaterMark(hCom), (unsigned long)isrTicks,
        (unsigned long)droppedSamples,
        (unsigned long)gSkipped, gModelV, (double)gAlertThr, gSessionId,
        (unsigned long)gCAcqMaxUs, (unsigned long)gCInfMaxUs,
        (unsigned long)gCComMaxUs, (unsigned long)gCConnMaxUs);
      mqtt.publish(TOPIC_STAT, buf, true);
      Serial.printf("[STAT] %s\n", buf);
    }
    vTaskDelay(pdMS_TO_TICKS(10));   // laisse respirer IDLE0 (watchdog)
  }
}

// ------------------------------------------------------------------ setup / loop
void setup() {
  Serial.begin(115200);
  delay(200);
  Serial.println(F("\nNoseGuard Edge - equipe 07"));
  snprintf(gSessionId, sizeof(gSessionId), "wk-%08lx%08lx",
           (unsigned long)esp_random(), (unsigned long)esp_random());
  Serial.printf("Session : %s | mode S3 : %d\n", gSessionId, (int)S3_MODE);

  pinMode(PIN_LED_ALERT, OUTPUT);
  pinMode(PIN_LED_OK, OUTPUT);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  dht.setup(PIN_DHT, DHTesp::DHT22);

  selfTest();

  qSamples = xQueueCreate(8, sizeof(Sample));
  qResults = xQueueCreate(8, sizeof(Result));
  semAcq = xSemaphoreCreateBinary();

  // Communication sur le coeur 0 (pile WiFi), acquisition + inference sur le coeur 1
  xTaskCreatePinnedToCore(TaskAcquisition, "acq", STACK_ACQ, nullptr, PRIO_ACQ, &hAcq, 1);
  xTaskCreatePinnedToCore(TaskInference, "inf", STACK_INF, nullptr, PRIO_INF, &hInf, 1);
  xTaskCreatePinnedToCore(TaskCommunication, "com", STACK_COM, nullptr, PRIO_COM, &hCom, 0);

  attachInterrupt(digitalPinToInterrupt(PIN_BUTTON), onButton, FALLING);

  // Timer materiel periodique, 1 tick = 1 us
#if ESP_ARDUINO_VERSION_MAJOR >= 3
  acqTimer = timerBegin(1000000);
  timerAttachInterrupt(acqTimer, &onAcqTimer);
  timerAlarm(acqTimer, ACQ_PERIOD_MS * 1000ULL, true, 0);
#else
  acqTimer = timerBegin(0, 80, true);                      // 80 MHz / 80 = 1 MHz
  timerAttachInterrupt(acqTimer, &onAcqTimer, true);
  timerAlarmWrite(acqTimer, ACQ_PERIOD_MS * 1000ULL, true);
  timerAlarmEnable(acqTimer);
#endif

  xSemaphoreGive(semAcq);                                  // premiere mesure tout de suite
}

void loop() {
  vTaskDelete(nullptr);   // tout le travail est dans les taches FreeRTOS
}