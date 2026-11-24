"""Violet as a second reviewer: one question per issue, her verdict stored on the issue, never a veto.

Decided with Yaniv 2026-11-24: Violet is asked about each issue once when it first appears (client-visible
and failing first), and again if it regresses after Verified. Her answer is recorded as agrees / disagrees /
unanswered and shown next to the flag. A disagreement never hides the flag; the call decides. Every
question is a paid agent run (Bedrock + Snowflake), so the batch is capped per run and throttled.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from . import config
from .store import Store

log = logging.getLogger("hub2.violet")
VERDICTS = ("agrees", "disagrees", "unanswered")
FIRST_LINE = re.compile(r"^[\s*#_>-]*(AGREE|DISAGREE|CANNOT ANSWER|CAN'T ANSWER|CANNOT)\b", re.I)


def settings() -> dict:
    v = (config.hub2().get("violet") or {})
    on_run = bool(v.get("on_run", True)) and os.environ.get("HUB2_VIOLET_ON_RUN", "1") not in ("0", "false", "no")
    return {"on_run": on_run, "max_per_run": int(v.get("max_per_run", 40)),
            "severities": list(v.get("severities") or ["client_visible"]), "pause_seconds": float(v.get("pause_seconds", 2)),
            "retry_unanswered_hours": int(v.get("retry_unanswered_hours", 24))}


def prompt_for(issue: dict) -> str:
    grain = {k: v for k, v in (issue.get("grain") or {}).items() if v not in (None, "")}
    refresh = issue.get("refresh") or {}
    lines = [
        "You are a second reviewer for BPD's Data QA Hub. The hub compared the client's traffic sheet with Snowflake and raised the finding below.",
        "Check it independently against DB_BPD_P_RAW.SEMANTIC.V_THIRDBASE_DAILY (and the tracker views under DB_BPD_P_RAW.TRACKER if useful) and say whether you agree.",
        f"Client: {issue.get('client')}.",
        f"Platform: {issue.get('platform') or 'n/a'}. Campaign: {issue.get('campaign') or 'n/a'}.",
        f"Identity: {json.dumps(grain, sort_keys=True)}. Window: {issue.get('window')}.",
        f"Finding: {issue.get('title')}.",
        f"Expected: {issue.get('expected')}",
        f"Observed by the hub: {issue.get('observed')}",
    ]
    if refresh.get("last_date"):
        lines.append(f"The hub's delivery data runs through {refresh.get('last_date')}.")
    lines += [
        "Reply with exactly one of AGREE, DISAGREE or CANNOT ANSWER on the first line.",
        "Then at most three sentences for a non-technical reader: what you found, with the figures and the date your data runs through.",
        "Plain English only: no table, view or column names and no SQL. Say 'the delivery data' for V_THIRDBASE_DAILY and 'the traffic sheet' for the tracker. Write dates like Nov 22, 2026. No markdown.",
        "Do not restate the question.",
    ]
    return "\n".join(lines)


def parse_verdict(text: str | None) -> str:
    if not text:
        return "unanswered"
    first = next((ln for ln in text.splitlines() if ln.strip()), "")
    m = FIRST_LINE.match(first)
    if not m:
        return "unanswered"
    w = m.group(1).upper()
    return "agrees" if w == "AGREE" else "disagrees" if w == "DISAGREE" else "unanswered"


def ask_one(client_obj, issue: dict) -> tuple[str, str]:
    """(verdict, text). Never raises; a failure is an 'unanswered' verdict with the reason as text."""
    from hub.violet_client import VioletError
    try:
        text = client_obj.ask_or_raise(prompt_for(issue), timeout=240)
    except VioletError as e:
        return "unanswered", f"Violet could not answer: {e}"
    return parse_verdict(text), text.strip()


def run(store: Store, clients: list[str] | None = None, run_id: str | None = None, limit: int | None = None,
        severities: list[str] | None = None, dry_run: bool = False, client_obj=None) -> dict:
    """Ask Violet about the issues that still need her verdict. Returns counts; never raises."""
    s = settings()
    limit = s["max_per_run"] if limit is None else limit
    limit = max(1, min(int(limit), 500))           # always a positive cap: each question is paid
    severities = severities or s["severities"]
    out = {"asked": 0, "agrees": 0, "disagrees": 0, "unanswered": 0, "skipped": 0, "candidates": 0, "reason": ""}
    clients = clients or config.clients()
    cands = store.violet_candidates(clients, severities, s["retry_unanswered_hours"], limit)
    out["candidates"] = len(cands)
    if not cands:
        return out
    if dry_run:
        out["skipped"] = len(cands)
        return out
    if client_obj is None:
        from hub.violet_client import from_config
        client_obj = from_config(config.sources())
    p = client_obj.probe()
    if not (p.get("authenticated") and p.get("model_ok")):
        out["reason"] = "Violet not reachable: " + (p.get("reason") or "gateway not configured")
        out["skipped"] = len(cands)
        log.warning(out["reason"])
        return out
    for i, issue in enumerate(cands):
        verdict, text = ask_one(client_obj, issue)
        store.set_violet(issue["issue_key"], verdict, text, run_id=run_id)
        out["asked"] += 1
        out[verdict] += 1
        log.info("violet %s on %s (%s)", verdict, issue["issue_key"], issue.get("title"))
        if i + 1 < len(cands) and s["pause_seconds"]:
            time.sleep(s["pause_seconds"])
    return out
