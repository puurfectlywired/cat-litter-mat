from gpiozero import LED
from time import sleep

red = LED(16)
green = LED(20)
blue = LED(21)

print("RED")
red.on()
sleep(2)
red.off()

print("GREEN")
green.on()
sleep(2)
green.off()

print("BLUE")
blue.on()
sleep(2)
blue.off()

print("WHITE - all three on")
red.on()
green.on()
blue.on()
sleep(2)

print("OFF")
red.off()
green.off()
blue.off()

red.close()
green.close()
blue.close()
