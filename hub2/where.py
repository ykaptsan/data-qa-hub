"""Where to look: the market/entity (or the most specific context there is) that goes in front of every issue title.

Decided with Yaniv 2026-12-07: the Issue column has to say where the analyst should look without opening the flag.
  1. A verified market/entity when the issue is about a naming key: the token at position 4 of the naming convention
     (position 3 as a fallback), looked up in config/markets.yaml, which is generated from the naming app's own
     MARKET per name (DIM_ALL). No lookup, no market: nothing is guessed from tab names or campaign names.
  2. Otherwise the most specific source context the issue carries: the traffic-sheet tab, the platform (and the
     client Snowflake files it under, for cross-client groups), the campaign and channel, the host, the data source,
     or the Sisense cube. Account-wide issues say so.
  3. When two issues of one client would still read the same, a short campaign / creative identifier is added.
The text is searchable (the issues endpoint matches `q` against it) and never changes an issue's key, state or links.
"""
from __future__ import annotations

import re
from functools import lru_cache

import yaml

from . import config
from .config import CONFIG

CREATIVE_POS = {"adventist": 7, "cottage": 7, "ucsf": 7, "adventhealth": 8, "ucm": 8}


@lru_cache(maxsize=None)
def markets() -> dict:
    p = CONFIG / "markets.yaml"
    if not p.exists():
        return {}
    with open(p) as f:
        d = yaml.safe_load(f) or {}
    out = {}
    for spec, pos in (d.get("clients") or {}).items():
        out[spec] = {int(k.split("_")[1]): {str(t).lower(): v for t, v in (m or {}).items()} for k, m in (pos or {}).items()}
    return out


def market_for(client: str, naming_key: str | None) -> str | None:
    """The validated market label for a naming key, or None when the token has no approved mapping."""
    if not naming_key:
        return None
    spec = config.client_spec_key(client)
    table = markets().get(spec) or {}
    parts = str(naming_key).lower().split("_")
    for pos in (4, 3):
        if len(parts) >= pos and parts[pos - 1] in table.get(pos, {}):
            return table[pos][parts[pos - 1]]
    return None


def creative_of(client: str, naming_key: str | None, campaign: str = "") -> str:
    """Short creative identifier from the naming convention: the creative token plus the size/duration token that
    follows it (a display creative is trafficked once per size). Tokens equal to the campaign name add nothing."""
    parts = (naming_key or "").split("_")
    pos = CREATIVE_POS.get(config.client_spec_key(client), 7)
    toks = [parts[pos - 1] if len(parts) >= pos else "", parts[pos] if len(parts) > pos else ""]
    camp = re.sub(r"[^a-z0-9]", "", (campaign or "").lower())
    out = [t for t in toks if t and t.upper() != "NA" and t != "*" and re.sub(r"[^a-z0-9]", "", t.lower()) != camp]
    return " ".join(out)


def _tabs(i: dict) -> list[str]:
    seen, out = set(), []
    for r in (i.get("evidence") or {}).get("rows") or []:
        if isinstance(r, dict) and r.get("tab") and r["tab"] not in seen:
            seen.add(r["tab"]); out.append(r["tab"])
    return out


def resolve(i: dict) -> dict:
    """{'text', 'kind', 'label', 'detail'} for one issue row. `text` is what the page prints before the title."""
    g = i.get("grain") or {}
    ev = i.get("evidence") or {}
    client = i.get("client") or ""
    key = g.get("naming_key") or g.get("observed_key") or ""
    platform = i.get("platform") or g.get("platform") or ""
    campaign = i.get("campaign") or g.get("campaign") or ""
    tabs = _tabs(i)
    # 1. a naming-key issue: verified market, else the tab the row sits on, else the platform
    if key and not str(key).startswith("row-"):
        m = market_for(client, key)
        if m:
            return {"text": m, "kind": "market", "label": m, "detail": ""}
        if tabs:
            return {"text": f"{tabs[0]} tab", "kind": "tab", "label": tabs[0], "detail": "no approved market for this name"}
        if platform:
            return {"text": platform, "kind": "platform", "label": platform, "detail": "no approved market for this name"}
    # 2. grouped or row-level issues
    if g.get("group") and g.get("dim_client"):
        t = f"{platform}, filed under {g['dim_client']}"
        return {"text": t, "kind": "platform", "label": t, "detail": ""}
    if g.get("group") and campaign:
        t = f"{campaign} · {platform}" if platform else campaign
        return {"text": t, "kind": "campaign", "label": campaign, "detail": platform}
    if g.get("host"):
        return {"text": f"host {g['host']}", "kind": "host", "label": g["host"], "detail": ""}
    if tabs:
        t = tabs[0] if len(tabs) == 1 else f"{tabs[0]} +{len(tabs) - 1} tabs"
        return {"text": f"{t} tab" if len(tabs) == 1 else t, "kind": "tab", "label": tabs[0], "detail": ""}
    if g.get("tab"):
        return {"text": f"{g['tab']} tab", "kind": "tab", "label": g["tab"], "detail": ""}
    if campaign and (g.get("channel") or g.get("channel_family")):
        ch = g.get("channel") or g.get("channel_family")
        return {"text": f"{campaign} · {ch}", "kind": "campaign", "label": campaign, "detail": ch}
    if campaign:
        return {"text": campaign, "kind": "campaign", "label": campaign, "detail": ""}
    if g.get("cube"):
        return {"text": f"Sisense cube {g['cube']}", "kind": "source", "label": g["cube"], "detail": ""}
    if g.get("source") or ev.get("source"):
        s = g.get("source") or ev.get("source")
        return {"text": f"source {s}", "kind": "source", "label": s, "detail": ""}
    if platform:
        return {"text": platform, "kind": "platform", "label": platform, "detail": ""}
    return {"text": "account-wide", "kind": "account", "label": "", "detail": ""}


def annotate(rows: list[dict], titles: dict[str, str] | None = None) -> list[dict]:
    """Attach `where` to each row and add a creative / campaign identifier where two rows of one client would read alike.
    `titles` maps issue_key -> the plain title the page shows (defaults to the stored title)."""
    titles = titles or {}
    for r in rows:
        r["where"] = resolve(r)
    seen: dict[tuple, list] = {}
    for r in rows:
        seen.setdefault((r["client"], r["where"]["text"], titles.get(r["issue_key"], r.get("title"))), []).append(r)
    for group in seen.values():
        if len(group) < 2:
            continue
        for r in group:
            g = r.get("grain") or {}
            key = g.get("naming_key") or g.get("observed_key") or ""
            bits = []
            if r.get("campaign") and r["where"]["kind"] in ("market", "tab", "platform"):
                bits.append(r["campaign"])
            cre = creative_of(r["client"], key, r.get("campaign") or "") if key and not str(key).startswith("row-") else ""
            if cre:
                bits.append(cre)
            if not cre and r["where"]["kind"] in ("market", "tab", "platform"):
                rows_ = [x for x in ((r.get("evidence") or {}).get("rows") or []) if isinstance(x, dict) and x.get("row")]
                if rows_:
                    bits.append(f"row {rows_[0]['row']}")
            if platform := r.get("platform"):
                if r["where"]["kind"] == "market" and platform not in bits:
                    bits.insert(0, platform)
            if bits:
                r["where"]["text"] = r["where"]["text"] + " · " + " · ".join(dict.fromkeys(bits))
                r["where"]["detail"] = " · ".join(dict.fromkeys(bits))
    # Still alike? Add, in order: the sheet row, the first naming-convention token that differs inside the group
    # (ad type prefix, size, variant...), then the window (pacing issues repeat per month). Nothing is invented: every
    # addition is a value the issue already carries.
    for step in ("row", "token", "window", "grain"):
        again: dict[tuple, list] = {}
        for r in rows:
            again.setdefault((r["client"], r["where"]["text"], titles.get(r["issue_key"], r.get("title"))), []).append(r)
        for group in again.values():
            if len(group) < 2:
                continue
            adds = {}
            if step == "row":
                for r in group:
                    rows_ = [x for x in ((r.get("evidence") or {}).get("rows") or []) if isinstance(x, dict) and x.get("row")]
                    if rows_ and f"row {rows_[0]['row']}" not in r["where"]["text"]:
                        adds[r["issue_key"]] = f"row {rows_[0]['row']}"
            elif step == "token":
                keys = {r["issue_key"]: str((r.get("grain") or {}).get("naming_key") or (r.get("grain") or {}).get("observed_key") or "").split("_") for r in group}
                width = max((len(v) for v in keys.values()), default=0)
                for pos in range(width):
                    vals = {k: (v[pos] if pos < len(v) else "") for k, v in keys.items()}
                    if len(set(vals.values())) > 1:
                        adds = {k: v for k, v in vals.items() if v}
                        break
            elif step == "window":
                for r in group:
                    if r.get("window") and r["window"] not in r["where"]["text"]:
                        adds[r["issue_key"]] = str(r["window"])
            else:   # any other grain field that differs (a sheet-cell check's `detail`, a host, a cube ...)
                fields = sorted({k for r in group for k in (r.get("grain") or {}) if k not in ("naming_key", "observed_key", "sheet", "tab", "row", "platform", "group")})
                for fld in fields:
                    vals = {r["issue_key"]: str((r.get("grain") or {}).get(fld) or "")[:40] for r in group}
                    if len(set(vals.values())) > 1:
                        adds = {k: v for k, v in vals.items() if v}
                        break
            if len(set(adds.values())) < 2 and step != "row":
                continue
            for r in group:
                a = adds.get(r["issue_key"])
                if a and a not in r["where"]["text"]:
                    r["where"]["text"] += f" · {a}"
                    r["where"]["detail"] = (r["where"]["detail"] + " · " if r["where"]["detail"] else "") + a
    return rows


def matches(r: dict, q: str) -> bool:
    ql = (q or "").lower()
    return ql in (r.get("where") or {}).get("text", "").lower()
