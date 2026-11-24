"""The check register: every QA check the hub is meant to run, evaluated per client.

config/checks.yaml lists the checks with their criteria. This module turns a snapshot
(plus the team's decisions) into one status per client per check:

    pass       the check ran for this client and raised nothing that is still open
    fail       it raised flags that are still open (count and worst severity attached)
    blocked    the data the check needs could not be read this run (never a pass)
    na         the check does not apply to this client (no dashboards, no budgets)
    not_built  the check is in the ground rules but not implemented yet (a coverage gap)

The UI shows these like a run sheet, so what is NOT covered is as visible as what failed.
"""
from __future__ import annotations

from datetime import date, datetime

from . import config

STATUSES = ("fail", "blocked", "not_built", "na", "pass")
SEV_RANK = {"client_visible": 0, "internal": 1, "warning": 2}
DONE_STATES = {"done", "decided"}

# Which data section (snapshot.py `section(name, ...)`) each check reads. If that section
# could not be loaded this run, the check is blocked.
DATA_FOR = {
    "REC": ["ads"], "PIPE": ["stages"], "PERF": ["weekly_kpi"], "SPEND": ["pacing"], "COV": [],
}
DATA_OVERRIDE = {
    "REC-10": ["loader_issues"], "REC-12": ["loader_issues"], "REC-16": ["loader_issues"],
    "REC-01": ["ads", "loader_issues"], "REC-03": ["ads", "loader_issues"], "REC-11": ["ads", "loader_issues"],
    "PIPE-05": ["gaps"], "PIPE-06": ["gaps"], "PIPE-07": ["gaps"], "PIPE-08": ["gaps"],
    "PIPE-09": ["unsheeted"], "PIPE-10": ["sisense"], "COV-02": ["gaps"], "COV-03": ["sisense"],
}


def load() -> dict:
    reg = config.load("checks")
    by_kind: dict[str, str] = {}
    for c in reg["checks"]:
        for k in c.get("kinds") or []:
            by_kind.setdefault(k, c["id"])
    reg["by_kind"] = by_kind
    return reg


def _data_for(check_id: str) -> list[str]:
    return DATA_OVERRIDE.get(check_id, DATA_FOR.get(check_id.split("-")[0], []))


def _age_days(as_of: str | None, today: date) -> int | None:
    if not as_of:
        return None
    try:
        return (today - date.fromisoformat(str(as_of)[:10])).days
    except ValueError:
        return None


def evaluate(snap: dict, reg: dict | None = None, today: date | None = None) -> dict:
    """Per client, one row per check. Flags in `snap` should already carry the team's decisions."""
    reg = reg or load()
    today = today or date.today()
    ctx = snap.get("check_context") or {}
    failed = set(ctx.get("failed_sections") or [])
    sources = snap.get("sources") or {}
    flags = snap.get("flags") or []
    by_kind = reg["by_kind"]

    # flag -> check
    flag_check: dict[str, str] = {}
    open_by: dict[tuple, list[dict]] = {}
    for f in flags:
        cid = by_kind.get(f.get("kind"))
        if f.get("kind") == "UNCHECKED":
            cid = None   # handled through failed_sections
        if not cid:
            continue
        flag_check[f["id"]] = cid
        if f.get("state") not in DONE_STATES:
            open_by.setdefault((f["client"], cid), []).append(f)

    out: dict[str, list[dict]] = {}
    for client in snap.get("clients") or []:
        cctx = ctx.get("by_client", {}).get(client, {})
        src = sources.get(client, {})
        rows = []
        for c in reg["checks"]:
            r = {"id": c["id"], "section": c["section"], "title": c["title"], "status": "pass",
                 "severity": None, "open": 0, "resolved": 0, "flags": [], "checked": None, "note": ""}
            opens = open_by.get((client, c["id"]), [])
            resolved = [f for f in flags if f["client"] == client and flag_check.get(f["id"]) == c["id"] and f.get("state") in DONE_STATES]
            r["resolved"] = len(resolved)
            if c.get("status") == "planned":
                r["status"] = "not_built"; r["note"] = c.get("needs") or ""
            elif c.get("applies") == "dashboards" and not src.get("dashboard_list"):
                r["status"] = "na"; r["note"] = "No dashboard listed for this client."
            elif any(d in failed for d in _data_for(c["id"])):
                r["status"] = "blocked"; r["note"] = "Could not read " + ", ".join(d for d in _data_for(c["id"]) if d in failed) + " this run."
            elif c["id"] == "COV-01":
                missing = [s["label"] for s in src.get("sheet_list", []) if not s.get("loaded")]
                if missing:
                    r["status"] = "fail"; r["severity"] = "internal"; r["open"] = len(missing)
                    r["note"] = "Not loaded: " + ", ".join(missing)
                r["checked"] = len(src.get("sheet_list", []))
            elif c["id"] == "COV-02":
                age = _age_days(cctx.get("data_as_of"), today)
                r["checked"] = 1
                if age is None:
                    r["status"] = "blocked"; r["note"] = "No delivery rows read for this client."
                elif age > 3:
                    r["status"] = "fail"; r["severity"] = "warning"; r["open"] = 1
                    r["note"] = f"Delivery data is {age} days old (as of {cctx.get('data_as_of')})."
                else:
                    r["note"] = f"Data as of {cctx.get('data_as_of')}."
            elif c["id"] == "COV-03":
                r["checked"] = len(src.get("dashboard_list", []))
                bad = ((snap.get("sisense") or {}).get("unreachable") or {}).get(client, [])
                if not snap.get("sisense_available"):
                    r["status"] = "blocked"; r["note"] = "Sisense is not connected."
                elif bad:
                    r["status"] = "fail"; r["severity"] = "warning"; r["open"] = len(bad)
                    r["note"] = "Could not read: " + ", ".join(bad)
            elif c["id"] == "COV-04":
                r["checked"] = 1
                if not snap.get("violet_available"):
                    v = snap.get("violet") or {}
                    r["status"] = "blocked"; r["note"] = "Violet is not connected: " + (v.get("reason") or "gateway not configured") + "."
            elif c["id"] == "SPEND-01":
                n = cctx.get("pacing_rows", 0)
                r["checked"] = n
                if not n:
                    r["status"] = "na"; r["note"] = "No current campaign with a budget on this client's trackers."
            if r["status"] == "pass" and opens:
                r["status"] = "fail"
                r["open"] = len(opens)
                r["severity"] = min((f.get("severity") for f in opens), key=lambda s: SEV_RANK.get(s, 9))
                r["flags"] = [f["id"] for f in opens]
            if r["checked"] is None:
                r["checked"] = {"REC": cctx.get("ads_rows"), "PIPE": cctx.get("stage_rows"),
                                "PERF": cctx.get("kpi_series"), "SPEND": cctx.get("pacing_rows")}.get(c["id"].split("-")[0])
                if c["id"] in ("PIPE-05", "PIPE-06", "PIPE-07", "PIPE-08"):
                    r["checked"] = cctx.get("gap_rows")
                if c["id"] == "PIPE-09":
                    r["checked"] = cctx.get("unsheeted_rows")
            rows.append(r)
        out[client] = rows

    tally = {}
    for client, rows in out.items():
        t = {s: 0 for s in STATUSES}
        for r in rows:
            t[r["status"]] += 1
        tally[client] = t
    total = {s: sum(t[s] for t in tally.values()) for s in STATUSES}
    return {"sections": reg["sections"], "checks": reg["checks"], "by_client": out,
            "tally": tally, "total": total, "flag_check": flag_check,
            "generated": datetime.now().isoformat(timespec="seconds")}
