import time
from mqtt_client import LitterMatMQTT, BASE_TOPIC


def handle_command(topic, payload):
    print("\nCommand received from MQTTX!")
    print("Topic:", topic)
    print("Payload:", payload)


mqtt = LitterMatMQTT(command_handler=handle_command)

try:
    mqtt.connect()

    print("Waiting for EMQX connection...")

    if not mqtt.connected.wait(timeout=15):
        raise RuntimeError("Could not connect to EMQX Cloud.")

    # Publish a simulated ammonia reading
    mqtt.publish(
        f"{BASE_TOPIC}/ammonia/status",
        {
            "device": "mat001",
            "voltage": 1.05,
            "status": "TEST",
            "source": "mqtt_integration_test"
        }
    )

    print("Test ammonia message requested.")
    print("Waiting for commands from MQTTX...")
    print("Press Ctrl+C to stop.")

    while True:
        time.sleep(1)

except KeyboardInterrupt:
    print("\nStopping MQTT integration test.")

finally:
    mqtt.disconnect()
