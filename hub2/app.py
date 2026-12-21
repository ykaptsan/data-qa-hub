"""FastAPI for the review hub: JSON API plus the single-page site. Client scope is enforced here from
the X-Hub-User header (set by the BPD access proxy); the browser never decides what it may see.
"""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from . import agenda as ag
from . import config, landing, plain, sheetlink, where
from .ingest import load
from .rules import naming_keys
from .store import WORKFLOW, Store

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web2"
# Plain words for every rule id, for the Key page and the lists (the id stays visible for the register).
CHECK_LABELS = {
    "NK-SHEET-DUP": "Same naming key on more than one sheet row", "NK-NO-MAPPING": "Sheet key has no Snowflake mapping",
    "NK-AMBIGUOUS": "Sheet key maps to more than one Snowflake key", "NK-CROSS-CLIENT": "Sheet key is filed under another client in Snowflake",
    "NK-NO-DELIVERY": "Live and mapped, but no delivery record", "NK-MISSING-TRACKER": "Delivering in Snowflake, on no traffic sheet",
    "DL-ZERO": "Delivery rows exist but every one has zero impressions", "DL-STOPPED": "Live on the sheet, delivery stopped",
    "DL-WHILE-PAUSED": "Paused or cancelled on the sheet, still delivering", "DL-AFTER-END": "Delivering after the sheet end date",
    "DL-DC-MISSING": "Launched, Data Confirmation is blank",
    "DL-BS-BLANK": "Delivering, but Buyer Status on the sheet is blank",
    "FR-SOURCE-STALE": "Delivery source is stale or has no refresh evidence", "FR-SHEET-LOAD": "Sheet loader run failed or a sheet did not load",
    "FR-SHEET-EDIT": "How long since the sheet was last edited",
    "NM-UTM-MISMATCH": "UTM does not match the approved mapping", "NM-UTM-MAPPING": "UTM-to-dimension mapping not approved yet",
    "NM-SHEET-BAD_DATE": "A date cell on the sheet could not be read", "NM-SHEET-LIVE_AFTER_END": "Buyer Status is Live past the end date",
    "NM-SHEET-AD_NAME_SHAPE": "Ad name does not fit the naming convention", "NM-SHEET-DATE_CLAMPED": "A date fell outside the campaign window",
    "NM-SHEET-UNKNOWN_STATUS": "Unknown status value on the sheet", "NM-SHEET-NO_AD_NAME": "Ad name is blank on the sheet",
    "NM-SHEET-DATE_FROM_TEXT": "A date was read from free text", "NM-SHEET-BAD_MONEY": "A budget cell is not a number",
    "NM-SHEET-END_BEFORE_LAUNCH": "End date is before the launch date",
    "CR-NAME": "Creative name differs between sheet, Snowflake and the naming convention", "CR-VARIANT": "Variant differs or cannot be read",
    "CR-ROTATION": "Rotation timing cannot be checked (no planned dates on the sheet)",
    "PL-STOP-DIM_ALL": "Data stops before Dimensions (DIM_ALL)", "PL-STOP-V_FACTS_AD": "Data stops before the Sisense data (V_FACTS_AD)",
    "PL-STOP-DIM_PLACEMENT": "Data stops before Placements (DIM_PLACEMENT)", "PL-STOP-V_THIRDBASE_DAILY": "Data stops before Violet's view (V_THIRDBASE_DAILY)",
    "PL-SISENSE-TIEOUT": "Sisense UCM Investment tie-out to Snowflake Ad Cost", "PL-SISENSE-CUBE": "Sisense cube build freshness",
    "SP-PACING": "Spend pacing against plan", "SP-PLAN-CHANGED": "Tracker plan changed since first captured", "SP-LIST-SPEND": "UCSF list spending (tracked separately)",
    "PF-KPI-BREAK": "Weekly KPI broke from its baseline", "PF-NEXTDOOR": "Nextdoor performance (off until the KPI is confirmed)", "PF-REACH": "Reach is not in the data",
    "LP-BROKEN": "Landing page is broken (invalid, not found, error page, redirect loop or not a web page)", "LP-REDIRECT": "Landing page redirects off the approved hosts",
    "LP-UNVERIFIED": "Landing page could not be verified (blocked, rate-limited, timed out)", "LP-NOT-APPROVED": "Landing-page host is not on the approved list (never opened)",
    "LP-BLANK": "Live row has no Landing Page URL",
}
CHECK_NAMES = {
    "NK": "Naming keys, both directions", "DL": "Delivery and status", "FR": "Freshness", "NM": "Naming and UTMs on the sheet",
    "CR": "Creative names and variants", "PL": "Pipeline and Sisense", "SP": "Spend and pacing", "PF": "Performance", "LP": "Landing pages",
}


def make_app(mode: str = "live", data_path: str | None = None, store: Store | None = None) -> FastAPI:
    app = FastAPI(title="Data QA Hub (review)", version="0.1")
    store = store or Store(mode=mode)
    state = {"data": None, "loaded_at": None}

    def data():
        if state["data"] is None:
            state["data"] = load("fixture" if mode == "fixture" else "from_dir", data_path)
            state["loaded_at"] = datetime.now().isoformat(timespec="seconds")
        return state["data"]

    def scope(x_hub_user: str | None = Header(default=None)) -> dict:
        return config.user_scope(x_hub_user)

    def need_client(client: str, sc: dict) -> str:
        if client not in sc["clients"]:
            raise HTTPException(404, "Unknown client or no access")
        return client

    @app.get("/api/me")
    def me(sc: dict = Depends(scope)):
        return {**sc, "mode": mode, "data": {"label": data().label, "as_of": data().as_of.isoformat(), "synthetic": data().synthetic, "missing": data().missing},
                "workflow": WORKFLOW, "checks": CHECK_NAMES, "check_labels": CHECK_LABELS,
                "violet": {k: v for k, v in __import__("hub2.violet_check", fromlist=["settings"]).settings().items() if k in ("on_run", "severities", "max_per_run")}}

    @app.get("/api/overview")
    def overview(sc: dict = Depends(scope)):
        out = []
        for c in sc["clients"]:
            issues = store.issues([c])
            out.append({"client": c, **_counts(issues), "runs": store.last_runs(c)})
        return {"clients": out, "as_of": data().as_of.isoformat(), "synthetic": data().synthetic}

    @app.get("/api/clients/{client}/summary")
    def client_summary(client: str, sc: dict = Depends(scope)):
        need_client(client, sc)
        d = data().for_client(client)
        issues = store.issues([client])
        runs = store.last_runs(client)
        run_id = (runs.get("last_success") or {}).get("run_id")
        src = config.sources()["clients"].get(client, {})
        return {
            "client": client, "as_of": d.as_of.isoformat(), "synthetic": d.synthetic, "runs": runs,
            "coverage": (runs.get("last_success") or {}).get("coverage", {}),
            "counts": _counts(issues), "by_check": _by_check(issues), "by_platform": _by_platform(issues),
            "naming_keys": naming_keys.summary(d, client),
            "refresh": store.refresh_for(run_id, client) if run_id else [],
            "sheets": src.get("sheets", []), "dashboards": src.get("dashboards", []),
            "verified_live": client in [config.hub2()["verified_slice"]["client"]] or not d.synthetic,
            "verified_slice": config.hub2()["verified_slice"],
            "attention": _attention(issues),
            "creatives": _creatives(d),
            "pipeline": _pipeline(d),
            "landing_pages": _landing(d, store),
        }

    @app.get("/api/issues")
    def issues(sc: dict = Depends(scope), client: str | None = None, platform: str | None = None, campaign: str | None = None,
               check: str | None = None, status: str | None = None, state: str | None = None, severity: str | None = None,
               owner: str | None = None, age: str | None = None, needs_team_input: bool = False, regressed: bool = False,
               overdue: bool = False, open_only: bool = False, q: str | None = None, violet: str | None = None, verified_by: str | None = None):
        clients = [client] if client else sc["clients"]
        if client and client not in sc["clients"]:
            raise HTTPException(404, "Unknown client or no access")
        rows = store.issues(clients, {"platform": platform, "campaign": campaign, "check": check, "status": status, "state": state,
                                      "severity": severity, "owner": owner, "needs_team_input": needs_team_input, "regressed": regressed,
                                      "open_only": open_only, "q": None, "violet": violet, "verified_by": verified_by})
        for r in rows:
            r["plain"] = plain.describe(r)
        where.annotate(rows, {r["issue_key"]: (r["plain"].get("title") or r["title"]) for r in rows})
        if q:
            ql = q.lower()
            rows = [r for r in rows if any(ql in str(v or "").lower() for v in (r["title"], r["observed"], r["campaign"], json.dumps(r["grain"]), r["plain"].get("title"))) or where.matches(r, q)]
        today = date.today()
        if age:
            lo, hi = {"today": (0, 1), "week": (0, 7), "older": (7, 10_000), "month": (30, 10_000)}.get(age, (0, 10_000))
            rows = [r for r in rows if lo <= (today - date.fromisoformat(r["first_seen"][:10])).days < hi]
        if overdue:
            rows = [r for r in rows if r["status"] != "Verified" and (today - date.fromisoformat(r["first_seen"][:10])).days >= 7 and r["machine_state"] in ("fail", "unknown")]
        # Already on this week's agenda? One lookup per client (Yaniv, 2026-12-08: say it in the list, not only on the issue page).
        wk = ag.week_of().isoformat()
        on: dict[str, set] = {}
        for r in rows:
            if r["client"] not in on:
                a = store.agenda(r["client"], wk, wk, create=False)
                on[r["client"]] = {it["issue_key"] for it in (a or {}).get("items", [])}
            r["on_agenda"] = r["issue_key"] in on[r["client"]]
        return {"issues": rows, "total": len(rows)}

    @app.get("/api/issues/{key}")
    def issue(key: str, sc: dict = Depends(scope)):
        i = store.issue(key)
        if not i or i["client"] not in sc["clients"]:
            raise HTTPException(404, "No such issue")
        i["plain"] = plain.describe(i)
        siblings = store.issues([i["client"]])
        for s in siblings:
            s["plain"] = plain.describe(s)
        where.annotate(siblings, {s["issue_key"]: (s["plain"].get("title") or s["title"]) for s in siblings})
        i["where"] = next((s["where"] for s in siblings if s["issue_key"] == key), where.resolve(i))
        i["sheet_rows"] = _sheet_rows(i, data().for_client(i["client"]), store)
        i["agenda_line"] = ag.agenda_line(i)
        return i

    @app.post("/api/issues/{key}")
    def update_issue(key: str, body: dict, sc: dict = Depends(scope)):
        i = store.issue(key)
        if not i or i["client"] not in sc["clients"]:
            raise HTTPException(404, "No such issue")
        try:
            return store.update_issue(key, actor=sc["name"] or "someone", status=body.get("status"), owner=body.get("owner"), note=body.get("note"),
                                      expected_version=body.get("version"))
        except ValueError as e:
            raise HTTPException(409 if str(e) == "stale" else 400, str(e))

    @app.put("/api/issues/{key}/notes/{event_id}")
    def edit_note(key: str, event_id: int, body: dict, sc: dict = Depends(scope)):
        i = store.issue(key)
        if not i or i["client"] not in sc["clients"]:
            raise HTTPException(404, "No such issue")
        if not (body.get("note") or "").strip():
            raise HTTPException(400, "a note cannot be emptied; keep at least a few words")
        try:
            return store.update_note(key, event_id, sc["name"] or "someone", body["note"])
        except KeyError:
            raise HTTPException(404, "No such note")

    @app.get("/api/clients/{client}/agenda")
    def agenda_weeks(client: str, sc: dict = Depends(scope)):
        need_client(client, sc)
        return {"weeks": store.agenda_weeks(client), "current": ag.week_of().isoformat()}

    @app.get("/api/clients/{client}/agenda/{week}")
    def agenda_get(client: str, week: str, sc: dict = Depends(scope)):
        need_client(client, sc)
        wk = ag.week_of(date.fromisoformat(week))
        a = store.agenda(client, wk.isoformat(), wk.isoformat())
        d = data().for_client(client)
        # the drafts read the client's open issues (plain wording + where to look), the same rows the issue queue shows
        open_rows = store.issues([client], {"open_only": True})
        for r in open_rows:
            r["plain"] = plain.describe(r)
        where.annotate(open_rows, {r["issue_key"]: (r["plain"].get("title") or r["title"]) for r in open_rows})
        pre = ag.prefill(d, client, wk, issues=open_rows)
        issues = [store.issue(it["issue_key"]) for it in a["items"]]
        issues = [{**i, "plain": plain.describe(i), "latest_note": ag.latest_note(i.get("events"))} for i in issues if i]
        for i in issues:
            i["where"] = where.resolve(i)
            i["agenda_line"] = ag.agenda_line(i)
        secs = []
        for key, head, who, prompt in ag.SECTIONS:
            s = a["sections"].get(key)
            secs.append({"key": key, "heading": head, "group": ag.GROUP_OF.get(key), "owner": who, "prompt": prompt, "prefill": pre.get(key, ""), "text": (s or {}).get("text", ""),
                         "saved": s is not None, "updated_by": (s or {}).get("updated_by"), "updated_at": (s or {}).get("updated_at")})
        text = {s["key"]: (s["text"] if s["saved"] else s["prefill"]) for s in secs}
        url = next((f"https://docs.google.com/spreadsheets/d/{sh['id']}" for sh in config.sources()["clients"].get(client, {}).get("sheets", []) if sh.get("kind") == "INTERNAL"), "")
        groups = [{"key": g, "heading": gh, "sections": keys} for g, gh, keys in ag.GROUPS]
        sd = config.sources()["clients"].get(client, {}).get("sync_doc") or {}
        doc = {"id": sd.get("id"), "title": sd.get("title"), "url": f"https://docs.google.com/document/d/{sd['id']}/edit"} if sd.get("id") else None
        no_doc_reason = None if doc else (config.sources()["clients"].get(client, {}).get("sync_doc_note") or None)   # e.g. Adventist: not a client in 2027
        return {**a, "client_short": ag.SHORT.get(client, client), "groups": groups, "sections": secs, "issues": issues,
                "markdown": ag.render_markdown(client, a, text, issues, url), "slack": ag.render_slack(client, a, text, issues),
                "doc": doc, "no_doc_reason": no_doc_reason, "doc_lines": ag.doc_lines(text, issues), "share_url": f"/#/client/{_slug(client)}/agenda/{wk.isoformat()}"}

    @app.put("/api/clients/{client}/agenda/{week}/sections/{key}")
    def agenda_section(client: str, week: str, key: str, body: dict, sc: dict = Depends(scope)):
        need_client(client, sc)
        if key not in {k for k, *_ in ag.SECTIONS}:
            raise HTTPException(400, "unknown section")
        wk = ag.week_of(date.fromisoformat(week))
        a = store.agenda(client, wk.isoformat(), wk.isoformat())
        store.set_section(a["id"], key, body.get("text", ""), sc["name"] or "someone")
        return {"ok": True}

    @app.post("/api/clients/{client}/agenda/{week}/items")
    def agenda_add(client: str, week: str, body: dict, sc: dict = Depends(scope)):
        need_client(client, sc)
        i = store.issue(body.get("issue_key", ""))
        if not i or i["client"] != client:
            raise HTTPException(400, "issue not found for this client")
        wk = ag.week_of(date.fromisoformat(week))
        a = store.agenda(client, wk.isoformat(), wk.isoformat())
        store.add_item(a["id"], i["issue_key"], sc["name"] or "someone", body.get("note", ""))
        return {"ok": True}

    @app.delete("/api/clients/{client}/agenda/{week}/items/{key}")
    def agenda_remove(client: str, week: str, key: str, sc: dict = Depends(scope)):
        need_client(client, sc)
        wk = ag.week_of(date.fromisoformat(week))
        a = store.agenda(client, wk.isoformat(), wk.isoformat(), create=False)
        if a:
            store.remove_item(a["id"], key)
        return {"ok": True}

    @app.get("/api/runs")
    def runs(sc: dict = Depends(scope), client: str | None = None):
        if client and client not in sc["clients"]:
            raise HTTPException(404, "Unknown client or no access")
        return {"runs": store.runs(client, 50, clients=sc["clients"])}

    @app.get("/api/clients/{client}/plan/{campaign}")
    def plan(client: str, campaign: str, sc: dict = Depends(scope)):
        need_client(client, sc)
        return {"history": store.plan_history(client, campaign)}

    @app.get("/api/health")
    def health():
        from .engine import violet_status
        return {"ok": True, "mode": mode, "store": store.path, "violet": violet_status()}

    @app.get("/")
    def index():
        # Always revalidate the page itself, so a new build is picked up on the next load.
        return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/web2/{name}")
    def static(name: str):
        p = WEB / name
        if not p.exists() or ".." in name:
            raise HTTPException(404)
        return FileResponse(p)

    return app


def _attention(issues: list[dict]) -> list[dict]:
    """Client-visible failing issues for the Start here cards, with the where-to-look prefix worked out across the whole client."""
    rows = [{**i, "plain": plain.describe(i)} for i in issues]
    where.annotate(rows, {r["issue_key"]: (r["plain"].get("title") or r["title"]) for r in rows})
    return [r for r in rows if r["status"] != "Verified" and r["machine_state"] == "fail" and r["severity"] == "client_visible"][:8]


def _slug(s: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _counts(issues: list[dict]) -> dict:
    c = {"open": 0, "failing": 0, "pending": 0, "unchecked": 0, "needs_team_input": 0, "regressed": 0, "client_visible": 0, "hub_closed": 0, "by_status": {s: 0 for s in WORKFLOW}}
    for i in issues:
        c["by_status"][i["status"]] = c["by_status"].get(i["status"], 0) + 1
        if i["status"] != "Verified":
            c["open"] += 1
            if i["machine_state"] == "fail":
                c["failing"] += 1
                if i["severity"] == "client_visible":
                    c["client_visible"] += 1
        if i["machine_state"] == "pending":
            c["pending"] += 1
        if i["machine_state"] == "unchecked":
            c["unchecked"] += 1
        if (i.get("verified_by") or "") == "hub":
            c["hub_closed"] += 1
        if i["needs_team_input"] and i["status"] != "Verified":
            c["needs_team_input"] += 1
        if i["regressed"]:
            c["regressed"] += 1
    return c


def _by_check(issues: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for i in issues:
        p = i["check"].split("-")[0]
        d = out.setdefault(p, {"prefix": p, "name": CHECK_NAMES.get(p, p), "failing": 0, "pending": 0, "unchecked": 0, "info": 0, "verified": 0})
        if i["status"] == "Verified":
            d["verified"] += 1
        elif i["machine_state"] == "fail":
            d["failing"] += 1
        elif i["machine_state"] in ("pending", "unchecked"):
            d[i["machine_state"]] += 1
        else:
            d["info"] += 1
    return [out[k] for k in CHECK_NAMES if k in out]


def _by_platform(issues: list[dict]) -> list[dict]:
    out: dict[str, dict] = {}
    for i in issues:
        p = i.get("platform") or "(none)"
        d = out.setdefault(p, {"platform": p, "failing": 0, "open": 0})
        if i["status"] != "Verified":
            d["open"] += 1
            if i["machine_state"] == "fail":
                d["failing"] += 1
    return sorted(out.values(), key=lambda x: -x["failing"])


def _sheet_rows(i: dict, d, store: Store) -> list[dict]:
    """Evidence rows -> links to the exact traffic-sheet row, plus the cached landing-page result for the row's URL.
    Resolved at read time from the current load and config/sheet_tabs.yaml; the stored evidence stays as the rule wrote it."""
    rows = sheetlink.resolve_rows((i.get("evidence") or {}).get("rows") or [], d.ads)
    s = landing.settings()
    urls = sorted({a["landing_url"].strip() for r in rows for a in r["ads"] if a.get("landing_url") and a["landing_url"].strip()})
    cache = store.landing_get(urls) if urls else {}
    key = (i.get("grain") or {}).get("naming_key")
    for r in rows:
        ads = [a for a in r["ads"] if not key or a.get("naming_key") == key] or r["ads"]
        seen, out = set(), []
        for a in ads:
            u = (a.get("landing_url") or "").strip()
            if u in seen:
                continue
            seen.add(u)
            out.append(_landing_result(u, cache.get(u), s))
        r["landing"] = out
        r["loaded"] = (ads[0].get("load_id") if ads else None)
        r.pop("ads", None)
    return rows


def _landing_result(url: str, r: dict | None, s: dict) -> dict:
    """{url, status, label, detail, final_url, title, checked_at}. The status words are the page's: works / broken /
    unverified / redirect / not_approved / blank. Approval is re-checked at read time, so a host taken off the list stops showing results."""
    if not url:
        return {"url": "", "status": "blank", "label": "No landing page URL on this row", "detail": "", "checked_at": None}
    r = landing.judge(url, r, s)
    lab = {"works": "Works", "broken": "Broken link", "unverified": "Couldn't verify", "redirect": "Unexpected redirect", "not_approved": "Not checked"}.get(r["status"], r["status"])
    if r["status"] == "unverified" and not r.get("checked_at"):
        lab = "Not checked yet"
        if not s["enabled"]:
            r = {**r, "reason": r["reason"] + "; landing-page checks are off"}
    detail = r.get("reason") or ""
    if r["status"] == "works":
        detail = r.get("title") or r.get("final_url") or ""
        if (r.get("hops") or 0) > 0 and r.get("final_url") and r.get("final_url") != url:
            detail = (detail + " · " if detail else "") + f"after {r['hops']} redirect{'s' if r['hops'] != 1 else ''} to {r['final_url']}"
    return {"url": url, "status": r["status"], "label": lab, "detail": detail, "final_url": r.get("final_url"), "title": r.get("title"),
            "http_status": r.get("http_status"), "checked_at": r.get("checked_at")}


def _landing(d, store: Store) -> dict:
    """Counts for the client page: live rows by landing-page outcome. Unchecked rows are never counted as working."""
    s = landing.settings()
    live = [a for a in d.ads if (a.get("expected_state") or "") == "SHOULD_BE_LIVE"]
    urls = landing.urls_in_scope(live)
    cache = store.landing_get(urls) if urls else {}
    counts = {"works": 0, "broken": 0, "redirect": 0, "unverified": 0, "not_approved": 0, "blank": 0}
    hosts: dict[str, int] = {}
    latest = None
    for a in live:
        u = (a.get("landing_url") or "").strip()
        if not u:
            counts["blank"] += 1
            continue
        r = landing.judge(u, cache.get(u), s)
        st = r.get("status") or "unverified"
        counts[st if st in counts else "unverified"] += 1
        if st == "not_approved":
            h = landing.host_of(u) or "(invalid)"
            hosts[h] = hosts.get(h, 0) + 1
        if r.get("checked_at") and (latest is None or r["checked_at"] > latest):
            latest = r["checked_at"]
    return {"enabled": s["enabled"], "approved_hosts": s["approved_hosts"], "live_rows": len(live), "distinct_urls": len(urls), "counts": counts,
            "hosts_not_approved": sorted(hosts.items(), key=lambda x: -x[1]), "last_checked": latest}


def _pipeline(d) -> list[dict]:
    """How many live names reach each stage between the sheet and the dashboards (sql/stages.sql rows)."""
    from .findings import norm_key
    from .rules.pipeline import STAGES
    seen: dict[str, dict] = {}
    for s in d.stages:
        k = norm_key(s.get("naming_convention"))
        if k and k not in seen:
            seen[k] = s
    rows = list(seen.values())
    out = [{"key": "sheet", "label": "Traffic sheet", "reached": len(rows), "stops": 0}]
    labels = {"in_dim_all": "Dimensions", "in_facts": "Sisense data", "in_placement": "Placements", "in_dashboard_view": "Violet's view"}
    for n, (flag, label, table) in enumerate(STAGES):
        if not any(flag in s for s in rows):
            break   # this stage was not read (older stage rows); stop here rather than count it as missing
        reached = sum(1 for s in rows if s.get(flag))
        # "stops here" = this is the first stage the name is missing from
        stops = sum(1 for s in rows if not s.get(flag) and all(s.get(f) for f, _, _ in STAGES[:n]))
        out.append({"key": flag, "label": labels.get(flag, flag), "check": f"PL-STOP-{label}", "table": table, "reached": reached, "stops": stops})
    return out


def _creatives(d) -> list[dict]:
    """First and last delivery per creative, for the client page (rotation evidence)."""
    from .findings import norm_key
    by_key = {}
    for f in d.facts_keys:
        if f.get("fact_rows"):
            k = norm_key(f.get("naming_key"))
            cur = by_key.setdefault(k, {"first": f.get("first_date"), "last": f.get("last_date"), "impressions": 0})
            cur["first"] = min(cur["first"] or "9999", f.get("first_date") or "9999")
            cur["last"] = max(cur["last"] or "", f.get("last_date") or "")
            cur["impressions"] += f.get("impressions") or 0
    rows = []
    for a in d.ads:
        if a.get("expected_state") != "SHOULD_BE_LIVE":
            continue
        k = norm_key(a.get("naming_key"))
        if k in by_key:
            rows.append({"campaign": a.get("campaign_name"), "platform": a.get("channel"), "creative": a.get("creative_name"), "launch": a.get("launch_date"),
                         "first_delivery": by_key[k]["first"], "last_delivery": by_key[k]["last"], "impressions": by_key[k]["impressions"]})
    return sorted(rows, key=lambda r: (r["campaign"] or "", r["platform"] or "", r["creative"] or ""))[:400]


app = make_app()
