/*
  ESP32 telemetry publisher for the streaming lab.

  Publishes 10 times per second to lab/stream/esp-01/telemetry:
    {"device":"esp-01","t_ms":<NTP time, ms>,"seq":<0,1,2,...>,"value":<deg C>,"mv":<ADC mV>}

  Wiring (bare 10k NTC thermistor + 10k resistor, voltage divider):
    ESP32 3V3 ---- thermistor ----+---- 10k resistor ---- ESP32 GND
                                  |
                               GPIO34  (ADC1 pin: ADC2 pins do not work while WiFi is on)

  Heating the thermistor lowers its resistance, so the voltage at GPIO34 and the
  temperature go UP. If the thermistor is unplugged, the 10k resistor pulls GPIO34
  to 0 V and the reading sits at the -40 C floor: a real "stuck sensor" (flatline).

  WiFi name/password and the laptop's IP go in secrets.h (not committed to git).
*/
#include <WiFi.h>
#include <PubSubClient.h>
#include <sys/time.h>
#include <math.h>
#include "secrets.h"

const char*    DEVICE    = "esp-01";
const int      PIN       = 34;
const uint32_t PERIOD_MS = 100;        // 10 samples per second

// Thermistor maths (Beta equation). Elegoo kit thermistor: 10k at 25 C, Beta ~3950.
const float R_FIXED = 10000.0;         // the 10k resistor
const float R0      = 10000.0;         // thermistor resistance at 25 C
const float BETA    = 3950.0;
const float T_REF_K = 298.15;          // 25 C in kelvin
const float VCC_MV  = 3300.0;

WiFiClient   net;
PubSubClient mqtt(net);
char         topic[64];
uint32_t     seq = 0;

uint64_t nowMs() {                     // real (NTP-synced) time in milliseconds
  struct timeval tv;
  gettimeofday(&tv, nullptr);
  return (uint64_t)tv.tv_sec * 1000ULL + tv.tv_usec / 1000;
}

void connectWiFi() {
  Serial.printf("WiFi: connecting to %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
  Serial.printf("\nWiFi OK, ESP32 IP = %s\n", WiFi.localIP().toString().c_str());
}

void syncTime() {
  configTime(0, 0, "pool.ntp.org", "time.google.com");   // UTC; resyncs automatically
  Serial.print("NTP: waiting for time");
  while (time(nullptr) < 1700000000) { delay(250); Serial.print("."); }
  Serial.printf("\nNTP OK, t_ms = %llu\n", nowMs());
}

void connectMqtt() {
  while (!mqtt.connected()) {
    Serial.printf("MQTT: connecting to %s:1883 ... ", BROKER_IP);
    if (mqtt.connect(DEVICE)) {
      Serial.println("OK");
    } else {
      Serial.printf("failed (state %d), retrying in 2 s\n", mqtt.state());
      delay(2000);
    }
  }
}

float readMv() {                       // average 16 readings to reduce ADC noise
  uint32_t sum = 0;
  for (int i = 0; i < 16; i++) sum += analogReadMilliVolts(PIN);
  return sum / 16.0;
}

float toCelsius(float mv) {
  if (mv < 5) return -40.0;                       // open circuit: thermistor unplugged
  if (mv > VCC_MV - 5) return 125.0;              // short circuit
  float r = R_FIXED * (VCC_MV / mv - 1.0);        // thermistor resistance
  float t = 1.0 / (1.0 / T_REF_K + log(r / R0) / BETA) - 273.15;
  return constrain(t, -40.0, 125.0);              // thermistor's rated range
}

void setup() {
  Serial.begin(115200);
  delay(500);
  snprintf(topic, sizeof(topic), "lab/stream/%s/telemetry", DEVICE);
  connectWiFi();
  syncTime();
  mqtt.setServer(BROKER_IP, 1883);
  connectMqtt();
}

void loop() {
  static uint64_t next = 0;
  if (WiFi.status() != WL_CONNECTED) connectWiFi();
  if (!mqtt.connected()) connectMqtt();
  mqtt.loop();

  uint64_t now = nowMs();
  if (now < next) return;
  next = now + PERIOD_MS;

  float mv = readMv();
  float c  = toCelsius(mv);
  char msg[160];
  snprintf(msg, sizeof(msg),
           "{\"device\":\"%s\",\"t_ms\":%llu,\"seq\":%lu,\"value\":%.2f,\"mv\":%.0f}",
           DEVICE, now, (unsigned long)seq, c, mv);
  bool ok = mqtt.publish(topic, msg);
  if (seq % 10 == 0) Serial.printf("%s %s\n", ok ? "sent" : "SEND FAILED", msg);
  seq++;
}
