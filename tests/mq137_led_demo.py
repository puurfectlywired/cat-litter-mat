import time
import csv
from datetime import datetime
from collections import deque

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15

# Import LED control functions from our separate LED status file.
# These functions control the RGB status LED on the litter mat.
from led_status import (
    led_off,
    set_normal,
    set_ammonia_alert
)


# ============================================================
# SETTINGS
# ============================================================

# The first phase measures the MQ137 sensor for 5 minutes
# while the clean litter box is in position.
# These readings are used to create the clean-air baseline.
CALIBRATION_TIME = 5 * 60

# Take one reading every 5 seconds during calibration.
CALIBRATION_INTERVAL = 5

# During the dirty-litter test, take a reading every 2 seconds.
MONITOR_INTERVAL = 2

# Number of recent readings used to calculate a moving average.
# Averaging helps smooth out small sensor fluctuations and noise.
AVERAGE_COUNT = 10

# From our previous testing:
# clean litter was approximately 1.05 V
# dirty litter was approximately 1.16 V
#
# Instead of using one fixed voltage for every environment,
# the program creates a threshold based on the current clean
# baseline. An increase of 0.06 V above the baseline is treated
# as a possible ammonia increase.
ALERT_INCREASE = 0.06

# The sensor average must remain above the threshold for
# 5 readings in a row before the system changes to DIRTY.
# This prevents one random high reading from causing an alert.
REQUIRED_HIGH_READINGS = 5

# CSV file used to store all sensor readings from this test.
# A new filename is used so previous test results are not overwritten.
FILENAME = "mq137_led_demo_run2.csv"


# ============================================================
# ADS1115 / MQ137 SETUP
# ============================================================

# Create the I2C connection between the Raspberry Pi
# and the ADS1115 analog-to-digital converter.
#
# The ADS1115 is required because the Raspberry Pi cannot
# directly read analog voltages.
i2c = busio.I2C(board.SCL, board.SDA)

# Create the ADS1115 object using the I2C connection.
ads = ADS1115(i2c)

# Set the ADS1115 gain.
# Gain = 1 allows the ADC to measure the voltage range needed
# for our MQ137 voltage-divider output.
ads.gain = 1

# Read the MQ137 analog signal from channel A0 of the ADS1115.
channel = AnalogIn(ads, ads1x15.Pin.A0)


def read_mq137():
    """
    Reads the MQ137 sensor voltage.

    The ADS1115 measures the voltage after the voltage divider.
    The original MQ137 voltage is then calculated from the
    measured ADS1115 voltage.
    """

    # Voltage measured directly by the ADS1115.
    ads_voltage = channel.voltage

    # Our 10 kΩ / 15 kΩ voltage divider reduces the MQ137
    # output to approximately 60% of its original voltage.
    #
    # Dividing the measured voltage by 0.6 estimates the
    # actual voltage being produced by the MQ137 sensor.
    mq137_voltage = ads_voltage / 0.6

    return ads_voltage, mq137_voltage


# ============================================================
# CSV LOGGER
# ============================================================

def log_reading(
    file,
    writer,
    phase,
    ads_voltage,
    mq137_voltage,
    baseline=None,
    threshold=None
):
    """
    Saves one sensor reading into the CSV file.

    The CSV stores:
    - date and time
    - current test phase/status
    - ADS1115 voltage
    - calculated MQ137 voltage
    - clean baseline
    - alert threshold
    """

    writer.writerow([
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        phase,
        round(ads_voltage, 4),
        round(mq137_voltage, 4),
        "" if baseline is None else round(baseline, 4),
        "" if threshold is None else round(threshold, 4)
    ])

    # Force the new row to be written to the SD card immediately.
    #
    # Without flush(), Python may temporarily keep data in memory.
    # If the Pi loses power during testing, recent readings could
    # otherwise be lost.
    file.flush()


# ============================================================
# PHASE 1 - 5-MINUTE CLEAN CALIBRATION
# ============================================================

def calibrate_clean(file, writer):
    """
    Measures the MQ137 sensor while clean litter is present.

    The average of all readings collected during the 5-minute
    period becomes the clean baseline.

    The ammonia alert threshold is then calculated as:

        clean baseline + 0.06 V
    """

    print()
    print("========================================")
    print("PHASE 1 - CLEAN LITTER CALIBRATION")
    print("========================================")
    print("Keep the CLEAN litter box in position.")
    print("Calibration time: 5 minutes")
    print()

    # Store all clean calibration readings here.
    readings = []

    # Record when calibration begins.
    start_time = time.time()

    # Continue collecting readings until 5 minutes have passed.
    while time.time() - start_time < CALIBRATION_TIME:

        # Read the current MQ137 sensor voltage.
        ads_voltage, mq137_voltage = read_mq137()

        # Save the MQ137 voltage so it can be averaged later.
        readings.append(mq137_voltage)

        # Calculate how much calibration time is left.
        remaining = CALIBRATION_TIME - (
            time.time() - start_time
        )

        # Display the live sensor reading and remaining time.
        print(
            f"MQ137: {mq137_voltage:.3f} V | "
            f"Calibration: {remaining / 60:.1f} min remaining"
        )

        # Save this calibration reading to the CSV file.
        log_reading(
            file,
            writer,
            "clean_calibration",
            ads_voltage,
            mq137_voltage
        )

        # Wait before taking the next calibration sample.
        time.sleep(CALIBRATION_INTERVAL)

    # Calculate the average clean MQ137 voltage.
    # This becomes the baseline for this environment.
    baseline = sum(readings) / len(readings)

    # Create the dirty-litter alert threshold.
    #
    # Example:
    # Clean baseline = 1.05 V
    # Threshold = 1.05 + 0.06 = 1.11 V
    threshold = baseline + ALERT_INCREASE

    print()
    print("========================================")
    print("CLEAN BASELINE COMPLETE")
    print("========================================")
    print(f"Clean baseline: {baseline:.3f} V")
    print(f"Dirty threshold: {threshold:.3f} V")
    print()
    print("LED = GREEN")
    print()

    # Green LED means the ammonia level is currently considered normal.
    set_normal()

    # Send the calculated baseline and threshold back to the main program
    # so they can be used during the dirty-litter test.
    return baseline, threshold


# ============================================================
# PHASE 2 - DIRTY LITTER MONITOR
# ============================================================

def monitor_dirty(file, writer, baseline, threshold):
    """
    Continuously monitors the MQ137 after the dirty litter box
    has been placed near the sensor.

    A moving average of the most recent sensor readings is used
    instead of reacting to a single reading.

    If the moving average stays above the alert threshold for
    several readings in a row, the system changes to DIRTY and
    turns the LED yellow.
    """

    print("Replace CLEAN litter with DIRTY litter.")
    print()

    # Pause the program until the user has physically replaced
    # the clean litter box with the dirty litter box.
    input(
        "Press ENTER when the dirty litter box "
        "is in position..."
    )

    print()
    print("========================================")
    print("PHASE 2 - DIRTY LITTER MONITOR")
    print("========================================")
    print(f"Clean baseline: {baseline:.3f} V")
    print(f"Alert threshold: {threshold:.3f} V")
    print()

    # Store only the most recent 10 readings.
    #
    # When a new reading is added after the deque is full,
    # the oldest reading is automatically removed.
    samples = deque(maxlen=AVERAGE_COUNT)

    # Counts how many readings in a row have remained
    # above the alert threshold.
    high_count = 0

    # Start the monitoring phase assuming the litter is clean.
    status = "CLEAN"

    # Continue monitoring until the user stops the program
    # with Ctrl+C.
    while True:

        # Read the latest MQ137 sensor value.
        ads_voltage, mq137_voltage = read_mq137()

        # Add the latest reading to the moving-average buffer.
        samples.append(mq137_voltage)

        # Calculate the average of the recent readings.
        average = sum(samples) / len(samples)

        # ----------------------------------------------------
        # THRESHOLD CHECK
        # ----------------------------------------------------

        # If the moving average is above the threshold,
        # count it as one high reading.
        if average >= threshold:
            high_count += 1

        # If the reading falls below the threshold,
        # reset the counter.
        #
        # This means the readings must remain above the
        # threshold continuously before an alert is triggered.
        else:
            high_count = 0

        # If the average has stayed above the threshold for
        # the required number of readings, classify it as DIRTY.
        if high_count >= REQUIRED_HIGH_READINGS:

            status = "DIRTY"

            # Yellow LED indicates elevated ammonia.
            set_ammonia_alert()

        else:

            status = "CLEAN"

            # Green LED indicates normal ammonia conditions.
            set_normal()

        # Display the current sensor information in the terminal.
        print(
            f"MQ137: {mq137_voltage:.3f} V | "
            f"Average: {average:.3f} V | "
            f"Threshold: {threshold:.3f} V | "
            f"Status: {status}"
        )

        # Save every reading during the dirty-litter monitoring phase.
        #
        # This allows us to graph and compare the clean and dirty
        # sensor behaviour later.
        log_reading(
            file,
            writer,
            status.lower(),
            ads_voltage,
            mq137_voltage,
            baseline,
            threshold
        )

        # Wait 2 seconds before taking the next reading.
        time.sleep(MONITOR_INTERVAL)


# ============================================================
# MAIN PROGRAM
# ============================================================

if __name__ == "__main__":

    print()
    print("SMART LITTER MAT - MQ137 LED DEMO")
    print("=================================")
    print()

    try:

        # Create a new CSV file for this test.
        #
        # "w" means write mode, so the file is created fresh
        # each time this program is run.
        with open(FILENAME, "w", newline="") as file:

            # Create the CSV writer.
            writer = csv.writer(file)

            # Create the column headings at the top of the CSV file.
            writer.writerow([
                "timestamp",
                "phase",
                "ads_voltage",
                "mq137_voltage",
                "clean_baseline",
                "alert_threshold"
            ])

            # Immediately save the headings to the SD card.
            file.flush()

            # ------------------------------------------------
            # PHASE 1
            # ------------------------------------------------
            # Run the 5-minute clean calibration.
            #
            # This returns the calculated clean baseline
            # and ammonia alert threshold.
            baseline, threshold = calibrate_clean(
                file,
                writer
            )

            # ------------------------------------------------
            # PHASE 2
            # ------------------------------------------------
            # Begin continuously monitoring the dirty litter.
            #
            # The baseline and threshold calculated during
            # calibration are passed into this function.
            monitor_dirty(
                file,
                writer,
                baseline,
                threshold
            )

    # Ctrl+C raises a KeyboardInterrupt.
    # Catching it allows the program to shut down cleanly
    except KeyboardInterrupt:

        print()
        print("Demo stopped.")

    finally:

        # Always turn the RGB LED off when the program finishes,
        # including when it is stopped with Ctrl+C.
        led_off()

        print("LED off.")
