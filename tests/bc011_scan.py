
"""
BlueCharm BC011 Pro - Raspberry Pi BLE Scan Test

Detect nearby BlueCharm beacons, display RSSI,
and inspect their Bluetooth advertisements.

No pairing or configuration required.
"""

import asyncio
from datetime import datetime

from bleak import BleakScanner


# ==========================================
# BLE ADVERTISEMENT CALLBACK
# ==========================================

def detection_callback(device, advertisement):

    name = advertisement.local_name or device.name or ""

    mac = device.address.upper()

    # Only show BlueCharm beacons
    if not (
        name.lower().startswith("bcpro")
        or mac.startswith(("DD:88", "DD88"))
    ):
        return

    print("\n------------------------------")
    print("BLUECHARM BEACON DETECTED")
    print("------------------------------")

    print(f"Time: {datetime.now():%H:%M:%S}")
    print(f"Name: {name or 'Not advertised'}")
    print(f"MAC: {mac}")
    print(f"RSSI: {advertisement.rssi} dBm")

    for company_id, data in advertisement.manufacturer_data.items():
        print(f"Manufacturer ID: 0x{company_id:04X}")
        print(f"Manufacturer data: {data.hex()}")

    print("------------------------------")


# ==========================================
# START SCANNING
# ==========================================

async def main():

    print("Scanning for BC011 Pro...")
    print("Press Ctrl+C to stop.\n")

    async with BleakScanner(
        detection_callback=detection_callback
    ):
        while True:
            await asyncio.sleep(1)


if __name__ == "__main__":

    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        print("\nScan stopped.")

