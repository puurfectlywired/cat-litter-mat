#!/usr/bin/env python3
"""R04/R05/R06/R08 real-visit evidence logger for Puurfectly Wired.

Run in a SECOND terminal, alongside the normal Raspberry Pi main.py/service.
READ-ONLY Firestore: this program NEVER creates/updates visit records or alerts.
The operator marks real physical attempts and when a completed visit appears in PUUR.
Hands-free mode: arm a cat once, and press Enter only AFTER each physical attempt.
Python 3.9+; uses the Pi's existing firebase_admin installation and service account.
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

POLL_SECONDS = 4
CSV_COLUMNS = [
    "trial", "actual_cat", "operator_start_utc", "operator_end_utc",
    "visit_id", "pi_visit_started_utc", "pi_visit_completed_utc", "firestore_created_utc",
    "camera_cat", "camera_confidence", "camera_votes", "ble_cat", "ble_votes",
    "pi_weight_lb", "identification_status", "automatic", "user_response", "visit_logged",
    "registered_cat", "weight_match", "identification_image_path",
    "litter_visit_records", "litter_record_cats", "firestore_visit_weight_lb",
    "weight_measurement_records", "firestore_weight_lb", "app_seen_utc",
    "app_delivery_seconds", "app_weight_lb", "r04_evidence", "r05_one_record",
    "r06_under_10_seconds", "r08_weight_matches", "notes"
]


def utcnow():
    return datetime.now(timezone.utc)


def iso(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat(timespec="milliseconds")
    if isinstance(value, str):
        return value
    return ""


def as_dt(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc)
    if isinstance(value, str) and value:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
        except ValueError:
            pass
    return None


def same_cat(a, b):
    return bool(a and b and str(a).casefold() == str(b).casefold())


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def r04_pass(trial):
    """Camera AND BLE must identify the actual cat; weight verifies load-cell visit."""
    for event in trial.get("events", []):
        w = event.get("weight")
        if (same_cat(event.get("camera_cat"), trial.get("actual_cat"))
                and same_cat(event.get("ble_cat"), trial.get("actual_cat"))
                and numeric(w) and 1 <= w <= 40):
            return True
    return False


def r05_pass(trial):
    """Exactly one logged activity record for this physical visit, no duplicated event."""
    events = trial.get("events", [])
    return (len(events) == 1
            and events[0].get("visit_doc_count") == 1
            and events[0].get("visit_logged") is True)


def delivery_seconds(trial, event):
    finished, seen = as_dt(event.get("timestamp")), as_dt(trial.get("app_seen_at"))
    if not finished or not seen:
        return None
    return round((seen - finished).total_seconds(), 2)


def r06_result(trial):
    if not r05_pass(trial):
        return "NOT_READY"
    delta = delivery_seconds(trial, trial["events"][0])
    if delta is None:
        return "NOT_OBSERVED"
    if delta < 0:
        return "CLOCK_CHECK"
    return "PASS" if delta <= 10 else "FAIL"


def weight_matches(entered, weight):
    """Compare to displayed precision, allowing normal decimal rounding."""
    if entered is None or not numeric(weight):
        return None
    try:
        displayed = Decimal(str(entered))
        places = min(max(-displayed.as_tuple().exponent, 0), 3)
        quantum = Decimal(1).scaleb(-places)
        expected = Decimal(str(weight)).quantize(quantum, rounding=ROUND_HALF_UP)
        return displayed == expected
    except (InvalidOperation, TypeError, ValueError):
        return None


def r08_result(trial):
    if not r05_pass(trial):
        return "NOT_READY"
    event = trial["events"][0]
    app_weight = trial.get("app_weight")
    if app_weight is None:
        return "NOT_OBSERVED"
    pi, stored, measurement = event.get("weight"), event.get("visit_weight"), event.get("measurement_weight")
    if not all(numeric(w) for w in (pi, stored, measurement)):
        return "MISSING_WEIGHT"
    if abs(pi - stored) > 0.001 or abs(pi - measurement) > 0.001:
        return "FIRESTORE_MISMATCH"
    return "PASS" if weight_matches(app_weight, pi) else "FAIL"


def event_as_csv(trial, event):
    return {
        "trial": trial["number"], "actual_cat": trial["actual_cat"],
        "operator_start_utc": trial["start"], "operator_end_utc": trial.get("end") or "",
        "visit_id": event.get("visit_id", ""),
        "pi_visit_started_utc": event.get("started_at") or "",
        "pi_visit_completed_utc": event.get("timestamp") or "",
        "firestore_created_utc": event.get("created_at") or "",
        "camera_cat": event.get("camera_cat") or "", "camera_confidence": event.get("camera_confidence") or 0,
        "camera_votes": json.dumps(event.get("camera_votes") or {}),
        "ble_cat": event.get("ble_cat") or "", "ble_votes": json.dumps(event.get("ble_votes") or {}),
        "pi_weight_lb": event.get("weight"), "identification_status": event.get("status") or "",
        "automatic": event.get("automatic"), "user_response": event.get("user_response") or "",
        "visit_logged": event.get("visit_logged"), "registered_cat": event.get("cat_id") or "",
        "weight_match": event.get("weight_match") or "",
        "identification_image_path": event.get("image_path") or "",
        "litter_visit_records": event.get("visit_doc_count", 0),
        "litter_record_cats": ",".join(event.get("visit_doc_cats", [])),
        "firestore_visit_weight_lb": event.get("visit_weight"),
        "weight_measurement_records": event.get("weight_doc_count", 0),
        "firestore_weight_lb": event.get("measurement_weight"),
        "app_seen_utc": trial.get("app_seen_at") or "",
        "app_delivery_seconds": delivery_seconds(trial, event),
        "app_weight_lb": trial.get("app_weight") or "",
        "r04_evidence": "PASS" if r04_pass(trial) else "FAIL",
        "r05_one_record": "PASS" if r05_pass(trial) else "FAIL",
        "r06_under_10_seconds": r06_result(trial),
        "r08_weight_matches": r08_result(trial),
        "notes": trial.get("notes", ""),
    }


def trial_rows(trial):
    if not trial.get("events"):
        row = {name: "" for name in CSV_COLUMNS}
        row.update(trial=trial["number"], actual_cat=trial["actual_cat"],
                   operator_start_utc=trial["start"], operator_end_utc=trial.get("end") or "",
                   r04_evidence="NO_VISIT_LOG" if trial.get("end") else "IN_PROGRESS",
                   r05_one_record="NO_RECORD" if trial.get("end") else "IN_PROGRESS",
                   notes=trial.get("notes", ""), app_seen_utc=trial.get("app_seen_at") or "",
                   app_weight_lb=trial.get("app_weight") or "")
        return [row]
    return [event_as_csv(trial, event) for event in trial["events"]]


class EvidenceLogger:
    def __init__(self, folder: Path, resume=False):
        self.folder = folder
        self.folder.mkdir(parents=True, exist_ok=True)
        self.state_path = folder / "session.json"
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.last_refresh = {}
        self.uid = ""
        self.db = None
        self.user = None
        self.profile_ids = []
        if resume:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        else:
            self.state = {
                "session_start": iso(utcnow()), "trials": [], "unmatched_events": {},
                "initial_visit_count": None, "end_visit_count": None,
            }
        self.last_watermark = as_dt(self.state["session_start"]) - timedelta(seconds=2)
        self.seen_new_ids = set()
        for trial in self.state["trials"]:
            for ev in trial.get("events", []):
                self.seen_new_ids.add(ev["visit_id"])
        self.seen_new_ids.update(self.state.get("unmatched_events", {}).keys())

    def connect(self):
        try:
            import firebase_admin
            from firebase_admin import credentials, firestore
        except ImportError as exc:
            raise RuntimeError("Firebase Admin SDK missing. Activate yolo-cat-env on the Pi.") from exc
        try:
            from config import ACTIVE_USER_UID
        except ImportError as exc:
            raise RuntimeError("Run this script from ~/cat-litter-mat (where config.py exists).") from exc
        self.uid = ACTIVE_USER_UID
        key = Path(os.environ.get(
            "LITTERMAT_FIREBASE_KEY", str(Path.home() / ".config/littermat/firebase-service-account.json")))
        if not key.is_file():
            raise RuntimeError(f"Firebase service account not found: {key}")
        try:
            app = firebase_admin.get_app()
        except ValueError:
            app = firebase_admin.initialize_app(credentials.Certificate(str(key)))
        self.db = firestore.client(app=app)
        self.user = self.db.collection("users").document(self.uid)
        self.profile_ids = self.find_profiles()
        if not self.profile_ids:
            raise RuntimeError("No cat profiles found in users/{UID}/cats; check Firebase connection.")
        if self.state["initial_visit_count"] is None:
            try:
                self.state["initial_visit_count"] = self.count_visits()
            except Exception as exc:
                print(f"Initial count unavailable: {exc}")
        self.save()
        print("Firebase connected. Tracking cat profiles: " + ", ".join(self.profile_ids))
        print("This logger is READ-ONLY in Firebase. It does not start/stop main.py.")
        print("Results folder: " + str(self.folder))

    def find_profiles(self):
        from google.api_core.retry import Retry
        return [s.id for s in self.user.collection("cats").stream(timeout=20, retry=Retry())]

    def count_visits(self):
        from google.api_core.retry import Retry
        n = 0
        for cat in self.profile_ids:
            docs = self.user.collection("cats").document(cat).collection("litter_visits")
            n += sum(1 for _ in docs.stream(timeout=25, retry=Retry()))
        return n

    def save(self):
        with self.lock:
            temp = self.state_path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.state_path)
            csvpath = self.folder / "all_trials.csv"
            temp_csv = csvpath.with_suffix(".tmp")
            with temp_csv.open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
                writer.writeheader()
                for trial in self.state["trials"]:
                    writer.writerows(trial_rows(trial))
            os.replace(temp_csv, csvpath)
            summary = self.summary_text()
            (self.folder / "summary.txt").write_text(summary, encoding="utf-8")

    def trial_for_event(self, data):
        beginning = as_dt(data.get("started_at")) or as_dt(data.get("timestamp"))
        if not beginning:
            return None
        # Prefer the most recently started matching trial; adjacent trial windows can overlap.
        for trial in reversed(self.state["trials"]):
            st, end = as_dt(trial["start"]), as_dt(trial.get("end"))
            # Allow a few seconds for operator reaction. Never assign one event to two trials.
            if (st - timedelta(seconds=3) <= beginning
                    and (end is None or beginning <= end + timedelta(seconds=2))):
                return trial
        return None

    def find_event(self, visit_id):
        for trial in self.state["trials"]:
            for event in trial.get("events", []):
                if event["visit_id"] == visit_id:
                    return trial, event
        return None, None

    def event_from_document(self, doc):
        d = doc.to_dict() or {}
        keys = (
            "started_at", "timestamp", "created_at", "camera_cat", "camera_confidence",
            "camera_votes", "ble_cat", "ble_votes", "weight", "status", "automatic",
            "user_response", "visit_logged", "cat_id", "weight_match", "image_path",
        )
        event = {key: (iso(d[key]) if isinstance(d.get(key), datetime) else d.get(key)) for key in keys}
        event["visit_id"] = doc.id
        event.setdefault("visit_doc_count", 0)
        event.setdefault("weight_doc_count", 0)
        return event

    def fetch_linked_records(self, ev):
        """Validate the SAME visit_id across all cat profiles; read-only."""
        from google.api_core.retry import Retry
        found_visits, found_weights = [], []
        for cat in self.profile_ids:
            profile = self.user.collection("cats").document(cat)
            a = profile.collection("litter_visits").document(ev["visit_id"]).get(timeout=12, retry=Retry())
            b = profile.collection("weight_measurements").document(ev["visit_id"]).get(timeout=12, retry=Retry())
            if a.exists:
                found_visits.append((cat, a.to_dict() or {}))
            if b.exists:
                found_weights.append((cat, b.to_dict() or {}))
        ev["visit_doc_count"] = len(found_visits)
        ev["visit_doc_cats"] = [x[0] for x in found_visits]
        ev["weight_doc_count"] = len(found_weights)
        ev["visit_weight"] = found_visits[0][1].get("weight") if len(found_visits) == 1 else None
        ev["measurement_weight"] = found_weights[0][1].get("weight") if len(found_weights) == 1 else None

    def refresh_one(self, trial, ev, force=False):
        from google.api_core.retry import Retry
        vid = ev["visit_id"]
        now = time.monotonic()
        # Check pending confirmations every poll; automatic records only until verified.
        complete = (ev.get("visit_doc_count") == 1 and ev.get("weight_doc_count") == 1
                    and ev.get("visit_logged") is True)
        if not force and complete:
            return False
        if not force and now - self.last_refresh.get(vid, 0) < POLL_SECONDS:
            return False
        self.last_refresh[vid] = now
        snap = self.user.collection("identification_logs").document(vid).get(timeout=12, retry=Retry())
        if not snap.exists:
            return False
        updated = self.event_from_document(snap)
        previous = json.dumps(ev, sort_keys=True, default=str)
        ev.update({k:v for k,v in updated.items() if k not in ("visit_doc_count", "weight_doc_count")})
        if ev.get("visit_logged") is True:
            self.fetch_linked_records(ev)
        return json.dumps(ev, sort_keys=True, default=str) != previous

    def poll(self, force=False):
        from firebase_admin import firestore
        from google.api_core.retry import Retry
        from google.cloud.firestore_v1.base_query import FieldFilter
        query = (self.user.collection("identification_logs")
                 .where(filter=FieldFilter("created_at", ">=", self.last_watermark))
                 .order_by("created_at", direction=firestore.Query.ASCENDING).limit(100))
        docs = list(query.stream(timeout=20, retry=Retry()))
        changed = False
        new_names = []
        with self.lock:
            for doc in docs:
                dat = doc.to_dict() or {}
                creation = as_dt(dat.get("created_at"))
                if creation and creation > self.last_watermark:
                    self.last_watermark = creation  # use >= so simultaneous timestamps are safe
                if doc.id in self.seen_new_ids:
                    continue
                ev = self.event_from_document(doc)
                trial = self.trial_for_event(ev)
                if trial:
                    trial["events"].append(ev)
                    self.last_refresh.pop(doc.id, None)
                    new_names.append(f"Trial {trial['number']} -> {doc.id[:8]}, {ev.get('status')}")
                else:
                    self.state["unmatched_events"][doc.id] = ev
                    new_names.append(f"UNMATCHED visit {doc.id[:8]} (no corresponding started trial)")
                self.seen_new_ids.add(doc.id)
                changed = True
            # Sometimes a visit uploads after the trial ended. Its Pi started_at still matches.
            for vid, ev in list(self.state["unmatched_events"].items()):
                trial = self.trial_for_event(ev)
                if trial:
                    trial["events"].append(ev)
                    del self.state["unmatched_events"][vid]
                    changed = True
            for trial in self.state["trials"]:
                for ev in trial.get("events", []):
                    try:
                        if self.refresh_one(trial, ev, force=force):
                            changed = True
                    except Exception as exc:
                        print(f"\nVisit {ev['visit_id'][:8]} record check deferred: {exc}")
            if changed:
                self.save()
        for msg in new_names:
            print("\n[Firebase] " + msg)
        if changed:
            print("[Saved] all_trials.csv updated")
        return changed

    def run_poller(self):
        while not self.stop.is_set():
            try:
                self.poll()
            except Exception as exc:
                # A Firebase timeout should not end testing or lose local data.
                print(f"\n[Firebase retry on next poll] {type(exc).__name__}: {exc}")
            self.stop.wait(POLL_SECONDS)

    def start_trial(self, name):
        cat = next((c for c in self.profile_ids if same_cat(c, name)), None)
        if cat is None:
            print("Unknown cat. Available profiles: " + ", ".join(self.profile_ids))
            return
        with self.lock:
            if self.state["trials"] and not self.state["trials"][-1].get("end"):
                print("Finish the active trial with 'end' first.")
                return
            number = len(self.state["trials"]) + 1
            self.state["trials"].append({
                "number": number, "actual_cat": cat, "start": iso(utcnow()),
                "end": None, "events": [], "app_seen_at": None, "app_weight": None,
                "notes": "",
            })
            self.save()
        print(f"\nTRIAL {number:02d} STARTED: {cat}. Let the cat approach normally.")
        print("After the cat steps OFF, type: end")

    def end_trial(self):
        with self.lock:
            if not self.state["trials"] or self.state["trials"][-1].get("end"):
                print("No trial in progress. Start one with 'start <cat>'.")
                return
            trial = self.state["trials"][-1]
            trial["end"] = iso(utcnow())
            self.save()
        print(f"Trial {trial['number']} ended. Firebase may take a few seconds to upload.")
        print("When the COMPLETED visit appears in PUUR, type: seen <displayed_weight_lb>")
        print("For example: seen 13.4. Do NOT mark a pending confirmation alert as 'seen'.")

    def finish_handsfree_attempt(self, cat_name):
        """Hands-free mode: one Enter AFTER the cat leaves; auto-arm next attempt.

        Each real physical attempt, including one where Pi produces NO event,
        gets a trial number. Firestore events are linked via Pi timestamps,
        not by requiring an operator to type while handling their cat.
        """
        self.end_trial()
        self.start_trial(cat_name)
        print("Hands-free: guide the cat for the next visit, then press Enter once after it ends.")

    def discard_unused_handsfree_trial(self):
        """Discard the automatically armed next attempt, if it never happened."""
        with self.lock:
            if not self.state["trials"]:
                return
            t = self.state["trials"][-1]
            if not t.get("end") and not t.get("events"):
                self.state["trials"].pop()
                self.save()
                print("Unused automatically armed trial removed from the log.")
            elif not t.get("end"):
                print("Latest trial has received an event. It will stay in the log; check it before closing.")

    def mark_seen(self, parts):
        if not parts:
            print("Usage: seen 13.4   OR   seen 3 13.4  (trial 3)")
            return
        with self.lock:
            if len(parts) == 1:
                if not self.state["trials"]:
                    print("No trials yet."); return
                trial = self.state["trials"][-1]
                weight_text = parts[0]
            elif len(parts) == 2:
                try:
                    number = int(parts[0])
                    trial = self.state["trials"][number - 1]
                except (ValueError, IndexError):
                    print("Unknown trial number."); return
                weight_text = parts[1]
            else:
                print("Usage: seen 13.4   OR   seen 3 13.4"); return
            try:
                value = Decimal(weight_text)
                if not value.is_finite() or not 0 < value < 100:
                    raise InvalidOperation
            except (InvalidOperation, ValueError):
                print("Enter a numeric app weight, such as 13.4."); return
            trial["app_seen_at"] = iso(utcnow())
            trial["app_weight"] = weight_text
            self.save()
            elapsed = delivery_seconds(trial, trial["events"][0]) if len(trial["events"]) == 1 else None
        if elapsed is None:
            print(f"App sighting saved for trial {trial['number']}; waiting for matching Pi log to calculate delivery.")
        else:
            print(f"Trial {trial['number']} UI recorded: {elapsed:.2f} s after Pi visit completion; {weight_text} lb displayed.")

    def note(self, text):
        if not text:
            print("Usage: note <what happened>"); return
        with self.lock:
            if not self.state["trials"]:
                print("No trial started."); return
            t = self.state["trials"][-1]
            t["notes"] = ((t.get("notes") or "") + " | " + text).strip(" |")
            self.save()
        print("Note saved.")

    def summary_text(self):
        trials = self.state["trials"]
        first_20 = trials[:20]
        completed = [t for t in trials if t.get("end")]
        evaluated_20 = [t for t in first_20 if t.get("end")]
        detected = sum(r04_pass(t) for t in evaluated_20)
        successful = [t for t in completed if r05_pass(t)]
        first_10 = successful[:10]
        first_5 = successful[:5]
        dup = [t["number"] for t in trials if len(t.get("events", [])) > 1]
        r06 = [r06_result(t) for t in first_10]
        r08 = [r08_result(t) for t in first_5]
        return "\n".join([
            "PUURFECTLY WIRED — R04 / R05 / R06 / R08 EVIDENCE (REAL VISITS ONLY)",
            "Session UTC: " + self.state["session_start"],
            f"Physical trials started: {len(trials)}; finished: {len(completed)}",
            f"R04 first 20 attempts (camera + BLE + load cells): {detected}/{len(evaluated_20)} completed attempts",
            "R04 target: 18 successful detections out of 20 controlled attempts (do not stop early).",
            f"R05 valid one-record completed visits: {len(successful)}; target: 20.",
            f"R05 multiple-identification-log attempts: {dup or 'none detected'}",
            f"R06 first 10 eligible completed visits: {len(first_10)}/10; observed results: {r06}",
            f"R08 first 5 eligible completed visits: {len(first_5)}/5; observed results: {r08}",
            f"Initial Firestore litter_visits count: {self.state.get('initial_visit_count')}",
            f"Latest Firestore litter_visits count: {self.state.get('end_visit_count')}",
            f"Unmatched events: {len(self.state.get('unmatched_events', {}))}",
            "\nR06 requires operator marking when the COMPLETED record appears in the Flutter UI.",
            "A pending alert is not a completed visit. Human timing can add reaction delay.",
            "R08 requires entering the weight exactly as shown in Flutter.",
            "A manual confirmation cannot replace missing R04 camera or BLE detection evidence.",
            "These are evidence counts, NOT a final PASS until all approved sample sizes and criteria are checked.",
            "",
        ])

    def show_status(self):
        with self.lock:
            print("\n" + self.summary_text())
            print("#  CAT    EVIDENCE   VISITS  UI TIME  APP WEIGHT   STATUS")
            for trial in self.state["trials"]:
                evs = trial.get("events", [])
                evidence = "PASS" if r04_pass(trial) else ("MISS" if trial.get("end") else "...")
                count = sum(int(e.get("visit_doc_count") or 0) for e in evs)
                d = delivery_seconds(trial, evs[0]) if len(evs) == 1 else None
                print(f"{trial['number']:2}  {trial['actual_cat']:<6} {evidence:<9}  {count:<6}  "
                      f"{str(d) if d is not None else '-':<7}  {str(trial.get('app_weight') or '-'):10}  "
                      f"{','.join(str(e.get('status')) for e in evs) or '-'}")
            print("\n")

    def final_refresh(self):
        try:
            self.poll(force=True)
        except Exception as exc:
            print(f"Firebase refresh failed; local evidence is still saved: {exc}")
        try:
            self.state["end_visit_count"] = self.count_visits()
        except Exception as exc:
            print(f"Final Firestore record count unavailable: {exc}")
        self.save()


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", metavar="FOLDER", help="Resume a previous saved session folder")
    parser.add_argument("--self-test", action="store_true", help="Run local logic checks without Firebase")
    parser.add_argument("--hands-free", metavar="CAT", help="Hands-free trial mode: press Enter after each physical attempt")
    args = parser.parse_args()
    if args.self_test:
        t = {"number":1,"actual_cat":"Kujza","start":iso(utcnow()),"end":iso(utcnow()),
             "events":[{"visit_id":"x","camera_cat":"Kujza","ble_cat":"kujza", "weight":13.4,
                        "visit_logged":True,"visit_doc_count":1,"weight_doc_count":1,
                        "visit_weight":13.4,"measurement_weight":13.4,"timestamp":iso(utcnow())}],
             "app_weight":"13.4", "app_seen_at":iso(utcnow())}
        assert r04_pass(t) and r05_pass(t) and r08_result(t)=="PASS"
        t["events"][0]["camera_cat"] = None
        assert not r04_pass(t)
        print("Self-test PASS — scoring functions work without contacting Firebase.")
        return

    root = Path.cwd() / "test_results" / "R04_R05_R06_R08"
    if args.resume:
        folder = Path(args.resume).expanduser().resolve()
        if not (folder / "session.json").exists():
            parser.error("--resume folder does not contain session.json")
        logger = EvidenceLogger(folder, resume=True)
    else:
        name = utcnow().strftime("session_%Y%m%d_%H%M%S_UTC")
        logger = EvidenceLogger(root / name)
    try:
        logger.connect()
    except Exception as exc:
        print("Could not start verification logger: " + str(exc), file=sys.stderr)
        sys.exit(1)
    hands_free_cat = None
    if args.hands_free:
        hands_free_cat = next((c for c in logger.profile_ids if same_cat(c, args.hands_free)), None)
        if hands_free_cat is None:
            print("Unknown hands-free cat; available: " + ", ".join(logger.profile_ids))
            sys.exit(1)
        if logger.state["trials"] and logger.state["trials"][-1].get("end") is None:
            print("Resuming existing active trial for " + logger.state["trials"][-1]["actual_cat"])
        else:
            logger.start_trial(hands_free_cat)
        print("\nHANDS-FREE MODE: " + hands_free_cat)
        print("After EVERY physical attempt (even if Firebase did not log it),")
        print("press ENTER ONCE after the cat has stepped off and you are free.")
        print("The next trial starts automatically. Type 'finish' when done.")
        print("Do not press Enter for a visit that never happened.\n")
    print("\nCOMMANDS:")
    print("  start <cat>  = begin physical visit trial (BEFORE approach)")
    print("  end           = cat has stepped OFF the mat")
    print("  seen 13.4     = completed visit appeared in PUUR; enter displayed weight")
    print("  seen 3 13.4   = same, but for earlier trial #3")
    print("  note text     = add observation to latest trial")
    print("  status        = show totals and individual trials")
    print("  refresh       = recheck Firebase documents")
    print("  quit          = finish and save; resume later using --resume <folder>")
    if hands_free_cat:
        print("  ENTER         = end current real attempt and arm the next one")
        print("  finish        = remove unused next attempt, refresh, and exit")
    print("\nLeave main.py running separately. All Firebase operations here are reads.\n")
    thread = threading.Thread(target=logger.run_poller, daemon=True)
    thread.start()
    try:
        while True:
            try:
                command = input("VERIFY> ").strip()
            except EOFError:
                command = "quit"
            if not command:
                if hands_free_cat:
                    logger.finish_handsfree_attempt(hands_free_cat)
                continue
            words = command.split()
            op = words[0].lower()
            if op in ("start", "s"):
                if len(words) < 2:
                    print("Usage: start <cat>")
                else:
                    logger.start_trial(words[1])
            elif op in ("end", "e"):
                if hands_free_cat:
                    logger.finish_handsfree_attempt(hands_free_cat)
                else:
                    logger.end_trial()
            elif op in ("seen", "v"):
                logger.mark_seen(words[1:])
            elif op == "note":
                logger.note(command.partition(" ")[2])
            elif op in ("status", "list", "stats"):
                logger.show_status()
            elif op == "refresh":
                logger.final_refresh(); logger.show_status()
            elif op == "finish" and hands_free_cat:
                logger.discard_unused_handsfree_trial()
                break
            elif op in ("quit", "exit", "q"):
                if hands_free_cat:
                    logger.discard_unused_handsfree_trial()
                break
            elif op == "help":
                print("Commands: start <cat>, end, seen <weight>, seen <trial> <weight>, note <text>, status, refresh, quit"
                      + (", ENTER (close attempt/start next), finish" if hands_free_cat else ""))
            else:
                print("Unknown command. Type 'help'.")
    except KeyboardInterrupt:
        print("\nStopping logger (mat stays running) ...")
    finally:
        logger.stop.set()
        thread.join(timeout=2)
        with logger.lock:
            logger.final_refresh()
            logger.show_status()
        print("Evidence saved to: " + str(logger.folder))
        print("Files: all_trials.csv, summary.txt, session.json")


if __name__ == "__main__":
    main()
