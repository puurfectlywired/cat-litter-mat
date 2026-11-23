"""HX711 weight stream for the Puurfectly Wired Smart Litter Mat.

Uses the same tested endail/hx711 C++ binary as the manual scale tests.
The calibration is in grams; live readings are converted to pounds.
Only one program may access GPIO5/GPIO6 at a time.
"""

import errno
import os
import pty
import re
import select
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from statistics import median


# Calibration from the 5 lb (2267.96 g), 30-sample enclosure test.
DT_PIN = 5
SCK_PIN = 6
from config import (REF, ZERO, ON_THRESHOLD_LB, OFF_THRESHOLD_LB,
                    STABLE_SPREAD_LB, STABLE_WINDOW, RELEASE_SAMPLES)
# Derive the binary path from ~/cat-litter-mat rather than Path.home():
# sudo can otherwise change HOME to /root.
HX711_EXECUTABLE = Path(os.environ.get(
    "LITTERMAT_HX711_BIN",
    str(Path(__file__).resolve().parent.parent / "hx711/bin/simplehx711test"),
))
GRAMS_PER_POUND = 453.59237

# These are initial prototype thresholds, not validated accuracy settings.
MAX_VALID_LB = 42.0               # reject obviously bad/saturated measurements
MIN_VALID_LB = -2.0
PRINT_INTERVAL_SECONDS = 2.0
PUBLISH_INTERVAL_SECONDS = 2.0
NO_DATA_TIMEOUT_SECONDS = 12.0

# Parse only the "1234.5 g" output line, not the raw number or "mg" / "lb" lines.
GRAMS_LINE = re.compile(
    r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)\s+g\s*$"
)


class WeightMonitor:
    """Runs one HX711 reader process and emits live/stable readings."""

    def __init__(self, on_live, on_stable, stop_event, on_start=None, on_end=None, on_sample=None, on_abort=None):
        self.on_live = on_live       # callback(weight_lb, state)
        self.on_stable = on_stable   # callback(weight_lb) ONCE per placement
        self.stop_event = stop_event
        self.on_start = on_start or (lambda: None)
        self.on_end = on_end or (lambda: None)
        self.on_sample = on_sample or (lambda weight: None)
        self.on_abort = on_abort or (lambda: None)
        self.process = None
        self._master_fd = None
        self._values = deque(maxlen=STABLE_WINDOW)
        self._active = False
        self._recorded = False
        self._release_count = 0
        self._last_state = None
        self._last_print = 0.0
        self._last_publish = 0.0

    def _reset_detection(self):
        self._values.clear()
        self._active = False
        self._recorded = False
        self._release_count = 0
        self._last_state = None
        self._last_print = 0.0
        self._last_publish = 0.0

    def _notify(self, weight_lb, state):
        now = time.monotonic()
        changed = state != self._last_state
        if changed or now - self._last_print >= PRINT_INTERVAL_SECONDS:
            print(f"HX711: {weight_lb:.2f} lb | {state.upper()}", flush=True)
            self._last_print = now
        if changed or now - self._last_publish >= PUBLISH_INTERVAL_SECONDS:
            self.on_live(weight_lb, state)
            self._last_publish = now
        self._last_state = state

    def _consume_grams(self, grams):
        weight_lb = grams / GRAMS_PER_POUND
        if not MIN_VALID_LB <= weight_lb <= MAX_VALID_LB:
            print(f"HX711: rejected invalid reading ({weight_lb:.2f} lb)", flush=True)
            return

        if weight_lb < OFF_THRESHOLD_LB:
            self._values.clear()
            self._release_count += 1
            if self._release_count >= RELEASE_SAMPLES:
                self._values.clear()
                if self._active:
                    self.on_end()
                self._active = False
                self._recorded = False
                self._notify(0.0, "empty")
            return

        self._release_count = 0
        if weight_lb < ON_THRESHOLD_LB and not self._active:
            self._notify(max(0.0, weight_lb), "empty")
            return

        if not self._active:
            self._active = True
            self.on_start()
        self._values.append(weight_lb)
        filtered = median(self._values)
        is_stable = (
            len(self._values) == STABLE_WINDOW
            and max(self._values) - min(self._values) <= STABLE_SPREAD_LB
        )

        if is_stable:
            self.on_sample(filtered)
        if is_stable and not self._recorded:
            self._recorded = True
            self._notify(filtered, "stable")
            self.on_stable(filtered)
        elif is_stable:
            self._notify(filtered, "stable")
        else:
            self._notify(filtered, "measuring")

    def _close_process(self):
        """Stop the HX711 subprocess and release its pseudo-terminal."""
        proc = self.process
        self.process = None
        if proc is not None:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=2)
        fd = self._master_fd
        self._master_fd = None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def stop(self):
        """Stop reader after the shared stop_event is set."""
        self._close_process()

    def run(self):
        if not HX711_EXECUTABLE.is_file():
            print(f"HX711: missing executable {HX711_EXECUTABLE}", flush=True)
            return

        command = [
            str(HX711_EXECUTABLE), str(DT_PIN), str(SCK_PIN), str(REF), str(ZERO)
        ]
        print(f"HX711 weight monitor started (REF={REF}, ZERO={ZERO}).", flush=True)
        print(f"HX711 executable: {HX711_EXECUTABLE}", flush=True)
        print("HX711: using a pseudo-terminal to capture the C++ scale output.", flush=True)
        print("HX711: use only one HX711 testing program at a time.", flush=True)

        while not self.stop_event.is_set():
            self._reset_detection()
            master_fd = None
            slave_fd = None
            try:
                # The standalone C++ test is proven to work in a terminal.
                # Run it in a pseudo-terminal so it sees the same conditions.
                # This also helps diagnose executable output that differs
                # between an interactive terminal and an ordinary PIPE.
                master_fd, slave_fd = pty.openpty()
                self._master_fd = master_fd
                self.process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=slave_fd,
                    stderr=slave_fd,
                    close_fds=True,
                )
                os.close(slave_fd)
                slave_fd = None
                buffer = b""
                last_data_at = time.monotonic()
                seen_lines = 0
                sample_nonweight = []
                while not self.stop_event.is_set():
                    if self.process is None or self.process.poll() is not None:
                        rc = self.process.returncode if self.process else 'unknown'
                        raise RuntimeError(f"HX711 test exited (code {rc})")
                    ready, _, _ = select.select([master_fd], [], [], 1.0)
                    if ready:
                        try:
                            chunk = os.read(master_fd, 4096)
                        except OSError as exc:
                            if exc.errno == errno.EIO:
                                raise RuntimeError("HX711 test closed its output") from exc
                            raise
                        if not chunk:
                            raise RuntimeError("HX711 test produced EOF")
                        buffer += chunk
                        if len(buffer) > 32768:
                            buffer = buffer[-4096:]
                        while b"\n" in buffer:
                            line, buffer = buffer.split(b"\n", 1)
                            # Strip terminal control sequences such as
                            # ESC[2J and ESC[H emitted by simplehx711test.
                            decoded = line.decode("utf-8", "replace")
                            decoded = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", decoded)
                            decoded = decoded.strip()
                            seen_lines += 1
                            match = GRAMS_LINE.fullmatch(decoded)
                            if match:
                                self._consume_grams(float(match.group(1)))
                                last_data_at = time.monotonic()
                            elif decoded and len(sample_nonweight) < 6:
                                sample_nonweight.append(decoded[:120])
                    if time.monotonic() - last_data_at > NO_DATA_TIMEOUT_SECONDS:
                        print(
                            "HX711 debug: "
                            f"{seen_lines} output lines, "
                            f"examples={sample_nonweight!r}",
                            flush=True,
                        )
                        raise RuntimeError(
                            "No parseable HX711 gram readings for 12 seconds"
                        )
            except (OSError, RuntimeError, ValueError) as exc:
                if not self.stop_event.is_set():
                    print(f"HX711 error: {exc}", flush=True)
                    self.on_abort()
                    self.on_live(None, "error")
            finally:
                if slave_fd is not None:
                    os.close(slave_fd)
                self._close_process()
            self.stop_event.wait(3)

        print("HX711 weight monitor stopped.", flush=True)
