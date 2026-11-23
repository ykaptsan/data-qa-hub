"""Checks engine.

Every function takes plain dict rows (lower-case keys, as returned by
hub.snowflake_client.query) and returns a list of Flag. No I/O here, so the
whole module is testable against fixtures.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from .flags import Flag, fmt_date, fmt_int

LAUNCHED_STATES = {"SHOULD_BE_LIVE", "ENDED", "PAUSED"}
DONE_WORDS = re.compile(r"\b(has been done|this has been done|done on|added on|fixed|resolved|completed)\b", re.I)


def _d(v):
    """Coerce a date-like value to date, else None."""
    if v is None or v == "":
        return None
    if isinstance(v, date):
        return v
    try:
        y, m, d = str(v)[:10].split("-")
        return date(int(y), int(m), int(d))
    except Exception:
        return None


# ---------------------------------------------------------------- sheet rows

def _adtype_compatible(implied: str, ad_type: str) -> bool:
    """The sheet's Ad Type column uses its own words ("Static Banner", ":15 Video",
    "Animated Ads (GIF)"). Compare by family, not by exact text."""
    i, a = implied.lower(), ad_type.lower()
    if "social display" in a:   # a format any Meta ad can take
        return i in ("static", "animation", "carousel", "video", "banner", "social display")
    if i == "banner":           # Display_ on the sheets covers static and animated
        return any(w in a for w in ("banner", "static", "animat", "image", "display", "gif"))
    if i == "pause ad":
        return "pause" in a or "static" in a
    if i == "static":
        return "animat" not in a and any(w in a for w in ("static", "banner", "image"))
    if i == "animation":
        return "animat" in a or "gif" in a
    if i == "video":
        return "video" in a
    if i == "carousel":
        return "carousel" in a
    if i == "rich media":
        return any(w in a for w in ("rich", "expandable", "map"))
    if i == "audio":
        return "audio" in a
    if i == "boosted post":
        return "boost" in a
    if i == "social display":
        return "social" in a or "banner" in a
    return i == a


# Row-level kinds that read as one problem per tab, not one per row.
GROUPABLE = {
    "NC_POSITION_COUNT": lambda f: ("parts", f.evidence.get("parts")),
    "AD_TYPE_MISMATCH": lambda f: ("adtype", f.evidence.get("ad_type"), (f.evidence.get("naming_convention") or "").split("_")[0]),
    "DATA_CONFIRMATION_BLANK": lambda f: ("dc",),
    "NC_EMPTY_POSITION": lambda f: ("empty",),
    "NC_MISSING": lambda f: ("ncm",),
    "STATUS_CONFLICT": lambda f: ("conflict",),
    "END_BEFORE_LAUNCH": lambda f: ("ebl",),
    # pipeline: ads of one campaign/channel that stop at the same stage
    "STOPS_AT_DIM_ALL": lambda f: ("stage", f.campaign, f.channel),
    "STOPS_AT_FACTS": lambda f: ("stage", f.campaign, f.channel),
    "STOPS_AT_PLACEMENT": lambda f: ("stage", f.campaign, f.channel),
    "STOPS_AT_THIRDBASE": lambda f: ("stage", f.campaign, f.channel),
}
STAGE_GROUP_TITLES = {
    "STOPS_AT_DIM_ALL": "are live on the sheet but missing from the reporting dimensions",
    "STOPS_AT_FACTS": "have no data behind the Sisense dashboards",
    "STOPS_AT_PLACEMENT": "are missing from Sisense's placement table",
    "STOPS_AT_THIRDBASE": "are on the Sisense dashboards but missing from the view Violet reads",
}


def group_row_flags(flags: list[Flag], min_rows: int = 3) -> list[Flag]:
    """Collapse row flags of the same kind on the same sheet tab into one flag
    that lists the ads. Loader (SHEET_*) flags group by code as well."""
    buckets: dict[tuple, list[Flag]] = defaultdict(list)
    out: list[Flag] = []
    for f in flags:
        if f.kind in GROUPABLE:
            key = (f.client, f.kind, f.sheet, f.tab) + GROUPABLE[f.kind](f)
        elif f.kind.startswith("SHEET_"):
            key = (f.client, f.kind, f.sheet, f.tab)
        else:
            out.append(f)
            continue
        buckets[key].append(f)
    for key, rows in buckets.items():
        if len(rows) < min_rows:
            out.extend(rows)
            continue
        f0 = rows[0]
        n = len(rows)
        tab = f0.tab or f0.sheet
        names = [f.evidence.get("naming_convention") or (f.items[0] if f.items else None) or f"row {f.row}" for f in rows]
        if f0.kind in STAGE_GROUP_TITLES:
            what = " ".join(x for x in (f0.campaign, (f0.channel or "").lower()) if x) or f0.client
            title = f"{n} {what} ads {STAGE_GROUP_TITLES[f0.kind]}"
            why = f"{n} ads of this campaign stop at the same place. First one: {f0.why}"
        elif f0.kind == "NC_POSITION_COUNT":
            title = f"{n} ads on {tab} have {f0.evidence.get('parts')} parts" + f0.title.split(" parts", 1)[1]
            why = f"All {n} names on this tab split into {f0.evidence.get('parts')} parts, e.g. {names[0]}. The dashboards split names by underscore, so an extra or missing part shifts every field after it. If this tab's shape is intended, the spec in config/naming_specs.yaml should say so."
        elif f0.kind == "AD_TYPE_MISMATCH":
            title = f"{n} ads on {tab} say {f0.evidence.get('ad_type')} but are named {names[0].split('_')[0]}"
            why = f"The Ad Type column says {f0.evidence.get('ad_type')} on {n} rows whose names start with {names[0].split('_')[0]}, e.g. {names[0]}. One of the two is wrong, and the dashboard groups by the name."
        elif f0.kind == "DATA_CONFIRMATION_BLANK":
            oldest = min(f.evidence.get("launch_date") or "" for f in rows)
            title = f"{n} launched ads on {tab} have no Data Confirmation yet"
            why = f"{n} rows on this tab are launched (earliest {fmt_date(oldest)}) and the Data Confirmation cell is blank. The data team should mark each Data Flowing or Troubleshooting."
        elif f0.kind == "NC_MISSING":
            title = f"{n} live rows on {tab} have no naming convention"
            why = f"{n} rows on this tab are marked live with an empty Naming Convention cell, so nothing can match them to delivery data. First: {rows[0].why}"
            names = [f"row {f.row}: {f.evidence.get('creative_name') or f.campaign or '(no creative name)'}" for f in rows]
        elif f0.kind == "STATUS_CONFLICT":
            title = f"{n} ads on {tab}: buyer says Live, data team says Data Ended"
            why = f"On {n} rows of this tab the two status columns disagree, e.g. {names[0]}. Either the ads still run and reporting should continue, or the buyer status is out of date."
        elif f0.kind == "END_BEFORE_LAUNCH":
            title = f"{n} ads on {tab} have an end date before their launch date"
            why = f"e.g. {rows[0].why} The same slip on {n} rows usually means one copied cell."
        elif f0.kind == "NC_EMPTY_POSITION":
            title = f"{n} names on {tab} have an empty slot"
            why = f"{n} naming conventions on this tab have two underscores in a row, e.g. {names[0]}. Every position should hold a value or NA."
        else:  # loader issues
            title = f"{n} rows on {tab}: {f0.title[0].lower() + f0.title[1:]}"
            names = [f"row {f.row}: {f.why}" for f in rows]
            why = f"The sheet loader raised the same issue on {n} rows of this tab. First one: {rows[0].why}"
        out.append(Flag(client=f0.client, layer=f0.layer, kind=f0.kind, severity=f0.severity, title=title, why=why,
                        campaign=f0.campaign if len({f.campaign for f in rows}) == 1 else "",
                        channel=f0.channel if len({f.channel for f in rows}) == 1 else "",
                        stage=f0.stage, sheet=f0.sheet, tab=f0.tab, items=names,
                        evidence={"count": n, "rows": [f.row for f in rows], **{k: v for k, v in f0.evidence.items() if k != "naming_convention"}}))
    return out


def check_ad_rows(rows: list[dict], specs: dict, client_spec: dict, today: date | None = None) -> list[Flag]:
    """Reconciliation-layer checks that need only the traffic sheet row."""
    today = today or date.today()
    out: list[Flag] = []
    for r in rows:
        client = r.get("client", "")
        spec = specs.get(client_spec.get(client, ""), {})
        base = dict(client=client, campaign=r.get("campaign_name") or "", channel=r.get("channel") or "",
                    sheet=r.get("sheet") or "", tab=r.get("tab") or "", row=r.get("row_num"))
        nc = (r.get("naming_convention") or "").strip()
        ad_type = (r.get("ad_type") or "").strip()
        bs = (r.get("buyer_status_raw") or "").strip()
        dc = (r.get("data_confirmation_raw") or "").strip()
        state = r.get("expected_state") or ""
        launch, end = _d(r.get("launch_date")), _d(r.get("end_date"))
        notes = r.get("notes") or ""

        # Naming convention shape
        if nc:
            parts = nc.split("_")
            if "" in parts:
                out.append(Flag(layer="reconciliation", kind="NC_EMPTY_POSITION", severity="internal",
                                title="A naming convention has an empty slot",
                                why=f"{nc} has two underscores in a row, so one position is blank. Every position should hold a value or NA.",
                                evidence={"naming_convention": nc}, **base))
            elif spec.get("positions") and len(parts) not in spec["positions"]:
                out.append(Flag(layer="reconciliation", kind="NC_POSITION_COUNT", severity="internal",
                                title=f"Naming convention has {len(parts)} parts, this client uses {' or '.join(map(str, spec['positions']))}",
                                why=f"{nc}. The dashboards split names by underscore, so an extra or missing part shifts every field after it.",
                                evidence={"naming_convention": nc, "parts": len(parts)}, **base))
            prefix = parts[0]
            implied = (spec.get("prefix_adtype") or {}).get(prefix)
            if implied and ad_type and not _adtype_compatible(implied, ad_type):
                out.append(Flag(layer="reconciliation", kind="AD_TYPE_MISMATCH", severity="internal",
                                title=f"Ad type says {ad_type} but the name starts with {prefix}",
                                why=f"{nc} is named as {implied.lower()} and the Ad Type column says {ad_type}. One of them is wrong, and the dashboard will group it by the name.",
                                evidence={"naming_convention": nc, "ad_type": ad_type}, **base))
        elif state == "SHOULD_BE_LIVE":
            out.append(Flag(layer="reconciliation", kind="NC_MISSING", severity="internal",
                            title=f"A live row on {r.get('tab') or r.get('sheet')} has no naming convention",
                            why=f"Row {r.get('row_num')} ({r.get('creative_name') or r.get('campaign_name') or 'no creative name'}) is marked live but the Naming Convention cell is empty, so nothing can match it to delivery data.",
                            evidence={"creative_name": r.get("creative_name")}, **base))

        # Data Confirmation (DS&A owned)
        if state in LAUNCHED_STATES and launch and launch <= today and not dc:
            days = (today - launch).days
            out.append(Flag(layer="reconciliation", kind="DATA_CONFIRMATION_BLANK", severity="internal",
                            title=f"Launched {days} days ago, data not yet confirmed",
                            why=f"Launch date {fmt_date(launch)}, Data Confirmation is blank. The data team should mark it Data Flowing or Troubleshooting.",
                            evidence={"launch_date": str(launch), "naming_convention": nc or r.get("creative_name") or f"row {r.get('row_num')}"}, **base))
        if dc.lower() == "troubleshooting" and DONE_WORDS.search(notes):
            out.append(Flag(layer="reconciliation", kind="STATUS_STALE", severity="warning",
                            title="Still marked Troubleshooting, but the note says it's done",
                            why=f"Note reads: \"{notes.strip()[:140]}\". If the fix landed, Data Confirmation should move to Data Flowing.",
                            evidence={"notes": notes}, **base))
        if bs.lower() == "live" and dc.lower() == "data ended":
            out.append(Flag(layer="reconciliation", kind="STATUS_CONFLICT", severity="internal",
                            title="Buyer says Live, data team says Data Ended",
                            why=f"{nc or r.get('creative_name') or 'This row'}: the two status columns disagree. Either the ad is still running and reporting should continue, or the buyer status is out of date.",
                            evidence={"naming_convention": nc or r.get("creative_name") or f"row {r.get('row_num')}"}, **base))

        # Dates: zero tolerance
        if launch and end and end < launch:
            out.append(Flag(layer="reconciliation", kind="END_BEFORE_LAUNCH", severity="internal",
                            title="End date is before launch date",
                            why=f"{nc or r.get('creative_name') or 'This row'}: launch {launch.isoformat()}, end {end.isoformat()}." + (" Looks like a year typo." if end.year < launch.year else ""),
                            evidence={"naming_convention": nc or r.get("creative_name") or f"row {r.get('row_num')}", "launch_date": str(launch), "end_date": str(end)}, **base))

        # UTMs
        url = r.get("landing_url") or ""
        if "utm_campaign=&" in url or url.rstrip().endswith("utm_campaign="):
            out.append(Flag(layer="reconciliation", kind="UTM_EMPTY", severity="client_visible",
                            title="Landing page URL has an empty utm_campaign",
                            why="Traffic from this ad will land in analytics with no campaign, so it won't roll up to the client's campaign totals.",
                            evidence={"landing_url": url}, **base))
        allowed = (spec.get("utm_medium_allowed") or {}).get((r.get("utm_source") or "").lower())
        if allowed and r.get("utm_medium") and r["utm_medium"].lower() not in allowed:
            out.append(Flag(layer="reconciliation", kind="UTM_MEDIUM_OFF_PATTERN", severity="warning",
                            title=f"utm_medium is '{r['utm_medium']}', the rest of this client uses '{allowed[0]}'",
                            why="Analytics splits these into two mediums, so this ad's sessions won't sit with the others.",
                            evidence={"utm_source": r.get("utm_source"), "utm_medium": r.get("utm_medium")}, **base))
    return out


# ------------------------------------------------------------ loader issues

LOADER_CODES = {
    "BAD_DATE": ("warning", "A date cell couldn't be read"),
    "END_BEFORE_LAUNCH": ("internal", "End date is before launch date"),
    "BAD_MONEY": ("warning", "A budget cell isn't a number"),
    "AD_NAME_SHAPE": ("internal", "Naming convention has the wrong number of parts"),
    "NO_AD_NAME": ("internal", "A row has no usable naming convention"),
    "DATE_CLAMPED": ("warning", "A date didn't exist and was rounded"),
    "DATE_FROM_TEXT": ("warning", "A date was pulled out of a sentence"),
    "LIVE_AFTER_END": ("warning", "Buyer status Live past the end date"),
}


LOADER_DUPLICATES = {   # loader code -> the hub's own check that already covers the same row
    "SHEET_END_BEFORE_LAUNCH": "END_BEFORE_LAUNCH",
    "SHEET_AD_NAME_SHAPE": "NC_POSITION_COUNT",
}


def drop_loader_duplicates(flags: list[Flag]) -> list[Flag]:
    """The loader and the hub both check dates and name shape; keep the hub's flag, which knows the client's spec."""
    covered = {(f.client, f.sheet, f.tab, f.row, f.kind) for f in flags if f.kind in LOADER_DUPLICATES.values()}
    return [f for f in flags
            if f.kind not in LOADER_DUPLICATES or (f.client, f.sheet, f.tab, f.row, LOADER_DUPLICATES[f.kind]) not in covered]


def check_loader_issues(issues: list[dict], ad_tabs: set | None = None) -> list[Flag]:
    """ad_tabs: {(client, tab)} that hold ad rows. Issues on other tabs (change logs, billing,
    campaign trackers) are the loader's business, not the hub's, and are skipped."""
    out = []
    for i in issues:
        if ad_tabs is not None and (i["client"], i.get("tab")) not in ad_tabs:
            continue
        sev, title = LOADER_CODES.get(i["code"], ("warning", i["code"].replace("_", " ").capitalize()))
        out.append(Flag(client=i["client"], layer="reconciliation", kind=f"SHEET_{i['code']}", severity=sev,
                        title=title, why=i["detail"], sheet=i.get("sheet") or "", tab=i.get("tab") or "",
                        row=i.get("row_num"), stage="sheet"))
    return out


# ------------------------------------------------------------------- gaps

TRICKLE_IMPRESSIONS = 100   # fewer than this after the end date is a straggler, not spend

GAP_TEXT = {  # severity, predicate (follows the ad's name)
    "SHOULD_BE_LIVE_NOT_DELIVERING": ("client_visible", "is live on the sheet but has nothing in the dashboard data"),
    "DELIVERING_AFTER_END": ("client_visible", "is still delivering after its end date"),
    "DELIVERED_PAST_END": ("warning", "delivered past its end date, but has stopped now"),
    "DELIVERING_WHILE_STOPPED": ("client_visible", "is paused or cancelled on the sheet but still delivering"),
    "ENDED_NEVER_DELIVERED": ("internal", "ended on the sheet without ever delivering"),
    "NO_AD_NAME": ("internal", "has no naming convention to match on"),
    "NOT_MATCHABLE_BY_NAME": ("warning", "is matched by ID, not name"),
}

CHANNEL_WORD = {"SOCIAL": "social", "DISPLAY": "display", "VIDEO": "video", "OTT_CTV": "CTV", "AUDIO": "audio",
                "RICH_MEDIA": "rich media", "SEARCH": "search", "YOUTUBE": "YouTube", "NATIVE": "native"}
GROUP_MIN = 3


def check_gaps(gaps: list[dict]) -> list[Flag]:
    """Turn delivery gaps into flags, grouping ads that broke the same way.

    If three or more ads in one client/campaign/channel family share a gap
    and the same last-delivery date, that is one event (a source stopped),
    not N separate problems. The group lists the ads it covers.
    """
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    for g in gaps:
        if not g.get("gap") or g["gap"] == "NOT_MATCHABLE_BY_NAME":
            continue
        key = (g["client"], g.get("campaign_name") or "", g.get("channel_family") or "", g["gap"], str(g.get("last_delivery") or "never"))
        buckets[key].append(g)

    out: list[Flag] = []
    for (client, campaign, fam, gap, last), rows in buckets.items():
        sev, pred = GAP_TEXT.get(gap, ("warning", gap.lower().replace("_", " ")))
        stage = "dashboard" if gap.startswith("SHOULD_BE_LIVE") else "sheet"
        chan = CHANNEL_WORD.get(fam, fam.lower().replace("_", " "))
        if len(rows) >= GROUP_MIN:
            names = [r.get("naming_convention") or r.get("creative_name") or "" for r in rows]
            n = len(rows)
            last7 = sum(int(r.get("impressions_last_7d") or 0) for r in rows)
            if gap == "DELIVERING_WHILE_STOPPED":
                states = sorted({str(r.get("expected_state") or "").lower() for r in rows} - {""})
                t = f"{n} {campaign} {chan} ads are {' or '.join(states) or 'stopped'} on the sheet but still delivering"
                why = (f"The sheet has these {n} {chan} ads {' or '.join(states) or 'stopped'}, yet they had {fmt_int(last7)} impressions in the last 7 days, "
                       f"the latest on {fmt_date(last)}. Either the platform wasn't paused, or the sheet status is out of date.")
            elif gap == "DELIVERING_AFTER_END":
                after = sum(int(r.get("impressions_after_end") or 0) for r in rows)
                if after < TRICKLE_IMPRESSIONS:
                    sev = "warning"
                t = f"{n} {campaign} {chan} ads are still delivering after their end date" if after >= TRICKLE_IMPRESSIONS else f"{n} {campaign} {chan} ads trickled {fmt_int(after)} impressions after their end date"
                why = (f"These {n} {chan} ads ended on the sheet (latest end {fmt_date(max(str(r.get('end_date') or '') for r in rows))}) "
                       f"but have {fmt_int(after)} impressions after that, the latest on {fmt_date(last)}. Spend past the end date is the client's money.")
            elif last == "never":
                why = (f"{n} {chan} ads for {campaign} are marked live on the sheet "
                       f"and none has a single delivery row. Launch dates run from {fmt_date(min(r.get('launch_date') for r in rows))}. "
                       "Either they never trafficked, or the names on the sheet don't match the platform.")
                t = f"{n} {campaign} {chan} ads have never delivered"
            else:
                why = (f"{n} {chan} ads for {campaign} all stopped on {fmt_date(last)} "
                       f"while the sheet still has them live. One stop date across all of them points at the source feed, not the ads.")
                t = f"Nothing from {campaign} {chan} since {fmt_date(last)}"
            out.append(Flag(client=client, layer="pipeline", kind=f"GROUP_{gap}", severity=sev, title=t, why=why,
                            campaign=campaign, channel=fam, stage=stage, items=names,
                            evidence={"count": len(rows), "last_delivery": last,
                                      "impressions_in_flight": sum(int(r.get("impressions_in_flight") or 0) for r in rows),
                                      "impressions_last_7d": last7,
                                      "datasources": sorted({r.get("datasources") or "" for r in rows} - {""})}))
            continue
        for r in rows:
            name = r.get("naming_convention") or r.get("creative_name") or "(no name)"
            if gap == "SHOULD_BE_LIVE_NOT_DELIVERING":
                if r.get("last_delivery"):
                    why = (f"{name} delivered until {fmt_date(r['last_delivery'])} ({fmt_int(r.get('impressions_in_flight'))} impressions in flight), "
                           f"then stopped. The sheet says it runs to {fmt_date(r.get('end_date'))}. Data as of {fmt_date(r.get('data_as_of'))}.")
                else:
                    why = (f"{name} launched {fmt_date(r.get('launch_date'))} per the sheet and has no delivery rows at all "
                           f"as of {fmt_date(r.get('data_as_of'))}. Check the platform name against the sheet.")
            elif gap in ("DELIVERING_AFTER_END", "DELIVERED_PAST_END"):
                why = (f"{name} ended {fmt_date(r.get('end_date'))} on the sheet but has {fmt_int(r.get('impressions_after_end'))} impressions after that date, "
                       f"last on {fmt_date(r.get('last_delivery'))}. Buyer status: {r.get('buyer_status_raw') or '—'}; data team: {r.get('data_confirmation_raw') or '—'}.")
            elif gap == "DELIVERING_WHILE_STOPPED":
                why = (f"{name} is {str(r.get('expected_state')).lower()} on the sheet and still had {fmt_int(r.get('impressions_last_7d'))} impressions in the last week.")
            else:
                why = f"{name} {pred}."
            short = r.get("creative_name") or (name.split("_")[6] if name.count("_") >= 6 else name)
            row_sev = sev
            row_pred = pred
            if gap == "SHOULD_BE_LIVE_NOT_DELIVERING" and r.get("last_delivery"):
                row_pred = f"stopped delivering on {fmt_date(r['last_delivery'])}, the sheet still has it live"
            elif gap in ("DELIVERING_AFTER_END", "DELIVERED_PAST_END") and int(r.get("impressions_after_end") or 0) < TRICKLE_IMPRESSIONS:
                row_sev = "warning"
                row_pred = f"trickled {fmt_int(r.get('impressions_after_end'))} impressions after its end date"
            dc = (r.get("data_confirmation_raw") or "").strip().lower()
            if sev == "client_visible" and dc == "troubleshooting":
                row_sev = "internal"   # the data team already knows; it's being worked
            t = f"{short} ({chan}) {row_pred}"
            if sev == "client_visible" and dc == "troubleshooting":
                t += ", already in troubleshooting"
            out.append(Flag(client=client, layer="pipeline", kind=gap, severity=row_sev,
                            title=t, why=why,
                            campaign=campaign, channel=fam, stage=stage, sheet=r.get("sheet") or "", tab=r.get("tab") or "",
                            row=r.get("row_num"), items=[name],
                            evidence={k: (str(v) if v is not None else None) for k, v in r.items()
                                      if k in ("launch_date", "end_date", "first_delivery", "last_delivery", "data_as_of",
                                               "impressions_in_flight", "impressions_last_7d", "impressions_after_end",
                                               "gross_in_flight", "buyer_status_raw", "data_confirmation_raw", "datasources")}))
    return out


# ------------------------------------------------------- reverse direction

def check_unsheeted(rows: list[dict], client_map: dict[str, str], min_group: int = 3) -> list[Flag]:
    """sql/unsheeted.sql: names delivering in V_FACTS_AD that are on NO traffic sheet.
    client_map: DIM_ALL client name -> hub client (config/sources.yaml delivery_client).
    Rows for clients the hub doesn't track are skipped by the caller."""
    buckets: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        client = client_map.get(r.get("client") or "", r.get("client") or "")
        buckets[(client, r.get("campaign") or "")].append(r)
    out: list[Flag] = []
    for (client, campaign), rs in buckets.items():
        rs.sort(key=lambda r: -(r.get("impressions") or 0))
        names = [r.get("naming_convention") or "" for r in rs]
        imp = sum(int(r.get("impressions") or 0) for r in rs)
        last = max(str(r.get("last_delivery") or "") for r in rs)
        srcs = sorted({s for r in rs for s in str(r.get("sources") or "").split(",") if s})
        if len(rs) >= min_group:
            out.append(Flag(client=client, layer="pipeline", kind="GROUP_UNSHEETED", severity="internal", stage="sheet",
                            title=f"{len(rs)} {campaign or 'unknown campaign'} ads are delivering but are on no traffic sheet",
                            why=(f"{len(rs)} names under {campaign or 'this campaign'} have {fmt_int(imp)} impressions in the last 30 days "
                                 f"(latest {fmt_date(last)}, source {', '.join(srcs) or 'unknown'}) and none of them is on a current traffic sheet. "
                                 "Either the sheet that holds them isn't loaded into Snowflake yet, or they are named differently on it."),
                            campaign=campaign, items=names,
                            evidence={"count": len(rs), "impressions_30d": imp, "last_delivery": last, "datasources": srcs}))
        else:
            for r in rs:
                name = r.get("naming_convention") or "(no name)"
                short = name.split("_")[6] if name.count("_") >= 6 else name
                out.append(Flag(client=client, layer="pipeline", kind="UNSHEETED", severity="internal", stage="sheet",
                                title=f"{short} ({campaign or 'unknown campaign'}) is delivering but is on no traffic sheet",
                                why=(f"{name} has {fmt_int(r.get('impressions'))} impressions since {fmt_date(r.get('first_delivery'))}, "
                                     f"latest {fmt_date(r.get('last_delivery'))}, source {r.get('sources') or 'unknown'}, and no current sheet row matches it."),
                                campaign=campaign, items=[name],
                                evidence={k: r.get(k) for k in ("first_delivery", "last_delivery", "impressions", "cost", "sources")}))
    return out


# ---------------------------------------------------------------- pipeline

STAGE_ORDER = ["sheet", "ncwa", "dim_all", "facts", "placement", "dashboard"]


def stage_counts(stages: list[dict]) -> dict[str, dict]:
    """Per client: how many expected-live ads reach each stage."""
    out: dict[str, dict] = {}
    for s in stages:
        c = out.setdefault(s["client"], {"sheet": 0, "dim_all": 0, "facts": 0, "placement": 0, "dashboard": 0, "fresh": 0})
        c["sheet"] += 1
        c["dim_all"] += bool(s.get("in_dim_all"))
        c["facts"] += bool(s.get("in_facts"))
        c["placement"] += bool(s.get("in_placement"))
        c["dashboard"] += bool(s.get("in_dashboard_view"))
        c["fresh"] += bool(s.get("fresh"))
    return out


def check_stages(stages: list[dict], signed_off: bool) -> list[Flag]:
    """Flags for ads that stop before the dashboard. Internal until the table map is signed off."""
    out = []
    sev = "internal" if signed_off else "warning"
    seen: set[tuple] = set()
    for s in stages:
        name = s.get("naming_convention") or ""
        if (s["client"], name) in seen:
            continue
        seen.add((s["client"], name))
        base = dict(client=s["client"], campaign=s.get("campaign_name") or "", channel=s.get("channel_family") or "",
                    tab=s.get("tab") or "", items=[name], layer="pipeline", severity=sev)
        if not s.get("in_dim_all"):
            out.append(Flag(kind="STOPS_AT_DIM_ALL", stage="dim_all",
                            title="Live on the sheet, missing from the reporting dimensions",
                            why=f"{name} has no row in DIM_ALL, so even if the platform sends data it won't be labelled with a client or campaign. Usually means it isn't in the naming-convention app yet.", **base))
        elif "in_facts" in s and not s.get("in_facts"):
            out.append(Flag(kind="STOPS_AT_FACTS", stage="facts",
                            title="In the dimensions, but the Sisense dashboards have no data for it",
                            why=f"{name} is in DIM_ALL but has no rows in V_FACTS_AD in the last six months, and that is what the Sisense cube is built from. The client dashboard cannot show it.", **base))
        elif not s.get("in_placement"):
            out.append(Flag(kind="STOPS_AT_PLACEMENT", stage="placement",
                            title="In the dimensions, missing from Sisense's placement table",
                            why=f"{name} is in DIM_ALL but not in DIM_PLACEMENT. The semantic layer hasn't picked it up.", **base))
        elif s.get("in_facts") and not s.get("in_dashboard_view"):
            out.append(Flag(kind="STOPS_AT_THIRDBASE", stage="dashboard",
                            title="On the Sisense dashboards, but missing from the view Violet reads",
                            why=f"{name} has data in V_FACTS_AD (Sisense) but nothing in V_THIRDBASE_DAILY (Violet) in the last six months. The two dashboard sources disagree.", **base))
    return out
