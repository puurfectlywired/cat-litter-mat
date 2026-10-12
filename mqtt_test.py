
import json
import os
import ssl
import time
from datetime import datetime

import paho.mqtt.client as mqtt

# EMQX Cloud connection
BROKER = "s410a220.ala.us-east-1.emqxsl.com"
PORT = 8883
TOPIC = "littermat/mat001/test"

USERNAME = os.environ.get("MQTT_USERNAME")
PASSWORD = os.environ.get("MQTT_PASSWORD")

if not USERNAME or not PASSWORD:
    raise SystemExit("Set MQTT_USERNAME and MQTT_PASSWORD first.")

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("Connected to EMQX Cloud!")

        message = {
            "device": "mat001",
            "status": "Raspberry Pi connected successfully",
            "source": "Raspberry Pi",
            "timestamp": datetime.now().isoformat()
        }

        result = client.publish(
            TOPIC,
            json.dumps(message),
            qos=1,
            retain=False
        )
        print("Publish requested:", TOPIC)
        print("Result code:", result.rc)
    else:
        print("Connection failed:", reason_code)

client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id="littermat-pi-test",
    protocol=mqtt.MQTTv5
)

client.username_pw_set(USERNAME, PASSWORD)
client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
client.tls_insecure_set(False)
client.on_connect = on_connect

print("Connecting to EMQX Cloud...")
client.connect(BROKER, PORT, keepalive=60)
client.loop_start()

time.sleep(5)

client.loop_stop()
client.disconnect()
print("Test complete.")
