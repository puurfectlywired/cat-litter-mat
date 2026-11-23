# Puurfectly Wired — final integration candidate

This is an overlay for the November 22 Pi repository, not a replacement repository. It does not contain credentials, the NCNN model, or `paired_beacons.json`; keep the existing ones on the Pi. No live Firebase writes or Raspberry Pi hardware tests were performed during preparation.

## Install on a separate branch

Stop the old main.py and any sensor or camera test first. In the Pi terminal:

```bash
cd ~/cat-litter-mat
git status --short
git switch -c final-integration
```

If that branch already exists, use `git switch final-integration` instead. Copy the overlay ZIP to the Pi, extract it into a temporary folder and copy its contents into `~/cat-litter-mat` (the ZIP uses relative paths). Review `git diff` and `git status`. Do not overwrite the existing pairing JSON or credential file. Use the same active Python environment that successfully ran the older program.

```bash
cd ~/cat-litter-mat
python3 tests/test_visit_logic.py
python3 -m py_compile main.py config.py visit_camera.py visit_tracker.py visit_storage.py firebase_client.py firebase_beacon_pairing.py ammonia_monitor.py weight_monitor.py beacon_manager.py
python3 main.py
```

If GPIO access requires sudo, use the established command from our previous setup, preserving HOME and the Firebase key path and using the same virtual environment interpreter. Do not run HX711 or camera tests concurrently. The expected HX711 executable is `~/hx711/bin/simplehx711test`. Use `Ctrl+C` to stop.

## First test: ammonia only

The system starts the fan, weight and camera/BLE workers as well. Keep the mat empty while testing ammonia. The old 5-minute baseline is deliberately invalidated by the 15-minute setting; the device waits for a clean calibration request. The 5-minute warmup remains separate. With the Firebase console, under the configured demonstration UID, create the document `users/{uid}/commands/ammonia/requests/initial_test_001`, with fields `command` (string) = `initial_calibration`, `status` (string) = `pending`. The Pi uses the existing demonstration account UID by default (override with `LITTERMAT_USER_UID` only when intentionally changing the test account). Command changes from pending to processing/in_progress to completed or failed. Check `users/{uid}/status/ammonia` for calibration status, baseline and live readings. When already warm, the baseline takes 15 minutes; from a cold process start allow the remaining warmup plus 15 minutes. Use clean litter in its normal location. Do not start a second calibration during this one.

10% is retained for testing. The reset threshold is provisionally 5% with 5 consecutive low readings; the previous baseline logic is not a ppm measurement. Configure the threshold in config.py and restart before testing a new value; changing the alert threshold does not require a new baseline. Log clean readings and dirty exposures in the final enclosure before selecting 10%, 15% or 20%. Record changes to the R07 procedure (5-min warmup plus 15-min baseline). A saved baseline is account-scoped and survives restart if its calibration duration matches. Do not delete the baseline file during cleanup.

## Next tests

- Inspect local `paired_beacons.json` on the actual Pi without altering it. The uploaded ZIP contains a test assignment named `faith`, not a complete three-cat configuration. Pair the three name-based profiles using the migrated app or the console command path below. The Pi still uses the local JSON for persistent pairing and mirrors assignments into profiles after a successful pair/unpair command. Confirm R09 after restarting. Do not test two scanners concurrently.
- Test each cat individually. Observe the terminal's visit completion message and `identification_logs`. Weights are median stable windows biased toward the upper stable plateau; entry/release thresholds and stability are still experimental. Measure the R06 time from completion to app display. A pending confirmation is not a completed automatic visit for testing purposes.
- Test a camera/BLE disagreement, ambiguous weight, rejection, confirmation and repeat sync. A conflict is sent for review even if two sources agree; this is deliberately conservative. A Yes response only creates a normal record if a registered cat and valid stable weight (1–40 lb) exist; otherwise the event is retained as `confirmed_no_valid_weight`. No response writes no visit. Camera failure can result in a pending event without an image; missing animal evidence is ignored. Pending images and upload errors are locally spooled until the event is committed. A power loss during an active visit may lose that in-progress event; completed spooled events persist.
- The existing manual weight attribution mode has been removed from main.py. The standalone R01 script remains; use it only with main.py stopped. The old R02 script measures camera-only detections, not the fused final system. We need a final fused R02 log and test the actual app for R05/R06/R08/R10.

## Cleanup (after the overlay runs)

Remove exactly the duplicate root continuous test and obsolete empty weight stub (not weight_monitor.py):

```bash
git rm combined_system_test_continuous.py weight.py
```

Keep `tests/combined_system_test_continuous.py` (identical copy). Git history preserves deleted source files. Check old `backups/` for any unique changes before removing; backup Python files are not used by main.py. Keep all test data and models for now, even if no longer on the runtime path. `cat_detection.py` and `Cats_check_v3.py` are legacy diagnostics and can be archived after successful final tests. Existing tests may need import-path or legacy Firestore-path adjustments; do not run the legacy Firebase command tests against the demo account. Keep `paired_beacons.json` locally; later remove it from version control with `git rm --cached paired_beacons.json` only after ensuring all team members have their own local backup and adding an ignore entry. Do not remove the file on the Pi.

## Verification already performed

Python syntax compilation on the changed runtime modules; four offline unit tests (weight matching ranges/ambiguity, decision policy, simulated one-visit completion, rejection of weight-only objects). No hardware, Firebase rules, real uploads, app behavior, timing, or actual requirements were validated. In particular check camera/LED/fan, Bluetooth permissions, reconnect behavior, storage upload rights, and account ownership before normal use.
