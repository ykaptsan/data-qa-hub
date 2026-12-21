# Data QA Hub, review version (hub2)

An isolated replacement for the current hub, built 2026-11-23 against the Ground Rules doc and the
DS&A and Media Sync weekly agenda. It runs beside the current hub, on its own port and its own store,
and never writes to a sheet, tracker, Snowflake object or Sisense.

## Run it

```bash
cd ~/data-qa-hub && source .venv/bin/activate
pip install -r requirements.txt
python -m hub2.jobs run --mode from_dir --path data/live     # evaluate the read-only Snowflake pulls (default)
python -m hub2.jobs serve --port 8788                         # http://localhost:8788
```

Demo on synthetic data (separate store, labelled in the UI):

```bash
python scripts/make_fixtures2.py
python -m hub2.jobs run --mode fixture
python -m hub2.jobs serve --port 8789 --mode fixture          # http://localhost:8789
```

In the Claude desktop app the launch configs are `qa-hub2` (8788, live rows) and `qa-hub2-demo` (8789).
Tests: `python -m pytest -q` (43 tests: 24 for the current hub, 19 for hub2).

Direct Snowflake queries (`--mode live`) use the current hub's connection (`hub/snowflake_client.py`,
env vars in README). The rows in `data/live` were pulled read-only through the authorized Snowflake
connection on 2026-11-23 with the SQL in `sql/` (one file per dataset, every query bounded by a
date window and a client).

## What it does

Per client and per run: load the datasets, evaluate eight rule modules, reconcile into the issue
store, record coverage. A run has an id, start/finish, counts, and per-rule coverage; a rule that
could not run is marked incomplete and its open issues are *not* marked as passing.

| Rule | What it compares | Status model |
| --- | --- | --- |
| NK naming keys | Traffic Sheet naming keys vs observed Snowflake keys, both directions, per platform scope. Cases: duplicate sheet rows, no mapping, ambiguous map, cross-client, missing tracker row, no delivery once eligible | fail / pending (inside 48 h) / unchecked (refresh not covered or stale) |
| DL delivery | zero-impression records, stopped while live, after end date, delivering while paused, Data Confirmation blank | fail / unchecked |
| FR freshness | per delivery source (V_FACTS_AD load dates) and per sheet (TRACKER.LOADS/SOURCES) | fail (stale) / info |
| NM sheet | naming-convention shape, Ad Type vs prefix, status conflicts, UTM bad values; approved UTM mapping → mismatch (feed agreement does not excuse it); no mapping → Unchecked | fail / unchecked |
| CR creative | creative name three ways (sheet, DIM_ALL, naming token), variant at the defined position (optional/required/unknown), rotation timing | fail / unchecked |
| PL pipeline | first verifiable gap: DIM_ALL → V_FACTS_AD → DIM_PLACEMENT → V_THIRDBASE_DAILY; Sisense cube build; UCM Ad Cost tie-out | fail / pass / unchecked |
| SP spend | pacing vs the prorated flight budget (reported, no band approved); plan snapshot kept read-only; plan-to-date missing → Unchecked; UCSF list spend open | info / fail / unchecked |
| PF performance | baseline break per campaign (needs verification until ranges are client-approved); Nextdoor pending; reach unavailable (UCSF) | fail+needs input / unchecked / info |

Issue identity: `sha1(client, check, business grain, anchored window)`, identity version 1. Reruns
update the same row (last seen, evidence, rule version) and never touch owner, notes or status. A
Verified issue the rule still detects stays Verified (Yaniv, 2026-12-08: nothing comes back up unless a person
reopens it); its history gets one `still_detected` line per Verified stretch, and Violet is not asked again.
Human statuses: Open, Investigating, Waiting on confirmation, Ready for verification, Verified.

### The hub closes what it no longer detects (2026-12-21)
Yaniv's ask: the team should not have to clear flags the hub itself can see are gone. So when a run with complete
coverage no longer reports an issue (machine state "no longer detected"), the hub sets its status to Verified itself,
`verified_by = 'hub'`, and writes one plain-English line (`verified_note`, also a `status` event by actor `hub` with
the run id) that quotes what the person had marked and written: "Closed by the hub. Sarah marked this Waiting on
confirmation on Dec 8 and wrote: 'asked media to pause it'. The hub checked again on Dec 21 with complete data and
no longer finds it, so it marked it Verified. Nothing more to do; if it comes back, it reopens on its own."
Rules around it: incomplete coverage or a stale source never closes anything (the state is "not re-evaluated");
a hub-closed issue that the rule detects again reopens as Open and regressed, with a `regressed` event by `hub`
(a person's Verified still stays Verified, as before); a person who marks a hub-closed issue Verified takes it over
(`verified_by` becomes their name and it stops reopening on its own); replaying a run never closes twice.
`hub_status_at` records when the hub last changed a status itself: the live page's overlay and
`scripts/pull_hub_edits.py` let a hub change win over any page edit made before it, and a later page edit wins.
On the page: the client page gets a "Closed by the hub" panel (the ones someone had marked or commented on first),
the issue queue gets "Still detected", "No longer detected" and "Closed by the hub" chips plus "Mark selected
Verified" for closing a selection by hand, and the issue page shows the hub's line as a green banner.
Tests: tests/test_hub2_store.py (close, reopen, replay, takeover, pull_hub_edits guard).
Machine state beside it: failing / pending / unchecked / no longer detected / not re-evaluated.

## Website

Overview (all clients), client page (totals with definitions, freshness by source, by check, naming
keys by platform, coverage, attention list, sources and creatives), issue queue with filters
(client, platform, campaign, check, status, detection state, severity, age, owner, needs team input,
overdue, regressed, search), issue page (expected vs observed, raw evidence, source and refresh
relied on, rule version, history, status/owner/note, bring into the agenda), weekly agenda per
client and week (America/New_York; pre-filled from the sheet; editable sections per team; issues by
reference; copy for Slack or a Doc; shareable URL), runs.

Client scope is enforced server-side from the `X-Hub-User` header (config/hub2.yaml `users`). The
UI sends no header today (only DS&A uses the hub, so everyone acts as the default user); in a
rollout the BPD access proxy sets it. An unknown user sees nothing. Agenda edits and issue workflow are
stored server-side (SQLite, WAL) so everyone with access sees the same thing across browsers.

## Violet's second opinion

Decided with Yaniv 2026-11-24. After each run, hub2 asks Violet (through her Gateway API, see the main
README) about every issue that is failing, not Verified, in the configured severities (client-visible by
default), and that she has not been asked about yet; a regressed issue is asked again. The prompt gives
her the finding, the identity and what the hub observed, and asks for AGREE / DISAGREE / CANNOT ANSWER
plus three sentences. The verdict, her text and the time are stored on the issue (`violet_*` columns,
an `issue_events` row of kind `violet`), shown as a pill in lists and on the issue page, and filterable
(`?violet=agrees|disagrees|unanswered|not_asked`). A disagreement never hides a flag; the call decides.
Each question is a paid agent run, so `config/hub2.yaml` caps `max_per_run` (40 per client per run) and
paces them; `python -m hub2.jobs violet --client X --limit N` works the backlog, `--dry-run` counts it.
Unanswered issues are retried after `retry_unanswered_hours`.

## The verified real-data slice

**Cottage Health × Meta**, verified 2026-11-23 against live rows:

- Sheet side: 107 Meta rows on the Cottage tracker (TRACKER.V_TRACKER_TRAFFIC_ADS, non-historical).
- Snowflake side: DIM_ALL keys joined to V_FACTS_AD, data source SM, prefixes FBStatic/FBAnimated/FBVid/FBCarousel/BPost.
- Join: `lower(naming convention)` = `naming_key`, whitespace collapsed, nothing else normalized; aliases only from `config/aliases.yaml` (empty today).
- Evidence kept raw: `data/live/slices/cottage_social_sheet.json`, `cottage_sm_facts.json`.
- Found: the SM source also carries traditional media (Trad_*) and bare Meta ad IDs with no naming convention; those are outside the Meta scope by prefix. Nextdoor delivery arrives through the **S3** feed, not SM, so Nextdoor is matched by naming convention inside its own scope.

UChicago Sisense: the 'UCM Investment' measure on the UChicago Campaign Trend dashboard is `sum(FACTS_AD.Ad_Cost)` (Ad Cost as reported). Compared through the Sisense JAQL API with `sql/ucm_cost_by_month.sql`: September 2026 234,830.88 vs 234,830.88, October 23,613.54 vs 23,613.54, impressions identical. Evidence in `data/live/ucm_sisense_tieout.json`.

Limitations of the slice: the hub cannot see platform-side evidence (Meta Ads Manager), so verification starts at DIM_ALL; delivery eligibility relies on V_FACTS_AD `load_date` as refresh evidence (there is no separate Supermetrics load log in DB_BPD_P_RAW); the 48-hour lag is applied in whole days (2).

## Tested cases (tests/test_hub2_rules.py, tests/test_hub2_store.py, synthetic fixtures)

Matching and unmatched names · cross-client duplicate · ambiguous map (two DIM keys) · duplicate sheet
rows · reverse direction (delivering, no sheet row) · pending delivery at 47 hours · eligible missing
delivery at 48+ hours after a verified refresh · stale refresh at 48+ hours (S3) → Unchecked, never a
fail · explicit zero impressions · after end date · delivering while paused, also past the end date (same key, no after-end duplicate, closes after a quiet week) · Data Confirmation blank ·
optional variant absent (skipped) and present variant mismatch · creative name three ways with a sheet
typo · missing UTM mapping (Unchecked) vs mismatch despite feed agreement · full budget without a
plan-to-date (Unchecked) with plan snapshot · performance break needing verification · reach
unavailable · rerun dedupe · workflow edits survive reruns · incomplete coverage never passes ·
a Verified issue stays Verified when still detected · client isolation in the API · agenda per client and week with
issue references. Rendered UI checked on desktop and at phone width.

Which checks run on real data vs fixtures: all eight rule modules run on the real pulls for all five
clients; the fixture set exists for the demo and the tests. Sisense cube freshness is read live when
`SISENSE_SECRET_NAME` is set.

## Clients and what is verified live

| Client | Sheets loaded | Delivery data | Notes |
| --- | --- | --- | --- |
| Cottage Health | 2 of 3 (Audio external not loaded) | SM, S3, 1P, 1P_Video | verified slice (Meta) |
| Adventist Health | 3 of 3 | SM, S3, 1P, BRKTHRU | 45 duplicate sheet rows (partner tabs repeat ads) |
| UChicago Medicine | 2 of 5 | SM, BRKTHRU | Ingalls and Ascension St Joseph are separate DIM_ALL clients (rolled-up issue); Sisense tie-out verified |
| UCSF Health | 3 of 3 | SM, S3, 1P, BRKTHRU | reach unavailable; list spend open; variant position undefined |
| AdventHealth | 2 of 7 | SM, 1P, 1P_Video, BRKTHRU | 787 ED Precision ads delivering with no loaded sheet row |

## Remaining dependencies for an internal rollout

1. **Hosting and identity.** Proposal: one small container (ECS or App Runner) in the BPD AWS account
   behind the existing SSO proxy that sets `X-Hub-User`; SQLite on an EFS volume for the review, moving
   to RDS Postgres if write contention appears. The store boundary is one module (`hub2/store.py`).
2. **Read-only Snowflake service role.** `SVC_DATA_QA_HUB` with key-pair auth and a role limited to
   SELECT on DB_BPD_P_RAW.TRACKER, REPORTING_LEVEL02 (DIM_ALL, V_FACTS_AD), SEMANTIC (DIM_PLACEMENT,
   V_THIRDBASE_DAILY) (request drafted in docs/requests/snowflake-service-user.md).
3. **Refresh arrangement.** Daily run after the 12:00 UTC sheet loader and the 15:00 UTC cube build
   (so 15:30 UTC), one run per client, retries at the load step. Not enabled until authorized.
4. **Sarah's UTM mapping rules** → `config/utm_mappings.yaml`. **Variant positions** for the 16-part
   specs and the UCSF/Cottage tabs that use position 10 for market/audience → `config/hub2.yaml`.
5. **Approved aliases** → `config/aliases.yaml`. **Client-approved KPI ranges** and the **off-pace band**
   → `config/hub2.yaml`. **Nextdoor KPI** confirmation.
6. **Unloaded sheets** (AdventHealth CFD/WFD/GA, UCM Doximity/Medscape/BPD+UCM, Cottage Audio) added to the
   TRACKER loader; until then they show as missing-tracker-row issues and a Sources warning.
7. A **Violet user for the hub on prod** (its `_id` in `VIOLET_USER_ID`; the gateway key is already read from SSM) and the **planned rotation dates** column if rotation timing is wanted.

## What replaced what

The current hub (port 8787) keeps a flat list of flags per run with notes; the review version adds a
stable issue identity across runs, the machine-state/workflow split, per-source freshness, the 48-hour
lag and refresh-coverage gate, the bidirectional key check with named cases, three-way creative names,
plan snapshots, server-side agendas per client and week, client scoping, run metadata and coverage.

## Traffic-sheet row links (2026-12-07)

Every issue page lists the sheet rows the rule read, each with an **Open traffic-sheet row** link.
The link is built from the loader's own evidence: the workbook id (`FILE_ID`) and row number
(`ROW_NUM`, verified to be the real spreadsheet row) come from `V_TRACKER_TRAFFIC_ADS`; the tab id
(gid), which the loader does not record, comes from `config/sheet_tabs.yaml` (titles and ids read
once from Google Sheets metadata; the data team keeps it current). The hub never guesses: with all
three it opens the row (`range=N:N`); without the gid it opens the workbook and names the tab and
row; when a sheet title matches more than one workbook it says so and gives no link; a row that is
not in the latest load is labelled as coming from the run that found it. Links carry ids only, never
cell contents. Resolution happens when the issue is read (`hub2/sheetlink.py`, `GET /api/issues/{key}`
→ `sheet_rows`), so stored evidence and issue keys are unchanged. Older ads pulls get `file_id` and
`landing_url` from `data/live/sheet_rows.json` (sql/ads.sql carries both from now on).

## Where to look, in front of every title (2026-12-07)

The Issue column and the Start here cards begin with where the analyst should look, so repeated
headlines can be told apart without opening them: "St. Helena: Live on the sheet, but no delivery in
Snowflake". `hub2/where.py` works it out per issue: a verified market/entity when the issue is about
a naming key (position 4 of the name, position 3 as fallback, looked up in `config/markets.yaml`,
which is generated from the naming app's own MARKET per name in DIM_ALL; nothing is read off tab or
campaign names); otherwise the most specific context the issue carries: the sheet tab, the platform
(and the client Snowflake files it under), campaign and channel, the host, data source or Sisense
cube; account-wide issues say "account-wide". When two issues of one client would still read alike,
a short identifier from values the issue already has is appended (platform, campaign, creative and
size tokens, sheet row, the differing name token, the month). The prefix is searchable (the issues
endpoint matches `q` against it) and changes no issue key, state, filter or link.

## Landing-page check (2026-12-07)

`hub2/landing.py` fetches the **Landing Page URL** of every row that should be live, inside the
daily run (`python -m hub2.jobs run`, before the rules) or by hand (`python -m hub2.jobs landing
[--dry-run] [--client X] [--limit N]`). Rules, all in `config/hub2.yaml` under `landing_pages`:

- only hosts on `approved_hosts` are ever opened (exact host, or `.domain` for its subdomains); the
  deny list (Egnyte, Zoom, Google Docs, job portals, link trackers) wins. **The list is empty until
  the data team approves it**, so today every link shows "Not checked: host not on the approved list".
- one cookie-free GET per distinct URL, exactly as written on the sheet (UTMs kept, nothing repaired),
  no JavaScript, no forms, no credentials, at most 256 KB read, 10-second timeout, at most 5 redirect
  hops each checked against the same lists, one request per two seconds per host, a per-run cap and a
  time budget so the delivery rules never wait; private and loopback addresses are refused.
- results are cached by exact URL in the store (`landing_checks`) for 24 hours; "couldn't verify"
  results are retried after 6 hours.

Outcomes (`hub2/rules/landing.py`, prefix LP): **Works** (2xx HTML; the page title or final URL and the
check time are shown on the row; this means "reached as HTML", not a browser render or attribution
proof); **LP-BROKEN** per row (invalid URL, 404/410, other error page, redirect loop, not a web page);
**LP-REDIRECT** per row (redirects off the approved hosts; not followed; team decides); **LP-UNVERIFIED**
per tab (blocked, rate-limited, server error, timeout, bot challenge, no content type, or not checked
yet; unchecked, never a pass); **LP-NOT-APPROVED** per host (never opened); **LP-BLANK** per tab (no URL
at all; kept apart from broken links). LP-BROKEN is `internal` severity, so client-visible totals do
not move. The client page has a Landing pages panel with the counts.

To switch the check on for a client's public site, add its hosts to `approved_hosts`, for example
`[www.cottagehealth.org, cottagehealth.org, .adventisthealth.org]`, and run `python -m hub2.jobs landing
--dry-run` to see what would be fetched.

## The live hub (claude.ai artifact) and where edits live, 2026-12-07

**One live link:** https://claude.ai/artifact/DQyCyytkhiLtX9RBP4gwqx. It is the hub Yaniv uses; the local
server on port 8788 is the refresh engine behind it, not a second hub.

How it is wired. The page is web2/index.html with the run's results baked in by `scripts/share_hub2.py`
(every GET the site makes is answered from an embedded snapshot: issues, evidence, plain-English text,
where-to-look labels, row links, landing-page state). The human side is **not** in the snapshot: notes,
statuses, owners and agenda edits are written to the artifact's own database (the claude.ai `db`
capability, declared on publish with `user` for names) and read back live by everyone who can open the
artifact. Collections: `issues/<issue_key>` (status, owner, version, updated_at, updated_by),
`events/<issue_key>__<ts>__<rand>` (status / owner / note history, actor id only), `agendas/<client>__<week>`
(sections and items). Access rules: read at Viewer level, write at Contributor level and above; the
share menu is the only access control. Saving needs a claude.ai sign-in with access to the artifact;
a signed-out visitor sees the sign-in page and nothing else.

Why the old copy could not save: it was the same page with `api()` answering from the snapshot and
throwing on every write, because an artifact page has no server behind it. The local hub saves to
`data/hub2/live.sqlite` (tables issues, issue_events, agendas, agenda_sections, agenda_items) through
`hub2/store.py`; that store is not reachable from claude.ai.

Refreshing the live hub (daily, after the 12:00 UTC loader):
1. Export the live edits from the artifact database (Claude Code: `ArtifactData` list on `issues` and
   `events` with `out_dir`), then `python scripts/pull_hub_edits.py <dir>` to copy statuses, owners and
   notes into the local store, so the rules see the current statuses (Verified issues are never reopened by a run).
2. Pull rows, `python -m hub2.jobs run`, `python -m hub2.jobs violet` as before.
3. `python scripts/share_hub2.py` and publish data/hub2/share.html to the same URL (Artifact tool,
   same `file_path`, `url` set to the link). Edits are never in the page, so a republish never
   overwrites them (verified 2026-12-07: a test status, owner and note survived a republish).

Rollback: before each publish keep the file that is live (data/hub2/share-rollback-<date>-v<N>.html);
rolling back is publishing that copy to the same URL. The database is untouched by a rollback. To
return to a read-only page, publish with `capabilities: {}`.

Granting access: Share menu on the artifact, add a person by name, pick Contributor (saves notes and
statuses) or Viewer (reads only); nothing in the code decides who may write. `--labels-only` on the
share build leaves out the sheet row links and landing-page details for an audience not cleared for them.

## Look-alike names: "Is this the same ad?" (2026-12-07)

Yaniv, after ticket product-mgt#1441 (five Rideout display ads trafficked as `NCN`, `GSN` on the sheet; the hub flagged
them as no delivery while the dashboard showed them under the other name): whenever a name on one side is not totally
aligned with a name on the other, the flag must say so and ask whether the two are supposed to be linked.

- `hub2/lookalike.py` compares one name with a pool of names from the other side, inside one client. Three kinds:
  **one-token** (same number of parts, exactly one differs: `GSN` vs `NCN` at position 3), **similar** (several parts
  rewritten but still the same name: a hand-typed boosted-post name), **creative** (a free-text Meta post name that
  carries the convention's creative token). A different size, duration, or trailing number (`728x90` vs `300x250`,
  `Julia30` vs `Julia90`) is a sibling ad, never a look-alike. At most three matches, best first.
- Where it runs: `NK-NO-DELIVERY` and `DL-STOPPED` compare the sheet name with the names delivering on no sheet
  (`unsheeted`); `NK-MISSING-TRACKER` compares the delivering name with every current sheet name. The matches go into
  `evidence.lookalikes` (name, where it differs, its delivery or its sheet row). Rule version 1.1; issue keys unchanged.
- What the person sees: the title says "a look-alike name is delivering" (or "looks like a name that is on a sheet"),
  the summary names the look-alike and asks "Are these the same ad?", the fix steps say how to link it in the naming app
  (set New Naming Convention on the data-side entry to the sheet name; adding it as its own name does not link it) or
  fix the sheet, and an "Is this the same ad?" panel shows the two names with the differing part marked. The list and
  Start here cards carry a `look-alike name` pill. The agenda line uses the same title.
- The hub never merges the two on its own: that stays `config/aliases.yaml`, approved by a person.
- On the Dec 7 data: 7 no-delivery flags (5 Rideout Access display, 2 Cottage Julia90) and 8 unsheeted flags carry a
  look-alike. Tests: `tests/test_hub2_lookalike.py`, the fixture pair `..._SB_..._NeverDelivered` / `..._GV_...`.

## The weekly agenda drafts the media sync (2026-12-08)

Yaniv fills in the DS&A and Media Sync docs himself now, so the hub drafts each week's agenda in the doc's own shape
(the UChicago agenda of December 7, 2026 is the working example): four headings, Client and market context (AMs),
Campaign activity and optimization (Media), Traffic Sheet and dashboard QA (DS&A), Shared discussion and follow-ups,
with the doc's prompt lines under each. `hub2/agenda.py`:

- `prefill` writes one bullet per campaign launching (per channel, with the date, and a question when the launch date
  has passed but the sheet still says it is not live), per rotation, per campaign ending; the Traffic Sheet section
  from the hub's sheet checks (no delivery, Data Confirmation to update, delivering after end, paused but delivering,
  not in the naming app, loader problems, last edits); Performance from the week-over-week check; the Snowflake
  coverage line under Data or dashboard flags; Team input from issues that need the team.
- `agenda_line(issue)` is the sentence for a flag: where to look, what the sheet says, what the data says, the question
  for the team, then "(Sources: sheet, tab, row; Snowflake view)". The agenda page, the Markdown (Doc) copy, the Slack
  copy and the live hub all use it (`agenda_line` is on the issue detail and in the share snapshot).
- Dates are written 12/7 like the docs; the client is named the short way (UChicago, Cottage, Adventist, UCSF).
- Sections keep their keys, so saved sections from before still show; `new_tactics` was folded into launching.

### The client's internal status sheet as a source (2026-12-08)

`config/sources.yaml` → client → `status_sheet` names the tracker tab (UChicago: INTERNAL UCM Status Sheet, Performance
Marketing). The hub reads a pulled copy at `data/live/status_sheets/<name>.raw.json`: the Sheets API values for the tab
(`get_values` on the range in the config) wrapped as `{client, spreadsheet_id, title, tab, range, pulled_at, values}`.
`hub2/status_sheet.py` finds the header row, carries program area, project number and name down, keeps the sheet's row
numbers and column letters (so a bullet cites "Performance Marketing F26:G26"), and:

- campaign rows (program area with "campaign", status In-Market / In Progress / Forecasted / w/ client / At Risk; not
  On Hold, Pending, Completed, and not recos, memos or budgets) become launching bullets next to what the traffic
  sheet has for the matched campaigns, or ending bullets when the next steps mention a pause or end with a date;
- a row about a campaign the traffic sheet already drafted is appended to that bullet as "Status sheet: …";
- matching needs the whole campaign name, or two shared words; one generic word (Cancer, Ortho, Joint) never matches;
- Reporting rows in progress (dashboard, logins, OKR, monthly report) become Data or dashboard flags bullets.

Refresh: re-pull the tab with the Sheets connector, rewrite the raw file, run. Nothing is written to the sheet.

### One flag per sheet cell (2026-12-08)

Yaniv: the sizes of one creative sit in one traffic-sheet cell, so they do not need separate flags. `hub2/grouping.py`
runs on every rule's findings before reconciling: when a naming key sits on exactly one sheet row and that row's keys
differ in exactly one token (the size or duration), findings with the same check, state, severity and title merge
into one issue. Its key is the naming key with that token replaced by "*", computed from every key on the row, so it
is stable however many sizes are failing on a given day. The grouped issue carries `sizes`, `count`, `members`,
summed impressions and the union of rows; the text says "the 6 Display ReTargeting ads in ... (970x250, ..., one sheet
row)". Per-size issues that existed before the change go to "no longer detected". `scripts/hub2_carry_over_sizes.py`
carried their statuses, owners and notes onto the grouped issues once (SQLite with --apply, the live hub through the
batch files it writes for the ArtifactData tool); identical changes made on several sizes became one event naming them.
The live page shows an event once even when a refresh copied it into SQLite as well.

### Buyer Status blank (2026-12-08)

Yaniv: a launched row whose Buyer Status cell is blank means Media did not update the traffic sheet, so the sheet
cannot confirm the ad either. Two wordings, by whether delivery exists:
- No delivery: the NK-NO-DELIVERY flag becomes "Launched on the sheet with Buyer Status blank, and no delivery in
  Snowflake"; the fix and the agenda line ask Media and the AM whether the ad is live, paused or never launched, and
  say nothing can be confirmed until the sheet is updated.
- Delivering: new DL-BS-BLANK (internal) "Delivering, but Buyer Status on the sheet is blank": Media needs to set it.
  Every sheet row for the naming key counts (the same ad is often on several rows or tabs), so a key whose Core row
  says Live but whose Cadent rows are blank is flagged with those rows listed. On 2026-12-08: 5 such keys, all
  Adventist Cadent OSN; 19 no-delivery flags carry the blank wording (UCSF 14, Cottage 4, Adventist 1).

### Add to doc (2026-12-08)

The agenda page's **Add to doc** writes the agenda into the client's DS&A and Media Sync Google Doc
(`config/sources.yaml` → client → `sync_doc`). It runs on the live hub only, through the viewer's own Google Docs
connector (the artifact declares `mcp: {servers: [{server: "Google Docs", tools: [read_doc, update_doc]}]}`; the first
click asks the viewer to allow it). The local site has no Google access and says so; Copy as Markdown is the fallback.

How it writes: the Docs API cannot create a tab, so the person duplicates the Agenda Template tab and names it with the
meeting date ("December 7th, 2026"). The hub reads the doc, picks the tab whose date falls in the agenda's week, finds
each prompt line ("Campaigns launching in the next 30 days:") and writes the section's lines as bullets under it, then
fills "Client [ ]" and "Meeting date" (from the tab's name, since Cottage meets on Tuesday and the hub's week starts
Monday). Since 2026-12-08 (Yaniv: "delete the bullets from the previous week if I have to duplicate it myself") the
write is a replace, not an append: under every prompt the hub knows, a bullet whose text also appears in any
earlier-dated tab is deleted as carried over, a bullet written fresh this week stays, and a hub line that is already
there is not written twice, so a second click changes nothing. When everything under a prompt goes, one bullet is kept
and emptied (its newline carries the bullet formatting) and the lines are written into it. Edits go in descending index
order in one batchUpdate so nothing shifts. Flags are written as one bullet each with the latest note and status inline.
`doc_lines` on the agenda payload is what gets written. Tested on throwaway copies of the Cottage and UChicago docs each
time the logic changed (the copies are trashed afterwards). Clients: Cottage and UChicago today; UCSF and AdventHealth
have commented `sync_doc` stubs in config/sources.yaml waiting for their doc ids; Adventist Health gets none (not a
client in 2027, `sync_doc_note` says so on the agenda page).

### A pause request outlives the end date (2026-12-17)

What happened: 53 AdventHealth RMR ED Precision 2.0 ads were marked PAUSE on the sheet on Dec 8 and kept delivering
(DL-WHILE-PAUSED, client-visible, Violet agreed). Their sheet end date was Dec 15. On Dec 16 the TRACKER view
relabelled the rows ENDED, DL-WHILE-PAUSED stopped looking at them and every flag closed as "no longer detected"
while the ads were still serving. DL-AFTER-END would only have judged them two days later (source lag) and under
new keys, dropping the notes and Violet's verdict. AdventHealth went from 56 client-visible flags to 2 overnight
with nothing fixed.

Rule 1.3 (`hub2/rules/delivery.py`): a row is "paused" if the view says PAUSED / CANCELED / STOPPED, or if it says
ENDED and the sheet's traffic direction was PAUSE, CANCEL or STOP. Same check, same grain, so the issue key is
unchanged and the history stays attached; the flag's observed text adds "The sheet end date … has passed; this stays
open until a week goes by with no impressions", and the evidence carries `latest_end_date`. DL-AFTER-END skips a key
that DL-WHILE-PAUSED is reporting. Rows that were never paused are judged as before. The view spells cancelled
`CANCELED`; the rule now accepts both spellings (before, cancelled ads never reached this check).
Test: `test_paused_flag_survives_the_end_date`. Effect on 2026-12-17: AdventHealth back to 54 client-visible
(52 paused + 2), no other client changed. PIPE-06 and PIPE-07 in config/checks.yaml and docs/qa-checks.md say this.

## Daily refresh with the service user (2026-12-14)
Snowflake user TRAFFIC_SHEETS_SVC (role dsa_analyst, warehouse MONITORING_WH) logs in with a key pair
(`SNOWFLAKE_PRIVATE_KEY_PATH` in .env; the .p8 lives outside the repo). `python scripts/pull_live.py` writes the nine
Snowflake datasets into data/live in about 80 seconds, in the shapes `hub2.ingest.load_dir` reads, and leaves the
extras (status_sheets/, ucm_sisense_tieout.json, sheet_rows.json) as last pulled. The refresh is then:
pull the live hub's edits (db_list issues/events → scripts/pull_hub_edits.py), `scripts/pull_live.py`,
`python -m hub2.jobs run --mode from_dir --path data/live`, `scripts/share_hub2.py`, publish to the same artifact.
First run this way: 2026-12-14 (artifact version 31). Violet runs on prod (VIOLET_GATEWAY_ENV=prod, the hub's own user).

## Cloud daily refresh (2026-12-14)
Repo: https://github.com/ykaptsan/data-qa-hub (private, Yaniv's account). Cloud scheduled task "Data QA Hub daily refresh (cloud)",
8:30 AM America/New_York, environment "Yaniv Cloud", model Sonnet, https://claude.ai/code/routines/trig_01RMkhpzLU6FZZQyMrRBV51h.
The run has no disk of its own, so the hub's state (data/hub2/live.sqlite and data/live/) lives on the orphan branch `hub-state`,
always one commit: `scripts/cloud_refresh.sh` restores it, runs `scripts/refresh_hub2.sh`, snapshots the store with SQLite's
backup API, checks integrity, and force-pushes the branch with a lease on the commit it started from. `seed` publishes the laptop's
state as the first commit (done 2026-12-14); `restore` brings the cloud's state down to the laptop before working on it locally.
Secrets are environment variables on the cloud environment (SNOWFLAKE_PRIVATE_KEY holds the PEM text; VIOLET_GATEWAY_KEY the
prod key); hub/snowflake_client.py and hub/violet_client.py read them. The local scheduled task in the desktop app is the
fallback while the cloud one is being proven; only one of the two should be enabled, or the two states drift.

## Hosted on BPD's AWS (2026-12-15)

Drew provisioned the `qa-hub` box (Ubuntu 24.04, 2 vCPU, 2 GB, 20 GB persistent disk; SSH as `ubuntu`, Yaniv's key only,
from allowed IPs; the address is in Drew's Slack message, not here). Layout, as Drew asked:

- `/opt/qa-hub/app`: this repo, cloned read-only with the deploy key `~/.ssh/github_deploy` (added to the GitHub repo as a
  read-only deploy key). `/opt/qa-hub/.venv` is the venv; `app/.venv` is a symlink to it so the scripts work unchanged.
- `/etc/qa-hub/env` (600): the same variables as `.env` plus `SNOWFLAKE_PRIVATE_KEY_PATH=/etc/qa-hub/snowflake_key.p8`,
  `VIOLET_GATEWAY_KEY` (copied straight from SSM, never printed), `TZ=America/New_York`. No inline comments: systemd's
  EnvironmentFile does not strip them (that broke `VIOLET_GATEWAY_ENV` on the first start).
- `qa-hub.service`: `python -m hub2.jobs serve --port 8000`, bound to 127.0.0.1, restarts on failure. View it with
  `ssh -L 8000:localhost:8000 ubuntu@<box>` then http://localhost:8000 until Drew puts an internal URL in front.
- `qa-hub-refresh.timer`: daily 13:30 UTC (`Persistent=true`, so a missed run fires at next boot); the service does
  `git pull --ff-only origin main` then `scripts/refresh_hub2.sh` (backup, pull, run with Violet, build). Logs in
  `data/hub2/logs/`, plus `journalctl -u qa-hub-refresh`.
- The store was seeded from the `hub-state` branch on 2026-12-15 (2,014 issues). From then on the server's SQLite is
  its own truth: edits made in the app on the server stay there. The artifact + cloud task + laptop task pipeline keeps
  running in parallel until the internal URL exists and the team moves over; then those three get switched off.

Deploy a code change: push to main, then on the box `cd /opt/qa-hub/app && git pull --ff-only && sudo systemctl restart qa-hub`.
