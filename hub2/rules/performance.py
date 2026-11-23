"""PF: performance anomalies with channel KPIs, kept visibly pending where tolerances are not approved.

  PF-KPI-BREAK        reuses the current hub's baseline check; every finding needs human verification until
                      the client-approved ranges are configured (config/hub2.yaml kpis.*.approved)
  PF-NEXTDOOR         Nextdoor KPI and data source not confirmed: performance checks disabled, shown as pending
  PF-REACH            reach not available for a client (UCSF); impressions and CTR are judged separately
"""
from __future__ import annotations

from datetime import date

from hub import performance as hubperf

from .. import config
from ..findings import Finding

RULE_VERSION = "1.0"


def _family(channel: str) -> str:
    c = (channel or "").upper()
    if "NEXTDOOR" in c:
        return "NEXTDOOR"
    if "SEARCH" in c or "SEM" in c or "BING" in c:
        return "SEARCH"
    if "YOUTUBE" in c:
        return "YOUTUBE"
    if "OTT" in c or "CTV" in c or "HULU" in c:
        return "OTT_CTV"
    if "VIDEO" in c or "PVID" in c:
        return "VIDEO"
    if "RICH" in c:
        return "RICH_MEDIA"
    if "DISPLAY" in c or "NATIVE" in c or "GEOFENC" in c:
        return "DISPLAY"
    return "SOCIAL"


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    kcfg = config.hub2().get("kpis") or {}
    out: list[Finding] = []
    rows = [k for k in data.weekly_kpi if _family(k.get("channel")) != "NEXTDOOR"]
    flags = hubperf.check_weekly(rows, _family, today=today) if rows else []
    for f in flags:
        fam = _family(f.channel)
        approved = (kcfg.get(fam) or {}).get("approved", False)
        wk = (f.evidence or {}).get("weeks", [])
        last_week = wk[-1][0] if wk else today.isoformat()
        out.append(Finding(client=client, check="PF-KPI-BREAK" if f.kind == "KPI_BREAK" else "PF-SETTLING", platform=f.channel or "", campaign=f.campaign or "",
                           grain={"campaign": f.campaign, "channel": f.channel}, window=last_week,
                           state="fail" if f.kind == "KPI_BREAK" else "info", severity=("warning" if not approved else f.severity) if f.kind == "KPI_BREAK" else "info",
                           title=("Needs verification: " if not approved else "") + f.title,
                           expected=f"{(f.evidence or {}).get('kpi', 'KPI')} within the campaign's own baseline band (2 standard deviations, 25%)."
                                    + ("" if approved else " Tolerance not client-approved yet."),
                           observed=f.why, evidence=f.evidence or {}, source="SEMANTIC.V_THIRDBASE_DAILY weekly (sql/weekly_kpi.sql)", rule_version=RULE_VERSION,
                           needs_team_input=not approved, explanation="Reporting impact: the dashboard trend for this campaign changed; a person confirms before it goes to the client."))
    if any(_family(k.get("channel")) == "NEXTDOOR" for k in data.weekly_kpi) or any((a.get("channel") or "").lower() == "nextdoor" for a in data.ads):
        out.append(Finding(client=client, check="PF-NEXTDOOR", grain={"channel": "Nextdoor"}, window="flight", state="unchecked", severity="info",
                           title="Nextdoor performance checks are off until the KPI and data source are confirmed",
                           expected="A confirmed KPI (CTR?) and data source (S3 feed) for Nextdoor.", observed="Nextdoor rows are matched by naming convention; no KPI judged.",
                           evidence={"data_source_seen": "S3"}, source="config/hub2.yaml kpis.NEXTDOOR", rule_version=RULE_VERSION, needs_team_input=True,
                           explanation="Nextdoor delivery arrives through the S3 feed; its IDs are not on the sheet."))
    if client in (kcfg.get("reach_unavailable_clients") or []):
        camps = sorted({a.get("campaign_name") for a in data.ads if (a.get("optimization") or "").lower().find("reach") >= 0 or (a.get("optimization") or "").lower().find("aware") >= 0})
        out.append(Finding(client=client, check="PF-REACH", grain={"client": client}, window="flight", state="info", severity="info",
                           title="Reach is not available in the data; impressions and CTR are checked separately",
                           expected="Reach for awareness campaigns.", observed=f"{len(camps)} campaigns with an awareness/reach optimization on the sheet: {', '.join(camps[:8]) or 'none found'}.",
                           evidence={"campaigns": camps}, source="TRACKER.V_TRACKER_TRAFFIC_ADS.optimization", rule_version=RULE_VERSION,
                           explanation="Shown as unavailable, not as a failure."))
    complete = "weekly_kpi" not in data.missing
    return out, {"complete": complete, "evaluated": len({(k.get('campaign'), k.get('channel')) for k in rows}), "reason": "" if complete else "weekly KPI rows missing"}
