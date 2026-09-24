import time

from mq135 import get_mq135_voltage
from weight import get_weight

from led import (
    led_green,
    led_red,
    led_blue,
    led_off,
    close_led
)


print("Smart Cat Litter Mat")
print("--------------------")

# Green = system running
led_green()

try:

    while True:

        air_voltage = get_mq135_voltage()
        weight = get_weight()

        print(f"MQ135: {air_voltage:.3f} V")

        if weight is None:
            print("Weight: Sensor not installed")

        print()

        time.sleep(1)


except KeyboardInterrupt:

    print("\nStopping Smart Cat Litter Mat...")


finally:

    close_led()
    print("LED off")
