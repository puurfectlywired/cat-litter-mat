"""Create a harmless Firestore shutdown request for DRY RUN testing only.

DO NOT RUN when the power listener service is configured with PUUR_POWER_DRY_RUN=0.
"""
import os
import subprocess
from pathlib import Path
import firebase_admin
from firebase_admin import credentials, firestore
from config import ACTIVE_USER_UID

if os.environ.get("CONFIRM_DRY_RUN_TEST") != "YES":
    raise SystemExit("Set CONFIRM_DRY_RUN_TEST=YES only after checking the service is in dry-run mode.")

# A test command must never shut down the Pi by accident. Verify the
# effective systemd Environment, rather than trusting the test script's env.
result = subprocess.run(
    ["/usr/bin/systemctl", "show", "puur-power-control.service", "-p", "Environment", "--value"],
    capture_output=True, text=True, check=True,
)
if "PUUR_POWER_DRY_RUN=1" not in result.stdout.split():
    raise SystemExit("REFUSING test: puur-power-control.service is not configured in DRY RUN mode.")

active = subprocess.run(
    ["/usr/bin/systemctl", "is-active", "--quiet", "puur-power-control.service"]
)
if active.returncode != 0:
    raise SystemExit("REFUSING test: puur-power-control.service is not active.")

key = Path(os.environ.get("LITTERMAT_FIREBASE_KEY", str(Path.home() / ".config/littermat/firebase-service-account.json")))
app = firebase_admin.initialize_app(credentials.Certificate(str(key)))
db = firestore.client(app=app)
ref = (db.collection("users").document(ACTIVE_USER_UID)
       .collection("commands").document("power").collection("requests").document())
ref.set({
    "command": "shutdown",
    "status": "pending",
    "created_at": firestore.SERVER_TIMESTAMP,
})
print("Dry-run test request created at", ref.path)
print("Look for status='simulated' in Firebase and power-control journal logs.")
