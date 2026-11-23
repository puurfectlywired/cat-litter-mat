import time
import json
from collections import deque

import board
import busio

from adafruit_ads1x15 import ADS1115, AnalogIn, ads1x15


# ============================================================
# SETTINGS
# ============================================================

from config import (CALIBRATION_TIME, CALIBRATION_INTERVAL, AVERAGE_COUNT,
                    DIRTY_PERCENT_INCREASE, REQUIRED_HIGH_READINGS, ACTIVE_USER_UID)
import math
import os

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

def save_calibration(baseline=None, latched=None):
    """Persist the clean baseline and dirty state across restarts."""

    baseline = clean_baseline if baseline is None else baseline
    latched = dirty_latched if latched is None else latched

    if baseline is None:
        return

    data = {
        "clean_baseline": baseline,
        "dirty_latched": bool(latched),
        "dirty_percent_increase": DIRTY_PERCENT_INCREASE,
        "calibration_seconds": CALIBRATION_TIME,
        "user_uid": ACTIVE_USER_UID
    }

    with open(
        CALIBRATION_FILE + ".tmp",
        "w"
    ) as file:

        json.dump(
            data,
            file,
            indent=4
        )
    os.replace(CALIBRATION_FILE + ".tmp", CALIBRATION_FILE)


def load_calibration():
    """
    Load previously saved clean baseline.

    Returns True if calibration was found.
    """

    global clean_baseline, dirty_latched, high_count

    try:

        with open(
            CALIBRATION_FILE,
            "r"
        ) as file:

            data = json.load(file)

        baseline = float(data["clean_baseline"])
        if (data.get("calibration_seconds") != CALIBRATION_TIME
                or data.get("user_uid") != ACTIVE_USER_UID
                or not math.isfinite(baseline) or baseline <= 0):
            raise ValueError("Calibration missing, invalid or from older settings/account")
        # Older calibration files do not contain this field.
        saved_latched = data.get("dirty_latched", False)
        if not isinstance(saved_latched, bool):
            raise ValueError("Invalid saved dirty-litter state")

        clean_baseline = baseline
        dirty_latched = saved_latched
        high_count = 0
        samples.clear()

        print(
            f"Loaded MQ137 clean baseline: "
            f"{clean_baseline:.3f} V"
        )

        return True

    except (
        FileNotFoundError,
        KeyError,
        json.JSONDecodeError, ValueError, TypeError
    ):

        print(
            "No saved MQ137 calibration found."
        )

        return False


# ============================================================
# CLEAN CALIBRATION
# ============================================================

def calibrate_clean(stop_event=None):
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

    start_time = time.monotonic()

    while (
        time.monotonic() - start_time
        < CALIBRATION_TIME
    ):

        voltage = read_mq137()

        if not math.isfinite(voltage) or voltage <= 0:
            raise ValueError("Invalid MQ137 voltage")
        readings.append(voltage)

        remaining = (
            CALIBRATION_TIME
            - (time.monotonic() - start_time)
        )

        print(
            f"MQ137: {voltage:.3f} V | "
            f"{remaining / 60:.1f} min remaining"
        )

        if stop_event is not None:
            if stop_event.wait(CALIBRATION_INTERVAL):
                raise RuntimeError("Calibration cancelled by shutdown")
        else:
            time.sleep(CALIBRATION_INTERVAL)


    # Calculate the new baseline, but do not clear the old
    # dirty state until the successful result is saved.
    new_baseline = sum(readings) / len(readings)

    # Save atomically. If this fails, the previous in-memory
    # baseline and dirty state are left unchanged.
    save_calibration(baseline=new_baseline, latched=False)

    clean_baseline = new_baseline
    dirty_latched = False
    high_count = 0
    samples.clear()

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

    if not math.isfinite(voltage) or voltage <= 0:
        raise ValueError("Invalid MQ137 voltage")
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
        if percent_increase >= DIRTY_PERCENT_INCREASE:
            high_count += 1
        else:
            high_count = 0

        if high_count >= REQUIRED_HIGH_READINGS:
            # Latch once and save immediately so a Pi restart
            # does not automatically clear the cleaning warning.
            dirty_latched = True
            save_calibration()
            print(
                "MQ137: Litter needs cleaning; warning latched "
                "until successful clean calibration.",
                flush=True,
            )

    # Do not reset dirty_latched when voltage falls.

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
