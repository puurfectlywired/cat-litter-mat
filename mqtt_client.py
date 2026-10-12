import json
import os
import ssl
import threading

import paho.mqtt.client as mqtt


# ============================================================
# EMQX CLOUD SETTINGS
# ============================================================

BROKER = "s410a220.ala.us-east-1.emqxsl.com"
PORT = 8883

DEVICE_ID = "mat001"
BASE_TOPIC = f"littermat/{DEVICE_ID}"

USERNAME = os.environ.get("MQTT_USERNAME")
PASSWORD = os.environ.get("MQTT_PASSWORD")


# ============================================================
# MQTT CLIENT
# ============================================================

class LitterMatMQTT:

    def __init__(self, command_handler=None):

        if not USERNAME or not PASSWORD:
            raise RuntimeError(
                "MQTT_USERNAME and MQTT_PASSWORD must be set."
            )

        self.command_handler = command_handler
        self.connected = threading.Event()

        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"littermat-{DEVICE_ID}-pi",
            protocol=mqtt.MQTTv5
        )

        self.client.username_pw_set(USERNAME, PASSWORD)
        self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        self.client.tls_insecure_set(False)

        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message = self._on_message

    def _on_connect(self, client, userdata, flags,
                    reason_code, properties):

        if reason_code == 0:
            self.connected.set()
            print("MQTT connected to EMQX Cloud.")

            client.subscribe(
                f"{BASE_TOPIC}/commands/#",
                qos=1
            )

        else:
            print("MQTT connection failed:", reason_code)

    def _on_disconnect(self, client, userdata,
                       disconnect_flags, reason_code, properties):

        self.connected.clear()
        print("MQTT disconnected:", reason_code)

    def _on_message(self, client, userdata, msg):

        try:
            payload = json.loads(
                msg.payload.decode("utf-8")
            )

            print(
                f"MQTT received: {msg.topic} -> {payload}"
            )

            if self.command_handler:
                self.command_handler(msg.topic, payload)

        except (ValueError, UnicodeDecodeError) as error:
            print("Invalid MQTT message:", error)

    def connect(self):

        self.client.connect_async(BROKER, PORT, keepalive=60)
        self.client.loop_start()

    def publish(self, topic, data, qos=1, retain=False):

        if not self.connected.is_set():
            print("MQTT offline. Message not published.")
            return False

        result = self.client.publish(
            topic,
            json.dumps(data),
            qos=qos,
            retain=retain
        )

        return result.rc == mqtt.MQTT_ERR_SUCCESS

    def disconnect(self):

        self.client.disconnect()
        self.client.loop_stop()
