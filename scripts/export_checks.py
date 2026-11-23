"""Write config/checks.yaml as Markdown for the Ground Rules doc (Jigna, 2026-11-23:
"explicit documentation of every QA check performed").

    python scripts/export_checks.py            # writes docs/qa-checks.md
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "qa-checks.md"
DIR = {"sheet": "Sheet only", "sheet->snowflake": "Sheet → Snowflake", "snowflake->sheet": "Snowflake → sheet",
       "snowflake->sisense": "Snowflake → Sisense", "snowflake": "Snowflake", "both": "Both ways"}


def main() -> int:
    reg = yaml.safe_load((ROOT / "config" / "checks.yaml").read_text())
    checks = reg["checks"]
    built = sum(1 for c in checks if c["status"] == "built")
    lines = [f"# Data QA Hub, every check it runs", "",
             f"Generated {date.today().isoformat()} from `config/checks.yaml`. {built} of {len(checks)} checks are built; "
             f"the rest are in the ground rules and listed as **Not built** so the gap is visible.", "",
             "Each check is run per client. The hub reports it as Pass, Fail (with the flags it raised), Blocked (the data could not be read), "
             "N/A (does not apply to that client) or Not built.", ""]
    for sec in reg["sections"]:
        lines += [f"## {sec['name']}", "", sec["blurb"], ""]
        for c in [c for c in checks if c["section"] == sec["key"]]:
            status = "Built" if c["status"] == "built" else f"**Not built.** Needs: {c.get('needs', '')}"
            lines += [f"### {c['id']} · {c['title']}", "",
                      f"- **What is compared:** {c['criteria']}",
                      f"- **Direction:** {DIR.get(c['direction'], c['direction'])}",
                      f"- **Reads:** {', '.join('`' + s + '`' for s in c.get('sources', []))}",
                      f"- **Severity when it fails:** {c['severity'].replace('_', '-')}",
                      f"- **Cadence:** {c['cadence']}",
                      f"- **Pass when:** {c['pass_when']}",
                      f"- **Status:** {status}", ""]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines))
    print(f"wrote {OUT.relative_to(ROOT)}: {len(checks)} checks, {built} built")
    return 0


if __name__ == "__main__":
    sys.exit(main())
