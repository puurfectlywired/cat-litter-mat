"""App-driven BLE pairing, called by FirestoreLink."""
import asyncio
import threading
import time

from firebase_admin import firestore

from led_status import start_bluetooth_pairing, set_bluetooth_connected, end_bluetooth_pairing

from pair_beacon import (  # noqa: E402
    assign_beacon,
    find_nearby_beacon,
    load_pairings,
    save_pairings,
)

PAIRING_SCAN_TIMEOUT = 30
PAIRING_RSSI_THRESHOLD = -60
CANDIDATE_TIMEOUT = 300


scan_active = threading.Event()
scan_cancelled = threading.Event()
state_lock = threading.Lock()
pending_beacon = None
pending_time = 0.0
scan_thread = None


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
                    "No supported beacon detected. "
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
        with state_lock:
            has_candidate = pending_beacon is not None
        if not has_candidate:
            end_bluetooth_pairing()
        scan_active.clear()


def handle_command(ref, data):
    global scan_thread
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
            response="Scanning for nearby supported tags...",
        ):
            scan_active.clear()
            return

        start_bluetooth_pairing()
        scan_thread = threading.Thread(
            target=scan_worker,
            args=(ref, request_id),
            daemon=True,
        )
        scan_thread.start()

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
            or not cat.strip()
        ):
            save_if_current(
                ref,
                request_id,
                status="failed",
                response="Select a cat profile.",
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

        saved = save_if_current(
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

        if saved:
            set_bluetooth_connected()
        else:
            end_bluetooth_pairing()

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
            or not cat.strip()
        ):
            save_if_current(
                ref,
                request_id,
                status="failed",
                response=(
                    "Select a cat profile to unpair."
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

        # Unpairing is idempotent: an absent local assignment is already unpaired.
        # Keep unrelated cats' assignments intact.
        if assigned_macs:
            try:
                remaining = {
                    mac: assigned_cat
                    for mac, assigned_cat in pairings.items()
                    if mac not in assigned_macs
                }
                save_pairings(remaining)
            except OSError as exc:
                save_if_current(
                    ref, request_id, status="failed", response=str(exc)
                )
                return
        else:
            print(f"{cat}: already unpaired locally; acknowledging request.", flush=True)

        clear_candidate()
        end_bluetooth_pairing()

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
        end_bluetooth_pairing()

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



def expire_candidate():
    with state_lock:
        expired = pending_beacon is not None and time.monotonic() - pending_time > CANDIDATE_TIMEOUT
    if expired:
        clear_candidate()
        end_bluetooth_pairing()


def shutdown():
    scan_cancelled.set()
    if scan_thread is not None and scan_thread.is_alive():
        scan_thread.join()
    clear_candidate()
    end_bluetooth_pairing()
