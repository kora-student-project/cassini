/*
  Peat fire monitoring node: Wemos D1 mini (ESP8266) + DHT11 + GPS (NEO-6M) + HW-038 water level.

  Every SEND_INTERVAL_MS it reads the sensors and POSTs JSON to the demo backend:
    POST http://SERVER_HOST:SERVER_PORT/api/v1/readings
    {"device_id":"node-01","name":"Node 01","air_temp_c":23.4,"air_humidity_pct":48,
     "water_raw":312,"water_level_pct":42.9,"lat":50.45,"lon":30.52,"gps_fix":true,
     "gnss_fix_quality":2,"satellites_used":8,"sbas_enabled":true,"galileo_enabled":false}

  GNSS: at start-up the node asks the receiver (UBX protocol) to use EGNOS corrections (SBAS) and
  Galileo. Each setting reports whether the receiver accepted it. A NEO-6M accepts EGNOS but is
  GPS-only, so it rejects Galileo; a NEO-M8N or newer on the same pins accepts both.
  No authentication (demo). The built-in LED blinks once after each successful send.

  Wiring (see docs/wiring.svg):
    DHT11   VCC -> 3V3   GND -> G   DATA -> D2 (GPIO4)
    GPS     VCC -> 5V    GND -> G   TX   -> D7 (GPIO13, our RX)   RX -> D6 (GPIO12, needed to send the EGNOS/Galileo settings)
    HW-038  +   -> D1 (GPIO5, powered only while measuring)   -   -> G   S -> A0

  PlatformIO project: board d1_mini; libraries are listed in platformio.ini and installed automatically.
*/
#include <Arduino.h>
#include <ESP8266WiFi.h>
#include <ESP8266HTTPClient.h>
#include <SoftwareSerial.h>
#include <TinyGPSPlus.h>
#include <DHT.h>

// Your Wi-Fi, server address and calibration. Create it once: copy include/config.example.h
// to include/config.h (git-ignored, so the Wi-Fi password never goes to the repository).
#include "config.h"

// ---- Pins ----
const uint8_t PIN_DHT = D2;          // DHT11 data
const uint8_t PIN_GPS_RX = D7;       // ESP receives here  <- GPS TX
const uint8_t PIN_GPS_TX = D6;       // ESP sends here     -> GPS RX (not needed for reading)
const uint8_t PIN_WATER_POWER = D1;  // powers the HW-038 only while measuring (less corrosion)
const uint8_t PIN_WATER = A0;        // HW-038 signal

const uint32_t GPS_BAUD = 9600;               // NEO-6M default
const uint32_t GPS_MAX_FIX_AGE_MS = 5000;     // older positions are treated as "no fix"
const uint32_t WIFI_CONNECT_TIMEOUT_MS = 15000;

DHT dht(PIN_DHT, DHT11);
SoftwareSerial gpsSerial(PIN_GPS_RX, PIN_GPS_TX);
TinyGPSPlus gps;
// NMEA fields TinyGPSPlus does not expose: GGA fix quality (2 = differential, i.e. EGNOS), Galileo satellites in view.
TinyGPSCustom ggaQualityGP(gps, "GPGGA", 6);
TinyGPSCustom ggaQualityGN(gps, "GNGGA", 6);
TinyGPSCustom galileoInView(gps, "GAGSV", 3);
int sbasAccepted = -1;     // -1 unknown, 0 rejected / no answer, 1 accepted
int galileoAccepted = -1;
unsigned long lastSendMs = 0;
bool firstSend = true;

// Read whatever the GPS has sent so far (call often: the software serial buffer is small).
void feedGps() {
  while (gpsSerial.available()) gps.encode(gpsSerial.read());
}

// Wait without losing GPS data.
void waitMs(unsigned long ms) {
  unsigned long start = millis();
  while (millis() - start < ms) {
    feedGps();
    yield();
  }
}

// ---- UBX (u-blox binary protocol) ----
// Send one UBX message and wait for the receiver's ACK (1) or NAK / no answer (0).
int sendUbx(uint8_t cls, uint8_t id, const uint8_t* payload, uint16_t len) {
  uint8_t ckA = 0, ckB = 0;
  auto add = [&](uint8_t b) { ckA += b; ckB += ckA; };
  uint8_t head[4] = {cls, id, (uint8_t)(len & 0xFF), (uint8_t)(len >> 8)};
  gpsSerial.write(0xB5);
  gpsSerial.write(0x62);
  for (uint8_t b : head) { gpsSerial.write(b); add(b); }
  for (uint16_t i = 0; i < len; i++) { gpsSerial.write(payload[i]); add(payload[i]); }
  gpsSerial.write(ckA);
  gpsSerial.write(ckB);
  // Answer: B5 62 05 01 (ACK) or 05 00 (NAK), length 2, then the class and id we sent.
  const uint8_t want[] = {0xB5, 0x62, 0x05};
  uint8_t match = 0, kind = 0;
  unsigned long start = millis();
  while (millis() - start < 1500) {
    if (!gpsSerial.available()) { yield(); continue; }
    uint8_t b = gpsSerial.read();
    if (match < 3) { match = (b == want[match]) ? match + 1 : (b == 0xB5 ? 1 : 0); continue; }
    if (match == 3) { kind = b; match++; continue; }               // 0x01 ACK, 0x00 NAK
    if (match == 4 || match == 5) { match++; continue; }           // length (2, 0)
    if (match == 6) { match = (b == cls) ? 7 : 0; continue; }
    if (match == 7) { if (b == id) return kind == 0x01 ? 1 : 0; match = 0; }
  }
  return 0;
}

// Ask for EGNOS (SBAS) corrections and Galileo; remember what the receiver accepted.
void configureGnss() {
  // UBX-CFG-SBAS: enabled; use for ranging + differential corrections; up to 3 SBAS channels;
  // scan only EGNOS PRNs 121, 123, 124, 126, 136 (bits from PRN 120).
  const uint32_t egnos = (1UL << 1) | (1UL << 3) | (1UL << 4) | (1UL << 6) | (1UL << 16);
  const uint8_t sbas[8] = {0x01, 0x03, 3, 0, (uint8_t)egnos, (uint8_t)(egnos >> 8), (uint8_t)(egnos >> 16), (uint8_t)(egnos >> 24)};
  sbasAccepted = sendUbx(0x06, 0x16, sbas, sizeof(sbas));
  // UBX-CFG-GNSS (u-blox 8 and newer): enable Galileo E1 with 4..8 channels.
  const uint8_t gnss[12] = {0x00, 0x00, 0xFF, 0x01, /* block: */ 0x02, 4, 8, 0, 0x01, 0x00, 0x01, 0x01};
  galileoAccepted = sendUbx(0x06, 0x3E, gnss, sizeof(gnss));
  Serial.printf("GNSS: EGNOS %s, Galileo %s\n", sbasAccepted ? "on" : "not accepted",
                galileoAccepted ? "on" : "not accepted (a NEO-6M is GPS-only)");
}

int fixQuality() {
  if (ggaQualityGN.isValid()) return atoi(ggaQualityGN.value());
  if (ggaQualityGP.isValid()) return atoi(ggaQualityGP.value());
  return -1;
}

bool ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  Serial.printf("Wi-Fi: connecting to \"%s\"", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < WIFI_CONNECT_TIMEOUT_MS) {
    waitMs(500);
    Serial.print('.');
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf(" ok, IP %s\n", WiFi.localIP().toString().c_str());
    return true;
  }
  Serial.println(" failed (will retry next cycle)");
  return false;
}

// Average of 10 readings with the probe powered; returns 0..1023.
int readWaterRaw() {
  digitalWrite(PIN_WATER_POWER, HIGH);
  waitMs(50);  // let the reading settle
  long sum = 0;
  for (int i = 0; i < 10; i++) {
    sum += analogRead(PIN_WATER);
    waitMs(5);
  }
  digitalWrite(PIN_WATER_POWER, LOW);
  return sum / 10;
}

float waterPercent(int raw) {
  float pct = (raw - WATER_RAW_DRY) * 100.0f / (WATER_RAW_WET - WATER_RAW_DRY);
  return constrain(pct, 0.0f, 100.0f);
}

// JSON value or null when the sensor gave nothing.
String num(float v, int decimals) {
  return isnan(v) ? String("null") : String(v, decimals);
}

void blink() {
  digitalWrite(LED_BUILTIN, LOW);  // the D1 mini LED is active-low
  waitMs(80);
  digitalWrite(LED_BUILTIN, HIGH);
}

void sendReading() {
  float temp = dht.readTemperature();
  float hum = dht.readHumidity();
  int waterRaw = readWaterRaw();
  float waterPct = waterPercent(waterRaw);
  bool fix = gps.location.isValid() && gps.location.age() < GPS_MAX_FIX_AGE_MS;

  String body = String("{\"device_id\":\"") + DEVICE_ID + "\",\"name\":\"" + DEVICE_NAME + "\"" +
                ",\"air_temp_c\":" + num(temp, 1) +
                ",\"air_humidity_pct\":" + num(hum, 1) +
                ",\"water_raw\":" + waterRaw +
                ",\"water_level_pct\":" + num(waterPct, 1) +
                ",\"gps_fix\":" + (fix ? "true" : "false");
  if (fix) body += ",\"lat\":" + String(gps.location.lat(), 6) + ",\"lon\":" + String(gps.location.lng(), 6);
  int quality = fixQuality();
  if (quality >= 0) body += String(",\"gnss_fix_quality\":") + quality;
  if (gps.satellites.isValid()) body += String(",\"satellites_used\":") + gps.satellites.value();
  if (galileoInView.isValid()) body += String(",\"galileo_in_view\":") + atoi(galileoInView.value());
  if (sbasAccepted >= 0) body += String(",\"sbas_enabled\":") + (sbasAccepted ? "true" : "false");
  if (galileoAccepted >= 0) body += String(",\"galileo_enabled\":") + (galileoAccepted ? "true" : "false");
  body += "}";

  Serial.printf("T=%s C  H=%s %%  water raw=%d (%.0f %%)  GPS %s, satellites %u\n",
                num(temp, 1).c_str(), num(hum, 1).c_str(), waterRaw, waterPct,
                fix ? "fix" : "no fix", gps.satellites.isValid() ? (unsigned)gps.satellites.value() : 0u);
  if (isnan(temp) || isnan(hum)) Serial.println("DHT11: no data (check wiring on D2)");
  if (gps.charsProcessed() < 10) Serial.println("GPS: no data received (check GPS TX -> D7, and 5V power)");

  if (!ensureWifi()) return;
  WiFiClient client;
  HTTPClient http;
  String url = String("http://") + SERVER_HOST + ":" + SERVER_PORT + "/api/v1/readings";
  http.begin(client, url);
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(body);
  if (code > 0) {
    Serial.printf("POST %s -> %d %s\n", url.c_str(), code, http.getString().c_str());
    if (code == 201) blink();
  } else {
    Serial.printf("POST %s failed: %s\n", url.c_str(), http.errorToString(code).c_str());
  }
  http.end();
}

void setup() {
  Serial.begin(115200);
  Serial.println("\nPeat fire monitoring node " DEVICE_ID);
  pinMode(LED_BUILTIN, OUTPUT);
  digitalWrite(LED_BUILTIN, HIGH);
  pinMode(PIN_WATER_POWER, OUTPUT);
  digitalWrite(PIN_WATER_POWER, LOW);
  dht.begin();
  gpsSerial.begin(GPS_BAUD);
  configureGnss();
  ensureWifi();
}

void loop() {
  feedGps();
  if (firstSend || millis() - lastSendMs >= SEND_INTERVAL_MS) {
    firstSend = false;
    lastSendMs = millis();
    sendReading();
  }
}
