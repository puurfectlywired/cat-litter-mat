
"""Firebase Firestore communication for Smart Litter Mat."""

import os
import threading
import uuid
from collections import deque
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, firestore
from google.cloud.firestore_v1.base_query import FieldFilter


# ==========================================
# FIREBASE SETTINGS
# ==========================================

from config import DEVICE_ID, ACTIVE_USER_UID as ALERT_USER_UID, SYNC_INTERVAL, STORAGE_BUCKET, CATS
from visit_storage import VisitStorage
KEY_PATH = Path.home() / ".config/littermat/firebase-service-account.json"
IDENTIFICATION_COLLECTION = "identification_logs"


# ==========================================
# FIRESTORE CONNECTION
# ==========================================

class FirestoreLink:

    def __init__(self, command_handler):

        if not ALERT_USER_UID:
            raise RuntimeError(
                "LITTERMAT_ALERT_USER_UID is not configured. "
                "Set it to the Firebase Authentication UID "
                "that should receive ammonia alerts."
            )

        self.command_handler = command_handler

        self.lock = threading.Lock()

        # Most recent sensor values
        self.latest = {}

        # Command acknowledgements awaiting upload
        self.pending = {}

        # Camera + BLE identification events awaiting upload
        self.identification_events = deque()

        self.stopped = threading.Event()

        self.thread = threading.Thread(
            target=self.run,
            daemon=True,
        )

        self.session = uuid.uuid4().hex

        self.db = None
        self.visits = None
        self.visit_thread = threading.Thread(target=self.run_visits, daemon=True)
        self.confirmation_thread = threading.Thread(
            target=self.run_confirmations,
            daemon=True,
        )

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
    # QUEUE CAT IDENTIFICATION EVENT
    # ======================================

    def save_identification(self, event):
        """
        Queue a camera + BLE identification event.

        The existing Firebase background thread
        will upload the event to Firestore.
        """

        event_id = uuid.uuid4().hex

        with self.lock:
            self.identification_events.append(
                (event_id, dict(event))
            )

        print(
            f"Identification queued: "
            f"{event.get('camera_cat')} | "
            f"{event.get('identification_status')}",
            flush=True,
        )

        return event_id

    # ======================================
    # START FIREBASE
    # ======================================

    def start(self):
        self.thread.start()
        self.visit_thread.start()
        self.confirmation_thread.start()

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
                credentials.Certificate(str(key)), {"storageBucket": STORAGE_BUCKET}
            )

        self.db = firestore.client(app=app)
        self.visits = VisitStorage(self.db, app)
        self.user_ref.collection("devices").document(DEVICE_ID).set({"device_id":DEVICE_ID,"assigned":True},merge=True)

        print(
            f"Firebase connected for device {DEVICE_ID}",
            flush=True,
        )

        print(
            "Active ammonia alerts: "
            f"users/{ALERT_USER_UID}/active_alerts",
            flush=True,
        )

        print(
            "Cat identification logs: "
            f"{IDENTIFICATION_COLLECTION}",
            flush=True,
        )

    @property
    def user_ref(self):
        return self.db.collection("users").document(ALERT_USER_UID)

    # ======================================
    # CLAIM PENDING COMMAND
    # ======================================

    def claim(self, ref, pairing=False):
        """
        Claim a pending command in a transaction.
        Prevents simultaneous workers from
        claiming the same request.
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

            if pairing and (data.get("command") not in {"scan", "confirm", "unpair", "cancel", "list"} or not isinstance(data.get("request_id"), str) or not data["request_id"].strip()):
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
        """
        Update live MQ137 readings under
        users/{UID}/status/ammonia.

        Create new ammonia alerts under
        users/{UID}/active_alerts.
        """

        # Live ammonia readings for Flutter app
        user_status_ref = (
            self.db.collection("users")
            .document(ALERT_USER_UID)
            .collection("status")
            .document("ammonia")
        )

        # User-specific active ammonia alerts
        alert_ref = (
            self.db.collection("users")
            .document(ALERT_USER_UID)
            .collection("active_alerts")
            .document()
        )

        state = dict(state)

        state.update(
            device_id=DEVICE_ID,
            session_id=self.session,
            updated_at=firestore.SERVER_TIMESTAMP,
        )

        @firestore.transactional
        def publish_transaction(txn):

            snapshot = user_status_ref.get(
                transaction=txn,
                timeout=10,
            )

            previous = snapshot.to_dict() or {}

            # Update user-specific ammonia status
            txn.set(user_status_ref, state, merge=True)
            txn.set(self.user_ref.collection("devices").document(DEVICE_ID), {"device_id":DEVICE_ID,"assigned":True,"online":state.get("status")!="offline","updated_at":firestore.SERVER_TIMESTAMP},merge=True)

            # Create one alert when the ammonia
            # status changes to elevated
            create_alert = (
                state.get("status") == "elevated"
                and not previous.get("alert_active")
            )

            if create_alert:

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

            return create_alert

        alert_created = publish_transaction(
            self.db.transaction(max_attempts=3)
        )

        if alert_created:
            print(
                "New ammonia alert saved to "
                f"users/{ALERT_USER_UID}/active_alerts",
                flush=True,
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
    # UPLOAD CAT IDENTIFICATION EVENTS
    # ======================================

    def upload_identifications(self):
        """
        Upload queued camera + BLE identification
        events to the Identification_logs collection.

        Each event is saved as a separate document.
        """

        while True:

            # Get the oldest queued event
            with self.lock:

                if not self.identification_events:
                    return

                event_id, event = (
                    self.identification_events[0]
                )

            # Reference the new identification document
            document = (
                self.user_ref.collection(IDENTIFICATION_COLLECTION)
                .document(event_id)
            )

            # Upload identification event
            document.set(
                {
                    **event,
                    "device_id": DEVICE_ID,
                    "model_version": "v3",
                    "created_at": firestore.SERVER_TIMESTAMP,
                },
                timeout=10,
            )

            # Remove event only after successful upload
            with self.lock:

                if (
                    self.identification_events
                    and self.identification_events[0][0]
                    == event_id
                ):
                    self.identification_events.popleft()

            print(
                "Identification saved to Firebase: "
                f"{IDENTIFICATION_COLLECTION}/{event_id}",
                flush=True,
            )

    # ======================================
    # CHECK FOR APP COMMANDS
    # ======================================

    def check_commands(self):

        # BLE commands use the assigned user mailbox.
        pairing_ref = self.user_ref.collection("commands").document("ble")
        # Create the initial mailbox only if it does not exist.
        if not pairing_ref.get(timeout=5).exists:
            try:
                pairing_ref.create({"status":"completed","request_id":"","command":"list"},timeout=5)
            except Exception:
                if not pairing_ref.get(timeout=5).exists:
                    raise
        pairing_data = self.claim(pairing_ref, pairing=True)
        if pairing_data is not None and not self.stopped.is_set():
            self.command_handler(pairing_ref, pairing_data)

        # Independent user-scoped calibration requests
        commands = (
            self.user_ref.collection("commands")
            .document("ammonia")
            .collection("requests")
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

        # Upload latest ammonia readings
        if state:
            self.upload_status(state)

        # Upload calibration command results
        self.upload_command_results(results)

        # Upload camera + BLE identification events
        self.upload_identifications()

        # Check for commands from Flutter
        if not self.stopped.is_set():
            self.check_commands()

    # ======================================
    # FIREBASE BACKGROUND THREAD
    # ======================================

    def run_visits(self):
        # Upload completed visits independently from confirmation queries.
        while not self.stopped.is_set():
            if self.visits is not None:
                try:
                    self.visits.upload_pending()
                except Exception as exc:
                    print(f"Visit upload retry: {exc}", flush=True)
            self.stopped.wait(1)

    def run_confirmations(self):
        # A slow Firestore query must not delay new visit uploads.
        while not self.stopped.is_set():
            if self.visits is not None:
                try:
                    self.visits.sync_confirmations()
                except Exception as exc:
                    print(f"Visit confirmation retry: {exc}", flush=True)
            self.stopped.wait(2)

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

            self.stopped.wait(SYNC_INTERVAL)

    # ======================================
    # SHUTDOWN
    # ======================================

    def close(self):

        self.stopped.set()

        self.thread.join(timeout=30)
        if self.visit_thread.is_alive():
            self.visit_thread.join(timeout=15)
        if self.confirmation_thread.is_alive():
            self.confirmation_thread.join(timeout=15)

        # Attempt to send final status,
        # command acknowledgements, and
        # identification events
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
