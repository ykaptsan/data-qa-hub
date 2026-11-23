"""PL: where a live ad's data stops between the sheet and the dashboards, and Sisense evidence.

Stages the hub can verify: sheet -> DIM_ALL -> V_FACTS_AD (what the Sisense cube is built from) ->
DIM_PLACEMENT -> V_THIRDBASE_DAILY (what Violet reads). Platform-side evidence is not available to
the hub; verification starts at Snowflake. Sisense: cube build freshness and the UCM Ad Cost tie-out.
"""
from __future__ import annotations

from datetime import date

from .. import config
from ..findings import Finding, norm_key
from ..ingest import parse_date
from .common import eligibility, platform_scope, source_refresh

RULE_VERSION = "1.0"
STAGES = [("in_dim_all", "DIM_ALL", "REPORTING_LEVEL02.DIM_ALL"), ("in_facts", "V_FACTS_AD", "REPORTING_LEVEL02.V_FACTS_AD"),
          ("in_placement", "DIM_PLACEMENT", "SEMANTIC.DIM_PLACEMENT"), ("in_dashboard_view", "V_THIRDBASE_DAILY", "SEMANTIC.V_THIRDBASE_DAILY")]


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    out: list[Finding] = []
    evaluated = 0
    seen = set()
    lag = config.hub2()["delivery"]["lag_hours"]
    ads_by_key = {norm_key(a.get("naming_key") or a.get("naming_convention")): a for a in data.ads}
    for s in data.stages:
        k = norm_key(s.get("naming_convention"))
        if not k or k in seen:
            continue
        seen.add(k)
        evaluated += 1
        first_gap = None
        for flag, label, table in STAGES:
            if flag not in s:
                break
            if not s.get(flag):
                first_gap = (flag, label, table)
                break
        if not first_gap:
            continue
        flag, label, table = first_gap
        if flag in ("in_facts", "in_dashboard_view"):
            a = ads_by_key.get(k) or {}
            scope = platform_scope(a.get("channel") or "") or {}
            refresh = source_refresh(data, (scope.get("data_sources") or [])[:1], today) if scope else {"verified": False, "reason": "platform not in scope"}
            elig, why = eligibility(parse_date(a.get("launch_date")), today, refresh, lag)
            if elig != "eligible":
                if elig == "unchecked":
                    out.append(Finding(client=client, check=f"PL-STOP-{label}", platform=s.get("channel_family") or "", campaign=s.get("campaign_name") or "",
                                       grain={"naming_key": k}, window="flight", state="unchecked", severity="info", title=f"Not judged: {why}",
                                       expected=f"A live ad appears in {table} once the refresh covers its launch.", observed=why,
                                       evidence={"naming_convention_raw": s.get("naming_convention")}, source="sql/stages.sql", rule_version=RULE_VERSION,
                                       explanation="Refresh evidence is missing or stale; this is not a pipeline finding yet."))
                continue   # pending inside the lag: nothing to report
        reached = [lbl for f2, lbl, _ in STAGES if f2 != flag and s.get(f2)]
        out.append(Finding(client=client, check=f"PL-STOP-{label}", platform=s.get("channel_family") or "", campaign=s.get("campaign_name") or "",
                           grain={"naming_key": k}, window="flight", state="fail", severity="internal",
                           title=f"Data stops before {label}",
                           expected=f"A live ad appears in {table}.",
                           observed=f"{s.get('naming_convention')}: not in {table}. Reached: {', '.join(reached) or 'nothing past the sheet'}.",
                           evidence={"naming_convention_raw": s.get("naming_convention"), "stages": {f2: s.get(f2) for f2, _, _ in STAGES},
                                     "last_facts": s.get("last_facts"), "last_delivery": s.get("last_delivery"), "tab": s.get("tab")},
                           source="sql/stages.sql", rule_version=RULE_VERSION,
                           explanation="The first verifiable gap is in Snowflake; platform-side evidence is not available to the hub, so verification starts at DIM_ALL."))
    # Sisense evidence
    tie = (data.sisense or {}).get("tieout")
    if client == "UChicago Medicine" and tie:
        ok = all(abs(c["sisense_ad_cost"] - c["snowflake_ad_cost"]) < 0.01 and c["sisense_impressions"] == c["snowflake_impressions"] for c in tie["comparison"])
        out.append(Finding(client=client, check="PL-SISENSE-TIEOUT", grain={"dashboard": "UChicago Campaign Trend DB", "metric": "UCM Investment"},
                           window=tie["comparison"][-1]["month"], state="pass" if ok else "fail", severity="info" if ok else "client_visible",
                           title="Sisense 'UCM Investment' ties to Snowflake Ad Cost" if ok else "Sisense 'UCM Investment' does not tie to Snowflake Ad Cost",
                           expected="Sum of FACTS_AD.Ad_Cost in Sisense equals sum of V_FACTS_AD.ad_cost for the same months and client.",
                           observed="; ".join(f"{c['month']}: Sisense {c['sisense_ad_cost']:,.2f} vs Snowflake {c['snowflake_ad_cost']:,.2f}" for c in tie["comparison"]),
                           evidence=tie, source="Sisense JAQL + sql/ucm_cost_by_month.sql", rule_version=RULE_VERSION,
                           explanation="The widget uses Ad Cost as reported (no gross-up)." if ok else "Investigate the cube build or the DIM_ALL client filter."))
    lb = (data.sisense or {}).get("last_build")
    if lb is None:
        out.append(Finding(client=client, check="PL-SISENSE-CUBE", grain={"cube": "BPD_MARKETING_MONITORING"}, window=today.isoformat(), state="unchecked", severity="info",
                           title="Sisense cube build not verified this run", expected="Last successful build within 30 hours.",
                           observed="Sisense was not read in this run (no token, or dataset mode).", evidence={}, source="Sisense /api/v2/builds",
                           rule_version=RULE_VERSION, explanation="Dashboard freshness could not be confirmed; verification stops at V_FACTS_AD."))
    elif lb.get("stale"):
        out.append(Finding(client=client, check="PL-SISENSE-CUBE", grain={"cube": "BPD_MARKETING_MONITORING"}, window=today.isoformat(), state="fail", severity="internal",
                           title=f"Sisense cube last built {str(lb.get('completed'))[:16]}", expected="Last successful build within 30 hours.",
                           observed=f"{lb.get('age_hours', 0):.0f} hours ago, status {lb.get('status')}.", evidence=lb, source="Sisense /api/v2/builds",
                           rule_version=RULE_VERSION, explanation="Every client dashboard reads this cube, so the dashboards are behind Snowflake."))
    complete = "stages" not in data.missing
    return out, {"complete": complete, "evaluated": evaluated, "reason": "" if complete else "stage rows missing"}
