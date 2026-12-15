"""Adjustable prototype settings. Change only one parameter at a time for tests."""
import os
from pathlib import Path
DEVICE_ID = 'mat001'
# Single demonstration account: never accept a UID from an app command.
ACTIVE_USER_UID = os.environ.get('LITTERMAT_USER_UID', os.environ.get('LITTERMAT_ALERT_USER_UID', 'mCqinnMzJtOeR93QqnfbW543Eu42')).strip()
CATS = ('Okja', 'Kujza', 'Zeusu','Symposium Test')
STORAGE_BUCKET = 'smartlittermat.firebasestorage.app'
SYNC_INTERVAL = 5
ENABLE_LOAD_CELLS = True
CALIBRATION_TIME = 15 * 60
CALIBRATION_INTERVAL = 5
AMMONIA_WARMUP_SECONDS = 5 * 60
AVERAGE_COUNT = 10
DIRTY_PERCENT_INCREASE = 5 # 15/20 require controlled final enclosure testing
REQUIRED_HIGH_READINGS = 5
REQUIRED_LOW_READINGS = 5
AMMONIA_RESET_PERCENT = 5.0
REF = -308
ZERO = -373387
ON_THRESHOLD_LB = 1.0
OFF_THRESHOLD_LB = 0.5
STABLE_SPREAD_LB = 0.5
STABLE_WINDOW = 7
RELEASE_SAMPLES = 5
WEIGHT_ID_STRONG_TOLERANCE_LBS = 0.5
WEIGHT_ID_MAX_TOLERANCE_LBS = 1.0
WEIGHT_HISTORY_COUNT = 5
CAMERA_CONFIDENCE = 0.35
CAMERA_STRONG_CONFIDENCE = 0.50
REQUIRED_FRAMES = 2
CAMERA_RESOLUTION = (640, 480)
IMAGE_SIZE = 320
RSSI_WINDOW_SECONDS = 12.0
MIN_RSSI_SAMPLES = 2
BEACON_TIMEOUT = 8.0
NEAR_THRESHOLD = -80
RSSI_MARGIN = 6.0
MAX_BLE_AGE = 5.0
VISIT_SPOOL = Path(__file__).resolve().parent / 'runtime_visits'
