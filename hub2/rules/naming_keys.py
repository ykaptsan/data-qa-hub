"""NK: Traffic Sheet naming keys vs observed Snowflake keys, both directions, per client and platform.

Cases, each its own issue key:
  NK-SHEET-DUP        the same naming key on more than one sheet row
  NK-NO-MAPPING       a sheet row whose key has no DIM_ALL record (a mapping is required for name-matched platforms)
  NK-AMBIGUOUS        one sheet key resolves to more than one DIM_ALL key, or two observed keys collapse to one sheet key
  NK-CROSS-CLIENT     the observed key belongs to another client in DIM_ALL
  NK-MISSING-TRACKER  an observed key delivering in the window that is on no traffic sheet
  NK-NO-DELIVERY      a live, mapped sheet row with no delivery record once it is eligible (lag + verified refresh)
Raw values are kept in evidence. Matching happens only inside the platform scope (config/hub2.yaml platforms).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .. import config, lookalike
from ..findings import Finding, norm_key
from ..ingest import parse_date
from .common import alias_map, eligibility, in_scope, platform_scope, prefix_of, sheet_ref, source_refresh

RULE_VERSION = "1.1"
SRC = "TRACKER.V_TRACKER_TRAFFIC_ADS vs REPORTING_LEVEL02.DIM_ALL + V_FACTS_AD"


def delivering_pool(data, today: date, days: int) -> list[dict]:
    """Names delivering in Snowflake in the last `days` days that are on no sheet: the candidates a sheet name
    with no delivery is compared against (Yaniv, 2026-12-07: call out names that are not totally aligned)."""
    cutoff = today - timedelta(days=days)
    out, seen = [], set()
    for u in data.unsheeted:
        last = parse_date(u.get("last_delivery"))
        k = norm_key(u.get("naming_convention"))
        if last is None or last < cutoff or not k or k in seen:
            continue
        seen.add(k)
        out.append({"naming_convention": u.get("naming_convention"), "campaign": u.get("campaign"), "first_delivery": u.get("first_delivery"),
                    "last_delivery": u.get("last_delivery"), "impressions": u.get("impressions"), "cost": u.get("cost"), "sources": u.get("sources")})
    return out


def sheet_pool(data) -> list[dict]:
    """Every name on a current sheet, once, with where it sits: what a delivering-but-unsheeted name is compared against."""
    out, seen = [], set()
    for a in data.ads:
        k = norm_key(a.get("naming_key") or a.get("naming_convention"))
        if not k or k in seen:
            continue
        seen.add(k)
        out.append({"naming_convention": a.get("naming_convention"), "channel": a.get("channel"), "campaign": a.get("campaign_name"),
                    "launch_date": a.get("launch_date"), "end_date": a.get("end_date"), "buyer_status": a.get("buyer_status_raw"), **sheet_ref(a)})
    return out


def lookalikes(name: str | None, pool: list[dict]) -> list[dict]:
    """Evidence rows for the look-alike names, each with the sentence that says where it differs."""
    return [{**m, "name": m.pop("naming_convention"), "note": lookalike.describe(name, m)} for m in lookalike.find(name, pool)]


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    cfg = config.hub2()
    lag = cfg["delivery"]["lag_hours"]
    windows = cfg["delivery"].get("source_windows_days") or {}
    rev_days = cfg["delivery"].get("reverse_window_days", 30)
    out: list[Finding] = []
    evaluated = 0
    matched = 0
    platforms_done = []
    by_platform: dict[str, list[dict]] = defaultdict(list)
    for a in data.ads:
        by_platform[a.get("channel") or ""].append(a)
    facts_by_key: dict[str, list[dict]] = defaultdict(list)
    for f in data.facts_keys:
        facts_by_key[norm_key(f.get("naming_key"))].append(f)
    cross: dict[tuple, list] = {}
    pool = delivering_pool(data, today, rev_days)
    on_sheets = sheet_pool(data)

    for platform, rows in by_platform.items():
        scope = platform_scope(platform)
        if not scope:
            continue
        platforms_done.append(platform)
        # 'No delivery' is judged against the platform's primary source (first in config); the reverse
        # direction looks at every source in scope. A stale secondary feed must not block the primary.
        refresh = source_refresh(data, (scope.get("data_sources") or [])[:1], today)
        src_window = max([windows.get(s, 0) for s in scope.get("data_sources") or []] or [0])
        aliases = alias_map(client, platform)
        sheet_keys: dict[str, list[dict]] = defaultdict(list)
        for r in rows:
            k = norm_key(r.get("naming_key") or r.get("naming_convention"))
            if k:
                sheet_keys[aliases.get(k, k)].append(r)
        evaluated += len(rows)

        # 1. duplicates on the sheet
        for k, rs in sheet_keys.items():
            places = {(r.get("sheet"), r.get("tab"), r.get("row_num")) for r in rs}
            if len(places) > 1:
                out.append(Finding(client=client, check="NK-SHEET-DUP", platform=platform, campaign=rs[0].get("campaign_name") or "",
                                   grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="internal",
                                   title=f"Naming key appears on {len(places)} sheet rows",
                                   expected="One traffic-sheet row per naming key within a platform.",
                                   observed=f"{len(places)} rows carry {rs[0].get('naming_convention')}: " + "; ".join(f"{t} row {n}" for _, t, n in sorted(places, key=str)),
                                   evidence={"naming_convention_raw": sorted({r.get('naming_convention') for r in rs}), "rows": [sheet_ref(r) for r in rs]},
                                   source=SRC, rule_version=RULE_VERSION,
                                   explanation="Two sheet rows describe the same ad, so delivery would be counted against both."))

        # 2-4. sheet -> Snowflake
        for k, rs in sheet_keys.items():
            r0 = rs[0]
            fk = [f for f in facts_by_key.get(k, []) if f.get("dim_bpd_key")]
            state = r0.get("expected_state") or ""
            launch = parse_date(r0.get("launch_date"))
            base = dict(client=client, platform=platform, campaign=r0.get("campaign_name") or "", source=SRC, rule_version=RULE_VERSION)
            if not fk:
                if state in ("SCHEDULED", "PENDING_APPROVAL"):
                    st, sev, ttl = "pending", "info", "Not mapped yet (ad is scheduled, not live)"
                else:
                    st, sev, ttl = "fail", "internal", "Sheet row has no naming-convention mapping in Snowflake"
                out.append(Finding(check="NK-NO-MAPPING", grain={"platform": platform, "naming_key": k}, window="flight", state=st, severity=sev,
                                   title=ttl, expected="Every name-matched sheet row has a DIM_ALL record with the same naming convention.",
                                   observed=f"No DIM_ALL row for {r0.get('naming_convention')} (sheet state {state or 'unknown'}).",
                                   evidence={"naming_convention_raw": r0.get("naming_convention"), "naming_key": r0.get("naming_key"),
                                             "expected_state": state, "launch_date": r0.get("launch_date"), "rows": [sheet_ref(x) for x in rs]},
                                   explanation="Until the naming app has this ad, platform data for it cannot be labelled with this client and campaign.", **base))
                continue
            dim_keys = sorted({f["dim_bpd_key"] for f in fk})
            if len(dim_keys) > 1:
                out.append(Finding(check="NK-AMBIGUOUS", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="internal",
                                   title=f"Sheet key resolves to {len(dim_keys)} different Snowflake keys",
                                   expected="One DIM_ALL key per naming convention.", observed="; ".join(dim_keys),
                                   evidence={"naming_convention_raw": r0.get("naming_convention"), "dim_bpd_keys": dim_keys,
                                             "data_sources": sorted({f.get("data_source") for f in fk if f.get("data_source")}), "rows": [sheet_ref(x) for x in rs]},
                                   explanation="The same name exists twice in Snowflake with different spelling or case, so delivery may be split.", **base))
            mine = set(config.delivery_clients(client))
            other = sorted({f.get("dim_client") for f in fk if f.get("dim_client") and f.get("dim_client") not in mine})
            if other:
                for oc in other:
                    cross.setdefault((platform, oc), []).append((k, r0, rs))
            delivered = [f for f in fk if (f.get("fact_rows") or 0) > 0 and in_scope(f.get("namingconvention"), f.get("data_source"), scope)]
            if delivered:
                matched += 1
                continue
            if state != "SHOULD_BE_LIVE":
                continue
            elig, why = eligibility(launch, today, refresh, lag, src_window)
            st = "fail" if elig == "eligible" else elig
            sev = "client_visible" if st == "fail" else "info"
            lk = lookalikes(r0.get("naming_convention"), pool)
            title = {"fail": "Live and mapped, but no delivery record", "pending": "No delivery yet (inside the 48-hour lag)",
                     "unchecked": "Delivery not judged: refresh not verified"}[st]
            bs_blank = not (r0.get("buyer_status_raw") or "").strip()
            if lk and st == "fail":
                title = "Live and mapped, no delivery under its name; a look-alike name is delivering"
            elif bs_blank and st == "fail":   # Media never set Buyer Status, so the sheet cannot confirm the ad either (Yaniv, 2026-12-08)
                title = "Launched on the sheet with Buyer Status blank, and no delivery record"
            out.append(Finding(check="NK-NO-DELIVERY", grain={"platform": platform, "naming_key": k}, window="launch", state=st, severity=sev,
                               title=title,
                               expected=f"At least one V_FACTS_AD row within {max(1, round(lag / 24)) + src_window} days of launch.",
                               observed=f"0 fact rows for {r0.get('naming_convention')} (launched {r0.get('launch_date') or 'unknown'}). {why}."
                               + (f" Look-alike delivering: {lk[0]['name']} ({lk[0]['note']})." if lk else ""),
                               evidence={"naming_convention_raw": r0.get("naming_convention"), "dim_bpd_key": dim_keys[0], "launch_date": r0.get("launch_date"),
                                         "end_date": r0.get("end_date"), "traffic_direction": r0.get("traffic_direction"), "buyer_status": r0.get("buyer_status_raw"),
                                         "data_confirmation": r0.get("data_confirmation_raw"), "eligibility": why, "rows": [sheet_ref(x) for x in rs],
                                         **({"lookalikes": lk} if lk else {})},
                               refresh=refresh, explanation="The sheet says this ad is live, Snowflake has never seen it deliver."
                               + (" A nearly identical name is delivering; if it is the same ad, the two need linking." if lk else "")
                               + (" Buyer Status is blank, so the sheet cannot confirm it either: ask Media and the AM." if bs_blank and not lk else ""), **base))

    # 4b. cross-client: a handful are listed one by one; a whole sub-brand rolls up into one issue
    for (platform, oc), items in cross.items():
        if len(items) > 10:
            out.append(Finding(client=client, check="NK-CROSS-CLIENT", platform=platform, grain={"platform": platform, "dim_client": oc, "group": True}, window="flight",
                               state="fail", severity="internal", needs_team_input=True,
                               title=f"{len(items)} {platform} sheet ads are filed under '{oc}' in Snowflake",
                               expected=f"DIM_ALL.CLIENT in {config.delivery_clients(client)} for ads on this client's sheets.",
                               observed=f"DIM_ALL.CLIENT = {oc} on {len(items)} naming keys, e.g. {items[0][1].get('naming_convention')}.",
                               evidence={"dim_client": oc, "naming_conventions_raw": [it[1].get("naming_convention") for it in items[:50]], "count": len(items)},
                               source=SRC, rule_version=RULE_VERSION,
                               explanation="If this is a sub-brand on purpose, the dashboards split it from the main client; confirm with the team."))
        else:
            for k, r0, rs in items:
                out.append(Finding(client=client, check="NK-CROSS-CLIENT", platform=platform, campaign=r0.get("campaign_name") or "",
                                   grain={"platform": platform, "naming_key": k, "dim_client": oc}, window="flight", state="fail", severity="client_visible",
                                   title="Naming key is filed under another client in Snowflake",
                                   expected=f"DIM_ALL.CLIENT in {config.delivery_clients(client)}", observed=f"DIM_ALL.CLIENT = {oc}",
                                   evidence={"naming_convention_raw": r0.get("naming_convention"), "dim_clients": [oc], "rows": [sheet_ref(x) for x in rs]},
                                   source=SRC, rule_version=RULE_VERSION, explanation="Delivery for this ad would show on another client's dashboard."))

    # 5. Snowflake -> sheet (reverse), once per client: each delivering key on no sheet is attributed to ONE
    #    platform (first scope in config order whose prefixes and sources fit). Big groups roll up per campaign.
    cutoff = today - timedelta(days=rev_days)
    all_sheet = {norm_key(a.get("naming_key") or a.get("naming_convention")) for a in data.ads}
    all_alias_targets = {v for pl in by_platform for v in alias_map(client, pl).values()}
    scopes = [(name, sc) for name, sc in (cfg.get("platforms") or {}).items() if sc.get("match") == "name"]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for u in data.unsheeted:
        last = parse_date(u.get("last_delivery"))
        if last is None or last < cutoff:
            continue
        k = norm_key(u.get("naming_convention"))
        if not k or k in all_sheet or k in all_alias_targets:
            continue
        srcs = {x for x in str(u.get("sources") or "").split(",") if x}
        platform = next((name for name, sc in scopes if in_scope(u.get("naming_convention"), None, sc)
                         and (not srcs or not sc.get("data_sources") or (srcs & set(sc["data_sources"])))), None)
        if platform is None:
            continue
        groups[(platform, u.get("campaign") or "")].append(u)
    for (platform, campaign), us in groups.items():
        us.sort(key=lambda x: -(x.get("impressions") or 0))
        if len(us) > 20:
            imp = sum(int(x.get("impressions") or 0) for x in us)
            out.append(Finding(client=client, check="NK-MISSING-TRACKER", platform=platform, campaign=campaign,
                               grain={"platform": platform, "campaign": campaign, "group": True}, window="flight", state="fail", severity="internal",
                               title=f"{len(us)} {platform} ads delivering in Snowflake with no traffic-sheet row ({campaign or 'no campaign'})",
                               expected="Every delivering naming convention has a current traffic-sheet row.",
                               observed=f"{len(us)} keys, {imp:,} impressions in the last {rev_days} days, latest {max(str(x.get('last_delivery')) for x in us)}, sources {sorted({y for x in us for y in str(x.get('sources') or '').split(',') if y})}.",
                               evidence={"count": len(us), "impressions": imp, "observed_keys_raw": [x.get("naming_convention") for x in us],
                                         "first_delivery": min(str(x.get("first_delivery")) for x in us), "last_delivery": max(str(x.get("last_delivery")) for x in us)},
                               source=SRC, rule_version=RULE_VERSION,
                               explanation="A whole campaign with no sheet rows usually means the sheet that holds it is not loaded into Snowflake (see Sources)."))
            continue
        for u in us:
            k = norm_key(u.get("naming_convention"))
            lk = lookalikes(u.get("naming_convention"), on_sheets)
            out.append(Finding(client=client, check="NK-MISSING-TRACKER", platform=platform, campaign=campaign,
                               grain={"platform": platform, "observed_key": k}, window="flight", state="fail", severity="internal",
                               title="Delivering in Snowflake, on no traffic sheet" + ("; looks like a name that is on a sheet" if lk else ""),
                               expected="Every delivering naming convention has a current traffic-sheet row.",
                               observed=f"{u.get('naming_convention')}: {int(u.get('impressions') or 0):,} impressions, {u.get('first_delivery')} to {u.get('last_delivery')}, source {u.get('sources')}."
                               + (f" Look-alike on the sheet: {lk[0]['name']} ({lk[0]['note']})." if lk else ""),
                               evidence={"observed_key_raw": u.get("naming_convention"), "campaign": u.get("campaign"), "first_delivery": u.get("first_delivery"),
                                         "last_delivery": u.get("last_delivery"), "impressions": u.get("impressions"), "cost": u.get("cost"), "sources": u.get("sources"),
                                         **({"lookalikes": lk} if lk else {})},
                               source=SRC, rule_version=RULE_VERSION,
                               explanation="Either the sheet that holds this ad is not loaded into Snowflake, or the ad is named differently on it."
                               + (" A nearly identical name is on a sheet; if it is the same ad, the two need linking." if lk else "")))

    complete = bool(platforms_done) and "ads" not in data.missing and "facts_by_sheet_key" not in data.missing and "unsheeted" not in data.missing
    coverage = {"complete": complete, "evaluated": evaluated, "matched": matched, "platforms": platforms_done,
                "reason": "" if complete else "a dataset was missing: " + ", ".join(data.missing)}
    return out, coverage


def summary(data, client: str) -> dict:
    """Counts for the client page: per platform how many sheet keys match, by direction."""
    res = {}
    by_platform: dict[str, list[dict]] = defaultdict(list)
    for a in data.ads:
        by_platform[a.get("channel") or ""].append(a)
    facts_by_key: dict[str, list[dict]] = defaultdict(list)
    for f in data.facts_keys:
        facts_by_key[norm_key(f.get("naming_key"))].append(f)
    for platform, rows in by_platform.items():
        scope = platform_scope(platform)
        if not scope:
            res[platform] = {"matched": None, "note": "matched by ID, not name" if (config.platform_for(platform) or {}).get("match") == "id" else "platform not in scope"}
            continue
        keys = {norm_key(r.get("naming_key")) for r in rows if r.get("naming_key")}
        mapped = {k for k in keys if any(f.get("dim_bpd_key") for f in facts_by_key.get(k, []))}
        delivered = {k for k in mapped if any((f.get("fact_rows") or 0) > 0 for f in facts_by_key.get(k, []))}
        res[platform] = {"sheet_keys": len(keys), "mapped": len(mapped), "with_delivery": len(delivered), "sources": scope.get("data_sources")}
    return res
