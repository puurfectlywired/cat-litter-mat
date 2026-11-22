import asyncio
import json
import os
import time

from bleak import BleakScanner

from led_status import (
    start_bluetooth_pairing,
    set_bluetooth_connected
)


# ============================================================
# SETTINGS
# ============================================================

PAIRING_FILE = "paired_beacons.json"

PAIRING_RSSI_THRESHOLD = -80
PAIRING_TIMEOUT = 30


# ============================================================
# PAIRING FILE FUNCTIONS
# ============================================================

def load_pairings():
    """
    Load saved beacon-to-cat assignments.

    Returns:
        dict: {
            "MAC_ADDRESS": "cat_name"
        }
    """

    if not os.path.exists(PAIRING_FILE):
        return {}

    try:
        with open(PAIRING_FILE, "r") as file:
            return json.load(file)

    except (json.JSONDecodeError, OSError):
        return {}


def save_pairings(pairings):
    """
    Save beacon-to-cat assignments to JSON.
    """

    temporary = PAIRING_FILE + ".tmp"
    with open(temporary, "w") as file:
        json.dump(pairings, file, indent=4)
    os.replace(temporary, PAIRING_FILE)


# ============================================================
# FIND NEARBY BEACON
# ============================================================

async def find_nearby_beacon(
    timeout=PAIRING_TIMEOUT,
    threshold=PAIRING_RSSI_THRESHOLD
):
    """
    Scan for RDL2640 beacon tags.

    Returns the strongest beacon once its RSSI is above
    the pairing threshold.

    Returns:
        dict:
        {
            "mac": "AA:BB:CC:DD:EE:FF",
            "rssi": -25
        }

        or None if no suitable beacon is found.
    """

    detected_tags = {}

    def advertisement_callback(device, advertisement_data):

        name = (
            advertisement_data.local_name
            or device.name
            or ""
        )

        # Accept both RDL2640 and BlueCharm BC011 Pro beacons.
        if not (
            "RDL2640" in name.upper()
            or "BCPRO" in name.upper()
        ):
            return

        mac = device.address.upper()

        detected_tags[mac] = {
            "rssi": advertisement_data.rssi,
            "last_seen": time.time()
        }

    scanner = BleakScanner(
        detection_callback=advertisement_callback
    )

    await scanner.start()

    start_time = time.time()

    try:

        while time.time() - start_time < timeout:

            if detected_tags:

                strongest_mac = max(
                    detected_tags,
                    key=lambda mac:
                    detected_tags[mac]["rssi"]
                )

                strongest_rssi = (
                    detected_tags[strongest_mac]["rssi"]
                )

                if strongest_rssi >= threshold:

                    return {
                        "mac": strongest_mac,
                        "rssi": strongest_rssi
                    }

            await asyncio.sleep(0.5)

    finally:
        await scanner.stop()

    return None


# ============================================================
# SAVE BEACON ASSIGNMENT
# ============================================================

def assign_beacon(cat_name, mac_address):
    """
    Assign a beacon MAC address to a cat.

    If the cat already has another tag, the old assignment
    is removed.

    If the beacon belongs to another cat, it is reassigned.
    """

    pairings = load_pairings()

    mac_address = mac_address.upper()

    # Remove any old tag already assigned to this cat.
    old_macs = [
        mac
        for mac, cat in pairings.items()
        if cat.lower() == cat_name.lower()
        and mac != mac_address
    ]

    for mac in old_macs:
        del pairings[mac]

    previous_cat = pairings.get(mac_address)

    pairings[mac_address] = cat_name

    save_pairings(pairings)

    return {
        "success": True,
        "cat": cat_name,
        "mac": mac_address,
        "previous_cat": previous_cat
    }


# ============================================================
# COMPLETE PAIRING PROCESS
# ============================================================

async def pair_beacon(cat_name):
    """
    Start pairing mode, locate the nearest beacon,
    and return it as a candidate.

    The app can then ask the user to confirm before calling
    assign_beacon().
    """

    start_bluetooth_pairing()

    beacon = await find_nearby_beacon()

    return beacon


# ============================================================
# TERMINAL TEST MODE
# ============================================================

async def terminal_test():

    cat_name = input("Enter cat name: ").strip()

    if not cat_name:
        print("Cat name cannot be empty.")
        return

    print()
    print("PAIRING MODE")
    print(f"Cat: {cat_name}")
    print("Bring the beacon close to the litter mat.")
    print()

    beacon = await pair_beacon(cat_name)

    if beacon is None:

        print("No beacon found.")
        return

    print(
        f'Beacon found: {beacon["mac"]} '
        f'({beacon["rssi"]} dBm)'
    )

    confirm = input(
        f"Pair this beacon with {cat_name}? (y/n): "
    ).strip().lower()

    if confirm != "y":

        print("Pairing cancelled.")
        return

    result = assign_beacon(
        cat_name,
        beacon["mac"]
    )

    print()
    print("PAIRING SUCCESSFUL")
    print(
        f'{result["cat"]} -> {result["mac"]}'
    )

    set_bluetooth_connected()

    await asyncio.sleep(2)


# ============================================================
# RUN TERMINAL TEST
# ============================================================

if __name__ == "__main__":

    try:
        asyncio.run(terminal_test())

    except KeyboardInterrupt:
        print("\nPairing stopped.")
