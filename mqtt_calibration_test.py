import threading
import time

from ammonia_monitor import (
    calibrate_clean,
    get_threshold_voltage,
    load_calibration,
    CALIBRATION_TIME,
)

from mqtt_client import LitterMatMQTT, BASE_TOPIC


COMMAND_TOPIC = f"{BASE_TOPIC}/commands/calibration"
STATUS_TOPIC = f"{BASE_TOPIC}/calibration/status"

calibration_lock = threading.Lock()
mqtt = None


def publish_status(status, **details):
    data = {
        "device": "mat001",
        "status": status,
        **details
    }

    mqtt.publish(STATUS_TOPIC, data, qos=1)
    print("Calibration status:", data)


def run_calibration():
    try:
        publish_status(
            "IN_PROGRESS",
            duration_seconds=CALIBRATION_TIME
        )

        # Existing five-minute calibration function
        baseline = calibrate_clean()

        publish_status(
            "COMPLETE",
            baseline_voltage=round(baseline, 3),
            threshold_voltage=round(
                get_threshold_voltage(), 3
            )
        )

    except Exception as error:
        print("Calibration failed:", error)

        publish_status(
            "ERROR",
            message="Calibration failed. Check Raspberry Pi logs."
        )

    finally:
        calibration_lock.release()


def handle_command(topic, payload):
    if topic != COMMAND_TOPIC:
        return

    if not isinstance(payload, dict):
        return

    if payload.get("command") != "litter_cleaned":
        print("Unknown calibration command.")
        return

    if not calibration_lock.acquire(blocking=False):
        publish_status(
            "BUSY",
            message="Calibration already running."
        )
        return

    print("\nLitter cleaned command received!")

    worker = threading.Thread(
        target=run_calibration,
        daemon=True
    )
    worker.start()


def main():
    global mqtt

    load_calibration()

    mqtt = LitterMatMQTT(
        command_handler=handle_command
    )

    mqtt.connect()

    print("Connecting to EMQX Cloud...")

    if not mqtt.connected.wait(timeout=15):
        raise RuntimeError("MQTT connection timed out.")

    print("Ready for calibration commands.")
    print("Command topic:", COMMAND_TOPIC)
    print("Status topic:", STATUS_TOPIC)
    print("Press Ctrl+C to stop.")

    try:
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\nStopping calibration test.")

    finally:
        mqtt.disconnect()


if __name__ == "__main__":
    main()
