"""Bring the edits people made on the live hub (the claude.ai artifact's database) back into the local store before a refresh.

    python scripts/pull_hub_edits.py <dir>      # <dir> holds issues/*.json and events/*.json exported with the ArtifactData tool
                                                # (action list, out_dir=<dir>) for https://claude.ai/artifact/DQyCyytkhiLtX9RBP4gwqx

Why: the daily run (hub2.jobs run) reconciles against data/hub2/live.sqlite, and its one human-state rule, a Verified issue
that fails again reopens as regressed, needs the statuses people set on the live hub. The live hub keeps notes, statuses and
owners in the artifact database, not in SQLite, so a refresh never overwrites them; this script copies them down so the
rules see them. It writes only what differs, through the same Store.update_issue path the local API uses, and never
touches Snowflake or the sheets.
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub2.store import Store  # noqa: E402


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if not args:
        print(__doc__); return 2
    d = Path(args[0])
    st = Store(mode="live")
    changed, seen_notes = 0, 0
    issues = {Path(p).stem: json.load(open(p)) for p in glob.glob(str(d / "issues" / "*.json"))}
    events = [json.load(open(p)) for p in glob.glob(str(d / "events" / "*.json"))]
    for key, doc in issues.items():
        body = doc.get("data", doc)
        cur = st.issue(key)
        if not cur:
            print("skip (not in store):", key); continue
        status = body.get("status") or cur["status"]
        owner = body.get("owner") or ""
        if status != cur["status"] or owner != (cur["owner"] or ""):
            st.update_issue(key, actor="live hub", status=status if status != cur["status"] else None, owner=owner if owner != (cur["owner"] or "") else None)
            changed += 1
    have = {(e.get("data", e).get("issue_key"), e.get("data", e).get("ts"), e.get("data", e).get("note")) for e in events if e.get("data", e).get("kind") == "note"}
    for key, ts, note in sorted(x for x in have if x[0] and x[2]):
        cur = st.issue(key)
        if cur and not any(ev.get("kind") == "note" and ev.get("note") == note for ev in cur["events"]):
            st.update_issue(key, actor="live hub", note=note); seen_notes += 1
    print(f"issues updated: {changed}; notes copied: {seen_notes}; live-hub issue docs read: {len(issues)}; events read: {len(events)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
