"""Carry statuses, owners and notes from the old per-size flags onto the grouped flag that replaced them.

    python scripts/hub2_carry_over_sizes.py <edits-dir> <out-dir> [--apply]

<edits-dir> holds the live hub's issues/*.json and events/*.json (ArtifactData list with out_dir), already pulled into
SQLite with scripts/pull_hub_edits.py. <out-dir> receives batch-NN.json files: the ArtifactData "batch" writes that put
the same carry-over on the live hub (issues/<key> docs and events/<key>__<ts>__<id> docs). Without --apply nothing is
written to SQLite; the batch files are produced either way and are applied with the ArtifactData tool by hand.

Rules (Yaniv, 2026-12-08: "carry over the statuses and notes from the old per-size flags"):
- members = the per-size issues (same client, check, window, platform) whose naming key matches the grouped key's stem.
- status: Verified only when every member that had a status is Verified; otherwise the furthest-along non-Verified
  status any member reached; Open when nobody touched any member.
- owner: the owner most members share.
- every note, status change and owner change on a member is copied onto the grouped issue with its original time and
  author, the note suffixed "(from the 300x250 flag)"; one note says what was carried over and from how many flags.
Issues whose members were never touched are left alone.
"""
from __future__ import annotations

import glob
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub2.store import WORKFLOW  # noqa: E402

DB = ROOT / "data" / "hub2" / "live.sqlite"


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def size_of(key: str, stem: str) -> str:
    sp, kp = stem.split("_"), key.split("_")
    for i, t in enumerate(sp):
        if t == "*" and i < len(kp):
            return kp[i]
    return "?"


def main(argv=None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 2:
        print(__doc__); return 2
    edits, out = Path(args[0]), Path(args[1])
    apply = "--apply" in args
    out.mkdir(parents=True, exist_ok=True)
    live_issue_docs = {Path(p).stem: json.load(open(p)) for p in glob.glob(str(edits / "issues" / "*.json"))}
    live_events = []
    for p in glob.glob(str(edits / "events" / "*.json")):
        e = json.load(open(p)); e = e.get("data", e); e["_id"] = Path(p).stem; live_events.append(e)
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    groups = [dict(r) for r in c.execute("SELECT * FROM issues WHERE grain LIKE '%\"group\": \"sizes\"%'")]
    writes, summary, touched = [], [], 0
    ts0 = now_iso()
    for g in groups:
        gr = json.loads(g["grain"]); stem = gr["naming_key"]
        pat = "^" + re.escape(stem).replace("\\*", "[^_]+") + "$"
        rows = [dict(r) for r in c.execute("SELECT * FROM issues WHERE client=? AND \"check\"=? AND window=? AND grain NOT LIKE '%\"group\"%'", (g["client"], g["check"], g["window"]))]
        members = [r for r in rows if re.match(pat, json.loads(r["grain"]).get("naming_key") or "") and json.loads(r["grain"]).get("platform") == gr.get("platform")]
        if not members:
            continue
        events = []
        for m in members:
            size = size_of(json.loads(m["grain"])["naming_key"], stem)
            db_ev = [e for e in live_events if e.get("issue_key") == m["issue_key"] and e.get("kind") in ("note", "status", "owner")]
            for e in db_ev:
                events.append({"issue_key": g["issue_key"], "ts": e["ts"], "actor_id": e.get("actor_id"), "kind": e["kind"], "from_value": e.get("from_value"),
                               "to_value": e.get("to_value"), "note": (e["note"] + f" (from the {size} flag)") if e.get("note") else None, "size": size})
            for e in c.execute("SELECT * FROM issue_events WHERE issue_key=? AND kind IN ('note','status','owner') ORDER BY id", (m["issue_key"],)):
                e = dict(e)
                if e.get("actor") == "live hub":   # a copy of a live-hub event: the db one above is the original
                    continue
                if any(x["kind"] == e["kind"] and (x.get("note") or "").startswith(e.get("note") or "\x00") and x.get("to_value") == e.get("to_value") for x in events if x["size"] == size):
                    continue
                events.append({"issue_key": g["issue_key"], "ts": e["ts"], "actor": e.get("actor"), "kind": e["kind"], "from_value": e.get("from_value"),
                               "to_value": e.get("to_value"), "note": (e["note"] + f" (from the {size} flag)") if e.get("note") else None, "size": size})
        # the same change made on several sizes becomes one event naming all of them
        merged: dict[tuple, dict] = {}
        for e in events:
            base_note = re.sub(r" \(from the [^)]+ flag\)$", "", e.get("note") or "")
            k = (e["kind"], e.get("actor_id") or e.get("actor"), base_note, e.get("to_value"))
            if k in merged:
                merged[k]["sizes"].append(e["size"]); merged[k]["ts"] = min(merged[k]["ts"], e["ts"])
            else:
                merged[k] = {**e, "sizes": [e["size"]], "base_note": base_note}
        events = []
        for e in merged.values():
            szs = sorted(set(e["sizes"]))
            note = (e["base_note"] + (f" (from the {szs[0]} flag)" if len(szs) == 1 else f" (from the {', '.join(szs)} flags)")) if e["base_note"] else None
            events.append({k: v for k, v in e.items() if k not in ("sizes", "base_note")} | {"note": note})
        statuses = [m["status"] for m in members if m["status"] != "Open"]
        owners = [m["owner"] for m in members if m["owner"]]
        if not statuses and not owners and not events:
            continue
        if statuses and all(s == "Verified" for s in statuses):
            status = "Verified"
        else:
            non_v = [s for s in statuses if s != "Verified"]
            status = max(non_v, key=WORKFLOW.index) if non_v else "Open"
        owner = Counter(owners).most_common(1)[0][0] if owners else None
        events.sort(key=lambda e: e["ts"])
        n = len(members); sizes = sorted({e["size"] for e in events} | {size_of(json.loads(m["grain"])["naming_key"], stem) for m in members if m["status"] != "Open" or m["owner"]})
        carry_note = f"Carried over from {n} per-size flags that this one replaces ({', '.join(sizes)}): status {status}" + (f", owner {owner}" if owner else "") + "."
        events.append({"issue_key": g["issue_key"], "ts": ts0, "actor": "hub", "kind": "note", "from_value": None, "to_value": None, "note": carry_note, "size": ""})
        summary.append((g["issue_key"], g["client"], g["check"], n, status, owner, len(events) - 1))
        touched += 1
        # live hub: the issue doc (new, so no version pin) and one doc per event
        cur_doc = live_issue_docs.get(g["issue_key"])
        doc = {"status": status, "owner": owner, "version": int((cur_doc or {}).get("data", cur_doc or {}).get("version", 0) or 0) + 1, "updated_at": ts0, "updated_by": None,
               "verified_at": ts0 if status == "Verified" else None}
        w = {"op": "set", "collection": "issues", "doc_id": g["issue_key"], "data": doc}
        if cur_doc:
            w["if_version"] = cur_doc.get("version") if "version" in cur_doc and "data" in cur_doc else None
        writes.append(w)
        for i, e in enumerate(events):
            body = {k: v for k, v in e.items() if k != "size"}
            writes.append({"op": "set", "collection": "events", "doc_id": f"{g['issue_key']}__{re.sub(r'[^0-9]', '', e['ts'])}__c{i:02d}", "data": body})
        if apply:
            c.execute("UPDATE issues SET status=?, owner=?, verified_at=CASE WHEN ?='Verified' THEN ? ELSE verified_at END, updated_at=?, version=version+1 WHERE issue_key=?",
                      (status, owner, status, ts0, ts0, g["issue_key"]))
            if status != "Open":
                c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note) VALUES (?,?,?,?,?,?,?)",
                          (g["issue_key"], ts0, "hub", "status", "Open", status, None))
            if owner:
                c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value) VALUES (?,?,?,?,?,?)", (g["issue_key"], ts0, "hub", "owner", None, owner))
            for e in events:
                if e["kind"] == "note" and e.get("note"):
                    c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, note) VALUES (?,?,?,?,?)", (g["issue_key"], e["ts"], e.get("actor") or "live hub", "note", e["note"]))
    if apply:
        c.commit()
    for i in range(0, len(writes), 50):
        (out / f"batch-{i // 50:02d}.json").write_text(json.dumps({"writes": writes[i:i + 50]}, indent=1))
    for s in summary:
        print("group %s  %s %s  members %d -> status %s, owner %s, events %d" % s)
    print(f"grouped issues touched: {touched} of {len(groups)}; live-hub writes: {len(writes)} in {(len(writes) + 49) // 50} batch file(s) under {out}; SQLite {'updated' if apply else 'not changed (dry run)'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
