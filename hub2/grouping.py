"""One flag per traffic-sheet cell.

A display or video creative is trafficked once per size (or duration): one sheet row carries several naming
conventions that differ in exactly one token. When those ads break the same way, the per-size findings become
one finding for the row (Yaniv, 2026-12-08: "they are all in the same cell in the traffic sheet so we don't need
separate flags for them all"). The grouped issue key is the naming key with the differing token replaced by "*",
computed from every key on the row, so it stays the same however many of the sizes are failing on a given day.

Rules keep producing per-key findings; the engine runs `group_by_sheet_row` on the whole list before reconciling.
A key that sits on several rows (flights) or on a row with only one key is left as it is.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace

from .findings import Finding, norm_key

SUM = ("impressions", "impressions_last_7d", "fact_rows", "cost")


def _rowid(a: dict) -> tuple:
    return (a.get("file_id") or a.get("sheet"), a.get("tab"), a.get("row_num"))


def stem_of(keys: list[str]) -> tuple[str | None, int]:
    """The shared naming key with the one differing token replaced by '*', and that token's position; (None, -1)
    when the keys differ in more than one place or have different shapes."""
    parts = [k.split("_") for k in keys]
    if len(parts) < 2 or len({len(p) for p in parts}) != 1:
        return None, -1
    diff = [i for i in range(len(parts[0])) if len({p[i] for p in parts}) > 1]
    if len(diff) != 1:
        return None, -1
    pos = diff[0]
    return "_".join("*" if i == pos else t for i, t in enumerate(parts[0])), pos


def group_by_sheet_row(findings: list[Finding], data) -> list[Finding]:
    rows: dict[tuple, dict[str, dict]] = defaultdict(dict)       # row -> {naming key: ad}
    key_rows: dict[tuple, set] = defaultdict(set)                 # (platform, key) -> rows it sits on
    key_any: dict[str, set] = defaultdict(set)                    # key -> rows, for findings whose grain has no platform (PL-*)
    for a in data.ads:
        k = norm_key(a.get("naming_key") or a.get("naming_convention"))
        if k:
            rid = _rowid(a)
            rows[rid][k] = a
            key_rows[(a.get("channel") or "", k)].add(rid)
            key_any[k].add(rid)
    stems: dict[tuple, tuple] = {}
    for rid, keys in rows.items():
        if len(keys) > 1:
            stems[rid] = stem_of(sorted(keys))
    out: list[Finding] = []
    groups: dict[tuple, list[tuple[Finding, int]]] = defaultdict(list)
    order: list[tuple] = []
    for f in findings:
        g = f.grain or {}
        k = g.get("naming_key")
        platform = g.get("platform") or f.platform or ""
        rids = (key_rows.get((platform, k)) or key_any.get(k)) if k else None
        if not k or g.get("group") or not rids or len(rids) != 1:
            out.append(f)
            continue
        stem, pos = stems.get(next(iter(rids)), (None, -1))
        if stem is None:
            out.append(f)
            continue
        rest = tuple(sorted((kk, str(v)) for kk, v in g.items() if kk != "naming_key"))
        gk = (f.client, f.check, f.window, f.state, f.severity, f.title, platform, stem, rest)
        if gk not in groups:
            order.append(gk)
        groups[gk].append((f, pos))
    for gk in order:
        members = groups[gk]
        if len(members) == 1:
            out.append(members[0][0])
            continue
        members.sort(key=lambda m: m[0].grain.get("naming_key") or "")
        out.append(_merge(members, gk[7]))
    return out


def _merge(members: list[tuple[Finding, int]], stem: str) -> Finding:
    f0, pos = members[0]
    raws = [(m.evidence or {}).get("naming_convention_raw") or m.grain.get("naming_key") or "" for m, _ in members]
    sizes = [(r.split("_")[pos] if len(r.split("_")) > pos else "?") for r in raws]
    ev = dict(f0.evidence or {})
    seen, rows_ = set(), []
    for m, _ in members:
        for r in (m.evidence or {}).get("rows") or []:
            key = tuple(sorted((str(k), str(v)) for k, v in r.items())) if isinstance(r, dict) else str(r)
            if key not in seen:
                seen.add(key)
                rows_.append(r)
    for fld in SUM:
        vals = [(m.evidence or {}).get(fld) for m, _ in members if (m.evidence or {}).get(fld) is not None]
        if vals:
            ev[fld] = sum(vals)
    firsts = [(m.evidence or {}).get("first_delivery") for m, _ in members if (m.evidence or {}).get("first_delivery")]
    lasts = [(m.evidence or {}).get("last_delivery") for m, _ in members if (m.evidence or {}).get("last_delivery")]
    if firsts:
        ev["first_delivery"] = min(firsts)
    if lasts:
        ev["last_delivery"] = max(lasts)
    raw0 = raws[0].split("_")
    ev.update({"naming_convention_raw": "_".join("*" if i == pos else t for i, t in enumerate(raw0)) if len(raw0) > pos else raws[0],
               "naming_conventions_raw": raws, "sizes": sizes, "count": len(members), "rows": rows_,
               "members": [{"naming_convention_raw": r, "size": s, "observed": m.observed} for r, s, (m, _) in zip(raws, sizes, members)]})
    n = len(members)
    return replace(f0, grain={**f0.grain, "naming_key": stem, "group": "sizes"}, evidence=ev,
                   observed=f"{n} sizes on one sheet row ({', '.join(sizes)}), all the same way. {f0.observed}",
                   needs_team_input=any(m.needs_team_input for m, _ in members))
