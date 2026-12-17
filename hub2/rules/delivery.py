"""DL: delivery against the sheet's status, judged only after the lag and a verified refresh.

  DL-ZERO          delivery rows exist but every row has zero impressions in the window
  DL-STOPPED       a live ad whose last delivery is older than the stopped window, refresh verified
  DL-AFTER-END     delivery after the sheet end date
  DL-WHILE-PAUSED  impressions in the last 7 days while the sheet says paused or cancelled (also after the end date, until a quiet week)
  DL-DC-MISSING    live, launched past the lag, and the DS&A Data Confirmation cell is blank
  DL-BS-BLANK      delivering, launched past the lag, and the Media-owned Buyer Status cell is blank (the sheet was not updated)
Missing delivery records are NK-NO-DELIVERY (naming_keys.py); this module never double-reports them.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from .. import config
from ..findings import Finding, norm_key
from ..ingest import parse_date
from .common import eligibility, in_scope, platform_scope, sheet_ref, source_refresh
from .naming_keys import delivering_pool, lookalikes

RULE_VERSION = "1.3"
SRC = "TRACKER.V_TRACKER_TRAFFIC_ADS + REPORTING_LEVEL02.V_FACTS_AD"


def run(data, client: str, today: date) -> tuple[list[Finding], dict]:
    cfg = config.hub2()["delivery"]
    lag, stopped_days = cfg["lag_hours"], cfg["stopped_after_days"]
    windows = cfg.get("source_windows_days") or {}
    out: list[Finding] = []
    facts_by_key: dict[str, list[dict]] = defaultdict(list)
    for f in data.facts_keys:
        if f.get("dim_bpd_key"):
            facts_by_key[norm_key(f.get("naming_key"))].append(f)
    # A naming key can be on several sheet rows (flights). End-date judgements use the latest end across them,
    # and a key with a flight that should be live now is not 'after end' (Yaniv, 2026-11-24).
    flights: dict[tuple, list] = defaultdict(list)
    for r in data.ads:
        kk = norm_key(r.get("naming_key") or r.get("naming_convention"))
        if kk:
            flights[(r.get("channel") or "", kk)].append(r)
    evaluated = 0
    seen: set[str] = set()
    pool = delivering_pool(data, today, cfg.get("reverse_window_days", 30))
    for r in data.ads:
        platform = r.get("channel") or ""
        scope = platform_scope(platform)
        if not scope:
            continue
        k = norm_key(r.get("naming_key") or r.get("naming_convention"))
        if not k or (platform, k) in seen:
            continue
        seen.add((platform, k))
        evaluated += 1
        state = r.get("expected_state") or ""
        launch, end = parse_date(r.get("launch_date")), parse_date(r.get("end_date"))
        rows_k = flights.get((platform, k), [r])
        ends = [parse_date(x.get("end_date")) for x in rows_k if parse_date(x.get("end_date"))]
        latest_end = max(ends) if ends else None
        live_flight = any((x.get("expected_state") or "") == "SHOULD_BE_LIVE" for x in rows_k)
        # The TRACKER view turns a paused row into ENDED the day after its end date; the sheet's own instruction says whether
        # Media asked for a pause or cancel, and that is what the delivery is judged against.
        asked_to_stop = (r.get("traffic_direction") or "").strip().upper() in ("PAUSE", "CANCEL", "STOP")
        paused = state in ("PAUSED", "CANCELLED", "CANCELED", "STOPPED") or (state == "ENDED" and asked_to_stop)
        fk = [f for f in facts_by_key.get(k, []) if in_scope(f.get("namingconvention"), f.get("data_source"), scope) or not f.get("fact_rows")]
        delivered = [f for f in fk if (f.get("fact_rows") or 0) > 0]
        srcs = sorted({f.get("data_source") for f in delivered if f.get("data_source")}) or (scope.get("data_sources") or [])
        refresh = source_refresh(data, srcs, today)
        src_window = max([windows.get(s, 0) for s in srcs] or [0])
        base = dict(client=client, platform=platform, campaign=r.get("campaign_name") or "", source=SRC, rule_version=RULE_VERSION, refresh=refresh)
        ev = {"naming_convention_raw": r.get("naming_convention"), "launch_date": r.get("launch_date"), "end_date": r.get("end_date"),
              "traffic_direction": r.get("traffic_direction"), "buyer_status": r.get("buyer_status_raw"), "data_confirmation": r.get("data_confirmation_raw"),
              "rows": [sheet_ref(r)]}
        if delivered:
            last = max((parse_date(f.get("last_date")) or date.min) for f in delivered)
            first = min((parse_date(f.get("first_date")) or date.max) for f in delivered)
            imp = sum(f.get("impressions") or 0 for f in delivered)
            imp7 = sum(f.get("impressions_last_7d") or 0 for f in delivered)
            ev.update({"first_delivery": first.isoformat(), "last_delivery": last.isoformat(), "impressions": imp, "impressions_last_7d": imp7,
                       "data_sources": srcs, "fact_rows": sum(f.get("fact_rows") or 0 for f in delivered)})
            if imp == 0:
                out.append(Finding(check="DL-ZERO", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="internal",
                                   title="Delivery rows exist, but every one has zero impressions",
                                   expected="Impressions above zero on at least one day since launch.",
                                   observed=f"{ev['fact_rows']} rows from {first} to {last}, all with 0 impressions.", evidence=ev,
                                   explanation="The feed knows the ad but reports no impressions. This is not the same as a missing record.", **base))
            elif state == "SHOULD_BE_LIVE":
                cutoff = today - timedelta(days=stopped_days + src_window)
                elig, why = eligibility(launch, today, refresh, lag, src_window)
                covered = parse_date(refresh.get("last_date")) if refresh.get("verified") else None
                if elig == "eligible" and (covered is None or covered < cutoff):
                    elig, why = "unchecked", f"refresh covers through {refresh.get('last_date')}, not yet the stopped-window cutoff {cutoff.isoformat()}"
                if elig == "eligible" and last < cutoff:
                    lk = lookalikes(r.get("naming_convention"), pool)
                    out.append(Finding(check="DL-STOPPED", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="client_visible",
                                       title=f"Live on the sheet, nothing delivered since {last.isoformat()}" + ("; a look-alike name is delivering" if lk else ""),
                                       expected=f"Delivery within the last {stopped_days} days (plus {src_window} days of source lag) while the sheet says live.",
                                       observed=f"Last delivery {last.isoformat()}, {imp:,} impressions in flight, refresh covers through {refresh.get('last_date')}."
                                       + (f" Look-alike delivering: {lk[0]['name']} ({lk[0]['note']})." if lk else ""),
                                       evidence={**ev, "eligibility": why, **({"lookalikes": lk} if lk else {})},
                                       explanation="The sheet still has this ad live, but the platform stopped sending data."
                                       + (" A nearly identical name took over; if it is the same ad renamed, the two need linking." if lk else ""), **base))
                elif elig == "unchecked":
                    out.append(Finding(check="DL-STOPPED", grain={"platform": platform, "naming_key": k}, window="flight", state="unchecked", severity="info",
                                       title="Stopped-delivery check not judged: refresh not verified", expected="A verified source refresh covering the stopped window.",
                                       observed=why, evidence={**ev, "eligibility": why}, explanation="Freshness is tracked separately; this is not a delivery finding.", **base))
            elif paused and imp7 > 0:
                # A pause request stays a pause request after the end date: the flag keeps its key (notes, Violet's verdict)
                # until 7 days go by with no impressions, instead of resetting to pass the day the row turns ENDED (Yaniv, 2026-12-17).
                past_end = state == "ENDED" and latest_end is not None
                out.append(Finding(check="DL-WHILE-PAUSED", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="client_visible",
                                   title="Paused or cancelled on the sheet, still delivering",
                                   expected="No impressions in the last 7 days.",
                                   observed=f"{imp7:,} impressions in the last 7 days, latest {last.isoformat()}."
                                   + (f" The sheet end date {latest_end.isoformat()} has passed; this stays open until a week goes by with no impressions." if past_end else ""),
                                   evidence={**ev, **({"latest_end_date": latest_end.isoformat()} if past_end else {})},
                                   explanation="Either the platform was not paused, or the sheet status is out of date.", **base))
            after_end = latest_end and last > latest_end + timedelta(days=src_window) and not (live_flight and state != "SHOULD_BE_LIVE")
            if after_end and state in ("ENDED", "SHOULD_BE_LIVE") and not (paused and imp7 > 0):
                out.append(Finding(check="DL-AFTER-END", grain={"platform": platform, "naming_key": k}, window="flight", state="fail",
                                   severity="client_visible" if imp7 >= 100 else "warning",
                                   title="Delivering after the sheet end date",
                                   expected=f"No delivery after {latest_end.isoformat()}" + (f" (latest of {len(rows_k)} flights on the sheet)." if len(rows_k) > 1 else "."),
                                   observed=f"Last delivery {last.isoformat()}, {imp7:,} impressions in the last 7 days.",
                                   evidence={**ev, "flights": len(rows_k), "latest_end_date": latest_end.isoformat()}, explanation="Spend past the end date is the client's money; small trickles are stragglers.", **base))
        # Buyer Status (Media owned) blank on a launched row that is delivering: the sheet was not updated, so it cannot be
        # trusted for this ad until Media fills it in (Yaniv, 2026-12-08). Without delivery the no-delivery flag asks instead.
        # Every sheet row for the key counts (the same ad is often trafficked on several rows or tabs), not only the first.
        bs_rows = [x for x in rows_k if (x.get("expected_state") or "") == "SHOULD_BE_LIVE" and not (x.get("buyer_status_raw") or "").strip()
                   and parse_date(x.get("launch_date")) and parse_date(x.get("launch_date")) <= today - timedelta(days=max(1, round(lag / 24)))]
        if delivered and bs_rows:
            x0 = bs_rows[0]
            out.append(Finding(check="DL-BS-BLANK", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="internal",
                               title="Delivering, but Buyer Status on the sheet is blank",
                               expected="Media sets Buyer Status (Live, Paused, Ended, ...) when the ad launches.",
                               observed=f"Launched {x0.get('launch_date')}, delivering since {ev.get('first_delivery')} ({ev.get('impressions_last_7d') or 0:,} impressions in the last 7 days); "
                                        f"Buyer Status empty on {len(bs_rows)} sheet row{'s' if len(bs_rows) != 1 else ''}.",
                               evidence={**ev, "launch_date": x0.get("launch_date"), "end_date": x0.get("end_date"), "buyer_status": None, "rows": [sheet_ref(x) for x in bs_rows]},
                               explanation="The data shows the ad running; the traffic sheet does not say so. Media needs to update the sheet.", **base))
        # Data Confirmation (DS&A owned) on launched rows
        if state in ("SHOULD_BE_LIVE", "PAUSED") and launch and launch <= today - timedelta(days=max(1, round(lag / 24))) and not (r.get("data_confirmation_raw") or "").strip():
            out.append(Finding(check="DL-DC-MISSING", grain={"platform": platform, "naming_key": k}, window="flight", state="fail", severity="internal",
                               title="Launched, Data Confirmation is blank",
                               expected="DS&A marks Data Flowing or Troubleshooting within 48 hours of launch.",
                               observed=f"Launched {launch.isoformat()}, Data Confirmation empty; buyer status {r.get('buyer_status_raw') or 'blank'}.",
                               evidence=ev, explanation="DS&A has not confirmed data for this ad yet. Separate from whether delivery exists.", **base))
    complete = "ads" not in data.missing and "facts_by_sheet_key" not in data.missing and bool(data.facts_refresh)
    return out, {"complete": complete, "evaluated": evaluated, "reason": "" if complete else "ads, facts or refresh evidence missing"}
