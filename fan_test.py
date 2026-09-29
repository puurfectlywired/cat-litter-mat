from gpiozero import DigitalOutputDevice
from time import sleep

# GPIO13 controls the 2N7000 MOSFET
fan = DigitalOutputDevice(13)

print("Fan ON")
fan.on()
sleep(5)

print("Fan OFF")
fan.off()

fan.close()
