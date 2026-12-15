#!/usr/bin/env python3
"""Manually control the Smart Litter Mat's RGB LED for video recording.

Hardware: common-cathode RGB LED, with RED on GPIO16,
GREEN on GPIO20, and BLUE on GPIO21 (BCM numbering).

Run this on the Raspberry Pi with gpiozero installed.
Do not run concurrently with main.py or led_status.py because they
may control the same GPIO pins.
"""

from gpiozero import LED


def main():
    red = LED(16)
    green = LED(20)
    blue = LED(21)

    def all_off():
        # off() also stops any background blink on that LED.
        red.off()
        green.off()
        blue.off()

    modes = {
        "1": "NORMAL — solid green",
        "2": "PAIRING — flashing blue",
        "3": "PAIRED — solid blue",
        "4": "ELEVATED AMMONIA — solid red",
        "0": "OFF",
    }

    try:
        all_off()
        print("\nSmart Litter Mat — LED Video Demo")
        print("Choose a mode and press Enter. The LED stays in that mode")
        print("until you choose another. Press q to exit.\n")

        while True:
            for key, title in modes.items():
                print(f"  {key} — {title}")
            print("  q — Quit")
            choice = input("\nChoose LED mode: ").strip().lower()

            if choice == "q":
                break
            if choice not in modes:
                print("Invalid choice. Enter 0, 1, 2, 3, 4, or q.\n")
                continue

            all_off()
            if choice == "1":
                green.on()
            elif choice == "2":
                blue.blink(on_time=0.5, off_time=0.5, background=True)
            elif choice == "3":
                blue.on()
            elif choice == "4":
                red.on()
            print(f"\nLED mode: {modes[choice]}\n")

    except (KeyboardInterrupt, EOFError):
        print("\nExiting LED demo.")
    finally:
        all_off()
        red.close()
        green.close()
        blue.close()
        print("LED off; GPIO released.")


if __name__ == "__main__":
    main()
