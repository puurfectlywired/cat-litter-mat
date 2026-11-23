# PUUR mobile app — Pi integration contract (candidate)

All paths are beneath `users/{signed-in Firebase Auth UID}`. The only physical prototype is currently assigned to the Puurfectly Wired account, whose model recognizes only Okja, Kujza, Zeusu. Other users may register and manage profiles/history independently, but cannot control this mat. Use the exact case of cat document names. Do not use auto-generated legacy cat document IDs for the demo cats. Do not delete existing documents until history has been migrated.

## Path map

| Relative path | Meaning |
|---|---|
| `devices/mat001` | Pi-maintained assigned=true, online, updated_at heartbeat; no client writes |
| `status/ammonia` | Existing live status stream, also contains live weight fields for compatibility |
| `commands/ble` | Single BLE command/response mailbox; preserve one request at a time |
| `commands/ammonia/requests/{requestId}` | Independent ammonia requests |
| `cats/{catId}/litter_visits/{visitId}` | visit=true, weight (lb), timestamp, cat_id, device_id, identification_method |
| `cats/{catId}/weight_measurements/{visitId}` | weight (lb), timestamp, measurement_source=litter_mat, device_id, identification_method |
| `cats/{catId}/identification_alerts/{visitId}` | Pending or reviewed cat-specific identification |
| `identification_alerts/{visitId}` | Unassigned identification requiring cat selection |
| `identification_logs/{visitId}` | Pi-only authoritative identification results and feedback |
| `active_alerts/{alertId}` | Existing ammonia alert fields: type, device_id, created_at, reading_at, percent_increase, status=new |

## BLE changes

Edit `lib/services/BLE_pairing_service.dart` and `lib/views/BLE/BLE_pairing.dart`. Replace all legacy device_commands references with the signed-in user's commands/ble document. Keep the request_id filter and status stream. Send a unique `request_id`, `status: pending`, `command`: scan / confirm / unpair / cancel / list. For scan include cat_id, for confirm include `cat` and `cat_id` (exact profile ID) AND the `mac` returned from the scan (`tagId` in existing function); for unpair include `cat` and `cat_id`. Wait for prior command result before issuing another. Do not allow another phone to overwrite an in-flight request; use a transaction and disable the control while busy. The Pi owns `ble_mac`, `ble_status`, `ble_device_id`, `ble_paired_at` in the profile; remove client writes in savePairedTag and unpair cleanup, and rely on snapshot updates. Only the configured prototype account and supported cat IDs may use this workflow. The initial mailbox is created by the Pi; disable controls when missing/offline.

## Calibration onboarding and settings

Edit `lib/services/ammonia_service.dart` and `lib/views/settings/settings.dart`. Add **Initial Mat Calibration** (or Calibrate Mat) button. Explain that litter must be clean, mat empty, fan vents unobstructed, mat connected and in its normal location. This is the MQ137 clean-litter baseline calibration, not an HX711 mechanical recalibration. Create a new request doc with `command: initial_calibration`, `status: pending`. Existing Litter Cleaned button uses same path with `command: litter_cleaned`. Optional Recalibrate uses `recalibrate`. Watch the command document and status/ammonia. Statuses: pending, processing, in_progress, completed, failed. Status document fields include `calibration_status` (required/warming_up/in_progress/complete/error), `calibration_duration_seconds: 900`, `calibration_started_at` (ISO UTC string or null), `warmup_remaining_seconds`, `baseline`, `alert_threshold_percent`. The remaining warmup is an initial estimate, not continuously updated. Use calibration_started_at for the countdown; show completion only from Pi acknowledgement. If calibration is already running, disable the button. Do not trigger automatically at signup: user must confirm clean litter. Non-connected accounts can sign up and create profiles, but display Mat not connected in Settings.

## Identification confirmation

Add the per-cat alerts stream and a general unassigned stream on the existing Alerts page. Show status=pending, original `timestamp` (Firestore Timestamp), `weight` (nullable), `cat_id`, `camera_cat`, `camera_confidence` (0–1), `ble_cat`, `ble_rssi`, `weight_cat`, `weight_match`, `image_path` (nullable Storage object path). Load image through authenticated Firebase Storage reference to `image_path` rather than making a public URL. If no image, indicate image unavailable. Yes or No updates only `user_response` string (`yes` or `no`) on the existing alert. For an unassigned alert, Yes additionally sends `selected_cat` with a registered supported cat ID. Do not write status or create a history document from Flutter. Wait for Pi acknowledgement (`confirmed`, `rejected`, or `confirmed_no_valid_weight`). Use original event timestamp, not response time. Rejected images are preserved for review and are not assumed to have a known true class. Consider allowing the user to identify the actual cat in a later training-feedback feature.

## Visit and weight display

Extend `lib/models/litter_visit_model.dart` with nullable numeric `weight` using `(data['weight'] as num?)?.toDouble()` to support old data. Display the measured weight on the corresponding visit, not just the independent weight graph. Both documents use the same visitId and timestamp. `weight` on the profile is user-entered; `last_measured_weight_lb`, `weight_measured_at`, `measurement_source` are Pi-managed fields. The Pi reads only verified litter_mat weights for historical identification references. Reports continue to use existing collections. Retest R08 and R10, including old documents with no visit weight. Verify the current ammonia alert/history handling against the actual security rules before deploying.

## Rules changes (coordinate before publishing)

Keep existing user/profile/report/photo permissions where compatible. For each new user-scoped path require authenticated owner; never permit arbitrary account UID access. Only allow hardware commands when a Pi/admin-maintained devices/mat001 assignment exists. Clients must not be able to create/modify that assignment (check existing broader wildcard rules; a matching allow overrides a restriction). BLE command writes must validate permitted command, request ID, fields, and pending-state transition; keep existing response fields immutable by clients. Calibration request creation should allow only command and pending status, no arbitrary update. Only allow owner response fields on existing pending identification alerts, once, and validate values and selected cat. Do not permit owner to modify status, identity evidence, image path, cat_id, timestamps or weights. Make identification logs and sensor data owner-readable, client-write-denied. Protect Pi-maintained profile fields from client modification while still supporting normal profile creation and edits. Ensure legacy broader rules no longer allow control of device_commands/device_status. Firebase Admin SDK bypasses Firestore rules — Pi uses configured UID, not client-controlled input. Storage: authenticated owner-only reads under `users/{uid}/identification_images/{visitId}.jpg`, no client writes; Pi Admin bucket upload. Do not use public URLs for these images. Preserve profile photo rules. Test with the emulator or Rules Playground and a second account, including denied cross-account access, before publishing. These are implementation requirements, not a deployed rules file.
