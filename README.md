# Smart Greenhouse Management and Irrigation System — Member 1 (Sensor Node)

This `README.md` covers **Member 1's module** (`firmware/node_sensor/`) in the **Smart Greenhouse Management and Irrigation System** project:
- **T01:** Environmental sensing over I2C (`DHT20` air temperature and relative humidity)
- **T06:** Peer-to-peer wireless telemetry transmission via **ESP-NOW**
- Analog soil moisture measurement (`Capacitive Soil Moisture Sensor v1.2`)

> **Note on other modules:** Documentation for the Actuator/Gateway module (Member 2) is located in [`README_MEMBER2.md`](./README_MEMBER2.md) and [`docs/member2/`](./docs/member2/), while CoreIOT Dashboard, RuleChain, Alerts, and Mobile App documentation (Member 3) are maintained on Member 3's branch.

---

## 1. Directory Structure (Member 1 Scope)

```text
iot-smart-greenhouse-main/
├── firmware/
│   └── node_sensor/              # Sensor Node firmware (Member 1: T01, T06)
│       ├── .vscode/              # VS Code / PlatformIO workspace settings
│       ├── src/
│       │   └── main.cpp          # DHT20 I2C reading, ADC soil moisture & ESP-NOW TX
│       ├── platformio.ini        # PlatformIO configuration ([env:yolo_uno])
│       └── .gitignore
└── README.md                     # Member 1 setup, build, flash & run guide
```

---

## 2. Hardware & Pinout (`firmware/node_sensor`)

| Component / Interface | Pin / Port on YoloUNO (ESP32-S3) | Description |
| :--- | :--- | :--- |
| **DHT20 Sensor (I2C)** | `I2C1` (`SDA` = `GPIO 11`, `SCL` = `GPIO 12`) | Air temperature (`°C`) and relative humidity (`%`) (**T01**) |
| **Capacitive Soil Moisture Sensor v1.2** | `A1` (`GPIO 2`, ADC input) | Analog soil moisture measurement (`0–100%`) |
| **Power & Ground** | `3.3V` and `GND` | Shared regulated power and common ground |
| **USB Interface** | USB Type-C (`ARDUINO_USB_CDC_ON_BOOT=1`) | Firmware flashing and Serial Monitor (`115200` baud) |

---

## 3. Environment Requirements

- **PlatformIO** (VS Code PlatformIO IDE extension or PlatformIO Core CLI)
- **Platform & Framework:** `espressif32` with `arduino` framework
- **Target Environment (`firmware/node_sensor/platformio.ini`):**
  - Environment: `[env:yolo_uno]`
  - Board: `esp32-s3-devkitc-1`
  - Build flag: `-DARDUINO_USB_CDC_ON_BOOT=1`
  - Serial baud rate: `115200`
- **Library Dependency:** `robtillaart/DHT20 @ ^0.3.1` (automatically installed by PlatformIO during build)

---

## 4. Installation and Configuration

1. **Clone the repository and switch to Member 1's branch:**

```bash
git clone <your-github-repo-url>
cd iot-smart-greenhouse-main
```

2. **Set the receiver (Node 2) MAC address:**
   - Open `firmware/node_sensor/src/main.cpp`.
   - Replace `broadcastAddress[]` with the actual 6-byte Wi-Fi Station MAC address of the receiving Actuator/Gateway board (`firmware/node_actuator`):

```cpp
uint8_t broadcastAddress[] = {0xXX, 0xXX, 0xXX, 0xXX, 0xXX, 0xXX};
```

3. **Verify ADC calibration (optional):**
   - In `firmware/node_sensor/src/main.cpp`, raw soil moisture ADC readings are mapped via `map(rawSoil, 3500, 1500, 0, 100)` and clamped to `[0, 100]`. Adjust `3500` (dry) and `1500` (wet) if needed for your specific sensor unit.

---

## 5. Build, Flash and Run

### 5.1. Build and Flash Firmware
From the repository root directory, navigate to `firmware/node_sensor/` and run:

```bash
cd firmware/node_sensor

# Build firmware
pio run -e yolo_uno

# Flash firmware to YoloUNO (ESP32-S3)
pio run -e yolo_uno -t upload

# Open Serial Monitor at 115200 baud
pio device monitor -e yolo_uno
```

### 5.2. Power-On Order
1. **Power on Node 2 (`firmware/node_actuator`) first** so the receiving ESP-NOW interface and Wi-Fi channel are active.
2. **Connect and power on Node 1 (`firmware/node_sensor`)** via USB Type-C after checking the `I2C1` (`DHT20`) and `A1` (`GPIO 2`) connections.
3. **Start the Gateway / Cloud pipeline** (see [`README_MEMBER2.md`](./README_MEMBER2.md)) if running full end-to-end tests.

### 5.3. Verification Checklist
1. **I2C Sensor Initialization (T01):** Confirm in the Serial Monitor (`115200` baud) that `DHT20` initializes cleanly (`Đã khởi tạo cảm biến DHT20 thành công!`).
2. **Telemetry Sampling:** Verify that every ~3 seconds, the Serial Monitor prints updated air temperature (`°C`), air humidity (`%`), and soil moisture (`%` alongside raw ADC values from `GPIO 2`).
3. **ESP-NOW Packet Transmission (T06):**
   - When Node 2 is powered on and `broadcastAddress[]` matches its MAC address, `Trạng thái gửi ESP-NOW` reports **success** (`Thành công`).
   - During standalone testing without Node 2 powered on, `Trạng thái gửi ESP-NOW` reports `Thất bại (Chưa kết nối Node 2)`.
