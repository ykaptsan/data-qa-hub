"""Performance layer: week-over-week against each campaign's own baseline.

Rules (from the ground rules):
- never day by day; weeks and months only
- a campaign sets its own baseline after roughly its first month
- the flag is a break from that baseline, not a fixed percent
- primary KPI comes from the channel: CTR for Meta/search/display, VTR for
  CTV/video, engagement rate for rich media
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date
from statistics import mean, pstdev

from .flags import Flag

PRIMARY_KPI = {
    "META": "ctr", "SEARCH": "ctr", "DISPLAY": "ctr", "SOCIAL": "ctr",
    "OTT_CTV": "vtr", "VIDEO": "vtr", "YOUTUBE": "vtr",
    "RICH_MEDIA": "er", "AUDIO": "completion",
}
MIN_WEEKS_FOR_BASELINE = 4
MIN_IMPRESSIONS = 2000
MAX_STALE_DAYS = 21   # if the last week with data is older than this, the campaign is over, not broken


def _kpi(fam: str, w: dict) -> float | None:
    imp = w.get("impressions") or 0
    if imp < MIN_IMPRESSIONS:
        return None
    k = PRIMARY_KPI.get(fam, "ctr")
    if k == "ctr":
        return (w.get("clicks") or 0) / imp
    if k == "vtr":
        return (w.get("completes") or w.get("views") or 0) / imp
    return (w.get("clicks") or 0) / imp


def check_weekly(rows: list[dict], channel_family, today: date | None = None) -> list[Flag]:
    """rows: output of sql/weekly_kpi.sql. channel_family: callable(channel)->family."""
    today = today or date.today()
    series: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        series[(r["client"], r["campaign"], r["channel"])].append(r)
    out = []
    for (client, campaign, channel), weeks in series.items():
        weeks.sort(key=lambda w: str(w["week"]))
        if len(weeks) < 2:
            continue
        fam = channel_family(channel)
        kpi_name = PRIMARY_KPI.get(fam, "ctr").upper()
        vals = [(str(w["week"])[:10], _kpi(fam, w)) for w in weeks]
        vals = [(d, v) for d, v in vals if v is not None]
        # The current week is partial until it has 7 days; judge the last complete one instead.
        try:
            while vals and (today - date.fromisoformat(vals[-1][0])).days < 7:
                vals.pop()
        except ValueError:
            pass
        if len(vals) < 2:
            continue
        last_week, last = vals[-1]
        prev_week, prev = vals[-2]
        try:
            if (today - date.fromisoformat(last_week)).days > MAX_STALE_DAYS:
                continue   # the campaign ended; nothing to act on
        except ValueError:
            pass
        history = [v for _, v in vals[:-1]]
        settling = len(vals) <= MIN_WEEKS_FOR_BASELINE
        if settling:
            # Early campaign: only note a swing, don't flag it.
            if prev and abs(last - prev) / prev >= 0.5:
                out.append(Flag(client=client, layer="performance", kind="SETTLING_SWING", severity="warning",
                                title=f"{kpi_name} moved {'up' if last > prev else 'down'} {abs(last - prev) / prev:.0%} week over week (still settling)",
                                why=f"{campaign} on {channel} is in its first weeks. Swings like {prev:.2%} to {last:.2%} are normal until it has a baseline.",
                                campaign=campaign, channel=channel, evidence={"weeks": vals[-6:], "kpi": kpi_name}))
            continue
        base = mean(history[-8:])
        sd = pstdev(history[-8:]) or base * 0.1
        z = (last - base) / sd if sd else 0
        if abs(z) >= 2 and abs(last - base) / base >= 0.25:
            direction = "below" if z < 0 else "above"
            sev = "client_visible" if (z < 0 and abs(last - base) / base >= 0.4) else "internal"
            # Sustained decline is the real flag
            declines = sum(1 for a, b in zip(history[-3:], history[-2:] + [last]) if b < a)
            out.append(Flag(client=client, layer="performance", kind="KPI_BREAK", severity=sev,
                            title=f"{kpi_name} is {last:.2%}, {direction} its baseline of {base:.2%}",
                            why=(f"{campaign} on {channel} ran at about {base:.2%} for the last {min(len(history), 8)} weeks. "
                                 f"The week of {last_week} came in at {last:.2%}"
                                 + (", the third week in a row it fell." if declines >= 3 else ".")
                                 + " Next: split impressions vs clicks, check whether spend or creatives changed that week."),
                            campaign=campaign, channel=channel,
                            evidence={"kpi": kpi_name, "baseline": base, "last": last, "weeks": vals[-10:]}))
    return out
