# Puurfectly Wired: HX711 weight integration (first test version)

This package is based on the uploaded `main(2).py`. It adds **weight monitoring** without creating cat visits. It does not change or replace your existing `firebase_client.py`.

## 1. Back up the Raspberry Pi files

```bash
cd ~/cat-litter-mat
cp main.py main_before_weight.py
```

## 2. Copy both included `.py` files to `~/cat-litter-mat`

- `main.py` (replaces your previous `main.py`)
- `weight_monitor.py` (new helper, same directory)

Make sure the HX711 program still exists at `~/hx711/bin/simplehx711test`.

## 3. Test initially with cat-profile writes DISABLED

In your regular activated Raspberry Pi Python environment:

```bash
cd ~/cat-litter-mat
unset LITTERMAT_TEST_USER_UID LITTERMAT_TEST_CAT_ID
python3 -m py_compile main.py weight_monitor.py
python3 main.py
```

If the HX711 reader reports GPIO permission errors, STOP the program, then run the **same active Python interpreter** with necessary privileges:

```bash
sudo -E env HOME="$HOME" LITTERMAT_FIREBASE_KEY="$HOME/.config/littermat/firebase-service-account.json" "$(command -v python3)" main.py
```

Do **not** run `simplehx711test` separately at the same time as `main.py`. Both would attempt to use GPIO5/6.

In the terminal, expect e.g.:

```text
HX711: 0.00 lb | EMPTY
HX711: 11.98 lb | MEASURING
HX711: 12.02 lb | STABLE
HX711: 0.00 lb | EMPTY
```

In Firestore, inspect `device_status/mat001` for:

- `weight_lb` (current live measurement, 0 when empty)
- `weight_state` (`empty`, `measuring`, `stable`, `error`)
- `weight_last_stable_lb` (most recent stable cat reading)
- `weight_last_stable_at`, `weight_reading_at`

**Important:** Your existing `firebase_client.py` also mirrors the merged status fields into the user's `status/ammonia` document. That is harmless for this test but can be separated in a later Firebase cleanup.

## 4. Optional: assign stable readings to Okja's existing profile

This is a **manual test mode**. Enable it only when you are specifically weighing Okja, not during general household operation. Find the actual document IDs in Firestore:

```text
users / YOUR_FIREBASE_AUTH_UID / cats / OKJA_CAT_DOCUMENT_ID
```

Then in the **same terminal** before running `main.py`:

```bash
export LITTERMAT_TEST_USER_UID='YOUR_FIREBASE_AUTH_UID'
export LITTERMAT_TEST_CAT_ID='OKJA_CAT_DOCUMENT_ID'
python3 main.py
```

If privileges are needed, use the `sudo -E env ...` command from Step 3 (the exported IDs should pass through via `-E`, if permitted by local sudo configuration).

On a stable placement, the script checks that Okja's cat document **already exists** and has the name `Okja`. It creates **one new document** in `users/{UID}/cats/{OKJA_ID}/weight_measurements` with exactly the existing app fields:

- `weight` — numeric pounds (e.g. `12.02`)
- `timestamp` — Firestore server timestamp

It also updates these fields on Okja's parent cat document:

- `last_measured_weight_lb` — numeric pounds
- `weight_measured_at` — Firestore server timestamp
- `measurement_source` — `manual_test`

It does **not** overwrite the cat profile's existing `weight` value and does **not** create a visit or increase visit count. **Warning:** when manual Okja assignment is enabled, any stable object weighed on the mat will be saved as Okja, so use this mode only with Okja and disable it before testing calibration weights/other cats. One profile update is attempted per placement after a stable reading; removing the weight resets the detector for the next placement.

To disable manual Okja attribution again:

```bash
unset LITTERMAT_TEST_USER_UID LITTERMAT_TEST_CAT_ID
```

**Flutter display caveat:** Firestore receiving these fields does not automatically make them appear in the PUUR app. Because the Pi now adds a document to the app's existing `weight_measurements` subcollection, an app screen already listening to that collection should show the new history item. However, the exact app code was not accessible, so we cannot guarantee the UI refreshes or that its main profile `weight` field updates. No Flutter code is included in this package.

## 5. Notes before evaluating accuracy

- REF `-279`, ZERO `-424601`; calibration in grams, pounds shown in terminal.
- Current prototype `STABLE_WINDOW=7`, spread limit `0.5 lb`, and presence threshold `1.0 lb` are preliminary. They should be tuned using the enclosure and real cats.
- Verify 2, 3, 5 lb and corner-position tests against the **±0.25 lb** requirement; a single Okja reading is not a complete accuracy test.
- The stable reading is latched per placement; it is not a verified litter-box visit. Only the first stable measurement is recorded; improvements such as measuring at the end of a full cat visit can come later.
- After changing sensor mounting or wiring, recalibrate and update REF/ZERO in `weight_monitor.py`.

## 6. Confirm Firebase and the app

1. Keep Okja on the mat until the terminal says `STABLE` and `Firebase: Okja weight history saved...`.
2. In Firestore, expand `users/{UID}/cats/{OKJA_ID}/weight_measurements` and look for a **new** document containing `weight` (number in pounds) and `timestamp` (timestamp).
3. Open PUUR as the same signed-in user and inspect Okja's weight history. If Firestore has the new document but PUUR does not show it, check the app's collection query, history screen refresh, and filter rules; do not change the Firestore schema again until the Dart code is inspected.
4. Stop the script (`Ctrl+C`) and `unset LITTERMAT_TEST_USER_UID LITTERMAT_TEST_CAT_ID` before using other cats.
