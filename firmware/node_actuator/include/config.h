#pragma once
// Runtime base/STA MAC matched to node 1's existing peer; not a measured lab MAC.
// Applied before Wi-Fi initialization; factory eFuse stays unchanged.
static const unsigned char NODE2_MAC[6] = {0x24,0x6F,0x28,0xAE,0x35,0x12};
#ifndef NODE2_WIFI_CHANNEL
#define NODE2_WIFI_CHANNEL 1
#endif
constexpr unsigned ESPNOW_CHANNEL = NODE2_WIFI_CHANNEL;
// Reference wiring only: confirm these free GPIOs on the lab's ESP32-S3 board.
constexpr int PUMP_PIN = 5;
constexpr int FAN_PIN = 6;
constexpr bool RELAY_ACTIVE_LOW = true;
constexpr unsigned SENSOR_TIMEOUT_MS = 15000;
constexpr unsigned GATEWAY_TIMEOUT_MS = 10000;
constexpr unsigned PUMP_MAX_ON_MS = 30000;
#ifndef NODE2_FW_TITLE
#define NODE2_FW_TITLE "greenhouse-node2"
#endif
constexpr const char *FW_TITLE = NODE2_FW_TITLE;
constexpr unsigned OTA_POLL_MS = 30000;
#if __has_include("secrets.h")
#include "secrets.h"
#else
#define NODE2_WIFI_SSID ""
#define NODE2_WIFI_PASSWORD ""
#endif
