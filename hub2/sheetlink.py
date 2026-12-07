"""Links from an issue's evidence rows to the exact traffic-sheet row they came from.

The loader records, for every ad it reads, the workbook id (FILE_ID), the tab title and the row number
(verified 2026-12-07: ROW_NUM is the real spreadsheet row). It does not record the tab's gid, which a
Google Sheets link needs to open a tab, so config/sheet_tabs.yaml carries gid per workbook and tab.

Resolution never guesses: with workbook id, gid and row the link opens the row itself (`exact`); with
the workbook id but no gid it opens the workbook and says which tab and row to open; when the sheet
title maps to more than one workbook, or the row cannot be found in the current load, it says so and
gives no row link. Links carry ids only, never cell contents.
"""
from __future__ import annotations

import re
from functools import lru_cache

import yaml

from .config import CONFIG

FILE_ID = re.compile(r"^[A-Za-z0-9_-]{20,}$")


def norm_tab(t: str | None) -> str:
    return " ".join((t or "").split()).lower()


@lru_cache(maxsize=None)
def tabs() -> dict:
    """{file_id: {"title": ..., "client": ..., "tabs": {normalized tab title: gid}}} from config/sheet_tabs.yaml."""
    p = CONFIG / "sheet_tabs.yaml"
    if not p.exists():
        return {}
    with open(p) as f:
        d = yaml.safe_load(f) or {}
    out = {}
    for fid, w in (d.get("workbooks") or {}).items():
        out[str(fid)] = {"title": (w or {}).get("title"), "client": (w or {}).get("client"),
                         "tabs": {norm_tab(str(k)): int(v) for k, v in ((w or {}).get("tabs") or {}).items() if v is not None}}
    return out


def tab_gid(file_id: str | None, tab: str | None, table: dict | None = None) -> int | None:
    w = (table if table is not None else tabs()).get(str(file_id or ""))
    if not w:
        return None
    return w["tabs"].get(norm_tab(tab))


def workbook_url(file_id: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{file_id}/edit"


def row_url(file_id: str, gid: int, row: int) -> str:
    # gid in the query and the fragment: the query picks the tab in every Sheets build, the fragment carries the range.
    return f"{workbook_url(file_id)}?gid={gid}#gid={gid}&range={row}:{row}"


def ads_index(ads: list[dict]) -> dict:
    """(sheet title, normalized tab, row) -> the loader's ad rows on that row (several when a row holds several ads)."""
    out: dict = {}
    for a in ads:
        try:
            row = int(a.get("row_num"))
        except (TypeError, ValueError):
            continue
        out.setdefault((a.get("sheet") or "", norm_tab(a.get("tab")), row), []).append(a)
    return out


def sheets_index(ads: list[dict]) -> dict:
    """sheet title -> set of workbook ids seen under that title in the current load."""
    out: dict = {}
    for a in ads:
        if a.get("file_id"):
            out.setdefault(a.get("sheet") or "", set()).add(a["file_id"])
    return out


def resolve(row: dict, idx: dict, by_title: dict, table: dict | None = None) -> dict:
    """One evidence row {sheet, tab, row[, file_id]} -> a link record.

    {sheet, tab, row, file_id, gid, url, exact, resolution, note, ads: [{ad_seq, naming_key, landing_url, load_id}]}
    `resolution` is one of: row (opens the row), workbook (tab id not on file), ambiguous (several workbooks),
    missing (no workbook id for this sheet), none (no row number).
    """
    sheet, tab = row.get("sheet") or "", row.get("tab") or ""
    try:
        rownum = int(row.get("row"))
    except (TypeError, ValueError):
        rownum = 0
    out = {"sheet": sheet, "tab": tab, "row": rownum or None, "file_id": None, "gid": None, "url": None, "exact": False, "resolution": "none", "note": "", "ads": []}
    if rownum <= 0:
        out["note"] = "This evidence has no row number, so there is nothing to open."
        return out
    hits = idx.get((sheet, norm_tab(tab), rownum), []) if idx else []
    out["ads"] = [{"ad_seq": a.get("ad_seq"), "naming_key": a.get("naming_key"), "landing_url": a.get("landing_url"), "load_id": a.get("load_id")} for a in hits]
    fids = {a["file_id"] for a in hits if a.get("file_id")}
    if row.get("file_id") and FILE_ID.match(str(row["file_id"])):
        fids = {str(row["file_id"])}
    if not fids:
        fids = set(by_title.get(sheet, set())) if by_title else set()
        in_load = False
    else:
        in_load = bool(hits)
    if len(fids) > 1:
        out["resolution"] = "ambiguous"
        out["note"] = f"The sheet title matches {len(fids)} workbooks in the current load, so the hub cannot say which one holds this row."
        return out
    if not fids:
        out["resolution"] = "missing"
        out["note"] = "No workbook id is on file for this sheet (not in the current load), so there is no link to open."
        return out
    fid = next(iter(fids))
    if not FILE_ID.match(fid):
        out["resolution"] = "missing"
        out["note"] = "The workbook id on file does not look like a Google Sheets id, so no link was made."
        return out
    out["file_id"] = fid
    gid = tab_gid(fid, tab, table)
    stale = "" if in_load else " This row is not in the latest load; it comes from the run that found the issue, so the sheet may have changed since."
    if gid is None:
        out.update({"url": workbook_url(fid), "resolution": "workbook",
                    "note": f"Tab id for \"{tab}\" is not on file (config/sheet_tabs.yaml), so this opens the workbook: pick the tab named \"{tab}\" and go to row {rownum}." + stale})
        return out
    out.update({"gid": gid, "url": row_url(fid, gid, rownum), "exact": in_load, "resolution": "row",
                "note": ("Opens the row as loaded" + (f" by load {hits[0].get('load_id')}" if hits and hits[0].get("load_id") else "") + "." if in_load else "Opens the row number recorded when the issue was found." + stale)})
    return out


def resolve_rows(rows: list[dict], ads: list[dict], table: dict | None = None) -> list[dict]:
    idx, by_title = ads_index(ads), sheets_index(ads)
    out, seen = [], set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        k = (r.get("sheet"), norm_tab(r.get("tab")), str(r.get("row")))
        if k in seen:
            continue
        seen.add(k)
        out.append(resolve(r, idx, by_title, table))
    return out
