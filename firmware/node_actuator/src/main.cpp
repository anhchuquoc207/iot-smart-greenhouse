// Member 2: ESP-NOW bridge, relays, and autonomous CoreIOT HTTPS pull OTA.
// PlatformIO espressif32 6.9.0 / Arduino-ESP32 2.0.17.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Update.h>
#include <Preferences.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_mac.h>
#include <mbedtls/sha256.h>
#include <sys/time.h>
#include <time.h>
#include <freertos/event_groups.h>
#include "config.h"
#include "ota_policy.h"

extern const uint8_t caBundle[] asm("_binary_certs_x509_crt_bundle_bin_start");
struct SensorPacket { float temp; float hum; int32_t soil; };
static_assert(sizeof(SensorPacket)==12, "Must match original node 1 ABI");
struct Sample { SensorPacket data; uint8_t mac[6]; uint32_t at; };
struct OtaEvent { char state[16]; char error[80]; uint32_t bytes; };
QueueHandle_t samples, otaEvents;
EventGroupHandle_t otaSignals;
TaskHandle_t otaTask=nullptr;
constexpr EventBits_t OUTPUTS_SAFE=BIT0;
bool pump=false, fan=false, haveSensor=false, radioReady=false;
volatile bool maintenance=false, otaBusy=false, wifiReady=false;
bool otaEnabled=false, serialOverflow=false;
uint32_t lastSensor=0,lastHost=0,pumpStarted=0,lastState=0;
uint32_t received=0,rejected=0,dropped=0,otaBytes=0;
portMUX_TYPE counterMux=portMUX_INITIALIZER_UNLOCKED;
String serialLine,wifiSsid,wifiPassword,coreUrl,coreToken,configurationId;
String fwState="IDLE",fwError;
String pendingVersion,pendingHash;
String taskState="IDLE",taskError; // Only the OTA task accesses these two strings.

void emit(JsonDocument &doc) { serializeJson(doc,Serial); Serial.println(); }
bool sensorFresh() { return haveSensor && uint32_t(millis()-lastSensor)<SENSOR_TIMEOUT_MS; }
void setOutput(bool isPump,bool on) {
  bool &state=isPump ? pump : fan;
  if (isPump && on && !state) pumpStarted=millis();
  state=on;
  digitalWrite(isPump ? PUMP_PIN : FAN_PIN,RELAY_ACTIVE_LOW ? !on : on);
}
void stopAll() { setOutput(true,false); setOutput(false,false); }
bool otaConfigured() { return otaEnabled && ota_policy::origin(coreUrl.c_str()) && coreToken.length(); }
void stateMessage(const char *reason="periodic") {
  StaticJsonDocument<1024> doc;
  doc["type"]="state"; doc["pump"]=pump; doc["fan"]=fan;
  doc["sensor_online"]=sensorFresh(); doc["radio_ready"]=radioReady;
  doc["maintenance"]=maintenance; doc["ota_busy"]=otaBusy;
  doc["current_fw_title"]=FW_TITLE; doc["current_fw_version"]=FW_VERSION;
  doc["fw_state"]=fwState; doc["fw_error"]=fwError; doc["fw_downloaded_bytes"]=otaBytes;
  doc["wifi_ready"]=wifiReady; doc["ip"]=wifiReady ? WiFi.localIP().toString() : "";
  doc["ota_configured"]=otaConfigured(); doc["ota_ready"]=wifiReady && otaConfigured();
  doc["ota_mode"]="coreiot_http_pull"; doc["configuration_id"]=configurationId;
  doc["mac"]=WiFi.macAddress(); doc["channel"]=WiFi.channel();
  doc["uptime_ms"]=millis(); doc["reason"]=reason;
  portENTER_CRITICAL(&counterMux);
  doc["espnow_rejected"]=rejected; doc["espnow_queue_dropped"]=dropped;
  portEXIT_CRITICAL(&counterMux);
  doc["espnow_received"]=received; emit(doc);
}
void onReceive(const uint8_t *mac,const uint8_t *bytes,int len) {
  Sample sample;
  bool valid=len==sizeof(SensorPacket);
  if (valid) {
    memcpy(&sample.data,bytes,sizeof(SensorPacket));
    valid=isfinite(sample.data.temp) && isfinite(sample.data.hum) &&
      sample.data.temp>=-40 && sample.data.temp<=85 &&
      sample.data.hum>=0 && sample.data.hum<=100 &&
      sample.data.soil>=0 && sample.data.soil<=100;
  }
  if (!valid) { portENTER_CRITICAL(&counterMux); ++rejected; portEXIT_CRITICAL(&counterMux); return; }
  memcpy(sample.mac,mac,6); sample.at=millis();
  if (xQueueSend(samples,&sample,0)!=pdTRUE) {
    portENTER_CRITICAL(&counterMux); ++dropped; portEXIT_CRITICAL(&counterMux);
  }
}
void postOta(const char *state,const char *error="",uint32_t bytes=0) {
  taskState=state; taskError=error;
  OtaEvent event={};
  strlcpy(event.state,state,sizeof(event.state)); strlcpy(event.error,error,sizeof(event.error));
  event.bytes=bytes; xQueueSend(otaEvents,&event,pdMS_TO_TICKS(500));
}
String encode(const String &value) {
  String out;
  for (size_t i=0;i<value.length();++i) {
    unsigned char c=value[i];
    if (isalnum(c) || c=='-' || c=='_' || c=='.' || c=='~') out+=(char)c;
    else { char escaped[4]; snprintf(escaped,sizeof(escaped),"%%%02X",c); out+=escaped; }
  }
  return out;
}
void prepareHttp(HTTPClient &http,WiFiClientSecure &tls) {
  tls.setCACertBundle(caBundle); tls.setHandshakeTimeout(10);
  http.setConnectTimeout(8000); http.setTimeout(8000);
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  http.useHTTP10(true); http.setReuse(false);
}
class JsonSink:public Stream {
public:
  String value;
  size_t write(uint8_t b) override { return write(&b,1); }
  size_t write(const uint8_t *data,size_t size) override {
    if (value.length()+size>4096) return 0;
    return value.concat((const char*)data,size) ? size : 0;
  }
  int available() override { return 0; }
  int read() override { return -1; }
  int peek() override { return -1; }
  void flush() override {}
};
int coreJson(const String &suffix,const String *body=nullptr,String *result=nullptr) {
  if (!wifiReady) return -1;
  WiFiClientSecure tls; HTTPClient http; prepareHttp(http,tls);
  // Token stays on this board. No URL/credentials are printed.
  if (!http.begin(tls,coreUrl+"/api/v1/"+encode(coreToken)+suffix)) return -2;
  int code;
  if (body) { http.addHeader("Content-Type","application/json"); code=http.POST(*body); }
  else code=http.GET();
  if (code==200 && result) {
    JsonSink sink;
    if (http.getSize()>4096 || http.writeToStream(&sink)<0) code=-3;
    else *result=sink.value;
  }
  http.end(); return code;
}
bool reportStatus() {
  StaticJsonDocument<512> doc;
  doc["current_fw_title"]=FW_TITLE; doc["current_fw_version"]=FW_VERSION;
  doc["fw_version"]=FW_VERSION; doc["fw_state"]=taskState; doc["fw_error"]=taskError;
  doc["ota_mode"]="coreiot_http_pull";
  String body; serializeJson(doc,body);
  int code=coreJson("/telemetry",&body);
  return code>=200 && code<300;
}
bool pending(const String &version="",const String &checksum="") {
  Preferences prefs;
  if (!prefs.begin("greenhouse",false)) return false;
  bool ok=true;
  if (!version.length()) prefs.remove("pending");
  else {
    StaticJsonDocument<256> doc; doc["version"]=version; doc["sha256"]=checksum;
    String json; serializeJson(doc,json); ok=prefs.putString("pending",json)==json.length();
  }
  prefs.end(); return ok;
}
class FirmwareSink:public Stream {
public:
  ota_policy::ImageGuard guard;
  mbedtls_sha256_context hash;
  bool good=true;
  uint32_t started=millis(),progress=0;
  explicit FirmwareSink(uint32_t size):guard(size) {
    mbedtls_sha256_init(&hash); good=mbedtls_sha256_starts_ret(&hash,0)==0;
  }
  ~FirmwareSink() { mbedtls_sha256_free(&hash); }
  size_t write(uint8_t b) override { return write(&b,1); }
  size_t write(const uint8_t *data,size_t size) override {
    if (!good || uint32_t(millis()-started)>180000 || !guard.accept(data,size) ||
        Update.write(const_cast<uint8_t*>(data),size)!=size ||
        mbedtls_sha256_update_ret(&hash,data,size)!=0) { good=false; return 0; }
    if (guard.received()-progress>=65536) {
      progress=guard.received(); postOta("DOWNLOADING","",progress);
    }
    return size;
  }
  String checksum() {
    uint8_t digest[32]; char text[65];
    if (mbedtls_sha256_finish_ret(&hash,digest)!=0) { good=false; return ""; }
    for (unsigned i=0;i<32;++i) snprintf(text+2*i,3,"%02x",digest[i]);
    return String(text);
  }
  int available() override { return 0; }
  int read() override { return -1; }
  int peek() override { return -1; }
  void flush() override {}
};
void pullFirmware(const String &title,const String &version,uint32_t size,const String &expectedHash) {
  maintenance=true; xEventGroupClearBits(otaSignals,OUTPUTS_SAFE);
  bool savedPending=false;
  const char *failure=nullptr;
  // The loop task owns GPIO. Wait until it has physically set BOTH outputs OFF.
  if (!(xEventGroupWaitBits(otaSignals,OUTPUTS_SAFE,pdFALSE,pdTRUE,pdMS_TO_TICKS(1500))&OUTPUTS_SAFE))
    failure="outputs_not_confirmed_off";
  if (!failure) {
    postOta("DOWNLOADING"); reportStatus();
    {
      WiFiClientSecure tls; HTTPClient http; prepareHttp(http,tls);
      String url=coreUrl+"/api/v1/"+encode(coreToken)+"/firmware?title="+encode(title)+"&version="+encode(version);
      if (!http.begin(tls,url)) failure="firmware_https_begin";
      else {
        int code=http.GET();
        if (code!=200) failure=code==401 ? "firmware_http_401" : "firmware_https_or_http_error";
        else if (http.getSize()>=0 && (uint32_t)http.getSize()!=size) failure="firmware_content_length";
        else if (!Update.begin(size,U_FLASH)) failure="update_begin_failed";
        else {
          FirmwareSink sink(size);
          int count=http.writeToStream(&sink); // HTTPClient also decodes chunked bodies.
          String actual=sink.checksum();
          if (count<0 || !sink.good || !sink.guard.complete()) failure="firmware_truncated_or_write_failed";
          else if (!actual.equalsIgnoreCase(expectedHash)) failure="firmware_sha256_mismatch";
        }
        http.end();
      }
    } // Close firmware TLS socket before reporting the next phases.
  }
  if (!failure) {
    postOta("DOWNLOADED","",size); reportStatus();
    postOta("VERIFIED","",size); reportStatus();
    if (!pending(version,expectedHash)) failure="update_marker_nvs_failed";
    else {
      savedPending=true; postOta("UPDATING","",size); reportStatus();
      if (!Update.end()) failure="update_finalize_failed";
      else { vTaskDelay(pdMS_TO_TICKS(500)); ESP.restart(); }
    }
  }
  if (Update.isRunning()) Update.abort();
  if (savedPending) pending();
  postOta("FAILED",failure ? failure : "unexpected_update_return");
  reportStatus();
  maintenance=false; xEventGroupClearBits(otaSignals,OUTPUTS_SAFE);
}
void otaWorker(void*) {
  if (pendingVersion.length()) {
    if (pendingVersion==FW_VERSION) postOta("UPDATED");
    else postOta("FAILED","assigned_version_not_booted");
  }
  while (true) {
    if (wifiReady && otaConfigured()) {
      otaBusy=true;
      // HTTPS validates time; SNTP or the trusted USB gateway supplies the clock.
      uint32_t start=millis();
      while (time(nullptr)<1704067200 && wifiReady && uint32_t(millis()-start)<20000)
        vTaskDelay(pdMS_TO_TICKS(100));
      if (time(nullptr)<1704067200) postOta("FAILED","clock_not_synchronized");
      else {
        if (reportStatus() && pendingVersion==FW_VERSION) {
          pending(); pendingVersion=""; pendingHash="";
        }
        String body;
        int code=coreJson("/attributes?sharedKeys=fw_title,fw_version,fw_size,fw_checksum,fw_checksum_algorithm",nullptr,&body);
        if (code!=200) postOta("FAILED",code==401 ? "attributes_http_401" : "attributes_https_or_http_error");
        else {
          DynamicJsonDocument doc(2048);
          if (deserializeJson(doc,body) || !doc["shared"].is<JsonObject>())
            postOta("FAILED","attributes_invalid_json");
          else {
            JsonObject shared=doc["shared"];
            if (shared.containsKey("fw_title") || shared.containsKey("fw_version")) {
              String title=shared["fw_title"] | "",version=shared["fw_version"] | "";
              String algorithm=shared["fw_checksum_algorithm"] | "",checksum=shared["fw_checksum"] | "";
              checksum.toLowerCase();
              uint32_t size=shared["fw_size"] | 0U;
              if (!shared["fw_size"].is<uint32_t>() ||
                  !ota_policy::package(title.c_str(),FW_TITLE,version.c_str(),size,algorithm.c_str(),checksum.c_str()))
                postOta("FAILED","assigned_package_metadata_invalid");
              else if (title!=FW_TITLE || version!=FW_VERSION) {
                // A mismatched version after a reboot must not cause an endless flash/reboot loop.
                if (version==pendingVersion && checksum==pendingHash)
                  postOta("FAILED","assigned_version_not_booted_reprovision_to_retry");
                else pullFirmware(title,version,size,checksum);
              }
            }
          }
        }
        reportStatus();
      }
      otaBusy=false;
    }
    ulTaskNotifyTake(pdTRUE,pdMS_TO_TICKS(OTA_POLL_MS));
  }
}
void command(const String &line) {
  DynamicJsonDocument in(2048);
  if (deserializeJson(in,line)) return;
  const char *method=in["method"] | "";
  if (!strcmp(method,"heartbeat")) {
    lastHost=millis();
    int64_t stamp=in["unix_time"] | (int64_t)0;
    if (time(nullptr)<1704067200 && stamp>=1704067200 && stamp<4102444800LL) {
      timeval clock={(time_t)stamp,0}; settimeofday(&clock,nullptr);
    }
    return;
  }
  StaticJsonDocument<384> out;
  out["type"]="ack"; out["id"]=in["id"].as<String>();
  bool ok=true; const char *error="";
  if (!strcmp(method,"configureNetwork")) {
    JsonVariant cfg=in["params"];
    String ssid=cfg["ssid"] | "",password=cfg["password"] | "";
    String url=cfg["coreiot_url"] | "",token=cfg["coreiot_token"] | "";
    bool enabled=cfg["ota_enabled"] | false;
    if (maintenance || otaBusy) { ok=false; error="ota_busy_try_again"; }
    else if (ssid.length()<1 || ssid.length()>32 || password.length()>63 || token.length()>256 ||
             url.length()>200 || String(cfg["configuration_id"] | "").length()>32 ||
             !cfg["ota_enabled"].is<bool>() || (enabled && (!ota_policy::origin(url.c_str()) || !token.length()))) {
      ok=false; error="invalid_network_or_coreiot_config";
    } else {
      stopAll(); Preferences prefs;
      if (!prefs.begin("greenhouse",false)) { ok=false; error="nvs_open_failed"; }
      else {
        String json; serializeJson(cfg,json);
        ok=prefs.putString("settings",json)==json.length();
        if (ok) prefs.remove("pending");
        prefs.end(); if (!ok) error="nvs_write_failed";
      }
    }
    out["ok"]=ok; out["error"]=error; emit(out);
    if (ok) { delay(300); ESP.restart(); }
    return;
  } else if (!strcmp(method,"checkOta")) {
    if (!otaTask || !otaConfigured() || !wifiReady) { ok=false; error="coreiot_ota_not_ready"; }
    else if (otaBusy) { ok=false; error="ota_already_checking"; }
    else xTaskNotifyGive(otaTask);
  } else if (!strcmp(method,"setPump") || !strcmp(method,"setFan")) {
    if (!in["params"].is<bool>()) { ok=false; error="boolean_required"; }
    else if (maintenance) { ok=false; error="ota_in_progress"; }
    else if (in["params"].as<bool>() && (!sensorFresh() || uint32_t(millis()-lastHost)>=GATEWAY_TIMEOUT_MS)) {
      ok=false; error="sensor_or_gateway_stale";
    } else setOutput(!strcmp(method,"setPump"),in["params"].as<bool>());
  } else if (!strcmp(method,"allOff")) stopAll();
  else if (strcmp(method,"getState")) { ok=false; error="unknown_method"; }
  out["ok"]=ok; out["error"]=error; out["pump"]=pump; out["fan"]=fan;
  emit(out); stateMessage("command");
}
void setup() {
  digitalWrite(PUMP_PIN,RELAY_ACTIVE_LOW ? HIGH : LOW);
  digitalWrite(FAN_PIN,RELAY_ACTIVE_LOW ? HIGH : LOW);
  pinMode(PUMP_PIN,OUTPUT); pinMode(FAN_PIN,OUTPUT); stopAll();
  Serial.begin(115200); delay(1000); serialLine.reserve(2048);
  Preferences prefs;
  if (prefs.begin("greenhouse",true)) {
    DynamicJsonDocument cfg(1536);
    String saved=prefs.getString("settings","");
    if (saved.length() && !deserializeJson(cfg,saved)) {
      wifiSsid=cfg["ssid"].as<String>(); wifiPassword=cfg["password"].as<String>();
      coreUrl=cfg["coreiot_url"].as<String>(); coreToken=cfg["coreiot_token"].as<String>();
      otaEnabled=cfg["ota_enabled"] | false;
      configurationId=cfg["configuration_id"] | "";
    } else {
      wifiSsid=prefs.getString("ssid",NODE2_WIFI_SSID); // Preserve Wi-Fi from v1 bootstrap.
      wifiPassword=prefs.getString("wifi_pw",NODE2_WIFI_PASSWORD);
    }
    StaticJsonDocument<256> marker;
    if (!deserializeJson(marker,prefs.getString("pending",""))) {
      pendingVersion=marker["version"] | ""; pendingHash=marker["sha256"] | "";
    }
    prefs.end();
  } else { wifiSsid=NODE2_WIFI_SSID; wifiPassword=NODE2_WIFI_PASSWORD; }
  samples=xQueueCreate(16,sizeof(Sample)); otaEvents=xQueueCreate(16,sizeof(OtaEvent));
  otaSignals=xEventGroupCreate();
  if (!samples || !otaEvents || !otaSignals) { Serial.println("{\"type\":\"fatal\",\"error\":\"queue_init\"}"); return; }
  if (esp_base_mac_addr_set(NODE2_MAC)!=ESP_OK) { Serial.println("{\"type\":\"fatal\",\"error\":\"mac_config\"}"); return; }
  WiFi.persistent(false);
  if (!WiFi.mode(WIFI_STA)) { Serial.println("{\"type\":\"fatal\",\"error\":\"wifi_init\"}"); return; }
  uint8_t actualMac[6];
  if (esp_wifi_get_mac(WIFI_IF_STA,actualMac)!=ESP_OK || memcmp(actualMac,NODE2_MAC,6)) {
    Serial.println("{\"type\":\"fatal\",\"error\":\"mac_verify\"}"); return;
  }
  WiFi.setSleep(false); WiFi.setAutoReconnect(false);
  esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
  if (wifiSsid.length()) {
    WiFi.begin(wifiSsid.c_str(),wifiPassword.c_str(),ESPNOW_CHANNEL);
    uint32_t start=millis();
    while (WiFi.status()!=WL_CONNECTED && uint32_t(millis()-start)<12000) delay(100);
    wifiReady=WiFi.status()==WL_CONNECTED && WiFi.channel()==ESPNOW_CHANNEL;
    if (!wifiReady) {
      WiFi.disconnect(false); esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
      Serial.println("{\"type\":\"warning\",\"error\":\"wifi_unavailable_or_wrong_channel_ota_disabled\"}");
    } else configTime(0,0,"pool.ntp.org","time.google.com");
  }
  if (esp_now_init()!=ESP_OK || esp_now_register_recv_cb(onReceive)!=ESP_OK) {
    Serial.println("{\"type\":\"fatal\",\"error\":\"espnow_init\"}"); return;
  }
  radioReady=true;
  if (otaConfigured() && xTaskCreate(otaWorker,"coreiot-pull",12288,nullptr,1,&otaTask)!=pdPASS)
    Serial.println("{\"type\":\"fatal\",\"error\":\"ota_task_init\"}");
  stateMessage("boot");
}
void loop() {
  if (wifiReady && WiFi.status()!=WL_CONNECTED) {
    wifiReady=false; WiFi.disconnect(false); esp_wifi_set_channel(ESPNOW_CHANNEL,WIFI_SECOND_CHAN_NONE);
    stateMessage("wifi_lost_ota_disabled_until_reboot");
  }
  while (Serial.available()) {
    char c=Serial.read();
    if (c=='\n') { if (!serialOverflow) command(serialLine); serialLine=""; serialOverflow=false; }
    else if (c!='\r' && !serialOverflow) {
      if (serialLine.length()<2047) serialLine+=c;
      else { serialLine=""; serialOverflow=true; }
    }
  }
  if (maintenance) { stopAll(); if (otaSignals) xEventGroupSetBits(otaSignals,OUTPUTS_SAFE); }
  Sample sample;
  while (samples && xQueueReceive(samples,&sample,0)==pdTRUE) {
    lastSensor=sample.at; haveSensor=true; ++received;
    StaticJsonDocument<384> doc;
    doc["type"]="telemetry"; doc["temperature"]=sample.data.temp;
    doc["humidity"]=sample.data.hum; doc["soil_moisture"]=sample.data.soil;
    char mac[18]; snprintf(mac,sizeof(mac),"%02X:%02X:%02X:%02X:%02X:%02X",
      sample.mac[0],sample.mac[1],sample.mac[2],sample.mac[3],sample.mac[4],sample.mac[5]);
    doc["sensor_mac"]=mac; doc["seq"]=received; doc["node_uptime_ms"]=sample.at; emit(doc);
  }
  OtaEvent event;
  while (otaEvents && xQueueReceive(otaEvents,&event,0)==pdTRUE) {
    fwState=event.state; fwError=event.error; otaBytes=event.bytes;
    StaticJsonDocument<256> doc; doc["type"]="ota"; doc["state"]=fwState;
    doc["error"]=fwError; doc["downloaded_bytes"]=otaBytes; doc["mode"]="coreiot_http_pull"; emit(doc);
  }
  bool stale=!sensorFresh() || uint32_t(millis()-lastHost)>=GATEWAY_TIMEOUT_MS;
  if ((pump || fan) && (stale || maintenance)) { stopAll(); stateMessage("failsafe_stale_or_ota"); }
  if (pump && uint32_t(millis()-pumpStarted)>=PUMP_MAX_ON_MS) { setOutput(true,false); stateMessage("pump_max_runtime"); }
  if (uint32_t(millis()-lastState)>=1000) { lastState=millis(); stateMessage(); }
  delay(2);
}
