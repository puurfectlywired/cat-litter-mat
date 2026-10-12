import time
import RPi.GPIO as GPIO

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15


# ============================================================
# PIN SETTINGS
# ============================================================

FAN_PIN = 13

RED_PIN = 16
GREEN_PIN = 20
BLUE_PIN = 21


# ============================================================
# GPIO SETUP
# ============================================================

GPIO.setmode(GPIO.BCM)

GPIO.setup(FAN_PIN, GPIO.OUT)

GPIO.setup(RED_PIN, GPIO.OUT)
GPIO.setup(GREEN_PIN, GPIO.OUT)
GPIO.setup(BLUE_PIN, GPIO.OUT)


# ============================================================
# FAN PWM SETUP
# ============================================================

fan_pwm = GPIO.PWM(FAN_PIN, 1000)

# Start fan at 0%
fan_pwm.start(0)


# ============================================================
# ADS1115 / MQ-137 SETUP
# ============================================================

i2c = busio.I2C(board.SCL, board.SDA)

ads = ADS1115(i2c)

mq137 = AnalogIn(
    ads,
    ads1x15.Pin.A0
)


# ============================================================
# LED FUNCTIONS
# ============================================================

def led_off():
    GPIO.output(RED_PIN, GPIO.LOW)
    GPIO.output(GREEN_PIN, GPIO.LOW)
    GPIO.output(BLUE_PIN, GPIO.LOW)


def set_red():
    led_off()
    GPIO.output(RED_PIN, GPIO.HIGH)


def set_green():
    led_off()
    GPIO.output(GREEN_PIN, GPIO.HIGH)


def set_blue():
    led_off()
    GPIO.output(BLUE_PIN, GPIO.HIGH)


def set_yellow():
    led_off()
    GPIO.output(RED_PIN, GPIO.HIGH)
    GPIO.output(GREEN_PIN, GPIO.HIGH)


# ============================================================
# MAIN TEST
# ============================================================

try:

    print("========================================")
    print(" SMART LITTER MAT - SYSTEM LOAD TEST")
    print("========================================")
    print()

    print("Fan: 100%")
    print("MQ-137: Reading continuously")
    print("RGB LED: Cycling colours")
    print()
    print("Press CTRL+C to stop.")
    print()

    # Run fan at full speed
    fan_pwm.ChangeDutyCycle(100)

    while True:

        # GREEN
        set_green()

        print(
            f"LED: GREEN  | "
            f"MQ-137: {mq137.voltage:.3f} V"
        )

        time.sleep(2)


        # BLUE
        set_blue()

        print(
            f"LED: BLUE   | "
            f"MQ-137: {mq137.voltage:.3f} V"
        )

        time.sleep(2)


        # YELLOW
        set_yellow()

        print(
            f"LED: YELLOW | "
            f"MQ-137: {mq137.voltage:.3f} V"
        )

        time.sleep(2)


        # RED
        set_red()

        print(
            f"LED: RED    | "
            f"MQ-137: {mq137.voltage:.3f} V"
        )

        time.sleep(2)


# ============================================================
# SAFE SHUTDOWN
# ============================================================

except KeyboardInterrupt:

    print()
    print("Test stopped by user.")


finally:

    print("Shutting down test...")

    fan_pwm.ChangeDutyCycle(0)
    fan_pwm.stop()

    led_off()

    GPIO.cleanup()

    print("Fan OFF")
    print("LED OFF")
    print("GPIO cleaned up")
    print("Test complete.")
