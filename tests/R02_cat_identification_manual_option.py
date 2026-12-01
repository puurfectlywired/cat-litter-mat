"""R02: independent, live-camera YOLO identification retest.

Choose manual or automatic capture when starting a test. Manual mode saves
only on S and never automatically. Both modes wait for an independent new
presentation before rearming. Use N to record a missed detection when a cat
was presented but YOLO did not identify it.

Run this script from tests/ inside the cat-litter-mat repository.
"""

import os
os.environ["QT_QPA_PLATFORM"] = "xcb"

import csv
import shutil
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from picamera2 import Picamera2
from ultralytics import YOLO


# =========================
# PATHS / SETTINGS
# =========================
PROJECT_DIR = Path(__file__).resolve().parent.parent
MODEL_PATH = PROJECT_DIR / "models" / "v3" / "best_ncnn_model"

# Preserve the original R02_v3_results.csv and its photos.
RESULTS_DIR = PROJECT_DIR / "test_results" / "R02" / "enclosure_retest"
IMAGES_DIR = RESULTS_DIR / "trial_images"
LOG_FILE = RESULTS_DIR / "R02_enclosure_results.csv"
ARCHIVE_DIR = RESULTS_DIR / "archived_tests"

CATS = ["Kujza", "Okja", "Zeusu"]
TRIALS_REQUIRED = 20
MIN_CORRECT = 18
CONFIDENCE = 0.35          # Match the original R02 test configuration
IMAGE_SIZE = 320          # Match the original R02 test configuration
CAMERA_RESOLUTION = (416, 320)

STABLE_FRAMES = 3         # Same prediction on 3 consecutive frames
CLEAR_SECONDS = 3.0      # No YOLO detections for 3 s before a new trial

# The installed camera is sideways: start with counter-clockwise rotation.
# Press O in the live preview to cycle orientations if it is not correct.
ROTATION_OPTIONS = [
    ("90 CCW", cv2.ROTATE_90_COUNTERCLOCKWISE),
    ("180", cv2.ROTATE_180),
    ("90 CW", cv2.ROTATE_90_CLOCKWISE),
    ("No rotation", None),
]

CSV_FIELDS = [
    "timestamp", "trial", "actual_cat", "predicted_cat",
    "confidence_percent", "result", "image_file"
]

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)


# =========================
# RESULT RECORDING
# =========================
def save_trial(annotated_frame, actual_cat, predicted_cat, confidence_percent,
               cat_trials):
    """Write one annotated photo and one CSV row for a scored trial."""
    trial_number = len(cat_trials) + 1
    now = datetime.now()
    stamp = now.strftime("%Y-%m-%d_%H-%M-%S_%f")
    passed = predicted_cat.casefold() == actual_cat.casefold()
    status = "PASS" if passed else "FAIL"

    label = predicted_cat.replace(" ", "_").replace("/", "_")
    filename = f"{actual_cat}_trial{trial_number:02d}_{label}_{status}_{stamp}.jpg"
    image_path = IMAGES_DIR / filename

    # Add test identity/results above the YOLO-annotated camera frame.
    header = np.zeros((62, annotated_frame.shape[1], 3), dtype=np.uint8)
    header[:] = (40, 35, 40)
    cv2.putText(header, f"R02 | {actual_cat} | Trial {trial_number}/20",
                (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (255, 255, 255), 1,
                cv2.LINE_AA)
    cv2.putText(header, f"{predicted_cat} ({confidence_percent:.1f}%) | {status}",
                (8, 47), cv2.FONT_HERSHEY_SIMPLEX, 0.48,
                (135, 230, 135) if passed else (130, 130, 255), 1, cv2.LINE_AA)
    saved_image = np.vstack((header, annotated_frame))
    if not cv2.imwrite(str(image_path), saved_image):
        raise RuntimeError(f"Could not save trial image: {image_path}")

    row = {
        "timestamp": now.isoformat(timespec="seconds"),
        "trial": str(trial_number),
        "actual_cat": actual_cat,
        "predicted_cat": predicted_cat,
        "confidence_percent": f"{confidence_percent:.1f}",
        "result": status,
        "image_file": filename,
    }
    with LOG_FILE.open("a", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writerow(row)

    cat_trials.append(row)
    print(
        f"Trial {trial_number}/20 | Actual: {actual_cat} | "
        f"Predicted: {predicted_cat} | Confidence: {confidence_percent:.1f}% "
        f"| {status} | Image: {filename}",
        flush=True,
    )
    return row


# =========================
# RESUME / START NEW TEST
# =========================
def load_existing_results():
    """Read all cats' current results from the shared retest CSV."""
    if not LOG_FILE.exists() or LOG_FILE.stat().st_size == 0:
        return []
    with LOG_FILE.open("r", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != CSV_FIELDS:
            raise RuntimeError(
                f"Unexpected CSV columns in {LOG_FILE}. "
                "Please inspect the CSV before continuing."
            )
        return list(reader)


def archive_and_reset_cat(actual_cat, all_rows):
    """Archive selected cat's results/photos, then reset only that cat.

    The other cats' CSV rows and photos remain unchanged. The original
    photographs are only removed after they are safely copied to the archive
    and the shared CSV is updated.
    """
    old_rows = [row for row in all_rows if row["actual_cat"] == actual_cat]
    if not old_rows:
        print(f"No previous trials for {actual_cat}; starting at 0/20.")
        return all_rows

    archive_name = datetime.now().strftime(f"{actual_cat}_%Y%m%d_%H%M%S_%f")
    destination = ARCHIVE_DIR / archive_name
    archive_images = destination / "trial_images"
    archive_images.mkdir(parents=True, exist_ok=False)
    archived_csv = destination / f"{actual_cat}_results.csv"

    with archived_csv.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(old_rows)

    # Copy photos first. If copying raises an error, the active test log
    # and existing photos are still intact.
    copied_paths = []
    for row in old_rows:
        image_name = Path(row.get("image_file", "")).name
        if not image_name:
            print(f"Warning: archived trial {row.get('trial')} has no image name.")
            continue
        original = IMAGES_DIR / image_name
        if original.is_file():
            shutil.copy2(original, archive_images / image_name)
            copied_paths.append(original)
        else:
            print(f"Warning: image not found for archived trial: {original}")

    # Replace the current CSV atomically, retaining other cats' results.
    retained_rows = [row for row in all_rows if row["actual_cat"] != actual_cat]
    temp_log = LOG_FILE.with_name(LOG_FILE.name + ".tmp")
    with temp_log.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(retained_rows)
    os.replace(temp_log, LOG_FILE)

    # Do not remove an image that happens to be used by a remaining row.
    retained_images = {Path(r.get("image_file", "")).name for r in retained_rows}
    for original in copied_paths:
        if original.name not in retained_images:
            original.unlink(missing_ok=True)

    print(f"Archived {len(old_rows)} old {actual_cat} trials to: {destination}")
    print(f"Starting a new {actual_cat} test at 0/{TRIALS_REQUIRED}.")
    return retained_rows


def choose_test_mode(actual_cat):
    """Return the selected cat's trials; allow resume or archived restart."""
    all_rows = load_existing_results()
    cat_trials = [row for row in all_rows if row["actual_cat"] == actual_cat]
    count = len(cat_trials)
    correct = sum(row["result"] == "PASS" for row in cat_trials)

    print(f"\n{actual_cat}: {count}/{TRIALS_REQUIRED} recorded trials "
          f"({correct} correct)")
    if count == 0:
        print("No existing trials for this cat. Starting a new test.")
        return []

    print("\n1. Resume previous test (keep existing results)")
    print("2. Start new test (archive this cat's previous results/photos)")
    while True:
        option = input("Choose 1 or 2: ").strip()
        if option == "1":
            if count >= TRIALS_REQUIRED:
                print("This cat already has 20 trials. Choose 2 to start a new test.")
                continue
            print(f"Resuming {actual_cat} at trial {count + 1}/{TRIALS_REQUIRED}.")
            return cat_trials
        if option == "2":
            confirmation = input(
                f"Archive {count} {actual_cat} trial(s) and restart at 0/20? "
                "Type YES to confirm: "
            ).strip()
            if confirmation == "YES":
                archive_and_reset_cat(actual_cat, all_rows)
                return []
            print("Restart cancelled; previous results are unchanged.")
            continue
        print("Please enter 1 or 2.")


# =========================
# CAPTURE MODE
# =========================
def choose_capture_mode(actual_cat):
    """Manual capture is the default for Okja; other cats default to auto."""
    default = "1" if actual_cat.casefold() == "okja" else "2"
    print("\nCAPTURE MODE")
    print("1. Manual: press S to score each presentation (recommended for Okja)")
    print("2. Automatic: save when YOLO sees a stable prediction")
    while True:
        choice = input(f"Choose 1 or 2 [default {default}]: ").strip() or default
        if choice in ("1", "2"):
            mode = "MANUAL" if choice == "1" else "AUTOMATIC"
            print(f"Capture mode: {mode}\n")
            return mode
        print("Please enter 1 or 2.")


# =========================
# LIVE PREVIEW / STATUS PANEL
# =========================
def draw_preview(camera_image, actual_cat, predicted_cat, confidence_percent,
                 completed, correct, state, candidate_count, clear_elapsed,
                 rotation_name, paused, recent_result, capture_mode):
    """Live YOLO preview on the left, readable test status on the right."""
    canvas_h = 640
    video_w = 620
    panel_w = 385
    canvas = np.zeros((canvas_h, video_w + panel_w, 3), dtype=np.uint8)
    canvas[:, :video_w] = (36, 33, 36)
    canvas[:, video_w:] = (245, 236, 234)  # Warm cream #F5ECEA (BGR)

    h, w = camera_image.shape[:2]
    scale = min((video_w - 16) / w, (canvas_h - 16) / h)
    resized = cv2.resize(camera_image,
                         (max(1, round(w * scale)), max(1, round(h * scale))))
    y = (canvas_h - resized.shape[0]) // 2
    x = (video_w - resized.shape[1]) // 2
    canvas[y:y + resized.shape[0], x:x + resized.shape[1]] = resized

    pink = (179, 166, 217)  # #D9A6B3 in BGR
    dark = (65, 47, 69)
    gray = (113, 96, 113)
    px = video_w + 24

    cv2.rectangle(canvas, (video_w, 0), (video_w + panel_w, 64), pink, -1)
    cv2.putText(canvas, "R02 - CAT IDENTIFICATION", (px, 39),
                cv2.FONT_HERSHEY_SIMPLEX, 0.64, dark, 2, cv2.LINE_AA)

    def line(y_pos, label, value, value_color=dark):
        cv2.putText(canvas, label, (px, y_pos),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.47, gray, 1, cv2.LINE_AA)
        cv2.putText(canvas, value, (px, y_pos + 25),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.68, value_color, 2, cv2.LINE_AA)

    line(100, "ACTUAL CAT", actual_cat)
    line(167, "LIVE YOLO PREDICTION", predicted_cat[:29])
    line(235, "CONFIDENCE", f"{confidence_percent:.1f}%")
    line(303, "TRIALS COMPLETED", f"{completed} / {TRIALS_REQUIRED}  |  Correct: {correct}")

    if completed >= TRIALS_REQUIRED:
        message = "COMPLETE"
    elif paused:
        message = "PAUSED - press P"
    elif state == "WAIT_FOR_CLEAR":
        message = f"Wait for clear: {clear_elapsed:.1f}/{CLEAR_SECONDS:.0f}s"
    elif capture_mode == "MANUAL":
        message = "READY - press S to save trial"
    elif candidate_count:
        message = f"Confirming: {candidate_count}/{STABLE_FRAMES}"
    else:
        message = "READY - bring cat into view"

    cv2.putText(canvas, f"{capture_mode} CAPTURE", (px, 371),
                cv2.FONT_HERSHEY_SIMPLEX, 0.47, gray, 1, cv2.LINE_AA)
    cv2.putText(canvas, message[:37], (px, 399),
                cv2.FONT_HERSHEY_SIMPLEX, 0.52, dark, 1, cv2.LINE_AA)

    cv2.putText(canvas, "LAST SAVED TRIAL", (px, 445),
                cv2.FONT_HERSHEY_SIMPLEX, 0.47, gray, 1, cv2.LINE_AA)
    cv2.putText(canvas, recent_result[:36], (px, 470),
                cv2.FONT_HERSHEY_SIMPLEX, 0.50, dark, 1, cv2.LINE_AA)

    cv2.line(canvas, (px, 496), (video_w + panel_w - 20, 496), pink, 2)
    cv2.putText(canvas, "N: no detection     S: manual save", (px, 519),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, dark, 1, cv2.LINE_AA)
    cv2.putText(canvas, "P: pause/resume   R: rearm", (px, 545),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, dark, 1, cv2.LINE_AA)
    cv2.putText(canvas, "O: rotate camera   Q: quit", (px, 570),
                cv2.FONT_HERSHEY_SIMPLEX, 0.42, dark, 1, cv2.LINE_AA)
    cv2.putText(canvas, f"Camera: {rotation_name}", (px, 611),
                cv2.FONT_HERSHEY_SIMPLEX, 0.46, gray, 1, cv2.LINE_AA)
    return canvas


def run_test():
    print("\n=== R02 CAT IDENTIFICATION - ENCLOSURE RETEST ===")
    for index, cat in enumerate(CATS, start=1):
        print(f"{index}. {cat}")
    choice = input("Select actual cat (1-3): ").strip()
    if choice not in ("1", "2", "3"):
        raise SystemExit("Invalid cat selection.")
    actual_cat = CATS[int(choice) - 1]

    cat_trials = choose_test_mode(actual_cat)
    capture_mode = choose_capture_mode(actual_cat)

    if not LOG_FILE.exists() or LOG_FILE.stat().st_size == 0:
        with LOG_FILE.open("w", newline="") as handle:
            csv.DictWriter(handle, fieldnames=CSV_FIELDS).writeheader()

    print("\nLoading YOLO model...")
    model = YOLO(str(MODEL_PATH), task="detect")
    print("Model classes:", model.names)
    print("Actual cat:", actual_cat)
    print("Previous retest trials:", len(cat_trials))
    print("\nKeep camera view empty for 3 seconds to arm the first trial.")
    if capture_mode == "MANUAL":
        print("MANUAL: press S to record the current YOLO prediction; no automatic saves.")
        print("Press S at a consistent point in every presentation, even if YOLO is wrong.")
    else:
        print("AUTOMATIC: stable detections are saved without pressing S.")
    print("Move the cat out of the camera view between independent trials.")
    print("N = record a missed cat when it WAS presented to the camera.")
    print("S = save current prediction; P = pause/resume capture.")
    print("O = rotate camera; R = rearm after an actual new presentation; Q = quit.")
    print("Click the camera preview window to give it keyboard focus.\n")

    picam2 = Picamera2()
    config = picam2.create_preview_configuration(
        main={"format": "RGB888", "size": CAMERA_RESOLUTION}
    )
    picam2.configure(config)

    rotation_index = 0
    state = "WAIT_FOR_CLEAR"
    clear_since = None
    candidate_label = None
    candidate_count = 0
    paused = False
    recent_result = "None yet"
    camera_started = False

    try:
        picam2.start()
        camera_started = True
        while len(cat_trials) < TRIALS_REQUIRED:
            frame = picam2.capture_array()
            rotation_name, rotation_code = ROTATION_OPTIONS[rotation_index]
            if rotation_code is not None:
                frame = cv2.rotate(frame, rotation_code)

            result = model(
                frame, imgsz=IMAGE_SIZE, conf=CONFIDENCE, verbose=False
            )[0]
            annotated = result.plot()
            boxes = result.boxes
            predicted_cat = "No detection"
            confidence_percent = 0.0
            detection_count = len(boxes) if boxes is not None else 0

            if detection_count == 1:
                class_id = int(boxes.cls[0].item())
                predicted_cat = str(model.names[class_id])
                confidence_percent = float(boxes.conf[0].item()) * 100
            elif detection_count > 1:
                predicted_cat = "Multiple detections"

            current_time = time.monotonic()
            if detection_count == 0:
                if clear_since is None:
                    clear_since = current_time
            else:
                clear_since = None

            clear_elapsed = (current_time - clear_since) if clear_since is not None else 0.0

            if state == "WAIT_FOR_CLEAR":
                candidate_label = None
                candidate_count = 0
                if clear_elapsed >= CLEAR_SECONDS and not paused:
                    state = "ARMED"
                    print("Ready for next independent presentation.", flush=True)

            elif state == "ARMED" and not paused and capture_mode == "AUTOMATIC":
                if detection_count > 0:
                    if predicted_cat == candidate_label:
                        candidate_count += 1
                    else:
                        candidate_label = predicted_cat
                        candidate_count = 1
                else:
                    candidate_label = None
                    candidate_count = 0

                if candidate_count >= STABLE_FRAMES:
                    row = save_trial(annotated, actual_cat, predicted_cat,
                                     confidence_percent, cat_trials)
                    recent_result = f"{row['predicted_cat']} - {row['result']}"
                    state = "WAIT_FOR_CLEAR"
                    clear_since = None
                    candidate_label = None
                    candidate_count = 0

            completed = len(cat_trials)
            correct = sum(row["result"] == "PASS" for row in cat_trials)
            preview = draw_preview(
                annotated, actual_cat, predicted_cat, confidence_percent,
                completed, correct, state, candidate_count, clear_elapsed,
                rotation_name, paused, recent_result, capture_mode,
            )
            cv2.imshow("R02 - Live Cat Identification", preview)
            key = cv2.waitKey(1) & 0xFF

            if key == ord("q"):
                break
            elif key == ord("p"):
                paused = not paused
                candidate_label = None
                candidate_count = 0
                print("Capture", "PAUSED" if paused else "RESUMED", flush=True)
            elif key == ord("o"):
                rotation_index = (rotation_index + 1) % len(ROTATION_OPTIONS)
                state = "WAIT_FOR_CLEAR"
                clear_since = None
                candidate_label = None
                candidate_count = 0
                print("Camera rotation:", ROTATION_OPTIONS[rotation_index][0], flush=True)
            elif key == ord("r"):
                # Manual recovery only after cat really leaves; not a way to
                # turn one continuous presentation into multiple R02 trials.
                state = "ARMED"
                clear_since = None
                candidate_label = None
                candidate_count = 0
                print("Manually rearmed (use only after cat has left).", flush=True)
            elif key in (ord("s"), ord("n")):
                if paused:
                    print("Capture paused. Press P to resume.", flush=True)
                    continue
                if state != "ARMED":
                    print("Not ready: wait until the cat leaves and the camera clears.", flush=True)
                    continue
                if key == ord("n"):
                    forced_prediction = "No detection"
                    forced_confidence = 0.0
                else:
                    forced_prediction = predicted_cat
                    forced_confidence = confidence_percent
                row = save_trial(annotated, actual_cat, forced_prediction,
                                 forced_confidence, cat_trials)
                recent_result = f"{row['predicted_cat']} - {row['result']}"
                state = "WAIT_FOR_CLEAR"
                clear_since = None
                candidate_label = None
                candidate_count = 0

        completed = len(cat_trials)
        correct = sum(row["result"] == "PASS" for row in cat_trials)
        print(f"\n=== {actual_cat.upper()} RETEST SUMMARY ===")
        print(f"Correct: {correct}/{completed}")
        print(f"Accuracy: {correct / completed * 100:.1f}%" if completed else "No trials recorded.")
        if completed == TRIALS_REQUIRED:
            print("R02 RESULT:", "PASS" if correct >= MIN_CORRECT else "FAIL")
        else:
            print("R02 RESULT: INCOMPLETE")
    finally:
        if camera_started:
            picam2.stop()
        cv2.destroyAllWindows()

    print(f"\nRetest CSV saved to: {LOG_FILE}")
    print(f"Retest photos saved to: {IMAGES_DIR}")


if __name__ == "__main__":
    run_test()
