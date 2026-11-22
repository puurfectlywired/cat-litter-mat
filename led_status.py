import time
import threading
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

_lock = threading.RLock()
_base = "off"
_pairing = None
_timer = None
_generation = 0


def _render():
    red.off()
    green.off()
    blue.off()
    state = _base if _base == "fault" else (_pairing or _base)
    if state == "fault":
        red.blink(on_time=0.5, off_time=0.5, background=True)
    elif state == "pairing":
        blue.blink(on_time=0.5, off_time=0.5, background=True)
    elif state == "blue":
        blue.on()
    elif state == "red":
        red.on()
    elif state == "green":
        green.on()


def _cancel_timer():
    global _timer, _generation
    _generation += 1
    if _timer is not None:
        _timer.cancel()
        _timer = None


def led_off():
    global _base, _pairing
    with _lock:
        _cancel_timer()
        _base = "off"
        _pairing = None
        _render()


def _set_base(state):
    global _base
    with _lock:
        if _base != state:
            _base = state
            _render()


def set_red():
    _set_base("red")


def set_green():
    _set_base("green")


def set_blue():
    _set_base("blue")


def set_normal():
    set_green()


def set_ammonia_alert():
    set_red()


def start_fault():
    _set_base("fault")


def start_bluetooth_pairing():
    global _pairing
    with _lock:
        _cancel_timer()
        _pairing = "pairing"
        _render()


def end_bluetooth_pairing():
    global _pairing
    with _lock:
        _cancel_timer()
        _pairing = None
        _render()


def set_bluetooth_connected():
    global _pairing, _timer
    with _lock:
        _cancel_timer()
        _pairing = "blue"
        _render()
        generation = _generation
        def restore():
            with _lock:
                if generation == _generation:
                    end_bluetooth_pairing()
        _timer = threading.Timer(5, restore)
        _timer.daemon = True
        _timer.start()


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

    print("2. AMMONIA ALERT - Solid Red")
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
