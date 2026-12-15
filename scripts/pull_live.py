"""Pull the hub2 datasets from Snowflake into data/live, read-only, with the hub's own service user.

    python scripts/pull_live.py [--out data/live] [--days 120] [--fresh-days 5]

Writes the same files the Snowflake connector exports used to produce (ads, facts_by_sheet_key, unsheeted, stages,
pacing, weekly_kpi, loader_issues, facts_refresh, sheet_refresh), in the shapes hub2.ingest.load_dir reads, so the
daily refresh stays on the from_dir path and keeps the extras that mode carries (status_sheets/, ucm_sisense_tieout.json,
sheet_rows.json, slices/) exactly as last pulled. Needs SNOWFLAKE_* in the environment (README); nothing here writes
to Snowflake. Each query is bounded; facts_by_sheet_key runs per client because one pull per client stays small.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub2 import config  # noqa: E402


def _plain(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, float) and v.is_integer():
        return int(v)   # counts come back as 12.0 from the driver; keep them as 12 like the connector exports did
    if isinstance(v, datetime):
        return v.isoformat(sep=" ", timespec="seconds") if v.tzinfo is None else v.astimezone().replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    if isinstance(v, date):
        return v.isoformat()
    return v


def rows_plain(rows: list[dict]) -> list[dict]:
    return [{k: _plain(v) for k, v in r.items()} for r in rows]


def write(out: Path, name: str, obj) -> None:
    tmp = out / f"{name}.json.tmp"
    tmp.write_text(json.dumps(obj, indent=1, default=str))
    tmp.replace(out / f"{name}.json")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(config.DATA / "live"))
    ap.add_argument("--days", type=int, default=120, help="facts window for facts_by_sheet_key")
    ap.add_argument("--fresh-days", type=int, default=5, help="stages: a stage is fresh when it has rows this recent")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    from hub import snowflake_client as sf
    t0 = time.time()
    today = date.today().isoformat()
    counts = {}

    def pull(name: str, params: dict | None = None, file: str | None = None):
        rows = rows_plain(sf.query_file(name, params))
        counts[file or name] = len(rows)
        return rows

    write(out, "ads", pull("ads"))
    fk = []
    for c in config.clients():
        fk += rows_plain(sf.query_file("facts_by_sheet_key", {"client": c, "days": a.days}))
    counts["facts_by_sheet_key"] = len(fk)
    write(out, "facts_by_sheet_key", fk)
    write(out, "unsheeted", pull("unsheeted"))
    write(out, "stages", pull("stages", {"fresh_days": a.fresh_days}))
    write(out, "pacing", pull("pacing"))
    write(out, "weekly_kpi", pull("weekly_kpi"))
    write(out, "loader_issues", pull("loader_issues"))
    write(out, "facts_refresh", {"as_of": today, "source": "sql/facts_refresh.sql: V_FACTS_AD max(load_date), max(date) per data_source, 60-day window",
                                 "rows": pull("facts_refresh")})
    sr = pull("sheet_refresh")
    head = sr[0] if sr else {}
    write(out, "sheet_refresh", {"load_id": head.get("load_id"), "started_at": head.get("started_at"), "finished_at": head.get("finished_at"),
                                 "load_status": head.get("load_status"), "sources_ok": head.get("sources_ok"), "sources_failed": head.get("sources_failed"),
                                 "source": "TRACKER.LOADS + TRACKER.SOURCES, latest load, non-historical sheets",
                                 "sheets": [{k: r[k] for k in ("client", "label", "kind", "partner", "sheet_modified_at", "status", "error", "plan_lines", "traffic_ads", "sem_campaigns") if k in r} for r in sr]})
    try:
        sf.conn().close()
    except Exception:
        pass
    print(f"pulled into {out} in {time.time() - t0:.0f}s: " + ", ".join(f"{k} {v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
