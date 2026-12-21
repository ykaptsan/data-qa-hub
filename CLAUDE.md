# Data QA Hub — project context for Claude Code

Read this first in every session. It carries over the design conversation that
produced this repo (11 Nov 2026). README.md has the run steps.

## Who and what
Yaniv (data team, BPD Healthcare) is building this hub: one page where the data
team checks every client's campaign data on a consistent cadence. Traffic sheet
vs Snowflake vs the Sisense dashboards, with flags. Jigna is his manager and
wants him working bigger-picture; the hub should generate the media-call agenda
so those calls stop being data-in-the-weeds.

## Rules (decided, don't relitigate)
- If a campaign or creative is on the traffic sheet, its data is expected in the client dashboard.
- Launch and end dates: zero tolerance; any mismatch is a flag.
- Severity: client_visible / internal / warning. A check that could not run is reported as `unchecked`, never passed.
- Fix owners are decided on the media-team call; the hub records decisions, it doesn't assign.
- Performance: week-over-week and month-over-month only, never daily. Each campaign sets its own baseline after about month one; the flag is a break from that baseline, not a fixed percent. First-month swings are settling, not flags.
- Primary KPI per channel: CTR for Meta/search/display, VTR for CTV/programmatic video, engagement for rich media. Confirmed by Yaniv 2026-11-11.
- Spend: report pacing as a percent for now; the team sets the "off pace" threshold later.
- Cadence: reconciliation and pipeline daily (after the 12:00 UTC sheet loader); performance weekly; consolidated review + call agenda before each media call. Don't bombard the team when nothing needs action.
- Dashboard data is checked at BOTH sources (Yaniv, 2026-11-11): V_FACTS_AD, what Sisense shows, and V_THIRDBASE_DAILY, what Violet reads. Two pipeline stages.
- Join keys: campaign ID exists only for search and YouTube. Meta, display, rich media, video, CTV match on naming convention + UTMs.
- Naming conventions differ per client (Adventist 11; UCSF/Cottage 11; AdventHealth and UCM 16, confirmed by Yaniv 2026-11-11). The data team owns the spec in config/naming_specs.yaml.
- Data Confirmation is the DS&A-owned sheet column. Blank on a launched row is a flag. Troubleshooting with a note saying it's done is a stale-status flag.
- Violet's answers are context, never the check result. Since 2026-11-24 (Yaniv) hub2 also asks her for a second opinion on each client-visible failing issue, once when it appears and again on regression; her verdict (agrees / disagrees / unanswered) is shown next to the flag and never hides it. config/hub2.yaml `violet`, hub2/violet_check.py, `python -m hub2.jobs violet`.
- Never print, log, store or commit any token, password, or the Egnyte folder passwords that live in the sheets.
- Adventist Health is not a client in 2027 (Yaniv, 2026-12-08): no DS&A and Media Sync doc, no Add to doc, and nothing new built for it. UCSF and AdventHealth get Add to doc once Yaniv gives their sync doc ids (config/sources.yaml, commented `sync_doc` stubs).

## Design (decided)
Reworked 2026-11-23 after Micha's Violet Pilot QA run sheet (Yaniv asked for the same look and feel): one page per client in the shape of a run sheet. Client tabs on top; a facts panel and a tally (Failed / Blocked / Not built / N/A / Passed) with a bar; filter chips, search, Expand all, Copy failures; a sticky section index on the left; on the right every check from config/checks.yaml as an item with its ID, status pill, tags, "What it checks" (criteria, reads, pass when) and the flags it raised listed under it with notes and Mark done. Passed and N/A checks roll into one line per section. Tabs: Overview, one per client, Remaining (all open flags, by check), The checks (the full register with criteria, which is the granular ground-rules list Jigna asked for), Sources. The earlier design (below) still describes the voice and the flag detail; the restore point is git commit a30319b.
Combined direction: the Workspace (a tool the team lives in all day), the Flow (five-stage pipeline showing where data stops), the Brief (one plain-English sentence + Slack/client/agenda summaries). Professional site feel: home page with one sentence and three numbers, top menu (Home, Clients, Flags, Pipeline, Call agenda, Done, Sources), one page per client, flag detail opens inline under the row with a running notes log and Mark done. Plain English everywhere. Light mode default, dark toggle. BPD tokens: navy #07284C, green #78BF26, Lato.
Design canvas (not readable from Claude Code): https://claude.ai/artifact/d54af1b8-2f7f-4c11-adb8-5c07f9e531f2. Published preview: https://claude.ai/artifact/CiMC33KcfGByPM8z7hccKU.

## The check register (Jigna, 2026-11-23)
Jigna said the ground rules were too high-level: document every check explicitly, with the matching criteria, both directions, naming conventions on the tracker that lack a definition, and naming conventions submitted without impression data; the tool must show what was tested so coverage gaps are visible. config/checks.yaml is that list (42 checks, 30 built). hub/registry.py evaluates it per client at serve time: pass / fail (with the open flags) / blocked (data not read; never a pass) / na / not_built. Every flag kind maps to a check (tests/test_registry.py enforces it). New reverse check PIPE-09 (sql/unsheeted.sql): names delivering in V_FACTS_AD that are on no sheet; on 2026-11-23 it found 1,127 such names, 787 of them AdventHealth ED Precision 2.0 (the unloaded CFD/WFD sheets). `scripts/export_checks.py` writes docs/qa-checks.md for the Ground Rules doc; Yaniv's plan from the meeting is to update that doc first, then the tool, so keep the yaml and the doc in step.

## Review version (hub2), 2026-11-23
Built to Yaniv's brief as an isolated replacement: `hub2/` package, port 8788 (`qa-hub2`), its own SQLite store in data/hub2 (gitignored), `web2/index.html`. Read docs/hub2/README.md first. Key points: stable issue keys across runs with human workflow (Open → Investigating → Waiting on confirmation → Ready for verification → Verified) separate from machine state (failing / pending / unchecked / no longer detected / not re-evaluated); a Verified issue stays Verified even if the rule still detects it (Yaniv, 2026-12-08; it only gets a still_detected line in its history); since 2026-12-21 (Yaniv) the hub closes issues it no longer detects itself (Verified by 'hub', with a plain-English line quoting what the person had marked and written; it reopens as regressed if the rule finds it again, a person's Verified never does; a person marking a hub-closed issue Verified takes it over); delivery is never judged inside the 48-hour lag or against a stale or non-covering refresh; naming keys are matched both directions per platform scope (config/hub2.yaml `platforms`), aliases only from config/aliases.yaml, UTM mappings only from config/utm_mappings.yaml; weekly agenda per client and week (America/New_York) with issues by reference, copy to Slack/Doc. Verified real slice: Cottage × Meta; UChicago 'UCM Investment' = sum(Ad_Cost) ties to Snowflake to the cent (data/live/ucm_sisense_tieout.json). Discovery facts: Nextdoor delivery comes through data_source S3; SM also holds traditional media and bare Meta ad IDs; UCSF position 10 is audience/tactic, not variant; DIM_ALL files Ingalls and Ascension St Joseph as separate clients. The connector returns at most ~300 KB per query, so pulls are split per client (sql/*.sql are parameterised for that). Old hub stays untouched on 8787.

## What exists in Snowflake (discovered, not built by us)
- A loader runs daily at 12:00 UTC into DB_BPD_P_RAW.TRACKER (TRAFFIC_ADS, PLAN_LINES, SEM_CAMPAIGNS, ISSUES, SOURCES, LOADS) plus views V_TRACKER_AD_GAPS, V_TRACKER_AD_DELIVERY, V_TRACKER_CAMPAIGN_PACING. 15 sheets today. Owner unknown — find out before leaning on it.
- Lineage: TRACKER → DB_BPD_NCWA.PROD.DS_DIM_BPD (naming app) → REPORTING_LEVEL02.DIM_ALL / XFACTS_AD → SEMANTIC.DIM_PLACEMENT + FCT_MEDIA_DELIVERY_DAILY → SEMANTIC.V_THIRDBASE_DAILY (what Violet reads). config/table_map.yaml, signed off by Yaniv 2026-11-11.
- Sisense (verified from the API 2026-11-11): every client dashboard reads ONE ElastiCube, BPD_MARKETING_MONITORING, rebuilt by a Sisense schedule at 15:00 UTC daily (about 7 minutes). The cube pulls REPORTING_LEVEL02 views (V_FACTS_AD → cube FACTS_AD, DIM_ALL, V_DIM_AD_TYPE_PLUS → DIM_Ad_Type, V_DIM_CALENDAR, V_DIM_BPD, V_DIM_PRECISION_SEGMENT). It does not read V_THIRDBASE_DAILY. Widget → cube table → Snowflake view is in config/table_map.yaml (`dashboards:`), regenerated by `scripts/build_table_map.py`. The hub flags CUBE_STALE when the last successful build is older than `sisense.cube_max_age_hours`.
- On 2026-11-11: 544 ads live on sheets → 539 in DIM_ALL → 487 in the dashboard view → 449 fresh. UCSF Cancer Preference retargeting display stopped 10/31 (15 ads) and 13 never delivered.

## Connections
- Snowflake: env vars (README). Account jorpyye-pt10457 (locator LX74590, GCP us-central1). Browser SSO does NOT work on this account; password + MFA does (the client caches the MFA approval).
- Sisense: https://bpdhealthcare.sisense.com. Token in AWS Secrets Manager; find with list-secrets (name contains "isense"), set SISENSE_SECRET_NAME. Dashboards: CFD 69cabc70a63c04003051b755, WFD 69cabc9ca63c04003051b7fd, RMR 69caf37ea63c04003051c165, UCSF client 69de8d14a63c040030521f68. Titles read from Sisense 2026-11-11: 6a68db0de57060681f276f30 is "UChicago Campaign Trend DB" (Yaniv confirmed 2026-11-11; the design notes had it wrong as a UCSF QA duplicate), 6a2842ace57060681f26632f is "Cottage Campaign Trend DB", 68f9228192c5a01c2ef86da2 is "Adventist Core Campaign Trend DB"; config/sources.yaml now lists them under those clients.
- Violet: since 2026-11-24 the hub uses her Gateway API (wiki: github.com/bpd-dsa/violet/wiki/Gateway-API; private, read it in Chrome). OpenAI-compatible POST {base}/v1/chat/completions, model thirdbase-prod-native, headers x-api-key (shared key in AWS SSM us-east-2: dev /violet/dev/STRATEGIST_API_KEY, prod /strategist/API_KEY; read at run time, never stored), x-user-id (dev: eval_data_qa_hub; prod needs the hub's own Violet user _id, not created yet), x-conversation-id (uuid per ask). Dev https://dev-violet.bpdhealth.com/v1, prod https://violet.bpdhealth.com/v1. hub/violet_client.py; `python -m hub.violet_client probe|ask`. Verified on dev 2026-11-24. The old LibreChat login path and the `violet/qa-hub-login` secret are no longer used.
- Sheet IDs per client: config/sources.yaml. Seven sheets are `loaded: false` and need adding to the TRACKER loader.

## Pending with Yaniv
- Snowflake login for the hub itself: browser SSO is not enabled on the account (error 390190). Until a password or service user is set in .env, pull rows with the Snowflake connector in Claude and run `python -m hub.snapshot --from data/live`.
- Violet on prod needs a Violet user for the hub (its Mongo _id goes in VIOLET_USER_ID); ask Drew. Dev works with the eval_ test id.
- Who owns the TRACKER loader; add the seven unloaded sheets.

## Working style
Plain English in anything user-facing. Keep flags scannable: one sentence titles that name the ad. Group ads that broke the same way into one flag. Don't invent sample data; use real rows. When unsure which of several options Yaniv wants, build the likeliest and say what you assumed.
