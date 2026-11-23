"""NM: naming conventions, UTMs and statuses on the sheet itself, plus loader parse issues.

Reuses the current hub's row checks (hub/checks.py) so the two hubs agree, and adds the UTM mapping
position from the brief: a bad value is a finding, a missing mapping is Unchecked, never guessed.
"""
from __future__ import annotations

from datetime import date

from hub import checks as hubchecks
from hub import config as hubconfig

from .. import config
from ..findings import Finding, norm_key
from .common import sheet_ref

RULE_VERSION = "1.0"
SRC = "TRACKER.V_TRACKER_TRAFFIC_ADS"
SEV = {"client_visible": "client_visible", "internal": "internal", "warning": "warning"}
TITLES = {
    "NC_MISSING": "Live row has no naming convention", "NC_EMPTY_POSITION": "Naming convention has an empty slot",
    "NC_POSITION_COUNT": "Naming convention has the wrong number of parts", "AD_TYPE_MISMATCH": "Ad Type column disagrees with the name's prefix",
    "UTM_EMPTY": "Landing URL has an empty utm_campaign", "UTM_MEDIUM_OFF_PATTERN": "utm_medium is off the client's pattern (bad value)",
    "STATUS_CONFLICT": "Buyer Status Live, Data Confirmation Data Ended", "STATUS_STALE": "Troubleshooting, but the note says it is done",
    "END_BEFORE_LAUNCH": "End date is before launch date", "DATA_CONFIRMATION_BLANK": None,   # DL-DC-MISSING covers it with the lag rule
}


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    specs = hubconfig.naming_specs()
    client_spec = {c: v.get("naming_spec", "") for c, v in hubconfig.sources()["clients"].items()}
    flags = hubchecks.check_ad_rows(data.ads, specs, client_spec, today=today)
    out: list[Finding] = []
    for f in flags:
        if TITLES.get(f.kind, "") is None:
            continue
        ev = dict(f.evidence or {})
        nc = ev.get("naming_convention") or ""
        grain = {"sheet": f.sheet, "tab": f.tab, "row": f.row, "naming_key": norm_key(nc) or f"row-{f.row}-{f.kind}"}
        out.append(Finding(client=client, check=f"NM-{f.kind}", platform=f.channel or "", campaign=f.campaign or "", grain=grain, window="flight",
                           state="fail", severity=SEV.get(f.severity, "internal"), title=TITLES.get(f.kind) or f.title,
                           expected={"NC_POSITION_COUNT": f"Part count in {specs.get(client_spec.get(client, ''), {}).get('positions')}",
                                     "UTM_MEDIUM_OFF_PATTERN": "utm_medium on the client's allowed list for its utm_source",
                                     "UTM_EMPTY": "utm_campaign present in the landing URL"}.get(f.kind, "Sheet row consistent with the naming spec."),
                           observed=f.why, evidence={**ev, "rows": [{"sheet": f.sheet, "tab": f.tab, "row": f.row}]}, source=SRC, rule_version=RULE_VERSION,
                           explanation=f.why.split(". ")[0]))
    # UTM -> dimension mapping. With an approved mapping the sheet value (and the lead-feed value, when known)
    # is compared with the expected value; agreement between sheet and feed does not make a wrong value right.
    import re as _re
    feed = {}
    for u in data.lead_utms:
        feed[norm_key(u.get("naming_key"))] = u
    mapped_platforms: set[str] = set()
    for m in config.utm_mappings():
        if m.get("client") not in (client, "*"):
            continue
        mapped_platforms.add(m.get("platform"))
        for a in data.ads:
            if (a.get("channel") or "") != m.get("platform"):
                continue
            val = (a.get(m["field"]) or "").strip()
            k = norm_key(a.get("naming_key") or a.get("naming_convention"))
            fv = (feed.get(k) or {}).get(m["field"])
            ok = (val.lower() == str(m.get("expected", "")).lower()) if m.get("expected") is not None else bool(_re.match(m.get("pattern", ".*"), val))
            if ok:
                continue
            out.append(Finding(client=client, check="NM-UTM-MISMATCH", platform=m["platform"], campaign=a.get("campaign_name") or "",
                               grain={"platform": m["platform"], "field": m["field"], "naming_key": k}, window="flight", state="fail", severity="internal",
                               title=f"{m['field']} does not match the approved mapping for {m.get('dimension')}",
                               expected=f"{m['field']} = {m.get('expected') or m.get('pattern')} (feeds {m.get('dimension')}; approved by {m.get('approved_by')} {m.get('approved_on')})",
                               observed=f"Sheet: {val or 'blank'}" + (f"; lead feed: {fv}" + (" (feed agrees with the sheet, both differ from the mapping)" if fv == val else "") if fv is not None else "; lead feed: not available"),
                               evidence={"sheet_value": val, "feed_value": fv, "mapping": m, "rows": [sheet_ref(a)]}, source=SRC + " + config/utm_mappings.yaml", rule_version=RULE_VERSION,
                               explanation="A bad value, not a missing mapping: analytics will file these sessions under the wrong dimension."))
    platforms = sorted({a.get("channel") or "" for a in data.ads if a.get("utm_source") or a.get("utm_medium") or a.get("utm_campaign")})
    for p in platforms:
        if p in mapped_platforms:
            continue
        n = sum(1 for a in data.ads if (a.get("channel") or "") == p and (a.get("utm_source") or a.get("utm_medium") or a.get("utm_campaign")))
        out.append(Finding(client=client, check="NM-UTM-MAPPING", platform=p, grain={"platform": p}, window="flight", state="unchecked", severity="info",
                           title=f"UTM-to-dimension mapping not available yet ({n} rows with UTMs)",
                           expected="Each relevant UTM field maps to a reporting dimension and an expected value, per platform (Sarah's rules).",
                           observed="Mapping pending. Sheet UTMs were checked for bad values only; not compared with Snowflake dimensions or lead-feed UTMs.",
                           evidence={"rows_with_utms": n, "fields": ["utm_source", "utm_medium", "utm_campaign", "utm_content"]},
                           source="TRACKER.V_TRACKER_TRAFFIC_ADS utm_*", rule_version=RULE_VERSION, needs_team_input=True,
                           explanation="A missing mapping is not a bad value; this stays Unchecked until the rules are written down."))
    # Loader parse issues on ad tabs
    ad_tabs = {(a.get("sheet"), a.get("tab")) for a in data.ads}
    for i in data.loader_issues:
        if (i.get("sheet"), i.get("tab")) not in ad_tabs:
            continue
        code = i.get("code") or "ISSUE"
        if code in ("END_BEFORE_LAUNCH", "AD_NAME_SHAPE", "NO_AD_NAME"):
            continue   # the row checks above already cover these with the client's spec
        out.append(Finding(client=client, check=f"NM-SHEET-{code}", grain={"sheet": i.get("sheet"), "tab": i.get("tab"), "row": i.get("row_num"), "detail": i.get("detail")},
                           window="flight", state="fail", severity="warning",
                           title={"BAD_DATE": "A date cell could not be read", "DATE_CLAMPED": "A date did not exist and was rounded", "DATE_FROM_TEXT": "A date was pulled out of a sentence",
                                  "LIVE_AFTER_END": "Buyer Status Live past the end date", "UNKNOWN_STATUS": "Unknown status value", "BAD_MONEY": "A budget cell is not a number"}.get(code, code),
                           expected="Cells parse as the loader expects.", observed=str(i.get("detail")), evidence={**i, "rows": [{"sheet": i.get("sheet"), "tab": i.get("tab"), "row": i.get("row_num")}]},
                           source="TRACKER.ISSUES", rule_version=RULE_VERSION, explanation="The loader could not read this cell; the row may be mis-dated or mis-stated."))
    complete = "ads" not in data.missing and "loader_issues" not in data.missing
    return out, {"complete": complete, "evaluated": len(data.ads), "reason": "" if complete else "ads or loader issues missing"}
