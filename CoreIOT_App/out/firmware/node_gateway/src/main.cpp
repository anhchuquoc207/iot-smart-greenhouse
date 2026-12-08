#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include "config.h"

typedef struct struct_message
{
    float temp;
    float hum;
    int soil;
} struct_message;

static struct_message rx;
static volatile bool rxFlag = false;
static volatile uint32_t rxMs = 0;

WiFiClient net;
PubSubClient mqtt(net);

bool fanOn = false;
bool pumpOn = false;
uint32_t pumpStart = 0;
uint32_t pumpBlockedUntil = 0;
uint32_t lastPub = 0;
uint32_t lastAttr = 0;
uint32_t lastMqttTry = 0;

#if ESP_ARDUINO_VERSION_MAJOR >= 3
void onRecv(const esp_now_recv_info_t *, const uint8_t *data, int len)
#else
void onRecv(const uint8_t *, const uint8_t *data, int len)
#endif
{
    if (len == (int)sizeof(rx))
    {
        memcpy((void *)&rx, data, sizeof(rx));
        rxMs = millis();
        rxFlag = true;
    }
}

void writeRelay(uint8_t pin, bool on)
{
    digitalWrite(pin, (on == (bool)RELAY_ACTIVE_HIGH) ? HIGH : LOW);
}

void applyOutputs()
{
    writeRelay(FAN_PIN, fanOn);
    writeRelay(PUMP_PIN, pumpOn);
}

void publishAttrs()
{
    char payload[96];
    bool online = rxMs && (millis() - rxMs < 30000);
    snprintf(payload, sizeof(payload), "{\"fan\":%s,\"pump\":%s,\"node1Online\":%s}", fanOn ? "true" : "false", pumpOn ? "true" : "false", online ? "true" : "false");
    mqtt.publish("v1/devices/me/attributes", payload);
}

void setPump(bool on)
{
    if (on)
    {
        if (pumpOn || millis() < pumpBlockedUntil)
        {
            return;
        }
        pumpOn = true;
        pumpStart = millis();
    }
    else
    {
        pumpOn = false;
    }
}

void onMqtt(char *topic, byte *payload, unsigned int len)
{
    JsonDocument doc;
    if (deserializeJson(doc, payload, len))
    {
        return;
    }
    const char *method = doc["method"] | "";
    bool value = doc["params"].as<bool>();
    String topicStr(topic);
    String requestId = topicStr.substring(topicStr.lastIndexOf('/') + 1);

    if (!strcmp(method, "setFan"))
    {
        fanOn = value;
    }
    else if (!strcmp(method, "setPump"))
    {
        setPump(value);
    }
    Serial.printf("RPC %s -> %d\n", method, value);
    applyOutputs();

    String responseTopic = "v1/devices/me/rpc/response/" + requestId;
    if (!strcmp(method, "getFan"))
    {
        mqtt.publish(responseTopic.c_str(), fanOn ? "true" : "false");
    }
    else if (!strcmp(method, "getPump"))
    {
        mqtt.publish(responseTopic.c_str(), pumpOn ? "true" : "false");
    }
    else
    {
        mqtt.publish(responseTopic.c_str(), "{\"ok\":true}");
    }
    publishAttrs();
}

void connectWifi()
{
    WiFi.mode(WIFI_STA);
    WiFi.setAutoReconnect(true);
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    Serial.print("WiFi");
    while (WiFi.status() != WL_CONNECTED)
    {
        delay(500);
        Serial.print(".");
    }
    Serial.printf("\nIP %s | MAC %s | WiFi channel %d\n", WiFi.localIP().toString().c_str(), WiFi.macAddress().c_str(), WiFi.channel());
}

void setup()
{
    Serial.begin(115200);
    delay(1000);
    pinMode(FAN_PIN, OUTPUT);
    pinMode(PUMP_PIN, OUTPUT);
    applyOutputs();

    connectWifi();
    if (esp_now_init() != ESP_OK)
    {
        Serial.println("ESP-NOW init failed");
    }
    else
    {
        esp_now_register_recv_cb(onRecv);
    }

    mqtt.setServer(MQTT_HOST, MQTT_PORT);
    mqtt.setBufferSize(512);
    mqtt.setCallback(onMqtt);
}

void loop()
{
    if (WiFi.status() != WL_CONNECTED)
    {
        delay(500);
        return;
    }

    if (!mqtt.connected() && millis() - lastMqttTry > 5000)
    {
        lastMqttTry = millis();
        Serial.print("MQTT... ");
        if (mqtt.connect("greenhouse-gateway", DEVICE_TOKEN, NULL))
        {
            mqtt.subscribe("v1/devices/me/rpc/request/+");
            Serial.println("connected");
            publishAttrs();
        }
        else
        {
            Serial.printf("failed rc=%d\n", mqtt.state());
        }
    }
    mqtt.loop();

    if (pumpOn && millis() - pumpStart > PUMP_MAX_MS)
    {
        pumpOn = false;
        pumpBlockedUntil = millis() + PUMP_COOLDOWN_MS;
        applyOutputs();
        if (mqtt.connected())
        {
            publishAttrs();
        }
        Serial.println("Pump safety timeout");
    }

    if (rxFlag && mqtt.connected() && millis() - lastPub >= 2000)
    {
        struct_message data;
        memcpy(&data, (const void *)&rx, sizeof(data));
        rxFlag = false;
        lastPub = millis();
        if (!isnan(data.temp) && !isnan(data.hum))
        {
            char payload[96];
            snprintf(payload, sizeof(payload), "{\"temperature\":%.1f,\"humidity\":%.1f,\"soil\":%d}", data.temp, data.hum, data.soil);
            mqtt.publish("v1/devices/me/telemetry", payload);
            Serial.println(payload);
        }
    }

    if (mqtt.connected() && millis() - lastAttr > 10000)
    {
        lastAttr = millis();
        publishAttrs();
    }
}
