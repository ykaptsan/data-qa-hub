"""What a rule produces, and the stable issue key that dedupes it across runs."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

IDENTITY_VERSION = "1"   # bump only when the meaning of an issue key changes

STATES = ("fail", "pending", "unchecked", "pass", "info")
SEVERITIES = ("client_visible", "internal", "warning", "info")


@dataclass
class Finding:
    client: str
    check: str                  # rule code, e.g. NK-MISSING-TRACKER
    grain: dict                 # the business entity: platform, naming_key, campaign ...
    window: str                 # anchored time identity: "flight", "2026-11", "launch", never rolling
    state: str                  # fail | pending | unchecked | pass | info
    severity: str
    title: str
    expected: str
    observed: str
    evidence: dict = field(default_factory=dict)
    source: str = ""            # which sources the rule read
    refresh: dict = field(default_factory=dict)   # the refresh the rule relied on
    rule_version: str = "1"
    platform: str = ""
    campaign: str = ""
    needs_team_input: bool = False
    explanation: str = ""       # one plain sentence for Media and AM

    @property
    def issue_key(self) -> str:
        canon = json.dumps({"v": IDENTITY_VERSION, "client": self.client, "check": self.check,
                            "grain": self.grain, "window": self.window}, sort_keys=True, separators=(",", ":"))
        return hashlib.sha1(canon.encode()).hexdigest()[:16]

    def to_row(self) -> dict:
        return {
            "issue_key": self.issue_key, "client": self.client, "check": self.check, "platform": self.platform,
            "campaign": self.campaign, "grain": self.grain, "window": self.window, "state": self.state,
            "severity": self.severity, "title": self.title, "expected": self.expected, "observed": self.observed,
            "evidence": self.evidence, "source": self.source, "refresh": self.refresh, "rule_version": self.rule_version,
            "needs_team_input": self.needs_team_input, "explanation": self.explanation,
        }


def norm_key(s: str | None) -> str:
    """Controlled normalization for naming keys: lower-case, trim, collapse whitespace. Nothing else."""
    return " ".join((s or "").strip().lower().split()).replace(" ", "")
