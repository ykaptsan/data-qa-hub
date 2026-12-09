# Data QA Hub

One page where the data team checks every client's campaign data on a
consistent cadence: traffic sheet vs Snowflake vs the Sisense dashboards.

## What is already built

- `config/sources.yaml` — every sheet ID and dashboard ID per client (data team owns it)
- `config/naming_specs.yaml` — naming-convention spec per client
- `config/table_map.yaml` — the pipeline stages, found from Snowflake. `signed_off: false` until Yaniv signs it
- `hub/checks.py` — sheet-row checks, loader-issue mapping, delivery-gap grouping, pipeline-stage checks
- `hub/performance.py` — week-over-week against each campaign's own baseline
- `hub/snapshot.py` — runs everything and writes `data/snapshot.json`
- `hub/app.py` — small API + the UI at `web/index.html`
- `hub/sisense_client.py`, `hub/violet_client.py` — wired behind interfaces; report **unchecked** until connected
- `tests/` — the real flags from the UCSF, RMR, Cottage and WFD sheets as tests

The sheets are already in Snowflake: a loader runs at 12:00 UTC daily into
`DB_BPD_P_RAW.TRACKER` (15 sheets today). The hub reads from there, then
traces each ad through `REPORTING_LEVEL02.DIM_ALL`, `SEMANTIC.DIM_PLACEMENT`
and `SEMANTIC.V_THIRDBASE_DAILY` (the view the dashboards read).

## Run it (5 minutes)

```bash
cd data-qa-hub
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Snowflake — your normal login. SSO:
export SNOWFLAKE_ACCOUNT=jorpyye-pt10457
export SNOWFLAKE_USER=<your user>
export SNOWFLAKE_AUTHENTICATOR=externalbrowser   # or, for the service user: SNOWFLAKE_PRIVATE_KEY_PATH=~/.snowflake/qa-hub/rsa_key.p8
export SNOWFLAKE_WAREHOUSE=<your warehouse>
export SNOWFLAKE_ROLE=<your role>

python -m hub.snapshot            # live run, writes data/snapshot.json
uvicorn hub.app:app --port 8787   # open http://localhost:8787
```

To see it without Snowflake: `python -m hub.snapshot --fixture` (sample built from real pulls on 2026-11-11).

Tests: `pytest -q`

## Finish in Claude Code (the 10%)

1. **Sisense.** Done 2026-11-11. `SISENSE_SECRET_NAME=monitoring/sisense` in `.env`.
   `python scripts/build_table_map.py` regenerates the `dashboards:` half of
   `config/table_map.yaml` (widget → cube table → Snowflake view, per dashboard
   in `config/sources.yaml`). The snapshot flags CUBE_STALE when the cube's
   last successful build is older than `sisense.cube_max_age_hours`.
   The token is read at runtime and never written to disk or chat.
2. **Violet.** The hub talks to her Gateway API (OpenAI-compatible,
   `POST /v1/chat/completions`, model `thirdbase-prod-native`; wiki page
   "Gateway API" in bpd-dsa/violet). No login: one shared key per environment,
   read from AWS SSM at run time (`/violet/dev/STRATEGIST_API_KEY` on dev,
   `/strategist/API_KEY` on prod, region us-east-2) and never written to disk.
   `.env`: `VIOLET_MODE=gateway`, `VIOLET_GATEWAY_ENV=dev|prod`,
   `VIOLET_USER_ID` (the Violet user the runs are logged under; on dev the
   test id `eval_data_qa_hub` gets the internal data policy, on prod it must be
   the hub's own Violet user `_id`). Check it with
   `python -m hub.violet_client probe` (no agent run) or
   `python -m hub.violet_client ask "..."` (one run; runs cost money, keep them
   few). Build against dev; switch to prod when the hub goes live.
3. **Sheets not yet loaded.** `config/sources.yaml` marks seven sheets
   `loaded: false` (CFD/EFD 2026, WFD 2026 + BrkThru, 2027 CFD/EFD and GA,
   UCM Doximity/Medscape, BPD+UCM, Cottage Audio). Add them to the TRACKER
   loader's source list so the hub sees them.
4. **Table map signed off** by Yaniv on 2026-11-11 (`config/table_map.yaml`); pipeline flags are internal.

## The check register

`config/checks.yaml` lists every check with its criteria; the UI shows each one per
client as Passed, Failed, Blocked, N/A or Not built. `python scripts/export_checks.py`
writes it as Markdown (docs/qa-checks.md) for the Ground Rules doc. The reverse
check (delivering names on no sheet) needs `data/live/unsheeted.json` from
sql/unsheeted.sql when running with `--from data/live`.

## Daily cadence

`scripts/run_daily.sh` after the 12:00 UTC loader (cron at 12:15 UTC). The
UI's "Refresh from Snowflake" button runs the same thing on demand.

## Rules the code follows

- If a campaign or creative is on the sheet, its data is expected in the dashboard.
- Launch and end dates: zero tolerance.
- A check that could not run is reported as unchecked, never passed.
- Fix owners are decided on the media call; the hub records the decision, it doesn't assign.
- Performance: week over week and month over month only; each campaign's own baseline after about month one.
- Never print, log or store the Egnyte passwords that live in the sheets, or any token.
