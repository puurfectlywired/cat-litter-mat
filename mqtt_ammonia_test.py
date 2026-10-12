import time
from datetime import datetime

from ammonia_monitor import read_mq137
from mqtt_client import LitterMatMQTT, BASE_TOPIC

mqtt = LitterMatMQTT()

try:
    mqtt.connect()

    print("Connecting to EMQX Cloud...")

    if not mqtt.connected.wait(timeout=15):
        raise RuntimeError("MQTT connection timed out.")

    print("Publishing real MQ-137 readings...")
    print("Press Ctrl+C to stop.\n")

    while True:
        voltage = read_mq137()

        data = {
            "device": "mat001",
            "voltage": round(voltage, 3),
            "unit": "V",
            "status": "UNCALIBRATED",
            "timestamp": datetime.now().astimezone().isoformat()
        }

        published = mqtt.publish(
            f"{BASE_TOPIC}/ammonia/status",
            data
        )

        print(
            f"MQ-137: {voltage:.3f} V | "
            f"Publish accepted: {published}"
        )

        time.sleep(5)

except KeyboardInterrupt:
    print("\nStopping MQ-137 MQTT test.")

finally:
    mqtt.disconnect()
