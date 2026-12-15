#!/usr/bin/env python3
"""Repair an R04/R05/R06/R08 logger session after repeated Enter keys.

Shows a preview and asks how many REAL physical attempts occurred (including
true misses). Archives all three original files before trimming only trailing
empty accidental entries. Never changes Firebase data.

Run from ~/cat-litter-mat after copying this script alongside the ORIGINAL hands-free logger:
  python3 repair_verification_session.py
"""

from __future__ import annotations
import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, help="Session folder (default: latest session under test_results)")
    args = parser.parse_args()

    root = Path.cwd() / "test_results" / "R04_R05_R06_R08"
    folders = sorted(p.parent for p in root.glob("session_*/session.json"))
    folder = args.session.expanduser().resolve() if args.session else (folders[-1] if folders else None)
    if folder is None or not (folder / "session.json").is_file():
        sys.exit("No session.json found. Run from ~/cat-litter-mat or use --session <folder>.")

    raw = (folder / "session.json").read_text(encoding="utf-8")
    state = json.loads(raw)
    trials = state.get("trials", [])
    if not isinstance(trials, list) or not trials:
        sys.exit("No trials in this session; nothing to repair.")

    with_events = [(i + 1, len(t.get("events") or [])) for i, t in enumerate(trials) if t.get("events")]
    last_matched = max([i for i, _ in with_events], default=0)
    all_events = sum(n for _, n in with_events)
    print(f"\nSession: {folder}")
    print(f"Logger entries: {len(trials)}")
    print(f"Trials with matched Firebase evidence: {len(with_events)} (total matched documents: {all_events})")
    print(f"Last trial with Firebase evidence: {last_matched if last_matched else 'none'}")
    print("Matched trial numbers: " + (", ".join(str(i) for i, _ in with_events) or "none"))
    print("\nWARNING: A real physical attempt with no Firebase record is still a REAL R04 trial.")
    print("Keep all trials that represent physical attempts, including genuine missed visits.")
    prompt = f"How many REAL physical attempts occurred? [suggested {last_matched}]: "
    choice = input(prompt).strip()
    try:
        keep = int(choice) if choice else last_matched
    except ValueError:
        sys.exit("Not a number. No files changed.")
    if not 1 <= keep <= len(trials):
        sys.exit("Invalid number. No files changed.")
    if keep < last_matched:
        sys.exit("Refusing: that would discard matched Firebase visits. No files changed.")
    tail = trials[keep:]
    important = [
        t.get("number", idx + 1) for idx, t in enumerate(trials)
        if idx >= keep and (t.get("events") or (t.get("notes") or "").strip()
                            or t.get("app_seen_at") or t.get("app_weight") is not None)
    ]
    if important:
        sys.exit(f"Refusing to discard entries with evidence/notes/app data: {important}. No files changed.")
    if not tail:
        print("Nothing to trim; no files changed.")
        return

    print(f"\nProposed change: keep trials 1–{keep}; remove {len(tail)} trailing EMPTY logger entries.")
    print("Firebase visits, identification logs, weight records, and Pi code remain untouched.")
    if input("Type REPAIR to back up originals and apply: ").strip() != "REPAIR":
        print("Cancelled. No files changed.")
        return

    stamp = datetime.now(timezone.utc).strftime("backup_before_repair_%Y%m%d_%H%M%S_%f_UTC")
    backup = folder / stamp
    backup.mkdir()
    for name in ("session.json", "all_trials.csv", "summary.txt"):
        source = folder / name
        if source.exists():
            shutil.copy2(source, backup / name)

    state["trials"] = trials[:keep]
    # Use the unchanged logger's writer to regenerate synchronized JSON, CSV and summary.
    # Importing the module does not start main.py or connect to Firebase.
    import importlib.util
    module_path = Path(__file__).with_name("visit_requirements_logger_handsfree.py")
    if not module_path.is_file():
        sys.exit(f"Backup completed, but missing {module_path.name}. Files remain unchanged.")
    spec = importlib.util.spec_from_file_location("puur_verifier_original", module_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    logger = mod.EvidenceLogger(folder, resume=True)
    logger.state["trials"] = state["trials"]
    logger.save()

    reread = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    saved = reread["trials"]
    assert len(saved) == keep
    assert sum(len(t.get("events") or []) for t in saved) == all_events
    print("\nREPAIR COMPLETE")
    print(f"Kept {len(saved)} trials and all {all_events} matched Firebase documents.")
    print(f"Original session files backed up to: {backup}")
    print(f"Updated files: {folder}/session.json, all_trials.csv, summary.txt")


if __name__ == "__main__":
    main()
