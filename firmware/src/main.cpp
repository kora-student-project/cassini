/*
  Peat fire monitoring node: Wemos D1 mini (ESP8266) + DHT11 + GPS (NEO-6M) + HW-038 water level.

  Every SEND_INTERVAL_MS it reads the sensors and POSTs JSON to the demo backend:
    POST http://SERVER_HOST:SERVER_PORT/api/v1/readings
    {"device_id":"node-01","name":"Node 01","air_temp_c":23.4,"air_humidity_pct":48,
     "water_raw":312,"water_level_pct":42.9,"lat":50.45,"lon":30.52,"gps_fix":true}
  No authentication (demo). The built-in LED blinks once after each successful send.

  Wiring (see docs/wiring.svg):
    DHT11   VCC -> 3V3   GND -> G   DATA -> D2 (GPIO4)
    GPS     VCC -> 5V    GND -> G   TX   -> D7 (GPIO13, our RX)   RX -> D6 (GPIO12, optional)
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
