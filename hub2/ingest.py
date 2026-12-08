"""Load the datasets a run needs. Three modes:

  from_dir   rows pulled read-only from Snowflake into a directory (data/live, by the sql/ files)
  fixture    data/fixtures2, synthetic and labelled as such
  live       query Snowflake directly through hub.snowflake_client (needs the hub's own login)

Every dataset is bounded and read-only. Nothing here writes to a source.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import config

DATASETS = ("ads", "facts_by_sheet_key", "unsheeted", "stages", "pacing", "weekly_kpi", "loader_issues",
            "facts_refresh", "sheet_refresh", "ucm_sisense_tieout")


@dataclass
class Data:
    mode: str
    as_of: date
    label: str
    ads: list[dict] = field(default_factory=list)
    facts_keys: list[dict] = field(default_factory=list)
    unsheeted: list[dict] = field(default_factory=list)
    stages: list[dict] = field(default_factory=list)
    pacing: list[dict] = field(default_factory=list)
    weekly_kpi: list[dict] = field(default_factory=list)
    loader_issues: list[dict] = field(default_factory=list)
    lead_utms: list[dict] = field(default_factory=list)      # aggregate UTM values seen per naming key (no lead-level rows)
    facts_refresh: dict = field(default_factory=dict)      # data_source -> {last_load, last_date, ...}
    sheet_refresh: dict = field(default_factory=dict)      # {load_status, finished_at, sheets: [...]}
    sisense: dict = field(default_factory=dict)            # {last_build: {...}, tieout: {...}} when available
    status_sheets: list[dict] = field(default_factory=list)   # parsed internal status sheets (hub2.status_sheet), per client
    missing: list[str] = field(default_factory=list)       # datasets that could not be read
    synthetic: bool = False

    def for_client(self, client: str) -> "Data":
        dcs = config.delivery_clients(client)
        d = Data(mode=self.mode, as_of=self.as_of, label=self.label, facts_refresh=self.facts_refresh,
                 sheet_refresh={**self.sheet_refresh, "sheets": [s for s in self.sheet_refresh.get("sheets", []) if s.get("client") == client]},
                 sisense=self.sisense, missing=list(self.missing), synthetic=self.synthetic)
        d.ads = [a for a in self.ads if a.get("client") == client]
        d.facts_keys = [f for f in self.facts_keys if f.get("client") == client]
        d.unsheeted = [u for u in self.unsheeted if u.get("client") in (client, *dcs)]
        d.stages = [s for s in self.stages if s.get("client") == client]
        d.pacing = [p for p in self.pacing if p.get("client") == client]
        d.weekly_kpi = [{**k, "client": client} for k in self.weekly_kpi if k.get("client") in (client, *dcs)]
        d.loader_issues = [i for i in self.loader_issues if i.get("client") == client]
        d.lead_utms = [u for u in self.lead_utms if u.get("client") == client]
        d.status_sheets = [s for s in self.status_sheets if s.get("client") == client]
        return d


def _read_json(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def load_dir(path: Path | str, as_of: date | None = None, synthetic: bool = False, label: str | None = None) -> Data:
    p = Path(path)
    fr = _read_json(p / "facts_refresh.json") or {}
    rows = fr.get("rows") or []
    refresh = {r["data_source"]: r for r in rows}
    as_of = as_of or (date.fromisoformat(fr["as_of"]) if fr.get("as_of") else date.today())
    d = Data(mode="fixture" if synthetic else "from_dir", as_of=as_of, label=label or str(p), synthetic=synthetic)
    d.facts_refresh = refresh
    d.sheet_refresh = _read_json(p / "sheet_refresh.json") or {}
    for name, attr in (("ads", "ads"), ("facts_by_sheet_key", "facts_keys"), ("unsheeted", "unsheeted"), ("stages", "stages"),
                       ("pacing", "pacing"), ("weekly_kpi", "weekly_kpi"), ("loader_issues", "loader_issues")):
        rows = _read_json(p / f"{name}.json")
        if rows is None:
            d.missing.append(name)
        else:
            setattr(d, attr, rows)
    merge_sheet_rows(d.ads, _read_json(p / "sheet_rows.json"))
    if not fr:
        d.missing.append("facts_refresh")
    if not d.sheet_refresh:
        d.missing.append("sheet_refresh")
    lu = _read_json(p / "lead_utms.json")
    if lu is not None:
        d.lead_utms = lu
    tie = _read_json(p / "ucm_sisense_tieout.json")
    if tie:
        d.sisense["tieout"] = tie
    sis = _read_json(p / "sisense_status.json")
    if sis:
        d.sisense.update(sis)
    # internal status sheets (project trackers), one raw pull per file; optional, never 'missing'
    for f in sorted((p / "status_sheets").glob("*.raw.json")) if (p / "status_sheets").is_dir() else []:
        raw = _read_json(f)
        if raw and raw.get("client"):
            from .status_sheet import parse
            d.status_sheets.append(parse(raw))
    return d


def merge_sheet_rows(ads: list[dict], rows: list[dict] | None) -> int:
    """Older ads pulls lack file_id and landing_url (sql/ads.sql carries them now). sheet_rows.json, pulled separately,
    fills them in by (sheet, tab, row_num, ad_seq). Returns how many ads rows were completed."""
    if not rows:
        return 0
    idx = {(r.get("sheet"), r.get("tab"), r.get("row_num"), r.get("ad_seq")): r for r in rows}
    n = 0
    for a in ads:
        r = idx.get((a.get("sheet"), a.get("tab"), a.get("row_num"), a.get("ad_seq")))
        if not r:
            continue
        for k in ("file_id", "landing_url"):
            if a.get(k) in (None, "") and r.get(k) not in (None, ""):
                a[k] = r[k]
                n += 1
    return n


def load_live(as_of: date | None = None) -> Data:
    """Query Snowflake through the hub's client. Each sql/ file is bounded and parameterised."""
    from hub import snowflake_client as sf   # noqa: WPS433 (optional dependency path)
    as_of = as_of or date.today()
    d = Data(mode="live", as_of=as_of, label="Snowflake (live)")
    d.ads = sf.query_file("ads")
    fk = []
    for c in config.clients():
        fk += sf.query_file("facts_by_sheet_key", {"client": c, "days": 120})
    d.facts_keys = fk
    d.unsheeted = sf.query_file("unsheeted")
    d.stages = sf.query_file("stages", {"fresh_days": 5})
    d.pacing = sf.query_file("pacing")
    d.weekly_kpi = sf.query_file("weekly_kpi")
    d.loader_issues = sf.query_file("loader_issues")
    d.facts_refresh = {r["data_source"]: r for r in sf.query_file("facts_refresh")}
    sr = sf.query_file("sheet_refresh")
    d.sheet_refresh = {"load_id": sr[0]["load_id"] if sr else None, "load_status": sr[0]["load_status"] if sr else None,
                       "finished_at": sr[0]["finished_at"] if sr else None, "sheets": sr}
    return d


def load(mode: str, path: str | None = None, as_of: date | None = None) -> Data:
    if mode == "live":
        return load_live(as_of)
    if mode == "fixture":
        return load_dir(path or (config.DATA / "fixtures2"), as_of=as_of, synthetic=True, label="Synthetic demo data (fixtures2)")
    return load_dir(path or (config.DATA / "live"), as_of=as_of, label=f"Snowflake rows pulled read-only into {path or 'data/live'}")


def parse_date(v) -> date | None:
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def parse_ts(v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00").replace(" ", "T"))
    except ValueError:
        return None
