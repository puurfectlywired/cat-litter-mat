import time
import csv
from datetime import datetime

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15


# ----------------------------------------
# ADS1115 SETUP
# ----------------------------------------

i2c = busio.I2C(board.SCL, board.SDA)

ads = ADS1115(i2c)
ads.gain = 1

channel = AnalogIn(ads, ads1x15.Pin.A0)


# ----------------------------------------
# TEST SETTINGS
# ----------------------------------------

SETTLING_TIME = 15 * 60       # 30 minutes
TEST_DURATION = 90 * 60       # 90 minutes
SAMPLE_INTERVAL = 60          # 1 minute

FILENAME = "mq137_clean_litter_20261029.csv"


# ----------------------------------------
# SENSOR READING
# ----------------------------------------

def read_mq137():

    raw_adc = channel.value
    ads_voltage = channel.voltage

    # 10k / 15k voltage divider
    # ADS1115 sees 60% of MQ137 AO voltage
    mq137_voltage = ads_voltage / 0.6

    return raw_adc, ads_voltage, mq137_voltage


# ----------------------------------------
# SETTLING PERIOD
# ----------------------------------------

print("MQ137 Clean Litter Test")
print("-----------------------")
print()
print("Phase 1: Sensor settling")
print("Settling time: 30 minutes")
print()

settle_start = time.time()

try:

    while (time.time() - settle_start) < SETTLING_TIME:

        raw, ads_voltage, mq137_voltage = read_mq137()

        remaining = SETTLING_TIME - (time.time() - settle_start)
        remaining_minutes = remaining / 60

        print(
            f"Settling | "
            f"MQ137: {mq137_voltage:.3f} V | "
            f"{remaining_minutes:.1f} min remaining"
        )

        time.sleep(60)


    # ----------------------------------------
    # CLEAN LITTER LOGGING
    # ----------------------------------------

    print()
    print("Phase 2: Clean litter baseline logging")
    print("Logging for 90 minutes")
    print(f"Saving to: {FILENAME}")
    print()

    test_start = time.time()

    with open(FILENAME, "w", newline="") as file:

        writer = csv.writer(file)

        writer.writerow([
            "timestamp",
            "elapsed_minutes",
            "raw_adc",
            "ads_voltage",
            "mq137_voltage"
        ])

        while (time.time() - test_start) < TEST_DURATION:

            raw, ads_voltage, mq137_voltage = read_mq137()

            elapsed_minutes = (
                time.time() - test_start
            ) / 60

            timestamp = datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            )

            writer.writerow([
                timestamp,
                round(elapsed_minutes, 2),
                raw,
                round(ads_voltage, 4),
                round(mq137_voltage, 4)
            ])

            file.flush()

            print(
                f"{timestamp} | "
                f"{elapsed_minutes:6.1f} min | "
                f"ADC: {raw:6d} | "
                f"ADS: {ads_voltage:.3f} V | "
                f"MQ137: {mq137_voltage:.3f} V"
            )

            time.sleep(SAMPLE_INTERVAL)


except KeyboardInterrupt:

    print("\nTest stopped manually.")


print()
print("Clean litter test finished.")
