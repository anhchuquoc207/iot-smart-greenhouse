#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>

#define setup setupSensorNode
#include "../../node_sensor/src/main.cpp"
#undef setup

void setup() {
  setupSensorNode();

  // The original peer uses channel 0, so transmissions follow the local channel.
  const esp_err_t result = esp_wifi_set_channel(6, WIFI_SECOND_CHAN_NONE);
  if (result != ESP_OK) {
    Serial.printf("Could not set ESP-NOW to channel 6: %s\n", esp_err_to_name(result));
    return;
  }
  Serial.printf("ESP-NOW channel: %u\n", static_cast<unsigned>(WiFi.channel()));
}
