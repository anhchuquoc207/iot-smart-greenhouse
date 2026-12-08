import sys
import json
import time
import random
import paho.mqtt.client as mqtt

state = {"fan": False, "pump": False}

def on_message(client, userdata, message):
    command = json.loads(message.payload)
    request_id = message.topic.split("/")[-1]
    print("RPC", command)
    if command["method"] == "setFan":
        state["fan"] = bool(command["params"])
    if command["method"] == "setPump":
        state["pump"] = bool(command["params"])
    client.publish("v1/devices/me/rpc/response/" + request_id, json.dumps({"ok": True}))
    client.publish("v1/devices/me/attributes", json.dumps(state))

if hasattr(mqtt, "CallbackAPIVersion"):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
else:
    client = mqtt.Client()
client.username_pw_set(sys.argv[1])
client.on_message = on_message
client.connect("mqtt.coreiot.io", 1883, 60)
client.subscribe("v1/devices/me/rpc/request/+")
client.loop_start()
client.publish("v1/devices/me/attributes", json.dumps(state))

temperature, humidity, soil = 30.0, 70.0, 45.0
while True:
    if state["fan"]:
        temperature += random.uniform(-2, 0.5)
    else:
        temperature += random.uniform(-0.8, 1.4)
    temperature = max(22, min(42, temperature))
    if state["pump"]:
        soil += random.uniform(2, 5)
    else:
        soil -= random.uniform(0.5, 2)
    soil = max(5, min(95, soil))
    humidity = max(40, min(95, humidity + random.uniform(-3, 3)))
    payload = {"temperature": round(temperature, 1), "humidity": round(humidity, 1), "soil": int(soil)}
    client.publish("v1/devices/me/telemetry", json.dumps(payload))
    time.sleep(3)
