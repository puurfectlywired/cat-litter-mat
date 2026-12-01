# PUUR power control — Raspberry Pi side

## Files
- `power_control.py`: separate Firestore shutdown listener; default DRY RUN.
- `puur-power-control.service`: systemd service; initially DRY RUN.
- `power_control_docs/firestore_power_rules.txt`: paste into existing Firestore rules.
- `test_power_request.py`: manual test request generator.
- `power_control_docs/APP_HANDOFF.md`: instructions for Flutter app teammate.

## Installation (on Raspberry Pi)

1. Stop nothing: your existing `main.py` and Wi-Fi setup services are untouched.
2. Copy `power_control.py` and `test_power_request.py` to `/home/catslife/cat-litter-mat/`.
3. Compile-check both:
   `/home/catslife/yolo-cat-env/bin/python3 -m py_compile power_control.py test_power_request.py`
4. Copy `puur-power-control.service` to `/etc/systemd/system/`.
5. `sudo systemctl daemon-reload`
6. `sudo systemctl enable --now puur-power-control.service`
7. `systemctl status puur-power-control.service --no-pager`
8. `journalctl -u puur-power-control.service -n 30 --no-pager`
9. Add Firestore rules from `power_control_docs/firestore_power_rules.txt`, publish them.

## SAFE test first — NO SHUTDOWN

The service file sets `PUUR_POWER_DRY_RUN=1`. Confirm that setting BEFORE creating a request.

`cd ~/cat-litter-mat && CONFIRM_DRY_RUN_TEST=YES /home/catslife/yolo-cat-env/bin/python3 test_power_request.py`

Observe `status: simulated` in Firestore and the listener logs. The Pi should remain on.

## Real shutdown (only after dry-run success)

1. Check that `/usr/bin/systemctl` and `/usr/bin/sudo` exist on the Pi.
2. Add a least-privilege sudoers rule, using `sudo visudo -f /etc/sudoers.d/puur-poweroff`:
   `catslife ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff`
   Use `sudo visudo -cf /etc/sudoers.d/puur-poweroff` to validate it.
3. Change the service's `Environment=PUUR_POWER_DRY_RUN=1` to `=0` in `/etc/systemd/system/puur-power-control.service`.
4. `sudo systemctl daemon-reload && sudo systemctl restart puur-power-control.service`
5. Confirm its log says `dry_run=False` before submitting a command.
6. Before real test ensure you're physically at the Pi and not calibrating or debugging anything you need to save.
7. Submit a new shutdown request from the app, or manually with Firestore Admin SDK with a fresh `created_at` server timestamp.
8. The listener acknowledges the request, and executes `sudo -n /usr/bin/systemctl poweroff`.
9. Systemd gracefully stops `puur-litter-mat.service` (the existing tested SIGTERM cleanup) before OS poweroff.

IMPORTANT: Never unplug immediately upon receiving `status: shutting_down`. Wait for actual OS shutdown completion. Raspberry Pi red power LED may remain lit while plugged in.

To return to dry-run mode, change service Environment back to `=1` and reload/restart it.

## Notes
- The listener accepts ONLY new `shutdown` commands (less than two minutes old), avoiding unexpected delayed poweroff after reconnecting.
- It does not affect Firestore paths for BLE or ammonia, nor existing `main.py` or Wi-Fi setup.
- It cannot shut down when offline: it must be able to receive requests from Firestore.
- Some Firestore reads are incurred while polling every eight seconds; adjust `POLL_SECONDS` in code for slower polling.
- This is a prototype command system. Secure device pairing, physical power switch and confirmation/timeout UX are future enhancements.
