# IoT Smart Greenhouse
ESP32-S3 (YoloUNO) + CoreIOT course project.

| Part | Path |
|---|---|
| Node 1 – DHT20 + soil sensor, ESP-NOW sender | `firmware/node_sensor` |
| Node 2 – ESP-NOW receiver, MQTT gateway, fan/pump actuators | `firmware/node_gateway` |
| CoreIOT RuleChain (T12), alarms (T13), dashboard, simulator | `coreiot/` |
| Custom mobile app PWA (N05) | `mobile_app/` |

Setup and testing: [docs/SETUP.md](docs/SETUP.md). Line-by-line code explanation: [docs/CODE_EXPLAINED.md](docs/CODE_EXPLAINED.md).
