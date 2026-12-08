"""Weekly agenda per client and week (America/New_York), in the shape of the DS&A and Media Sync doc.

Yaniv fills in the media syncs himself (decided 2026-12-08), so the hub drafts them the way he writes them: the
doc's four headings and their prompts, one bullet per campaign or flag in plain English that says what the sheet
shows, what the data shows, and the question for the team, ending with "(Sources: ...)". The working example is
the UChicago agenda of December 7, 2026. People edit any section; QA flags are brought in by reference so their
status, notes and evidence stay linked.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config
from .ingest import parse_date

NY = ZoneInfo(config.hub2().get("timezone") or "America/New_York")

SHORT = {"UChicago Medicine": "UChicago", "Cottage Health": "Cottage", "Adventist Health": "Adventist", "UCSF Health": "UCSF", "AdventHealth": "AdventHealth"}

# The doc's structure: group heading -> prompt lines. Keys are stable (saved sections and the live hub use them).
GROUPS = [
    ("context", "Client and market context (AMs)", ["market"]),
    ("media", "Campaign activity and optimization (Media)", ["launching", "rotations", "ending", "optimization"]),
    ("dsa", "Traffic Sheet and dashboard QA (DS&A)", ["traffic_sheet", "flags"]),
    ("shared", "Shared discussion and follow-ups", ["trends", "input", "decisions"]),
]
SECTIONS = [
    # key, prompt line (as in the doc), owner (blank: the hub does not assign), guidance (the doc's footnote)
    ("market", "Account or market updates", "", "Competitor activity, traditional media launches or wrap-ups, site changes, or client updates."),
    ("launching", "Campaigns launching in the next 30 days", "", "Drafted from the Traffic Sheet, with a question where the sheet and the plan disagree. Add anything not on the sheet yet."),
    ("rotations", "Creative rotations in the next 30 days", "", "Drafted from new creatives inside running campaigns. Planned rotation dates are not on the sheet."),
    ("ending", "Campaigns ending in the next 10 days", "", "Drafted from end dates on the sheet."),
    ("optimization", "Performance and optimization", "", "Note what changed, what's working, and what's being adjusted."),
    ("traffic_sheet", "Confirm the Traffic Sheet is up to date", "", "Drafted from the hub's sheet checks: rows the data contradicts, confirmations to make, loader problems."),
    ("flags", "Data or dashboard flags", "", "Link issues that need discussion or a decision this week. Include dashboard and UI discrepancies here while the team agrees on how to route them."),
    ("trends", "Bigger trends or insights", "", "What should the team keep an eye on?"),
    ("input", "Team input needed", "", "Note what needs confirmation or a decision, and from whom."),
    ("decisions", "Decision or next step", "", "Record what the team agreed to, who's following up, and by when."),
]
GROUP_OF = {k: g for g, _, keys in GROUPS for k in keys}
HEADS = {k: h for k, h, _, _ in SECTIONS}

SHEET_CHECKS = ("NK-NO-DELIVERY", "DL-DC-MISSING", "DL-BS-BLANK", "DL-AFTER-END", "DL-WHILE-PAUSED", "DL-STOPPED", "NK-NO-MAPPING", "NK-CROSS-CLIENT", "NM-")
CAP = 8


def week_of(d: date | None = None) -> date:
    """Monday of the meeting week in America/New_York."""
    if d is None:
        d = datetime.now(NY).date()
    return d - timedelta(days=d.weekday())


def md(d) -> str:
    """12/7 style dates, the way the docs write them."""
    d = parse_date(d) if not isinstance(d, date) else d
    return f"{d.month}/{d.day}" if d else "an unknown date"


def mdy(d) -> str:
    d = parse_date(d) if not isinstance(d, date) else d
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def _n(x) -> str:
    try:
        return f"{int(round(float(x))):,}"
    except (TypeError, ValueError):
        return str(x or "")


def _place(rows: list[dict]) -> str:
    """'2026 UCM - Campaign Tracker & Internal Traffic, Transplant tab, row 12' from sheet rows (sheet/tab/row or row_num)."""
    seen, out = set(), []
    for r in rows:
        sheet, tab = r.get("sheet") or "", r.get("tab") or ""
        row = r.get("row") or r.get("row_num")
        key = (sheet, tab)
        if key in seen:
            continue
        seen.add(key)
        rows_here = sorted({str(x.get("row") or x.get("row_num")) for x in rows if (x.get("sheet") or "", x.get("tab") or "") == key and (x.get("row") or x.get("row_num"))})
        bit = sheet + (f", {tab} tab" if tab else "")
        if len(rows_here) == 1:
            bit += f", row {rows_here[0]}"
        elif 1 < len(rows_here) <= 4:
            bit += f", rows {', '.join(rows_here)}"
        out.append(bit)
    return "; ".join(out)


def sources(rows: list[dict], *extra: str) -> str:
    bits = [b for b in [_place(rows), *extra] if b]
    return f" (Sources: {'; '.join(bits)}.)" if bits else ""


# ------------------------------------------------------------------ the sentence for a flag, in the doc's voice
def agenda_line(i: dict) -> str:
    """One bullet for an issue: where to look, what the sheet says, what the data says, the question, the sources."""
    ev = i.get("evidence") or {}
    P = i.get("plain") or {}
    where = (i.get("where") or {}).get("text") or ""
    if ev.get("sizes") and (i.get("grain") or {}).get("group") == "sizes":
        where = f"{where} ({len(ev['sizes'])} sizes: {', '.join(map(str, ev['sizes']))})" if where else f"{len(ev['sizes'])} sizes"
    lead = f"{where}: " if where else ""
    code = i.get("check") or ""
    lk = (ev.get("lookalikes") or [{}])[0] if ev.get("lookalikes") else None
    bs = ev.get("buyer_status") or "blank"
    src_view = "REPORTING_LEVEL02.V_FACTS_AD"
    if code == "NK-NO-DELIVERY":
        s = f"{lead}the traffic sheet has it launching {md(ev.get('launch_date'))} with Buyer Status {bs}, but Snowflake has no delivery under this name"
        if lk:
            s += f", while a look-alike name ({lk['name']}) is delivering ({lk.get('note')}). Are these the same ad? If so, it needs linking in the naming app."
        elif bs == "blank":
            s += ". Media and AM: is this ad live, paused, or did it never launch? Once Buyer Status is set on the sheet we can confirm it."
        else:
            s += ". Can we confirm it's live and that the name on the platform matches the sheet, character for character?"
        return s + sources(ev.get("rows") or [], src_view)
    if code == "DL-BS-BLANK":
        return (f"{lead}delivering since {md(ev.get('first_delivery'))} ({_n(ev.get('impressions_last_7d'))} impressions in the last 7 days), but Buyer Status on the sheet is blank. "
                "Media: please set it so the sheet matches." + sources(ev.get("rows") or [], src_view))
    if code == "DL-STOPPED":
        s = (f"{lead}live on the sheet, but nothing has delivered since {md(ev.get('last_delivery'))}"
             + (f"; a look-alike name ({lk['name']}) took over ({lk.get('note')}). Same ad renamed?" if lk else ". Did it end early or pause? If so, let's update Buyer Status and the end date."))
        return s + sources(ev.get("rows") or [], src_view)
    if code == "DL-AFTER-END":
        return (f"{lead}still delivering after the {md(ev.get('latest_end_date') or ev.get('end_date'))} end date on the sheet ({_n(ev.get('impressions_last_7d'))} impressions in the last 7 days). "
                "Should the end date move, or should it be paused?" + sources(ev.get("rows") or [], src_view))
    if code == "DL-WHILE-PAUSED":
        return (f"{lead}the sheet says {bs}, but it delivered {_n(ev.get('impressions_last_7d'))} impressions in the last 7 days (latest {md(ev.get('last_delivery'))}). "
                "Was the pause lifted, or does the sheet need updating?" + sources(ev.get("rows") or [], src_view))
    if code == "DL-ZERO":
        return f"{lead}Snowflake has rows for it but every one shows zero impressions. Is it approved and funded on the platform?" + sources(ev.get("rows") or [], src_view)
    if code == "DL-DC-MISSING":
        if ev.get("first_delivery"):
            return f"{lead}data is flowing since {md(ev.get('first_delivery'))}; I'll update Data Confirmation in the traffic sheet." + sources(ev.get("rows") or [])
        return f"{lead}launched {md(ev.get('launch_date'))} on the sheet, Data Confirmation is still blank and there's no delivery yet. Can we confirm the launch date?" + sources(ev.get("rows") or [])
    if code == "NK-MISSING-TRACKER":
        name = ev.get("observed_key_raw") or "a name"
        s = f"{name} is delivering in Snowflake ({_n(ev.get('impressions'))} impressions, {md(ev.get('first_delivery'))} to {md(ev.get('last_delivery'))}) but isn't on a traffic sheet"
        if lk:
            s += f"; it looks like {lk['name']} on the sheet ({lk.get('note')}). Same ad? If so, let's link them in the naming app or fix the sheet."
        else:
            s += ". Which sheet should hold it, or should it be paused?"
        return s + sources([lk] if lk and lk.get("sheet") else [], src_view)
    if code == "NK-NO-MAPPING":
        return f"{lead}on the sheet but not in the naming app, so its data can't be labelled with this client. Can it be submitted?" + sources(ev.get("rows") or [], "REPORTING_LEVEL02.DIM_ALL")
    if code == "NK-CROSS-CLIENT":
        other = ", ".join(ev.get("dim_clients") or [ev.get("dim_client") or "another client"])
        return f"{lead}Snowflake files this under {other}, so its numbers would show on the wrong dashboard. Can the naming app entry be corrected?" + sources(ev.get("rows") or [], "REPORTING_LEVEL02.DIM_ALL")
    # everything else: the plain summary plus the first fix step as the ask
    summary = (P.get("summary") or i.get("observed") or i.get("title") or "").strip()
    fix = (P.get("fix") or [""])[0]
    if code.startswith("PF-") or "Next:" in summary:
        fix = ""   # the performance wording already ends with the next step
    return f"{lead}{summary}" + (f" {fix}" if fix and len(fix) < 160 else "") + sources(ev.get("rows") or [], i.get("source") or "")


def issue_line(i: dict) -> str:
    """Where to look + the plain-English title, the same line the hub shows (kept for the list and Slack)."""
    where = (i.get("where") or {}).get("text")
    title = (i.get("plain") or {}).get("title") or i.get("title") or ""
    return f"{where}: {title}" if where else title


def latest_note(events: list[dict]) -> dict | None:
    """The most recent human note (a note event, or a status change carrying one)."""
    notes = [e for e in (events or []) if e.get("note") and e.get("kind") in ("note", "status")]
    if not notes:
        return None
    e = max(notes, key=lambda x: str(x.get("ts") or ""))
    return {"note": e["note"], "actor": e.get("actor"), "ts": e.get("ts"), "status": e.get("to_value") if e.get("kind") == "status" else None}


# ------------------------------------------------------------------ drafts from the sheet and the hub's checks
def _bullets(xs: list[str], empty: str) -> str:
    return "\n".join(f"- {x}" for x in xs) if xs else f"- {empty}"


def _more(n: int, what: str) -> list[str]:
    return [f"{n} more {what} in the hub's issue queue."] if n > 0 else []


def prefill(data_client, client: str, week: date, issues: list[dict] | None = None, today: date | None = None) -> dict[str, str]:
    """Drafts for every section the hub can write. `issues` are the client's open issues with plain wording and where-to-look."""
    ads = data_client.ads
    today = today or datetime.now(NY).date()
    start, end30, end10 = week, week + timedelta(days=30), week + timedelta(days=10)
    by_camp: dict[str, list[dict]] = {}
    for a in ads:
        by_camp.setdefault(a.get("campaign_name") or "(no campaign)", []).append(a)
    launching, ending, rotations = [], [], []
    for camp, rows in sorted(by_camp.items()):
        launches = [parse_date(r.get("launch_date")) for r in rows]
        launches = [x for x in launches if x]
        ends = [parse_date(r.get("end_date")) for r in rows]
        ends = [x for x in ends if x]
        first = min(launches) if launches else None
        if first and start <= first <= end30:
            by_ch: dict[str, list[dict]] = {}
            for r in rows:
                by_ch.setdefault(r.get("channel") or "unknown channel", []).append(r)
            parts = []
            for ch, rs in sorted(by_ch.items()):
                d = min((parse_date(r.get("launch_date")) for r in rs if parse_date(r.get("launch_date"))), default=None)
                parts.append(f"{ch} on {md(d)} ({len(rs)} ad{'s' if len(rs) != 1 else ''})" if d else f"{ch} (no date)")
            s = f"{camp}: launches {', '.join(parts)}."
            passed = [r for r in rows if (parse_date(r.get("launch_date")) or date.max) <= today]
            if passed:
                bs = sorted({(r.get("buyer_status_raw") or "").strip() for r in passed}) or [""]
                no_dc = [r for r in passed if not (r.get("data_confirmation_raw") or "").strip()]
                if any(b and b.upper() not in ("LIVE", "LAUNCHED") for b in bs):
                    s += f" The launch date has passed but Buyer Status on the sheet is still {', '.join(b or 'blank' for b in bs)}; is it live?"
                elif no_dc:
                    s += f" Data Confirmation is still blank on {len(no_dc)} row{'s' if len(no_dc) != 1 else ''}; I'll confirm once the data shows."
            launching.append(s + sources(rows))
        elif first and first < start:
            new_creatives = [r for r in rows if start <= (parse_date(r.get("launch_date")) or date.min) <= end30]
            if new_creatives:
                names = sorted({r.get("creative_name") or r.get("naming_convention") or "" for r in new_creatives})
                d0 = min(parse_date(r.get("launch_date")) for r in new_creatives)
                rotations.append(f"{camp}: {len(new_creatives)} new creative{'s' if len(new_creatives) != 1 else ''} from {md(d0)} ({', '.join(names[:4])}{'…' if len(names) > 4 else ''}). Are the rotation dates set?" + sources(new_creatives))
        last_end = max(ends) if ends else None
        if last_end and start <= last_end <= end10:
            chans = sorted({r.get("channel") or "" for r in rows if parse_date(r.get("end_date")) == last_end})
            ending.append(f"{camp}: {', '.join(c for c in chans if c) or 'the campaign'} ends {md(last_end)} ({len(rows)} ad{'s' if len(rows) != 1 else ''} on the sheet). Is that still the plan?" + sources(rows))
    # The client's internal status sheet, where the hub has a pull of it: campaign rows next to what the traffic sheet
    # shows, and reporting rows for the DS&A flags. A status row about a campaign the sheet already drafted is appended
    # to that bullet instead of becoming a second one.
    status_flags: list[str] = []
    for sheet in getattr(data_client, "status_sheets", None) or []:
        from .status_sheet import bullet as status_bullet, draft as status_draft
        sd = status_draft(sheet, ads, week, today)
        for section, target in (("launching", launching), ("ending", ending)):
            for e in sd[section]:
                hit = next((n for n, b in enumerate(target) if any(b.startswith(c + ":") for c in e["camps"])), None)
                if hit is not None:   # the sheet already drafted this campaign: add what the status sheet says to that bullet
                    target[hit] = target[hit].rstrip() + f" Status sheet: {e['said'].replace('the status sheet says ', '', 1)}." + (f" {e['ask']}" if e.get("ask") else "") + f" (Source: {e['sources']}.)"
                else:
                    target.append(status_bullet(e))
        status_flags.extend(status_bullet(e) for e in sd["flags"])
    out = {
        "launching": _bullets(launching, "Nothing on the sheet launches in the next 30 days. Is anything penciled in that isn't on the sheet yet?"),
        "rotations": _bullets(rotations, "Do we have any creative rotations coming up across campaigns?"),
        "ending": _bullets(ending, "Nothing on the sheet ends in the next 10 days."),
    }

    issues = issues or []
    failing = [i for i in issues if i.get("machine_state") == "fail" and i.get("status") != "Verified"]
    rank = {"client_visible": 0, "internal": 1, "warning": 2, "info": 3}
    failing.sort(key=lambda i: (rank.get(i.get("severity"), 9), str(i.get("first_seen") or "")))

    # Confirm the Traffic Sheet is up to date: rows the data contradicts, confirmations to make, loader problems, sheet edits
    sheet_issues = [i for i in failing if any(str(i.get("check") or "").startswith(c) for c in SHEET_CHECKS)]
    ts = [agenda_line(i) for i in sheet_issues[:CAP]] + _more(len(sheet_issues) - CAP, "sheet rows to confirm")
    loader = [x for x in (getattr(data_client, "loader_issues", None) or []) if x.get("client") == client]
    if loader:
        by_sheet: dict[str, list[dict]] = {}
        for x in loader:
            by_sheet.setdefault(x.get("sheet") or "a sheet", []).append(x)
        for sheet, xs in sorted(by_sheet.items()):
            codes = sorted({str(x.get("code")) for x in xs if x.get("code")})
            ts.append(f"{len(xs)} row{'s' if len(xs) != 1 else ''} on {sheet} could not be read by the sheet loader ({', '.join(codes[:3])}); please fix the cells so the hub sees them. (Sources: TRACKER.ISSUES, load {max(str(x.get('load_id') or '') for x in xs)}.)")
    sheets = [s for s in ((getattr(data_client, "sheet_refresh", None) or {}).get("sheets") or []) if s.get("client") == client]
    if sheets:
        ts.append("Last edits: " + "; ".join(f"{s.get('label')} {md(str(s.get('sheet_modified_at') or '')[:10])}" for s in sheets) + ". (Source: TRACKER.SOURCES, latest load.)")
    out["traffic_sheet"] = _bullets(ts, "The sheet checks found nothing to confirm this week.")

    # Performance and optimization: the hub's week-over-week check
    pf = [i for i in failing if str(i.get("check") or "").startswith("PF-")]
    pf_unchecked = [i for i in issues if str(i.get("check") or "").startswith("PF-") and i.get("machine_state") == "unchecked"]
    opt = [agenda_line(i) for i in pf[:CAP]] + _more(len(pf) - CAP, "performance breaks")
    if not pf:
        opt.append("The hub's week-over-week check found nothing that broke from its own baseline for the campaigns still live." if not pf_unchecked
                   else f"The weekly KPI check could not run for {len(pf_unchecked)} campaign{'s' if len(pf_unchecked) != 1 else ''}; nothing to report until it does.")
    out["optimization"] = _bullets(opt, "")

    # Data or dashboard flags: coverage first, then the flags the person brings in from the queue
    fr = getattr(data_client, "facts_refresh", None) or {}
    cov = []
    for src, r in sorted(fr.items()):
        if r.get("last_date"):
            cov.append(f"{src} through {md(r['last_date'])}")
    flags = []
    if cov:
        last_load = max((str(r.get("last_load") or "") for r in fr.values()), default="")
        flags.append(f"Snowflake delivery data runs {', '.join(cov)} (last loaded {md(last_load) if last_load else 'unknown'}); the flags here are judged against that. (Source: REPORTING_LEVEL02.V_FACTS_AD load dates.)")
    sis = getattr(data_client, "sisense", None) or {}
    lb = (sis.get("last_build") or {}) if isinstance(sis, dict) else {}
    if isinstance(lb, dict) and (lb.get("finished_at") or lb.get("last_build")):
        flags.append(f"Sisense cube last built {str(lb.get('finished_at') or lb.get('last_build'))[:16].replace('T', ' ')} UTC. (Source: Sisense build log.)")
    flags.extend(status_flags)
    out["flags"] = "\n".join(f"- {x}" for x in flags)

    # Team input needed: open issues the hub marked as needing the team
    need = [i for i in failing if i.get("needs_team_input") and not str(i.get("check") or "").startswith("PF-")]   # performance has its own section
    out["input"] = _bullets([agenda_line(i) for i in need[:5]] + _more(len(need) - 5, "waiting on the team"), "") if need else ""
    return out


# ------------------------------------------------------------------ the text people paste into the Doc or Slack
def _flag_lines(issues: list[dict], bullet: str = "- ", sub: str = "  - ") -> list[str]:
    out = []
    for i in issues:
        out.append(f"{bullet}{i.get('agenda_line') or agenda_line(i)}")
        ln = i.get("latest_note") or {}
        if ln.get("note"):
            out.append(f"{sub}Latest ({ln.get('actor') or 'someone'}, {md(str(ln.get('ts') or '')[:10])}): {ln['note']}")
        out.append(f"{sub}Status: {i.get('status')}; owner {i.get('owner') or 'unassigned'}; hub issue {i.get('issue_key')}.")
    return out


def doc_lines(sections_text: dict[str, str], issues: list[dict]) -> list[dict]:
    """What "Add to doc" writes under each prompt line of the sync doc: one flat bullet per line, in section order.
    Flags carry their latest note and status inline, since the doc's bullets have no nesting."""
    out = []
    for k, h, _, _ in SECTIONS:
        lines = [x.lstrip("-• ").strip() for x in (sections_text.get(k) or "").splitlines() if x.strip(" -•")]
        if k == "flags":
            for i in issues:
                ln = i.get("latest_note") or {}
                line = i.get("agenda_line") or agenda_line(i)
                if ln.get("note"):
                    line += f" Latest ({ln.get('actor') or 'someone'}, {md(str(ln.get('ts') or '')[:10])}): {ln['note']}"
                line += f" [{i.get('status')}; owner {i.get('owner') or 'unassigned'}; hub {i.get('issue_key')}]"
                lines.append(line)
        out.append({"key": k, "heading": h, "lines": lines})
    return out


def render_markdown(client: str, agenda: dict, sections_text: dict[str, str], issues: list[dict], sheet_url: str = "") -> str:
    out = ["# DS&A and Media Sync", "## Weekly agenda", f"Client: {SHORT.get(client, client)}     Meeting date: {mdy(agenda['meeting_date'])}"
           + (f"     Traffic Sheet: {sheet_url}" if sheet_url else ""), ""]
    for _, gh, keys in GROUPS:
        out.append(f"### {gh}")
        for k in keys:
            out.append(f"{HEADS[k]}:")
            body = (sections_text.get(k) or "").strip()
            if k == "flags":
                if body:
                    out.append(body)
                out.extend(_flag_lines(issues) if issues else ["- No flags brought in this week."])
            else:
                out.append(body or "- ")
        out.append("")
    return "\n".join(out)


def render_slack(client: str, agenda: dict, sections_text: dict[str, str], issues: list[dict]) -> str:
    lines = [f"*DS&A and Media Sync, {SHORT.get(client, client)}, {mdy(agenda['meeting_date'])}*"]
    for _, gh, keys in GROUPS:
        block = []
        for k in keys:
            body = (sections_text.get(k) or "").strip()
            if k == "flags":
                head = (sections_text.get(k) or "").strip().replace("- ", "• ")
                body = "\n".join(_flag_lines(issues, "• ", "    ↳ ")) if issues else ""
                body = "\n".join(x for x in (head, body) if x)
            if body:
                block.append(f"_{HEADS[k]}_\n{body.replace('- ', '• ')}")
        if block:
            lines.append(f"*{gh}*\n" + "\n".join(block))
    return "\n\n".join(lines)
