"""The hub's own application store: SQLite, one file per mode (live vs fixture never mix).

Holds runs, observations, issues (detection + human workflow), issue events, agendas,
plan snapshots and source refresh evidence. Snowflake, sheets and Sisense are never written.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .config import DATA

WORKFLOW = ["Open", "Investigating", "Waiting on confirmation", "Ready for verification", "Verified"]
MACHINE = ["fail", "pending", "unchecked", "pass", "unknown"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, client TEXT NOT NULL, mode TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL, as_of TEXT, coverage TEXT NOT NULL DEFAULT '{}', counts TEXT NOT NULL DEFAULT '{}', error TEXT, attempt INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS observations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, issue_key TEXT NOT NULL, client TEXT NOT NULL, "check" TEXT NOT NULL,
  state TEXT NOT NULL, severity TEXT NOT NULL, title TEXT NOT NULL, expected TEXT, observed TEXT, evidence TEXT NOT NULL DEFAULT '{}',
  source TEXT, refresh TEXT NOT NULL DEFAULT '{}', rule_version TEXT NOT NULL, observed_at TEXT NOT NULL,
  UNIQUE(run_id, issue_key));
CREATE INDEX IF NOT EXISTS obs_key ON observations(issue_key, observed_at);
CREATE TABLE IF NOT EXISTS issues (
  issue_key TEXT PRIMARY KEY, client TEXT NOT NULL, "check" TEXT NOT NULL, platform TEXT, campaign TEXT, grain TEXT NOT NULL,
  window TEXT NOT NULL, title TEXT NOT NULL, expected TEXT, observed TEXT, evidence TEXT NOT NULL DEFAULT '{}', source TEXT,
  refresh TEXT NOT NULL DEFAULT '{}', rule_version TEXT NOT NULL, severity TEXT NOT NULL, explanation TEXT,
  machine_state TEXT NOT NULL, first_seen TEXT NOT NULL, last_seen TEXT NOT NULL, last_run_id TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'Open', owner TEXT, regressed INTEGER NOT NULL DEFAULT 0, regressions INTEGER NOT NULL DEFAULT 0,
  verified_at TEXT, needs_team_input INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS issues_client ON issues(client, status);
CREATE TABLE IF NOT EXISTS issue_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, issue_key TEXT NOT NULL, ts TEXT NOT NULL, actor TEXT NOT NULL, kind TEXT NOT NULL,
  from_value TEXT, to_value TEXT, note TEXT, run_id TEXT);
CREATE INDEX IF NOT EXISTS events_key ON issue_events(issue_key, ts);
CREATE TABLE IF NOT EXISTS agendas (
  id INTEGER PRIMARY KEY AUTOINCREMENT, client TEXT NOT NULL, week TEXT NOT NULL, meeting_date TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1, UNIQUE(client, week));
CREATE TABLE IF NOT EXISTS agenda_sections (
  agenda_id INTEGER NOT NULL, key TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', updated_by TEXT, updated_at TEXT,
  PRIMARY KEY(agenda_id, key));
CREATE TABLE IF NOT EXISTS agenda_items (
  agenda_id INTEGER NOT NULL, issue_key TEXT NOT NULL, added_by TEXT, added_at TEXT NOT NULL, note TEXT DEFAULT '',
  PRIMARY KEY(agenda_id, issue_key));
CREATE TABLE IF NOT EXISTS plan_snapshots (
  client TEXT NOT NULL, campaign TEXT NOT NULL, captured_at TEXT NOT NULL, run_id TEXT NOT NULL, gross_budget REAL, net_budget REAL,
  launch_date TEXT, end_date TEXT, source TEXT NOT NULL, PRIMARY KEY(client, campaign, captured_at));
CREATE TABLE IF NOT EXISTS landing_checks (
  url TEXT PRIMARY KEY, host TEXT, status TEXT NOT NULL, reason TEXT, final_url TEXT, title TEXT, http_status INTEGER, hops INTEGER,
  content_type TEXT, checked_at TEXT NOT NULL, run_id TEXT);
CREATE TABLE IF NOT EXISTS source_refresh (
  run_id TEXT NOT NULL, client TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL, last_load TEXT, last_date TEXT,
  status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '{}', PRIMARY KEY(run_id, client, source));
"""


# Columns added after the first schema: applied with ALTER TABLE when missing (SQLite has no IF NOT EXISTS for columns).
MIGRATIONS = [
    ("issues", "violet_verdict", "TEXT"),      # agrees | disagrees | unanswered | NULL (not asked)
    ("issues", "violet_text", "TEXT"),
    ("issues", "violet_at", "TEXT"),
    ("issues", "violet_run_id", "TEXT"),
    ("issue_events", "edited_at", "TEXT"),      # a note changed after it was written (Yaniv, 2026-12-07: notes are editable)
    ("issue_events", "edited_by", "TEXT"),
    ("issues", "verified_by", "TEXT"),       # 'hub' when the hub closed it itself (Yaniv, 2026-12-21), else the person's name
    ("issues", "verified_note", "TEXT"),     # the hub's plain-English closing line, shown in lists without reading the history
    ("issues", "hub_status_at", "TEXT"),     # when the hub last changed the status itself (close or reopen); the live page and
                                             # pull_hub_edits let a hub change win over any page edit made before it
]


def _when(ts: str | None) -> str:
    try:
        return datetime.fromisoformat(ts).strftime("%b %-d")
    except (TypeError, ValueError):
        return "earlier"


def _hub_close_note(c, key: str, cur, ts: str) -> str:
    """Why the hub closed an issue, in the words Yaniv asked for (2026-12-21): what the person had marked and written,
    then that the hub looked again and no longer finds it."""
    last_status = c.execute("SELECT actor, ts, to_value FROM issue_events WHERE issue_key=? AND kind='status' AND actor<>'hub' ORDER BY id DESC LIMIT 1", (key,)).fetchone()
    last_note = c.execute("SELECT actor, ts, note FROM issue_events WHERE issue_key=? AND note IS NOT NULL AND note<>'' AND kind IN ('note','status') AND actor<>'hub' ORDER BY id DESC LIMIT 1", (key,)).fetchone()
    name = lambda a: "Someone on the hub" if a in ("live hub", "someone", "") else a   # edits copied from the shared page carry no name
    if last_status:
        who = f"{name(last_status['actor'])} marked this {last_status['to_value']} on {_when(last_status['ts'])}"
    elif cur["status"] != "Open":
        who = f"This was {cur['status']}"
    else:
        who = "Nobody had looked at this yet"
    if last_note:
        note = str(last_note["note"]).strip()
        who += f' and wrote: "{note[:160]}{"…" if len(note) > 160 else ""}"'
    return (f"Closed by the hub. {who}. The hub checked again on {_when(ts)} with complete data and no longer finds it, "
            "so it marked it Verified. Nothing more to do; if it comes back, it reopens on its own.")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Store:
    def __init__(self, path: Path | str | None = None, mode: str = "live"):
        if path is None:
            d = DATA / "hub2"
            d.mkdir(parents=True, exist_ok=True)
            path = d / f"{mode}.sqlite"
        self.path = str(path)
        self._lock = threading.Lock()
        c = self._conn()
        try:
            c.executescript(SCHEMA)   # executescript commits on its own; keep it outside tx()
            for table, col, typ in MIGRATIONS:
                if col not in {r[1] for r in c.execute(f"PRAGMA table_info({table})").fetchall()}:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            c.commit()
        finally:
            c.close()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None, check_same_thread=False)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=10000")
        return c

    @contextmanager
    def tx(self):
        with self._lock:
            c = self._conn()
            try:
                c.execute("BEGIN IMMEDIATE")
                yield c
                c.execute("COMMIT")
            except Exception:
                c.execute("ROLLBACK")
                raise
            finally:
                c.close()

    @contextmanager
    def read(self):
        c = self._conn()
        try:
            yield c
        finally:
            c.close()

    # ---------------------------------------------------------------- runs
    def start_run(self, run_id: str, client: str, mode: str, as_of: str, attempt: int = 1) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO runs(run_id, client, mode, started_at, status, as_of, attempt) VALUES (?,?,?,?,?,?,?)",
                      (run_id, client, mode, now_iso(), "running", as_of, attempt))

    def finish_run(self, run_id: str, status: str, coverage: dict, counts: dict, error: str | None = None) -> None:
        with self.tx() as c:
            c.execute("UPDATE runs SET finished_at=?, status=?, coverage=?, counts=?, error=? WHERE run_id=?",
                      (now_iso(), status, json.dumps(coverage), json.dumps(counts), error, run_id))

    def runs(self, client: str | None = None, limit: int = 20, clients: list[str] | None = None) -> list[dict]:
        with self.read() as c:
            where, args = [], []
            if client:
                where.append("client=?"); args.append(client)
            if clients is not None:
                if not clients:
                    return []
                where.append("client IN (%s)" % ",".join("?" * len(clients))); args += clients
            q = "SELECT * FROM runs" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY started_at DESC LIMIT ?"
            rows = c.execute(q, (*args, limit)).fetchall()
        return [_run(r) for r in rows]

    def last_runs(self, client: str) -> dict:
        """last success and last attempt, for the status strip."""
        with self.read() as c:
            ok = c.execute("SELECT * FROM runs WHERE client=? AND status='success' ORDER BY started_at DESC LIMIT 1", (client,)).fetchone()
            last = c.execute("SELECT * FROM runs WHERE client=? ORDER BY started_at DESC LIMIT 1", (client,)).fetchone()
        return {"last_success": _run(ok) if ok else None, "last_attempt": _run(last) if last else None}

    # ------------------------------------------------------------ reconcile
    def reconcile(self, run_id: str, client: str, findings: list, coverage: dict, actor: str = "rule") -> dict:
        """Idempotent upsert of a run's findings. Human fields (status, owner, notes) are never touched
        including Verified: since 2026-12-08 (Yaniv) a Verified issue that the rule still detects stays Verified and only gets a
        'still_detected' line in its history; a person's Verified never reopens on its own.
        Since 2026-12-21 (Yaniv) the hub closes issues itself: one the rules no longer detect in a complete run is set to
        Verified by 'hub' with a plain-English line saying what the person had marked and written. A hub-closed issue that the
        rule detects again reopens as Open and regressed (a person-closed one still stays Verified)."""
        ts = now_iso()
        counts = {"new": 0, "repeat": 0, "regressed": 0, "passing": 0, "unknown": 0, "pending": 0, "unchecked": 0, "hub_verified": 0, "hub_reopened": 0}
        seen: set[str] = set()
        with self.tx() as c:
            for f in findings:
                row = f.to_row()
                key = row["issue_key"]
                seen.add(key)
                c.execute("""INSERT INTO observations(run_id, issue_key, client, "check", state, severity, title, expected, observed,
                             evidence, source, refresh, rule_version, observed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                             ON CONFLICT(run_id, issue_key) DO NOTHING""",
                          (run_id, key, row["client"], row["check"], row["state"], row["severity"], row["title"], row["expected"],
                           row["observed"], json.dumps(row["evidence"], default=str), row["source"], json.dumps(row["refresh"], default=str),
                           row["rule_version"], ts))
                if row["state"] == "pending":
                    counts["pending"] += 1
                elif row["state"] == "unchecked":
                    counts["unchecked"] += 1
                already = c.execute("SELECT 1 FROM observations WHERE run_id=? AND issue_key=? AND observed_at<?", (run_id, key, ts)).fetchone()
                cur = c.execute("SELECT * FROM issues WHERE issue_key=?", (key,)).fetchone()
                if cur is not None and already is not None:
                    counts["repeat"] += 1
                    continue   # this run already processed this issue: replaying a run never re-applies a regression
                if cur is None:
                    c.execute("""INSERT INTO issues(issue_key, client, "check", platform, campaign, grain, window, title, expected, observed, evidence,
                                 source, refresh, rule_version, severity, explanation, machine_state, first_seen, last_seen, last_run_id, status,
                                 needs_team_input, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                              (key, row["client"], row["check"], row["platform"], row["campaign"], json.dumps(row["grain"], sort_keys=True),
                               row["window"], row["title"], row["expected"], row["observed"], json.dumps(row["evidence"], default=str),
                               row["source"], json.dumps(row["refresh"], default=str), row["rule_version"], row["severity"], row["explanation"],
                               row["state"], ts, ts, run_id, "Open", int(row["needs_team_input"]), ts))
                    c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, to_value, run_id) VALUES (?,?,?,?,?,?)",
                              (key, ts, actor, "detected", row["state"], run_id))
                    counts["new"] += 1
                else:
                    regressed = 0
                    status = cur["status"]
                    counts["repeat"] += 1
                    if row["state"] == "fail" and cur["status"] == "Verified" and (cur["verified_by"] or "") == "hub":
                        # The hub closed it and the rule found it again: back to Open, flagged regressed, so a person sees it.
                        regressed = 1
                        status = "Open"
                        c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note, run_id) VALUES (?,?,?,?,?,?,?,?)",
                                  (key, ts, "hub", "regressed", "Verified", "Open",
                                   f"The hub had closed this on {_when(cur['verified_at'])} because it was no longer detected. The rule detects it again, so it is back to Open.", run_id))
                        c.execute("UPDATE issues SET verified_by=NULL, verified_note=NULL, verified_at=NULL, hub_status_at=? WHERE issue_key=?", (ts, key))
                        counts["hub_reopened"] += 1
                        counts["regressed"] += 1
                    elif row["state"] == "fail" and cur["status"] == "Verified":
                        # Yaniv, 2026-12-08: a Verified issue stays Verified even when the rule still detects it; only a person
                        # reopens it. The history gets one line per Verified stretch so the fact is not lost.
                        last = c.execute("SELECT kind FROM issue_events WHERE issue_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
                        if not last or last["kind"] != "still_detected":
                            c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note, run_id) VALUES (?,?,?,?,?,?,?,?)",
                                      (key, ts, actor, "still_detected", "Verified", "Verified",
                                       "The rule still detects this after it was marked Verified. Kept Verified; reopen it by hand if that is wrong.", run_id))
                        counts["still_detected"] = counts.get("still_detected", 0) + 1
                    c.execute("""UPDATE issues SET title=?, expected=?, observed=?, evidence=?, source=?, refresh=?, rule_version=?, severity=?,
                                 explanation=?, machine_state=?, last_seen=?, last_run_id=?, status=?, regressed=CASE WHEN ?=1 THEN 1 ELSE regressed END,
                                 regressions=regressions+?, needs_team_input=?, updated_at=?, version=version+1 WHERE issue_key=?""",
                              (row["title"], row["expected"], row["observed"], json.dumps(row["evidence"], default=str), row["source"],
                               json.dumps(row["refresh"], default=str), row["rule_version"], row["severity"], row["explanation"], row["state"],
                               ts, run_id, status, regressed, regressed, int(row["needs_team_input"]), ts, key))
            # Issues of this client not reported this run: passing only when the check ran with full coverage.
            complete = {k for k, v in coverage.items() if v.get("complete")}
            for cur in c.execute("SELECT issue_key, \"check\", machine_state, status, verified_by FROM issues WHERE client=?", (client,)).fetchall():
                if cur["issue_key"] in seen:
                    continue
                new_state = "pass" if cur["check"].split("-")[0] in complete or cur["check"] in complete else "unknown"
                if cur["machine_state"] != new_state:
                    c.execute("UPDATE issues SET machine_state=?, updated_at=?, version=version+1 WHERE issue_key=?", (new_state, ts, cur["issue_key"]))
                    c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, run_id) VALUES (?,?,?,?,?,?,?)",
                              (cur["issue_key"], ts, actor, "evaluation", cur["machine_state"], new_state, run_id))
                counts["passing" if new_state == "pass" else "unknown"] += 1
                if new_state == "pass" and cur["status"] != "Verified":
                    # No longer detected with full coverage: the hub closes it and says why (Yaniv, 2026-12-21).
                    if c.execute("SELECT 1 FROM issue_events WHERE issue_key=? AND run_id=? AND actor='hub'", (cur["issue_key"], run_id)).fetchone():
                        continue   # replaying a run never closes an issue a second time
                    note = _hub_close_note(c, cur["issue_key"], cur, ts)
                    c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note, run_id) VALUES (?,?,?,?,?,?,?,?)",
                              (cur["issue_key"], ts, "hub", "status", cur["status"], "Verified", note, run_id))
                    c.execute("""UPDATE issues SET status='Verified', verified_by='hub', verified_note=?, verified_at=?, hub_status_at=?, regressed=0, updated_at=?,
                                 version=version+1 WHERE issue_key=?""", (note, ts, ts, ts, cur["issue_key"]))
                    counts["hub_verified"] += 1
        return counts

    # --------------------------------------------------------------- issues
    def issues(self, clients: list[str], filters: dict | None = None) -> list[dict]:
        f = filters or {}
        q = "SELECT * FROM issues WHERE client IN (%s)" % ",".join("?" * len(clients))
        args: list = list(clients)
        if not clients:
            return []
        for col in ("client", "platform", "campaign", "status", "owner"):
            if f.get(col):
                q += f" AND {col}=?"; args.append(f[col])
        if f.get("check"):
            q += " AND \"check\" LIKE ?"; args.append(f["check"] + "%")
        if f.get("violet"):
            if f["violet"] == "not_asked":
                q += " AND violet_verdict IS NULL"
            else:
                q += " AND violet_verdict=?"; args.append(f["violet"])
        if f.get("state"):
            q += " AND machine_state=?"; args.append(f["state"])
        if f.get("severity"):
            q += " AND severity=?"; args.append(f["severity"])
        if f.get("needs_team_input"):
            q += " AND needs_team_input=1"
        if f.get("regressed"):
            q += " AND regressed=1"
        if f.get("open_only"):
            q += " AND status<>'Verified'"
        if f.get("verified_by") == "hub":
            q += " AND verified_by='hub'"
        elif f.get("verified_by") == "person":
            q += " AND status='Verified' AND (verified_by IS NULL OR verified_by<>'hub')"
        if f.get("q"):
            q += " AND (title LIKE ? OR observed LIKE ? OR campaign LIKE ? OR grain LIKE ?)"; args += [f"%{f['q']}%"] * 4
        # Grouped by severity so the list reads in blocks (Yaniv, 2026-12-08: all the internal together); inside a block
        # Verified goes last, then still failing before pending / not re-evaluated before no longer detected (fixed
        # issues are not a priority); oldest first. Mirrored in scripts/share_hub2.py snapIssues.
        q += (" ORDER BY CASE severity WHEN 'client_visible' THEN 0 WHEN 'internal' THEN 1 WHEN 'warning' THEN 2 ELSE 3 END,"
              " CASE WHEN status='Verified' THEN 1 ELSE 0 END,"
              " CASE machine_state WHEN 'fail' THEN 0 WHEN 'pass' THEN 2 ELSE 1 END, first_seen")
        with self.read() as c:
            rows = c.execute(q, args).fetchall()
        return [_issue(r) for r in rows]

    def issue(self, key: str) -> dict | None:
        with self.read() as c:
            r = c.execute("SELECT * FROM issues WHERE issue_key=?", (key,)).fetchone()
            if not r:
                return None
            d = _issue(r)
            d["events"] = [dict(e) for e in c.execute("SELECT * FROM issue_events WHERE issue_key=? ORDER BY ts, id", (key,)).fetchall()]
            d["observations"] = [_obs(o) for o in c.execute("SELECT * FROM observations WHERE issue_key=? ORDER BY observed_at DESC LIMIT 10", (key,)).fetchall()]
        return d

    # --------------------------------------------------------------- Violet's second opinion
    def violet_candidates(self, clients: list[str], severities: list[str], retry_unanswered_hours: int, limit: int) -> list[dict]:
        """Failing, not Verified, in the wanted severities, and either never asked, unanswered long enough ago,
        or regressed after the last answer. Client-visible first, then oldest first."""
        if not clients:
            return []
        order = {s: i for i, s in enumerate(["client_visible", "internal", "warning", "info"])}
        with self.read() as c:
            rows = c.execute("SELECT * FROM issues WHERE client IN (%s) AND machine_state='fail' AND status!='Verified' AND severity IN (%s)"
                             % (",".join("?" * len(clients)), ",".join("?" * len(severities))), [*clients, *severities]).fetchall()
            out = []
            cutoff = (datetime.now(timezone.utc) - __import__("datetime").timedelta(hours=retry_unanswered_hours)).isoformat(timespec="seconds")
            for r in rows:
                d = _issue(r)
                if d["violet_verdict"] is None:
                    out.append(d); continue
                if d["violet_verdict"] == "unanswered" and (d["violet_at"] or "") < cutoff:
                    out.append(d); continue
                if d["regressed"]:   # asked again only if the regression came after her last answer (event ids are monotonic)
                    last_reg = c.execute("SELECT MAX(id) FROM issue_events WHERE issue_key=? AND kind='regressed'", (d["issue_key"],)).fetchone()[0]
                    last_ans = c.execute("SELECT MAX(id) FROM issue_events WHERE issue_key=? AND kind='violet'", (d["issue_key"],)).fetchone()[0]
                    if last_reg and (last_ans is None or last_reg > last_ans):
                        out.append(d)
        out.sort(key=lambda d: (order.get(d["severity"], 9), d["first_seen"]))
        return out[:max(0, int(limit))]

    def set_violet(self, key: str, verdict: str, text: str, run_id: str | None = None, actor: str = "violet") -> None:
        ts = now_iso()
        with self.tx() as c:
            cur = c.execute("SELECT violet_verdict FROM issues WHERE issue_key=?", (key,)).fetchone()
            if cur is None:
                raise ValueError("no such issue")
            c.execute("UPDATE issues SET violet_verdict=?, violet_text=?, violet_at=?, violet_run_id=?, updated_at=?, version=version+1 WHERE issue_key=?",
                      (verdict, text, ts, run_id, ts, key))
            c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note, run_id) VALUES (?,?,?,?,?,?,?,?)",
                      (key, ts, actor, "violet", cur["violet_verdict"], verdict, (text or "")[:600], run_id))

    def update_issue(self, key: str, actor: str, status: str | None = None, owner: str | None = None, note: str | None = None,
                     expected_version: int | None = None) -> dict:
        ts = now_iso()
        with self.tx() as c:
            cur = c.execute("SELECT * FROM issues WHERE issue_key=?", (key,)).fetchone()
            if cur is None:
                raise KeyError(key)
            if expected_version is not None and cur["version"] != expected_version:
                raise ValueError("stale")
            if status is not None and (status != cur["status"] or (status == "Verified" and (cur["verified_by"] or "") == "hub")):
                if status not in WORKFLOW:
                    raise ValueError("bad status")
                if status == cur["status"] and not note:
                    note = "Confirmed by a person; it no longer reopens on its own."   # a hub close taken over
                c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value, note) VALUES (?,?,?,?,?,?,?)",
                          (key, ts, actor, "status", cur["status"], status, note))
                c.execute("""UPDATE issues SET status=?, verified_at=CASE WHEN ?='Verified' THEN ? ELSE NULL END, verified_by=CASE WHEN ?='Verified' THEN ? ELSE NULL END,
                             verified_note=NULL, regressed=CASE WHEN ?='Verified' THEN 0 ELSE regressed END, updated_at=?, version=version+1 WHERE issue_key=?""",
                          (status, status, ts, status, actor, status, ts, key))
                note = None
            if owner is not None and owner != (cur["owner"] or ""):
                c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, from_value, to_value) VALUES (?,?,?,?,?,?)",
                          (key, ts, actor, "owner", cur["owner"], owner))
                c.execute("UPDATE issues SET owner=?, updated_at=?, version=version+1 WHERE issue_key=?", (owner or None, ts, key))
            if note:
                c.execute("INSERT INTO issue_events(issue_key, ts, actor, kind, note) VALUES (?,?,?,?,?)", (key, ts, actor, "note", note))
                c.execute("UPDATE issues SET updated_at=?, version=version+1 WHERE issue_key=?", (ts, key))
        return self.issue(key)

    def update_note(self, key: str, event_id: int, actor: str, note: str) -> dict:
        """Change the text of one note (a note event, or a status change that carried one). Who and when are recorded."""
        ts = now_iso()
        with self.tx() as c:
            e = c.execute("SELECT * FROM issue_events WHERE id=? AND issue_key=?", (event_id, key)).fetchone()
            if e is None or e["kind"] not in ("note", "status") or not e["note"]:
                raise KeyError("note")
            c.execute("UPDATE issue_events SET note=?, edited_at=?, edited_by=? WHERE id=?", (note.strip(), ts, actor, event_id))
            c.execute("UPDATE issues SET updated_at=?, version=version+1 WHERE issue_key=?", (ts, key))
        return self.issue(key)

    # -------------------------------------------------------------- agendas
    def agenda(self, client: str, week: str, meeting_date: str, create: bool = True) -> dict | None:
        with self.tx() as c:
            a = c.execute("SELECT * FROM agendas WHERE client=? AND week=?", (client, week)).fetchone()
            if a is None:
                if not create:
                    return None
                ts = now_iso()
                c.execute("INSERT INTO agendas(client, week, meeting_date, created_at, updated_at) VALUES (?,?,?,?,?)", (client, week, meeting_date, ts, ts))
                a = c.execute("SELECT * FROM agendas WHERE client=? AND week=?", (client, week)).fetchone()
            secs = {s["key"]: dict(s) for s in c.execute("SELECT * FROM agenda_sections WHERE agenda_id=?", (a["id"],)).fetchall()}
            items = [dict(i) for i in c.execute("SELECT * FROM agenda_items WHERE agenda_id=? ORDER BY added_at", (a["id"],)).fetchall()]
        return {"id": a["id"], "client": client, "week": week, "meeting_date": a["meeting_date"], "version": a["version"],
                "updated_at": a["updated_at"], "sections": secs, "items": items}

    def set_section(self, agenda_id: int, key: str, text: str, actor: str) -> None:
        ts = now_iso()
        with self.tx() as c:
            c.execute("INSERT INTO agenda_sections(agenda_id, key, text, updated_by, updated_at) VALUES (?,?,?,?,?) "
                      "ON CONFLICT(agenda_id, key) DO UPDATE SET text=excluded.text, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                      (agenda_id, key, text, actor, ts))
            c.execute("UPDATE agendas SET updated_at=?, version=version+1 WHERE id=?", (ts, agenda_id))

    def add_item(self, agenda_id: int, issue_key: str, actor: str, note: str = "") -> None:
        ts = now_iso()
        with self.tx() as c:
            c.execute("INSERT OR IGNORE INTO agenda_items(agenda_id, issue_key, added_by, added_at, note) VALUES (?,?,?,?,?)",
                      (agenda_id, issue_key, actor, ts, note))
            c.execute("UPDATE agendas SET updated_at=?, version=version+1 WHERE id=?", (ts, agenda_id))

    def remove_item(self, agenda_id: int, issue_key: str) -> None:
        with self.tx() as c:
            c.execute("DELETE FROM agenda_items WHERE agenda_id=? AND issue_key=?", (agenda_id, issue_key))
            c.execute("UPDATE agendas SET updated_at=?, version=version+1 WHERE id=?", (now_iso(), agenda_id))

    def agenda_weeks(self, client: str) -> list[dict]:
        with self.read() as c:
            return [dict(r) for r in c.execute("SELECT week, meeting_date, updated_at FROM agendas WHERE client=? ORDER BY week DESC", (client,)).fetchall()]

    # ------------------------------------------------------- plan snapshots
    def capture_plan(self, run_id: str, client: str, campaign: str, gross: float | None, net: float | None,
                     launch: str | None, end: str | None, source: str) -> dict:
        """Keep the first capture of a campaign's plan; later captures are added only when the plan changed."""
        with self.tx() as c:
            rows = c.execute("SELECT * FROM plan_snapshots WHERE client=? AND campaign=? ORDER BY captured_at", (client, campaign)).fetchall()
            latest = dict(rows[-1]) if rows else None
            first_row = dict(rows[0]) if rows else None
            changed = latest is None or (latest["gross_budget"], latest["net_budget"], latest["launch_date"], latest["end_date"]) != (gross, net, launch, end)
            differs_from_original = first_row is not None and (first_row["gross_budget"], first_row["net_budget"], first_row["launch_date"], first_row["end_date"]) != (gross, net, launch, end)
            if changed:
                c.execute("INSERT OR IGNORE INTO plan_snapshots(client, campaign, captured_at, run_id, gross_budget, net_budget, launch_date, end_date, source) VALUES (?,?,?,?,?,?,?,?,?)",
                          (client, campaign, now_iso(), run_id, gross, net, launch, end, source))
            first = dict(rows[0]) if rows else {"gross_budget": gross, "net_budget": net, "launch_date": launch, "end_date": end, "captured_at": now_iso()}
        return {"original": first, "changed_since_capture": differs_from_original}

    def plan_history(self, client: str, campaign: str) -> list[dict]:
        with self.read() as c:
            return [dict(r) for r in c.execute("SELECT * FROM plan_snapshots WHERE client=? AND campaign=? ORDER BY captured_at", (client, campaign)).fetchall()]

    # ------------------------------------------------------- source refresh
    def record_refresh(self, run_id: str, client: str, rows: list[dict]) -> None:
        with self.tx() as c:
            for r in rows:
                c.execute("INSERT OR REPLACE INTO source_refresh(run_id, client, source, kind, last_load, last_date, status, detail) VALUES (?,?,?,?,?,?,?,?)",
                          (run_id, client, r["source"], r["kind"], r.get("last_load"), r.get("last_date"), r["status"], json.dumps(r.get("detail") or {}, default=str)))

    # ------------------------------------------------------- landing-page results (cache by exact URL)
    def landing_get(self, urls: list[str]) -> dict:
        if not urls:
            return {}
        out = {}
        with self.read() as c:
            for i in range(0, len(urls), 400):
                chunk = urls[i:i + 400]
                for r in c.execute("SELECT * FROM landing_checks WHERE url IN (%s)" % ",".join("?" * len(chunk)), chunk).fetchall():
                    out[r["url"]] = dict(r)
        return out

    def landing_put(self, r: dict) -> None:
        with self.tx() as c:
            c.execute("""INSERT OR REPLACE INTO landing_checks(url, host, status, reason, final_url, title, http_status, hops, content_type, checked_at, run_id)
                         VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                      (r["url"], r.get("host"), r["status"], r.get("reason"), r.get("final_url"), r.get("title"), r.get("http_status"), r.get("hops"),
                       r.get("content_type"), r["checked_at"], r.get("run_id")))

    def landing_latest(self) -> str | None:
        with self.read() as c:
            r = c.execute("SELECT max(checked_at) AS m FROM landing_checks").fetchone()
        return r["m"] if r else None

    def refresh_for(self, run_id: str, client: str) -> list[dict]:
        with self.read() as c:
            return [{**dict(r), "detail": json.loads(r["detail"])} for r in c.execute("SELECT * FROM source_refresh WHERE run_id=? AND client=? ORDER BY kind, source", (run_id, client)).fetchall()]


def _run(r) -> dict:
    d = dict(r)
    d["coverage"] = json.loads(d.get("coverage") or "{}")
    d["counts"] = json.loads(d.get("counts") or "{}")
    return d


def _issue(r) -> dict:
    d = dict(r)
    for k in ("grain", "evidence", "refresh"):
        d[k] = json.loads(d.get(k) or "{}")
    d["needs_team_input"] = bool(d["needs_team_input"])
    d["regressed"] = bool(d["regressed"])
    return d


def _obs(r) -> dict:
    d = dict(r)
    d["evidence"] = json.loads(d.get("evidence") or "{}")
    d["refresh"] = json.loads(d.get("refresh") or "{}")
    return d
