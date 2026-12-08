# Setup – Smart Greenhouse × CoreIOT (T12 RuleChain, T13 Alarm, N05 Mobile App, dashboard)

```
Node 1 (DHT20 + soil, firmware/node_sensor) --ESP-NOW--> Node 2 (firmware/node_gateway) --MQTT--> CoreIOT
                                                           ^ fan / pump relays  <--RPC-- RuleChain / Dashboard / Mobile app
```
Data contract: telemetry `temperature` (°C), `humidity` (%), `soil` (%); RPC `setFan`/`setPump` (bool); attributes `fan`, `pump`, `node1Online`.

## 1. CoreIOT device
app.coreiot.io → Entities → Devices → **+** `greenhouse-gateway` → copy the **access token**.

## 2. Flash Node 2 (gateway)
1. `cp firmware/node_gateway/include/config.h.example firmware/node_gateway/include/config.h`; set WiFi, token, and verify `FAN_PIN` / `PUMP_PIN` / `RELAY_ACTIVE_HIGH` for your wiring.
2. `pio run -d firmware/node_gateway -t upload`, open the monitor. Note the printed **MAC** and **WiFi channel**.

## 3. Flash Node 1 (sensor)
In `firmware/node_sensor/src/main.cpp` set `broadcastAddress` = Node 2 MAC and `ESPNOW_CHANNEL` = Node 2 WiFi channel (ESP-NOW only works when both nodes are on the same channel; use a router/hotspot with a fixed channel). Upload. Node 2 monitor should print the JSON it forwards.

## 4. RuleChain (T12) + alarms (T13)
1. Rule chains → **+** → Import → `coreiot/rule_chain_greenhouse.json` → Apply.
2. Make it root, or add a *Rule chain* node in the Root chain for "Post telemetry".
3. Logic: temp > 35 → CRITICAL alarm + `setFan(true)`; temp < 33 → clear + fan off. Soil < 30 → MAJOR alarm + `setPump(true)`; soil > 50 → clear + pump off. Humidity > 85 → MINOR alarm; < 80 → clear. (Gaps between thresholds are hysteresis against flapping; Node 2 also caps pump run time at 60 s.)
4. Notifications: Notification center → Recipients (your user) → Templates (type *Alarm*, Web + Email/Mobile/Telegram) → Rules (trigger *Alarm*, types above, action *Created*).

## 5. Dashboard
Dashboards → Import `coreiot/dashboard_greenhouse.json` → Edit → Entity aliases → `Device` → *Single entity* → `greenhouse-gateway`. If a widget shows "not found", re-add it from the same widget bundle with the same keys.

## 6. Mobile app (N05)
`cd mobile_app && python -m http.server 8080` → open `http://<PC-IP>:8080` on the phone → log in with your CoreIOT account → Add to Home Screen. (Or publish via GitHub Pages for HTTPS.)

## 7. Test without hardware
`pip install paho-mqtt && python coreiot/simulator.py <TOKEN>` (acts as Node 2: heat rises → alarm → fan ON → cools → alarm cleared; soil falls → pump ON → soil rises → cleared).

## 8. Evidence for the report
Rule chain screenshot + node debug events; alarm list and notification; dashboard; app screenshots; demo clip of the sequence above. Cite ThingsBoard/CoreIOT sample widgets as reused (T11) and state AI-assistance use.

## 9. Study guide
Every line of code is explained in [CODE_EXPLAINED.md](CODE_EXPLAINED.md); the code files themselves contain no comments and use Allman style.
