"""The client's internal status sheet (a project tracker tab such as "Performance Marketing" in the INTERNAL UCM
Status Sheet) as a source for the weekly agenda drafts.

Yaniv, 2026-12-08: his Dec 7 UChicago bullets about Doximity, Medscape, the SEM auto-pause and the dashboard glossary
came from that sheet, not from the traffic sheet. The hub reads a pulled copy (data/live/status_sheets/<name>.raw.json,
the tab's values as the Sheets API returns them, with the client, title, tab and pull time around them), keeps the
sheet's own row numbers and column letters so every bullet can cite "Performance Marketing G26", and matches each
campaign row to the traffic-sheet campaigns by name so the two can be put side by side. Nothing is written back.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .ingest import parse_date

HEADER_KEYS = {
    "program area": "program_area", "project #": "project_no", "project name": "project", "deliverables/items": "deliverable",
    "deliverables": "deliverable", "project status": "status", "status": "status", "next steps": "next_steps",
    "upcoming milestones": "milestones", "milestones": "milestones", "am lead": "am", "pm lead": "pm", "sme": "sme",
}
CAMPAIGN_AREAS = ("campaign",)                    # program areas that hold campaigns (e.g. "Media Campaigns")
REPORTING_AREAS = ("reporting",)                 # program areas that hold dashboard and report work (DS&A)
LIVE_STATUSES = ("in-market", "in market", "in progress", "forecasted", "w/ ucm", "at risk")   # On Hold and Pending Info are not campaign news
NOT_CAMPAIGNS = {"reco", "recos", "memo", "budget", "pov", "playbook", "slide", "slider", "slides", "request", "investment"}   # deliverables about a campaign, not the campaign
DONE_STATUSES = ("completed", "done", "cancelled", "canceled")
STOP = {"media", "plan", "campaign", "campaigns", "strategy", "service", "lines", "line", "paid", "buying", "optimization",
        "reco", "recos", "support", "memo", "ancillary", "analytics", "reporting", "the", "and", "with", "for"}
GENERIC = {"cancer", "brand", "health", "ortho", "heart", "care", "primary", "chicago", "digestive", "women", "womens"}   # one of these alone names no campaign
_MD = re.compile(r"\b(1[0-2]|0?[1-9])/(3[01]|[12]?[0-9])\b")


def _col(n: int) -> str:
    s = ""
    n += 1
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def parse(raw: dict) -> dict:
    """Rows with the sheet's own row numbers; program area, project number and project name are carried down."""
    values = raw.get("values") or []
    hdr_i, hdr = None, {}
    for i, row in enumerate(values):
        cells = {j: str(c).strip().lower() for j, c in enumerate(row) if str(c).strip()}
        if any(v in HEADER_KEYS for v in cells.values()) and sum(v in HEADER_KEYS for v in cells.values()) >= 3:
            hdr_i = i
            hdr = {j: HEADER_KEYS[v] for j, v in cells.items() if v in HEADER_KEYS}
            break
    rows = []
    if hdr_i is None:
        return {**{k: raw.get(k) for k in ("client", "title", "tab", "spreadsheet_id", "pulled_at")}, "rows": rows, "error": "no header row"}
    carry = {"program_area": "", "project_no": "", "project": ""}
    for i in range(hdr_i + 1, len(values)):
        row = values[i]
        rec = {k: "" for k in HEADER_KEYS.values()}
        cells = {}
        for j, key in hdr.items():
            v = str(row[j]).strip() if j < len(row) and row[j] is not None else ""
            rec[key] = v
            cells[key] = f"{_col(j)}{i + 1}"
        if not any(rec.values()):
            continue
        for k in carry:
            if rec.get(k):
                carry[k] = rec[k]
            else:
                rec[k] = carry[k]
        rec["program_area"] = " ".join(rec["program_area"].split())
        rec["row"] = i + 1
        rec["cells"] = cells
        rows.append(rec)
    return {**{k: raw.get(k) for k in ("client", "title", "tab", "spreadsheet_id", "pulled_at")}, "rows": rows}


def _is(status: str, names: tuple) -> bool:
    s = (status or "").strip().lower()
    return any(n in s for n in names)


def campaign_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if any(a in r["program_area"].lower() for a in CAMPAIGN_AREAS) and r.get("deliverable")
            and _is(r.get("status"), LIVE_STATUSES) and not _is(r.get("status"), DONE_STATUSES)
            and not (set(re.findall(r"[a-z]+", r["deliverable"].lower())) & NOT_CAMPAIGNS)]


def reporting_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if any(a in r["program_area"].lower() for a in REPORTING_AREAS) and r.get("deliverable")
            and _is(r.get("status"), ("in progress", "w/ ucm", "in-market")) and (r.get("next_steps") or r.get("milestones"))]


def tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z]{4,}", (text or "").lower()) if w not in STOP}


def is_sem(r: dict) -> bool:
    return bool(re.match(r"^\s*(sem|paid search|search)\b", (r.get("deliverable") or "").lower()))


def match_campaigns(r: dict, ads: list[dict]) -> list[str]:
    """Traffic-sheet campaigns the row is about: every distinctive word of the campaign name appears in the row's
    deliverable or project name, or the two share at least two words. One shared generic word (Joint, Cancer, Health)
    is not a match."""
    want = tokens(r.get("deliverable", "")) | tokens(r.get("project", ""))
    if not want:
        return []
    out = []
    for camp in sorted({a.get("campaign_name") or "" for a in ads if a.get("campaign_name")}):
        ct = tokens(camp)
        if not ct:
            continue
        if len(ct & want) >= 2 or (ct <= want and not (len(ct) == 1 and next(iter(ct)) in GENERIC)):
            out.append(camp)
    return out


def dates_in(text: str, today: date) -> list[date]:
    out = []
    for m in _MD.finditer(text or ""):
        mo, d = int(m.group(1)), int(m.group(2))
        y = today.year
        if mo < today.month - 2:          # a month well behind us means next year (the sheet never writes the year)
            y += 1
        try:
            out.append(date(y, mo, d))
        except ValueError:
            pass
    return out


def flat(text: str, limit: int = 170) -> str:
    t = "; ".join(x.strip(" -•:.") for x in (text or "").splitlines() if x.strip(" -•:."))
    return t if len(t) <= limit else t[:limit - 1].rsplit(" ", 1)[0] + "…"


def sem_summary(ads: list[dict]) -> str:
    rows = [a for a in ads if (a.get("channel_family") or a.get("channel") or "").upper() in ("SEM", "SEARCH", "PAID SEARCH")]
    if not rows:
        return "SEM isn't on the traffic-sheet ad rows (it is tracked by campaign ID), so the hub can't check it row by row"
    live = {a.get("campaign_name") for a in rows if (a.get("expected_state") or "") == "SHOULD_BE_LIVE"}
    return f"the traffic sheet has {len(rows)} SEM row{'s' if len(rows) != 1 else ''} across {len({a.get('campaign_name') for a in rows})} campaigns, {len(live)} campaign{'s' if len(live) != 1 else ''} live"


def traffic_summary(camps: list[str], ads: list[dict]) -> str:
    """'the traffic sheet has Interim Brand: Programmatic Display from 12/7 (63 ads)' or 'not on the traffic sheet yet'."""
    if not camps:
        return "not on the traffic sheet yet"
    bits = []
    for camp in camps[:3]:
        rows = [a for a in ads if a.get("campaign_name") == camp]
        by_ch: dict[str, list[dict]] = {}
        for a in rows:
            by_ch.setdefault(a.get("channel") or "unknown channel", []).append(a)
        parts = []
        for ch, rs in sorted(by_ch.items()):
            d = min((parse_date(a.get("launch_date")) for a in rs if parse_date(a.get("launch_date"))), default=None)
            live = sum(1 for a in rs if (a.get("expected_state") or "") == "SHOULD_BE_LIVE")
            parts.append(f"{ch} from {d.month}/{d.day} ({len(rs)} ad{'s' if len(rs) != 1 else ''}{', ' + str(live) + ' live' if live else ''})" if d else f"{ch} ({len(rs)} ads, no date)")
        bits.append(f"{camp}: {', '.join(parts)}")
    return "the traffic sheet has " + "; ".join(bits)


def cite(sheet: dict, r: dict, *cols: str) -> str:
    cells = [r["cells"][c] for c in cols if r.get("cells", {}).get(c)]
    return f"{sheet.get('title') or 'status sheet'}, {sheet.get('tab')} {':'.join(cells[:2]) if cells else 'row ' + str(r['row'])}"


def draft(sheet: dict, ads: list[dict], week: date, today: date | None = None) -> dict:
    """Agenda material from the status sheet. Each entry: {'name', 'camps', 'said', 'traffic', 'ask', 'sources'} so the
    agenda can either append 'said' to a bullet it already wrote for the same campaign, or write a bullet of its own."""
    today = today or week
    end10 = week + timedelta(days=10)
    out = {"launching": [], "ending": [], "flags": []}
    for r in campaign_rows(sheet.get("rows") or []):
        sem = is_sem(r)
        camps = [] if sem else match_campaigns(r, ads)
        ns, ms = flat(r.get("next_steps", "")), flat(r.get("milestones", ""), 120)
        said = f"the status sheet says {r.get('status')}" + (f": {ns}" if ns else "") + (f" (milestone: {ms})" if ms else "")
        traffic = sem_summary(ads) if sem else traffic_summary(camps, ads)
        blob = f"{r.get('next_steps', '')} {r.get('milestones', '')}".lower()
        ds = dates_in(r.get("next_steps", "") + " " + r.get("milestones", ""), today)
        entry = {"name": r["deliverable"].strip(), "camps": camps, "said": said, "traffic": traffic, "ask": "",
                 "sources": cite(sheet, r, "status", "next_steps")}
        if any(w in blob for w in ("pause", "ends", "end ", "wrap")) and ds:
            d = min(ds)
            entry["ask"] = "Is that still the plan?" + ("" if week <= d <= end10 else f" ({d.month}/{d.day} is outside the 10-day window.)")
            out["ending"].append(entry)
        else:
            if not camps and not sem:
                entry["ask"] = "Is it on a traffic sheet we should load, or not trafficked yet?"
            out["launching"].append(entry)
    for r in reporting_rows(sheet.get("rows") or [])[:5]:
        ns, ms = flat(r.get("next_steps", "")), flat(r.get("milestones", ""), 120)
        out["flags"].append({"name": r["deliverable"].strip(), "camps": [], "said": f"{r.get('status')}: {ns}" + (f"; {ms}" if ms else ""),
                             "traffic": "", "ask": "", "sources": cite(sheet, r, "next_steps", "milestones")})
    return out


def bullet(e: dict) -> str:
    """A standalone bullet from a draft entry."""
    body = e["said"] + (f"; {e['traffic']}" if e.get("traffic") else "")
    return f"{e['name']}: {body}." + (f" {e['ask']}" if e.get("ask") else "") + f" (Sources: {e['sources']}.)"
