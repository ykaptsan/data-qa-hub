"""Weekly agenda per client and week (America/New_York), after the DS&A and Media Sync template.

The hub pre-fills what it can read from the sheets (launches, ends, rotations, new platforms) and keeps
the team's own sections editable. QA issues are brought in by reference, so status and evidence stay linked.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import config
from .ingest import parse_date

NY = ZoneInfo(config.hub2().get("timezone") or "America/New_York")

SECTIONS = [
    # key, heading, owner (blank: only DS&A uses the hub, Yaniv 2026-11-24), prompt
    ("launching", "Campaigns launching in the next 30 days", "", "Pre-filled from the Traffic Sheet. Add anything not on the sheet yet."),
    ("new_tactics", "New accounts, platforms or tactics in the next 30 days", "", "Pre-filled: channels with their first launch for this client in the window."),
    ("rotations", "Creative rotations in the next 30 days", "", "Pre-filled: new creatives launching inside running campaigns. Planned rotation dates are not on the sheet."),
    ("ending", "Campaigns ending in the next 10 days", "", "Pre-filled from end dates on the sheet."),
    ("traffic_sheet", "Traffic Sheet", "", "Confirm the above is up to date or note what needs updating."),
    ("market", "Account or market updates", "", "Competitor activity, traditional media launches or wrap-ups, site changes, or client updates."),
    ("optimization", "Performance and optimization", "", "What changed, what's working, and what's being adjusted?"),
    ("trends", "Bigger trends or insights", "", "What should the team keep an eye on?"),
    ("flags", "Data or dashboard flags", "", "Issues brought in from the queue, with status and evidence."),
    ("input", "Team input needed", "", "What do we need confirmed or decided, and by whom?"),
    ("decisions", "Decision or next step", "", "What did we agree to? Who's following up and by when?"),
]


def week_of(d: date | None = None) -> date:
    """Monday of the meeting week in America/New_York."""
    if d is None:
        d = datetime.now(NY).date()
    return d - timedelta(days=d.weekday())


def prefill(data_client, client: str, week: date) -> dict[str, str]:
    """Plain-English bullets from the sheet rows for the pre-filled sections."""
    ads = data_client.ads
    start, end30, end10 = week, week + timedelta(days=30), week + timedelta(days=10)
    by_camp: dict[str, list[dict]] = {}
    for a in ads:
        by_camp.setdefault(a.get("campaign_name") or "(no campaign)", []).append(a)
    launching, ending, rotations, new_tactics = [], [], [], []
    seen_channels_before = {a.get("channel") for a in ads if (parse_date(a.get("launch_date")) or date.max) < start}
    for camp, rows in sorted(by_camp.items()):
        launches = [parse_date(r.get("launch_date")) for r in rows]
        launches = [x for x in launches if x]
        ends = [parse_date(r.get("end_date")) for r in rows]
        ends = [x for x in ends if x]
        first = min(launches) if launches else None
        if first and start <= first <= end30:
            chans = sorted({r.get("channel") or "" for r in rows})
            launching.append(f"{camp}: launches {first.strftime('%b %-d')} ({len(rows)} ads; {', '.join(chans)})")
        elif first and first < start:
            new_creatives = [r for r in rows if (parse_date(r.get("launch_date")) or date.min) >= start and (parse_date(r.get("launch_date")) or date.max) <= end30]
            if new_creatives:
                names = sorted({r.get("creative_name") or r.get("naming_convention") or "" for r in new_creatives})
                rotations.append(f"{camp}: {len(new_creatives)} new creative{'s' if len(new_creatives) != 1 else ''} from {min(parse_date(r.get('launch_date')) for r in new_creatives).strftime('%b %-d')} ({', '.join(names[:4])}{'…' if len(names) > 4 else ''})")
        last_end = max(ends) if ends else None
        if last_end and start <= last_end <= end10:
            ending.append(f"{camp}: ends {last_end.strftime('%b %-d')} ({len(rows)} ads)")
        for r in rows:
            ch = r.get("channel")
            ld = parse_date(r.get("launch_date"))
            if ch and ch not in seen_channels_before and ld and start <= ld <= end30:
                new_tactics.append(f"{ch}: first use for this client, {camp} ({ld.strftime('%b %-d')})")
                seen_channels_before.add(ch)
    bullet = lambda xs: "\n".join(f"- {x}" for x in xs) if xs else "- Nothing on the sheet for this window."
    return {"launching": bullet(launching), "new_tactics": bullet(new_tactics), "rotations": bullet(rotations), "ending": bullet(ending)}


def issue_line(i: dict) -> str:
    """Where to look + the plain-English title, the same line the hub shows."""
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


def render_markdown(client: str, agenda: dict, sections_text: dict[str, str], issues: list[dict], sheet_url: str = "") -> str:
    md = [f"# DS&A and Media Sync, {client}", f"Meeting date: {agenda['meeting_date']} (week of {agenda['week']}, America/New_York)"
          + (f"  ·  Traffic Sheet: {sheet_url}" if sheet_url else ""), ""]
    groups = [("What's coming up", ["launching", "new_tactics", "rotations", "ending", "traffic_sheet"]),
              ("What we're seeing", ["market", "optimization", "trends", "flags"]),
              ("Team input, decisions and follow-ups", ["input", "decisions"])]
    heads = {k: h for k, h, _, _ in SECTIONS}
    for g, keys in groups:
        md.append(f"## {g}")
        for k in keys:
            md.append(f"**{heads[k]}**")
            if k == "flags":
                if issues:
                    for i in issues:
                        md.append(f"- [{i['status']}] {issue_line(i)} ({i['check']}, {i.get('campaign') or i.get('platform') or ''}; owner {i.get('owner') or 'unassigned'}; first seen {i['first_seen'][:10]})")
                        ln = i.get("latest_note") or {}
                        if ln.get("note"):
                            md.append(f"  - Latest: {ln['note']} ({ln.get('actor') or 'someone'}, {str(ln.get('ts') or '')[:10]})")
                else:
                    md.append("- No issues brought in this week.")
                extra = (sections_text.get(k) or "").strip()
                if extra:
                    md.append(extra)
            else:
                md.append((sections_text.get(k) or "").strip() or "- [ ]")
            md.append("")
    return "\n".join(md)


def render_slack(client: str, agenda: dict, sections_text: dict[str, str], issues: list[dict]) -> str:
    heads = {k: h for k, h, _, _ in SECTIONS}
    lines = [f"*DS&A and Media Sync, {client}, {agenda['meeting_date']}*"]
    for k, h, who, _ in SECTIONS:
        body = (sections_text.get(k) or "").strip()
        if k == "flags":
            body = "\n".join(f"• [{i['status']}] {issue_line(i)} (owner {i.get('owner') or 'unassigned'})" + (f"\n    ↳ {i['latest_note']['note']}" if (i.get('latest_note') or {}).get('note') else "") for i in issues) or "• none"
        if not body:
            continue
        lines.append(f"*{h}*" + (f" ({who})" if who else ""))
        lines.append(body.replace("- ", "• "))
    return "\n".join(lines)
