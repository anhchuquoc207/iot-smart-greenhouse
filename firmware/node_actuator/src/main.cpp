// Member 2: ESP-NOW receiver / USB bridge / relays / authenticated Wi-Fi OTA.
// Arduino-ESP32 2.0.17 (PlatformIO espressif32 6.9.0).
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WebServer.h>
#include <Update.h>
#include <Preferences.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_mac.h>
#include <mbedtls/sha256.h>
#include "config.h"

struct SensorPacket { float temp; float hum; int32_t soil; };
static_assert(sizeof(SensorPacket) == 12, "Must match original node 1 ABI");
struct Sample { SensorPacket data; uint8_t mac[6]; uint32_t at; };
QueueHandle_t samples;
WebServer server(80);
bool pump = false, fan = false, haveSensor = false, maintenance = false;
bool otaAuthenticated = false, otaOK = false, otaWriting = false;
bool wifiReady = false;
uint32_t lastSensor = 0, lastHost = 0, pumpStarted = 0, lastState = 0;
uint32_t otaActivity = 0, otaExpectedSize = 0, otaReceived = 0;
uint32_t received = 0, rejected = 0, dropped = 0;
portMUX_TYPE counterMux = portMUX_INITIALIZER_UNLOCKED;
String serialLine, otaExpectedHash, otaError;
String wifiSsid, wifiPassword, otaPassword;
mbedtls_sha256_context otaHash;

void emit(JsonDocument &doc) { serializeJson(doc, Serial); Serial.println(); }
bool sensorFresh() { return haveSensor && uint32_t(millis()-lastSensor) < SENSOR_TIMEOUT_MS; }
void setOutput(bool isPump, bool on) {
  bool &state = isPump ? pump : fan;
  if (isPump && on && !state) pumpStarted = millis();
  state = on;
  digitalWrite(isPump ? PUMP_PIN : FAN_PIN, RELAY_ACTIVE_LOW ? !on : on);
}
void stopAll() { setOutput(true, false); setOutput(false, false); }
void stateMessage(const char *reason = "periodic") {
  StaticJsonDocument<640> doc;
  doc["type"] = "state"; doc["pump"] = pump; doc["fan"] = fan;
  doc["sensor_online"] = sensorFresh(); doc["maintenance"] = maintenance;
  doc["current_fw_title"] = FW_TITLE; doc["current_fw_version"] = FW_VERSION;
  doc["ip"] = wifiReady ? WiFi.localIP().toString() : "";
  doc["ota_ready"] = wifiReady && otaPassword.length() >= 16;
  doc["mac"] = WiFi.macAddress(); doc["channel"] = WiFi.channel();
  doc["uptime_ms"] = millis(); doc["reason"] = reason;
  portENTER_CRITICAL(&counterMux);
  doc["espnow_rejected"] = rejected; doc["espnow_queue_dropped"] = dropped;
  portEXIT_CRITICAL(&counterMux);
  doc["espnow_received"] = received;
  emit(doc);
}
void onReceive(const uint8_t *mac, const uint8_t *bytes, int len) {
  Sample sample;
  bool valid = len == sizeof(SensorPacket);
  if (valid) {
    memcpy(&sample.data, bytes, sizeof(SensorPacket));
    valid = isfinite(sample.data.temp) && isfinite(sample.data.hum) &&
      sample.data.temp >= -40 && sample.data.temp <= 85 &&
      sample.data.hum >= 0 && sample.data.hum <= 100 &&
      sample.data.soil >= 0 && sample.data.soil <= 100;
  }
  if (!valid) { portENTER_CRITICAL(&counterMux); ++rejected; portEXIT_CRITICAL(&counterMux); return; }
  memcpy(sample.mac, mac, 6); sample.at = millis();
  if (xQueueSend(samples, &sample, 0) != pdTRUE) {
    portENTER_CRITICAL(&counterMux); ++dropped; portEXIT_CRITICAL(&counterMux);
  }
}
void command(const String &line) {
  StaticJsonDocument<768> in;
  if (deserializeJson(in, line)) return;
  const char *method = in["method"] | "";
  if (!strcmp(method, "heartbeat")) { lastHost = millis(); return; }
  StaticJsonDocument<384> out;
  out["type"] = "ack"; out["id"] = in["id"].as<String>();
  bool ok = true;
  const char *error = "";
  if (!strcmp(method, "configureNetwork")) {
    String ssid=in["params"]["ssid"] | "";
    String password=in["params"]["password"] | "";
    String ota=in["params"]["ota_password"] | "";
    if (ssid.length()<1 || ssid.length()>32 || password.length()>63 || ota.length()<16 || ota.length()>96 || maintenance) {
      ok=false; error="invalid_network_config";
    } else {
      stopAll(); Preferences prefs;
      if (!prefs.begin("greenhouse",false)) { ok=false; error="nvs_open_failed"; }
      else {
        bool saved=prefs.putString("ssid",ssid)>0;
        prefs.putString("wifi_pw",password);
        saved &= prefs.getString("wifi_pw")==password;
        saved &= prefs.putString("ota_pw",ota)>0;
        prefs.end();
        if (!saved) { ok=false; error="nvs_write_failed"; }
      }
    }
    out["ok"]=ok; out["error"]=error; emit(out);
    if (ok) { delay(300); ESP.restart(); }
    return;
  } else if (!strcmp(method, "setPump") || !strcmp(method, "setFan")) {
    if (!in["params"].is<bool>()) { ok=false; error="boolean_required"; }
    else if (maintenance) { ok=false; error="ota_in_progress"; }
    else if (in["params"].as<bool>() && (!sensorFresh() || uint32_t(millis()-lastHost) >= GATEWAY_TIMEOUT_MS)) {
      ok=false; error="sensor_or_gateway_stale";
    } else setOutput(!strcmp(method,"setPump"), in["params"].as<bool>());
  } else if (!strcmp(method, "allOff")) stopAll();
  else if (!strcmp(method, "getState")) {}
  else { ok=false; error="unknown_method"; }
  out["ok"]=ok; out["error"]=error; out["pump"]=pump; out["fan"]=fan;
  emit(out); stateMessage("command");
}
bool authorized() {
  return otaPassword.length() >= 16 && server.authenticate("admin", otaPassword.c_str());
}
void failOTA(const char *reason) {
  otaError=reason; otaOK=false;
  if (otaWriting) Update.abort();
  otaWriting=false; maintenance=false; stopAll();
}
void uploadOTA() {
  HTTPUpload &up = server.upload();
  if (up.status == UPLOAD_FILE_START) {
    otaAuthenticated = authorized(); otaOK=false; otaError="";
    if (!otaAuthenticated) return;
    otaExpectedHash = server.header("X-SHA256"); otaExpectedHash.toLowerCase();
    String sizeText = server.header("X-Firmware-Size");
    otaExpectedSize = sizeText.toInt(); otaReceived=0;
    bool hex = otaExpectedHash.length() == 64;
    for (size_t i=0;i<otaExpectedHash.length();++i) hex &= isxdigit(otaExpectedHash[i]);
    if (!hex || otaExpectedSize < 32 || otaExpectedSize > 0x1E0000 ||
        server.header("X-Firmware-Title") != FW_TITLE) {
      otaError="invalid_metadata_or_target"; return;
    }
    maintenance=true; stopAll(); otaActivity=millis();
    mbedtls_sha256_starts_ret(&otaHash, 0);
    otaWriting = Update.begin(otaExpectedSize, U_FLASH);
    if (!otaWriting) failOTA("begin_failed");
    stateMessage("ota_start");
  } else if (up.status == UPLOAD_FILE_WRITE && otaAuthenticated && otaWriting) {
    otaActivity=millis();
    if (otaReceived + up.currentSize > otaExpectedSize ||
        Update.write(up.buf, up.currentSize) != up.currentSize) { failOTA("write_failed"); return; }
    mbedtls_sha256_update_ret(&otaHash, up.buf, up.currentSize); otaReceived += up.currentSize;
  } else if (up.status == UPLOAD_FILE_END && otaAuthenticated && otaWriting) {
    uint8_t hash[32]; char hex[65]; mbedtls_sha256_finish_ret(&otaHash, hash);
    for (int i=0;i<32;++i) sprintf(hex+2*i,"%02x",hash[i]); hex[64]=0;
    if (otaReceived != otaExpectedSize || otaExpectedHash != hex) { failOTA("checksum_or_size_mismatch"); return; }
    if (!Update.end()) { failOTA("finalize_failed"); return; }
    otaWriting=false; otaOK=true;
  } else if (up.status == UPLOAD_FILE_ABORTED && otaAuthenticated) failOTA("upload_aborted");
}
void startOTA() {
  const char *headers[]={"X-SHA256","X-Firmware-Size","X-Firmware-Title"};
  server.collectHeaders(headers,3);
  server.on("/health", HTTP_GET, []() {
    if (!authorized()) { server.requestAuthentication(); return; }
    StaticJsonDocument<256> doc; doc["title"]=FW_TITLE; doc["version"]=FW_VERSION;
    String body; serializeJson(doc, body); server.send(200,"application/json",body);
  });
  server.on("/update", HTTP_POST, []() {
    if (!otaAuthenticated) { server.requestAuthentication(); return; }
    if (!otaOK) { maintenance=false; server.send(400,"text/plain",otaError); return; }
    server.send(200,"application/json","{\"accepted\":true}");
    Serial.println("{\"type\":\"ota\",\"state\":\"UPDATING\"}");
    delay(300); ESP.restart();
  }, uploadOTA);
  server.begin();
}
void setup() {
  // Set inactive output latch BEFORE enabling pins.
  digitalWrite(PUMP_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(FAN_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);
  pinMode(PUMP_PIN, OUTPUT); pinMode(FAN_PIN, OUTPUT); stopAll();
  Serial.begin(115200); delay(1000);
  Preferences prefs;
  if (prefs.begin("greenhouse",true)) {
    wifiSsid=prefs.getString("ssid",NODE2_WIFI_SSID);
    wifiPassword=prefs.getString("wifi_pw",NODE2_WIFI_PASSWORD);
    otaPassword=prefs.getString("ota_pw",NODE2_OTA_PASSWORD); prefs.end();
  } else {
    wifiSsid=NODE2_WIFI_SSID; wifiPassword=NODE2_WIFI_PASSWORD; otaPassword=NODE2_OTA_PASSWORD;
  }
  serialLine.reserve(512); mbedtls_sha256_init(&otaHash);
  samples=xQueueCreate(16,sizeof(Sample));
  if (!samples) { Serial.println("{\"type\":\"fatal\",\"error\":\"queue_init\"}"); return; }
  // Configure the runtime base MAC BEFORE Arduino initializes Wi-Fi/netif.
  // In this ESP32-S3 SDK, the STA MAC equals the base MAC. No eFuse is written.
  if (esp_base_mac_addr_set(NODE2_MAC) != ESP_OK) {
    Serial.println("{\"type\":\"fatal\",\"error\":\"mac_config\"}"); return;
  }
  WiFi.persistent(false);
  if (!WiFi.mode(WIFI_STA)) {
    Serial.println("{\"type\":\"fatal\",\"error\":\"wifi_init\"}"); return;
  }
  uint8_t actualMac[6];
  if (esp_wifi_get_mac(WIFI_IF_STA, actualMac) != ESP_OK ||
      memcmp(actualMac, NODE2_MAC, sizeof(actualMac)) != 0) {
    Serial.println("{\"type\":\"fatal\",\"error\":\"mac_verify\"}"); return;
  }
  WiFi.setSleep(false);
  esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
  if (wifiSsid.length() && otaPassword.length() >= 16) {
    WiFi.begin(wifiSsid.c_str(), wifiPassword.c_str(), ESPNOW_CHANNEL);
    uint32_t start=millis();
    while (WiFi.status()!=WL_CONNECTED && millis()-start<12000) delay(100);
    wifiReady = WiFi.status()==WL_CONNECTED && WiFi.channel()==ESPNOW_CHANNEL;
    if (!wifiReady) {
      WiFi.disconnect(false); WiFi.setAutoReconnect(false);
      esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
      Serial.println("{\"type\":\"warning\",\"error\":\"wifi_unavailable_or_wrong_channel_ota_disabled\"}");
    } else { WiFi.setAutoReconnect(false); startOTA(); }
  }
  if (esp_now_init()!=ESP_OK) { Serial.println("{\"type\":\"fatal\",\"error\":\"espnow_init\"}"); return; }
  esp_now_register_recv_cb(onReceive);
  stateMessage("boot");
}
void loop() {
  if (wifiReady && WiFi.status()!=WL_CONNECTED) {
    wifiReady=false; server.stop(); WiFi.disconnect(false);
    esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
    stateMessage("wifi_lost_ota_disabled_until_reboot");
  }
  if (wifiReady) server.handleClient();
  if (otaWriting && uint32_t(millis()-otaActivity)>15000) failOTA("upload_timeout");
  while (Serial.available()) {
    char c=Serial.read();
    if (c=='\n') { command(serialLine); serialLine=""; }
    else if (c!='\r') {
      if (serialLine.length()<511) serialLine+=c;
      else { while (Serial.available() && Serial.read()!='\n') {} serialLine=""; }
    }
  }
  Sample sample;
  while (samples && xQueueReceive(samples,&sample,0)==pdTRUE) {
    lastSensor=sample.at; haveSensor=true; ++received;
    StaticJsonDocument<384> doc;
    doc["type"]="telemetry"; doc["temperature"]=sample.data.temp;
    doc["humidity"]=sample.data.hum; doc["soil_moisture"]=sample.data.soil;
    char mac[18]; snprintf(mac,sizeof(mac),"%02X:%02X:%02X:%02X:%02X:%02X",sample.mac[0],sample.mac[1],sample.mac[2],sample.mac[3],sample.mac[4],sample.mac[5]);
    doc["sensor_mac"]=mac; doc["seq"]=received; doc["node_uptime_ms"]=sample.at; emit(doc);
  }
  bool stale=!sensorFresh() || uint32_t(millis()-lastHost)>=GATEWAY_TIMEOUT_MS;
  if ((pump || fan) && (stale || maintenance)) { stopAll(); stateMessage("failsafe_stale_or_ota"); }
  if (pump && uint32_t(millis()-pumpStarted)>=PUMP_MAX_ON_MS) {
    setOutput(true,false); stateMessage("pump_max_runtime");
  }
  if (uint32_t(millis()-lastState)>=1000) { lastState=millis(); stateMessage(); }
  delay(2);
}
