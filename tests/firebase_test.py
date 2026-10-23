import firebase_admin
from firebase_admin import credentials, firestore
from pathlib import Path

# ==========================================
# FIREBASE CONFIGURATION
# ==========================================

KEY_PATH = (
    Path.home()
    / ".config/littermat/firebase-service-account.json"
)

# Connect to Firebase using our private key.
cred = credentials.Certificate(str(KEY_PATH))
firebase_admin.initialize_app(cred)

# Connect to Cloud Firestore.
db = firestore.client()

print("Connected to Firebase!")

# ==========================================
# TEST FIRESTORE WRITE
# ==========================================

test_data = {
    "device": "mat001",
    "status": "CONNECTED",
    "message": "Hello from Raspberry Pi!",
    "timestamp": firestore.SERVER_TIMESTAMP
}

# Save a test document to Firestore.
db.collection("connection_tests").document("mat001").set(
    test_data
)

print("Test data successfully sent to Firestore!")
