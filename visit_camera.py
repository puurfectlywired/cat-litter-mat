"""Camera + BLE identification for the PUUR litter mat.

The camera captures continuously to retain short-lived evidence BEFORE a weight
trigger, but only the WeightMonitor starts/ends visits via VisitTracker.

Set PUUR_CAMERA_PREVIEW=1 to view the same annotated frames in a local browser:
http://127.0.0.1:8765 (on the Pi). No extra camera instance is opened.
"""

import asyncio
import os
import threading
import time
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2
from picamera2 import Picamera2
from ultralytics import YOLO

from beacon_manager import BeaconManager
from config import (
    CAMERA_CONFIDENCE,
    IMAGE_SIZE,
    NEAR_THRESHOLD,
    RSSI_MARGIN,
    MAX_BLE_AGE,
)
import firebase_beacon_pairing as pairing

MODEL_PATH = Path(__file__).resolve().parent / "models/v3/best_ncnn_model"

# Same camera/image settings as the successful R02 test.
CAMERA_RESOLUTION = (416, 320)
# Preserve the already-tested orientation of the integrated visit camera.
CAMERA_ROTATION = cv2.ROTATE_90_COUNTERCLOCKWISE

# Only attach very recent approach observations to a real weight-triggered visit.
APPROACH_WINDOW_SECONDS = 5
APPROACH_MAX_FRAMES = 80

# Test-only browser preview; off during normal service operation.
ENABLE_PREVIEW = os.environ.get("PUUR_CAMERA_PREVIEW", "0") == "1"
PREVIEW_PORT = 8765


class _PreviewFrames:
    def __init__(self):
        self._lock = threading.Lock()
        self._frame = None
        self._sequence = 0

    def update(self, jpeg):
        with self._lock:
            self._frame = jpeg
            self._sequence += 1

    def read(self):
        with self._lock:
            return self._frame, self._sequence


class _PreviewHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = (
                b'<!DOCTYPE html><html><head><meta name="viewport" '
                b'content="width=device-width,initial-scale=1"><title>PUUR Camera</title>'
                b'<style>body{font-family:sans-serif;background:#f5ecea;text-align:center}'
                b'img{max-width:96vw;max-height:88vh}</style></head><body>'
                b'<h3>PUUR - Live Visit Detection</h3><img src="/live.mjpg" '
                b'alt="Live annotated camera"></body></html>'
            )
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path != "/live.mjpg":
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.end_headers()
        previous = -1
        try:
            while True:
                jpeg, sequence = self.server.frames.read()
                if jpeg is None or sequence == previous:
                    time.sleep(0.12)
                    continue
                previous = sequence
                self.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(jpeg)).encode("ascii")
                    + b"\r\n\r\n" + jpeg + b"\r\n"
                )
        except (OSError, BrokenPipeError, ConnectionResetError):
            return


class _PreviewServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _start_preview():
    frames = _PreviewFrames()
    server = _PreviewServer(("127.0.0.1", PREVIEW_PORT), _PreviewHandler)
    server.frames = frames
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    print(f"Camera debug preview: http://127.0.0.1:{PREVIEW_PORT}", flush=True)
    return server, frames


def _image_quality(frame, result, confidence):
    """Rank screenshots for readable confirmation, NOT for cat identification.

    Prefer a reasonably sized, in-frame, sharp detection over a close-up
    clipped by the camera edges. Runs only on an existing YOLO result.
    """
    boxes = result.boxes
    if boxes is None or len(boxes) != 1:
        return None

    x1, y1, x2, y2 = [float(v) for v in boxes.xyxy[0].tolist()]
    height, width = frame.shape[:2]
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    area = (bw * bh) / (width * height)

    # A detection touching the image border is often an unusable close-up.
    margin = max(0.0, min(x1, y1, width - x2, height - y2))
    margin_score = min(1.0, margin / (0.06 * min(width, height)))

    # The cat should be visible without occupying nearly the whole frame.
    size_score = max(0.0, 1.0 - abs(area - 0.35) / 0.40)

    left, top = max(0, int(x1)), max(0, int(y1))
    right, bottom = min(width, int(x2)), min(height, int(y2))
    crop = frame[top:bottom, left:right]
    if crop.size:
        gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
        sharpness = cv2.Laplacian(gray, cv2.CV_64F).var()
        sharpness_score = min(1.0, sharpness / 180.0)
    else:
        sharpness_score = 0.0

    return (0.45 * margin_score + 0.25 * size_score
            + 0.15 * sharpness_score + 0.15 * confidence)


def _annotate_frame(result, visit_active, ble_name):
    """Keep YOLO labels unobstructed; put visit status ABOVE camera picture."""
    image = result.plot()
    height, width = image.shape[:2]
    header = 46
    display = cv2.copyMakeBorder(image, header, 0, 0, 0,
                                 cv2.BORDER_CONSTANT, value=(42, 42, 42))
    label = "VISIT ACTIVE" if visit_active else "WAITING FOR WEIGHT"
    cv2.putText(display, label, (8, 17),
                cv2.FONT_HERSHEY_SIMPLEX, 0.43, (255, 255, 255), 1, cv2.LINE_AA)
    cv2.putText(display, f"BLE: {ble_name or 'none'}", (8, 36),
                cv2.FONT_HERSHEY_SIMPLEX, 0.43, (255, 255, 255), 1, cv2.LINE_AA)
    return display


async def run_camera(tracker, stop_event):
    model = YOLO(str(MODEL_PATH), task="detect")
    camera = Picamera2()
    camera.configure(
        camera.create_preview_configuration(
            main={"format": "RGB888", "size": CAMERA_RESOLUTION}
        )
    )
    manager = BeaconManager()
    scanning = False
    camera_started = False
    preview_server = None
    preview_frames = None
    recent_approach = deque(maxlen=APPROACH_MAX_FRAMES)
    previous_visit_id = None

    try:
        if ENABLE_PREVIEW:
            try:
                preview_server, preview_frames = _start_preview()
            except OSError as exc:
                print(f"Debug preview unavailable ({exc}); continuing camera detection.", flush=True)
        camera.start()
        camera_started = True

        while not stop_event.is_set():
            # Pairing has its own scanner. Do not count pairing scans as evidence.
            if pairing.scan_active.is_set():
                if scanning:
                    await manager.stop()
                    scanning = False
                    manager = BeaconManager()
                pairing.monitor_scan_idle.set()
                recent_approach.clear()
                previous_visit_id = tracker.active_id()
                await asyncio.sleep(0.2)
                continue

            if not scanning:
                pairing.monitor_scan_idle.clear()
                await manager.start()
                scanning = True

            manager.refresh_pairings()
            statuses = manager.get_beacon_status()
            candidates = sorted(
                (
                    v for v in statuses.values()
                    if v["detected"]
                    and v["age"] <= MAX_BLE_AGE
                    and v["average_rssi"] >= NEAR_THRESHOLD
                ),
                key=lambda v: v["average_rssi"],
                reverse=True,
            )
            ble = (
                candidates[0]
                if candidates and (
                    len(candidates) == 1
                    or candidates[0]["average_rssi"] - candidates[1]["average_rssi"] >= RSSI_MARGIN
                )
                else {}
            )
            ble_name = ble.get("cat")
            ble_rssi = ble.get("average_rssi")

            # Process BEFORE mat occupancy, so we can capture an approach image.
            frame = await asyncio.to_thread(camera.capture_array)
            frame = cv2.rotate(frame, CAMERA_ROTATION)
            result = (await asyncio.to_thread(
                model,
                frame,
                imgsz=IMAGE_SIZE,
                conf=CAMERA_CONFIDENCE,
                verbose=False,
            ))[0]

            name, confidence = None, 0.0
            if result.boxes is not None and len(result.boxes) == 1:
                name = str(model.names[int(result.boxes.cls[0].item())])
                confidence = float(result.boxes.conf[0].item())

            visit_id = tracker.active_id()
            image_score = _image_quality(frame, result, confidence)
            # Same YOLO boxes as R02; status goes above the picture.
            annotated = _annotate_frame(result, bool(visit_id), ble_name)
            ok, jpeg_buffer = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, 90])
            jpeg = jpeg_buffer.tobytes() if ok else None
            if preview_frames is not None and jpeg is not None:
                preview_frames.update(jpeg)

            observed_at = time.monotonic()
            if visit_id:
                # Attach fresh pre-visit evidence ONCE, on visit start.
                if visit_id != previous_visit_id:
                    for ts, cam, conf, tag, rssi, photo, score in recent_approach:
                        if observed_at - ts <= APPROACH_WINDOW_SECONDS:
                            tracker.observe(visit_id, cam, conf, tag, rssi, photo, score)
                    recent_approach.clear()

                tracker.observe(visit_id, name, confidence, ble_name, ble_rssi, jpeg, image_score)
            else:
                # Keep only recent frames that contain identification evidence.
                if previous_visit_id is not None:
                    recent_approach.clear()
                if name or ble_name:
                    recent_approach.append((
                        observed_at, name, confidence, ble_name, ble_rssi, jpeg, image_score
                    ))
                while recent_approach and observed_at - recent_approach[0][0] > APPROACH_WINDOW_SECONDS:
                    recent_approach.popleft()

            previous_visit_id = visit_id
            await asyncio.sleep(0.05)

    finally:
        if scanning:
            await manager.stop()
        pairing.monitor_scan_idle.set()
        if camera_started:
            camera.stop()
        camera.close()
        if preview_server is not None:
            preview_server.shutdown()
            preview_server.server_close()


def camera_worker(tracker, stop_event):
    while not stop_event.is_set():
        try:
            asyncio.run(run_camera(tracker, stop_event))
        except Exception as exc:
            print(f"Camera/BLE worker error: {exc}", flush=True)
            stop_event.wait(5)
