
import threading
from time import sleep

from gpiozero import DigitalOutputDevice


# ============================================================
# FAN SETTINGS
# ============================================================

FAN_PIN = 13

FAN_ON_TEMP = 50.0
FAN_OFF_TEMP = 45.0

CHECK_INTERVAL = 2

fan = DigitalOutputDevice(FAN_PIN)


# ============================================================
# CPU TEMPERATURE
# ============================================================

def get_cpu_temp():
    with open(
        "/sys/class/thermal/thermal_zone0/temp",
        "r"
    ) as file:
        return int(file.read().strip()) / 1000


# ============================================================
# FAN CONTROL
# ============================================================

def update_fan():
    """
    Check CPU temperature and update fan state.
    """

    temp = get_cpu_temp()

    if temp >= FAN_ON_TEMP:
        fan.on()

    elif temp <= FAN_OFF_TEMP:
        fan.off()

    status = "ON" if fan.value else "OFF"

    print(
        f"CPU Temperature: {temp:.1f}°C | "
        f"Fan: {status}"
    )

    return temp, status


def fan_control_loop(stop_event):
    """
    Continuously monitor CPU temperature until stopped.
    """

    try:
        while not stop_event.is_set():
            update_fan()
            stop_event.wait(CHECK_INTERVAL)

    finally:
        fan.off()
        fan.close()
        print("Fan controller stopped.")


def start_fan_control():
    """
    Start fan control in a background thread.
    Returns the stop event and thread.
    """

    stop_event = threading.Event()

    thread = threading.Thread(
        target=fan_control_loop,
        args=(stop_event,),
        daemon=True
    )

    thread.start()

    return stop_event, thread


# ============================================================
# STANDALONE TEST
# ============================================================

if __name__ == "__main__":

    stop_event, thread = start_fan_control()

    try:
        while thread.is_alive():
            thread.join(timeout=1)

    except KeyboardInterrupt:
        print("\nStopping fan controller...")

    finally:
        stop_event.set()
        thread.join()
