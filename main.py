
"""Smart Litter Mat - MQ137 monitoring with Firebase Firestore."""

import os
import signal
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

from ammonia_monitor import (
    load_calibration,
    get_status,
    calibrate_clean,
    CALIBRATION_TIME,
    is_dirty,
)

from led_status import (
    set_normal,
    set_ammonia_alert,
    start_fault,
    led_off,
)

from fan_control import start_fan_control
from weight_monitor import WeightMonitor
from firebase_client import FirestoreLink
import firebase_beacon_pairing as pairing
from config import ACTIVE_USER_UID, AMMONIA_WARMUP_SECONDS, SYNC_INTERVAL, DIRTY_PERCENT_INCREASE
from visit_tracker import VisitTracker
from visit_camera import camera_worker


# ==========================================
# SETTINGS
# ==========================================

MONITOR_INTERVAL = SYNC_INTERVAL

boot_time = time.monotonic()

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
        remaining = max(0, AMMONIA_WARMUP_SECONDS - (time.monotonic() - boot_time))
        if remaining:
            link.publish(status="warming_up", calibration_status="warming_up",
                         warmup_remaining_seconds=round(remaining),
                         message="MQ137 warming up before clean calibration.")
            if stop_event.wait(remaining):
                raise RuntimeError("Shutdown during warmup")
        link.publish(status="calibrating", calibration_status="in_progress",
                     calibration_started_at=now(), warmup_remaining_seconds=0)
        with sensor_lock:
            baseline = calibrate_clean(stop_event)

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

        # A failed calibration must not discard a previously valid
        # baseline or clear the saved dirty-litter warning.
        print(f"Calibration failed: {exc}", flush=True)

        start_fault()

        warning_active = is_dirty()
        link.publish(
            status="elevated" if warning_active else "error",
            calibration_status="error",
            alert_active=warning_active,
            message=(
                "Calibration failed. Litter still needs cleaning."
                if warning_active
                else "Calibration failed. Check Raspberry Pi logs."
            ),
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

    if command_ref.path == f"users/{ACTIVE_USER_UID}/commands/ble":
        if stop_event.is_set():
            pairing.save_if_current(command_ref, data["request_id"], status="failed", response="Device stopping.")
            return
        try:
            pairing.handle_command(command_ref, data)
        except Exception as exc:
            print(f"BLE command failed: {exc}", flush=True)
            pairing.clear_candidate()
            from led_status import end_bluetooth_pairing
            end_bluetooth_pairing()
            pairing.save_if_current(command_ref, data["request_id"], status="failed", response=str(exc))
        return

    if command not in {"litter_cleaned", "initial_calibration", "recalibrate"}:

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
                calibration_started_at=None,
                calibration_duration_seconds=CALIBRATION_TIME,
                warmup_remaining_seconds=max(0, round(AMMONIA_WARMUP_SECONDS - (time.monotonic() - boot_time))),
                calibration_completed_at=None,
                # Keep the existing warning during recalibration.
                alert_active=is_dirty(),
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
            calibration_duration_seconds=CALIBRATION_TIME,
            response="MQ137 calibration requested. Warmup may be required.",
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

        if time.monotonic() - boot_time < AMMONIA_WARMUP_SECONDS:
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
                # Sensor errors must not silently clear a cleaning warning.
                alert_active=is_dirty(),
                voltage=None,
                average=None,
                reading_at=None,
                sensor_status=None,
                message=(
                    "MQ137 sensor error. Litter still needs cleaning."
                    if is_dirty()
                    else "MQ137 sensor error. Check Raspberry Pi logs."
                ),
            )

        stop_event.wait(MONITOR_INTERVAL)

    print("MQ137 monitoring stopped.", flush=True)


# ==========================================
# WEIGHT MONITORING (HX711)
# ==========================================

def publish_live_weight(weight_lb, state):
    """Publish live weight; no visit is created here."""
    link.publish(
        weight_lb=round(weight_lb, 2) if weight_lb is not None else None,
        weight_state=state,
        weight_reading_at=now(),
        weight_unit="lb",
    )


def publish_stable_weight(weight_lb):
    link.publish(weight_last_stable_lb=round(weight_lb, 2), weight_last_stable_at=now())


# ==========================================
# GRACEFUL SYSTEM SHUTDOWN
# ==========================================

def handle_shutdown_signal(signum, frame):
    """Ask the main loop to exit so its existing finally block runs."""
    print("\nShutdown requested. Stopping Smart Litter Mat safely...", flush=True)
    stop_event.set()


# ==========================================
# MAIN PROGRAM
# ==========================================

def main():

    global link

    # systemd sends SIGTERM when the service or Pi shuts down.
    # Keep Ctrl+C handling unchanged for manual testing.
    signal.signal(signal.SIGTERM, handle_shutdown_signal)

    # Use project directory for calibration files
    os.chdir(Path(__file__).resolve().parent)

    print("=" * 45)
    print("SMART LITTER MAT")
    print("MQ137 + HX711 + BLE + FIREBASE FIRESTORE")
    print("=" * 45)

    # ==================================
    # LOAD CALIBRATION
    # ==================================

    if load_calibration():

        calibrated.set()

        print("Saved MQ137 calibration loaded.", flush=True)

        # The warning state was restored by load_calibration().
        if is_dirty():
            print("MQ137: Saved dirty-litter warning restored.", flush=True)

        initial_status = "elevated" if is_dirty() else "checking"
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

    tracker = VisitTracker()
    link = FirestoreLink(handle_command)

    link.publish(
        status=initial_status,
        calibration_status=calibration_status,
        calibration_duration_seconds=CALIBRATION_TIME,
        calibration_started_at=None,
        alert_threshold_percent=DIRTY_PERCENT_INCREASE,
        voltage=None,
        average=None,
        baseline=None,
        threshold=None,
        percent_increase=None,
        sensor_status=None,
        reading_at=None,
        alert_active=is_dirty(),
        message=(
            "Litter needs cleaning. MQ137 is starting."
            if is_dirty()
            else "Smart Litter Mat starting."
        ),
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

    weight_monitor = WeightMonitor(
        on_live=publish_live_weight,
        on_stable=publish_stable_weight,
        stop_event=stop_event,
        on_start=tracker.start, on_end=tracker.end,
        on_sample=tracker.sample, on_abort=tracker.abort,
    )
    weight_thread = threading.Thread(
        target=weight_monitor.run,
        daemon=True,
    )

    camera_thread = threading.Thread(target=camera_worker, args=(tracker,stop_event), daemon=True)

    try:

        # Start Firebase communication
        link.start()

        # Start sensor monitoring
        monitor_thread.start()
        weight_thread.start()
        camera_thread.start()

        print("\nSystem running.", flush=True)
        print("Firebase device: mat001", flush=True)
        print("MQ137 monitoring every 5 seconds.", flush=True)
        print("HX711 weight monitoring active (live weight in Firebase).", flush=True)
        print("Visit identification active for Okja, Kujza and Zeusu.", flush=True)
        print("Press Ctrl+C to stop.\n", flush=True)

        while not stop_event.wait(1):
            pairing.expire_candidate()

    except KeyboardInterrupt:

        print("\nStopping Smart Litter Mat...", flush=True)

    finally:

        stop_event.set()
        if weight_thread.is_alive():
            weight_thread.join(timeout=3)
        if weight_thread.is_alive():
            weight_monitor.stop()
            weight_thread.join(timeout=3)

        if camera_thread.is_alive():
            camera_thread.join(timeout=15)
        tracker.abort()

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
            # Keep the saved cleaning warning even while the Pi is offline.
            alert_active=is_dirty(),
            message=(
                "Smart Litter Mat stopped. Litter still needs cleaning."
                if is_dirty()
                else "Smart Litter Mat stopped."
            ),
        )

        # Stop Firebase connection
        link.close()
        pairing.shutdown()

        # Turn off LED
        led_off()

        print("Smart Litter Mat stopped.", flush=True)


if __name__ == "__main__":
    main()
