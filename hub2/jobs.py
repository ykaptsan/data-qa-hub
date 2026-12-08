"""Scheduler-ready jobs. No schedule is enabled; run by hand or from cron/ECS once authorized.

    python -m hub2.jobs run --mode from_dir --path data/live            # rows pulled read-only (default)
    python -m hub2.jobs run --mode fixture                                # synthetic demo data, separate store
    python -m hub2.jobs run --mode live --client "Cottage Health"         # query Snowflake (hub login)
    python -m hub2.jobs runs                                              # last runs per client
    python -m hub2.jobs violet --client "Cottage Health" --limit 20       # ask Violet about issues that lack her verdict (paid runs)
    python -m hub2.jobs landing --dry-run                                  # which landing pages would be fetched (approved hosts only)
    python -m hub2.jobs landing --client "Cottage Health" --limit 50       # fetch what the cache lacks, outside a run
    python -m hub2.jobs serve --port 8788                                 # the review website
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
from datetime import date

from . import config
from .engine import run_all
from .store import Store


def load_env(path=None) -> int:
    """Read KEY=VALUE lines from the repo's .env into the environment (existing variables win). No dependency, no
    logging of values: the file holds the Sisense secret name and the Violet settings, never a secret itself.
    Why: on 2026-12-08 a run launched from a plain shell skipped the Sisense cube check because SISENSE_SECRET_NAME
    was only in .env, and five 'cube build not verified' flags appeared for nothing."""
    import os
    from pathlib import Path
    p = Path(path) if path else Path(__file__).resolve().parent.parent / ".env"
    if not p.exists():
        return 0
    n = 0
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip().removeprefix("export ").strip(); v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v; n += 1
    return n


def main(argv=None) -> int:
    load_env()
    ap = argparse.ArgumentParser(prog="hub2")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--mode", choices=["from_dir", "fixture", "live"], default="from_dir")
    r.add_argument("--path", default=None)
    r.add_argument("--client", action="append", default=None)
    r.add_argument("--as-of", default=None, help="YYYY-MM-DD; defaults to the pull's as_of")
    r.add_argument("--store", default=None, help="sqlite path; default data/hub2/<live|fixture>.sqlite")
    sub.add_parser("runs")
    v = sub.add_parser("violet")
    v.add_argument("--client", action="append", default=None)
    v.add_argument("--limit", type=int, default=None)
    v.add_argument("--severity", action="append", default=None, help="client_visible (default), internal, warning")
    v.add_argument("--dry-run", action="store_true", help="list how many would be asked, ask nothing")
    v.add_argument("--store", default=None)
    lp = sub.add_parser("landing")
    lp.add_argument("--mode", choices=["from_dir", "fixture"], default="from_dir")
    lp.add_argument("--path", default=None)
    lp.add_argument("--client", action="append", default=None)
    lp.add_argument("--limit", type=int, default=None)
    lp.add_argument("--dry-run", action="store_true", help="count by host what would be fetched; open nothing")
    lp.add_argument("--store", default=None)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=config.hub2().get("port", 8788))
    s.add_argument("--mode", choices=["live", "fixture"], default="live", help="which store the website reads")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if a.cmd == "run":
        store = Store(a.store, mode="fixture" if a.mode == "fixture" else "live") if a.store or True else None
        res = run_all(a.mode, a.path, a.client, today=date.fromisoformat(a.as_of) if a.as_of else None, store=store)
        for x in res:
            print(json.dumps({k: v for k, v in x.items() if k != "coverage"}, default=str))
            for k, v in (x.get("coverage") or {}).items():
                print(f"   {k}: complete={v.get('complete')} evaluated={v.get('evaluated')} findings={v.get('findings')} {v.get('reason', '')}")
        return 0 if all(x["status"] == "success" for x in res) else 1
    if a.cmd == "violet":
        from . import violet_check
        res = violet_check.run(Store(a.store, mode="live"), a.client, limit=a.limit, severities=a.severity, dry_run=a.dry_run)
        print(json.dumps(res))
        return 0 if not res.get("reason") else 1
    if a.cmd == "landing":
        from . import landing
        from .ingest import load
        data = load(a.mode, a.path)
        st = Store(a.store, mode="fixture" if a.mode == "fixture" else "live")
        ads = [x for x in data.ads if not a.client or x.get("client") in a.client]
        res = landing.refresh(st, ads, run_id="manual", limit=a.limit, dry_run=a.dry_run or a.mode == "fixture")
        print(json.dumps(res, indent=1))
        return 0
    if a.cmd == "runs":
        st = Store(mode="live")
        for c in config.clients():
            print(c, json.dumps(st.last_runs(c), default=str)[:300])
        return 0
    if a.cmd == "serve":
        import uvicorn
        from .app import make_app
        uvicorn.run(make_app(mode=a.mode), host="127.0.0.1", port=a.port)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
