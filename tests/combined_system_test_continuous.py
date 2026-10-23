#!/usr/bin/env python3

"""
Smart Litter Mat - Combined Hardware Test

Runs these systems at the same time:
    - HX711 + four load cells
    - MQ137 through ADS1115
    - RGB status LED
    - 5 V fan on GPIO13

IMPORTANT:
    1. Leave the scale EMPTY when starting this script.
    2. The HX711 uses the already-tested endail/hx711 C++ program.
    3. MQ137 calibration/threshold logic is NOT used here.
       The sensor voltage is read continuously for a simple hardware test.
    4. The old HX711 offset (-35312) is used only to get readings started.
       This script performs a fresh SOFTWARE TARE at startup by measuring
       the empty scale and subtracting that value from future readings.
    5. For this combined power/system test, the fan is kept ON continuously.
       Press Ctrl+C to stop everything cleanly.

Run from ~/cat-litter-mat with:
    sudo -E ~/yolo-cat-env/bin/python3 combined_system_test.py
"""

import os
import re
import statistics
import subprocess
import threading
import time
from collections import deque

from gpiozero import DigitalOutputDevice

from ammonia_monitor import read_mq137

from led_status import (
    led_off,
    set_normal,
    set_ammonia_alert,
    start_fault,
)

HX711_DATA_PIN = 5
HX711_CLOCK_PIN = 6
HX711_REFERENCE_UNIT = -331
HX711_OLD_OFFSET = -35312
HX711_PROGRAM = "/home/catslife/hx711/bin/simplehx711test"

TARE_SAMPLE_COUNT = 15
TARE_TIMEOUT_SECONDS = 20
WEIGHT_HISTORY = 5
ZERO_DEADBAND_G = 5.0
DISPLAY_INTERVAL = 2.0
GRAMS_PER_LB = 453.59237

FAN_PIN = 13


class HX711Reader:
    def __init__(self):
        self.process = None
        self.thread = None
        self.stop_event = threading.Event()
        self.readings = deque(maxlen=50)
        self.display_history = deque(maxlen=WEIGHT_HISTORY)
        self.tare_grams = 0.0
        self.lock = threading.Lock()

    def start(self):
        if not os.path.exists(HX711_PROGRAM):
            raise FileNotFoundError(
                f"HX711 program not found: {HX711_PROGRAM}"
            )

        command = [
            HX711_PROGRAM,
            str(HX711_DATA_PIN),
            str(HX711_CLOCK_PIN),
            str(HX711_REFERENCE_UNIT),
            str(HX711_OLD_OFFSET),
        ]

        self.process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        self.thread = threading.Thread(
            target=self._read_output,
            daemon=True,
        )
        self.thread.start()

    def _read_output(self):
        grams_pattern = re.compile(
            r"([-+]?\d+(?:\.\d+)?)\s+g\s*$"
        )

        for line in self.process.stdout:
            if self.stop_event.is_set():
                break

            clean_line = re.sub(
                r"\x1B\[[0-?]*[ -/]*[@-~]",
                "",
                line,
            ).strip()

            match = grams_pattern.search(clean_line)

            if match:
                value = float(match.group(1))

                with self.lock:
                    self.readings.append(value)

    def tare(self):
        print()
        print("HX711 TARE")
        print("==========")
        print("Make sure the scale is completely EMPTY.")
        input("Press ENTER to begin tare...")

        with self.lock:
            self.readings.clear()

        print(
            f"Collecting {TARE_SAMPLE_COUNT} empty-scale readings..."
        )

        start = time.time()

        while True:
            with self.lock:
                count = len(self.readings)
                values = list(self.readings)

            if count >= TARE_SAMPLE_COUNT:
                tare_values = values[-TARE_SAMPLE_COUNT:]
                break

            if self.process.poll() is not None:
                stderr = self.process.stderr.read().strip()
                raise RuntimeError(
                    "HX711 test program stopped unexpectedly. "
                    f"{stderr}"
                )

            if time.time() - start > TARE_TIMEOUT_SECONDS:
                raise TimeoutError(
                    "Timed out waiting for HX711 readings."
                )

            time.sleep(0.1)

        self.tare_grams = statistics.median(tare_values)
        self.display_history.clear()

        print(
            f"Tare complete. Empty-scale reading was "
            f"{self.tare_grams:.1f} g."
        )
        print("Displayed weight is now zeroed.")
        print()

    def get_weight_grams(self):
        with self.lock:
            if not self.readings:
                return None

            current = self.readings[-1]

        net = current - self.tare_grams
        self.display_history.append(net)
        filtered = statistics.median(self.display_history)

        if abs(filtered) <= ZERO_DEADBAND_G:
            filtered = 0.0

        return filtered

    def is_running(self):
        return (
            self.process is not None
            and self.process.poll() is None
        )

    def stop(self):
        self.stop_event.set()

        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()

                try:
                    self.process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.process.kill()

        if self.thread is not None:
            self.thread.join(timeout=1)


def main():
    fan = None
    scale = None

    print()
    print("SMART LITTER MAT - COMBINED HARDWARE TEST")
    print("==========================================")
    print()
    print("Testing at the same time:")
    print("  - HX711 / four load cells")
    print("  - MQ137 / ADS1115")
    print("  - RGB status LED")
    print("  - Fan on GPIO13")
    print()

    try:
        fan = DigitalOutputDevice(FAN_PIN)
        fan.on()

        scale = HX711Reader()
        scale.start()

        time.sleep(1)
        scale.tare()

        print("Combined test running.")
        print("Press Ctrl+C to stop.")
        print()

        while True:
            if not scale.is_running():
                raise RuntimeError(
                    "HX711 program is no longer running."
                )

            mq137_voltage = read_mq137()
            weight_g = scale.get_weight_grams()

            # For this simple combined hardware test, we are not
            # applying ammonia thresholds or calibration logic.
            # Keep the status LED green while the system is running.
            set_normal()

            fan_status = "ON" if fan.value else "OFF"

            print("-" * 62)

            if weight_g is None:
                print("Weight:       waiting for HX711...")
            else:
                weight_kg = weight_g / 1000.0
                weight_lb = weight_g / GRAMS_PER_LB

                print(
                    f"Weight:       "
                    f"{weight_g:8.1f} g | "
                    f"{weight_kg:6.3f} kg | "
                    f"{weight_lb:6.2f} lb"
                )

            print(
                f"MQ137:        "
                f"{mq137_voltage:.3f} V"
            )

            print(
                f"Fan GPIO13:   "
                f"{fan_status}"
            )

            print("-" * 62)

            time.sleep(DISPLAY_INTERVAL)

    except KeyboardInterrupt:
        print()
        print("Combined hardware test stopped.")

    except Exception as exc:
        print()
        print(f"SYSTEM TEST ERROR: {exc}")

        try:
            start_fault()
            time.sleep(2)
        except Exception:
            pass

    finally:
        print("Shutting down hardware...")

        if scale is not None:
            scale.stop()

        if fan is not None:
            fan.off()
            fan.close()

        led_off()

        print("Fan OFF.")
        print("LED OFF.")
        print("HX711 process stopped.")
        print("Cleanup complete.")


if __name__ == "__main__":
    main()
