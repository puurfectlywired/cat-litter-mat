
"""Standalone Firebase -> Raspberry Pi BLE pairing test for Puurfectly Wired.

Run from ~/cat-litter-mat:
    python3 tests/firebase_beacon_test.py

Firestore document: device_commands/mat001
A new command must have a NEW request_id and status='pending'.
Supported commands: scan, confirm, unpair, cancel, list.

This prototype intentionally does not run main.py or use MQTT.
"""

import asyncio
import queue
import sys
import threading
import time
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore

# Import the existing modules without moving them into tests/.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from pair_beacon import (  # noqa: E402
    assign_beacon,
    find_nearby_beacon,
    load_pairings,
    save_pairings,
)

KEY_PATH = Path.home() / ".config/littermat/firebase-service-account.json"
COMMAND_COLLECTION = "device_commands"
DEVICE_ID = "mat001"

PAIRING_SCAN_TIMEOUT = 30
PAIRING_RSSI_THRESHOLD = -60
CANDIDATE_TIMEOUT = 300

CAT_NAMES = {"zeusu", "okja", "kujza"}

pending_commands = queue.Queue()
received_ids = set()
scan_active = threading.Event()
scan_cancelled = threading.Event()
state_lock = threading.Lock()
pending_beacon = None
pending_time = 0.0


def initialize_firestore():
    if not KEY_PATH.is_file():
        raise FileNotFoundError(
            f"Firebase credential missing: {KEY_PATH}"
        )

    if not firebase_admin._apps:
        firebase_admin.initialize_app(
            credentials.Certificate(str(KEY_PATH))
        )

    return firestore.client()


def save_if_current(ref, request_id, **fields):
    """Don't overwrite newer Firebase commands with older results."""

    transaction = ref._client.transaction()

    @firestore.transactional
    def update_in_transaction(txn):
        snap = ref.get(transaction=txn)

        if (
            not snap.exists
            or snap.to_dict().get("request_id") != request_id
        ):
            return False

        txn.update(
            ref,
            {
                **fields,
                "updated_at": firestore.SERVER_TIMESTAMP,
            },
        )

        return True

    return update_in_transaction(transaction)


def clear_candidate():
    global pending_beacon, pending_time

    with state_lock:
        pending_beacon = None
        pending_time = 0.0


def scan_worker(ref, request_id):
    global pending_beacon, pending_time

    try:
        beacon = asyncio.run(
            find_nearby_beacon(
                timeout=PAIRING_SCAN_TIMEOUT,
                threshold=PAIRING_RSSI_THRESHOLD,
            )
        )

        if scan_cancelled.is_set():
            return

        if beacon is None:
            save_if_current(
                ref,
                request_id,
                status="not_found",
                response=(
                    "No RDL2640 beacon detected. "
                    "Bring one tag close and try again."
                ),
            )

            print("No beacon found.", flush=True)
            return

        with state_lock:
            if scan_cancelled.is_set():
                return

            pending_beacon = beacon
            pending_time = time.monotonic()

        saved = save_if_current(
            ref,
            request_id,
            status="found",
            mac=beacon["mac"],
            rssi=beacon["rssi"],
            currently_assigned_to=load_pairings().get(
                beacon["mac"]
            ),
            response=(
                "Beacon found. Confirm its MAC "
                "and select the cat."
            ),
        )

        if not saved:
            clear_candidate()

        else:
            print(
                f'FOUND: {beacon["mac"]} '
                f'at {beacon["rssi"]} dBm',
                flush=True,
            )

    except Exception as exc:
        print(f"Scan error: {exc}", flush=True)

        if not scan_cancelled.is_set():
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=str(exc),
            )

    finally:
        scan_active.clear()


def handle_command(ref, data):
    request_id = data["request_id"]
    command = data.get("command")

    print(
        f"Command received: {command} [{request_id}]",
        flush=True,
    )

    # ==========================================
    # SCAN
    # ==========================================

    if command == "scan":

        if scan_active.is_set():
            save_if_current(
                ref,
                request_id,
                status="failed",
                response="A BLE scan is already running.",
            )
            return

        clear_candidate()
        scan_cancelled.clear()
        scan_active.set()

        if not save_if_current(
            ref,
            request_id,
            status="scanning",
            response="Scanning for nearby RDL2640 tags...",
        ):
            scan_active.clear()
            return

        threading.Thread(
            target=scan_worker,
            args=(ref, request_id),
            daemon=True,
        ).start()

    # ==========================================
    # CONFIRM PAIRING
    # ==========================================

    elif command == "confirm":

        if scan_active.is_set():
            save_if_current(
                ref,
                request_id,
                status="failed",
                response="Wait until the scan finishes.",
            )
            return

        cat = data.get("cat")
        mac = data.get("mac")

        if (
            not isinstance(cat, str)
            or cat.strip().lower() not in CAT_NAMES
        ):
            save_if_current(
                ref,
                request_id,
                status="failed",
                response="Select zeusu, okja, or kujza.",
            )
            return

        if not isinstance(mac, str):
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "Include the MAC returned by "
                    "the previous scan."
                ),
            )
            return

        with state_lock:
            candidate = (
                pending_beacon.copy()
                if pending_beacon
                else None
            )

            age = time.monotonic() - pending_time

        if candidate is None or age > CANDIDATE_TIMEOUT:
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "No recent beacon candidate. Scan again."
                ),
            )
            return

        if mac.upper() != candidate["mac"]:
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "MAC does not match the detected beacon."
                ),
            )
            return

        try:
            result = assign_beacon(
                cat.strip().lower(),
                candidate["mac"],
            )

        except OSError as exc:
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=str(exc),
            )
            return

        clear_candidate()

        save_if_current(
            ref,
            request_id,
            status="paired",
            cat=result["cat"],
            mac=result["mac"],
            previous_cat=result["previous_cat"],
            cat_id=data.get("cat_id"),
            response=(
                "Beacon assignment saved "
                "on the Raspberry Pi."
            ),
        )

        print(
            f'PAIRED: {result["cat"]} -> {result["mac"]}',
            flush=True,
        )

    # ==========================================
    # UNPAIR BEACON - NEW
    # ==========================================

    elif command == "unpair":

        # No Bluetooth scan required.
        if scan_active.is_set():
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "Wait until the current BLE scan finishes."
                ),
            )
            return

        cat = data.get("cat")

        if (
            not isinstance(cat, str)
            or cat.strip().lower() not in CAT_NAMES
        ):
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "Select zeusu, okja, or kujza to unpair."
                ),
            )
            return

        cat = cat.strip().lower()

        # Load saved assignments.
        pairings = load_pairings()

        # Find all MAC addresses assigned to this cat.
        assigned_macs = [
            mac
            for mac, assigned_cat in pairings.items()
            if (
                isinstance(assigned_cat, str)
                and assigned_cat.lower() == cat
            )
        ]

        if not assigned_macs:
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    f"No beacon currently assigned to {cat}."
                ),
            )
            return

        # Remove only this cat's assignments.
        # Don't rely on the old MAC field in Firestore.
        try:
            remaining = {
                mac: assigned_cat
                for mac, assigned_cat in pairings.items()
                if mac not in assigned_macs
            }

            save_pairings(remaining)

        except OSError as exc:
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=str(exc),
            )
            return

        clear_candidate()

        # Send result back to Firebase.
        save_if_current(
            ref,
            request_id,
            status="unpaired",
            cat=cat,
            cat_id=data.get("cat_id"),
            mac=None,
            rssi=None,
            currently_assigned_to=None,
            unpaired_macs=assigned_macs,
            response=(
                f"Beacon unpaired from {cat} "
                "on the Raspberry Pi."
            ),
        )

        print(
            f'UNPAIRED: {cat} -> {", ".join(assigned_macs)}',
            flush=True,
        )

    # ==========================================
    # CANCEL PAIRING
    # ==========================================

    elif command == "cancel":

        scan_cancelled.set()
        clear_candidate()

        save_if_current(
            ref,
            request_id,
            status="cancelled",
            response=(
                "Pairing cancelled. Active scan "
                "may finish in the background."
            ),
        )

        print("Pairing cancelled.", flush=True)

    # ==========================================
    # LIST SAVED ASSIGNMENTS
    # ==========================================

    elif command == "list":

        pairings = [
            {"mac": mac, "cat": cat}
            for mac, cat in sorted(
                load_pairings().items(),
                key=lambda item: item[1],
            )
        ]

        save_if_current(
            ref,
            request_id,
            status="completed",
            pairings=pairings,
            response=(
                "Current Raspberry Pi beacon assignments."
            ),
        )

        print(f"Pairings: {pairings}", flush=True)

    # ==========================================
    # UNKNOWN COMMAND
    # ==========================================

    else:

        save_if_current(
            ref,
            request_id,
            status="failed",
            response=(
                "Unknown command: use scan, confirm, "
                "unpair, cancel or list."
            ),
        )


def main():

    # Ensure paired_beacons.json uses the project root.
    import os
    os.chdir(PROJECT_ROOT)

    db = initialize_firestore()

    ref = (
        db.collection(COMMAND_COLLECTION)
        .document(DEVICE_ID)
    )

    def on_snapshot(snapshots, changes, read_time):

        for snapshot in snapshots:

            if not snapshot.exists:
                continue

            data = snapshot.to_dict() or {}

            if data.get("status") != "pending":
                continue

            request_id = data.get("request_id")

            if (
                not isinstance(request_id, str)
                or not request_id.strip()
            ):
                print(
                    "Ignored command without a request_id.",
                    flush=True,
                )
                continue

            if request_id in received_ids:
                continue

            received_ids.add(request_id)
            pending_commands.put(data)

    print(
        "SMART LITTER MAT - FIREBASE BEACON TEST",
        flush=True,
    )

    print(
        f"Listening to {COMMAND_COLLECTION}/{DEVICE_ID}",
        flush=True,
    )

    print(
        "Commands: scan, confirm, unpair, cancel, list",
        flush=True,
    )

    print(
        "Press Ctrl+C to stop. main.py is not running.",
        flush=True,
    )

    watcher = ref.on_snapshot(on_snapshot)

    try:
        while True:

            try:
                command_data = pending_commands.get(
                    timeout=0.5
                )

            except queue.Empty:
                continue

            handle_command(ref, command_data)

    except KeyboardInterrupt:

        print(
            "\nStopping Firebase beacon test.",
            flush=True,
        )

    finally:
        scan_cancelled.set()
        watcher.unsubscribe()


if __name__ == "__main__":
    main()

