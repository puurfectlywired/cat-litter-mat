
import asyncio
import json
import statistics
import time
from pathlib import Path

from bleak import BleakScanner

# ==========================================
# SETTINGS
# ==========================================

TEST_DURATION = 30       # Seconds
DISPLAY_INTERVAL = 2     # Seconds

PAIRING_FILE = (
    Path(__file__).resolve().parent.parent
    / "paired_beacons.json"
)


def load_pairings():
    if not PAIRING_FILE.exists():
        return {}

    with open(PAIRING_FILE, "r") as file:
        return {
            mac.upper(): cat
            for mac, cat in json.load(file).items()
        }


async def main():

    pairings = load_pairings()

    if not pairings:
        print("No paired beacons found.")
        return

    readings = {mac: [] for mac in pairings}
    previous_counts = {mac: 0 for mac in pairings}

    start_time = time.monotonic()

    def detection_callback(device, advertisement):

        mac = device.address.upper()

        if mac not in pairings:
            return

        readings[mac].append(
            (time.monotonic(), advertisement.rssi)
        )

    scanner = BleakScanner(
        detection_callback=detection_callback
    )

    print("\nBLE RSSI RANGE TEST")
    print("=" * 45)

    for mac, cat in pairings.items():
        print(f"{cat}: {mac}")

    print(f"\nTest duration: {TEST_DURATION} seconds")
    print("No RSSI thresholds or distance filtering.")
    print("=" * 45)

    await scanner.start()

    try:
        while time.monotonic() - start_time < TEST_DURATION:

            await asyncio.sleep(DISPLAY_INTERVAL)

            elapsed = time.monotonic() - start_time

            print(f"\nTime: {elapsed:.1f} s")

            for mac, cat in pairings.items():

                samples = readings[mac]
                count = len(samples)
                new_packets = count - previous_counts[mac]

                previous_counts[mac] = count

                if not samples:
                    print(f"{cat}: NOT DETECTED")
                    continue

                last_rssi = samples[-1][1]

                print(
                    f"{cat}: "
                    f"RSSI = {last_rssi} dBm | "
                    f"New packets = {new_packets}"
                )

    finally:
        await scanner.stop()

    print("\n" + "=" * 45)
    print("TEST SUMMARY")
    print("=" * 45)

    for mac, cat in pairings.items():

        samples = readings[mac]
        values = [rssi for _, rssi in samples]

        print(f"\nCat: {cat}")

        if not values:
            print("No advertisements received.")
            continue

        gaps = [
            samples[i][0] - samples[i - 1][0]
            for i in range(1, len(samples))
        ]

        print(f"Total packets: {len(values)}")
        print(f"Average RSSI: {statistics.mean(values):.1f} dBm")
        print(f"Median RSSI: {statistics.median(values):.1f} dBm")
        print(f"Strongest RSSI: {max(values)} dBm")
        print(f"Weakest RSSI: {min(values)} dBm")

        if gaps:
            print(f"Longest packet gap: {max(gaps):.2f} s")

    print("\nTest complete.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nTest stopped.")
