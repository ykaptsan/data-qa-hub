"""FR: freshness by source, tracked separately from delivery findings.

  FR-SOURCE-STALE   a delivery data source whose last load is older than stale_hours
  FR-SHEET-LOAD     the sheet loader's latest run is not COMPLETE, or a sheet failed to load
  FR-SHEET-EDIT     informational: when each sheet was last edited (no finding unless the loader is stale)
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from .. import config
from ..findings import Finding
from ..ingest import parse_date
from .common import stale_hours

RULE_VERSION = "1.0"


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    cfg = config.hub2()["delivery"]
    out: list[Finding] = []
    now = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc) if data.mode != "live" else datetime.now(timezone.utc)
    # Which data sources matter for this client: the platforms its sheet rows use
    sources: set[str] = set()
    for a in data.ads:
        p = config.platform_for(a.get("channel") or "")
        if p and p.get("match") == "name":
            sources.update(p.get("data_sources") or [])
    for s in sorted(sources):
        r = data.facts_refresh.get(s)
        if not r:
            out.append(Finding(client=client, check="FR-SOURCE-STALE", grain={"source": s}, window=today.isoformat(), state="unchecked", severity="warning",
                               title=f"No refresh evidence for delivery source {s}", expected="A load within the last 48 hours.",
                               observed="V_FACTS_AD has no load recorded for this source in the window read.", evidence={"source": s},
                               source="REPORTING_LEVEL02.V_FACTS_AD load_date", rule_version=RULE_VERSION,
                               explanation="Delivery checks that depend on this source stay Unchecked until it loads."))
            continue
        last_load = parse_date(r.get("last_load"))
        age_h = (today - last_load).days * 24 if last_load else None
        if age_h is None or age_h >= cfg["stale_hours"]:
            out.append(Finding(client=client, check="FR-SOURCE-STALE", grain={"source": s}, window=today.isoformat(), state="fail", severity="warning",
                               title=f"Delivery source {s} is stale: last load {r.get('last_load')}",
                               expected=f"A load within {cfg['stale_hours']} hours.", observed=f"Last load {r.get('last_load')}, data through {r.get('last_date')}.",
                               evidence=dict(r), source="REPORTING_LEVEL02.V_FACTS_AD load_date", rule_version=RULE_VERSION,
                               explanation="Numbers from this source are behind; missing-delivery checks on it are held."))
    sr = data.sheet_refresh or {}
    if sr:
        if (sr.get("load_status") or "").upper() not in ("COMPLETE", "SUCCESS", "OK"):
            out.append(Finding(client=client, check="FR-SHEET-LOAD", grain={"load": "latest"}, window=today.isoformat(), state="fail", severity="warning",
                               title=f"Sheet loader run {sr.get('load_id')} is {sr.get('load_status') or 'unknown'}",
                               expected="Latest TRACKER load COMPLETE.", observed=str(sr.get("load_status")), evidence={k: v for k, v in sr.items() if k != "sheets"},
                               source="TRACKER.LOADS", rule_version=RULE_VERSION, explanation="Sheet rows may be from an older load."))
        for s in sr.get("sheets", []):
            if (s.get("status") or "OK").upper() != "OK":
                out.append(Finding(client=client, check="FR-SHEET-LOAD", grain={"sheet": s.get("label")}, window=today.isoformat(), state="fail", severity="warning",
                                   title=f"Sheet did not load: {s.get('label')}", expected="Status OK in TRACKER.SOURCES.", observed=f"{s.get('status')}: {s.get('error') or ''}",
                                   evidence=s, source="TRACKER.SOURCES", rule_version=RULE_VERSION, explanation="Rows from this sheet are from the last good load."))
            h = stale_hours(s.get("sheet_modified_at"), now)
            if h is not None and h > 24 * 14:
                out.append(Finding(client=client, check="FR-SHEET-EDIT", grain={"sheet": s.get("label")}, window=today.isoformat(), state="info", severity="info",
                                   title=f"{s.get('label')} last edited {str(s.get('sheet_modified_at'))[:10]}", expected="Sheets are edited as campaigns change.",
                                   observed=f"{h / 24:.0f} days since the last edit.", evidence=s, source="TRACKER.SOURCES.sheet_modified_at", rule_version=RULE_VERSION,
                                   explanation="Not a problem by itself; worth a glance on the call."))
    complete = bool(data.facts_refresh) and bool(sr)
    return out, {"complete": complete, "evaluated": len(sources) + len(sr.get("sheets", [])), "reason": "" if complete else "refresh evidence missing"}
