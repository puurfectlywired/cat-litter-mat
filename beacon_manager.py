import asyncio
import json
import os
import time
from collections import deque

from bleak import BleakScanner


# ============================================================
# SETTINGS
# ============================================================

PAIRING_FILE = "paired_beacons.json"

RSSI_HISTORY_SIZE = 5
NEAR_THRESHOLD = -70
BEACON_TIMEOUT = 8.0


# ============================================================
# LOAD SAVED PAIRINGS
# ============================================================

def load_pairings():

    if not os.path.exists(PAIRING_FILE):
        return {}

    try:
        with open(PAIRING_FILE, "r") as file:
            return json.load(file)

    except (json.JSONDecodeError, OSError):
        return {}


# ============================================================
# BEACON MANAGER
# ============================================================

class BeaconManager:

    def __init__(self):

        self.pairings = {
            mac.upper(): cat
            for mac, cat in load_pairings().items()
        }

        self.rssi_history = {
            mac: deque(maxlen=RSSI_HISTORY_SIZE)
            for mac in self.pairings
        }

        self.latest_rssi = {
            mac: None
            for mac in self.pairings
        }

        self.last_seen = {
            mac: 0
            for mac in self.pairings
        }

        self.scanner = BleakScanner(
            detection_callback=self._advertisement_callback
        )


    # --------------------------------------------------------
    # BLE CALLBACK
    # --------------------------------------------------------

    def _advertisement_callback(
        self,
        device,
        advertisement_data
    ):

        mac = device.address.upper()

        if mac not in self.pairings:
            return

        rssi = advertisement_data.rssi
        current_time = time.time()
        
        #Clear outdated RSSI readings if the beacon has been missing longer than the timeout
        if (
           self.last_seen[mac] > 0
           and current_time - self.last_seen[mac] > BEACON_TIMEOUT
        ):
            self.rssi_history[mac].clear()
        
        self.latest_rssi[mac] = rssi
        self.last_seen[mac] = current_time
        
        self.rssi_history[mac].append(rssi)


    # --------------------------------------------------------
    # START / STOP
    # --------------------------------------------------------

    async def start(self):
        await self.scanner.start()


    async def stop(self):
        await self.scanner.stop()


    # --------------------------------------------------------
    # GET BEACON STATUS
    # --------------------------------------------------------

    def get_beacon_status(self):

        current_time = time.time()

        results = {}

        for mac, cat_name in self.pairings.items():

            age = current_time - self.last_seen[mac]

            if (
                self.latest_rssi[mac] is None
                or age > BEACON_TIMEOUT
            ):

                results[mac] = {
                    "cat": cat_name,
                    "detected": False,
                    "rssi": None,
                    "average_rssi": None,
                    "near": False
                }

                continue

            average = (
                sum(self.rssi_history[mac])
                / len(self.rssi_history[mac])
            )

            results[mac] = {
                "cat": cat_name,
                "detected": True,
                "rssi": self.latest_rssi[mac],
                "average_rssi": average,
                "near": average >= NEAR_THRESHOLD
            }

        return results


    # --------------------------------------------------------
    # FIND CLOSEST CAT
    # --------------------------------------------------------

    def get_closest_cat(self):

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
            key=lambda mac:
            detected[mac]["average_rssi"]
        )

        result = detected[closest_mac].copy()

        result["mac"] = closest_mac

        return result


# ============================================================
# TERMINAL TEST MODE
# ============================================================

async def terminal_test():

    manager = BeaconManager()

    if not manager.pairings:

        print("No paired beacons found.")
        return

    print()
    print("BLE Beacon Manager")
    print("==================")

    for mac, cat in manager.pairings.items():
        print(f"{cat}: {mac}")

    print()

    await manager.start()

    try:

        while True:

            status = manager.get_beacon_status()

            for mac, data in status.items():

                if not data["detected"]:

                    print(
                        f'{data["cat"]}: not detected'
                    )

                else:

                    print(
                        f'{data["cat"]}: '
                        f'{data["rssi"]} dBm '
                        f'(avg '
                        f'{data["average_rssi"]:.1f} dBm)'
                    )

            closest = manager.get_closest_cat()

            if closest:

                print(
                    f'Closest: {closest["cat"]}'
                )

                if closest["near"]:

                    print(
                        f'>>> {closest["cat"]} '
                        f'is near the litter mat'
                    )

            print("------------------")

            await asyncio.sleep(0.5)

    finally:

        await manager.stop()


# ============================================================
# RUN TEST
# ============================================================

if __name__ == "__main__":

    try:
        asyncio.run(terminal_test())

    except KeyboardInterrupt:
        print("\nBLE scanner stopped.")
