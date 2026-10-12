import time
import json
from collections import deque

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15


# ============================================================
# SETTINGS
# ============================================================

# Clean calibration
CALIBRATION_TIME = 5 * 60       # 5 minutes
CALIBRATION_INTERVAL = 5        # sample every 5 seconds

# Normal monitoring
AVERAGE_COUNT = 10

# PROVISIONAL:
# Our first clean/dirty testing showed roughly a 10% increase.
# We will update this after more testing.
DIRTY_PERCENT_INCREASE = 10.0

# Reading must remain elevated for several consecutive checks.
REQUIRED_HIGH_READINGS = 5

# Saved calibration information
CALIBRATION_FILE = "mq137_calibration.json"


# ============================================================
# ADS1115 / MQ137 SETUP
# ============================================================

i2c = busio.I2C(board.SCL, board.SDA)

ads = ADS1115(i2c)
ads.gain = 1

channel = AnalogIn(
    ads,
    ads1x15.Pin.A0
)


# ============================================================
# INTERNAL STATE
# ============================================================

clean_baseline = None

samples = deque(
    maxlen=AVERAGE_COUNT
)

high_count = 0

dirty_latched = False


# ============================================================
# SENSOR READING
# ============================================================

def read_mq137():
    """
    Read MQ137 analog voltage.

    Returns:
        mq137_voltage
    """

    ads_voltage = channel.voltage

    # 10k / 15k voltage divider:
    #
    # Vout = Vin * 15 / (10 + 15)
    # Vout = Vin * 0.6
    #
    # Therefore:
    #
    # Vin = Vout / 0.6

    mq137_voltage = ads_voltage / 0.6

    return mq137_voltage


# ============================================================
# SAVE / LOAD CALIBRATION
# ============================================================

def save_calibration():
    """
    Save clean baseline so it survives program restarts.
    """

    if clean_baseline is None:
        return

    data = {
        "clean_baseline": clean_baseline,
        "dirty_percent_increase": DIRTY_PERCENT_INCREASE
    }

    with open(
        CALIBRATION_FILE,
        "w"
    ) as file:

        json.dump(
            data,
            file,
            indent=4
        )


def load_calibration():
    """
    Load previously saved clean baseline.

    Returns True if calibration was found.
    """

    global clean_baseline

    try:

        with open(
            CALIBRATION_FILE,
            "r"
        ) as file:

            data = json.load(file)

        clean_baseline = data[
            "clean_baseline"
        ]

        print(
            f"Loaded MQ137 clean baseline: "
            f"{clean_baseline:.3f} V"
        )

        return True

    except (
        FileNotFoundError,
        KeyError,
        json.JSONDecodeError
    ):

        print(
            "No saved MQ137 calibration found."
        )

        return False


# ============================================================
# CLEAN CALIBRATION
# ============================================================

def calibrate_clean():
    """
    Establish a clean-litter baseline.

    The litter box should be clean and in its normal position
    while this function is running.
    """

    global clean_baseline
    global dirty_latched
    global high_count

    print()
    print("========================================")
    print("MQ137 CLEAN CALIBRATION")
    print("========================================")
    print()
    print(
        "Keep the clean litter box in its "
        "normal position."
    )
    print(
        f"Calibration time: "
        f"{CALIBRATION_TIME / 60:.0f} minutes"
    )
    print()

    readings = []

    start_time = time.time()

    while (
        time.time() - start_time
        < CALIBRATION_TIME
    ):

        voltage = read_mq137()

        readings.append(voltage)

        remaining = (
            CALIBRATION_TIME
            - (time.time() - start_time)
        )

        print(
            f"MQ137: {voltage:.3f} V | "
            f"{remaining / 60:.1f} min remaining"
        )

        time.sleep(
            CALIBRATION_INTERVAL
        )


    # Average the clean-litter readings.
    clean_baseline = (
        sum(readings)
        / len(readings)
    )

    # Cleaning/recalibration resets
    # the previous dirty condition.
    dirty_latched = False
    high_count = 0

    samples.clear()

    save_calibration()

    print()
    print("Calibration complete.")
    print(
        f"Clean baseline: "
        f"{clean_baseline:.3f} V"
    )

    print(
        f"Current alert increase: "
        f"{DIRTY_PERCENT_INCREASE:.1f}%"
    )

    print(
        f"Approx. alert voltage: "
        f"{get_threshold_voltage():.3f} V"
    )

    print()

    return clean_baseline


# ============================================================
# THRESHOLD
# ============================================================

def get_threshold_voltage():
    """
    Calculate the current dirty threshold from
    the stored clean baseline.
    """

    if clean_baseline is None:
        return None

    multiplier = (
        1
        + DIRTY_PERCENT_INCREASE / 100
    )

    return (
        clean_baseline
        * multiplier
    )


# ============================================================
# NORMAL MONITORING
# ============================================================

def get_status():
    """
    Take one MQ137 reading and update the ammonia status.

    Returns a dictionary containing:
        voltage
        average
        baseline
        percent_increase
        threshold
        status
    """

    global high_count
    global dirty_latched

    if clean_baseline is None:

        raise RuntimeError(
            "MQ137 has not been calibrated."
        )


    voltage = read_mq137()

    samples.append(voltage)

    average = (
        sum(samples)
        / len(samples)
    )


    # ----------------------------------------
    # CHANGE FROM CLEAN BASELINE
    # ----------------------------------------

    percent_increase = (
        (
            average
            - clean_baseline
        )
        / clean_baseline
    ) * 100


    # ----------------------------------------
    # DIRTY DETECTION
    # ----------------------------------------

    if not dirty_latched:

        if (
            percent_increase
            >= DIRTY_PERCENT_INCREASE
        ):

            high_count += 1

        else:

            high_count = 0


        if (
            high_count
            >= REQUIRED_HIGH_READINGS
        ):

            dirty_latched = True


    # ----------------------------------------
    # STATUS
    # ----------------------------------------

    if dirty_latched:

        status = "DIRTY"

    else:

        status = "CLEAN"


    return {
        "voltage": voltage,
        "average": average,
        "baseline": clean_baseline,
        "percent_increase": percent_increase,
        "threshold": get_threshold_voltage(),
        "status": status
    }


# ============================================================
# LITTER CLEANED
# ============================================================

def mark_litter_cleaned():
    """
    Called after the owner cleans the litter box.

    Eventually the Flutter app's "Litter Cleaned"
    button will trigger this process.
    """

    print()
    print("Litter cleaned.")
    print("Starting new clean calibration...")
    print()

    return calibrate_clean()


# ============================================================
# CHECK DIRTY STATE
# ============================================================

def is_dirty():
    """
    Return whether a dirty-litter condition
    has been latched.
    """

    return dirty_latched
