#!/usr/bin/env python3
"""R01 – Puurfectly Wired scale-accuracy verification.

Raspberry Pi: uses the EXISTING endail/hx711 C++ executable rather than
introducing a different load-cell driver. Saves readings as a CSV.

Default: one load for each achievable whole-pound target from 1–35 lb.
--all-combinations: all 70 distinct combinations from available weights.
--forty-only: a separate 40 lb trial after obtaining another 5 lb weight.

IMPORTANT: Stop main.py / weight_monitor.py / other HX711 GPIO readers first.
The calibration is NOT altered during testing and no software tare is applied.
Live readings are shown before each official capture; the operator controls when
to record. All official re-capture attempts are retained as RETRY CSV rows.
Gym-weight labels are NOMINAL references, not independently verified masses.
"""

import argparse
import csv
import itertools
import re
import select
import statistics
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULTS_DIR = PROJECT_ROOT / "tests_results"
HX711_BINARY = Path.home() / "hx711" / "bin" / "simplehx711test"

# Latest user-supplied assembled-mat calibration, Nov 19, 2026.
# Override with --ref-unit and --offset if the sensor is recalibrated.
DEFAULT_REF = -308
DEFAULT_OFFSET = -373387
GPIO_DATA = 5
GPIO_CLOCK = 6
ERROR_LIMIT_LB = 0.25
ZERO_LIMIT_LB = 0.25

# 1x1 lb, 1x2 lb, 1x3 lb, 2x5 lb, 2x10 lb = 36 lb on hand.
DENOMINATIONS = (1, 2, 3, 5, 10)
AVAILABLE = (1, 1, 1, 2, 2)
CSV_COLUMNS = [
    "timestamp", "test_id", "measurement_type", "reference_weight_lb",
    "weights_used", "measured_weight_lb", "absolute_error_lb",
    "scale_accuracy_result", "zero_after_removal_lb", "zero_return_result",
    "overall_step_result", "number_of_samples", "reading_min_lb",
    "reading_max_lb", "reading_spread_lb", "reading_stddev_lb",
    "calibration_reference_unit", "calibration_offset",
]

# Matches one line of the C++ utility: e.g. '\t4.999 lb'.
# The utility also emits grams, kilograms, ANSI screen-clear codes, etc.
LB_LINE = re.compile(r"^([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s+lb$")
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def combos(qty_limits, max_total=35):
    for quantities in itertools.product(*(range(n + 1) for n in qty_limits)):
        total = sum(w * q for w, q in zip(DENOMINATIONS, quantities))
        if 1 <= total <= max_total:
            yield total, quantities


def describe(quantities):
    parts = []
    for denomination, n in zip(DENOMINATIONS, quantities):
        parts.extend([f"{denomination} lb"] * n)
    return " + ".join(parts)


def make_plan(all_combinations=False, include_40=False, forty_only=False):
    selection = []
    if not forty_only:
        by_total = {}
        for total, counts in combos(AVAILABLE):
            by_total.setdefault(total, []).append(counts)
        for total in sorted(by_total):
            if all_combinations:
                candidates = sorted(by_total[total], key=lambda c: (sum(c), c))
            else:
                # Prefer fewer physical weights and use larger denominations.
                candidates = [min(by_total[total], key=lambda c: (sum(c), tuple(-v for v in reversed(c))))]
            for index, counts in enumerate(candidates, start=1):
                selection.append((f"W{total:02d}_C{index:02d}", total, counts))

    if include_40 or forty_only:
        # The third 5 lb reference is an EXTRA weight, not currently available.
        extra_inventory = (1, 1, 1, 3, 2)
        possible = [q for total, q in combos(extra_inventory, 40) if total == 40]
        preferred = min(possible, key=lambda c: (sum(c), tuple(-v for v in reversed(c))))
        selection.append(("W40_C01", 40, preferred))
    return selection


class ScaleReader:
    """Continuously receive 'x lb' output from simplehx711test in a thread."""

    def __init__(self, binary, ref, offset):
        self.command = [str(binary), str(GPIO_DATA), str(GPIO_CLOCK), str(ref), str(offset)]
        self.condition = threading.Condition()
        self.samples = deque(maxlen=1024)  # (sequence, reading_lb)
        self.sequence = 0
        self.error = None
        self.stop_event = threading.Event()
        self.process = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self.thread.start()

    def _run(self):
        while not self.stop_event.is_set():
            try:
                self.process = subprocess.Popen(
                    self.command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    errors="replace",
                )
                for line in self.process.stdout:
                    if self.stop_event.is_set():
                        break
                    cleaned = ANSI.sub("", line).strip()
                    match = LB_LINE.fullmatch(cleaned)
                    if match:
                        value = float(match.group(1))
                        with self.condition:
                            self.sequence += 1
                            self.samples.append((self.sequence, value))
                            self.condition.notify_all()
                rc = self.process.wait() if not self.stop_event.is_set() else None
                if self.stop_event.is_set():
                    break
                if rc != 0:
                    raise RuntimeError(f"HX711 reader exited with status {rc}. Is another program using GPIO5/GPIO6?")
                # The supplied C++ demo intentionally exits after 1000 reads.
                # Restart it so a longer testing session continues.
                time.sleep(0.2)
            except Exception as exc:
                with self.condition:
                    self.error = str(exc)
                    self.condition.notify_all()
                return

    def capture(self, n=9, settle_seconds=1.5, timeout=35.0):
        time.sleep(settle_seconds)
        with self.condition:
            # Only readings received AFTER settling count toward this trial.
            last_sequence = self.sequence
            deadline = time.monotonic() + timeout
            while True:
                values = [v for seq, v in self.samples if seq > last_sequence]
                if len(values) >= n:
                    values = values[:n]
                    return {
                        "median": statistics.median(values),
                        "minimum": min(values),
                        "maximum": max(values),
                        "spread": max(values) - min(values),
                        "stddev": statistics.pstdev(values),
                        "count": len(values),
                    }
                if self.error is not None:
                    raise RuntimeError(self.error)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("No usable HX711 'lb' output arrived within 35 seconds. Check HX711 and calibration command.")
                self.condition.wait(timeout=remaining)

    def close(self):
        self.stop_event.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        with self.condition:
            self.condition.notify_all()
        self.thread.join(timeout=3)



def live_preview(reader, label, target=None):
    """Display recent HX711 readings until operator starts a measured capture.

    The live display is for positioning and stabilization, not the official
    recorded measurement. Fresh samples are collected AFTER Enter is pressed.
    On Linux/Pi, select() lets us update the line while waiting for Enter.
    """
    print(f"\n  LIVE PREVIEW — {label}")
    if target is not None:
        print(f"  Expected nominal weight: {target:.2f} lb")
    print("  Position weights, wait until the reading settles, then press ENTER to CAPTURE.")
    print("  Type Q and Enter to stop the test. Preview readings are not CSV trials.")

    if not sys.stdin.isatty():
        # Also works if stdin is redirected, but without a continuously
        # refreshing console line because select() on pipes is platform-specific.
        response = input("  Enter = capture / Q = quit: ").strip().lower()
        if response in {"q", "quit"}:
            raise KeyboardInterrupt
        return

    last_sequence = -1
    shown = 0.0
    while True:
        with reader.condition:
            if reader.error is not None:
                raise RuntimeError(reader.error)
            recent = list(reader.samples)[-5:]
            latest_sequence = reader.sequence
        now = time.monotonic()
        if latest_sequence != last_sequence or now - shown > 2.0:
            if recent:
                values = [value for _, value in recent]
                mid = statistics.median(values)
                spread = max(values) - min(values)
                text = f"  LIVE: {mid:+.3f} lb  |  last {len(values)} readings spread: {spread:.3f} lb"
                if target is not None:
                    text += f"  |  vs label: {mid - target:+.3f} lb"
            else:
                text = "  LIVE: waiting for HX711 readings..."
            # Clear to end of line to avoid leftovers from longer messages.
            sys.stdout.write("\r\x1b[2K" + text)
            sys.stdout.flush()
            last_sequence = latest_sequence
            shown = now
        ready, _, _ = select.select([sys.stdin], [], [], 0.25)
        if ready:
            response = sys.stdin.readline().strip().lower()
            sys.stdout.write("\n")
            sys.stdout.flush()
            if response in {"q", "quit"}:
                raise KeyboardInterrupt
            if response == "":
                if not recent:
                    print("  No readings yet. Check sensor connection and wait for values.")
                    continue
                return
            print("  Press only Enter to capture, or Q then Enter to stop.")


def retry_record(test_id, total, quantities, loaded, accuracy_pass, load_stable, error, ref, offset, status):
    """Retain ALL attempted official captures; retries are never silently erased."""
    return {
        "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
        "test_id": test_id, "measurement_type": status,
        "reference_weight_lb": total,
        "weights_used": describe(quantities),
        "measured_weight_lb": f"{loaded['median']:.4f}",
        "absolute_error_lb": f"{error:.4f}",
        "scale_accuracy_result": "PASS" if accuracy_pass else "FAIL",
        "zero_return_result": "NOT_CHECKED",
        "overall_step_result": status,
        "number_of_samples": loaded["count"],
        "reading_min_lb": f"{loaded['minimum']:.4f}",
        "reading_max_lb": f"{loaded['maximum']:.4f}",
        "reading_spread_lb": f"{loaded['spread']:.4f}",
        "reading_stddev_lb": f"{loaded['stddev']:.4f}",
        "calibration_reference_unit": ref,
        "calibration_offset": offset,
    }


def read_stable(reader, label, samples, spread_limit):
    while True:
        stats = reader.capture(n=samples)
        print(f"  {label}: {stats['median']:.3f} lb (range {stats['minimum']:.3f}–{stats['maximum']:.3f}, spread {stats['spread']:.3f} lb)")
        if stats["spread"] <= spread_limit:
            return stats, True
        answer = input(f"  Readings are fluctuating more than {spread_limit:.2f} lb. [R]etry / [A]ccept unstable reading / [Q]uit: ").strip().lower()
        if answer in {"q", "quit"}:
            raise KeyboardInterrupt
        if answer in {"a", "accept"}:
            return stats, False
        print("  Keep the load centered and still; measuring again...")


def write_record(writer, fh, record):
    writer.writerow({key: record.get(key, "") for key in CSV_COLUMNS})
    fh.flush()  # Keep each completed measurement even if the session is interrupted.


def existing_tests(path, ref, offset):
    if not path.exists():
        return set()
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != CSV_COLUMNS:
            raise ValueError("Resume file does not have the expected CSV columns.")
        rows = list(reader)
        for row in rows:
            try:
                old_ref = int(row["calibration_reference_unit"])
                old_offset = int(row["calibration_offset"])
            except (ValueError, TypeError):
                raise ValueError("Resume CSV has missing or invalid calibration values.")
            if (old_ref, old_offset) != (ref, offset):
                raise ValueError(
                    "Cannot resume a CSV created using different calibration values. "
                    "Start a NEW test session instead."
                )
        return {row["test_id"] for row in rows if row["measurement_type"] == "LOAD"}


def main():
    parser = argparse.ArgumentParser(description="R01 weight accuracy test using the current Pi HX711 calibration")
    parser.add_argument("--all-combinations", action="store_true", help="70 distinct weight stacks instead of 35 weight totals")
    parser.add_argument("--include-40", action="store_true", help="Also test 40 lb ONLY once an additional 5 lb reference is available")
    parser.add_argument("--forty-only", action="store_true", help="Test only 40 lb after obtaining the extra 5 lb reference")
    parser.add_argument("--list", action="store_true", help="Print planned loads without touching the Pi's GPIO")
    parser.add_argument("--ref-unit", type=int, default=DEFAULT_REF, help="Endail HX711 calibrated reference unit")
    parser.add_argument("--offset", type=int, default=DEFAULT_OFFSET, help="Endail HX711 calibrated zero offset")
    parser.add_argument("--samples", type=int, default=9, help="Number of fresh readings for every capture")
    parser.add_argument("--max-spread", type=float, default=0.20, help="Maximum reading spread in lb before warning")
    parser.add_argument("--resume", type=Path, help="Append to a previous CSV and skip its completed weight stacks")
    args = parser.parse_args()

    if args.samples < 3:
        parser.error("--samples must be 3 or more")
    if args.ref_unit == 0:
        parser.error("--ref-unit cannot be zero")

    plan = make_plan(args.all_combinations, args.include_40, args.forty_only)
    print("\nR01 – SCALE ACCURACY TEST")
    print(f"Planned loaded measurements: {len(plan)}")
    print("Reference weights available today: 1, 2, 3, 5, 5, 10, 10 lb")
    if args.include_40 or args.forty_only:
        print("IMPORTANT: 40 lb requires ONE ADDITIONAL 5 lb weight.")
    print(f"Calibration: REF={args.ref_unit}, OFFSET={args.offset}; GPIO5 (DOUT), GPIO6 (SCK)")
    print(f"Tolerance: ±{ERROR_LIMIT_LB:.2f} lb (no automatic re-tare)")
    print("Gym weights are nominal, NOT certified reference masses; results are provisional.")
    print("Live preview is not logged; once you CAPTURE, retries are logged for traceability.")
    if args.list:
        for trial_id, total, quantities in plan:
            print(f"  {trial_id} | {total:2d} lb | {describe(quantities)}")
        return

    if not HX711_BINARY.is_file():
        raise SystemExit(f"Missing executable: {HX711_BINARY}\nRun the test on the Raspberry Pi where ~/hx711/bin/simplehx711test is installed.")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if args.resume:
        csv_path = args.resume.expanduser().resolve()
        done = existing_tests(csv_path, args.ref_unit, args.offset)
    else:
        csv_path = RESULTS_DIR / f"R01_scale_accuracy_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        done = set()

    print(f"\nResults CSV: {csv_path}")
    print("Close main.py, weight_monitor.py, or any other HX711 GPIO reader BEFORE continuing.")
    print("Place the mat on a flat, level surface. Remove ALL weights.")
    if input("Press Enter to begin, or type Q to cancel: ").strip().lower() == "q":
        return

    reader = ScaleReader(HX711_BINARY, args.ref_unit, args.offset)
    reader.start()
    file_exists = csv_path.exists() and csv_path.stat().st_size > 0
    try:
        with csv_path.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
            if not file_exists:
                writer.writeheader()
                fh.flush()
            print("\nINITIAL ZERO CHECK – mat empty")
            live_preview(reader, "initial zero — empty mat", target=0)
            zero, zero_stable = read_stable(reader, "Initial empty reading", args.samples, args.max_spread)
            zero_ok = abs(zero["median"]) <= ZERO_LIMIT_LB and zero_stable
            write_record(writer, fh, {
                "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                "test_id": "ZERO_START", "measurement_type": "INITIAL_ZERO",
                "reference_weight_lb": 0,
                "weights_used": "None – mat empty",
                "measured_weight_lb": f"{zero['median']:.4f}",
                "absolute_error_lb": f"{abs(zero['median']):.4f}",
                "scale_accuracy_result": "N/A",
                "zero_return_result": "PASS" if zero_ok else "FAIL",
                "overall_step_result": "PASS" if zero_ok else "FAIL",
                "number_of_samples": zero["count"],
                "reading_min_lb": f"{zero['minimum']:.4f}",
                "reading_max_lb": f"{zero['maximum']:.4f}",
                "reading_spread_lb": f"{zero['spread']:.4f}",
                "reading_stddev_lb": f"{zero['stddev']:.4f}",
                "calibration_reference_unit": args.ref_unit,
                "calibration_offset": args.offset,
            })
            if not zero_ok:
                print("WARNING: empty reading is not within ±0.25 lb or is unstable. Do not change calibration mid-test.")
                if input("Continue anyway? [y/N]: ").strip().lower() != "y":
                    return

            completed = 0
            failures = 0
            for index, (test_id, total, quantities) in enumerate(plan, 1):
                if test_id in done:
                    print(f"Skipping previously logged {test_id} ({total} lb)")
                    continue
                print("\n" + "=" * 58)
                print(f"TRIAL {index}/{len(plan)}  |  TARGET: {total} lb")
                print(f"Place: {describe(quantities)}")
                print("Position the weights safely in the CENTRE of the mat, without touching the enclosure sides.")
                while True:
                    live_preview(reader, f"target {total} lb", target=total)
                    print("  Capturing 9 NEW samples after allowing time to settle...")
                    loaded, load_stable = read_stable(reader, "OFFICIAL MEASUREMENT", args.samples, args.max_spread)
                    error = abs(loaded["median"] - total)
                    accuracy_pass = error <= ERROR_LIMIT_LB
                    print(f"  Measured: {loaded['median']:.3f} lb  |  Error: {error:.3f} lb")
                    print(f"  Accuracy vs. NOMINAL gym-weight labels: {'PASS' if accuracy_pass else 'FAIL'}")
                    print("  [Enter] RECORD this reading and check zero")
                    print("  [R] Retry reading (the previous attempt remains in CSV)")
                    print("  [Q] Save attempted reading and stop")
                    decision = input("  Choose: ").strip().lower()
                    if decision in {"r", "retry"}:
                        write_record(writer, fh, retry_record(
                            test_id, total, quantities, loaded, accuracy_pass,
                            load_stable, error, args.ref_unit, args.offset, "RETRY"
                        ))
                        print("  Attempt logged as RETRY. Reposition weights before capturing again.")
                        continue
                    if decision in {"q", "quit"}:
                        write_record(writer, fh, retry_record(
                            test_id, total, quantities, loaded, accuracy_pass,
                            load_stable, error, args.ref_unit, args.offset, "INCOMPLETE"
                        ))
                        raise KeyboardInterrupt
                    if decision == "":
                        break
                    print("  Unrecognized choice; current captured reading will be retained.")
                    write_record(writer, fh, retry_record(
                        test_id, total, quantities, loaded, accuracy_pass,
                        load_stable, error, args.ref_unit, args.offset, "RETRY"
                    ))
                    print("  Please re-capture the measurement.")

                print("Remove ALL weights from the mat before proceeding.")
                try:
                    live_preview(reader, "zero after removal — empty mat", target=0)
                    post_zero, zero_stable = read_stable(reader, "Zero after removal", args.samples, args.max_spread)
                except (KeyboardInterrupt, EOFError):
                    # The official load capture must never disappear just because
                    # the operator stopped before the empty-mat check.
                    write_record(writer, fh, retry_record(
                        test_id, total, quantities, loaded, accuracy_pass,
                        load_stable, error, args.ref_unit, args.offset, "INCOMPLETE"
                    ))
                    raise
                should_stop = False
                zero_pass = post_zero is not None and abs(post_zero["median"]) <= ZERO_LIMIT_LB and zero_stable
                step_pass = accuracy_pass and load_stable and zero_pass
                write_record(writer, fh, {
                    "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "test_id": test_id, "measurement_type": "LOAD",
                    "reference_weight_lb": total,
                    "weights_used": describe(quantities),
                    "measured_weight_lb": f"{loaded['median']:.4f}",
                    "absolute_error_lb": f"{error:.4f}",
                    "scale_accuracy_result": "PASS" if accuracy_pass else "FAIL",
                    "zero_after_removal_lb": f"{post_zero['median']:.4f}" if post_zero else "",
                    "zero_return_result": ("PASS" if zero_pass else "FAIL") if post_zero else "NOT_CHECKED",
                    "overall_step_result": "PASS" if step_pass else "FAIL",
                    "number_of_samples": loaded["count"],
                    "reading_min_lb": f"{loaded['minimum']:.4f}",
                    "reading_max_lb": f"{loaded['maximum']:.4f}",
                    "reading_spread_lb": f"{loaded['spread']:.4f}",
                    "reading_stddev_lb": f"{loaded['stddev']:.4f}",
                    "calibration_reference_unit": args.ref_unit,
                    "calibration_offset": args.offset,
                })
                completed += 1
                failures += not step_pass
                print(f"  Removal check: {'PASS' if zero_pass else ('NOT CHECKED' if post_zero is None else 'FAIL')}")
                print(f"  Overall step: {'PASS' if step_pass else 'FAIL'} | CSV updated")
                if should_stop:
                    break

            print("\n" + "=" * 58)
            print(f"Session complete: {completed} completed loaded measurements logged; {failures} step failures.")
            print(f"CSV saved at: {csv_path}")
            if args.forty_only:
                print("40 lb verification recorded. Combine its CSV with your 1–35 lb results for the final R01 decision.")
            elif args.include_40:
                print("Check all weight results; R01 only passes when every selected reference load is within ±0.25 lb.")
            else:
                print("R01 is NOT YET COMPLETE: 40 lb is still pending, even if all current readings pass.")
    except (KeyboardInterrupt, EOFError):
        print(f"\nStopped. Previously completed rows remain in {csv_path}.")
    finally:
        reader.close()


if __name__ == "__main__":
    main()
