
"""Firebase Firestore communication for Smart Litter Mat."""

import os
import threading
import uuid
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore
from google.cloud.firestore_v1.base_query import FieldFilter


# ==========================================
# FIREBASE SETTINGS
# ==========================================

DEVICE_ID = "mat001"

KEY_PATH = (
    Path.home()
    / ".config/littermat/firebase-service-account.json"
)

SYNC_INTERVAL = 5


# ==========================================
# FIRESTORE CONNECTION
# ==========================================

class FirestoreLink:

    def __init__(self, command_handler):

        self.command_handler = command_handler

        self.lock = threading.Lock()

        # Most recent sensor values
        self.latest = {}

        # Command acknowledgements awaiting upload
        self.pending = {}

        self.stopped = threading.Event()

        self.thread = threading.Thread(
            target=self.run,
            daemon=True,
        )

        self.session = uuid.uuid4().hex

        self.db = None

    # ======================================
    # QUEUE SENSOR DATA
    # ======================================

    def publish(self, **fields):
        """
        Store the latest sensor state locally.
        The network thread uploads it to Firebase.
        """

        with self.lock:
            self.latest.update(fields)

    # ======================================
    # QUEUE COMMAND RESPONSE
    # ======================================

    def command_result(self, ref, **fields):
        """
        Store a command acknowledgement until
        it can be uploaded successfully.
        """

        with self.lock:
            self.pending[ref.path] = (ref, fields)

    # ======================================
    # START FIREBASE
    # ======================================

    def start(self):
        self.thread.start()

    # ======================================
    # CONNECT
    # ======================================

    def connect(self):

        try:
            app = firebase_admin.get_app()

        except ValueError:

            key = Path(
                os.environ.get(
                    "LITTERMAT_FIREBASE_KEY",
                    str(KEY_PATH),
                )
            )

            app = firebase_admin.initialize_app(
                credentials.Certificate(str(key))
            )

        self.db = firestore.client(app=app)

        print(
            f"Firebase connected for device {DEVICE_ID}",
            flush=True,
        )

    # ======================================
    # CLAIM PENDING COMMAND
    # ======================================

    def claim(self, ref):
        """
        Claim a pending command in a transaction.
        Prevents processing it more than once.
        """

        @firestore.transactional
        def claim_transaction(txn):

            snapshot = ref.get(
                transaction=txn,
                timeout=10,
            )

            data = snapshot.to_dict() or {}

            if data.get("status") != "pending":
                return None

            txn.update(
                ref,
                {
                    "status": "processing",
                    "session_id": self.session,
                    "updated_at": firestore.SERVER_TIMESTAMP,
                },
            )

            return data

        return claim_transaction(
            self.db.transaction(max_attempts=3)
        )

    # ======================================
    # UPLOAD STATUS AND CREATE ALERTS
    # ======================================

    def upload_status(self, state):

        ref = (
            self.db.collection("device_status")
            .document(DEVICE_ID)
        )

        state.update(
            device_id=DEVICE_ID,
            session_id=self.session,
            updated_at=firestore.SERVER_TIMESTAMP,
        )

        alert_ref = ref.collection("alerts").document()

        @firestore.transactional
        def publish_transaction(txn):

            snapshot = ref.get(
                transaction=txn,
                timeout=10,
            )

            previous = snapshot.to_dict() or {}

            # Overwrite current device status
            txn.set(ref, state, merge=True)

            # Create one alert when status becomes elevated
            if (
                state.get("status") == "elevated"
                and not previous.get("alert_active")
            ):

                txn.set(
                    alert_ref,
                    {
                        "type": "ammonia_elevated",
                        "device_id": DEVICE_ID,
                        "created_at": firestore.SERVER_TIMESTAMP,
                        "reading_at": state.get("reading_at"),
                        "percent_increase": state.get(
                            "percent_increase"
                        ),
                        "status": "new",
                    },
                )

                print(
                    "New ammonia alert created in Firestore.",
                    flush=True,
                )

        publish_transaction(
            self.db.transaction(max_attempts=3)
        )

    # ======================================
    # UPLOAD COMMAND RESPONSES
    # ======================================

    def upload_command_results(self, results):

        for path, (command_ref, fields) in results:

            command_ref.update(
                {
                    **fields,
                    "updated_at": firestore.SERVER_TIMESTAMP,
                },
                timeout=10,
            )

            with self.lock:

                if self.pending.get(path) == (
                    command_ref,
                    fields,
                ):
                    del self.pending[path]

    # ======================================
    # CHECK FOR APP COMMANDS
    # ======================================

    def check_commands(self):

        commands = (
            self.db.collection("device_commands")
            .document(DEVICE_ID)
            .collection("ammonia_commands")
        )

        query = commands.where(
            filter=FieldFilter(
                "status",
                "==",
                "pending",
            )
        ).limit(10)

        for snapshot in query.stream(timeout=10):

            if self.stopped.is_set():
                break

            data = self.claim(snapshot.reference)

            if data is not None:

                print(
                    f"Received command: {data.get('command')}",
                    flush=True,
                )

                self.command_handler(
                    snapshot.reference,
                    data,
                )

    # ======================================
    # SYNCHRONIZE FIREBASE
    # ======================================

    def sync(self):

        with self.lock:

            state = dict(self.latest)

            results = list(self.pending.items())

        # Upload latest ammonia state
        if state:
            self.upload_status(state)

        # Update the result of any commands
        self.upload_command_results(results)

        # Check for commands from the app
        if not self.stopped.is_set():
            self.check_commands()

    # ======================================
    # FIREBASE BACKGROUND THREAD
    # ======================================

    def run(self):

        while not self.stopped.is_set():

            try:

                if self.db is None:
                    self.connect()

                self.sync()

            except Exception as exc:

                print(
                    f"Firebase unavailable: {exc}",
                    flush=True,
                )

            # Wait before checking again
            self.stopped.wait(SYNC_INTERVAL)

    # ======================================
    # SHUTDOWN
    # ======================================

    def close(self):

        self.stopped.set()

        self.thread.join(timeout=30)

        # Attempt to send final status and any
        # remaining command acknowledgements.
        if self.thread.is_alive():
            print(
                "Firebase worker did not stop cleanly.",
                flush=True,
            )
            return

        if self.db is not None:

            try:
                self.sync()

                print(
                    "Final Firebase update sent.",
                    flush=True,
                )

            except Exception as exc:

                print(
                    f"Final Firebase update failed: {exc}",
                    flush=True,
                )
