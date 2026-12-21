"""Build a shareable, read-only copy of the hub2 website with the data baked in.

    python scripts/share_hub2.py                       # writes data/hub2/share.html
    python scripts/share_hub2.py --out /tmp/share.html

The copy is web2/index.html unchanged except for one thing: the `api()` helper answers from a JSON
snapshot embedded in the page instead of calling the server. Everything the site reads (overview,
client summaries, every issue with its plain-English wording, runs, this week's agenda) is captured
through the hub's own routes, so the copy shows exactly what the local site shows. Notes, statuses, owners and agenda edits are
saved in the artifact's own database (claude.ai `db` capability) and shared with everyone the owner gives access. Nothing else is added: the page looks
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
/* ---------- the hub as a claude.ai artifact: machine results come from the snapshot below; notes, statuses, owners and agenda
   edits are saved in the artifact's own database (claude.use('db')) and shared with everyone the owner gives access. ---------- */
const SNAP = JSON.parse(document.getElementById('hub2-snapshot').textContent);
const HUB = { db: null, user: null, me: null, canWrite: null, issues: {}, agendas: {}, ready: null, unsub: [], err: '' };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const nowIso = () => new Date().toISOString().replace(/\.\d{3}Z$/, '+00:00');
const docId = (s) => String(s).replace(/[^A-Za-z0-9_\-.~:@+]/g, '-');
HUB.ready = (async () => {
  try {
    if (!window.claude || typeof window.claude.use !== 'function') { HUB.err = 'no runtime'; return; }
    const [db, user] = await Promise.all([Promise.race([window.claude.use('db'), sleep(20000)]), Promise.race([window.claude.use('user'), sleep(20000)])]);
    HUB.db = db || null; HUB.user = user || null;
    if (HUB.user) { HUB.me = await HUB.user.me(); HUB.canWrite = await HUB.user.can('data.write'); }
    if (!HUB.db) { HUB.err = 'no database access in this view'; return; }
    const load = (col, into) => new Promise((resolve) => {
      let first = true; const timer = setTimeout(() => { if (first) { first = false; resolve(); } }, 10000);
      const un = HUB.db.collection(col).onSnapshot((snap) => {
        const next = {}; snap.docs.forEach((d) => { if (d.exists) next[d.id] = { ...d.data(), _id: d.id }; });
        HUB[into] = next;
        if (first) { first = false; clearTimeout(timer); resolve(); }
        else if (!['TEXTAREA', 'INPUT', 'SELECT'].includes((document.activeElement || {}).tagName)) render(false);
      }, (e) => { HUB.err = e.code || 'unavailable'; if (first) { first = false; clearTimeout(timer); resolve(); } });
      HUB.unsub.push(un);
    });
    await Promise.all([load('issues', 'issues'), load('agendas', 'agendas')]);
  } catch (e) { HUB.err = (e && e.code) || 'unavailable'; }
})();
const WRITE_HELP = () => HUB.db ? (HUB.canWrite === false ? 'you have view-only access to this hub. Ask the owner for Contributor access to save changes.' : 'the hub database refused the write.')
  : 'this view has no connection to the hub database (sign in to claude.ai with an account that has access).';
function ov(i) {
  const d = HUB.issues[i.issue_key];
  if (!d) return i;
  // The hub closed or reopened it after this live edit was made: the hub's change wins; the edit's owner is kept (Yaniv, 2026-12-21).
  if (i.hub_status_at && String(d.updated_at || '') < String(i.hub_status_at)) return { ...i, owner: d.owner ?? i.owner };
  return { ...i, status: d.status ?? i.status, owner: d.owner ?? i.owner, version: d.version ?? i.version, updated_at: d.updated_at ?? i.updated_at, verified_at: d.verified_at ?? i.verified_at,
    verified_by: d.status === 'Verified' ? (d.verified_by ?? i.verified_by ?? null) : null, verified_note: d.status === 'Verified' && d.verified_by === 'hub' ? i.verified_note : null, regressed: d.status === 'Verified' ? false : i.regressed };
}
/* Is this issue on its client's agenda for the current week? Database edits win over the snapshot. */
function onAgenda(client, key) {
  const c = SNAP.clients[client]; if (!c) return false;
  const wk = (c.agenda_weeks || {}).current; if (!wk) return false;
  const d = HUB.agendas[agId(client, wk)]; const items = d && d.items ? d.items : ((c.agendas[wk] || {}).items || []);
  return items.some((it) => it.issue_key === key);
}
function snapIssues(qs) {
  const g = (k) => qs.get(k) || '';
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const days = (s) => Math.floor((today - new Date(String(s).slice(0, 10) + 'T00:00:00')) / 864e5);
  let rows = SNAP.issues.filter((i) => SNAP.me.clients.includes(i.client)).map(ov).map((i) => ({ ...i, on_agenda: onAgenda(i.client, i.issue_key) }));
  for (const k of ['client', 'platform', 'campaign', 'status', 'owner']) if (g(k)) rows = rows.filter((i) => i[k] === g(k));
  if (g('check')) rows = rows.filter((i) => String(i.check).startsWith(g('check')));
  if (g('violet')) rows = rows.filter((i) => g('violet') === 'not_asked' ? i.violet_verdict == null : i.violet_verdict === g('violet'));
  if (g('state')) rows = rows.filter((i) => i.machine_state === g('state'));
  if (g('severity')) rows = rows.filter((i) => i.severity === g('severity'));
  if (g('needs_team_input') === 'true') rows = rows.filter((i) => i.needs_team_input);
  if (g('regressed') === 'true') rows = rows.filter((i) => i.regressed);
  if (g('open_only') === 'true') rows = rows.filter((i) => i.status !== 'Verified');
  if (g('verified_by') === 'hub') rows = rows.filter((i) => i.verified_by === 'hub');
  else if (g('verified_by') === 'person') rows = rows.filter((i) => i.status === 'Verified' && i.verified_by !== 'hub');
  if (g('q')) { const q = g('q').toLowerCase(); rows = rows.filter((i) => [i.title, i.observed, i.campaign, JSON.stringify(i.grain || {}), i.plain && i.plain.title, i.where && i.where.text].some((v) => String(v ?? '').toLowerCase().includes(q))); }
  if (g('age')) { const [lo, hi] = ({ today: [0, 1], week: [0, 7], older: [7, 1e4], month: [30, 1e4] })[g('age')] || [0, 1e4]; rows = rows.filter((i) => { const d = days(i.first_seen); return lo <= d && d < hi; }); }
  if (g('overdue') === 'true') rows = rows.filter((i) => i.status !== 'Verified' && days(i.first_seen) >= 7 && ['fail', 'unknown'].includes(i.machine_state));
  // same order as hub2/store.py issues(): blocks by severity; inside a block Verified last, then failing before no longer detected; then age
  const SEVR = { client_visible: 0, internal: 1, warning: 2 }, STR = { fail: 0, pass: 2 };
  const rank = (i) => [SEVR[i.severity] ?? 3, i.status === 'Verified' ? 1 : 0, STR[i.machine_state] ?? 1];
  rows.sort((a, b) => { const x = rank(a), y = rank(b); for (let k = 0; k < 3; k++) if (x[k] !== y[k]) return x[k] - y[k]; return String(a.first_seen).localeCompare(String(b.first_seen)); });
  return { issues: rows, total: rows.length };
}
function counts(rows) {
  const c = { open: 0, failing: 0, pending: 0, unchecked: 0, needs_team_input: 0, regressed: 0, client_visible: 0, hub_closed: 0, by_status: {} };
  for (const w of SNAP.me.workflow) c.by_status[w] = 0;
  for (const i of rows) {
    c.by_status[i.status] = (c.by_status[i.status] || 0) + 1;
    if (i.status !== 'Verified') { c.open++; if (i.machine_state === 'fail') { c.failing++; if (i.severity === 'client_visible') c.client_visible++; } }
    if (i.machine_state === 'pending') c.pending++;
    if (i.machine_state === 'unchecked') c.unchecked++;
    if (i.needs_team_input && i.status !== 'Verified') c.needs_team_input++;
    if (i.regressed) c.regressed++;
    if (i.verified_by === 'hub') c.hub_closed++;
  }
  return c;
}
async function names(ids) {
  const want = [...new Set(ids.filter((x) => x && /^u_/.test(x)))];
  if (!HUB.user || !want.length) return {};
  try { return await HUB.user.profiles(want); } catch (e) { return {}; }
}
async function issueDetail(key) {
  const base = SNAP.issues.find((x) => x.issue_key === key); if (!base) throw new Error('not in this hub');
  const i = { ...ov(base), ...(SNAP.issue[key] || { events: [], observations: [], sheet_rows: [] }) };
  const d = HUB.issues[key];
  let events = (i.events || []).slice();
  if (HUB.db) {
    try { const q = await HUB.db.collection('events').where('issue_key', '==', key).get(); q.docs.forEach((x) => { if (x.exists) events.push({ ...x.data(), _id: x.id }); }); } catch (e) { HUB.err = e.code || 'unavailable'; }
  }
  // the same note or change can sit in both the snapshot (copied down into SQLite by a refresh) and the database: show it once, the database copy first
  const sig = (e) => [e.kind, e.note || '', e.to_value || '', e.from_value || ''].join('|'); const seen = new Set();
  events = events.filter((e) => !!e._id).concat(events.filter((e) => !e._id)).filter((e) => { const k = sig(e); if (seen.has(k)) return false; seen.add(k); return true; });
  const ps = await names(events.map((e) => e.actor_id));
  events = events.map((e) => e.actor_id ? { ...e, actor: (ps[e.actor_id] && ps[e.actor_id].name) || 'Someone' } : e).sort((a, b) => String(a.ts).localeCompare(String(b.ts)));
  return { ...i, events };
}
async function saveIssue(key, body) {
  if (!HUB.db) throw new Error(WRITE_HELP());
  const cur = ov(SNAP.issues.find((x) => x.issue_key === key) || {});
  if (!cur.issue_key) throw new Error('not in this hub');
  if (body.version != null && Number(body.version) !== Number(cur.version)) throw new Error('stale: someone else changed this issue; reload and try again');
  const ts = nowIso(); const actor = (HUB.me && HUB.me.id) || null; const ev = [];
  const status = body.status, owner = (body.owner ?? '').trim(), note = (body.note ?? '').trim();
  const claim = status === 'Verified' && cur.status === 'Verified' && cur.verified_by === 'hub';   // a person confirms a hub close: it becomes theirs
  if (status && (status !== cur.status || claim)) {
    if (!SNAP.me.workflow.includes(status)) throw new Error('bad status');
    ev.push({ issue_key: key, ts, actor_id: actor, kind: 'status', from_value: cur.status, to_value: status, note: note || (claim ? 'Confirmed by a person; it no longer reopens on its own.' : null) });
  }
  if (owner !== (cur.owner || '')) ev.push({ issue_key: key, ts, actor_id: actor, kind: 'owner', from_value: cur.owner || null, to_value: owner || null, note: null });
  if (note && !(status && (status !== cur.status || claim))) ev.push({ issue_key: key, ts, actor_id: actor, kind: 'note', from_value: null, to_value: null, note });
  if (!ev.length) return issueDetail(key);
  const changed = status && (status !== cur.status || claim);
  const doc = { status: status || cur.status, owner: owner || null, version: Number(cur.version || 0) + 1, updated_at: ts, updated_by: actor,
    verified_at: changed ? (status === 'Verified' ? ts : null) : (cur.verified_at || null),
    verified_by: changed ? (status === 'Verified' ? 'person' : null) : (cur.verified_by || null) };
  try {
    await HUB.db.doc('issues/' + docId(key)).set(doc);
    for (const e of ev) await HUB.db.collection('events').doc(docId(key) + '__' + ts.replace(/[^0-9]/g, '') + '__' + Math.random().toString(36).slice(2, 8)).set(e);
  } catch (e) { HUB.err = (e && e.code) || 'write failed'; throw new Error((e && e.code === 'invalid_argument' && HUB.canWrite !== true ? WRITE_HELP() : ((e && e.message) || 'the hub database refused the write')) + ' [' + ((e && e.code) || 'error') + ']'); }
  HUB.issues[key] = { ...doc, _id: key };
  return issueDetail(key);
}
function latestNote(events) {
  const notes = (events || []).filter((e) => e.note && (e.kind === 'note' || e.kind === 'status'));
  if (!notes.length) return null;
  const e = notes.reduce((a, b) => (String(a.ts) >= String(b.ts) ? a : b));
  return { note: e.note, actor: e.actor || 'someone', ts: e.ts };
}
async function editNote(key, id, text) {
  if (!HUB.db) throw new Error(WRITE_HELP());
  text = (text || '').trim(); if (!text) throw new Error('a note cannot be emptied; keep at least a few words');
  if (!/^[A-Za-z0-9_\-.~:@+]+$/.test(id) || !id.startsWith(docId(key) + '__')) throw new Error('this note came with the run and cannot be edited here');
  try { await HUB.db.doc('events/' + id).update({ note: text, edited_at: nowIso(), edited_by: (HUB.me && HUB.me.id) || null }); }
  catch (e) { throw new Error(e && e.code === 'invalid_argument' && HUB.canWrite !== true ? WRITE_HELP() : ((e && e.message) || 'the hub database refused the write') + ' [' + ((e && e.code) || 'error') + ']'); }
  return issueDetail(key);
}
const agId = (client, week) => docId(client.toLowerCase().replace(/[^a-z0-9]+/g, '-')) + '__' + week;
function weekOf(s) { const d = new Date(s + 'T00:00:00'); const dow = (d.getDay() + 6) % 7; d.setDate(d.getDate() - dow); return d.toISOString().slice(0, 10); }
async function agendaView(client, week) {
  const c = SNAP.clients[client]; const base = c.agendas[week];
  if (!base) throw new Error('this week is not in the hub yet: ask for a refresh that includes it');
  const d = HUB.agendas[agId(client, week)] || {};
  const secs = base.sections.map((s) => { const x = (d.sections || {})[s.key]; return x ? { ...s, text: x.text || '', saved: true, updated_by: x.updated_by || null, updated_at: x.updated_at || null } : s; });
  const items = d.items ? d.items : base.items;
  const issues = [];
  for (const it of items) { const i = SNAP.issues.find((x) => x.issue_key === it.issue_key); if (i) { const full = await issueDetail(i.issue_key); issues.push({ ...full, latest_note: latestNote(full.events) }); } }
  const line = (i) => i.agenda_line || (((i.where && i.where.text) ? i.where.text + ': ' : '') + ((i.plain && i.plain.title) || i.title));
  const mdd = (s) => { const x = String(s || '').slice(0, 10); const m = x.match(/^(\d{4})-(\d{2})-(\d{2})$/); return m ? `${+m[2]}/${+m[3]}` : x; };
  const mdy = (s) => { const x = String(s || '').slice(0, 10); const m = x.match(/^(\d{4})-(\d{2})-(\d{2})$/); return m ? `${+m[2]}/${+m[3]}/${m[1]}` : x; };
  const text = {}; secs.forEach((s) => { text[s.key] = s.saved ? s.text : s.prefill; });
  const heads = {}; secs.forEach((s) => { heads[s.key] = s.heading; });
  const groups = base.groups || [{ heading: 'Agenda', sections: secs.map((s) => s.key) }];
  const flagLines = (b, sub) => issues.map((i) => b + line(i) + (i.latest_note && i.latest_note.note ? '\n' + sub + 'Latest (' + (i.latest_note.actor || 'someone') + ', ' + mdd(i.latest_note.ts) + '): ' + i.latest_note.note : '') + '\n' + sub + 'Status: ' + i.status + '; owner ' + (i.owner || 'unassigned') + '; hub issue ' + i.issue_key + '.').join('\n');
  const title = 'Client: ' + (base.client_short || client) + '     Meeting date: ' + mdy(base.meeting_date);
  const md = ['# DS&A and Media Sync', '## Weekly agenda', title, ''].concat(groups.map((g) => '### ' + g.heading + '\n' + g.sections.filter((k) => heads[k]).map((k) => heads[k] + ':\n' + (k === 'flags' ? (((text[k] || '').trim() ? text[k].trim() + '\n' : '') + (issues.length ? flagLines('- ', '  - ') : '- No flags brought in this week.')) : ((text[k] || '').trim() || '- '))).join('\n') + '\n')).join('\n');
  const slack = ['*DS&A and Media Sync, ' + (base.client_short || client) + ', ' + mdy(base.meeting_date) + '*'].concat(groups.map((g) => { const blocks = g.sections.filter((k) => heads[k]).map((k) => { let body = (text[k] || '').trim(); if (k === 'flags') body = [body, issues.length ? flagLines('• ', '    ↳ ') : ''].filter(Boolean).join('\n'); return body ? '_' + heads[k] + '_\n' + body.split('- ').join('• ') : ''; }).filter(Boolean); return blocks.length ? '*' + g.heading + '*\n' + blocks.join('\n') : ''; }).filter(Boolean)).join('\n\n');
  const docLines = secs.map((s) => { const lines = (text[s.key] || '').split('\n').map((x) => x.replace(/^[-•\s]+/, '').trim()).filter(Boolean); if (s.key === 'flags') issues.forEach((i) => lines.push(line(i) + (i.latest_note && i.latest_note.note ? ' Latest (' + (i.latest_note.actor || 'someone') + ', ' + mdd(i.latest_note.ts) + '): ' + i.latest_note.note : '') + ' [' + i.status + '; owner ' + (i.owner || 'unassigned') + '; hub ' + i.issue_key + ']')); return { key: s.key, heading: s.heading, lines }; });
  return { ...base, sections: secs, items, issues, markdown: md, slack, doc: base.doc || null, doc_lines: docLines, version: d.version || base.version, updated_at: d.updated_at || base.updated_at };
}
async function writeAgenda(client, week, mutate) {
  if (!HUB.db) throw new Error(WRITE_HELP());
  const id = agId(client, week); const base = SNAP.clients[client].agendas[week] || { sections: [], items: [] };
  const cur = HUB.agendas[id] || { client, week, sections: {}, items: base.items.map((it) => ({ issue_key: it.issue_key, note: it.note || '', added_by: null, added_at: it.added_at })), version: 0 };
  const next = JSON.parse(JSON.stringify(cur)); delete next._id; mutate(next); next.version = (cur.version || 0) + 1; next.updated_at = nowIso();
  try { await HUB.db.doc('agendas/' + id).set(next); } catch (e) { throw new Error(e && e.code === 'invalid_argument' && HUB.canWrite !== true ? WRITE_HELP() : ((e && e.message) || 'the hub database refused the write')); }
  HUB.agendas[id] = { ...next, _id: id };
  return { ok: true };
}
async function api(path, opts = {}) {
  await HUB.ready;
  const [p, q] = path.split('?'); const qs = new URLSearchParams(q || '');
  const parts = p.split('/').filter(Boolean).map(decodeURIComponent);
  const method = (opts.method || 'GET').toUpperCase();
  const body = opts.body ? JSON.parse(opts.body) : {};
  const miss = () => { throw new Error('not in this hub. Ask for a refresh.'); };
  if (parts[0] === 'me') return { ...SNAP.me, name: (HUB.me && HUB.me.name) || SNAP.me.name, hub: { saves: !!HUB.db, can_write: HUB.canWrite, error: HUB.err } };
  if (parts[0] === 'overview') return { ...SNAP.overview, clients: SNAP.overview.clients.map((c) => ({ ...c, ...counts(SNAP.issues.filter((i) => i.client === c.client).map(ov)) })) };
  if (parts[0] === 'runs') { const c = qs.get('client'); return { runs: SNAP.runs.filter((r) => !c || r.client === c) }; }
  if (parts[0] === 'issues' && parts.length === 1) return snapIssues(qs);
  if (parts[0] === 'issues' && parts[2] === 'notes' && method === 'PUT') return editNote(parts[1], parts[3], body.note);
  if (parts[0] === 'issues') { if (method === 'POST') return saveIssue(parts[1], body); return issueDetail(parts[1]); }
  if (parts[0] === 'clients') {
    const client = parts[1]; const c = SNAP.clients[client] || miss();
    if (parts[2] === 'summary') { const rows = SNAP.issues.filter((i) => i.client === client).map(ov); return { ...c.summary, counts: counts(rows), attention: (c.summary.attention || []).map(ov).filter((i) => i.status !== 'Verified') }; }
    if (parts[2] === 'agenda' && parts.length === 3) {
      const weeks = c.agenda_weeks.weeks.slice(); const seen = new Set(weeks.map((w) => w.week));
      for (const d of Object.values(HUB.agendas)) if (d.client === client && !seen.has(d.week)) { seen.add(d.week); weeks.push({ week: d.week, meeting_date: d.week, items: (d.items || []).length }); }
      return { ...c.agenda_weeks, weeks: weeks.sort((a, b) => String(b.week).localeCompare(String(a.week))) };
    }
    if (parts[2] === 'agenda' && parts.length === 4) return await agendaView(client, weekOf(parts[3]));
    if (parts[2] === 'agenda' && parts[4] === 'sections' && method === 'PUT') { const wk = weekOf(parts[3]); return writeAgenda(client, wk, (a) => { a.sections[parts[5]] = { text: body.text || '', updated_by: (HUB.me && HUB.me.id) || null, updated_at: nowIso() }; }); }
    if (parts[2] === 'agenda' && parts[4] === 'items' && method === 'POST') { const wk = weekOf(parts[3]); return writeAgenda(client, wk, (a) => { if (!a.items.some((x) => x.issue_key === body.issue_key)) a.items.push({ issue_key: body.issue_key, note: body.note || '', added_by: (HUB.me && HUB.me.id) || null, added_at: nowIso() }); }); }
    if (parts[2] === 'agenda' && parts[4] === 'items' && method === 'DELETE') { const wk = weekOf(parts[3]); return writeAgenda(client, wk, (a) => { a.items = a.items.filter((x) => x.issue_key !== parts[5]); }); }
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
        if d.get("events") or len(obs) > 1 or d.get("sheet_rows"):  # history, "N observations across runs", and the traffic-sheet row links
            snap["issue"][i["issue_key"]] = {"events": d.get("events", []), "observations": obs, "sheet_rows": d.get("sheet_rows") or [], "agenda_line": d.get("agenda_line") or ""}
    for c in me["clients"]:
        cq = c.replace(" ", "%20")
        weeks = j(f"/clients/{cq}/agenda")
        cur = datetime.fromisoformat(weeks["current"]).date()
        wanted = {weeks["current"], (cur - timedelta(days=7)).isoformat(), (cur + timedelta(days=7)).isoformat(), *[w["week"] for w in weeks["weeks"]]}
        agendas = {w: j(f"/clients/{cq}/agenda/{w}") for w in sorted(wanted)}
        snap["clients"][c] = {"summary": j(f"/clients/{cq}/summary"), "agenda_weeks": j(f"/clients/{cq}/agenda"), "agendas": agendas}
    return snap


def strip_private(snap: dict) -> None:
    """Labels only: no Google Sheets row links, no landing-page URLs or results, no per-host counts. Issue keys, states,
    titles and the where-to-look prefix stay."""
    for d in snap["issue"].values():
        d.pop("sheet_rows", None)
    for c in snap["clients"].values():
        c["summary"].pop("landing_pages", None)
    snap["labels_only"] = True


def build(snap: dict, src: Path) -> str:
    html = src.read_text()
    pat = re.compile(r"async function api\(path, opts = \{\}\) \{\n.*?\n  return r\.json\(\);\n\}\n", re.S)
    assert pat.search(html), "api() helper not found in web2/index.html; update scripts/share_hub2.py"
    html = pat.sub(lambda m: SHIM.lstrip("\n"), html, count=1)   # a callable: the shim holds backslashes that re.sub would read as escapes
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
    ap.add_argument("--labels-only", action="store_true", help="leave out the traffic-sheet row links and landing-page details (audience not cleared for them)")
    a = ap.parse_args(argv)
    snap = snapshot(a.mode)
    if a.labels_only:
        strip_private(snap)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(build(snap, ROOT / "web2" / "index.html"))
    print(f"{out}: {out.stat().st_size // 1024} KB, {len(snap['issues'])} issues, {len(snap['clients'])} clients, built {snap['built_at']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
