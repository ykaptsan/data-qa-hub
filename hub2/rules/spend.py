"""SP: spend and pacing.

  SP-PACING       per campaign: delivered vs the prorated flight budget (reported, no band approved) or vs the full
                  budget when only a total exists (plan-to-date Unchecked)
  SP-PLAN-CHANGED the tracker's plan differs from the first capture the hub stored
  SP-LIST-SPEND   UCSF list spending is separate from media; source and totals open
"""
from __future__ import annotations

from datetime import date

from .. import config
from ..findings import Finding

RULE_VERSION = "1.0"
SRC = "TRACKER.V_TRACKER_CAMPAIGN_PACING (plan from PLAN_LINES, actuals from the delivery views)"


def run(data, client: str, today: date, store=None, run_id: str = "") -> tuple[list[Finding], dict]:
    band = (config.hub2().get("pacing") or {}).get("band_pct")
    out: list[Finding] = []
    from ..ingest import parse_date
    from datetime import timedelta
    for p in data.pacing:
        camp = p.get("campaign_name") or ""
        fam = p.get("channel_family") or ""
        end = parse_date(p.get("end_date"))
        if end and end < today - timedelta(days=30):
            continue   # finished more than a month ago: not a pacing question any more
        budget = p.get("budget") or 0
        delivered = p.get("delivered") or 0
        plan = None
        if store is not None:
            plan = store.capture_plan(run_id, client, f"{camp} | {fam}", p.get("gross_budget"), p.get("net_budget"), str(p.get("launch_date") or ""), str(p.get("end_date") or ""), SRC)
        ev = {k: p.get(k) for k in ("campaign_code", "channel_family", "vendors", "launch_date", "end_date", "gross_budget", "net_budget", "compare_basis",
                                    "budget", "delivered", "last_delivery", "flight_elapsed", "expected_to_date", "pace_pct")}
        if plan:
            ev["original_plan"] = plan["original"]
        month = today.strftime("%Y-%m")
        if p.get("expected_to_date") is not None and p.get("pace_pct") is not None:
            pct = p["pace_pct"]
            off = band is not None and (pct < 100 - band or pct > 100 + band)
            out.append(Finding(client=client, check="SP-PACING", platform=p.get("channel_family") or "", campaign=camp, grain={"campaign": camp, "channel_family": fam}, window=month,
                               state="fail" if off else "info", severity="client_visible" if off else "info",
                               title=f"{camp} ({fam.lower().replace('_', '/')}): {pct:.0f}% of plan to date ({ev['compare_basis'] or 'budget'})",
                               expected=f"Delivered ≈ expected to date ({p.get('expected_to_date'):,.0f}) at {float(p.get('flight_elapsed') or 0):.0%} of the flight."
                                        + (" No off-pace band is approved yet, so this is reported, not flagged." if band is None else f" Band ±{band}%."),
                               observed=f"Delivered {delivered:,.0f} of {budget:,.0f} ({p.get('compare_basis')}), last delivery {p.get('last_delivery')}.",
                               evidence=ev, source=SRC, rule_version=RULE_VERSION,
                               explanation="Pacing uses the flight budget prorated by elapsed days, not the monthly breakout."))
        else:
            out.append(Finding(client=client, check="SP-PACING", platform=p.get("channel_family") or "", campaign=camp, grain={"campaign": camp, "channel_family": fam}, window=month,
                               state="unchecked", severity="info", title=f"{camp}: spend to date {delivered:,.0f} of {budget:,.0f}; plan-to-date not available",
                               expected="An expected plan-to-date to pace against.", observed="Only a total budget is on the tracker; actuals shown, pacing Unchecked.",
                               evidence=ev, source=SRC, rule_version=RULE_VERSION, explanation="A pacing status needs a plan-to-date."))
        if plan and plan.get("changed_since_capture"):
            o = plan["original"]
            out.append(Finding(client=client, check="SP-PLAN-CHANGED", campaign=camp, grain={"campaign": camp, "channel_family": fam}, window="flight", state="fail", severity="internal",
                               title=f"{camp}: tracker plan changed since the hub first captured it",
                               expected=f"Gross {o.get('gross_budget')}, net {o.get('net_budget')}, {o.get('launch_date')} to {o.get('end_date')} (captured {str(o.get('captured_at'))[:10]}).",
                               observed=f"Gross {p.get('gross_budget')}, net {p.get('net_budget')}, {p.get('launch_date')} to {p.get('end_date')}.",
                               evidence=ev, source=SRC, rule_version=RULE_VERSION, needs_team_input=True,
                               explanation="The hub keeps the original plan read-only so pacing is not judged against an overwritten number."))
    if client == "UCSF Health":
        out.append(Finding(client=client, check="SP-LIST-SPEND", grain={"client": client}, window="flight", state="unchecked", severity="info",
                           title="UCSF list spending is tracked separately from media; source and totals still open",
                           expected="A confirmed source for list spend and a decision on which totals include it.",
                           observed="Not compared. Media pacing above excludes list spend.", evidence={}, source="open question", rule_version=RULE_VERSION,
                           needs_team_input=True, explanation="Left open on purpose until confirmed."))
    complete = "pacing" not in data.missing
    return out, {"complete": complete, "evaluated": len(data.pacing), "reason": "" if complete else "pacing rows missing"}
