# Code Explained - Smart Greenhouse (CoreIOT part)

Study guide for junior students. The real code files in the repository contain **no comments**; every line is explained here instead. Each comment sits directly above the line it explains and says **why** the line exists.

How to read it:
- Code follows **Allman style**: every opening brace `{` and closing brace `}` is on its own line. A lone brace is explained by the comment of the `if`, `function`, `struct` or loop that opens it.
- Python files use normal Python layout because Python has no braces (indentation is the block structure).
- JSON files (rule chain, dashboard, manifest) cannot hold comments, so they are explained in tables in the last sections.

Data flow:

```
Node 1 (sensors) --ESP-NOW--> Node 2 gateway --MQTT--> CoreIOT --> RuleChain / Dashboard / Mobile app
                                  ^                                      |
                                  +-------- RPC setFan / setPump --------+
```
Shared names that must stay identical everywhere: telemetry `temperature`, `humidity`, `soil`; RPC `setFan`, `setPump`; attributes `fan`, `pump`, `node1Online`.

## `firmware/node_gateway/src/main.cpp`

Node 2 gateway firmware. Receives Node 1 packets over ESP-NOW, forwards them to CoreIOT over MQTT, and executes fan/pump commands coming back from the RuleChain, dashboard and mobile app.

```cpp
// Arduino core: gives us Serial, pinMode, digitalWrite, millis and delay.
#include <Arduino.h>
// WiFi driver: the gateway must join the router to reach the internet.
#include <WiFi.h>
// ESP-NOW driver: receives the packets sent by Node 1 without a router.
#include <esp_now.h>
// MQTT client library: CoreIOT talks to devices over MQTT.
#include <PubSubClient.h>
// JSON library: RPC requests from CoreIOT arrive as JSON text.
#include <ArduinoJson.h>
// Private settings (WiFi password, device token, pins) kept out of Git.
#include "config.h"

// Packet layout shared with Node 1; both sides must declare the same fields in the same order.
typedef struct struct_message
{
    // Air temperature in degrees Celsius.
    float temp;
    // Air humidity in percent.
    float hum;
    // Soil moisture in percent.
    int soil;
} struct_message;

// Holds the most recent packet received from Node 1.
static struct_message rx;
// Set to true by the receive callback so loop() knows fresh data exists; volatile because two tasks touch it.
static volatile bool rxFlag = false;
// Time of the last packet, used to decide whether Node 1 is still online.
static volatile uint32_t rxMs = 0;

// Raw TCP connection to the broker.
WiFiClient net;
// MQTT client that runs on top of that TCP connection.
PubSubClient mqtt(net);

// Current fan state; starts OFF so power-up never runs the fan by surprise.
bool fanOn = false;
// Current pump state; starts OFF for the same safety reason.
bool pumpOn = false;
// When the pump last switched on, to enforce the maximum run time.
uint32_t pumpStart = 0;
// Until this time the pump refuses to restart (cooldown after a timeout).
uint32_t pumpBlockedUntil = 0;
// Time of the last telemetry publish, to limit the publishing rate.
uint32_t lastPub = 0;
// Time of the last attribute publish, for the periodic heartbeat.
uint32_t lastAttr = 0;
// Time of the last MQTT connection attempt, to avoid hammering the broker.
uint32_t lastMqttTry = 0;

// Arduino core 3.x changed the receive-callback signature, so we pick the right one at compile time.
#if ESP_ARDUINO_VERSION_MAJOR >= 3
// New signature: first argument is an info struct (unused, so unnamed).
void onRecv(const esp_now_recv_info_t *, const uint8_t *data, int len)
#else
// Old signature: first argument is the sender MAC (unused, so unnamed).
void onRecv(const uint8_t *, const uint8_t *data, int len)
#endif
{
    // Accept only packets whose size matches our struct, ignoring stray or corrupted frames.
    if (len == (int)sizeof(rx))
    {
        // Copy the bytes into our struct; the cast removes volatile only for the copy.
        memcpy((void *)&rx, data, sizeof(rx));
        // Remember when the packet arrived.
        rxMs = millis();
        // Tell loop() that new data is waiting.
        rxFlag = true;
    }
}

// Drives one relay pin, hiding whether the relay board is active-high or active-low.
void writeRelay(uint8_t pin, bool on)
{
    // If "on" matches the board's active level we output HIGH, otherwise LOW.
    digitalWrite(pin, (on == (bool)RELAY_ACTIVE_HIGH) ? HIGH : LOW);
}

// Pushes the logical fan/pump state to the real pins.
void applyOutputs()
{
    // Update the fan relay.
    writeRelay(FAN_PIN, fanOn);
    // Update the pump relay.
    writeRelay(PUMP_PIN, pumpOn);
}

// Reports actuator state and sensor-node health to CoreIOT as attributes (dashboard switches read these).
void publishAttrs()
{
    // Small buffer is enough for the short JSON below.
    char payload[96];
    // Node 1 counts as online if we heard from it in the last 30 seconds.
    bool online = rxMs && (millis() - rxMs < 30000);
    // Build the JSON text safely without overflowing the buffer.
    snprintf(payload, sizeof(payload), "{\"fan\":%s,\"pump\":%s,\"node1Online\":%s}", fanOn ? "true" : "false", pumpOn ? "true" : "false", online ? "true" : "false");
    // CoreIOT's topic for device attributes.
    mqtt.publish("v1/devices/me/attributes", payload);
}

// Turns the pump on or off while enforcing the safety rules.
void setPump(bool on)
{
    // A request to turn on needs extra checks.
    if (on)
    {
        // Ignore it if already running (keeps the start time) or if we are in the cooldown period.
        if (pumpOn || millis() < pumpBlockedUntil)
        {
            return;
        }
        // Allowed: mark the pump as running.
        pumpOn = true;
        // Record the start time for the timeout check in loop().
        pumpStart = millis();
    }
    // A request to turn off is always honored.
    else
    {
        pumpOn = false;
    }
}

// Called by the MQTT library for every RPC command CoreIOT sends to this device.
void onMqtt(char *topic, byte *payload, unsigned int len)
{
    // Container for the parsed JSON (ArduinoJson v7 sizes it automatically).
    JsonDocument doc;
    // Parse the payload; on malformed JSON we silently ignore the message.
    if (deserializeJson(doc, payload, len))
    {
        return;
    }
    // RPC name such as "setFan"; the "| \"\"" gives an empty string if the field is missing.
    const char *method = doc["method"] | "";
    // RPC argument; the dashboard switch and rule chain send true or false.
    bool value = doc["params"].as<bool>();
    // Wrap the topic in a String to use its search helpers.
    String topicStr(topic);
    // The request id is the last topic segment; the response must reuse it so CoreIOT can match it.
    String requestId = topicStr.substring(topicStr.lastIndexOf('/') + 1);

    // Fan command: no safety logic needed, apply directly.
    if (!strcmp(method, "setFan"))
    {
        fanOn = value;
    }
    // Pump command: goes through setPump so the timeout rules apply.
    else if (!strcmp(method, "setPump"))
    {
        setPump(value);
    }
    // Print for debugging over the serial monitor.
    Serial.printf("RPC %s -> %d\n", method, value);
    // Make the relays match the new state.
    applyOutputs();

    // Topic on which CoreIOT expects the answer to this request.
    String responseTopic = "v1/devices/me/rpc/response/" + requestId;
    // Read-back requests return the current fan state.
    if (!strcmp(method, "getFan"))
    {
        mqtt.publish(responseTopic.c_str(), fanOn ? "true" : "false");
    }
    // Read-back requests return the current pump state.
    else if (!strcmp(method, "getPump"))
    {
        mqtt.publish(responseTopic.c_str(), pumpOn ? "true" : "false");
    }
    // Any set command is acknowledged with a simple JSON object.
    else
    {
        mqtt.publish(responseTopic.c_str(), "{\"ok\":true}");
    }
    // Tell the dashboard the new real state immediately.
    publishAttrs();
}

// Joins the router and prints the values Node 1 needs.
void connectWifi()
{
    // Station mode: we are a client of the router.
    WiFi.mode(WIFI_STA);
    // Reconnect automatically after a drop.
    WiFi.setAutoReconnect(true);
    // Start connecting with the credentials from config.h.
    WiFi.begin(WIFI_SSID, WIFI_PASS);
    // Progress indicator label.
    Serial.print("WiFi");
    // Block here until connected; nothing useful can run without WiFi.
    while (WiFi.status() != WL_CONNECTED)
    {
        // Poll twice per second.
        delay(500);
        // One dot per attempt.
        Serial.print(".");
    }
    // Print IP, MAC and channel; the MAC and channel must be copied into Node 1's code.
    Serial.printf("\nIP %s | MAC %s | WiFi channel %d\n", WiFi.localIP().toString().c_str(), WiFi.macAddress().c_str(), WiFi.channel());
}

// Runs once at power-up.
void setup()
{
    // Open the serial monitor at the project's standard speed.
    Serial.begin(115200);
    // Give the USB serial port time to appear so early messages are not lost.
    delay(1000);
    // Fan pin drives a relay, so it is an output.
    pinMode(FAN_PIN, OUTPUT);
    // Pump pin drives a relay, so it is an output.
    pinMode(PUMP_PIN, OUTPUT);
    // Force both relays to the OFF state immediately.
    applyOutputs();

    // WiFi first: ESP-NOW then automatically uses the router's channel.
    connectWifi();
    // Start ESP-NOW; report a problem if it fails.
    if (esp_now_init() != ESP_OK)
    {
        Serial.println("ESP-NOW init failed");
    }
    // Otherwise register our callback to receive Node 1's packets.
    else
    {
        esp_now_register_recv_cb(onRecv);
    }

    // Tell the MQTT client where the broker is.
    mqtt.setServer(MQTT_HOST, MQTT_PORT);
    // Enlarge the buffer; the default 256 bytes can reject longer messages.
    mqtt.setBufferSize(512);
    // Register the handler for incoming RPC commands.
    mqtt.setCallback(onMqtt);
}

// Runs forever after setup().
void loop()
{
    // Without WiFi we cannot do anything else, so wait and retry.
    if (WiFi.status() != WL_CONNECTED)
    {
        delay(500);
        return;
    }

    // Reconnect to MQTT at most once every 5 seconds when disconnected.
    if (!mqtt.connected() && millis() - lastMqttTry > 5000)
    {
        // Remember this attempt time.
        lastMqttTry = millis();
        // Progress message.
        Serial.print("MQTT... ");
        // CoreIOT authenticates with the device token as the username and no password.
        if (mqtt.connect("greenhouse-gateway", DEVICE_TOKEN, NULL))
        {
            // Listen for every RPC request id using the + wildcard.
            mqtt.subscribe("v1/devices/me/rpc/request/+");
            // Success message.
            Serial.println("connected");
            // Announce the current state right after connecting.
            publishAttrs();
        }
        // On failure print the reason code to help debugging.
        else
        {
            Serial.printf("failed rc=%d\n", mqtt.state());
        }
    }
    // Service the MQTT connection: keep-alive and incoming messages.
    mqtt.loop();

    // Safety timeout: stop a pump that has run too long (for example when the soil sensor is broken).
    if (pumpOn && millis() - pumpStart > PUMP_MAX_MS)
    {
        // Switch the pump off.
        pumpOn = false;
        // Forbid restarting until the cooldown ends.
        pumpBlockedUntil = millis() + PUMP_COOLDOWN_MS;
        // Apply to the relay.
        applyOutputs();
        // Update the dashboard if we are connected.
        if (mqtt.connected())
        {
            publishAttrs();
        }
        // Log the event.
        Serial.println("Pump safety timeout");
    }

    // Forward data only when new, the broker is reachable and at least 2 s passed since the last publish.
    if (rxFlag && mqtt.connected() && millis() - lastPub >= 2000)
    {
        // Local copy so the callback cannot change the data while we use it.
        struct_message data;
        // Copy the shared packet.
        memcpy(&data, (const void *)&rx, sizeof(data));
        // Mark the data as consumed.
        rxFlag = false;
        // Record the publish time.
        lastPub = millis();
        // Skip invalid readings (NaN) so bad values never reach the dashboard.
        if (!isnan(data.temp) && !isnan(data.hum))
        {
            // Buffer for the JSON text.
            char payload[96];
            // Key names here must match the rule chain, dashboard and mobile app.
            snprintf(payload, sizeof(payload), "{\"temperature\":%.1f,\"humidity\":%.1f,\"soil\":%d}", data.temp, data.hum, data.soil);
            // CoreIOT's topic for telemetry.
            mqtt.publish("v1/devices/me/telemetry", payload);
            // Echo to the serial monitor for debugging.
            Serial.println(payload);
        }
    }

    // Heartbeat: refresh attributes every 10 s so node1Online stays accurate.
    if (mqtt.connected() && millis() - lastAttr > 10000)
    {
        // Record the time.
        lastAttr = millis();
        // Publish.
        publishAttrs();
    }
}

```

## `firmware/node_gateway/include/config.h.example`

Private settings. Copy to `config.h` (git-ignored) and fill in your own values.

```cpp
// Prevents the file from being included twice in one build.
#pragma once
// Name of your WiFi network (2.4 GHz; ESP32 does not support 5 GHz).
#define WIFI_SSID "your-wifi"
// Password of that network.
#define WIFI_PASS "your-password"
// CoreIOT MQTT broker address.
#define MQTT_HOST "mqtt.coreiot.io"
// Standard unencrypted MQTT port.
#define MQTT_PORT 1883
// Device access token copied from the CoreIOT device page; it identifies and authenticates the gateway.
#define DEVICE_TOKEN "COREIOT_DEVICE_ACCESS_TOKEN"
// GPIO driving the fan relay; verify against your wiring.
#define FAN_PIN 6
// GPIO driving the pump relay; verify against your wiring.
#define PUMP_PIN 7
// 1 if the relay turns on with a HIGH signal, 0 if it turns on with LOW.
#define RELAY_ACTIVE_HIGH 1
// Longest continuous pump run in milliseconds (60 s).
#define PUMP_MAX_MS 60000UL
// Rest time after a timeout before the pump may restart (30 s).
#define PUMP_COOLDOWN_MS 30000UL

```

## `coreiot/simulator.py`

Pretends to be Node 2 so you can test the CoreIOT side with no hardware.

```python
# sys reads the token from the command line.
import sys
# json converts Python dictionaries to the JSON text CoreIOT expects.
import json
# time provides sleep for the publish interval.
import time
# random produces believable sensor noise.
import random
# paho is the MQTT client library.
import paho.mqtt.client as mqtt

# Simulated actuator state, mirroring the real gateway.
state = {"fan": False, "pump": False}


# Handles RPC commands, exactly like onMqtt() in the gateway firmware.
def on_message(client, userdata, message):
    # Decode the JSON command.
    command = json.loads(message.payload)
    # Request id is the last topic segment; the reply must reuse it.
    request_id = message.topic.split("/")[-1]
    # Show the command in the terminal.
    print("RPC", command)
    # Update the fan when asked.
    if command["method"] == "setFan":
        state["fan"] = bool(command["params"])
    # Update the pump when asked.
    if command["method"] == "setPump":
        state["pump"] = bool(command["params"])
    # Acknowledge the command.
    client.publish("v1/devices/me/rpc/response/" + request_id, json.dumps({"ok": True}))
    # Report the new state so dashboard switches follow.
    client.publish("v1/devices/me/attributes", json.dumps(state))


# Newer paho versions (2.x) require a callback API version argument; older ones do not.
if hasattr(mqtt, "CallbackAPIVersion"):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
else:
    client = mqtt.Client()
# The device token is the MQTT username.
client.username_pw_set(sys.argv[1])
# Register the command handler.
client.on_message = on_message
# Connect to the CoreIOT broker.
client.connect("mqtt.coreiot.io", 1883, 60)
# Listen to every RPC request.
client.subscribe("v1/devices/me/rpc/request/+")
# Run the network loop in a background thread so the main loop can keep publishing.
client.loop_start()
# Announce the initial actuator state.
client.publish("v1/devices/me/attributes", json.dumps(state))

# Starting values for the simulated greenhouse.
temperature, humidity, soil = 30.0, 70.0, 45.0
# Publish forever.
while True:
    # With the fan on the air cools, otherwise it tends to warm up.
    if state["fan"]:
        temperature += random.uniform(-2, 0.5)
    else:
        temperature += random.uniform(-0.8, 1.4)
    # Keep values inside realistic limits.
    temperature = max(22, min(42, temperature))
    # With the pump on the soil gets wetter, otherwise it dries slowly.
    if state["pump"]:
        soil += random.uniform(2, 5)
    else:
        soil -= random.uniform(0.5, 2)
    # Clamp soil moisture to 5-95 %.
    soil = max(5, min(95, soil))
    # Humidity wanders randomly within 40-95 %.
    humidity = max(40, min(95, humidity + random.uniform(-3, 3)))
    # Same key names as the real gateway.
    payload = {"temperature": round(temperature, 1), "humidity": round(humidity, 1), "soil": int(soil)}
    # Send the telemetry.
    client.publish("v1/devices/me/telemetry", json.dumps(payload))
    # Same 3-second rhythm as Node 1.
    time.sleep(3)

```

## `mobile_app/index.html`

Structure (screens and elements) of the mobile web app.

```html
<!-- Tells the browser this is a modern HTML5 page. -->
<!DOCTYPE html>
<!-- lang helps screen readers and translators. -->
<html lang="en">
<head>
    <!-- UTF-8 so emoji and symbols display correctly. -->
    <meta charset="utf-8">
    <!-- Makes the page fit phone screens; viewport-fit lets it reach the screen edges. -->
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
    <!-- Links the manifest that makes the page installable as an app. -->
    <link rel="manifest" href="manifest.json">
    <!-- Colors the phone's status bar to match the app. -->
    <meta name="theme-color" content="#0f172a">
    <!-- Icon used for the browser tab and the home screen. -->
    <link rel="icon" href="icon.svg">
    <!-- External stylesheet keeps the HTML short. -->
    <link rel="stylesheet" href="style.css">
    <!-- Title shown in the browser tab and app switcher. -->
    <title>Smart Greenhouse</title>
</head>
<body>
    <!-- Top bar with app name and logout button. -->
    <header>
        <h1>Greenhouse</h1>
        <!-- Calls logout() from app.js when tapped. -->
        <button class="small" onclick="logout()">Logout</button>
    </header>
    <main>
        <!-- Login card; visible until the user signs in. -->
        <section id="login" class="card">
            <h3>Sign in to CoreIOT</h3>
            <!-- Server address, pre-filled with the CoreIOT cloud. -->
            <input id="host" value="https://app.coreiot.io" placeholder="Server">
            <!-- autocomplete hints let password managers fill the form. -->
            <input id="user" placeholder="Email" autocomplete="username">
            <input id="pass" type="password" placeholder="Password" autocomplete="current-password">
            <button onclick="login()">Login</button>
            <!-- Empty area where login errors are shown. -->
            <div id="error"></div>
        </section>

        <!-- Main screen; hidden until login succeeds. -->
        <section id="app" class="hidden">
            <!-- Drop-down to choose which device to monitor. -->
            <select id="device" onchange="selectDevice()"></select>
            <!-- Card with live sensor values. -->
            <div class="card">
                <!-- Green dot and text show whether data is arriving. -->
                <div><span id="dot" class="dot"></span><span id="status">connecting...</span></div>
                <div class="grid">
                    <div class="metric"><b id="temp">--</b><span>Temp C</span></div>
                    <div class="metric"><b id="hum">--</b><span>Air humidity %</span></div>
                    <div class="metric"><b id="soil">--</b><span>Soil moisture %</span></div>
                </div>
            </div>
            <!-- Card with the two actuator switches. -->
            <div class="card">
                <h3>Control</h3>
                <div class="switch"><span>Fan</span><button id="fan" class="off" onclick="toggleRelay('Fan')">OFF</button></div>
                <div class="switch"><span>Pump</span><button id="pump" class="off" onclick="toggleRelay('Pump')">OFF</button></div>
            </div>
            <!-- Card with the 30-minute trend chart. -->
            <div class="card">
                <h3>Last 30 min</h3>
                <canvas id="chart"></canvas>
                <div class="legend"><span class="t">Temp</span> <span class="h">Humidity</span> <span class="s">Soil</span></div>
            </div>
            <!-- Card listing recent alarms. -->
            <div class="card">
                <h3>Alarms</h3>
                <div id="alarms"></div>
            </div>
        </section>
    </main>
    <!-- Script loaded last so all elements above already exist. -->
    <script src="app.js"></script>
</body>
</html>

```

## `mobile_app/style.css`

Appearance of the mobile web app.

```css
/* border-box makes width include padding, so layouts do not overflow. */
*
{
    box-sizing: border-box;
}

/* Dark theme base; the padding keeps content clear of phone notches. */
body
{
    margin: 0;
    font-family: system-ui, sans-serif;
    background: #0f172a;
    color: #e2e8f0;
    padding: env(safe-area-inset-top) 0 env(safe-area-inset-bottom);
}

/* Sticky top bar that stays visible while scrolling. */
header
{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 14px 16px;
    background: #1e293b;
    position: sticky;
    top: 0;
}

/* Smaller title text for the app name. */
h1
{
    font-size: 18px;
    margin: 0;
}

/* Centers content and limits width on large screens. */
main
{
    padding: 12px;
    max-width: 560px;
    margin: auto;
}

/* Rounded panel used for every section. */
.card
{
    background: #1e293b;
    border-radius: 16px;
    padding: 14px;
    margin-bottom: 12px;
}

/* Three equal columns for the three sensor values. */
.grid
{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 10px;
    margin-top: 12px;
}

/* Centers each sensor value and its label. */
.metric
{
    text-align: center;
}

/* Big number. */
.metric b
{
    display: block;
    font-size: 26px;
}

/* Small caption under the number. */
.metric span
{
    font-size: 12px;
    color: #94a3b8;
}

/* Shared look of form fields and buttons, large enough for touch. */
input,
select,
button
{
    width: 100%;
    padding: 12px;
    border-radius: 10px;
    border: 0;
    margin: 6px 0;
    font-size: 15px;
}

/* Dark fields with a visible border. */
input,
select
{
    background: #0f172a;
    color: #e2e8f0;
    border: 1px solid #334155;
}

/* Accent-colored primary button. */
button
{
    background: #38bdf8;
    color: #0f172a;
    font-weight: 600;
}

/* Compact button used for Logout and Acknowledge. */
button.small
{
    width: auto;
    padding: 6px 12px;
    margin: 0;
}

/* Row with a label on the left and a toggle button on the right. */
.switch
{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 10px 0;
}

/* Fixed width so ON and OFF buttons do not change size. */
.switch button
{
    width: 90px;
}

/* Green when the actuator is running. */
.on
{
    background: #4ade80;
}

/* Grey when the actuator is stopped. */
.off
{
    background: #475569;
    color: #e2e8f0;
}

/* Chart fills the card width. */
canvas
{
    width: 100%;
    height: 120px;
}

/* Colored labels that match the chart lines. */
.legend
{
    font-size: 12px;
}

.legend .t
{
    color: #f87171;
}

.legend .h
{
    color: #38bdf8;
}

.legend .s
{
    color: #a1887f;
}

/* One alarm entry; the left border color shows severity. */
.alarm
{
    border-left: 4px solid #64748b;
    padding: 8px 10px;
    margin: 8px 0;
    background: #0f172a;
    border-radius: 8px;
    font-size: 14px;
}

.CRITICAL
{
    border-color: #ef4444;
}

.MAJOR
{
    border-color: #f97316;
}

.MINOR
{
    border-color: #eab308;
}

/* Small status circle, grey by default. */
.dot
{
    display: inline-block;
    width: 9px;
    height: 9px;
    border-radius: 50%;
    background: #64748b;
    margin-right: 6px;
}

/* Turns the circle green when data is fresh. */
.dot.live
{
    background: #4ade80;
}

/* Error text color. */
#error
{
    color: #f87171;
    font-size: 13px;
}

/* Utility class to hide an element. */
.hidden
{
    display: none;
}

```

## `mobile_app/app.js`

Behavior of the mobile web app: login, REST calls to CoreIOT, live values, control, chart and alarms.

```javascript
// Shortcut to find an HTML element by its id.
const $ = (id) =>
{
    return document.getElementById(id);
};

// Login data (server, tokens, chosen device) restored from the previous visit.
let session = JSON.parse(localStorage.getItem('greenhouse_session') || '{}');
// Handle of the repeating refresh timer so we can stop it.
let pollTimer = null;
// Latest known state of the two actuators.
const relayState = { Fan: false, Pump: false };

// Writes the session to browser storage so the user stays logged in.
function saveSession()
{
    localStorage.setItem('greenhouse_session', JSON.stringify(session));
}

// Escapes text before putting it into HTML, preventing injected markup.
function escapeHtml(text)
{
    return String(text).replace(/[&<>"']/g, (c) =>
    {
        return '&#' + c.charCodeAt(0) + ';';
    });
}

// Gets a new access token using the refresh token.
async function refreshToken()
{
    // Ask the CoreIOT auth endpoint for new tokens.
    const response = await fetch(session.host + '/api/auth/token',
    {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refreshToken: session.refresh })
    });
    // If the refresh token is also rejected, the user must log in again.
    if (!response.ok)
    {
        return false;
    }
    // Store the new tokens.
    const data = await response.json();
    session.token = data.token;
    session.refresh = data.refreshToken;
    saveSession();
    return true;
}

// Single helper for every CoreIOT REST call; adds the token and renews it when expired.
async function api(path, options = {}, canRetry = true)
{
    // All CoreIOT requests exchange JSON.
    const headers = { 'Content-Type': 'application/json' };
    // Logged-in requests must carry the JWT in this header.
    if (session.token)
    {
        headers['X-Authorization'] = 'Bearer ' + session.token;
    }
    // Send the request to the chosen server.
    const response = await fetch(session.host + path, { ...options, headers: headers });
    // 401 means the token expired: renew it once and repeat the request.
    if (response.status === 401 && canRetry && session.refresh)
    {
        if (await refreshToken())
        {
            return api(path, options, false);
        }
        logout();
        throw new Error('Session expired');
    }
    // Any other failure becomes an error the caller can show.
    if (!response.ok)
    {
        throw new Error('HTTP ' + response.status);
    }
    // Some endpoints return an empty body, so read text first.
    const text = await response.text();
    return text ? JSON.parse(text) : {};
}

// Signs the user in with email and password.
async function login()
{
    try
    {
        // Remove a trailing slash so URLs join correctly.
        session.host = $('host').value.replace(/\/$/, '');
        // canRetry is false: a 401 here means wrong password, not an expired token.
        const data = await api('/api/auth/login',
        {
            method: 'POST',
            body: JSON.stringify({ username: $('user').value, password: $('pass').value })
        }, false);
        session.token = data.token;
        session.refresh = data.refreshToken;
        saveSession();
        await start();
    }
    catch (error)
    {
        $('error').textContent = 'Login failed: ' + error.message;
    }
}

// Clears everything and returns to the login screen.
function logout()
{
    clearInterval(pollTimer);
    session = {};
    localStorage.removeItem('greenhouse_session');
    $('app').classList.add('hidden');
    $('login').classList.remove('hidden');
}

// Shows the main screen and loads the device list.
async function start()
{
    $('login').classList.add('hidden');
    $('app').classList.remove('hidden');
    // Lists the devices this user is allowed to see.
    const devices = await api('/api/user/devices?pageSize=50&page=0');
    $('device').innerHTML = devices.data.map((d) =>
    {
        return '<option value="' + d.id.id + '">' + escapeHtml(d.name) + '</option>';
    }).join('');
    // Re-select the device used last time, if any.
    if (session.device)
    {
        $('device').value = session.device;
    }
    selectDevice();
}

// Starts monitoring the device chosen in the drop-down.
function selectDevice()
{
    session.device = $('device').value;
    saveSession();
    clearInterval(pollTimer);
    refresh();
    // Poll every 3 seconds, matching Node 1's send rate.
    pollTimer = setInterval(refresh, 3000);
}

// Returns the newest reading of a key, or null when none exists.
function firstValue(data, key)
{
    return data[key] && data[key][0] ? data[key][0] : null;
}

// Formats a reading with one decimal, or "--" when missing.
function show(entry)
{
    return entry ? Number(entry.value).toFixed(1) : '--';
}

// Reloads readings, relay states, chart and alarms.
async function refresh()
{
    try
    {
        const id = session.device;
        const now = Date.now();
        // Latest value of each sensor.
        const latest = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/timeseries?keys=temperature,humidity,soil');
        const temp = firstValue(latest, 'temperature');
        $('temp').textContent = show(temp);
        $('hum').textContent = show(firstValue(latest, 'humidity'));
        $('soil').textContent = show(firstValue(latest, 'soil'));
        // Data newer than 30 s counts as live.
        const live = temp && (now - temp.ts < 30000);
        $('dot').className = live ? 'dot live' : 'dot';
        $('status').textContent = live ? 'Live' : 'No recent data';

        // Actuator states reported by the gateway as attributes.
        const attributes = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/attributes?keys=fan,pump');
        attributes.forEach((a) =>
        {
            const name = a.key === 'fan' ? 'Fan' : 'Pump';
            relayState[name] = (a.value === true || a.value === 'true');
        });
        paintRelays();

        // Last 30 minutes of data for the chart; agg=NONE returns raw points.
        const history = await api('/api/plugins/telemetry/DEVICE/' + id + '/values/timeseries?keys=temperature,humidity,soil&startTs=' + (now - 1800000) + '&endTs=' + now + '&limit=300&agg=NONE');
        drawChart(history);

        // Newest 8 alarms of this device.
        const alarms = await api('/api/alarm/DEVICE/' + id + '?pageSize=8&page=0&sortProperty=createdTime&sortOrder=DESC');
        renderAlarms(alarms.data);
    }
    catch (error)
    {
        $('status').textContent = 'Error: ' + error.message;
    }
}

// Updates the ON/OFF buttons to match relayState.
function paintRelays()
{
    ['Fan', 'Pump'].forEach((name) =>
    {
        const button = $(name.toLowerCase());
        button.textContent = relayState[name] ? 'ON' : 'OFF';
        button.className = relayState[name] ? 'on' : 'off';
    });
}

// Sends a one-way RPC command (setFan or setPump) to the device.
async function toggleRelay(name)
{
    const newValue = !relayState[name];
    try
    {
        await api('/api/rpc/oneway/' + session.device,
        {
            method: 'POST',
            body: JSON.stringify({ method: 'set' + name, params: newValue })
        });
        relayState[name] = newValue;
        paintRelays();
    }
    catch (error)
    {
        alert('Command failed: ' + error.message);
    }
}

// Builds the alarm list.
function renderAlarms(list)
{
    if (list.length === 0)
    {
        $('alarms').innerHTML = '<small>No alarms</small>';
        return;
    }
    $('alarms').innerHTML = list.map((a) =>
    {
        // Only unacknowledged alarms get an Acknowledge button.
        const button = a.status.endsWith('UNACK') ? ' <button class="small" onclick="acknowledge(\'' + a.id.id + '\')">Ack</button>' : '';
        return '<div class="alarm ' + escapeHtml(a.severity) + '"><b>' + escapeHtml(a.type) + '</b> - ' + escapeHtml(a.severity) + '<br><small>' + new Date(a.createdTime).toLocaleString() + ' - ' + escapeHtml(a.status) + '</small>' + button + '</div>';
    }).join('');
}

// Marks an alarm as seen.
async function acknowledge(alarmId)
{
    await api('/api/alarm/' + alarmId + '/ack', { method: 'POST' });
    refresh();
}

// Draws temperature, humidity and soil as three lines; each is scaled to its own min and max so trends are visible.
function drawChart(history)
{
    const canvas = $('chart');
    const ctx = canvas.getContext('2d');
    // Double resolution keeps lines sharp on phone screens.
    canvas.width = canvas.clientWidth * 2;
    canvas.height = 240;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const series = [['temperature', '#f87171'], ['humidity', '#38bdf8'], ['soil', '#a1887f']];
    series.forEach(([key, color]) =>
    {
        // CoreIOT returns newest first, so reverse to draw left to right.
        const points = (history[key] || []).slice().reverse();
        if (points.length < 2)
        {
            return;
        }
        const values = points.map((p) => Number(p.value));
        const min = Math.min(...values);
        const range = (Math.max(...values) - min) || 1;
        const t0 = points[0].ts;
        const span = (points[points.length - 1].ts - t0) || 1;
        ctx.strokeStyle = color;
        ctx.lineWidth = 3;
        ctx.beginPath();
        points.forEach((p, i) =>
        {
            const x = (p.ts - t0) / span * canvas.width;
            const y = canvas.height - 10 - (p.value - min) / range * (canvas.height - 20);
            if (i === 0)
            {
                ctx.moveTo(x, y);
            }
            else
            {
                ctx.lineTo(x, y);
            }
        });
        ctx.stroke();
    });
}

// Registers the service worker so the app can be installed and its files cached.
if ('serviceWorker' in navigator)
{
    navigator.serviceWorker.register('sw.js');
}

// If a saved session exists, skip the login screen.
if (session.token)
{
    $('host').value = session.host;
    start().catch(logout);
}

```

## `mobile_app/sw.js`

Service worker: makes the app installable and cached for offline start-up.

```javascript
// Name of the cache; change it to force clients to download new files.
const CACHE = 'greenhouse-v1';

// On install, store the app's own files for offline use.
self.addEventListener('install', (event) =>
{
    event.waitUntil(caches.open(CACHE).then((cache) =>
    {
        return cache.addAll(['./', './index.html', './style.css', './app.js', './manifest.json', './icon.svg']);
    }));
});

// Intercepts every request made by the page.
self.addEventListener('fetch', (event) =>
{
    // API calls must always go to the network so data is never stale.
    if (event.request.url.includes('/api/'))
    {
        return;
    }
    // Try the network first; if offline, fall back to the cached copy.
    event.respondWith(fetch(event.request).catch(() =>
    {
        return caches.match(event.request);
    }));
});

```

## `firmware/node_sensor/src/main.cpp` - the four lines added to Node 1

```cpp
// Needed for esp_wifi_set_channel().
#include <esp_wifi.h>
// ESP-NOW only delivers when sender and receiver use the same radio channel; this value must equal the channel Node 2 prints at boot.
#define ESPNOW_CHANNEL 1
// (inside setup, right after WiFi.mode) Force the radio onto that channel, because Node 1 never joins a router and would stay on channel 1.
esp_wifi_set_channel(ESPNOW_CHANNEL, WIFI_SECOND_CHAN_NONE);
// (peerInfo) Tell ESP-NOW to send on that channel instead of 0 ("current").
peerInfo.channel = ESPNOW_CHANNEL;
```
The rest of that file is the original author's code and keeps its own comments.

## `coreiot/rule_chain_greenhouse.json` - why each node exists

A rule chain is a flow chart that runs for every message from the device. The first node sorts messages by type; only **Post telemetry** messages (sensor data) continue.

| Node | Why it is there |
|---|---|
| Message Type Switch | Routes telemetry to the three checks below; ignores connect/attribute events. |
| Temp > 35C (filter) | TBEL script `msg.temperature > 35`; True = too hot. |
| Alarm High Temperature | Creates or updates a CRITICAL alarm (T13); `details` stores the reading for later review. |
| Build Fan ON + RPC Fan ON | Transform node rewrites the message to `{method:'setFan', params:true}`; the RPC node delivers it to the device (T12 automation). |
| Temp < 33C (filter, False branch) | Hysteresis: the fan stays on between 33 and 35 so it does not flicker around the threshold. |
| Clear High Temperature | Closes the alarm once the air has cooled. Its `Cleared` output triggers the next node only if an alarm really existed. |
| Build Fan OFF + RPC Fan OFF | Stops the fan after the alarm clears. |
| Soil < 30% / Alarm Low Soil Moisture / Build Pump ON + RPC | Same pattern: dry soil raises a MAJOR alarm and starts the pump. |
| Soil > 50% / Clear Low Soil Moisture / Build Pump OFF + RPC | Wide gap (30 to 50) prevents rapid pump cycling; the gateway adds a 60 s run limit as a second protection. |
| Humidity > 85% / Alarm High Humidity | MINOR alarm for mold risk; no actuator is attached. |
| Humidity < 80% / Clear High Humidity | Clears the humidity alarm with hysteresis. |

Connection types: `Post telemetry`, `True`/`False` (filter result), `Created`/`Updated` (alarm result), `Cleared` (alarm cleared), `Success` (transform to RPC).

## `coreiot/dashboard_greenhouse.json` - why each part exists

| Part | Why it is there |
|---|---|
| `entityAliases` -> `Device` | One shared pointer to the device; every widget uses it, so you change the device in one place. |
| Value cards `w1`-`w3` | Show the latest `temperature`, `humidity`, `soil`. |
| Switch widgets `w4`, `w5` | `setValueMethod` sends `setFan` / `setPump`; `retrieveValueMethod: attribute` with `valueAttribute` reads `fan` / `pump` so the switch shows the real relay state. |
| Chart `w6` | Time-series of the three sensors (10-minute window). |
| Alarm table `w7` | Lists alarm time, type, severity and status (T13 evidence). |
| `layouts.main.widgets` | Position and size (row, col, sizeX, sizeY) on a 24-column grid. |

## `mobile_app/manifest.json`

| Field | Why |
|---|---|
| `name`, `short_name` | Full name and the short label under the home-screen icon. |
| `start_url` | Page opened when the installed app is launched. |
| `display: standalone` | Hides browser bars so it looks like a native app. |
| `background_color`, `theme_color` | Splash and status-bar colors matching the dark theme. |
| `icons` | SVG icon shown on the home screen. |
