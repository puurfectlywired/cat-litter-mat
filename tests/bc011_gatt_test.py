
import asyncio
from bleak import BleakClient

# BlueCharm BC011 Pro
BEACON_MAC = "DD:88:00:00:3D:11"


async def main():

    print("Connecting to BC011 Pro...")

    async with BleakClient(
        BEACON_MAC,
        timeout=20.0
    ) as client:

        print("Connected:", client.is_connected)

        print("\nAvailable GATT services:")
        print("=" * 45)

        for service in client.services:

            print(
                f"\nService: {service.uuid}"
            )

            for characteristic in service.characteristics:

                print(
                    f"  Characteristic: {characteristic.uuid}"
                )

                print(
                    f"  Properties: {characteristic.properties}"
                )

                for descriptor in characteristic.descriptors:

                    print(
                        f"    Descriptor: {descriptor.uuid}"
                    )

        print("\nGATT inspection complete.")


if __name__ == "__main__":
    asyncio.run(main())
