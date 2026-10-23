
import time
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore


# ==========================================
# FIREBASE CONFIGURATION
# ==========================================

KEY_PATH = (
    Path.home()
    / ".config/littermat/firebase-service-account.json"
)

cred = credentials.Certificate(str(KEY_PATH))
firebase_admin.initialize_app(cred)

db = firestore.client()

# Document where the app will send commands.
command_ref = (
    db.collection("device_commands")
    .document("mat001")
)


# ==========================================
# FIREBASE COMMAND LISTENER
# ==========================================

def on_command(snapshot, changes, read_time):

    for document in snapshot:

        if not document.exists:
            continue

        data = document.to_dict() or {}

        command = data.get("command")
        status = data.get("status")

        # Only process new pending commands.
        if status != "pending":
            continue

        print(f"\nCommand received: {command}", flush=True)

        if command == "ping":

            print("PING received from Firebase!")

            command_ref.update({
                "status": "completed",
                "response": "PONG from Raspberry Pi!",
                "processed_at": firestore.SERVER_TIMESTAMP
            })

            print("Response sent to Firebase!")

        else:

            command_ref.update({
                "status": "failed",
                "response": "Unknown command",
                "processed_at": firestore.SERVER_TIMESTAMP
            })


# ==========================================
# MAIN
# ==========================================

def main():

    print("========================================")
    print("SMART LITTER MAT - FIREBASE COMMAND TEST")
    print("========================================")

    print("Connected to Firebase.")
    print("Listening for commands...")
    print("Press Ctrl+C to stop.\n")

    watcher = command_ref.on_snapshot(on_command)

    try:
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\nStopping Firebase listener.")

    finally:
        watcher.unsubscribe()


if __name__ == "__main__":
    main()
