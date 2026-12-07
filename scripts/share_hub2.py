"""Build a shareable, read-only copy of the hub2 website with the data baked in.

    python scripts/share_hub2.py                       # writes data/hub2/share.html
    python scripts/share_hub2.py --out /tmp/share.html

The copy is web2/index.html unchanged except for one thing: the `api()` helper answers from a JSON
snapshot embedded in the page instead of calling the server. Everything the site reads (overview,
client summaries, every issue with its plain-English wording, runs, this week's agenda) is captured
through the hub's own routes, so the copy shows exactly what the local site shows. Writes (status,
notes, agenda edits) raise a plain message: this is a read-only copy. Nothing else is added: the page looks
exactly like the local site.

Nothing secret is in the snapshot: it is the same JSON the site already serves to the browser.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from hub2.app import make_app  # noqa: E402

SHIM = r"""
/* ---------- shared copy: answers come from the snapshot below, nothing is written ---------- */
const SNAP = JSON.parse(document.getElementById('hub2-snapshot').textContent);
function snapIssues(qs) {
  const g = (k) => qs.get(k) || '';
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = (s) => Math.floor((today - new Date(String(s).slice(0, 10) + 'T00:00:00')) / 864e5);
  let rows = SNAP.issues.filter((i) => SNAP.me.clients.includes(i.client));
  for (const k of ['client', 'platform', 'campaign', 'status', 'owner']) if (g(k)) rows = rows.filter((i) => i[k] === g(k));
  if (g('check')) rows = rows.filter((i) => String(i.check).startsWith(g('check')));
  if (g('violet')) rows = rows.filter((i) => g('violet') === 'not_asked' ? i.violet_verdict == null : i.violet_verdict === g('violet'));
  if (g('state')) rows = rows.filter((i) => i.machine_state === g('state'));
  if (g('severity')) rows = rows.filter((i) => i.severity === g('severity'));
  if (g('needs_team_input') === 'true') rows = rows.filter((i) => i.needs_team_input);
  if (g('regressed') === 'true') rows = rows.filter((i) => i.regressed);
  if (g('open_only') === 'true') rows = rows.filter((i) => i.status !== 'Verified');
  if (g('q')) { const q = g('q').toLowerCase(); rows = rows.filter((i) => [i.title, i.observed, i.campaign, JSON.stringify(i.grain || {})].some((v) => String(v ?? '').toLowerCase().includes(q))); }
  if (g('age')) { const [lo, hi] = ({ today: [0, 1], week: [0, 7], older: [7, 1e4], month: [30, 1e4] })[g('age')] || [0, 1e4]; rows = rows.filter((i) => { const d = days(i.first_seen); return lo <= d && d < hi; }); }
  if (g('overdue') === 'true') rows = rows.filter((i) => i.status !== 'Verified' && days(i.first_seen) >= 7 && ['fail', 'unknown'].includes(i.machine_state));
  return { issues: rows, total: rows.length };
}
async function api(path, opts = {}) {
  if (opts.method && opts.method !== 'GET') throw new Error('this is a shared read-only copy of the hub. Make the change in the hub itself.');
  const [p, q] = path.split('?'); const qs = new URLSearchParams(q || '');
  const parts = p.split('/').filter(Boolean).map(decodeURIComponent);
  const miss = () => { throw new Error('not in this shared copy. Open the hub for it.'); };
  if (parts[0] === 'me') return SNAP.me;
  if (parts[0] === 'overview') return SNAP.overview;
  if (parts[0] === 'runs') { const c = qs.get('client'); return { runs: SNAP.runs.filter((r) => !c || r.client === c) }; }
  if (parts[0] === 'issues' && parts.length === 1) return snapIssues(qs);
  if (parts[0] === 'issues') { const i = SNAP.issues.find((x) => x.issue_key === parts[1]) || miss(); return { ...i, ...(SNAP.issue[parts[1]] || { events: [], observations: [] }) }; }
  if (parts[0] === 'clients') {
    const c = SNAP.clients[parts[1]] || miss();
    if (parts[2] === 'summary') return c.summary;
    if (parts[2] === 'agenda' && parts.length === 3) return c.agenda_weeks;
    if (parts[2] === 'agenda') return c.agendas[parts[3]] || miss();
    if (parts[2] === 'plan') return { history: (c.plans || {})[parts[3]] || [] };
  }
  return miss();
}
"""


def snapshot(mode: str = "live") -> dict:
    app = make_app(mode=mode)
    t = TestClient(app)
    j = lambda path: t.get("/api" + path).json()  # noqa: E731
    me = j("/me")
    snap = {"me": me, "overview": j("/overview"), "runs": j("/runs")["runs"], "issues": j("/issues")["issues"], "issue": {}, "clients": {},
            "built_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="minutes")}
    for i in snap["issues"]:
        d = j(f"/issues/{i['issue_key']}")
        obs = [{k: o.get(k) for k in ("state", "observed_at", "run_id", "observed")} for o in d.get("observations", [])]
        if d.get("events") or len(obs) > 1:  # the page shows history and "N observations across runs"; a single observation is never shown
            snap["issue"][i["issue_key"]] = {"events": d.get("events", []), "observations": obs}
    for c in me["clients"]:
        cq = c.replace(" ", "%20")
        weeks = j(f"/clients/{cq}/agenda")
        cur = datetime.fromisoformat(weeks["current"]).date()
        wanted = {weeks["current"], (cur - timedelta(days=7)).isoformat(), (cur + timedelta(days=7)).isoformat(), *[w["week"] for w in weeks["weeks"]]}
        agendas = {w: j(f"/clients/{cq}/agenda/{w}") for w in sorted(wanted)}
        snap["clients"][c] = {"summary": j(f"/clients/{cq}/summary"), "agenda_weeks": j(f"/clients/{cq}/agenda"), "agendas": agendas}
    return snap


def build(snap: dict, src: Path) -> str:
    html = src.read_text()
    pat = re.compile(r"async function api\(path, opts = \{\}\) \{\n.*?\n  return r\.json\(\);\n\}\n", re.S)
    assert pat.search(html), "api() helper not found in web2/index.html; update scripts/share_hub2.py"
    html = pat.sub(SHIM.lstrip("\n"), html, count=1)
    data = json.dumps(snap, separators=(",", ":"), default=str).replace("<", "\\u003c")
    # Light mode only (Yaniv, 2026-12-07): no system or stored dark scheme, and no Dark mode button.
    html = html.replace('<meta name="color-scheme" content="light dark">', '<meta name="color-scheme" content="light">', 1)
    html = re.sub(r"try \{ document\.querySelector\('meta\[name=\"color-scheme\"\]'\)\.content = localStorage[^\n]*\n", "", html, count=1)
    # The artifact viewer re-wraps the head, so the :has(> head > meta) rules never match there: set the scheme outright.
    html = html.replace("  color-scheme: light dark;\n  &:has(> head > meta[name=\"color-scheme\"][content=\"dark\"]) { color-scheme: dark; }\n  &:has(> head > meta[name=\"color-scheme\"][content=\"light\"]) { color-scheme: light; }\n", "  color-scheme: light;\n", 1)
    html = html.replace("</style>", "#theme { display: none; }\n</style>", 1)
    assert 'content="light">' in html and "localStorage.getItem('hub2-color-scheme')" not in html
    # The snapshot goes first in the body: the page's script runs as it is parsed and reads it at once.
    html = html.replace("<body>\n", f'<body>\n<script type="application/json" id="hub2-snapshot">{data}</script>\n', 1)
    return html


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "data" / "hub2" / "share.html"))
    ap.add_argument("--mode", choices=["live", "fixture"], default="live")
    a = ap.parse_args(argv)
    snap = snapshot(a.mode)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(snap, ROOT / "web2" / "index.html"))
    print(f"{out}: {out.stat().st_size // 1024} KB, {len(snap['issues'])} issues, {len(snap['clients'])} clients, built {snap['built_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
