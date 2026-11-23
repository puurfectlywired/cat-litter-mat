
"""
Smart Litter Mat - BLE Beacon Manager

Scans registered BLE beacons using Bleak.

Uses a rolling time window and median RSSI to
reduce the influence of fluctuating signal readings.

Supports:
- Saved cat/beacon pairings
- BLE advertisement scanning
- Recent RSSI filtering
- Nearby beacon detection
- Strongest beacon selection
"""

import asyncio
import json
import os
import time

from collections import deque
from pathlib import Path
from statistics import median

from bleak import BleakScanner


# ==========================================
# SETTINGS
# ==========================================

PROJECT_DIR = Path(__file__).resolve().parent

PAIRING_FILE = PROJECT_DIR / "paired_beacons.json"

# Keep RSSI readings received during the
# most recent 12 seconds
from config import RSSI_WINDOW_SECONDS, MIN_RSSI_SAMPLES, BEACON_TIMEOUT, NEAR_THRESHOLD

MAX_RSSI_HISTORY = 50


# ==========================================
# LOAD SAVED PAIRINGS
# ==========================================

def load_pairings():
    """
    Load registered BLE beacon MAC addresses
    and their associated cat names.
    """

    if not PAIRING_FILE.exists():
        return {}

    try:

        with PAIRING_FILE.open("r") as file:
            data = json.load(file)

        if not isinstance(data, dict):
            print("Invalid pairing file format.")
            return {}

        return data

    except (json.JSONDecodeError, OSError) as exc:

        print(
            f"Could not load BLE pairings: {exc}",
            flush=True
        )

        return {}


# ==========================================
# BEACON MANAGER
# ==========================================

class BeaconManager:

    def __init__(self):

        # Load registered cat/beacon pairings
        self.pairings = {
            mac.upper(): cat
            for mac, cat in load_pairings().items()
        }

        # Store (timestamp, RSSI) for each beacon
        self.rssi_history = {
            mac: deque(maxlen=MAX_RSSI_HISTORY)
            for mac in self.pairings
        }

        # Latest received RSSI
        self.latest_rssi = {
            mac: None
            for mac in self.pairings
        }

        # Last advertisement time
        self.last_seen = {
            mac: 0.0
            for mac in self.pairings
        }

        # Create BLE scanner
        self.scanner = BleakScanner(
            detection_callback=self._advertisement_callback,
            bluez={"adapter": "hci0"}
        )

    def refresh_pairings(self):
        updated = {mac.upper(): cat for mac, cat in load_pairings().items()}
        if updated == self.pairings:
            return
        self.pairings = updated
        self.rssi_history = {mac: deque(maxlen=MAX_RSSI_HISTORY) for mac in updated}
        self.latest_rssi = {mac: None for mac in updated}
        self.last_seen = {mac: 0.0 for mac in updated}

    # ======================================
    # REMOVE OLD RSSI READINGS
    # ======================================

    def _remove_old_readings(self, mac, current_time):
        """
        Remove readings outside the rolling
        RSSI measurement window.
        """

        history = self.rssi_history[mac]

        while history:

            reading_time, _ = history[0]

            if (
                current_time - reading_time
                <= RSSI_WINDOW_SECONDS
            ):
                break

            history.popleft()

    # ======================================
    # BLE ADVERTISEMENT CALLBACK
    # ======================================

    def _advertisement_callback(
        self,
        device,
        advertisement_data
    ):
        """
        Called when a BLE advertisement arrives.

        Only process registered beacons.
        """

        mac = device.address.upper()

        if mac not in self.pairings:
            return

        rssi = advertisement_data.rssi

        if rssi is None:
            return

        current_time = time.monotonic()

        # Remove outdated measurements
        self._remove_old_readings(
            mac,
            current_time
        )

        # If the beacon has been missing too long,
        # start a fresh RSSI history
        if (
            self.last_seen[mac] > 0
            and current_time - self.last_seen[mac]
            > BEACON_TIMEOUT
        ):

            self.rssi_history[mac].clear()

        # Save newest reading
        self.latest_rssi[mac] = rssi

        self.last_seen[mac] = current_time

        self.rssi_history[mac].append(
            (current_time, rssi)
        )

    # ======================================
    # START / STOP BLE SCANNER
    # ======================================

    async def start(self):

        await self.scanner.start()

        print(
            "BLE beacon scanner started.",
            flush=True
        )

    async def stop(self):

        await self.scanner.stop()

        print(
            "BLE beacon scanner stopped.",
            flush=True
        )

    # ======================================
    # GET BEACON STATUS
    # ======================================

    def get_beacon_status(self):
        """
        Return the status of each registered beacon.

        The average_rssi field contains the median
        of recent RSSI readings for compatibility
        with cat_detection.py.
        """

        current_time = time.monotonic()

        results = {}

        for mac, cat_name in self.pairings.items():

            # Remove readings older than the window
            self._remove_old_readings(
                mac,
                current_time
            )

            history = self.rssi_history[mac]

            age = (
                current_time - self.last_seen[mac]
                if self.last_seen[mac] > 0
                else None
            )

            sample_count = len(history)

            valid = (
                age is not None
                and age <= BEACON_TIMEOUT
                and sample_count >= MIN_RSSI_SAMPLES
            )

            # Not enough recent data
            if not valid:

                results[mac] = {
                    "cat": cat_name,
                    "detected": False,
                    "rssi": self.latest_rssi[mac],
                    "average_rssi": None,
                    "near": False,
                    "samples": sample_count,
                    "age": age
                }

                continue

            # Calculate median RSSI
            readings = [
                rssi
                for _, rssi in history
            ]

            filtered_rssi = float(
                median(readings)
            )

            results[mac] = {
                "cat": cat_name,
                "detected": True,
                "rssi": self.latest_rssi[mac],

                # Median RSSI for compatibility
                "average_rssi": filtered_rssi,

                "near": (
                    filtered_rssi >= NEAR_THRESHOLD
                ),

                "samples": sample_count,
                "age": age
            }

        return results

    # ======================================
    # FIND CLOSEST CAT
    # ======================================

    def get_closest_cat(self):
        """
        Return the beacon with the strongest
        filtered RSSI.

        Strongest RSSI is an estimate of proximity,
        not a guaranteed physical distance.
        """

        status = self.get_beacon_status()

        detected = {
            mac: data
            for mac, data in status.items()
            if data["detected"]
        }

        if not detected:
            return None

        closest_mac = max(
            detected,
            key=lambda mac: (
                detected[mac]["average_rssi"]
            )
        )

        result = detected[closest_mac].copy()

        result["mac"] = closest_mac

        return result

    # ======================================
    # CHECK CAMERA-IDENTIFIED CAT'S BEACON
    # ======================================

    def get_cat_beacon_status(self, cat_name, max_age=5.0):
        """
        Check whether the beacon assigned to a
        camera-identified cat has been detected recently.

        Does not compare RSSI strength against other
        beacons or require the nearby RSSI threshold.
        """

        status = self.get_beacon_status()

        for mac, data in status.items():

            if data["cat"].lower() != cat_name.strip().lower():
                continue

            age = data["age"]

            confirmed = (
                data["detected"]
                and age is not None
                and age <= max_age
            )

            return {
                "cat": data["cat"],
                "mac": mac,
                "confirmed": confirmed,
                "rssi": data["rssi"],
                "median_rssi": data["average_rssi"],
                "samples": data["samples"],
                "age": age
            }

        return {
            "cat": cat_name,
            "mac": None,
            "confirmed": False,
            "rssi": None,
            "median_rssi": None,
            "samples": 0,
            "age": None
        }

# ==========================================
# TERMINAL TEST MODE
# ==========================================

async def terminal_test():

    manager = BeaconManager()

    if not manager.pairings:

        print("No paired beacons found.")
        return

    print()
    print("=" * 45)
    print("BLE BEACON MANAGER")
    print("ROLLING MEDIAN RSSI TEST")
    print("=" * 45)

    print("\nRegistered BLE beacons:")

    for mac, cat in manager.pairings.items():

        print(f"{cat}: {mac}")

    print(
        f"\nRSSI window: {RSSI_WINDOW_SECONDS} seconds"
    )

    print(
        f"Minimum samples: {MIN_RSSI_SAMPLES}"
    )

    print(
        f"Nearby threshold: {NEAR_THRESHOLD} dBm"
    )

    await manager.start()

    try:

        while True:

            print("\n--- BLE STATUS ---")

            status = manager.get_beacon_status()

            for mac, data in status.items():

                cat = data["cat"]

                if not data["detected"]:

                    print(
                        f"{cat}: insufficient recent data "
                        f"({data['samples']} samples)"
                    )

                else:

                    print(
                        f"{cat}: "
                        f"RSSI {data['rssi']} dBm | "
                        f"Median {data['average_rssi']:.1f} dBm | "
                        f"Samples {data['samples']} | "
                        f"Near: {data['near']}"
                    )

            closest = manager.get_closest_cat()

            if closest:

                print(
                    f"\nStrongest beacon: "
                    f"{closest['cat']}"
                )

                print(
                    f"Filtered RSSI: "
                    f"{closest['average_rssi']:.1f} dBm"
                )

                if closest["near"]:

                    print(
                        f">>> {closest['cat']} "
                        f"is near the litter mat"
                    )

            else:

                print(
                    "\nNo beacon has enough recent "
                    "readings."
                )

            print("-----------------------------")

            await asyncio.sleep(2)

    finally:

        await manager.stop()


# ==========================================
# RUN TERMINAL TEST
# ==========================================

if __name__ == "__main__":

    try:

        asyncio.run(
            terminal_test()
        )

    except KeyboardInterrupt:

        print(
            "\nBLE scanner stopped.",
            flush=True
        )
