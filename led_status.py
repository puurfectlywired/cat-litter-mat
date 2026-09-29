import time
from gpiozero import LED


# ----------------------------------------
# COMMON-CATHODE RGB LED GPIO PINS
# ----------------------------------------

RED_PIN = 16
GREEN_PIN = 20
BLUE_PIN = 21

red = LED(RED_PIN)
green = LED(GREEN_PIN)
blue = LED(BLUE_PIN)


# ----------------------------------------
# BASIC LED CONTROL
# ----------------------------------------

def led_off():
    """
    Turn off all LED colours and stop any flashing.
    """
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
    """
    Red + green = yellow.
    """
    led_off()
    red.on()
    green.on()


# ----------------------------------------
# SYSTEM STATUS FUNCTIONS
# ----------------------------------------

def set_normal():
    """
    Solid green.
    System operating normally.
    """
    set_green()


def set_ammonia_alert():
    """
    Solid yellow.
    Ammonia level is elevated / litter needs attention.
    """
    set_yellow()


def start_bluetooth_pairing():
    """
    Flashing blue.
    Bluetooth pairing / searching for beacon.

    Runs in the background so the rest of the
    program can continue operating.
    """
    led_off()

    blue.blink(
        on_time=0.5,
        off_time=0.5,
        background=True
    )


def set_bluetooth_connected():
    """
    Solid blue.
    Bluetooth beacon successfully connected.
    """
    set_blue()


def start_fault():
    """
    Flashing red.
    System fault.

    Runs in the background so the rest of the
    program can continue operating.
    """
    led_off()

    red.blink(
        on_time=0.5,
        off_time=0.5,
        background=True
    )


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
    start_bluetooth_pairing()

    # The test script waits here only so we can see it.
    # The blue LED itself is flashing in the background.
    time.sleep(5)

    print("4. BLUETOOTH CONNECTED - Solid Blue")
    set_bluetooth_connected()
    time.sleep(3)

    print("5. SYSTEM FAULT - Flashing Red")
    start_fault()

    # Again, flashing happens in the background.
    time.sleep(5)

    print("6. LED OFF")
    led_off()

    print()
    print("LED status test complete.")


# ----------------------------------------
# RUN TEST ONLY WHEN THIS FILE IS
# LAUNCHED DIRECTLY
# ----------------------------------------

if __name__ == "__main__":

    try:
        test_led_states()

    except KeyboardInterrupt:
        print("\nLED test stopped.")

    finally:
        led_off()
