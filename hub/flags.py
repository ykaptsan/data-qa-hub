"""Flag model.

Severity: client_visible | internal | warning.
State:    open | fixing | watching | decided | unchecked
A check that could not run produces an `unchecked` flag, never a pass.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, asdict
from datetime import date


LAYERS = ("reconciliation", "pipeline", "performance", "spend")
SEVERITIES = ("client_visible", "internal", "warning")


@dataclass
class Flag:
    client: str
    layer: str
    kind: str                      # machine code, e.g. SHOULD_BE_LIVE_NOT_DELIVERING
    severity: str
    title: str                     # plain English, one line
    why: str                       # plain English, what the hub saw
    campaign: str = ""
    channel: str = ""
    stage: str = ""                # pipeline stage key where it stopped
    sheet: str = ""
    tab: str = ""
    row: int | None = None
    items: list[str] = field(default_factory=list)   # names covered by a grouped flag
    evidence: dict = field(default_factory=dict)
    state: str = "open"
    first_seen: str = field(default_factory=lambda: date.today().isoformat())

    @property
    def id(self) -> str:
        key = "|".join([self.client, self.kind, self.campaign, self.channel, self.sheet, self.tab, str(self.row), ",".join(sorted(self.items))])
        return hashlib.sha1(key.encode()).hexdigest()[:10]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        return d


def unchecked(client: str, layer: str, source: str, reason: str) -> Flag:
    return Flag(client=client, layer=layer, kind="UNCHECKED", severity="warning",
                title=f"Could not check {source}",
                why=reason, state="unchecked", stage=layer)


def fmt_int(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "0"


def fmt_date(d) -> str:
    if not d:
        return "—"
    s = str(d)[:10]
    try:
        y, m, dd = s.split("-")
        return f"{int(m)}/{int(dd)}"
    except ValueError:
        return s
