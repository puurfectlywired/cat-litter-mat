
"""
Smart Litter Mat - YOLO V3 Camera + BLE Cat Identification

Identifies cats using the Raspberry Pi Camera V2
and compares the prediction with registered BLE beacons.

Identification events are:
- Printed in the terminal
- Saved locally to a CSV file
- Saved as annotated camera images
- Sent to Firebase when called from main.py

These are identification events, not completed litter visits.
"""

import os

# Allow OpenCV windows on Raspberry Pi desktop
os.environ["QT_QPA_PLATFORM"] = "xcb"

import asyncio
import csv
import time

from datetime import datetime, timezone
from pathlib import Path

import cv2
from picamera2 import Picamera2
from ultralytics import YOLO

from beacon_manager import BeaconManager


# ==========================================
# SETTINGS
# ==========================================

PROJECT_DIR = Path(__file__).resolve().parent

MODEL_PATH = (
    PROJECT_DIR
    / "models"
    / "v3"
    / "best_ncnn_model"
)

RESULTS_DIR = (
    PROJECT_DIR
    / "test_results"
    / "identification"
)

LOG_FILE = RESULTS_DIR / "camera_ble_events.csv"

IMAGES_DIR = RESULTS_DIR / "identification_images"

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)


# ==========================================
# CAMERA SETTINGS
# ==========================================

CAMERA_RESOLUTION = (416, 320)

IMAGE_SIZE = 320

CAMERA_CONFIDENCE = 0.35

# Require two consecutive camera predictions
REQUIRED_FRAMES = 2

# Allow another event after camera is clear
RESET_SECONDS = 3.0


# ==========================================
# BLE SETTINGS
# ==========================================

# Provisional nearby threshold
NEAR_THRESHOLD = -70

# Strongest beacon must exceed the next
# strongest by at least 6 dB
RSSI_MARGIN = 6.0

# Maximum age of latest BLE advertisement
MAX_BLE_AGE = 3.0


# ==========================================
# CSV IDENTIFICATION LOGGING
# ==========================================

def save_event(event):
    """
    Save identification events locally as CSV.
    """

    fields = [
        "timestamp",
        "camera_cat",
        "camera_confidence",
        "ble_cat",
        "ble_mac",
        "ble_rssi",
        "identification_status",
        "image_file"
    ]

    new_file = (
        not LOG_FILE.exists()
        or LOG_FILE.stat().st_size == 0
    )

    with LOG_FILE.open("a", newline="") as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fields
        )

        if new_file:
            writer.writeheader()

        writer.writerow({
            field: event.get(field, "")
            for field in fields
        })

    print(
        "Identification saved to local CSV.",
        flush=True
    )


# ==========================================
# SAVE IDENTIFICATION IMAGE
# ==========================================

def save_identification_image(image, event):
    """
    Save an annotated image showing the
    camera prediction and BLE result.
    """

    timestamp = datetime.now().strftime(
        "%Y-%m-%d_%H-%M-%S_%f"
    )

    camera_cat = event["camera_cat"]
    status = event["identification_status"]

    filename = (
        f"{camera_cat}_{status}_{timestamp}.jpg"
    )

    image_path = IMAGES_DIR / filename

    screenshot = image.copy()

    # Add an information header above the image
    screenshot = cv2.copyMakeBorder(
        screenshot,
        115, 0, 0, 0,
        cv2.BORDER_CONSTANT,
        value=(35, 35, 35)
    )

    confidence_percent = (
        event["camera_confidence"] * 100
    )

    ble_cat = event["ble_cat"] or "None"

    text_lines = [
        f"Camera: {camera_cat} ({confidence_percent:.1f}%)",
        f"BLE: {ble_cat}",
        f"Result: {status.upper()}",
        f"Time: {timestamp}"
    ]

    for i, text in enumerate(text_lines):

        cv2.putText(
            screenshot,
            text,
            (10, 22 + i * 25),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            1,
            cv2.LINE_AA
        )

    if not cv2.imwrite(str(image_path), screenshot):
        raise OSError(
            f"Could not save image: {image_path}"
        )

    print(
        f"Identification image saved: {filename}",
        flush=True
    )

    return filename


# ==========================================
# CAMERA IDENTIFICATION
# ==========================================

def get_camera_prediction(model, frame):
    """
    Run YOLO V3 on one camera frame.

    Returns:
        cat_name
        confidence
        annotated_image
    """

    results = model(
        frame,
        imgsz=IMAGE_SIZE,
        conf=CAMERA_CONFIDENCE,
        verbose=False
    )

    result = results[0]

    boxes = result.boxes

    cat_name = None
    confidence = 0.0

    # Only accept one detected cat
    if boxes is not None and len(boxes) == 1:

        class_id = int(
            boxes.cls[0].item()
        )

        cat_name = model.names[class_id]

        confidence = float(
            boxes.conf[0].item()
        )

    image = result.plot()

    return cat_name, confidence, image


# ==========================================
# BLE IDENTIFICATION
# ==========================================

def get_ble_prediction(manager):
    """
    Select the strongest nearby BLE beacon.

    Requirements:
    - Beacon has enough RSSI samples
    - Latest advertisement is recent
    - Median RSSI exceeds nearby threshold
    - Strongest beacon has sufficient separation
      from the second strongest beacon
    """

    statuses = manager.get_beacon_status()

    nearby = []

    for mac, data in statuses.items():

        if (
            data["detected"]
            and data["average_rssi"] is not None
            and data["average_rssi"] >= NEAR_THRESHOLD
            and data["age"] is not None
            and data["age"] <= MAX_BLE_AGE
        ):

            nearby.append({
                "cat": data["cat"],
                "mac": mac,
                "rssi": data["average_rssi"],
                "age": data["age"]
            })

    # No usable nearby beacon
    if not nearby:
        return None, "no_beacon"

    # Sort by strongest filtered RSSI
    nearby.sort(
        key=lambda beacon: beacon["rssi"],
        reverse=True
    )

    strongest = nearby[0]

    # Only one beacon qualifies
    if len(nearby) == 1:
        return strongest, "single_beacon"

    second_strongest = nearby[1]

    difference = (
        strongest["rssi"]
        - second_strongest["rssi"]
    )

    if difference >= RSSI_MARGIN:
        return strongest, "strongest_beacon"

    return None, "ambiguous_beacons"


# ==========================================
# COMPARE CAMERA AND BLE
# ==========================================

def compare_identification(camera_cat, beacon):
    """
    Compare camera prediction with the cat
    assigned to the selected BLE beacon.
    """

    if camera_cat is None:
        return "no_camera_detection"

    if beacon is None:
        return "unconfirmed"

    camera_name = camera_cat.strip().lower()

    beacon_name = beacon["cat"].strip().lower()

    if camera_name == beacon_name:
        return "matched"

    return "mismatch"


# ==========================================
# TERMINAL OUTPUT
# ==========================================

def print_identification(event, ble_status):
    """
    Print the identification result.
    """

    print("\n" + "=" * 45)
    print("CAT IDENTIFICATION RESULT")
    print("=" * 45)

    print(
        f"Camera: {event['camera_cat']}"
    )

    print(
        f"Camera confidence: "
        f"{event['camera_confidence'] * 100:.1f}%"
    )

    print(
        f"BLE cat: {event['ble_cat'] or 'None'}"
    )

    print(
        f"BLE status: {ble_status}"
    )

    if event["ble_rssi"] != "":
        print(
            f"BLE RSSI: {event['ble_rssi']:.1f} dBm"
        )

    print(
        f"Identification: "
        f"{event['identification_status'].upper()}"
    )

    print("=" * 45 + "\n")


# ==========================================
# MAIN CAMERA + BLE DETECTION
# ==========================================

async def run_detection(
    on_event=None,
    show_window=True,
    stop_event=None
):
    """
    Run camera and BLE identification.

    on_event:
        Callback used to send events to Firebase.

    show_window:
        Display the live camera window when True.

    stop_event:
        threading.Event supplied by main.py
        for clean shutdown.
    """

    print("\n" + "=" * 45)
    print("SMART LITTER MAT")
    print("YOLO V3 + BLE CAT IDENTIFICATION")
    print("=" * 45)

    # ==================================
    # LOAD YOLO V3 MODEL
    # ==================================

    print(
        "Loading YOLO V3 NCNN model...",
        flush=True
    )

    model = YOLO(
        str(MODEL_PATH),
        task="detect"
    )

    print(
        f"Model classes: {model.names}",
        flush=True
    )

    # ==================================
    # LOAD REGISTERED BLE BEACONS
    # ==================================

    manager = BeaconManager()

    if manager.pairings:

        print("\nRegistered BLE beacons:")

        for mac, cat in manager.pairings.items():

            print(
                f"{cat}: {mac}"
            )

    else:

        print(
            "WARNING: No paired BLE beacons found.",
            flush=True
        )

    # ==================================
    # CAMERA SETUP
    # ==================================

    picam2 = Picamera2()

    config = picam2.create_preview_configuration(
        main={
            "format": "RGB888",
            "size": CAMERA_RESOLUTION
        }
    )

    picam2.configure(config)

    # ==================================
    # IDENTIFICATION TRACKING
    # ==================================

    previous_cat = None

    consistent_frames = 0

    last_seen_time = time.monotonic()

    # Prevent multiple event records while
    # the same cat remains in view
    event_recorded = False

    camera_started = False
    ble_started = False

    try:

        # ==================================
        # START BLE SCANNER
        # ==================================

        await manager.start()
        ble_started = True

        print(
            "BLE scanner started.",
            flush=True
        )

        # ==================================
        # START CAMERA
        # ==================================

        picam2.start()
        camera_started = True

        print(
            "Raspberry Pi Camera V2 started.",
            flush=True
        )

        print(
            "\nCamera + BLE identification running.",
            flush=True
        )

        if show_window:
            print("Press Q to stop.\n")

        else:
            print("Running without camera window.\n")

        # ==================================
        # MAIN DETECTION LOOP
        # ==================================

        while (
            stop_event is None
            or not stop_event.is_set()
        ):

            # Capture current camera frame
            frame = picam2.capture_array()

            # Process image in worker thread
            # so BLE scanning can continue
            camera_cat, camera_confidence, image = (
                await asyncio.to_thread(
                    get_camera_prediction,
                    model,
                    frame
                )
            )

            current_time = time.monotonic()

            # ==================================
            # CAMERA STABILITY
            # ==================================

            if camera_cat is not None:

                last_seen_time = current_time

                if camera_cat == previous_cat:
                    consistent_frames += 1

                else:
                    previous_cat = camera_cat
                    consistent_frames = 1

            else:

                previous_cat = None
                consistent_frames = 0

            # ==================================
            # RESET AFTER CAT LEAVES
            # ==================================

            if (
                camera_cat is None
                and event_recorded
                and current_time - last_seen_time
                >= RESET_SECONDS
            ):

                event_recorded = False

                print(
                    "\nCamera cleared. "
                    "Ready for next identification.",
                    flush=True
                )

            # ==================================
            # GET BLE RESULT
            # ==================================

            beacon, ble_status = (
                get_ble_prediction(manager)
            )

            ble_cat = (
                beacon["cat"]
                if beacon is not None
                else "None"
            )

            # ==================================
            # CHECK IDENTIFICATION
            # ==================================

            status = "checking"

            if (
                camera_cat is not None
                and consistent_frames >= REQUIRED_FRAMES
            ):

                status = compare_identification(
                    camera_cat,
                    beacon
                )

                if not event_recorded:

                    event = {
                        "timestamp": datetime.now(
                            timezone.utc
                        ).isoformat(),

                        "camera_cat": camera_cat,

                        "camera_confidence": round(
                            camera_confidence,
                            3
                        ),

                        "ble_cat": (
                            beacon["cat"]
                            if beacon is not None
                            else ""
                        ),

                        "ble_mac": (
                            beacon["mac"]
                            if beacon is not None
                            else ""
                        ),

                        "ble_rssi": (
                            round(
                                beacon["rssi"],
                                1
                            )
                            if beacon is not None
                            else ""
                        ),

                        "identification_status": status
                    }

                    # ==================================
                    # PRINT IDENTIFICATION
                    # ==================================

                    print_identification(
                        event,
                        ble_status
                    )

                    # ==================================
                    # SAVE IDENTIFICATION IMAGE
                    # ==================================

                    image_filename = (
                        save_identification_image(
                            image,
                            event
                        )
                    )

                    event["image_file"] = image_filename

                    # ==================================
                    # SAVE LOCAL CSV
                    # ==================================

                    save_event(event)

                    # ==================================
                    # SEND EVENT TO FIREBASE
                    # ==================================

                    if on_event is not None:

                        try:

                            on_event(
                                event.copy()
                            )

                        except Exception as exc:

                            print(
                                "Firebase identification "
                                f"callback error: {exc}",
                                flush=True
                            )

                    # Prevent duplicate event records
                    event_recorded = True

            # ==================================
            # CAMERA DISPLAY
            # ==================================

            if show_window:

                display_camera = (
                    camera_cat
                    if camera_cat is not None
                    else "None"
                )

                cv2.putText(
                    image,
                    f"Camera: {display_camera}",
                    (10, 24),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 255),
                    2
                )

                cv2.putText(
                    image,
                    f"BLE: {ble_cat}",
                    (10, 47),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 255),
                    2
                )

                cv2.putText(
                    image,
                    f"Status: {status.upper()}",
                    (10, 70),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 255),
                    2
                )

                cv2.imshow(
                    "Smart Litter Mat - Camera + BLE",
                    image
                )

                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break

            # Allow BLE callbacks to execute
            await asyncio.sleep(0)

    finally:

        # ==================================
        # CLEAN SHUTDOWN
        # ==================================

        print(
            "\nStopping camera + BLE identification...",
            flush=True
        )

        if camera_started:
            picam2.stop()

        picam2.close()

        if ble_started:
            await manager.stop()

        if show_window:
            cv2.destroyAllWindows()

        print(
            "Camera + BLE identification stopped.",
            flush=True
        )


# ==========================================
# STANDALONE TEST MODE
# ==========================================

if __name__ == "__main__":

    try:

        asyncio.run(
            run_detection(
                on_event=None,
                show_window=True
            )
        )

    except KeyboardInterrupt:

        print(
            "\nIdentification test stopped.",
            flush=True
        )
