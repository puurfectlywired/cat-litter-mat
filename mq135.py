import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15

# Start I2C
i2c = busio.I2C(board.SCL, board.SDA)

# Start ADS1115
ads = ADS1115(i2c)
ads.gain = 1

# ADS1115 A0
channel = AnalogIn(ads, ads1x15.Pin.A0)


def get_mq135_voltage():

    ads_voltage = channel.voltage

    # Undo 10k / 15k voltage divider
    sensor_voltage = ads_voltage / 0.6

    return sensor_voltage
