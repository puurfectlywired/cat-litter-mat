"""One headless camera + BLE loop, only inferring while the mat is occupied."""

import asyncio
from pathlib import Path

import cv2
from picamera2 import Picamera2
from ultralytics import YOLO

from beacon_manager import BeaconManager
from config import (
    CAMERA_RESOLUTION,
    CAMERA_CONFIDENCE,
    IMAGE_SIZE,
    NEAR_THRESHOLD,
    RSSI_MARGIN,
    MAX_BLE_AGE,
)
import firebase_beacon_pairing as pairing


MODEL_PATH = Path(__file__).resolve().parent / "models/v3/best_ncnn_model"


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
    camera.start()

    try:
        while not stop_event.is_set():
            # Pairing uses a separate scanner. Do not use its advertisements as visit evidence.
            if pairing.scan_active.is_set():
                if scanning:
                    await manager.stop()
                    scanning = False
                    manager = BeaconManager()
                pairing.monitor_scan_idle.set()
                await asyncio.sleep(0.2)
                continue

            if not scanning:
                pairing.monitor_scan_idle.clear()
                await manager.start()
                scanning = True

            manager.refresh_pairings()
            visit_id = tracker.active_id()

            if not visit_id:
                await asyncio.sleep(0.1)
                continue

            statuses = manager.get_beacon_status()
            candidates = sorted(
                (
                    v
                    for v in statuses.values()
                    if v["detected"]
                    and v["age"] <= MAX_BLE_AGE
                    and v["average_rssi"] >= NEAR_THRESHOLD
                ),
                key=lambda v: v["average_rssi"],
                reverse=True,
            )
            ble = (
                candidates[0]
                if candidates
                and (
                    len(candidates) == 1
                    or candidates[0]["average_rssi"]
                    - candidates[1]["average_rssi"] >= RSSI_MARGIN
                )
                else {}
            )

            frame = await asyncio.to_thread(camera.capture_array)
            # This rotation was confirmed upright in the later camera test.
            frame = cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)

            # Retain low-confidence detections as evidence, not automatic identities.
            result = (
                await asyncio.to_thread(
                    model,
                    frame,
                    imgsz=IMAGE_SIZE,
                    conf=CAMERA_CONFIDENCE,
                    verbose=False,
                )
            )[0]

            name, confidence = None, 0.0
            if result.boxes is not None and len(result.boxes) == 1:
                name = model.names[int(result.boxes.cls[0].item())]
                confidence = float(result.boxes.conf[0].item())

            ok, img = cv2.imencode(".jpg", frame)
            tracker.observe(
                visit_id,
                name,
                confidence,
                ble.get("cat"),
                ble.get("average_rssi"),
                img.tobytes() if ok else None,
            )
            await asyncio.sleep(0.05)

    finally:
        if scanning:
            await manager.stop()
        pairing.monitor_scan_idle.set()
        camera.stop()
        camera.close()


def camera_worker(tracker, stop_event):
    while not stop_event.is_set():
        try:
            asyncio.run(run_camera(tracker, stop_event))
        except Exception as exc:
            print(f"Camera/BLE worker error: {exc}", flush=True)
            stop_event.wait(5)
