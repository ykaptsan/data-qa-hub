"""Plain English for every flag: what is going on, why it matters, how to fix it, where to look.

Rules keep their precise `expected` / `observed` strings for the register and the evidence. This module turns an
issue row into words a person can read in one go (Yaniv, 2026-11-24: everything in the hub in plain English, and
every flag says how it should be fixed). Nothing here changes the check result.
"""
from __future__ import annotations

import re
from datetime import date


def _d(s) -> str:
    """'2026-11-02' -> 'Nov 2, 2026'; anything else unchanged."""
    if not s:
        return ""
    try:
        dt = date.fromisoformat(str(s)[:10])
        return f"{dt.strftime('%b')} {dt.day}, {dt.year}"
    except ValueError:
        return str(s)


def _n(x) -> str:
    try:
        return f"{int(round(float(x))):,}"
    except (TypeError, ValueError):
        return str(x or "")


def _rows(ev: dict) -> list[str]:
    out = []
    for r in ev.get("rows") or []:
        if not isinstance(r, dict):
            continue
        bits = [r.get("sheet") or "", (r.get("tab") or "") + (" tab" if r.get("tab") else ""), f"row {r.get('row')}" if r.get("row") else ""]
        s = ", ".join(b for b in bits if b)
        if s and s not in out:
            out.append(s)
    return out


def _name(i: dict) -> str:
    ev = i.get("evidence") or {}
    return ev.get("naming_convention_raw") or ev.get("naming_convention") or ev.get("observed_key_raw") or (i.get("grain") or {}).get("naming_key") or "this ad"


def _ad(i: dict) -> str:
    """'the Meta ad in Virtual Care' style handle, without the long name."""
    p, c = i.get("platform") or "", i.get("campaign") or ""
    sizes = (i.get("evidence") or {}).get("sizes") if (i.get("grain") or {}).get("group") == "sizes" else None
    if sizes:
        n = len(sizes)
        return f"the {n} {p} ads in {c}".replace("  ", " ") + f" ({', '.join(sizes)}, one sheet row)" if (p or c) else f"these {n} ads ({', '.join(sizes)}, one sheet row)"
    if p and c:
        return f"the {p} ad in {c}"
    if p:
        return f"the {p} ad"
    if c:
        return f"the ad in {c}"
    return "this ad"


def _facts(i: dict) -> list[list[str]]:
    ev = i.get("evidence") or {}
    f = []
    if _name(i) != "this ad":
        f.append(["Ad name", _name(i)])
    if ev.get("sizes") and (i.get("grain") or {}).get("group") == "sizes":
        f.append(["Sizes on this sheet row", ", ".join(map(str, ev["sizes"]))])
    for key, label, fn in (("launch_date", "Launch date", _d), ("end_date", "End date", _d), ("first_delivery", "First delivery", _d),
                           ("last_delivery", "Last delivery", _d), ("impressions", "Impressions in flight", _n),
                           ("impressions_last_7d", "Impressions, last 7 days", _n), ("buyer_status", "Buyer Status on the sheet", str),
                           ("traffic_direction", "Traffic Direction on the sheet", str), ("data_confirmation", "Data Confirmation on the sheet", str),
                           ("cost", "Cost", _n)):
        v = ev.get(key)
        if v not in (None, "", []):
            f.append([label, fn(v)])
    src = ev.get("data_sources") or ev.get("sources")
    if src:
        f.append(["Delivery source", ", ".join(map(str, src))])
    r = i.get("refresh") or {}
    if r.get("last_date"):
        f.append(["Delivery data runs through", _d(r["last_date"])])
    for m in _lookalikes(i):
        f.append(["Look-alike name", m.get("name") or ""])
        note = m.get("note") or ""
        f.append(["Where it differs", note[:1].upper() + note[1:]])
        if m.get("impressions") not in (None, ""):
            f.append(["Its delivery", f"{_n(m.get('impressions'))} impressions, {_d(m.get('first_delivery'))} to {_d(m.get('last_delivery'))}"
                      + (f", source {m.get('sources')}" if m.get("sources") else "")])
        elif m.get("sheet") or m.get("tab"):
            f.append(["Where it sits", ", ".join(b for b in [m.get("sheet") or "", (m.get("tab") or "") + (" tab" if m.get("tab") else ""), f"row {m.get('row')}" if m.get("row") else ""] if b)
                      + (f"; launched {_d(m.get('launch_date'))}" if m.get("launch_date") else "") + (f"; Buyer Status {m.get('buyer_status')}" if m.get("buyer_status") else "")])
    return f


def _lookalikes(i: dict) -> list[dict]:
    ev = i.get("evidence") or {}
    return [m for m in (ev.get("lookalikes") or []) if isinstance(m, dict) and m.get("name")]


def _lookalike_ask(i: dict, side: str) -> tuple[str, list[str]]:
    """The sentence that calls out the near-miss and the fix steps that ask whether the two names are one ad.
    `side` is where the look-alike was found: 'data' (it is delivering) or 'sheet' (it is on a traffic sheet)."""
    lk = _lookalikes(i)
    if not lk:
        return "", []
    m = lk[0]
    more = f" ({len(lk) - 1} more look-alike{'s' if len(lk) > 2 else ''} in the technical details)" if len(lk) > 1 else ""
    if side == "data":
        ask = (f" Snowflake is delivering under a nearly identical name, {m['name']}: {m.get('note')}"
               + (f". It has {_n(m.get('impressions'))} impressions from {_d(m.get('first_delivery'))} to {_d(m.get('last_delivery'))}" if m.get("impressions") not in (None, "") else "")
               + f"{more}. Are these the same ad?")
        fix = [f"Decide whether {m['name']} is this ad. Compare the two names and the dates; if the look-alike started delivering when this ad launched, it almost certainly is.",
               "If it is the same ad: link it in the naming app. Open the entry for the data-side name and set New Naming Convention to the sheet name (adding it as its own name does not link it). Or fix the Naming Convention cell on the sheet to match the platform.",
               "If it is a different ad: the look-alike needs its own sheet row, and this ad still has no delivery. Check the platform."]
    else:
        where = ", ".join(b for b in [m.get("sheet") or "", (m.get("tab") or "") + (" tab" if m.get("tab") else ""), f"row {m.get('row')}" if m.get("row") else ""] if b)
        ask = (f" It looks like a name that is on a sheet, {m['name']}" + (f" ({where})" if where else "") + f": {m.get('note')}{more}. Are these the same ad?")
        fix = [f"Decide whether this is {m['name']} from the sheet. If the sheet row launched when this name started delivering, it almost certainly is.",
               "If it is the same ad: link it in the naming app. Open the entry for the data-side name and set New Naming Convention to the sheet name (adding it as its own name does not link it). Or fix the Naming Convention cell on the sheet to match the platform.",
               "If it is a different ad: it needs its own sheet row."]
    return ask, fix


# ----------------------------------------------------------------------------------------- per check
def _nk_no_delivery(i, ev):
    launch = _d(ev.get("launch_date"))
    thru = _d((i.get("refresh") or {}).get("last_date"))
    ask, lk_fix = _lookalike_ask(i, "data")
    if ask and i.get("machine_state") != "pending":
        return dict(
            title="Live on the sheet, no delivery under its name, but a look-alike name is delivering",
            summary=f"The sheet says {_ad(i)} launched on {launch or 'an unknown date'} and is live, but Snowflake has no delivery under the sheet's name." + ask,
            why="The names are not aligned, so the client's dashboard shows this ad under the other name, and nothing under the name the sheet expects.",
            fix=lk_fix)
    if not (ev.get("buyer_status") or "").strip() and i.get("machine_state") != "pending":
        return dict(
            title="Launched on the sheet with Buyer Status blank, and no delivery in Snowflake",
            summary=f"The sheet has {_ad(i)} launching on {launch or 'an unknown date'}, but Buyer Status was never filled in and Snowflake has no delivery for its name"
                    + (f". Delivery data runs through {thru}, so the usual lag has passed." if thru else ".")
                    + " Nobody can confirm its status until Media updates the sheet.",
            why="With Buyer Status blank the sheet does not say whether the ad is live, paused or never launched, and the data shows nothing. Media and the AM have to answer.",
            fix=["Ask Media and the AM: is this ad live, paused, or did it never launch?",
                 "Media: set Buyer Status on the sheet to match the answer (and the dates, if they moved).",
                 "If it is live, compare the ad's name on the platform with the Naming Convention cell, character by character; fix whichever side is wrong.",
                 "If the name matches and it is spending, tell DS&A: the feed may be missing it."])
    return dict(
        title="Live on the sheet, but no delivery in Snowflake",
        summary=f"The sheet says {_ad(i)} launched on {launch or 'an unknown date'} and is live, but Snowflake has no delivery for its name"
                + (f". Delivery data runs through {thru}, so the usual lag has passed." if thru else "."),
        why="The client's dashboard shows nothing for this ad while the sheet says it is running.",
        fix=["Check the platform: is this ad actually live and spending?",
             "Compare the ad's name on the platform with the Naming Convention cell on the sheet, character by character. A different name is the usual cause. Fix whichever side is wrong.",
             "If the ad is not running, set Buyer Status on the sheet to match.",
             "If the name matches and it is spending, tell DS&A: the feed may be missing it."])


def _nk_no_mapping(i, ev):
    state = (ev.get("expected_state") or "").replace("_", " ").lower()
    return dict(
        title="On the sheet, but not in the naming app",
        summary=f"{_ad(i).capitalize()} is on the sheet (status: {state or 'unknown'}) but the naming app has no record of its name, so Snowflake cannot label its data.",
        why="Until the name is in the naming app, any delivery for it cannot be tied to this client and campaign.",
        fix=["Submit the naming convention to the naming app (DS_DIM_BPD), or check that an earlier submission went through.",
             "If the row is cancelled or never ran, nothing to do beyond marking the sheet row clearly."])


def _nk_ambiguous(i, ev):
    return dict(title="One sheet name matches several Snowflake records",
                summary=f"The name on the sheet for {_ad(i)} resolves to more than one record in Snowflake.",
                why="Delivery could be counted under the wrong record, or twice.",
                fix=["Open the naming app and find the duplicate records for this name.", "Keep the right one and retire the others."])


def _nk_cross_client(i, ev):
    other = ", ".join(ev.get("dim_clients") or [ev.get("dim_client") or "another client"])
    return dict(title="Filed under a different client in Snowflake",
                summary=f"{_ad(i).capitalize()} is on this client's sheet, but Snowflake files its delivery under {other}.",
                why="Its numbers would show on the wrong client's dashboard.",
                fix=["Open the naming app entry for this name and check the client field.", "Correct the client, then confirm the dashboard picks it up after the next rebuild."])


def _nk_missing_tracker(i, ev):
    ask, lk_fix = _lookalike_ask(i, "sheet")
    summary = f"Snowflake has delivery for {_name(i)} ({_n(ev.get('impressions'))} impressions, {_d(ev.get('first_delivery'))} to {_d(ev.get('last_delivery'))}), but no traffic sheet lists that name."
    if ask:
        return dict(title="Delivering in Snowflake under a name that looks like one on the sheet",
                    summary=summary + ask,
                    why="If it is the same ad, its delivery is sitting under the wrong name: the sheet's name shows nothing and this one has no sheet row.",
                    fix=lk_fix)
    return dict(title="Delivering in Snowflake, but on no traffic sheet",
                summary=summary,
                why="An ad that is spending with no sheet row is invisible to every other check.",
                fix=["Search the client's sheets for a similar name: a small spelling difference is the usual cause. Fix the sheet or the platform name.",
                     "If the ad belongs on a sheet that is not loaded into Snowflake yet, tell DS&A which sheet.",
                     "If the ad should not be running, pause it on the platform."])


def _nk_sheet_dup(i, ev):
    return dict(title="Same ad name on more than one sheet row",
                summary=f"The name for {_ad(i)} appears on several sheet rows: {'; '.join(_rows(ev)) or 'see the sheet'}.",
                why="Delivery for one ad would be counted against every row.",
                fix=["If these are separate flights of the same ad, keep both but make sure the dates do not overlap.",
                     "Otherwise delete the duplicate row."])


def _dl_zero(i, ev):
    return dict(title="Delivery rows exist, but with zero impressions",
                summary=f"Snowflake has rows for {_ad(i)} but every one shows zero impressions.",
                why="The platform is reporting the ad without serving it.",
                fix=["Check the ad on the platform: is it approved, funded and not paused?", "If it is serving there, ask the vendor why the feed shows zero."])


def _dl_stopped(i, ev):
    ask, lk_fix = _lookalike_ask(i, "data")
    summary = (f"The sheet still has {_ad(i)} live, but nothing has delivered since {_d(ev.get('last_delivery'))}"
               + (f" ({_n(ev.get('impressions'))} impressions in flight before that)." if ev.get("impressions") else "."))
    if ask:
        return dict(title=f"Delivery under this name stopped on {_d(ev.get('last_delivery'))}, but a look-alike name is delivering",
                    summary=summary + ask,
                    why="If the ad was renamed on the platform, its delivery continues under the new name while the sheet's name looks stopped.",
                    fix=lk_fix)
    return dict(title=f"Live on the sheet, but delivery stopped on {_d(ev.get('last_delivery'))}",
                summary=summary,
                why="The client is expecting delivery that is not happening.",
                fix=["Check the platform: paused, budget exhausted, ended early, or disapproved?",
                     "If it ended, update Buyer Status and the end date on the sheet.",
                     "If it should be live, ask the buyer or vendor to restart it."])


def _dl_while_paused(i, ev):
    return dict(title="Paused on the sheet, but still delivering",
                summary=f"The sheet says {_ad(i)} is paused or cancelled, but it delivered {_n(ev.get('impressions_last_7d'))} impressions in the last 7 days.",
                why="Spend is going out that the plan says should have stopped.",
                fix=["Confirm with the buyer whether the ad should be running.", "Pause it on the platform, or update Buyer Status on the sheet if the pause was lifted."])


def _dl_after_end(i, ev):
    end = _d(ev.get("latest_end_date") or ev.get("end_date"))
    return dict(title="Still delivering after the sheet's end date",
                summary=f"The sheet ends {_ad(i)} on {end}, but it delivered {_n(ev.get('impressions_last_7d'))} impressions in the last 7 days (last on {_d(ev.get('last_delivery'))}).",
                why="Spend past the end date is the client's money.",
                fix=["Confirm with the buyer whether the flight was extended.",
                     "If it was, update the end date on the sheet, or add a row for the new flight.",
                     "If it was not, stop the ad on the platform."])


def _dl_dc_missing(i, ev):
    return dict(title="Launched, but Data Confirmation is empty",
                summary=f"{_ad(i).capitalize()} launched on {_d(ev.get('launch_date'))} and the Data Confirmation cell is still blank.",
                why="Nobody has confirmed that data is flowing for this ad.",
                fix=["Check that delivery is arriving for this ad.", "Set Data Confirmation on the sheet to Data Flowing, or Troubleshooting with a note."])


def _dl_bs_blank(i, ev):
    return dict(title="Delivering, but Buyer Status on the sheet is blank",
                summary=f"{_ad(i).capitalize()} has been delivering since {_d(ev.get('first_delivery'))} ({_n(ev.get('impressions_last_7d'))} impressions in the last 7 days), but the Buyer Status cell on the sheet was never filled in.",
                why="The data shows the ad running while the traffic sheet does not say so; the sheet cannot be trusted for this row until Media updates it.",
                fix=["Media: set Buyer Status on the sheet to Live (or whatever the ad's real state is).",
                     "Check the launch and end dates on the row while you are there."])


def _fr_source(i, ev):
    return dict(title=i.get("title") or "A delivery feed has not refreshed",
                summary=i.get("observed") or i.get("title") or "",
                why="Delivery checks against this feed are paused until it refreshes; they are reported as unchecked, not as passes.",
                fix=["Tell DS&A which feed is stale.", "No sheet changes needed."])


def _fr_sheet(i, ev):
    return dict(title=i.get("title") or "A sheet did not load", summary=i.get("observed") or i.get("title") or "",
                why="A sheet that did not load is invisible to every check.",
                fix=["Check that the sheet is shared with the loader account and its tabs are named as expected.", "Tell DS&A if it keeps failing."])


def _fr_edit(i, ev):
    return dict(title=i.get("title") or "Sheet last edited a while ago", summary=i.get("observed") or "",
                why="Not a problem by itself.", fix=["No action unless campaigns have changed since."])


def _nm_generic(i, ev):
    code = i.get("check", "")
    where = _rows(ev)
    fixes = {
        "NM-NC_MISSING": ["Fill in the Naming Convention cell for this row."],
        "NM-NC_POSITION_COUNT": ["Rename the ad so it has the right number of underscore-separated parts for this client's naming spec."],
        "NM-NC_EMPTY_POSITION": ["Put NA in the empty position; every slot needs a value."],
        "NM-AD_TYPE_MISMATCH": ["Make the Ad Type column and the name's prefix agree; one of them is wrong."],
        "NM-END_BEFORE_LAUNCH": ["Fix the end date (usually a year typo)."],
        "NM-STATUS_CONFLICT": ["Set Buyer Status and Data Confirmation so they agree: either the ad is still running or it has ended."],
        "NM-UTM_MEDIUM_OFF_PATTERN": ["Set utm_medium to the client's standard value for this utm_source."],
        "NM-UTM-MISMATCH": ["Set the UTM to the approved mapping value."],
        "NM-UTM-MAPPING": ["Nothing to fix on the sheet; the UTM mapping rules are not written down yet."],
        "NM-SHEET-BAD_DATE": ["Retype the date cell as a real date."],
        "NM-SHEET-DATE_CLAMPED": ["Correct the date; it did not exist (for example April 31)."],
        "NM-SHEET-DATE_FROM_TEXT": ["Keep only the date in the cell; move notes to a comment."],
        "NM-SHEET-LIVE_AFTER_END": ["Set Buyer Status to Ended, or extend the end date if it is still running."],
        "NM-SHEET-UNKNOWN_STATUS": ["Use one of the standard status values."],
        "NM-SHEET-NO_AD_NAME": ["Fill in the ad name."],
        "NM-SHEET-AD_NAME_SHAPE": ["Rename the ad to fit the naming convention."],
        "NM-SHEET-BAD_MONEY": ["Retype the budget cell as a number."],
        "NM-SHEET-END_BEFORE_LAUNCH": ["Fix the end date (usually a year typo)."],
    }
    return dict(title=i.get("title") or "Sheet cell needs fixing",
                summary=(i.get("observed") or i.get("explanation") or i.get("title") or "").split(". ")[0].rstrip(".") + ".",
                why=(i.get("explanation") or "") if (i.get("explanation") or "") != (i.get("observed") or "") else "The dashboards read this cell as written.",
                fix=fixes.get(code, ["Open the sheet row and correct the cell."]) + ([f"Where: {'; '.join(where)}."] if where else []))


def _cr(i, ev):
    code = i.get("check", "")
    fixes = {"CR-NAME": ["Make the Creative Name on the sheet, the creative in Snowflake and the naming convention say the same thing."],
             "CR-VARIANT": ["Put the variant (V1, V2, a letter, or NA) in the variant position of the name, on the sheet and on the platform."],
             "CR-ROTATION": ["If rotation timing should be checked, add planned rotation dates to the sheet."]}
    return dict(title=i.get("title") or "Creative name needs attention", summary=(i.get("observed") or i.get("title") or ""),
                why=i.get("explanation") or "", fix=fixes.get(code, ["Align the creative name across the sheet and the platform."]))


def _pl(i, ev):
    code = i.get("check", "")
    if code.startswith("PL-STOP-"):
        stage = {"DIM_ALL": "the naming app records (DIM_ALL)", "V_FACTS_AD": "the Sisense data (V_FACTS_AD)", "DIM_PLACEMENT": "the placement records (DIM_PLACEMENT)",
                 "V_THIRDBASE_DAILY": "the view Violet reads (V_THIRDBASE_DAILY)"}.get(code[len("PL-STOP-"):], code)
        reached = re.search(r"Reached: (.+?)\.?$", i.get("observed") or "")
        return dict(title=f"Data stops before {stage.split(' (')[0]}",
                    summary=f"{_name(i)} reached {reached.group(1).lower() if reached else 'an earlier stage'} but is missing from {stage}.",
                    why="Everything downstream of that stage, dashboards included, is blind to this ad.",
                    fix=["Tell DS&A which ad and which stage; this is a pipeline or mapping fix, not a sheet fix.",
                         "If the name was changed recently, check the naming app entry matches the delivering name."])
    return dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=["No action; recorded for the pipeline check."])


def _sp(i, ev):
    code = i.get("check", "")
    if code == "SP-PACING":
        return dict(title=i.get("title") or "Spend pacing", summary=i.get("observed") or i.get("title") or "",
                    why="Pacing tells the team whether the budget will land on plan.",
                    fix=["If pacing is unchecked, add a plan-to-date (or monthly plan) to the tracker so the hub can pace against it.",
                         "If it is off pace, raise it on the call; the threshold is not set yet."])
    if code == "SP-PLAN-CHANGED":
        return dict(title=i.get("title") or "Tracker plan changed", summary=i.get("observed") or "",
                    why="A changed budget or flight changes what pacing means.", fix=["Confirm the change was intended and note it on the call."])
    return dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=["Left open on purpose until the source is confirmed."])


def _pf(i, ev):
    code = i.get("check", "")
    if code == "PF-KPI-BREAK":
        return dict(title=i.get("title", "").replace("Needs verification: ", ""), summary=i.get("observed") or "",
                    why="The dashboard trend for this campaign changed; a person confirms before it goes to the client.",
                    fix=["Split impressions versus clicks for that week.", "Check whether spend, targeting or creatives changed.",
                         "If it is real, note it for the call; if it is a data gap, tell DS&A."])
    return dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=["No action yet; waiting on a confirmation."])


# Violet writes for analysts; readers of the hub are not. Table names become plain phrases, markdown goes.
_VIOLET_SWAPS = [
    (r"DB_BPD_P_RAW\.SEMANTIC\.V_THIRDBASE_DAILY|SEMANTIC\.V_THIRDBASE_DAILY|V_THIRDBASE_DAILY", "the delivery data"),
    (r"DB_BPD_P_RAW\.TRACKER\.V_TRACKER_TRAFFIC_ADS|TRACKER\.V_TRACKER_TRAFFIC_ADS|V_TRACKER_TRAFFIC_ADS", "the loaded traffic sheet"),
    (r"V_TRACKER_AD_DELIVERY", "the tracker's delivery view"), (r"V_TRACKER_AD_GAPS", "the tracker's gap view"), (r"V_TRACKER_CAMPAIGN_PACING", "the tracker's pacing view"),
    (r"REPORTING_LEVEL02\.V_FACTS_AD|V_FACTS_AD", "the Sisense data"), (r"REPORTING_LEVEL02\.DIM_ALL|\bDIM_ALL\b", "the naming app records"),
    (r"SEMANTIC\.DIM_PLACEMENT|\bDIM_PLACEMENT\b", "the placement records"), (r"DB_BPD_P_RAW\.(TRACKER|SEMANTIC|REPORTING_LEVEL02)\.?", ""), (r"DB_BPD_P_RAW\.?", ""),
    (r"\bCLIENT = '([^']+)'", r'client "\1"'), (r'\bCLIENT = "([^"]+)"', r'client "\1"'), (r"\bDATASOURCE = ", "source "), (r"\bCHANNEL = ", "channel "),
    (r"\(1P\)", "(first-party feed)"), (r"\b1P_Video\b", "the first-party video feed"), (r"\bBRKTHRU\b", "BrkThru"),
    (r"\*{1,3}|`", ""),                                   # markdown bold and code marks; underscores stay (ad names use them)
]
_VERDICT_HEAD = re.compile(r"^\s*[*#_>\-\s]*(AGREE|DISAGREE|CANNOT ANSWER|CAN'T ANSWER|CANNOT)\b[\s:.,;—–-]*", re.I)
VIOLET_LEAD = {"agrees": "Violet looked at the same data and agrees.", "disagrees": "Violet looked at the same data and reads it differently. Bring this one to the call.",
               "unanswered": "Violet could not answer this one; the hub will ask her again."}


def violet_plain(text: str | None) -> str:
    """Her answer without the verdict word, table names or markdown."""
    t = (text or "").strip()
    t = _VERDICT_HEAD.sub("", t, count=1)
    for pat, rep in _VIOLET_SWAPS:
        t = re.sub(pat, rep, t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    return t[:1].upper() + t[1:] if t else ""


def violet(i: dict) -> dict | None:
    v = i.get("violet_verdict")
    if not v:
        return None
    return {"verdict": v, "lead": VIOLET_LEAD.get(v, ""), "text": violet_plain(i.get("violet_text")), "asked_at": i.get("violet_at")}


HANDLERS = {
    "NK-NO-DELIVERY": _nk_no_delivery, "NK-NO-MAPPING": _nk_no_mapping, "NK-AMBIGUOUS": _nk_ambiguous, "NK-CROSS-CLIENT": _nk_cross_client,
    "NK-MISSING-TRACKER": _nk_missing_tracker, "NK-SHEET-DUP": _nk_sheet_dup,
    "DL-ZERO": _dl_zero, "DL-STOPPED": _dl_stopped, "DL-WHILE-PAUSED": _dl_while_paused, "DL-AFTER-END": _dl_after_end, "DL-DC-MISSING": _dl_dc_missing, "DL-BS-BLANK": _dl_bs_blank,
    "FR-SOURCE-STALE": _fr_source, "FR-SHEET-LOAD": _fr_sheet, "FR-SHEET-EDIT": _fr_edit,
}
def _lp(i, ev):
    code = i.get("check", "")
    url = ev.get("landing_url") or ""
    if code == "LP-BROKEN":
        return dict(title="Landing page is broken",
                    summary=f"The Landing Page URL for {_ad(i)} does not reach a page: {ev.get('reason') or 'see the evidence'}.",
                    why="People who click the ad land on an error, so every click is paid for nothing until the link is fixed.",
                    fix=["Open the link from the sheet row yourself to confirm.", "Fix the URL on the sheet (and on the platform if it was trafficked with the same link).",
                         "If the page was retired on purpose, pause the ad or point it at the replacement page."],
                    facts=[["Landing URL", url]] if url else [])
    if code == "LP-REDIRECT":
        return dict(title="Landing page goes somewhere else",
                    summary=f"The Landing Page URL for {_ad(i)} redirects to {ev.get('final_url') or 'another site'}, which is not on the approved list. The hub did not follow it.",
                    why="A redirect to another site can be on purpose (a vendor page) or a retired or hijacked link; a person has to decide which.",
                    fix=["Open the link and see where it lands.", "If that is the intended page, approve its host in config/hub2.yaml so it is checked from now on.",
                         "If not, fix the URL on the sheet and the platform."],
                    facts=[["Landing URL", url], ["Redirects to", ev.get("final_url") or ""]])
    if code == "LP-UNVERIFIED":
        return dict(title="Landing pages could not be verified",
                    summary=(i.get("observed") or "").rstrip(".") + ".",
                    why="Blocked, rate-limited, timed out or not checked yet. Not a pass; the hub will try again on the next run.",
                    fix=["If it matters today, open one of the links by hand.", "If the site blocks automated checks, tell DS&A: the site owner can allow the hub's user agent."])
    if code == "LP-NOT-APPROVED":
        return dict(title="Landing-page host is not approved for checking",
                    summary=(i.get("observed") or "").rstrip(".") + ".",
                    why="The hub only opens hosts the team has approved, so these links are not checked at all.",
                    fix=["If this is the client's public site, add the host to landing_pages.approved_hosts in config/hub2.yaml.",
                         "If it is a private destination (a document, a meeting link, a file share), leave it; nothing to fix on the sheet."])
    if code == "LP-BLANK":
        return dict(title="Live rows with no Landing Page URL",
                    summary=(i.get("observed") or "").rstrip(".") + ".",
                    why="A blank cell is not a broken link. It is right for buys with no click-through; otherwise the sheet is missing the page the ad sends people to.",
                    fix=["Fill in the Landing Page URL on each row that has a click-through.", "Leave video or audio rows that have none."])
    return dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=[])



PREFIX_HANDLERS = {"NM": _nm_generic, "CR": _cr, "PL": _pl, "SP": _sp, "PF": _pf, "LP": _lp}



def describe(i: dict) -> dict:
    """{'title', 'summary', 'why', 'fix': [...], 'where': [...], 'facts': [[label, value], ...]}. Never raises."""
    ev = i.get("evidence") or {}
    code = i.get("check") or ""
    h = HANDLERS.get(code) or PREFIX_HANDLERS.get(code.split("-")[0])
    try:
        d = h(i, ev) if h else dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=[])
    except Exception:  # noqa: BLE001  wording must never break a page
        d = dict(title=i.get("title") or code, summary=i.get("observed") or "", why=i.get("explanation") or "", fix=[])
    if i.get("machine_state") == "unchecked":
        d["title"] = i.get("title") or d["title"]
        d["summary"] = (i.get("observed") or d.get("summary") or "")
        d["why"] = "The hub could not verify this; it is not a pass."
        d["fix"] = [i.get("explanation")] if i.get("explanation") else d.get("fix", [])
    if i.get("regressed"):
        d["why"] = (d.get("why") or "") + " This had been marked Verified and the rule found it again."
    d["where"] = _rows(ev)
    d["facts"] = _facts(i)
    d["violet"] = violet(i)
    d["fix"] = [f for f in (d.get("fix") or []) if f]
    d["lookalikes"] = _lookalikes(i)
    return d
