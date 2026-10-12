import os
import ssl
import paho.mqtt.client as mqtt

BROKER = "s410a220.ala.us-east-1.emqxsl.com"
PORT = 8883
TOPIC = "littermat/mat001/commands/test"

USERNAME = os.environ.get("MQTT_USERNAME")
PASSWORD = os.environ.get("MQTT_PASSWORD")

if not USERNAME or not PASSWORD:
    raise SystemExit("MQTT credentials are not set.")

def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("Connected to EMQX Cloud!")
        client.subscribe(TOPIC, qos=1)
        print("Subscribing to:", TOPIC)
    else:
        print("Connection failed:", reason_code)

def on_subscribe(client, userdata, mid, reason_code_list, properties):
    print("Subscription confirmed. Waiting for MQTTX messages...")

def on_message(client, userdata, msg):
    print("\nMessage received!")
    print("Topic:", msg.topic)
    print("Message:", msg.payload.decode("utf-8", errors="replace"))

client = mqtt.Client(
    callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
    client_id="littermat-pi-receiver",
    protocol=mqtt.MQTTv5
)

client.username_pw_set(USERNAME, PASSWORD)
client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
client.tls_insecure_set(False)

client.on_connect = on_connect
client.on_subscribe = on_subscribe
client.on_message = on_message

print("Connecting to EMQX Cloud...")
client.connect(BROKER, PORT, keepalive=60)

try:
    client.loop_forever()
except KeyboardInterrupt:
    print("\nStopping MQTT receiver...")
finally:
    client.disconnect()
