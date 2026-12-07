"""Look-alike naming conventions: a sheet name with no delivery next to a data name that is almost the same.

Yaniv, 2026-12-07, after ticket product-mgt#1441 (5 Rideout display ads trafficked as NCN, GSN on the sheet): whenever
a name on one side is not totally aligned with a name on the other, the flag must say so and ask whether the two are
supposed to be linked. This module only finds and describes the pair; it never treats the two as the same ad (that is
config/aliases.yaml, approved by a person) and never changes a check result.

Three kinds of match, all inside one client:
  one-token   same number of underscore-separated tokens and exactly one token differs (NCN vs GSN at position 3).
              A size (728x90 vs 300x250) or a duration (15 vs 30) is a different ad, not a look-alike.
  similar     the names, lower-cased and stripped of punctuation, agree on at least `SIMILAR` of their characters
              (a hand-typed variant of the convention, a dropped suffix)
  creative    a free-text name (a boosted post typed straight into Meta) that contains the convention's creative
              token, or the other way round ("AHLM Uro Blog Boost Post" vs ..._AHLMUroBlogBoostPost_...)
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache

SIMILAR = 0.85
MAX_MATCHES = 3
MIN_CREATIVE = 8
GENERIC = {"reputation", "awareness", "learnmore", "formfill", "overarching", "displayanimated", "displaystatic", "fbstatic", "fbvid",
           "fbanimated", "bpost", "pvid", "ctv", "ytvid", "livid", "sem", "nursing", "cardiology", "orthopedics", "cancer", "brand", "access"}
_SIZE = re.compile(r"^\d+x\d+$", re.I)
_NUM = re.compile(r"^\d+$")


def tokens(name: str | None) -> list[str]:
    return [t for t in str(name or "").split("_")]


def _flat(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name or "").lower())


_TRAIL = re.compile(r"^(.*?)(\d+)$")


def _variant_token(x: str, y: str) -> bool:
    """Two tokens that make two legitimately different ads: sizes, durations, plain numbers, or the same word with a
    different number on the end (Julia30 vs Julia90)."""
    if (_SIZE.match(x) and _SIZE.match(y)) or (_NUM.match(x) and _NUM.match(y)):
        return True
    mx, my = _TRAIL.match(_flat(x)), _TRAIL.match(_flat(y))
    return bool(mx and my and mx.group(1) == my.group(1) and mx.group(2) != my.group(2))


@lru_cache(maxsize=1)
def _known_codes() -> frozenset[str]:
    """Market and entity codes from config/markets.yaml (any client): a swap between two of them is the classic look-alike."""
    try:
        from .where import markets
        return frozenset(t for spec in markets().values() for pos in spec.values() for t in pos)
    except Exception:  # noqa: BLE001
        return frozenset()


def _ratio(fa: str, fb: str, floor: float = 0.0) -> float:
    """SequenceMatcher ratio, skipping the expensive pass when the cheap upper bounds already fall below `floor`."""
    sm = SequenceMatcher(None, fa, fb)
    if sm.real_quick_ratio() < floor or sm.quick_ratio() < floor:
        return 0.0
    return round(sm.ratio(), 3)


def _near_token(x: str, y: str) -> bool:
    """Can `x` and `y` be the same part of one ad written two ways? Codes (GSN/NCN, SB/GV), a part left NA on one side,
    an abbreviation (Rep/Reputation), the same words with spaces or case changed. Two different creative names are not."""
    fx, fy = _flat(x), _flat(y)
    if fx == fy:
        return True
    if _variant_token(x, y):
        return False
    if fx in ("na", "") or fy in ("na", ""):
        return True
    if len(fx) <= 4 and len(fy) <= 4:
        return True
    codes = _known_codes()
    if fx in codes or fy in codes:
        return True
    if fx.startswith(fy) or fy.startswith(fx):
        return True
    return _ratio(fx, fy, 0.75) >= 0.75


def _creative_tokens(name: str) -> list[str]:
    return [t for t in tokens(name) if len(_flat(t)) >= MIN_CREATIVE and _flat(t) not in GENERIC and not _SIZE.match(t)]


def compare(sheet_name: str | None, data_name: str | None) -> dict | None:
    """How `data_name` differs from `sheet_name`, or None when they are not look-alikes (or are identical)."""
    a, b = str(sheet_name or ""), str(data_name or "")
    if not a or not b or a.lower() == b.lower():
        return None
    ta, tb = tokens(a), tokens(b)
    if len(ta) == len(tb) and len(ta) > 1:
        # token by token first (cheap); the character score is computed only for a pair that qualifies
        diff = [i for i, (x, y) in enumerate(zip(ta, tb)) if x.lower() != y.lower()]
        if len(diff) > 5 or not all(_near_token(ta[p], tb[p]) for p in diff):
            return None   # another size, duration or creative of the same campaign: a sibling ad, never a look-alike
        score = _ratio(_flat(a), _flat(b))
        if len(diff) == 1:
            p = diff[0]
            return {"kind": "one-token", "position": p + 1, "sheet_token": ta[p], "data_token": tb[p], "score": score}
        if len(diff) <= 2 or score >= SIMILAR:   # several parts rewritten (a hand-typed name) still has to read as the same name
            return {"kind": "similar", "score": score, "positions": [p + 1 for p in diff]}
        return None
    free, conv = (b, a) if len(tb) < 4 <= len(ta) else (a, b) if len(ta) < 4 <= len(tb) else (None, None)
    if free is None and ta[0].lower() != tb[0].lower():
        return None   # two conventions with different ad-type prefixes are different ads
    fa, fb = _flat(a), _flat(b)
    if not fa or not fb:
        return None
    score = _ratio(fa, fb, SIMILAR)
    if score >= SIMILAR:
        return {"kind": "similar", "score": score}
    # a free-text name on one side (few underscores) carrying the creative token of the convention on the other
    if free:
        ff = _flat(free)
        for t in _creative_tokens(conv):
            ft = _flat(t)
            if ft in ff or (len(ff) >= MIN_CREATIVE and ff in ft):
                return {"kind": "creative", "creative": t, "score": score}
    return None


def find(sheet_name: str | None, candidates: list[dict], name_field: str = "naming_convention") -> list[dict]:
    """Candidates that look like `sheet_name`, best first, each with the candidate's own fields plus `differs`."""
    rank = {"one-token": 0, "similar": 1, "creative": 2}
    out = []
    for c in candidates:
        d = compare(sheet_name, c.get(name_field))
        if d:
            out.append({**c, "differs": d})
    out.sort(key=lambda x: (rank.get(x["differs"]["kind"], 9), -x["differs"]["score"], -(x.get("impressions") or 0)))
    return out[:MAX_MATCHES]


def describe(sheet_name: str | None, m: dict) -> str:
    """One sentence on where the two names differ, for the flag."""
    d = m.get("differs") or {}
    if d.get("kind") == "one-token":
        return f"position {d['position']} reads {d['data_token']} in the data and {d['sheet_token']} on the sheet; every other part is the same"
    if d.get("kind") == "creative":
        return f"it carries the creative name {d.get('creative')} but not the rest of the convention"
    if d.get("positions"):
        return f"the same parts written differently at position{'s' if len(d['positions']) > 1 else ''} {', '.join(map(str, d['positions']))}"
    return f"the names agree on about {int(round((d.get('score') or 0) * 100))}% of their characters"
