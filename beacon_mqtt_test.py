"""Standalone MQTTX-driven BLE pairing test for the Smart Litter Mat.

Run from ~/cat-litter-mat with the same MQTT_USERNAME and MQTT_PASSWORD
used by the main system. This script does not launch main.py or use the LED.

MQTTX publishes to:  littermat/mat001/commands/beacon
MQTTX subscribes to: littermat/mat001/beacon/status

Commands:
    {"command": "list"}
    {"command": "reset", "confirm": true}  # backs up before clearing
    {"command": "scan"}
    {"command": "confirm", "cat": "zeusu"}
    {"command": "cancel"}
"""

import asyncio
import json
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt

from mqtt_client import BROKER, PORT, BASE_TOPIC, DEVICE_ID, USERNAME, PASSWORD
from pair_beacon import (
    PAIRING_FILE,
    assign_beacon,
    find_nearby_beacon,
    load_pairings,
    save_pairings,
)

COMMAND_TOPIC = f"{BASE_TOPIC}/commands/beacon"
STATUS_TOPIC = f"{BASE_TOPIC}/beacon/status"

# A found beacon can be confirmed for two minutes.
CANDIDATE_TIMEOUT = 120

# The available cats in this initial app simulation.
CAT_NAMES = {"zeusu", "okja", "kujza"}

scan_active = threading.Event()
scan_cancelled = threading.Event()
state_lock = threading.Lock()
pending_beacon = None
pending_timestamp = 0.0


def publish_status(client, status, **details):
    payload = {
        "device": DEVICE_ID,
        "status": status,
        "timestamp": datetime.now().astimezone().isoformat(),
        **details,
    }
    client.publish(STATUS_TOPIC, json.dumps(payload), qos=1, retain=False)
    print(f"{status}: {details}")


def publish_pairings(client):
    saved = load_pairings()
    entries = [
        {"mac": mac, "cat": cat}
        for mac, cat in sorted(saved.items(), key=lambda item: item[1])
    ]
    publish_status(client, "PAIRINGS", count=len(entries), pairings=entries)


def scan_worker(client):
    global pending_beacon, pending_timestamp

    beacon = None
    error = None
    try:
        # Use the existing scan logic in pair_beacon.py (RDL2640 only).
        beacon = asyncio.run(find_nearby_beacon())
    except Exception as exc:
        error = str(exc)
    finally:
        scan_active.clear()

    # Cancelled scans must not accidentally create pending pairings.
    if scan_cancelled.is_set():
        return

    if error is not None:
        publish_status(client, "ERROR", message=f"BLE scan failed: {error}")
        return

    if beacon is None:
        publish_status(
            client,
            "NOT_FOUND",
            message="No RDL2640 beacon close enough. Move one tag near the mat and scan again.",
        )
        return

    with state_lock:
        pending_beacon = beacon
        pending_timestamp = time.monotonic()

    publish_status(
        client,
        "FOUND",
        mac=beacon["mac"],
        rssi=beacon["rssi"],
        currently_assigned_to=load_pairings().get(beacon["mac"]),
        message="Check the MAC/RSSI, then send a confirm command with the cat name.",
    )


def reset_pairings(client):
    """Back up the old JSON file and begin with no paired tags."""
    global pending_beacon, pending_timestamp

    pairing_path = Path(PAIRING_FILE)
    backup_name = None
    try:
        if pairing_path.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
            backup_path = pairing_path.with_name(
                f"paired_beacons.backup_{stamp}.json"
            )
            shutil.copy2(pairing_path, backup_path)
            backup_name = str(backup_path)

        save_pairings({})
        with state_lock:
            pending_beacon = None
            pending_timestamp = 0.0

        publish_status(
            client,
            "RESET_COMPLETE",
            pairings={},
            backup_file=backup_name,
            message="All assignments cleared. Beacons are ready to pair again.",
        )
    except OSError as exc:
        publish_status(client, "ERROR", message=f"Could not reset pairings: {exc}")


def handle_command(client, payload):
    global pending_beacon, pending_timestamp

    if not isinstance(payload, dict):
        publish_status(client, "ERROR", message="Commands must be JSON objects.")
        return

    command = payload.get("command")

    if command == "list":
        publish_pairings(client)

    elif command == "reset":
        if payload.get("confirm") is not True:
            publish_status(
                client,
                "CONFIRM_REQUIRED",
                message='To clear assignments, send {"command":"reset","confirm":true}.',
            )
        elif scan_active.is_set():
            publish_status(client, "BUSY", message="Let the current scan finish first.")
        else:
            reset_pairings(client)

    elif command == "scan":
        if scan_active.is_set():
            publish_status(client, "BUSY", message="A beacon scan is already running.")
            return

        with state_lock:
            pending_beacon = None
            pending_timestamp = 0.0

        scan_cancelled.clear()
        scan_active.set()
        publish_status(
            client,
            "SCANNING",
            message="Hold ONE RDL2640 beacon close to the mat.",
        )
        threading.Thread(target=scan_worker, args=(client,), daemon=True).start()

    elif command == "confirm":
        if scan_active.is_set():
            publish_status(client, "BUSY", message="Wait for the FOUND scan result.")
            return

        cat = payload.get("cat")
        if not isinstance(cat, str) or cat.strip().lower() not in CAT_NAMES:
            publish_status(
                client,
                "ERROR",
                message="Choose a valid cat: zeusu, okja, or kujza.",
            )
            return
        cat = cat.strip().lower()

        with state_lock:
            beacon = pending_beacon
            age = time.monotonic() - pending_timestamp

        if beacon is None or age > CANDIDATE_TIMEOUT:
            publish_status(
                client,
                "NO_CANDIDATE",
                message="No recent beacon is waiting. Send scan first.",
            )
            return

        # Optional safeguard if the simulated app sends the selected MAC.
        selected_mac = payload.get("mac")
        if selected_mac is not None and (
            not isinstance(selected_mac, str)
            or selected_mac.upper() != beacon["mac"]
        ):
            publish_status(
                client,
                "ERROR",
                message="Selected MAC does not match the last scanned beacon.",
            )
            return

        try:
            result = assign_beacon(cat, beacon["mac"])
        except OSError as exc:
            publish_status(client, "ERROR", message=f"Could not save pairing: {exc}")
            return

        with state_lock:
            pending_beacon = None
            pending_timestamp = 0.0

        publish_status(
            client,
            "PAIRED",
            cat=result["cat"],
            mac=result["mac"],
            previous_cat=result["previous_cat"],
            message=f"Beacon successfully assigned to {cat}.",
        )
        publish_pairings(client)

    elif command == "cancel":
        scan_cancelled.set()
        with state_lock:
            pending_beacon = None
            pending_timestamp = 0.0
        publish_status(
            client,
            "CANCELLED",
            message="Pending pairing cancelled. An active BLE scan may still need to finish.",
        )

    else:
        publish_status(
            client,
            "ERROR",
            message="Unknown command. Use list, reset, scan, confirm or cancel.",
        )


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code.is_failure:
        print(f"MQTT connection failed: {reason_code}")
        return

    client.subscribe(COMMAND_TOPIC, qos=1)
    print("MQTT connected. Beacon test is ready.")
    publish_status(client, "READY", command_topic=COMMAND_TOPIC)


def on_message(client, userdata, msg):
    if msg.topic != COMMAND_TOPIC:
        return

    # Ignore retained commands; do not replay a previous reset/pairing on reconnect.
    if msg.retain:
        print("Ignored retained command.")
        return

    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        publish_status(client, "ERROR", message="Invalid JSON command.")
        return

    print(f"Received: {payload}")
    handle_command(client, payload)


def main():
    if not USERNAME or not PASSWORD:
        raise RuntimeError("Set MQTT_USERNAME and MQTT_PASSWORD first.")

    # Separate ID prevents collisions with the normal main.py MQTT connection.
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"littermat-{DEVICE_ID}-beacon-test",
        protocol=mqtt.MQTTv5,
    )
    client.username_pw_set(USERNAME, PASSWORD)
    client.tls_set()
    client.on_connect = on_connect
    client.on_message = on_message

    print("Standalone BLE + MQTTX pairing test")
    print(f"MQTTX publish topic:   {COMMAND_TOPIC}")
    print(f"MQTTX subscribe topic: {STATUS_TOPIC}")
    print("Press Ctrl+C to stop. main.py is NOT started.")

    client.connect(BROKER, PORT, keepalive=60)
    client.loop_start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping beacon pairing test.")
    finally:
        scan_cancelled.set()
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
