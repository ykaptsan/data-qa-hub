"""Rebuild the generated half of config/table_map.yaml from the live Sisense API.

    set -a; source .env; set +a
    python scripts/build_table_map.py

Everything above the GENERATED marker (the hand-written pipeline stages and
the sign-off) is kept as is. Below it: the cube's lineage (cube table ->
Snowflake view) and, per dashboard in config/sources.yaml, which cube tables
its widgets read and therefore which Snowflake views feed it.
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hub import config  # noqa: E402
from hub.sisense_client import SisenseClient  # noqa: E402

TARGET = ROOT / "config" / "table_map.yaml"
MARKER = "# ---- GENERATED below by scripts/build_table_map.py; edit above, rerun to refresh ----"


def main() -> int:
    src = config.sources()
    sis_cfg = src["sisense"]
    sis = SisenseClient(sis_cfg["base_url"], sis_cfg.get("secret_name") or None, sis_cfg.get("source_overrides"))
    if not sis.available():
        print("SISENSE_SECRET_NAME is not set; nothing written", file=sys.stderr)
        return 1

    cube_title = sis_cfg.get("cube") or "BPD_MARKETING_MONITORING"
    lineage = sis.cube_lineage(cube_title)
    cube_tables = {}
    for name in lineage["table_names"]:
        t = lineage["tables"][name]
        entry = {"kind": t["kind"], "snowflake": t.get("snowflake", [])}
        if t["kind"] == "custom":
            entry["built_from"] = t.get("built_from", [])
        cube_tables[name] = entry

    dashboards = []
    for client, v in src["clients"].items():
        for d in v.get("dashboards", []):
            m = sis.dashboard_table_map(d["id"])
            m.pop("widget_rows")
            print(f"{client}: {d['label']} ({m['title']}) {m['widgets_with_data']}/{m['widgets']} widgets read data from "
                  f"{', '.join(t['table'] for t in m['cube_tables'])}")
            dashboards.append({"id": d["id"], "client": client, "label": d["label"], "sisense_title": m["title"],
                               "cube": m["cube"], "widgets": m["widgets"], "widgets_with_data": m["widgets_with_data"],
                               "cube_tables": m["cube_tables"], "snowflake_sources": m["snowflake_sources"],
                               "filters": m["filters"]})

    generated = {
        "generated_on": date.today().isoformat(),
        "cube": {"title": cube_title, "oid": lineage.get("oid"), "last_build": lineage.get("last_build"),
                 "tables": cube_tables},
        "dashboards": dashboards,
    }

    text = TARGET.read_text()
    head = text.split(MARKER)[0].rstrip() + "\n\n"
    body = yaml.safe_dump(generated, sort_keys=False, allow_unicode=True, width=120)
    TARGET.write_text(head + MARKER + "\n" + body)
    print(f"wrote {TARGET.relative_to(ROOT)}: {len(cube_tables)} cube tables, {len(dashboards)} dashboards")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
