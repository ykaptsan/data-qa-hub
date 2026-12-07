"""Sisense dashboards. The token lives in AWS Secrets Manager; it is read at
runtime, kept in memory, and never logged or written anywhere.

Wiring (do this in Claude Code, not chat):
  aws secretsmanager list-secrets --query "SecretList[?contains(Name,'isense')].Name"
  export SISENSE_SECRET_NAME=<that name>

What the dashboards actually read (found 2026-11-11): every client dashboard
reads ONE ElastiCube, BPD_MARKETING_MONITORING. The cube is rebuilt by a
Sisense schedule (15:00 UTC daily, about 7 minutes) from views in Snowflake
DB_BPD_P_RAW, mostly REPORTING_LEVEL02. Widgets reference cube tables
(FACTS_AD, DIM_ALL, DIM_Ad_Type, ...); each cube table is either a base table
(a Snowflake view pulled as-is) or a custom table (cube-side SQL over base
tables). So the chain is: widget -> cube table -> base table -> Snowflake view.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from datetime import datetime, timezone

from .flags import unchecked

# Widget types that hold no query (titles, filters, layout).
NO_QUERY_TYPES = {"richtexteditor", "RAPIDDatePicker", "RAPIDMultiselect", "BloX", "WidgetsTabber", "filter"}


class SisenseClient:
    def __init__(self, base_url: str, secret_name: str | None = None, source_overrides: dict | None = None):
        self.base_url = base_url.rstrip("/")
        self.secret_name = secret_name or os.environ.get("SISENSE_SECRET_NAME") or ""
        # cube base table -> fully qualified Snowflake name, for the few tables whose
        # recorded schema is wrong or missing (config/sources.yaml: sisense.source_overrides)
        self.source_overrides = {k.lower(): v for k, v in (source_overrides or {}).items()}
        self._token: str | None = None
        self._models: dict[str, dict] = {}

    # -- auth -----------------------------------------------------------
    def _load_token(self) -> str:
        if self._token:
            return self._token
        if not self.secret_name:
            raise RuntimeError("SISENSE_SECRET_NAME is not set")
        import boto3
        from botocore.config import Config
        # Short, bounded: a daily run must never hang on AWS (seen 2026-12-07, the run sat on an open connection for 10 minutes).
        sm = boto3.client("secretsmanager", config=Config(connect_timeout=5, read_timeout=15, retries={"max_attempts": 2}))
        raw = sm.get_secret_value(SecretId=self.secret_name)["SecretString"]
        try:
            d = json.loads(raw)
            self._token = d.get("token") or d.get("api_token") or d.get("SISENSE_API_KEY") or next(iter(d.values()))
        except json.JSONDecodeError:
            self._token = raw
        return self._token

    def _get(self, path: str, version: str = "v1", **params):
        import requests
        r = requests.get(f"{self.base_url}/api/{version}{path}", params=params,
                         headers={"Authorization": f"Bearer {self._load_token()}"}, timeout=60)
        r.raise_for_status()
        return r.json()

    # -- reads ----------------------------------------------------------
    def available(self) -> bool:
        return bool(self.secret_name)

    def dashboard(self, dashboard_id: str) -> dict:
        return self._get(f"/dashboards/{dashboard_id}")

    def widgets(self, dashboard_id: str) -> list[dict]:
        return self._get(f"/dashboards/{dashboard_id}/widgets")

    def datamodel(self, title: str) -> dict:
        """Full schema of one ElastiCube / data model (datasets, tables, columns, expressions)."""
        if title not in self._models:
            dm = self._get("/datamodels/schema", version="v2", title=title)
            self._models[title] = dm[0] if isinstance(dm, list) else dm
        return self._models[title]

    def builds(self, datamodel_oid: str, limit: int = 10) -> list[dict]:
        return self._get("/builds", version="v2", datamodelId=datamodel_oid, limit=limit)

    # -- lineage --------------------------------------------------------
    def cube_lineage(self, title: str) -> dict:
        """Cube table -> where it comes from.

        {
          "cube": title, "oid": ..., "last_build": {...},
          "tables": {
             "FACTS_AD": {"kind": "custom", "built_from": ["V_FACTS_AD"], "snowflake": ["DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD"]},
             "V_FACTS_AD": {"kind": "base", "snowflake": ["DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD"], "connection": "..."},
          }
        }
        """
        dm = self.datamodel(title)
        tables: dict[str, dict] = {}
        all_names: set[str] = {t["name"] for d in dm.get("datasets", []) for t in (d.get("schema") or {}).get("tables", [])}
        for d in dm.get("datasets", []):
            conn = d.get("connection") or {}
            params = conn.get("parameters") or {}
            database = params.get("Database") or params.get("DB") or ""
            for t in (d.get("schema") or {}).get("tables", []):
                name = t["name"]
                if t.get("type") == "base":
                    schema = t.get("schemaName") or params.get("Schema") or ""
                    if schema.upper() == database.upper():
                        schema = ""   # the cube recorded the database as the schema; unknown
                    fq = ".".join(p for p in (database, schema, name) if p)
                    if name.lower() in self.source_overrides:
                        fq = self.source_overrides[name.lower()]
                    elif not (database and schema):
                        fq = fq + "   # schema not recorded in the cube, confirm"
                    tables[name] = {"kind": "base", "snowflake": [fq],
                                    "connection": conn.get("name") or "", "provider": conn.get("provider") or "",
                                    "columns": len(t.get("columns") or []), "hidden": bool(t.get("hidden"))}
                else:
                    expr = ((t.get("expression") or {}).get("expression") or "")
                    refs = set(re.findall(r"(?:FROM|JOIN)\s+\[([^\]]+)\]", expr, re.I))
                    refs |= {r for r in re.findall(r"\[([^\]]+)\]", expr) if r in all_names}
                    tables[name] = {"kind": "custom", "built_from": sorted(r for r in refs if r in all_names and r != name),
                                    "columns": len(t.get("columns") or []), "hidden": bool(t.get("hidden"))}
        # resolve custom -> base -> snowflake (custom tables can stack)
        def resolve(name: str, seen: frozenset = frozenset()) -> list[str]:
            t = tables.get(name)
            if not t or name in seen:
                return []
            if t["kind"] == "base":
                return list(t["snowflake"])
            out: list[str] = []
            for r in t.get("built_from", []):
                out += resolve(r, seen | {name})
            return sorted(set(out))
        for name, t in tables.items():
            if t["kind"] == "custom":
                t["snowflake"] = resolve(name)
        # widgets spell cube tables inconsistently (DIM_Calendar vs Dim_Calendar); look up by lower-case too
        for name in list(tables):
            tables.setdefault(name.lower(), tables[name])
        last = None
        try:
            bl = self.builds(dm["oid"], limit=20)
            if bl:
                b = max(bl, key=lambda x: x.get("created") or "")
                last = {"status": b.get("status"), "type": b.get("buildType"), "source": b.get("source"),
                        "started": b.get("started"), "completed": b.get("completed")}
        except Exception:
            pass
        return {"cube": title, "oid": dm.get("oid"), "last_build": last,
                "last_build_time": dm.get("lastBuildTime"), "tables": tables,
                "table_names": sorted(n for n in tables if n != n.lower() or n.upper() == n)}

    @staticmethod
    def _walk_jaql(node, acc: Counter):
        """Collect every (table, column) a widget's panels reference, formulas included."""
        if isinstance(node, dict):
            if "table" in node and "column" in node:
                acc[(node["table"], node["column"])] += 1
            for v in node.values():
                SisenseClient._walk_jaql(v, acc)
        elif isinstance(node, list):
            for v in node:
                SisenseClient._walk_jaql(v, acc)

    def widget_to_table_map(self, dashboard_id: str, lineage: dict | None = None) -> list[dict]:
        """One row per widget: which cube tables/columns it reads and the Snowflake views behind them.

        lineage: output of cube_lineage() for the dashboard's cube (fetched if not given).
        Title/filter/layout widgets are listed with no tables so the count matches the dashboard.
        """
        out = []
        for w in self.widgets(dashboard_id):
            acc: Counter = Counter()
            self._walk_jaql((w.get("metadata") or {}).get("panels", []), acc)
            ds = w.get("datasource") or {}
            cube = ds.get("title") or ""
            if lineage is None and cube and acc:
                lineage = self.cube_lineage(cube)
            tables = sorted({t for t, _ in acc})
            columns = sorted(f"{t}.{c}" for t, c in acc)
            snow: set[str] = set()
            for t in tables:
                snow.update((lineage or {}).get("tables", {}).get(t.lower(), {}).get("snowflake", []))
            out.append({"widget": w.get("title") or "", "oid": w.get("oid"), "type": w.get("type"),
                        "has_query": bool(acc), "cube": cube, "tables": tables, "columns": columns,
                        "snowflake": sorted(snow)})
        return out

    def dashboard_table_map(self, dashboard_id: str) -> dict:
        """Dashboard summary for config/table_map.yaml: cube, tables used (with widget counts), Snowflake sources."""
        d = self.dashboard(dashboard_id)
        cube = (d.get("datasource") or {}).get("title") or ""
        lineage = self.cube_lineage(cube) if cube else {"tables": {}}
        rows = self.widget_to_table_map(dashboard_id, lineage)
        table_use: Counter = Counter()
        for r in rows:
            table_use.update(r["tables"])
        # Case-insensitive duplicates (DIM_ALL vs DIM_All) are the same cube table
        merged: dict[str, int] = {}
        for t, n in table_use.items():
            key = next((k for k in merged if k.lower() == t.lower()), t)
            merged[key] = merged.get(key, 0) + n
        snow: set[str] = set()
        for t in merged:
            snow.update(lineage["tables"].get(t.lower(), {}).get("snowflake", []))
        filters = []
        for f in d.get("filters", []) or []:
            dim = (f.get("jaql") or {}).get("dim")
            if dim and dim not in filters:
                filters.append(dim)
        return {"id": dashboard_id, "title": d.get("title") or "", "cube": cube,
                "widgets": len(rows), "widgets_with_data": sum(1 for r in rows if r["has_query"]),
                "cube_tables": [{"table": t, "widgets": n,
                                 "built_from": lineage["tables"].get(t.lower(), {}).get("built_from", []),
                                 "snowflake": lineage["tables"].get(t.lower(), {}).get("snowflake", [])}
                                for t, n in sorted(merged.items(), key=lambda kv: -kv[1])],
                "snowflake_sources": sorted(snow), "filters": filters,
                "last_updated": d.get("lastUpdated"), "widget_rows": rows}

    # -- checks ---------------------------------------------------------
    def cube_freshness(self, title: str, max_age_hours: float = 30) -> dict:
        """When the cube last built successfully and whether that is stale.
        Dashboards show cube data, so a missed build means stale numbers no matter what Snowflake holds."""
        lin = self.cube_lineage(title)
        lb = lin.get("last_build") or {}
        completed = lb.get("completed") or lin.get("last_build_time")
        age_h = None
        if completed:
            try:
                dt = datetime.fromisoformat(str(completed).replace("Z", "+00:00"))
                age_h = (datetime.now(timezone.utc) - dt).total_seconds() / 3600
            except ValueError:
                pass
        return {"cube": title, "status": lb.get("status"), "completed": completed, "age_hours": age_h,
                "stale": (age_h is None) or age_h > max_age_hours or (lb.get("status") not in (None, "done"))}

    def unchecked_flags(self, client: str, label: str):
        return [unchecked(client, "pipeline", f"the {label} dashboard in Sisense",
                          "Sisense isn't connected yet (set SISENSE_SECRET_NAME in Claude Code). Dashboard figures were not compared.")]
