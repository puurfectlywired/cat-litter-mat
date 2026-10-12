import time
import csv
from datetime import datetime

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15


# -----------------------------
# ADS1115 setup
# -----------------------------

i2c = busio.I2C(board.SCL, board.SDA)

ads = ADS1115(i2c)
ads.gain = 1

channel = AnalogIn(ads, ads1x15.Pin.A0)


# -----------------------------
# Test settings
# -----------------------------

SAMPLE_INTERVAL = 300       # seconds
TEST_DURATION = 24 * 60 * 60   # 24 hours

filename = "mq137_24hr_burnin.csv"


print("MQ137 48-Hour Burn-In Test")
print("--------------------------")
print(f"Logging to: {filename}")
print("Sample interval: 60 seconds")
print("Test duration: 48 hours")
print()


start_time = time.time()


with open(filename, "a", newline="") as file:

    writer = csv.writer(file)

    # Write header if file is empty
    if file.tell() == 0:
        writer.writerow([
            "timestamp",
            "elapsed_hours",
            "raw_adc",
            "ads_voltage",
            "mq137_voltage"
        ])

    try:

        while (time.time() - start_time) < TEST_DURATION:

            raw = channel.value
            ads_voltage = channel.voltage

            # 10k / 15k voltage divider
            # ADS sees 60% of MQ137 AO voltage
            mq137_voltage = ads_voltage / 0.6

            elapsed_hours = (time.time() - start_time) / 3600

            timestamp = datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            writer.writerow([
                timestamp,
                round(elapsed_hours, 3),
                raw,
                round(ads_voltage, 4),
                round(mq137_voltage, 4)
            ])

            # Make sure reading is actually written to disk
            file.flush()

            print(
                f"{timestamp} | "
                f"{elapsed_hours:6.2f} hr | "
                f"ADC: {raw:6d} | "
                f"ADS: {ads_voltage:.3f} V | "
                f"MQ137: {mq137_voltage:.3f} V"
            )

            time.sleep(SAMPLE_INTERVAL)


    except KeyboardInterrupt:

        print("\nTest stopped manually.")


print("\nBurn-in logging finished.")
