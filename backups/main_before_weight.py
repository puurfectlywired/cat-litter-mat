
"""Smart Litter Mat - MQ137 monitoring with Firebase Firestore."""

import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from ammonia_monitor import (
    load_calibration,
    get_status,
    calibrate_clean,
    CALIBRATION_TIME,
)

from led_status import (
    set_normal,
    set_ammonia_alert,
    start_fault,
    led_off,
)

from fan_control import start_fan_control
from firebase_client import FirestoreLink


# ==========================================
# SETTINGS
# ==========================================

MONITOR_INTERVAL = 5

# Thread synchronization
sensor_lock = threading.Lock()
calibration_lock = threading.Lock()

calibration_active = threading.Event()
calibrated = threading.Event()
stop_event = threading.Event()

# Firebase connection
link = None

# Calibration thread
calibration_worker = None


# ==========================================
# TIME
# ==========================================

def now():
    return datetime.now(timezone.utc).isoformat()


# ==========================================
# AMMONIA CALIBRATION
# ==========================================

def run_calibration(command_ref):
    """
    Calibrate the MQ137 after the user confirms
    that the litter box has been cleaned.
    """

    print("\nStarting MQ137 calibration...", flush=True)

    try:
        # Prevent sensor readings during calibration
        with sensor_lock:
            baseline = calibrate_clean()

        calibrated.set()

        print(
            f"Calibration complete. Baseline: {baseline:.3f} V",
            flush=True,
        )

        # Update Firebase
        link.publish(
            status="checking",
            calibration_status="complete",
            baseline=round(baseline, 3),
            calibration_completed_at=now(),
            alert_active=False,
            message="Calibration complete. Checking ammonia levels.",
        )

        # Acknowledge the app command
        link.command_result(
            command_ref,
            status="completed",
            baseline_voltage=round(baseline, 3),
            response="Calibration completed successfully.",
        )

    except Exception as exc:

        calibrated.clear()

        print(f"Calibration failed: {exc}", flush=True)

        start_fault()

        link.publish(
            status="error",
            calibration_status="error",
            alert_active=False,
            message="Calibration failed. Check Raspberry Pi logs.",
        )

        link.command_result(
            command_ref,
            status="failed",
            response="Calibration failed. Check Raspberry Pi logs.",
        )

    finally:
        calibration_active.clear()


# ==========================================
# FIREBASE COMMAND HANDLER
# ==========================================

def handle_command(command_ref, data):
    """
    Handle commands received from the Flutter app
    through Cloud Firestore.
    """

    global calibration_worker

    command = data.get("command")

    print(f"Firebase command received: {command}", flush=True)

    if command != "litter_cleaned":

        link.command_result(
            command_ref,
            status="failed",
            response="Unknown ammonia command.",
        )
        return

    with calibration_lock:

        # Do not allow overlapping calibrations
        if stop_event.is_set() or calibration_active.is_set():

            link.command_result(
                command_ref,
                status="failed",
                response="Device stopping or calibration already running.",
            )
            return

        calibration_active.set()

        # Wait until any current reading has finished
        with sensor_lock:

            print(
                "Litter cleaned command received. Recalibrating...",
                flush=True,
            )

            link.publish(
                status="calibrating",
                calibration_status="in_progress",
                calibration_started_at=now(),
                calibration_duration_seconds=CALIBRATION_TIME,
                calibration_completed_at=None,
                alert_active=False,
                voltage=None,
                average=None,
                percent_increase=None,
                reading_at=None,
                sensor_status=None,
                message="Calibrating MQ137 with clean litter.",
            )

        link.command_result(
            command_ref,
            status="in_progress",
            response="MQ137 calibration started.",
        )

        # Run calibration without blocking Firestore
        calibration_worker = threading.Thread(
            target=run_calibration,
            args=(command_ref,),
            daemon=True,
        )

        calibration_worker.start()


# ==========================================
# MQ137 MONITORING
# ==========================================

def monitor_ammonia():
    """
    Read MQ137 sensor data and publish the latest
    reading and status to Firebase.
    """

    previous_status = None

    print("MQ137 monitoring thread started.", flush=True)

    while not stop_event.is_set():

        # Do not read during calibration
        if calibration_active.is_set():

            previous_status = None
            stop_event.wait(MONITOR_INTERVAL)
            continue

        # Wait until the first calibration exists
        if not calibrated.is_set():

            previous_status = None
            stop_event.wait(MONITOR_INTERVAL)
            continue

        try:

            with sensor_lock:

                # Calibration may have started while waiting
                if calibration_active.is_set():
                    continue

                reading = get_status()

                raw_status = reading["status"]

                if raw_status not in ("CLEAN", "DIRTY"):
                    raise ValueError(
                        f"Unexpected MQ137 status: {raw_status}"
                    )

                # Convert sensor status into app status
                if raw_status == "DIRTY":
                    status = "elevated"
                else:
                    status = "normal"

                # ==================================
                # RGB LED STATUS
                # ==================================

                if status != previous_status:

                    if status == "elevated":
                       set_ammonia_alert()
                       print("LED Status: Elevated (RED)", flush=True)

                else:
                    set_normal()
                    print("LED Status: Normal (GREEN)", flush=True)

                previous_status = status
              

                # ==================================
                # FIREBASE UPDATE
                # ==================================

                link.publish(
                    status=status,
                    sensor_status=raw_status,

                    voltage=round(reading["voltage"], 3),
                    average=round(reading["average"], 3),
                    baseline=round(reading["baseline"], 3),
                    threshold=round(reading["threshold"], 3),
                    percent_increase=round(
                        reading["percent_increase"], 3
                    ),

                    reading_at=now(),
                    calibration_status="complete",
                    alert_active=(status == "elevated"),

                    message=(
                        "Elevated ammonia detected. Clean litter box."
                        if status == "elevated"
                        else "Ammonia level normal."
                    ),
                )

                print(
                    f"MQ137: {reading['voltage']:.3f} V | "
                    f"Average: {reading['average']:.3f} V | "
                    f"Status: {status.upper()}",
                    flush=True,
                )

        except Exception as exc:

            print(f"MQ137 monitoring error: {exc}", flush=True)

            previous_status = None

            start_fault()
            print("LED Status: FLASHING RED - Sensor error", flush=True)
            link.publish(
                status="error",
                voltage=None,
                average=None,
                reading_at=None,
                sensor_status=None,
                message="MQ137 sensor error. Check Raspberry Pi logs.",
            )

        stop_event.wait(MONITOR_INTERVAL)

    print("MQ137 monitoring stopped.", flush=True)


# ==========================================
# MAIN PROGRAM
# ==========================================

def main():

    global link

    # Use project directory for calibration files
    os.chdir(Path(__file__).resolve().parent)

    print("=" * 45)
    print("SMART LITTER MAT")
    print("MQ137 + FIREBASE FIRESTORE")
    print("=" * 45)

    # ==================================
    # LOAD CALIBRATION
    # ==================================

    if load_calibration():

        calibrated.set()

        print("Saved MQ137 calibration loaded.", flush=True)

        initial_status = "checking"
        calibration_status = "complete"

    else:

        print(
            "No saved calibration. Waiting for calibration command.",
            flush=True,
        )

        initial_status = "uncalibrated"
        calibration_status = "required"

    # ==================================
    # FIREBASE
    # ==================================

    link = FirestoreLink(handle_command)

    link.publish(
        status=initial_status,
        calibration_status=calibration_status,
        voltage=None,
        average=None,
        baseline=None,
        threshold=None,
        percent_increase=None,
        sensor_status=None,
        reading_at=None,
        alert_active=False,
        message="Smart Litter Mat starting.",
    )

    # ==================================
    # FAN CONTROL
    # ==================================

    fan_stop, fan_thread = start_fan_control()

    # ==================================
    # MONITORING THREAD
    # ==================================

    monitor_thread = threading.Thread(
        target=monitor_ammonia,
        daemon=True,
    )

    try:

        # Start Firebase communication
        link.start()

        # Start sensor monitoring
        monitor_thread.start()

        print("\nSystem running.", flush=True)
        print("Firebase device: mat001", flush=True)
        print("MQ137 monitoring every 5 seconds.", flush=True)
        print("Press Ctrl+C to stop.\n", flush=True)

        while not stop_event.wait(1):
            pass

    except KeyboardInterrupt:

        print("\nStopping Smart Litter Mat...", flush=True)

    finally:

        stop_event.set()

        # Wait for calibration to finish safely
        with calibration_lock:
            worker = calibration_worker

        if worker is not None and worker.is_alive():
            print(
                "Waiting for active calibration to finish...",
                flush=True,
            )
            worker.join()

        if monitor_thread.is_alive():
            monitor_thread.join()

        # Stop fan
        fan_stop.set()
        fan_thread.join()

        # Publish offline status
        link.publish(
            status="offline",
            alert_active=False,
            message="Smart Litter Mat stopped.",
        )

        # Stop Firebase connection
        link.close()

        # Turn off LED
        led_off()

        print("Smart Litter Mat stopped.", flush=True)


if __name__ == "__main__":
    main()
