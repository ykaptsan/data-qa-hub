"""Shared helpers: platform scope, aliases, and the delivery eligibility rule (48-hour lag + verified refresh)."""
from __future__ import annotations

from datetime import date, timedelta

from .. import config
from ..findings import norm_key
from ..ingest import parse_date, parse_ts


def platform_scope(channel: str) -> dict | None:
    p = config.platform_for(channel)
    if not p or p.get("match") != "name":
        return None
    return p


def prefix_of(name: str | None) -> str:
    return (name or "").split("_")[0]


def in_scope(name: str | None, data_source: str | None, scope: dict) -> bool:
    pf = prefix_of(name).lower()
    ok_prefix = pf in {x.lower() for x in scope.get("prefixes") or []}
    ok_source = data_source is None or data_source in (scope.get("data_sources") or []) or not scope.get("data_sources")
    return ok_prefix and ok_source


def alias_map(client: str, platform: str) -> dict[str, str]:
    """sheet key (normalized) -> observed key (normalized), approved entries only."""
    out = {}
    for a in config.aliases():
        if a.get("client") == client and a.get("platform") == platform and a.get("approved_by") and a.get("sheet_key") and a.get("observed_key"):
            out[norm_key(a["sheet_key"])] = norm_key(a["observed_key"])
    return out


def source_refresh(data, sources: list[str], today: date | None = None) -> dict:
    """The refresh evidence for a set of data sources: the oldest coverage wins (worst case).
    A source whose last load is older than delivery.stale_hours is stale: nothing is judged against it."""
    rows = [data.facts_refresh.get(s) for s in sources if data.facts_refresh.get(s)]
    missing = [s for s in sources if not data.facts_refresh.get(s)]
    if not rows or missing:
        return {"verified": False, "sources": sources, "reason": "no refresh evidence for " + ", ".join(missing or sources or ["this platform"])}
    last_date = min(parse_date(r.get("last_date")) or date.min for r in rows)
    last_load = min(parse_date(r.get("last_load")) or date.min for r in rows)
    out = {"verified": True, "sources": [r["data_source"] for r in rows], "last_date": last_date.isoformat(), "last_load": last_load.isoformat()}
    today = today or data.as_of
    stale_h = (config.hub2().get("delivery") or {}).get("stale_hours", 48)
    if (today - last_load).days * 24 >= stale_h:
        out.update({"verified": False, "stale": True, "reason": f"refresh is stale: {', '.join(out['sources'])} last loaded {last_load.isoformat()} ({(today - last_load).days} days ago)"})
    return out


def eligibility(launch: date | None, today: date, refresh: dict, lag_hours: int, source_window_days: int = 0) -> tuple[str, str]:
    """Can we judge 'missing delivery' for an ad launched on `launch`?

    Returns (state, reason): 'eligible' when the launch is at least lag_hours old AND the source refresh covers
    the launch date (plus the source's own window); 'pending' inside the lag; 'unchecked' when the refresh
    cannot be verified or does not reach the date yet.
    """
    if launch is None:
        return "unchecked", "no launch date on the sheet"
    lag_days = max(1, round(lag_hours / 24))
    if launch > today - timedelta(days=lag_days):
        return "pending", f"launched {launch.isoformat()}, inside the {lag_hours}-hour lag"
    if not refresh.get("verified"):
        return "unchecked", refresh.get("reason", "refresh not verified")
    need = launch + timedelta(days=source_window_days)
    covered = parse_date(refresh.get("last_date"))
    if covered is None or covered < need:
        return "unchecked", f"source refresh covers through {refresh.get('last_date')}, not yet {need.isoformat()}"
    return "eligible", f"launched {launch.isoformat()}, refresh covers through {refresh.get('last_date')}"


def sheet_ref(row: dict) -> dict:
    return {"sheet": row.get("sheet"), "tab": row.get("tab"), "row": row.get("row_num")}


def stale_hours(ts_value, now) -> float | None:
    ts = parse_ts(ts_value)
    if ts is None:
        return None
    if ts.tzinfo is None:
        from datetime import timezone
        ts = ts.replace(tzinfo=timezone.utc)
    return (now - ts).total_seconds() / 3600
