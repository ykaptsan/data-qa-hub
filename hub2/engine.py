"""One run = load data, evaluate every rule for one client, reconcile into the store. Scheduler-ready:
a run id, coverage per rule, retries at the data-load step, idempotent writes.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import date, datetime, timezone

from . import config, grouping, rules
from .ingest import Data, load
from .store import Store

log = logging.getLogger("hub2.engine")


def new_run_id(client: str) -> str:
    return f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{config.client_spec_key(client) or 'c'}-{uuid.uuid4().hex[:6]}"


def sisense_status(deadline_s: float | None = None) -> dict | None:
    """Cube freshness through the current hub's Sisense client when a token is configured. Read-only.
    Runs under a hard deadline (config sisense.status_timeout_s, default 45 s): on 2026-12-07 a run sat for 10 minutes
    on the AWS credential call, and a daily job must never hang on a side source. On timeout the cube is simply not read."""
    import threading
    box: dict = {}

    def _read():
        try:
            from hub.sisense_client import SisenseClient
            src = config.sources()["sisense"]
            sis = SisenseClient(src["base_url"], src.get("secret_name") or None, src.get("source_overrides"))
            if sis.available():
                box["result"] = {"last_build": sis.cube_freshness(src.get("cube") or "BPD_MARKETING_MONITORING", src.get("cube_max_age_hours", 30))}
            else:
                box["result"] = None
        except Exception as e:  # noqa: BLE001
            box["error"] = e

    timeout = deadline_s or (config.sources().get("sisense") or {}).get("status_timeout_s", 45)
    t = threading.Thread(target=_read, name="sisense-status", daemon=True)   # daemon: a hung call never keeps the process alive
    t.start()
    t.join(timeout)
    if t.is_alive():
        log.warning("sisense not read: no answer within %ss (AWS or Sisense not reachable); cube freshness skipped this run", timeout)
        return None
    if "error" in box:
        log.warning("sisense not read: %s", box["error"])
        return None
    return box.get("result")


def violet_status() -> dict:
    """Is Violet's Gateway API reachable with the hub's key? Cheap probe, no agent run; never raises."""
    try:
        from hub.violet_client import from_config
        return from_config(config.sources()).probe()
    except Exception as e:  # noqa: BLE001
        log.warning("violet not probed: %s", e)
        return {"reachable": False, "authenticated": False, "model_ok": False, "reason": f"probe failed ({type(e).__name__})"}


def violet_second_opinion(store: Store, client: str, run_id: str, synthetic: bool = False) -> dict:
    """After reconcile: ask Violet about the issues that still need her verdict (capped; config/hub2.yaml `violet`). Never fails the run."""
    try:
        from . import violet_check
        if synthetic:
            return {"skipped": "synthetic data: Violet is never asked about fixtures"}
        if not violet_check.settings()["on_run"]:
            return {"skipped": "off"}
        return violet_check.run(store, [client], run_id=run_id)
    except Exception as e:  # noqa: BLE001
        log.warning("violet second opinion skipped: %s", e)
        return {"reason": f"skipped ({type(e).__name__})"}


def landing_refresh(store: Store, d: Data, run_id: str, synthetic: bool = False) -> dict:
    """Before the rules: fetch the landing pages the cache lacks (approved hosts only, rate-limited, time-boxed). Never fails the run."""
    try:
        from . import landing
        if synthetic:
            return {"skipped": "synthetic data: nothing is fetched for fixtures"}
        if not landing.settings()["enabled"]:
            return {"skipped": "off"}
        return landing.refresh(store, d.ads, run_id=run_id)
    except Exception as e:  # noqa: BLE001
        log.warning("landing-page refresh skipped: %s", e)
        return {"reason": f"skipped ({type(e).__name__})"}


def run_client(store: Store, data: Data, client: str, today: date | None = None, actor: str = "rule", run_id: str | None = None) -> dict:
    today = today or data.as_of
    run_id = run_id or new_run_id(client)
    store.start_run(run_id, client, data.mode, today.isoformat())
    d = data.for_client(client)
    findings, coverage = [], {}
    landing_counts = landing_refresh(store, d, run_id, synthetic=bool(getattr(data, "synthetic", False)) or data.mode == "fixture")
    try:
        for mod in rules.ALL:
            name = mod.__name__.rsplit(".", 1)[-1]
            prefix = {"naming_keys": "NK", "delivery": "DL", "freshness": "FR", "sheet": "NM", "creative": "CR", "pipeline": "PL", "spend": "SP", "performance": "PF", "landing": "LP"}[name]
            t0 = time.time()
            try:
                if name in ("spend", "landing"):
                    fs, cov = mod.run(d, client, today, store=store, run_id=run_id)
                else:
                    fs, cov = mod.run(d, client, today)
            except Exception as e:  # noqa: BLE001  a rule that crashes is reported as not covered, never as a pass
                log.exception("rule %s failed for %s", name, client)
                fs, cov = [], {"complete": False, "evaluated": 0, "reason": f"rule error: {e}"}
            cov["seconds"] = round(time.time() - t0, 2)
            cov["findings"] = len(fs)
            for code, sub in (cov.pop("checks", None) or {}).items():   # a rule may state coverage per check code (see rules/landing.py)
                coverage[code] = {**sub, "findings": sum(1 for f in fs if f.check == code)}
            coverage[prefix] = cov
            findings += fs
        findings = grouping.group_by_sheet_row(findings, d)   # one flag per sheet cell when the sizes broke the same way
        refresh_rows = [{"source": s, "kind": "delivery", "last_load": r.get("last_load"), "last_date": r.get("last_date"), "status": "ok", "detail": r}
                        for s, r in sorted(d.facts_refresh.items())]
        refresh_rows += [{"source": s.get("label"), "kind": "sheet", "last_load": (d.sheet_refresh or {}).get("finished_at"), "last_date": s.get("sheet_modified_at"),
                          "status": (s.get("status") or "unknown").lower(), "detail": s} for s in (d.sheet_refresh or {}).get("sheets", [])]
        store.record_refresh(run_id, client, refresh_rows)
        counts = store.reconcile(run_id, client, findings, coverage, actor=actor)
        counts["findings"] = len(findings)
        counts["landing"] = landing_counts
        counts["violet"] = violet_second_opinion(store, client, run_id, synthetic=bool(getattr(data, "synthetic", False)) or data.mode == "fixture")
        counts["by_state"] = {s: sum(1 for f in findings if f.state == s) for s in ("fail", "pending", "unchecked", "pass", "info")}
        store.finish_run(run_id, "success", coverage, counts)
        return {"run_id": run_id, "client": client, "status": "success", "counts": counts, "coverage": coverage}
    except Exception as e:  # noqa: BLE001
        log.exception("run failed")
        store.finish_run(run_id, "failed", coverage, {}, error=str(e)[:500])
        return {"run_id": run_id, "client": client, "status": "failed", "error": str(e)}


def run_all(mode: str = "from_dir", path: str | None = None, clients: list[str] | None = None, today: date | None = None,
            store: Store | None = None, retries: int = 2) -> list[dict]:
    data = None
    for attempt in range(retries + 1):
        try:
            data = load(mode, path, as_of=today)
            break
        except Exception as e:  # noqa: BLE001
            log.warning("load attempt %s failed: %s", attempt + 1, e)
            if attempt == retries:
                raise
            time.sleep(2 * (attempt + 1))
    if mode != "fixture":
        sis = sisense_status()
        if sis:
            data.sisense.update(sis)
    store = store or Store(mode="fixture" if mode == "fixture" else "live")
    out = []
    for c in clients or config.clients():
        out.append(run_client(store, data, c, today=today or data.as_of))
    return out
