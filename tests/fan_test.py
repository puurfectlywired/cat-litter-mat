import time
import RPi.GPIO as GPIO

FAN_PIN = 13

GPIO.setmode(GPIO.BCM)
GPIO.setup(FAN_PIN, GPIO.OUT)

try:
    print("Flyback diode / MOSFET switching test")
    print("Fan will repeatedly switch ON and OFF.")

    for cycle in range(20):

        print(f"Cycle {cycle + 1}: FAN ON")
        GPIO.output(FAN_PIN, GPIO.HIGH)
        time.sleep(1)

        print(f"Cycle {cycle + 1}: FAN OFF")
        GPIO.output(FAN_PIN, GPIO.LOW)
        time.sleep(1)

    print("Test complete.")

finally:
    GPIO.output(FAN_PIN, GPIO.LOW)
    GPIO.cleanup()
