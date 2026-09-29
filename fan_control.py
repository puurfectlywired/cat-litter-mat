from gpiozero import DigitalOutputDevice
from time import sleep

fan = DigitalOutputDevice(13)

FAN_ON_TEMP = 55.0
FAN_OFF_TEMP = 50.0

def get_cpu_temp():
    with open("/sys/class/thermal/thermal_zone0/temp", "r") as file:
        return int(file.read().strip()) / 1000

try:
    while True:
        temp = get_cpu_temp()

        if temp >= FAN_ON_TEMP:
            fan.on()
        elif temp <= FAN_OFF_TEMP:
            fan.off()

        status = "ON" if fan.value else "OFF"

        print(f"CPU Temperature: {temp:.1f}°C | Fan: {status}")

        sleep(2)

except KeyboardInterrupt:
    print("\nFan controller stopped.")
    fan.off()
    fan.close()
