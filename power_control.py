
"""PUUR Raspberry Pi shutdown listener.

Independent from main.py. Polls a restricted user-specific Firestore command path.
DRY RUN is the default: requests are acknowledged but do not power off the Pi.

For real shutdown:
1. Stop the litter mat service gracefully.
2. Verify that the service stopped successfully.
3. Request Raspberry Pi poweroff.
"""

import logging
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from config import ACTIVE_USER_UID


# ==========================================
# SETTINGS
# ==========================================

POLL_SECONDS = 8
MAX_REQUEST_AGE_SECONDS = 120
MAX_FUTURE_SKEW_SECONDS = 15

DRY_RUN = os.environ.get("PUUR_POWER_DRY_RUN", "1") != "0"

KEY_PATH = Path(os.environ.get(
    "LITTERMAT_FIREBASE_KEY",
    str(Path.home() / ".config/littermat/firebase-service-account.json"),
))

SYSTEMCTL = "/usr/bin/systemctl"
SUDO = "/usr/bin/sudo"

LITTER_MAT_SERVICE = "puur-litter-mat.service"

# Allow systemd's 90-second service-stop timeout,
# plus additional time for command completion.
SERVICE_STOP_TIMEOUT = 110

STOPPING = False


# ==========================================
# LOGGING
# ==========================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stdout,
)

logger = logging.getLogger("puur-power")


# ==========================================
# SHUTDOWN SIGNAL
# ==========================================

def stop_requested(signum, _frame):
    global STOPPING

    STOPPING = True

    logger.info(
        "Signal %s received: stopping power-control listener",
        signum,
    )


# ==========================================
# VALIDATE FIREBASE REQUEST
# ==========================================

def is_valid_request(data, now=None):
    """Reject malformed or expired shutdown requests."""

    now = now or datetime.now(timezone.utc)

    if (
        data.get("command") != "shutdown"
        or data.get("status") != "pending"
    ):
        return False, "Unsupported command or status"

    created = data.get("created_at")

    if not isinstance(created, datetime):
        return False, "Missing created_at timestamp"

    if created.tzinfo is None:
        return False, "created_at has no timezone"

    age = (now - created).total_seconds()

    if age > MAX_REQUEST_AGE_SECONDS:
        return False, "Shutdown request expired"

    if age < -MAX_FUTURE_SKEW_SECONDS:
        return False, "Shutdown request timestamp is in the future"

    return True, "OK"


# ==========================================
# CLAIM FIREBASE REQUEST
# ==========================================

def claim_request(db, ref):
    """Atomically claim a pending shutdown request."""

    @firestore.transactional
    def claim(txn):

        snapshot = ref.get(transaction=txn)

        if not snapshot.exists:
            return None

        data = snapshot.to_dict() or {}

        if data.get("status") != "pending":
            return None

        valid, reason = is_valid_request(data)

        if valid:
            new_status = (
                "simulated"
                if DRY_RUN
                else "shutting_down"
            )
        else:
            new_status = "rejected"

        response = (
            "DRY RUN: shutdown request received; "
            "Raspberry Pi remains running."
            if valid and DRY_RUN
            else
            "Shutdown request accepted. "
            "Stopping litter mat monitoring before poweroff. "
            "Please wait before unplugging."
            if valid
            else reason
        )

        txn.update(ref, {
            "status": new_status,
            "response": response,
            "updated_at": firestore.SERVER_TIMESTAMP,
        })

        return valid

    return claim(db.transaction(max_attempts=3))


# ==========================================
# STOP LITTER MAT SAFELY
# ==========================================

def stop_litter_mat():
    """Stop main.py before beginning operating-system shutdown."""

    logger.info(
        "Stopping %s before Raspberry Pi poweroff...",
        LITTER_MAT_SERVICE,
    )

    # Ask systemd to stop main.py gracefully.
    # The service sends SIGTERM to main.py,
    # allowing the existing cleanup code to run.
    subprocess.run(
        [
            SUDO,
            "-n",
            SYSTEMCTL,
            "stop",
            LITTER_MAT_SERVICE,
        ],
        check=True,
        timeout=SERVICE_STOP_TIMEOUT,
    )

    # Verify the service actually stopped.
    result = subprocess.run(
        [
            SYSTEMCTL,
            "show",
            LITTER_MAT_SERVICE,
            "-p",
            "ActiveState",
            "-p",
            "Result",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )

    service_state = dict(
        line.split("=", 1)
        for line in result.stdout.splitlines()
        if "=" in line
    )

    logger.info(
        "Litter mat service state: %s",
        service_state,
    )

    # Do not shut down the Pi if main.py failed
    # to stop cleanly.
    if (
        service_state.get("ActiveState") != "inactive"
        or service_state.get("Result") != "success"
    ):
        raise RuntimeError(
            f"Litter mat did not stop cleanly: {service_state}"
        )

    logger.info(
        "Litter mat stopped successfully. "
        "Safe to begin Raspberry Pi poweroff."
    )


# ==========================================
# SHUT DOWN RASPBERRY PI
# ==========================================

def shutdown_pi():
    """Request operating-system shutdown after successful cleanup."""

    # First stop camera, BLE, sensors, and Firebase
    # while system services are still available.
    stop_litter_mat()

    # Only request poweroff after main.py
    # has stopped successfully.
    logger.info("Requesting Raspberry Pi poweroff...")

    subprocess.run(
        [
            SUDO,
            "-n",
            SYSTEMCTL,
            "poweroff",
        ],
        check=True,
        timeout=20,
    )

    logger.info("Operating-system poweroff requested")


# ==========================================
# FIREBASE LISTENER
# ==========================================

def run_forever():

    if (
        not ACTIVE_USER_UID
        or not isinstance(ACTIVE_USER_UID, str)
    ):
        raise RuntimeError(
            "ACTIVE_USER_UID must be configured in config.py"
        )

    if not KEY_PATH.is_file():
        raise FileNotFoundError(
            f"Firebase credentials missing: {KEY_PATH}"
        )

    # Connect to Firebase.
    try:
        app = firebase_admin.get_app()

    except ValueError:
        app = firebase_admin.initialize_app(
            credentials.Certificate(str(KEY_PATH))
        )

    db = firestore.client(app=app)

    # User-specific shutdown command collection.
    requests = (
        db.collection("users")
        .document(ACTIVE_USER_UID)
        .collection("commands")
        .document("power")
        .collection("requests")
    )

    logger.info(
        "Power listener started (dry_run=%s); commands: %s",
        DRY_RUN,
        requests.id,
    )

    # ==========================================
    # MONITOR FIREBASE
    # ==========================================

    while not STOPPING:

        try:

            pending = requests.where(
                filter=FieldFilter(
                    "status",
                    "==",
                    "pending",
                )
            ).limit(20).stream(timeout=15)

            for snapshot in pending:

                if STOPPING:
                    break

                ref = snapshot.reference

                # Claim and validate the request.
                accepted = claim_request(db, ref)

                if not accepted:
                    continue

                logger.info(
                    "Shutdown request accepted: %s (dry_run=%s)",
                    ref.id,
                    DRY_RUN,
                )

                # ==================================
                # DRY-RUN TEST MODE
                # ==================================

                if DRY_RUN:
                    logger.info(
                        "Dry run complete. Pi remains powered on."
                    )
                    continue

                # ==================================
                # REAL SHUTDOWN
                # ==================================

                try:

                    # Stop main.py and verify success
                    # before requesting poweroff.
                    shutdown_pi()

                except Exception as exc:

                    logger.exception(
                        "Shutdown sequence failed. "
                        "Poweroff was not completed successfully."
                    )

                    # Report failure back to Firebase.
                    try:
                        ref.update({
                            "status": "failed",
                            "response": (
                                "Shutdown sequence failed: "
                                f"{type(exc).__name__}: {exc}"
                            ),
                            "updated_at": firestore.SERVER_TIMESTAMP,
                        })

                    except Exception:
                        logger.exception(
                            "Unable to publish shutdown failure"
                        )

                # Never process another request during
                # the same shutdown attempt.
                return

        except Exception:

            if not STOPPING:
                logger.exception(
                    "Firestore unavailable; will retry"
                )

        # Wait before checking Firebase again.
        for _ in range(POLL_SECONDS):

            if STOPPING:
                break

            time.sleep(1)

    logger.info("Power listener stopped")


# ==========================================
# PROGRAM ENTRY
# ==========================================

if __name__ == "__main__":

    signal.signal(
        signal.SIGTERM,
        stop_requested,
    )

    signal.signal(
        signal.SIGINT,
        stop_requested,
    )

    run_forever()
