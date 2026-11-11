import os
os.environ["QT_QPA_PLATFORM"] = "xcb"

import csv
from datetime import datetime
from pathlib import Path

import cv2
from picamera2 import Picamera2
from ultralytics import YOLO


# =========================
# PATHS / SETTINGS
# =========================
PROJECT_DIR = Path(__file__).resolve().parent.parent
MODEL_PATH = PROJECT_DIR / "models" / "v3" / "best_ncnn_model"

RESULTS_DIR = PROJECT_DIR / "test_results" / "R02"
IMAGES_DIR = RESULTS_DIR / "trial_images"
LOG_FILE = RESULTS_DIR / "R02_v3_results.csv"

CATS = ["Kujza", "Okja", "Zeusu"]
TRIALS_REQUIRED = 20
MIN_CORRECT = 18
CONFIDENCE = 0.35

RESULTS_DIR.mkdir(parents=True, exist_ok=True)
IMAGES_DIR.mkdir(parents=True, exist_ok=True)


# =========================
# CHOOSE ACTUAL CAT
# =========================
print("\n=== R02 CAT IDENTIFICATION TEST ===")
for i, cat in enumerate(CATS, start=1):
    print(f"{i}. {cat}")

choice = input("Select actual cat (1-3): ").strip()

if choice not in ("1", "2", "3"):
    raise SystemExit("Invalid cat selection.")

actual_cat = CATS[int(choice) - 1]


# =========================
# LOAD EXISTING CSV RESULTS
# =========================
existing = []

if LOG_FILE.exists():
    with LOG_FILE.open("r", newline="") as file:
        existing = list(csv.DictReader(file))

cat_trials = [row for row in existing if row["actual_cat"] == actual_cat]

if len(cat_trials) >= TRIALS_REQUIRED:
    raise SystemExit(f"{actual_cat} already has 20 recorded trials.")


# =========================
# CREATE CSV HEADER IF NEEDED
# =========================
if not LOG_FILE.exists() or LOG_FILE.stat().st_size == 0:
    with LOG_FILE.open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow([
            "timestamp",
            "trial",
            "actual_cat",
            "predicted_cat",
            "confidence_percent",
            "result",
            "image_file"
        ])


# =========================
# LOAD MODEL
# =========================
model = YOLO(str(MODEL_PATH), task="detect")

print("\nModel classes:", model.names)
print("Actual cat:", actual_cat)
print("Previous trials:", len(cat_trials))
print("\nS = Save current detection as trial")
print("N = Save current frame as NO DETECTION trial")
print("Q = Quit\n")


# =========================
# CAMERA SETUP
# =========================
picam2 = Picamera2()
config = picam2.create_preview_configuration(
    main={"format": "RGB888", "size": (416, 320)}
)
picam2.configure(config)


try:
    picam2.start()

    while len(cat_trials) < TRIALS_REQUIRED:
        frame = picam2.capture_array()

        results = model(
            frame,
            imgsz=320,
            conf=CONFIDENCE,
            verbose=False
        )

        result = results[0]
        image = result.plot()

        boxes = result.boxes
        predicted_cat = "No detection"
        confidence_percent = 0.0

        if boxes is not None and len(boxes) == 1:
            class_id = int(boxes.cls[0].item())
            predicted_cat = model.names[class_id]
            confidence_percent = float(boxes.conf[0].item()) * 100

        elif boxes is not None and len(boxes) > 1:
            predicted_cat = "Multiple detections"
            confidence_percent = 0.0

        completed = len(cat_trials)
        correct = sum(row["result"] == "PASS" for row in cat_trials)

        # Live status text on image
        cv2.putText(
            image,
            f"Actual: {actual_cat} | Trial: {completed + 1}/20",
            (10, 22),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            2
        )

        cv2.putText(
            image,
            f"Saved correct: {correct}/{completed}",
            (10, 44),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.5,
            (255, 255, 255),
            2
        )

        cv2.putText(
            image,
            "S: Save trial | N: No detection | Q: Quit",
            (10, image.shape[0] - 12),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.42,
            (255, 255, 255),
            1
        )

        cv2.imshow("R02 - Cat Identification V3", image)
        key = cv2.waitKey(1) & 0xFF

        if key == ord("q"):
            break

        if key not in (ord("s"), ord("n")):
            continue

        if key == ord("n"):
            predicted_cat = "No detection"
            confidence_percent = 0.0

        trial_number = completed + 1
        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

        status = "PASS" if predicted_cat == actual_cat else "FAIL"

        image_filename = (
            f"{actual_cat}_trial{trial_number:02d}_"
            f"{predicted_cat.replace(' ', '_')}_{status}_{timestamp}.jpg"
        )
        image_path = IMAGES_DIR / image_filename

        # Save the annotated image that was visible on screen
        cv2.imwrite(str(image_path), image)

        row = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "trial": str(trial_number),
            "actual_cat": actual_cat,
            "predicted_cat": predicted_cat,
            "confidence_percent": f"{confidence_percent:.1f}",
            "result": status,
            "image_file": image_filename
        }

        with LOG_FILE.open("a", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=list(row.keys()))
            writer.writerow(row)

        cat_trials.append(row)

        print(
            f"Trial {trial_number}/20 | "
            f"Actual: {actual_cat} | "
            f"Predicted: {predicted_cat} | "
            f"Confidence: {confidence_percent:.1f}% | "
            f"{status} | "
            f"Image: {image_filename}",
            flush=True
        )

    correct = sum(row["result"] == "PASS" for row in cat_trials)
    total = len(cat_trials)

    if total:
        accuracy = correct / total * 100

        print(f"\n=== {actual_cat.upper()} SUMMARY ===")
        print(f"Correct: {correct}/{total}")
        print(f"Accuracy: {accuracy:.1f}%")

        if total == TRIALS_REQUIRED:
            print("R02 RESULT:", "PASS" if correct >= MIN_CORRECT else "FAIL")
        else:
            print("R02 RESULT: INCOMPLETE")

finally:
    picam2.stop()
    cv2.destroyAllWindows()

print(f"\nCSV saved to: {LOG_FILE}")
print(f"Trial images saved to: {IMAGES_DIR}")
