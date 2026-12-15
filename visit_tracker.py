"""Visit state and offline spool; no network or hardware required by this module."""
import json
import math
import os
import threading
import uuid
from collections import Counter
from datetime import datetime, timezone
from statistics import median
from config import (CATS, ACTIVE_USER_UID, VISIT_SPOOL, REQUIRED_FRAMES,
                    CAMERA_STRONG_CONFIDENCE, WEIGHT_ID_MAX_TOLERANCE_LBS,
                    WEIGHT_ID_STRONG_TOLERANCE_LBS, STABLE_SPREAD_LB)


def canonical(cat):
    return next((c for c in CATS if c.casefold() == str(cat).strip().casefold()), None)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def choose_weight(weight, references):
    if weight is None:
        return None, 'unavailable'
    matches = [(c, abs(weight - v)) for c, v in references.items()
               if isinstance(v, (int, float)) and math.isfinite(v)
               and abs(weight - v) <= WEIGHT_ID_MAX_TOLERANCE_LBS]
    if len(matches) != 1:
        return None, 'ambiguous' if matches else 'outside_range'
    cat, difference = matches[0]
    return cat, 'strong' if difference <= WEIGHT_ID_STRONG_TOLERANCE_LBS else 'acceptable'


def decide(camera, confidence, ble, weight, references):
    wc, quality = choose_weight(weight, references)
    votes = [c for c in (camera, ble, wc) if c in references]
    counts = Counter(votes)
    rank = counts.most_common()
    candidate = rank[0][0] if rank and (len(rank) == 1 or rank[0][1] > rank[1][1]) else None
    # A conflicting independent source requires review rather than majority guessing.
    automatic = bool(candidate and weight is not None and 1 <= weight <= 40 and camera == candidate
                     and rank[0][1] >= 2 and len(counts) == 1
                     and quality != 'outside_range'
                     and (confidence >= CAMERA_STRONG_CONFIDENCE or rank[0][1] == 3))
    return {'candidate': candidate, 'weight_cat': wc, 'weight_match': quality,
            'automatic': automatic, 'votes': dict(counts)}


def consensus(counts):
    ranked = counts.most_common()
    if not ranked or ranked[0][1] < REQUIRED_FRAMES:
        return None
    if len(ranked) > 1 and ranked[0][1] <= ranked[1][1]:
        return None
    return ranked[0][0]


class VisitTracker:
    def __init__(self, spool=VISIT_SPOOL):
        self.spool = spool / ACTIVE_USER_UID
        self.spool.mkdir(parents=True, exist_ok=True)
        self.lock = threading.Lock()
        self.current = None

    def start(self):
        with self.lock:
            self.current = {'id': uuid.uuid4().hex, 'started_at': utc_now(),
                            'weights': [], 'camera': Counter(), 'ble': Counter(),
                            'confidence': {}, 'frames': {}, 'frame_scores': {},
                            'fallback': None, 'rssi': {}}

    def active_id(self):
        with self.lock:
            return self.current['id'] if self.current else None

    def sample(self, weight):
        with self.lock:
            if self.current and 1 <= weight <= 40:
                # Keep a bounded collection of stable windows, including the highest.
                self.current['weights'].append(weight)
                if len(self.current['weights']) > 600:
                    self.current['weights'].remove(min(self.current['weights']))

    def observe(self, visit_id, camera, confidence, ble, rssi, jpeg, image_score=None):
        """Camera votes are independent of image ranking.

        image_score is an optional framing/sharpness score supplied by the camera.
        Existing callers with six arguments still work; they fall back to confidence.
        """
        camera, ble = canonical(camera), canonical(ble)
        with self.lock:
            v = self.current
            if not v or v['id'] != visit_id:
                return
            if jpeg and v['fallback'] is None:
                v['fallback'] = jpeg
            if camera:
                v['camera'][camera] += 1
                if confidence > v['confidence'].get(camera, 0):
                    v['confidence'][camera] = confidence
                if jpeg:
                    score = float(image_score) if image_score is not None else float(confidence)
                    if score > v['frame_scores'].get(camera, float('-inf')):
                        v['frame_scores'][camera] = score
                        v['frames'][camera] = jpeg
            if ble:
                v['ble'][ble] += 1
                v['rssi'][ble] = rssi

    def abort(self):
        with self.lock:
            self.current = None

    def end(self):
        with self.lock:
            v, self.current = self.current, None
        if not v:
            return
        camera, ble = consensus(v['camera']), consensus(v['ble'])
        # Keep the upper stable plateau to reduce partial entry/exit weights.
        weights = v['weights']
        upper = max(weights) if weights else None
        weight = round(median([w for w in weights if w >= upper - STABLE_SPREAD_LB]), 2) if weights else None
        jpeg = v['frames'].get(camera) or v['fallback']
        # Ignore weight-only objects; no evidence of an animal.
        if not v['camera'] and not v['ble']:
            print(f"Visit ignored: {v['id']} | no camera or BLE evidence", flush=True)
            return
        data = {'visit_id': v['id'], 'user_uid': ACTIVE_USER_UID,
                'started_at': v['started_at'], 'timestamp': utc_now(), 'weight': weight,
                'camera_cat': camera, 'camera_confidence': v['confidence'].get(camera, 0),
                'camera_votes': dict(v['camera']), 'ble_cat': ble,
                'ble_rssi': v['rssi'].get(ble), 'ble_votes': dict(v['ble'])}
        path = self.spool / (v['id'] + '.json')
        if jpeg:
            path.with_suffix('.jpg').write_bytes(jpeg)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
        print(f"Visit completed: {v['id']} | {camera} / {ble} | {weight} lb", flush=True)
