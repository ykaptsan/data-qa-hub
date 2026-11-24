"""Build one snapshot of everything the hub knows. Runs daily; the UI reads it.

    python -m hub.snapshot            # live, against Snowflake
    python -m hub.snapshot --fixture  # from data/fixtures/*.json (no Snowflake)
    python -m hub.snapshot --from data/live   # from rows pulled some other way (e.g. the Snowflake connector in Claude)
"""
from __future__ import annotations

import json
import sys
from datetime import date, datetime
from pathlib import Path

from . import checks, config, performance
from .flags import Flag, unchecked
from .sisense_client import SisenseClient
from . import violet_client

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
FIX = DATA / "fixtures"


ROWS_DIR: Path | None = None   # set by --from: read rows from this directory instead of Snowflake


def _load(name: str, fixture: bool, params=None) -> list[dict]:
    if fixture or ROWS_DIR:
        p = (FIX if fixture else ROWS_DIR) / f"{name}.json"
        if not p.exists():
            if fixture:
                return []
            raise FileNotFoundError(f"{p} missing; pull it first")
        return json.loads(p.read_text())
    from . import snowflake_client as sf
    return sf.query_file(name, params)


def _family(channel: str) -> str:
    c = (channel or "").upper()
    if "SEARCH" in c or "SEM" in c or "BING" in c:
        return "SEARCH"
    if "YOUTUBE" in c:
        return "YOUTUBE"
    if "OTT" in c or "CTV" in c or "HULU" in c:
        return "OTT_CTV"
    if "VIDEO" in c or "PVID" in c:
        return "VIDEO"
    if "RICH" in c:
        return "RICH_MEDIA"
    if "AUDIO" in c:
        return "AUDIO"
    if "DISPLAY" in c or "NATIVE" in c or "GEOFENC" in c:
        return "DISPLAY"
    return "SOCIAL"


def build(fixture: bool = False) -> dict:
    src = config.sources()
    specs = config.naming_specs()
    tmap = config.table_map()
    client_spec = {c: v["naming_spec"] for c, v in src["clients"].items()}
    flags: list[Flag] = []
    notes: list[str] = []

    failed_sections: list[str] = []

    def section(name, fn, *args, **kw):
        try:
            rows = _load(name, fixture, kw.pop("params", None))
            flags.extend(fn(rows, *args, **kw))
            return rows
        except Exception as e:  # a check that could not run is reported, never skipped
            notes.append(f"{name}: {e}")
            failed_sections.append(name)
            for c in src["clients"]:
                flags.append(unchecked(c, "pipeline" if name in ("gaps", "stages") else "reconciliation", name, str(e)[:200]))
            return []

    ads = section("ads", checks.check_ad_rows, specs, client_spec)
    ad_tabs = {(a.get("client"), a.get("tab")) for a in ads}
    section("loader_issues", checks.check_loader_issues, ad_tabs)
    gaps = section("gaps", checks.check_gaps)
    stages = section("stages", checks.check_stages, tmap.get("signed_off", False),
                     params={"fresh_days": tmap["stages"][-1].get("fresh_within_days", 5)})
    # Reverse direction: delivering names on no sheet. DIM_ALL names clients its own way.
    delivery_to_hub = {v.get("delivery_client", c): c for c, v in src["clients"].items()}
    delivery_to_hub.update({c: c for c in src["clients"]})
    unsheeted_skipped: dict[str, int] = {}

    def _unsheeted(rows, cmap):
        keep = []
        for r in rows:
            if (r.get("client") or "") in cmap:
                keep.append(r)
            else:
                unsheeted_skipped[r.get("client") or "(blank)"] = unsheeted_skipped.get(r.get("client") or "(blank)", 0) + 1
        return checks.check_unsheeted(keep, cmap)
    unsheeted = section("unsheeted", _unsheeted, delivery_to_hub)
    if unsheeted_skipped:
        notes.append("unsheeted: skipped delivering names for clients not in config/sources.yaml: "
                     + ", ".join(f"{k} ({n})" for k, n in sorted(unsheeted_skipped.items(), key=lambda kv: -kv[1])))
    # Performance rows come from the delivery view, which names clients its own way.
    delivery_to_hub = {v.get("delivery_client", c): c for c, v in src["clients"].items()}
    delivery_to_hub.update({c: c for c in src["clients"]})   # hub names are valid too
    skipped: dict[str, int] = {}

    def _map_kpi_rows(rows):
        kept = []
        for r in rows:
            hub_name = delivery_to_hub.get(r.get("client") or "")
            if hub_name:
                kept.append({**r, "client": hub_name})
            else:
                skipped[r.get("client") or "(blank)"] = skipped.get(r.get("client") or "(blank)", 0) + 1
        return kept

    kpi_rows = section("weekly_kpi", lambda rows, fam: performance.check_weekly(_map_kpi_rows(rows), fam), _family)
    if skipped:
        notes.append("performance: skipped delivery rows for clients not in config/sources.yaml: "
                     + ", ".join(f"{k} ({n})" for k, n in sorted(skipped.items(), key=lambda kv: -kv[1])))
    try:
        pacing = _load("pacing", fixture)
    except Exception as e:
        notes.append(f"pacing: {e}")
        failed_sections.append("pacing")
        pacing = []

    # What each check had to look at, per client (the run sheet shows "N rows checked")
    check_context: dict = {"failed_sections": failed_sections, "by_client": {}}
    kpi_rows_by_client: dict[str, set] = {}
    for c in src["clients"]:
        cc = check_context["by_client"].setdefault(c, {})
        cc["ads_rows"] = sum(1 for a in ads if a.get("client") == c)
        cc["stage_rows"] = sum(1 for s_ in stages if s_.get("client") == c)
        cc["gap_rows"] = sum(1 for g in gaps if g.get("client") == c)
        cc["unsheeted_rows"] = sum(1 for u in (unsheeted or []) if delivery_to_hub.get(u.get("client") or "") == c)
        cc["pacing_rows"] = sum(1 for p_ in pacing if p_.get("client") == c and (p_.get("budget") or 0) > 0)
        cc["kpi_series"] = len({(k.get("campaign"), k.get("channel")) for k in _map_kpi_rows(kpi_rows) if k.get("client") == c})
        as_of = [str(g.get("data_as_of")) for g in gaps if g.get("client") == c and g.get("data_as_of")]
        cc["data_as_of"] = max(as_of) if as_of else None

    # Sisense: every client dashboard reads one ElastiCube that rebuilds daily, so the
    # dashboard figures are only as fresh as the last successful build.
    sis_cfg = src["sisense"]
    sis = SisenseClient(sis_cfg["base_url"], sis_cfg.get("secret_name") or None, sis_cfg.get("source_overrides"))
    sisense_info: dict = {"available": sis.available(), "cube": sis_cfg.get("cube"), "last_build": None, "dashboards": {},
                          "unreachable": {}}
    if sis.available():
        for c, v in src["clients"].items():
            for d in v.get("dashboards", []):
                try:
                    sis.dashboard(d["id"])
                except Exception as e:
                    sisense_info["unreachable"].setdefault(c, []).append(d["label"])
                    notes.append(f"sisense: {d['label']} ({d['id']}) could not be read: {str(e)[:120]}")
        try:
            fresh = sis.cube_freshness(sis_cfg.get("cube") or "BPD_MARKETING_MONITORING", sis_cfg.get("cube_max_age_hours", 30))
            sisense_info["last_build"] = fresh
            if fresh["stale"]:
                when = str(fresh.get("completed") or "")[:16].replace("T", " ")
                for c, v in src["clients"].items():
                    if v.get("dashboards"):
                        labels = ", ".join(d["label"] for d in v["dashboards"])
                        flags.append(Flag(client=c, layer="pipeline", kind="CUBE_STALE", severity="internal", stage="dashboard",
                                          title=f"The {labels} dashboards show data from {when or 'an unknown time'} UTC",
                                          why=(f"Every client dashboard reads the Sisense cube {fresh['cube']}, which rebuilds at 15:00 UTC. "
                                               f"Its last build {('finished ' + when + ' UTC') if when else 'time is unknown'}"
                                               f"{' with status ' + str(fresh.get('status')) if fresh.get('status') not in (None, 'done') else ''}. "
                                               "Until it builds again the dashboards do not show what Snowflake holds."),
                                          evidence=fresh))
        except Exception as e:
            notes.append(f"sisense: {e}")
            failed_sections.append("sisense")
            for c, v in src["clients"].items():
                for d in v.get("dashboards", []):
                    flags.extend(sis.unchecked_flags(c, d["label"]))
    else:
        failed_sections.append("sisense")
        for c, v in src["clients"].items():
            for d in v.get("dashboards", []):
                flags.extend(sis.unchecked_flags(c, d["label"]))
    # Which Snowflake views feed each dashboard, from config/table_map.yaml (scripts/build_table_map.py)
    for d in tmap.get("dashboards", []) or []:
        sisense_info["dashboards"][d["id"]] = {"client": d["client"], "label": d["label"], "sisense_title": d.get("sisense_title"),
                                               "widgets": d.get("widgets"), "widgets_with_data": d.get("widgets_with_data"),
                                               "cube_tables": [t["table"] for t in d.get("cube_tables", [])],
                                               "snowflake_sources": d.get("snowflake_sources", [])}

    violet = violet_client.from_config(src).probe()   # cheap: /models and /about, no agent run

    # One flag per problem, not one per row
    flags = checks.group_row_flags(checks.drop_loader_duplicates(flags))

    # Severity ordering + per-client rollups
    sev_rank = {"client_visible": 0, "internal": 1, "warning": 2}
    fl = sorted((f.to_dict() for f in flags),
                key=lambda f: (f["state"] == "unchecked", sev_rank.get(f["severity"], 3), -len(f.get("items") or []), f["client"], f["title"]))
    per_client = {}
    for f in fl:
        pc = per_client.setdefault(f["client"], {"client_visible": 0, "internal": 0, "warning": 0, "unchecked": 0})
        pc["unchecked" if f["state"] == "unchecked" else f["severity"]] += 1
    clean = [c for c in src["clients"] if c not in per_client or not any(v for k, v in per_client[c].items() if k != "unchecked")]

    counts = checks.stage_counts(stages)
    total = {k: sum(c[k] for c in counts.values()) for k in ("sheet", "dim_all", "facts", "placement", "dashboard", "fresh")} if counts else {}

    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "as_of": date.today().isoformat(),
        "mode": "fixture" if fixture else ("live" if ROWS_DIR is None else f"live (rows from {ROWS_DIR.relative_to(ROOT) if ROWS_DIR.is_relative_to(ROOT) else ROWS_DIR})"),
        "table_map_signed_off": tmap.get("signed_off", False),
        "violet_available": violet["authenticated"] and violet["model_ok"],
        "violet": violet,
        "sisense_available": sis.available(),
        "sisense": sisense_info,
        "check_context": check_context,
        "stages": tmap["stages"],
        "stage_counts": {"total": total, "by_client": counts},
        "clients": list(src["clients"].keys()),
        "sources": {c: {"sheets": len(v.get("sheets", [])), "dashboards": len(v.get("dashboards", [])),
                        "sheet_list": v.get("sheets", []), "dashboard_list": v.get("dashboards", [])}
                    for c, v in src["clients"].items()},
        "clean_clients": clean,
        "per_client": per_client,
        "flags": fl,
        "pacing": [{k: (str(v) if isinstance(v, (date, datetime)) else v) for k, v in p.items()} for p in pacing],
        "notes": notes,
    }


def main():
    global ROWS_DIR
    fixture = "--fixture" in sys.argv
    if "--from" in sys.argv:
        ROWS_DIR = Path(sys.argv[sys.argv.index("--from") + 1]).resolve()
    snap = build(fixture=fixture)
    out = DATA / "snapshot.json"
    out.write_text(json.dumps(snap, indent=1, default=str))
    print(f"wrote {out} ({len(snap['flags'])} flags, mode={snap['mode']})")
    if snap["notes"]:
        print("notes:", *snap["notes"], sep="\n  ")


if __name__ == "__main__":
    main()
