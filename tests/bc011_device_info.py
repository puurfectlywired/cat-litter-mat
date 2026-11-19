
"""
BlueCharm BC011 Pro - Device Information

Reads standard Bluetooth device information.
Does not modify beacon configuration.
"""

import asyncio
from bleak import BleakClient

BEACON_MAC = "DD:88:00:00:3D:11"

CHARACTERISTICS = {
    "Manufacturer": "00002a29-0000-1000-8000-00805f9b34fb",
    "Firmware Version": "00002a26-0000-1000-8000-00805f9b34fb",
    "Model Number": "00002a24-0000-1000-8000-00805f9b34fb",
    "Hardware Version": "00002a27-0000-1000-8000-00805f9b34fb",
    "Device Name": "00002a00-0000-1000-8000-00805f9b34fb",
}


async def main():

    print("\nConnecting to BC011 Pro...")

    async with BleakClient(
        BEACON_MAC,
        timeout=20.0
    ) as client:

        print("Connected:", client.is_connected)

        print("\n" + "=" * 45)
        print("BC011 PRO DEVICE INFORMATION")
        print("=" * 45)

        for name, uuid in CHARACTERISTICS.items():

            try:
                data = await client.read_gatt_char(uuid)

                value = bytes(data).decode(
                    "utf-8",
                    errors="replace"
                )

                print(f"{name}: {value}")

            except Exception as exc:

                print(f"{name}: Unable to read ({exc})")

        print("=" * 45)

    print("\nDisconnected safely.")


if __name__ == "__main__":
    asyncio.run(main())
