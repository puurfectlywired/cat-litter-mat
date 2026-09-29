import time
from gpiozero import LED


# ----------------------------------------
# COMMON-CATHODE RGB LED GPIO PINS
# ----------------------------------------

red = LED(16)
green = LED(20)
blue = LED(21)


# ----------------------------------------
# BASIC LED CONTROL
# ----------------------------------------

def led_off():
    red.off()
    green.off()
    blue.off()


def set_red():
    led_off()
    red.on()


def set_green():
    led_off()
    green.on()


def set_blue():
    led_off()
    blue.on()


def set_yellow():
    led_off()
    red.on()
    green.on()


# ----------------------------------------
# SYSTEM STATUS FUNCTIONS
# ----------------------------------------

def set_normal():
    """Solid green - system operating normally."""
    set_green()


def set_ammonia_alert():
    """Solid yellow - ammonia level elevated."""
    set_yellow()


def set_bluetooth_connected():
    """Solid blue - Bluetooth beacon connected."""
    set_blue()


def flash_bluetooth(duration=5, interval=0.5):
    """Flashing blue - Bluetooth pairing/searching."""

    end_time = time.time() + duration

    while time.time() < end_time:
        set_blue()
        time.sleep(interval)

        led_off()
        time.sleep(interval)


def flash_fault(duration=5, interval=0.5):
    """Flashing red - system fault."""

    end_time = time.time() + duration

    while time.time() < end_time:
        set_red()
        time.sleep(interval)

        led_off()
        time.sleep(interval)


# ----------------------------------------
# MANUAL TEST MODE
# ----------------------------------------

def test_led_states():

    print("Smart Litter Mat - RGB Status LED Test")
    print("--------------------------------------")
    print()

    print("1. NORMAL - Solid Green")
    set_normal()
    time.sleep(3)

    print("2. AMMONIA ALERT - Solid Yellow")
    set_ammonia_alert()
    time.sleep(3)

    print("3. BLUETOOTH PAIRING - Flashing Blue")
    flash_bluetooth(duration=5)

    print("4. BLUETOOTH CONNECTED - Solid Blue")
    set_bluetooth_connected()
    time.sleep(3)

    print("5. SYSTEM FAULT - Flashing Red")
    flash_fault(duration=5)

    print("6. LED OFF")
    led_off()

    print()
    print("LED status test complete.")


# ----------------------------------------
# RUN TEST ONLY WHEN FILE IS LAUNCHED
# DIRECTLY
# ----------------------------------------

if __name__ == "__main__":

    try:
        test_led_states()

    except KeyboardInterrupt:
        print("\nLED test stopped.")

    finally:
        led_off()
