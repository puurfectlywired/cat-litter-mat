
import threading
import time
from datetime import datetime

from ammonia_monitor import (
    load_calibration,
    get_status,
    calibrate_clean,
    get_threshold_voltage,
    CALIBRATION_TIME,
)

from led_status import (
    set_normal,
    set_ammonia_alert,
    start_fault,
    led_off,
)

from fan_control import start_fan_control
from mqtt_client import LitterMatMQTT, BASE_TOPIC


# ============================================================
# SETTINGS
# ============================================================

MONITOR_INTERVAL = 5

AMMONIA_TOPIC = f"{BASE_TOPIC}/ammonia/status"
CALIBRATION_TOPIC = f"{BASE_TOPIC}/calibration/status"
CALIBRATION_COMMAND = f"{BASE_TOPIC}/commands/calibration"

# Protect MQ-137 readings and calibration state.
sensor_lock = threading.Lock()

# Prevent overlapping calibration requests.
calibration_active = threading.Event()

# Stop the program cleanly.
stop_event = threading.Event()

mqtt = None


# ============================================================
# MQTT PUBLISHING
# ============================================================

def publish_status(topic, data):
    data["device"] = "mat001"
    data["timestamp"] = (
        datetime.now().astimezone().isoformat()
    )

    if mqtt is not None:
        mqtt.publish(topic, data, qos=1)


# ============================================================
# CALIBRATION
# ============================================================

def run_calibration():
    try:
        publish_status(
            CALIBRATION_TOPIC,
            {
                "status": "IN_PROGRESS",
                "duration_seconds": CALIBRATION_TIME
            }
        )

        # Wait for any current sensor reading to finish.
        # Normal monitoring skips readings during calibration.
        with sensor_lock:
            baseline = calibrate_clean()

        publish_status(
            CALIBRATION_TOPIC,
            {
                "status": "COMPLETE",
                "baseline_voltage": round(baseline, 3),
                "threshold_voltage": round(
                    get_threshold_voltage(), 3
                )
            }
        )

    except Exception as error:
        print("Calibration error:", error)

        start_fault()

        publish_status(
            CALIBRATION_TOPIC,
            {
                "status": "ERROR",
                "message": "Calibration failed. Check Pi logs."
            }
        )

    finally:
        calibration_active.clear()


# ============================================================
# MQTT COMMAND HANDLER
# ============================================================

def handle_command(topic, payload):
    if topic != CALIBRATION_COMMAND:
        return

    if not isinstance(payload, dict):
        return

    if payload.get("command") != "litter_cleaned":
        return

    if calibration_active.is_set():
        publish_status(
            CALIBRATION_TOPIC,
            {
                "status": "BUSY",
                "message": "Calibration already running."
            }
        )
        return

    calibration_active.set()

    print("\nLitter cleaned command received.")

    worker = threading.Thread(
        target=run_calibration,
        daemon=True
    )

    worker.start()


# ============================================================
# AMMONIA MONITORING
# ============================================================

def monitor_ammonia():
    previous_status = None

    while not stop_event.is_set():

        if calibration_active.is_set():
            stop_event.wait(1)
            continue

        try:
            with sensor_lock:
                # Calibration might have started while
                # we were waiting for the lock.
                if calibration_active.is_set():
                    continue

                reading = get_status()

            status = reading["status"]

            # Only change LED when the status changes.
            if status != previous_status:

                if status == "DIRTY":
                    set_ammonia_alert()
                else:
                    set_normal()

                previous_status = status

            publish_status(
                AMMONIA_TOPIC,
                {
                    "voltage": round(reading["voltage"], 3),
                    "average": round(reading["average"], 3),
                    "baseline": round(reading["baseline"], 3),
                    "percent_increase": round(
                        reading["percent_increase"], 2
                    ),
                    "threshold": round(reading["threshold"], 3),
                    "status": status
                }
            )

            print(
                f"MQ-137: {reading['voltage']:.3f} V | "
                f"Status: {status}"
            )

        except Exception as error:
            print("MQ-137 monitoring error:", error)
            start_fault()

        stop_event.wait(MONITOR_INTERVAL)


# ============================================================
# MAIN SYSTEM
# ============================================================

def main():
    global mqtt

    print("========================================")
    print("SMART LITTER MAT")
    print("========================================")

    # Load saved calibration.
    calibrated = load_calibration()

    # Start temperature-controlled fan.
    fan_stop_event, fan_thread = start_fan_control()

    try:
        # Start MQTT communication.
        mqtt = LitterMatMQTT(
            command_handler=handle_command
        )

        mqtt.connect()

        print("Connecting to EMQX Cloud...")

        if mqtt.connected.wait(timeout=15):
            print("MQTT ready.")
        else:
            print("MQTT offline. Local monitoring continues.")

        # Only start ammonia monitoring if calibrated.
        if calibrated:
            monitor_thread = threading.Thread(
                target=monitor_ammonia,
                daemon=True
            )
            monitor_thread.start()
        else:
            print(
                "No MQ-137 calibration found. "
                "Waiting for calibration command."
            )

        print("System running. Press Ctrl+C to stop.")

        while not stop_event.is_set():
            stop_event.wait(1)

    except KeyboardInterrupt:
        print("\nStopping Smart Litter Mat...")

    finally:
        stop_event.set()

        # Avoid closing the sensor or LED while calibration
        # is still using them.
        if calibration_active.is_set():
            print("Waiting for calibration to finish...")
            while calibration_active.is_set():
                time.sleep(0.5)

        fan_stop_event.set()
        fan_thread.join()

        if mqtt is not None:
            mqtt.disconnect()

        led_off()

        print("Smart Litter Mat stopped.")


if __name__ == "__main__":
    main()

