# Data QA Hub, every check it runs

Generated 2026-12-07 from `config/checks.yaml`. 30 of 42 checks are built; the rest are in the ground rules and listed as **Not built** so the gap is visible.

Each check is run per client. The hub reports it as Pass, Fail (with the flags it raised), Blocked (the data could not be read), N/A (does not apply to that client) or Not built.

## Traffic sheet vs Snowflake

Row-level checks on every current traffic-sheet row, run daily after the 12:00 UTC loader.

### REC-01 · Every live row has a naming convention

- **What is compared:** On rows whose expected state is live, the Naming Convention cell is not empty. Without it nothing can be matched to delivery data.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.naming_convention`, `expected_state`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** No live row on the client's sheets has an empty naming convention.
- **Status:** Built

### REC-02 · No naming convention has an empty slot

- **What is compared:** The naming convention has no two underscores in a row. Every position holds a value or NA.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.naming_convention`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every naming convention splits into non-empty parts.
- **Status:** Built

### REC-03 · Naming convention has the client's number of parts

- **What is compared:** Count of underscore-separated parts equals the client's spec in config/naming_specs.yaml (Adventist 11 or 12, UCSF 11, Cottage 11, AdventHealth 16, UCM 16). The dashboards split names by underscore, so an extra or missing part shifts every field after it.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.naming_convention`, `config/naming_specs.yaml`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every naming convention has an accepted part count for its client.
- **Status:** Built

### REC-04 · Ad Type column agrees with the name's prefix

- **What is compared:** The first part of the naming convention implies a family (FBStatic = static, FBVid = video, Display = banner, RMED = rich media, ...). The sheet's Ad Type column must be in the same family. Compared by family, not exact words, because the sheets write "Static Banner", ":15 Video", "Animated Ads (GIF)".
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.ad_type`, `naming_convention`, `config/naming_specs.yaml _prefixes`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Prefix family and Ad Type family agree on every row.
- **Status:** Built

### REC-05 · Creative name matches the creative mapped to the naming convention

- **What is compared:** The sheet's Creative Name equals the creative that DIM_ALL maps to the same naming convention (Sarah, ground-rules comment 4).
- **Direction:** Sheet → Snowflake
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.creative_name`, `REPORTING_LEVEL02.DIM_ALL.CREATIVE`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Creative names agree, ignoring case and spacing.
- **Status:** **Not built.** Needs: Confirm the DIM_ALL creative column; then about half a day.

### REC-06 · Variant in the naming convention matches the tracker

- **What is compared:** The position that holds the variant (per client) is parsed out of the naming convention and compared with the tracker's variant. Variant lives only in the NC on the tracker (Sarah, comment 5).
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.naming_convention`, `config/naming_specs.yaml positions`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Parsed variant equals the tracker's variant on every row.
- **Status:** **Not built.** Needs: Position map per client from the data team (which slot holds variant, size, CTA).

### REC-07 · Landing URL has a utm_campaign

- **What is compared:** The landing page URL does not contain an empty utm_campaign= parameter. Empty means sessions land with no campaign and never roll up to the client's totals.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.landing_url`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** No live row has an empty utm_campaign.
- **Status:** Built

### REC-08 · utm_medium follows the client's pattern

- **What is compared:** For a given utm_source, utm_medium is one of the values the client uses (config/naming_specs.yaml utm_medium_allowed, e.g. UCSF meta-bpd -> social-paid). A stray value splits sessions into two mediums in analytics.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.utm_source`, `utm_medium`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** Every utm_medium is on the allowed list for its utm_source.
- **Status:** Built

### REC-09 · UTMs on the sheet match the Snowflake dimensions

- **What is compared:** utm_source, utm_medium, utm_campaign and utm_content on the sheet equal the dimension values Snowflake derived for the same ad, using the data team's utm-to-dimension mapping.
- **Direction:** Sheet → Snowflake
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS utm_*`, `REPORTING_LEVEL02.DIM_ALL`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** All four UTMs agree.
- **Status:** **Not built.** Needs: Sarah's utm_x -> dimension mapping rules (ground-rules comment 6).

### REC-10 · Date cells on the sheet are real dates

- **What is compared:** Launch, end and created cells parse as dates. The loader reports cells it could not read ('Weekly', 'TBD'), dates it had to round ('4/31/27') and dates pulled out of a sentence ('OG Launch Date 10/27/2026, relaunch 11/2'). Only tabs that hold ads count; change logs and billing tabs are skipped.
- **Direction:** Sheet only
- **Reads:** `TRACKER.ISSUES codes BAD_DATE`, `DATE_CLAMPED`, `DATE_FROM_TEXT`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** The latest load raised no date issue on an ad tab.
- **Status:** Built

### REC-11 · End date is not before launch date

- **What is compared:** end_date >= launch_date on every row that has both. An end year earlier than the launch year is called out as a likely typo.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.launch_date`, `end_date`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** No row ends before it launches.
- **Status:** Built

### REC-12 · Buyer status is a known value and not Live past the end date

- **What is compared:** Buyer Status is one of the values the loader knows (Live, Paused, Ended, Cancelled, ...). A row marked Live whose end date has passed is reported.
- **Direction:** Sheet only
- **Reads:** `TRACKER.ISSUES codes UNKNOWN_STATUS`, `LIVE_AFTER_END`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** Every status is known and no Live row is past its end date.
- **Status:** Built

### REC-13 · Data Confirmation is filled on every launched row

- **What is compared:** On rows that have launched (launch date on or before today, state live, paused or ended), the DS&A-owned Data Confirmation cell is not blank. Grouped per tab.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.data_confirmation_raw`, `launch_date`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** No launched row has a blank Data Confirmation.
- **Status:** Built

### REC-14 · Buyer status and Data Confirmation agree

- **What is compared:** A row with Buyer Status Live does not carry Data Confirmation 'Data Ended'. One of the two is out of date.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.buyer_status_raw`, `data_confirmation_raw`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** No Live row says Data Ended.
- **Status:** Built

### REC-15 · Troubleshooting rows whose note says the fix is done

- **What is compared:** Data Confirmation is 'Troubleshooting' and the notes cell contains done, fixed, resolved, completed or added on. The status should have moved to Data Flowing.
- **Direction:** Sheet only
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.data_confirmation_raw`, `notes`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** No Troubleshooting row has a done note.
- **Status:** Built

### REC-16 · Budget cells are numbers

- **What is compared:** Gross and net budget cells parse as money. The loader reports cells like 'NET' or 'TBD'.
- **Direction:** Sheet only
- **Reads:** `TRACKER.ISSUES code BAD_MONEY`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** The latest load raised no money issue on an ad tab.
- **Status:** Built

### REC-17 · Launch and end dates in Snowflake equal the sheet

- **What is compared:** Zero tolerance. The launch and end dates Snowflake holds for the ad (from the naming app or the platform) equal the sheet's dates exactly. Today the hub checks the delivery side of this (PIPE-05 to PIPE-07), not the stored dates.
- **Direction:** Both ways
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS.launch_date`, `end_date`, `DB_BPD_NCWA.PROD.DS_DIM_BPD`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** Dates equal on every ad.
- **Status:** **Not built.** Needs: Confirm where Snowflake stores an ad's planned dates (naming app or DIM_ALL).

### REC-18 · Search and YouTube campaign IDs match the sheet

- **What is compared:** For paid search and YouTube, the campaign ID on the sheet exists in TRACKER.SEM_CAMPAIGNS and belongs to the campaign the sheet assigns it to. These channels match by ID, not name.
- **Direction:** Both ways
- **Reads:** `TRACKER.SEM_CAMPAIGNS`, `TRACKER.V_TRACKER_TRAFFIC_ADS`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every search and YouTube ID on the sheet is found and assigned to the same campaign.
- **Status:** **Not built.** Needs: Confirm the ID columns in SEM_CAMPAIGNS; about half a day.

## Pipeline, sheet to dashboard

Follows every ad the sheet says is live through each Snowflake layer to both dashboard sources, and back.

### PIPE-01 · Live ad has a record in the reporting dimensions

- **What is compared:** lower(naming convention) of every sheet-live, name-matched ad exists in REPORTING_LEVEL02.DIM_ALL.NAMINGCONVENTION. Missing means the naming app has no definition for it, so platform data can't be labelled (Jigna, 'tracker-submitted naming conventions lacking formal definitions').
- **Direction:** Sheet → Snowflake
- **Reads:** `TRACKER.V_TRACKER_TRAFFIC_ADS`, `REPORTING_LEVEL02.DIM_ALL`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every live, name-matched ad is in DIM_ALL.
- **Status:** Built

### PIPE-02 · Live ad has delivery rows behind the Sisense dashboards

- **What is compared:** The ad has rows in REPORTING_LEVEL02.V_FACTS_AD in the last six months (joined through DIM_ALL.DIM_BPD_KEY). V_FACTS_AD is what the Sisense cube is built from. Missing means the client dashboard cannot show it (Jigna, 'naming conventions submitted without impression data').
- **Direction:** Sheet → Snowflake
- **Reads:** `REPORTING_LEVEL02.V_FACTS_AD`, `REPORTING_LEVEL02.DIM_ALL`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every live ad in DIM_ALL has facts rows.
- **Status:** Built

### PIPE-03 · Live ad is in the placement table Sisense joins on

- **What is compared:** lower(naming convention) exists in SEMANTIC.DIM_PLACEMENT.NAMING_CONVENTION.
- **Direction:** Sheet → Snowflake
- **Reads:** `SEMANTIC.DIM_PLACEMENT`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every live ad in DIM_ALL is in DIM_PLACEMENT.
- **Status:** Built

### PIPE-04 · Live ad reaches the view Violet reads

- **What is compared:** The ad has rows in SEMANTIC.V_THIRDBASE_DAILY in the last six months, under the client's delivery name. An ad with Sisense data but no Violet data means the two dashboard sources disagree.
- **Direction:** Sheet → Snowflake
- **Reads:** `SEMANTIC.V_THIRDBASE_DAILY`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every ad with facts rows also has Violet rows.
- **Status:** Built

### PIPE-05 · Live ad is delivering

- **What is compared:** An ad the sheet marks live has delivery rows, and its last delivery is within the fresh window (5 days, which covers the 48-hour data lag). Never delivered since launch, or stopped while still live on the sheet, is a flag. Three or more ads of one campaign and channel that stopped on the same date are one flag (a feed stopped, not the ads). When a name delivering on no sheet is almost the sheet's name (one part differs, such as the market code; the same parts written differently; a free-text post carrying the creative name), the flag names it, says where the two differ and asks whether they are one ad (Yaniv, 2026-12-07). A different size, duration or trailing number is a sibling ad, not a look-alike. The hub never merges the two on its own.
- **Direction:** Sheet → Snowflake
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS gap SHOULD_BE_LIVE_NOT_DELIVERING`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** Every live ad delivered within the fresh window.
- **Status:** Built

### PIPE-06 · Paused or cancelled ad is not delivering

- **What is compared:** An ad the sheet marks paused or cancelled has no impressions in the last 7 days.
- **Direction:** Snowflake → sheet
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS gap DELIVERING_WHILE_STOPPED`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** No paused or cancelled ad had impressions in the last 7 days.
- **Status:** Built

### PIPE-07 · Ended ad is not delivering after its end date

- **What is compared:** An ad past its sheet end date has no impressions after that date. Under 100 impressions after the end is a straggler and only a warning; more is spend past the end date.
- **Direction:** Snowflake → sheet
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS gaps DELIVERING_AFTER_END`, `DELIVERED_PAST_END`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** No ended ad has material impressions after its end date.
- **Status:** Built

### PIPE-08 · Ended ad delivered at some point

- **What is compared:** An ad whose sheet state is ended has at least one delivery row. Ended without ever delivering means it was never trafficked or never matched.
- **Direction:** Sheet → Snowflake
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS gap ENDED_NEVER_DELIVERED`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every ended ad has a delivery row.
- **Status:** Built

### PIPE-09 · Nothing is delivering that is not on a traffic sheet

- **What is compared:** The reverse direction. Every naming convention with impressions in V_FACTS_AD in the last 30 days (via DIM_ALL) exists on a current traffic sheet. Delivering names with no sheet row are either missing from the sheet or named differently on it (Jigna, 'bidirectional checks'). When the delivering name is almost a name that is on a sheet, the flag names that sheet row, says where the two differ and asks whether they are one ad (Yaniv, 2026-12-07); the fix is a link in the naming app or a corrected sheet cell, never an automatic merge.
- **Direction:** Snowflake → sheet
- **Reads:** `REPORTING_LEVEL02.V_FACTS_AD`, `REPORTING_LEVEL02.DIM_ALL`, `TRACKER.V_TRACKER_TRAFFIC_ADS`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every delivering name is on a sheet.
- **Status:** Built

### PIPE-10 · The Sisense cube rebuilt today

- **What is compared:** The last successful build of the ElastiCube BPD_MARKETING_MONITORING (schedule 15:00 UTC) finished within sisense.cube_max_age_hours (30). Every client dashboard reads this one cube, so a missed build means stale dashboards whatever Snowflake holds.
- **Direction:** Snowflake → Sisense
- **Reads:** `Sisense /api/v2/builds`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Last successful build is under 30 hours old.
- **Status:** Built

### PIPE-11 · Each Snowflake table loaded within its window

- **What is compared:** The latest load date of every table in the table map (TRACKER, DIM_ALL, V_FACTS_AD, DIM_PLACEMENT, V_THIRDBASE_DAILY) is within the window expected for its source.
- **Direction:** Snowflake
- **Reads:** `TRACKER.LOADS`, `information_schema or max(date) per table`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** Every table's latest load is inside its window.
- **Status:** **Not built.** Needs: Agree the expected window per table; about half a day.

### PIPE-12 · Sisense widget values tie out to Snowflake

- **What is compared:** Spend, impressions and clicks shown on each client dashboard equal the same sums from V_FACTS_AD for the same filters. The widget-to-table map (config/table_map.yaml dashboards) says which Snowflake views feed each widget.
- **Direction:** Snowflake → Sisense
- **Reads:** `Sisense widget JAQL`, `REPORTING_LEVEL02.V_FACTS_AD`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** Totals match to the cent and the impression.
- **Status:** **Not built.** Needs: Run the widget JAQL through the Sisense query API and compare; about two days.

## Performance

Weekly, against each campaign's own baseline. Never day by day.

### PERF-01 · Primary KPI holds against the campaign's own baseline

- **What is compared:** Per campaign and channel, weekly. Primary KPI by channel family - CTR for Meta, search, display, social; VTR for CTV, video, YouTube; engagement for rich media. Baseline is the mean of up to the last 8 complete weeks with at least 2,000 impressions; a flag is a move of 2 standard deviations and at least 25 percent from it. Client-visible when it is a drop of 40 percent or more. The current partial week is skipped. Campaigns whose data ended more than 21 days ago are finished, not broken.
- **Direction:** Snowflake
- **Reads:** `SEMANTIC.V_THIRDBASE_DAILY by week`
- **Severity when it fails:** internal
- **Cadence:** weekly
- **Pass when:** The last complete week is within the baseline band.
- **Status:** Built

### PERF-02 · First-month swings are shown, not flagged

- **What is compared:** With four or fewer complete weeks, a week-over-week move of 50 percent or more is reported as settling, severity warning, so volatility is visible before a baseline exists.
- **Direction:** Snowflake
- **Reads:** `SEMANTIC.V_THIRDBASE_DAILY by week`
- **Severity when it fails:** warning
- **Cadence:** weekly
- **Pass when:** No early campaign swung 50 percent week over week.
- **Status:** Built

### PERF-03 · Every KPI break is decomposed before it is reported

- **What is compared:** Volume (impressions vs clicks), cost (CPC, CPM), investment (spend or pacing that week), creative (count live, new, underperforming) and market (Violet) are each stated in one sentence under the flag.
- **Direction:** Snowflake
- **Reads:** `SEMANTIC.V_THIRDBASE_DAILY`, `Violet`
- **Severity when it fails:** internal
- **Cadence:** weekly
- **Pass when:** Every KPI break carries all five parts.
- **Status:** **Not built.** Needs: Volume and cost are a day's work; market needs the Violet prompt agreed.

### PERF-04 · Creative rotation is called out

- **What is compared:** When a creative starts or stops delivering in a week (first_delivery or last_delivery from V_TRACKER_AD_GAPS), the campaign's performance flag says so.
- **Direction:** Snowflake
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS first_delivery`, `last_delivery`
- **Severity when it fails:** warning
- **Cadence:** weekly
- **Pass when:** Rotation weeks are annotated.
- **Status:** **Not built.** Needs: About a day (Sarah, comment 9).

### PERF-05 · Creatives are reviewed against performance

- **What is compared:** Creatives pulled from Egnyte via the sheet links are compared with their performance to spot fatigue and what resonates.
- **Direction:** Snowflake
- **Reads:** `Egnyte links on the traffic sheet`, `SEMANTIC.V_THIRDBASE_DAILY`
- **Severity when it fails:** warning
- **Cadence:** weekly
- **Pass when:** Each live creative has a performance read.
- **Status:** **Not built.** Needs: Egnyte access from the hub; the per-creative join.

### PERF-06 · Awareness campaigns are judged on reach or impressions

- **What is compared:** Where the sheet's Optimization column says awareness or reach, the primary KPI is impressions (reach is not in the data), with CTR secondary.
- **Direction:** Sheet → Snowflake
- **Reads:** `traffic sheet Optimization column`, `SEMANTIC.V_THIRDBASE_DAILY`
- **Severity when it fails:** internal
- **Cadence:** weekly
- **Pass when:** Awareness campaigns use impressions as the primary KPI.
- **Status:** **Not built.** Needs: The loader does not carry the Optimization column yet; Sarah's list of awareness campaigns (comment 7).

## Spend pacing

Delivered spend against the plan, as a percent, every run.

### SPEND-01 · Pacing is reported as a percent of plan

- **What is compared:** Per campaign, delivered spend divided by the flight budget prorated by elapsed flight days (gross or net as the tracker states). Reported every run, not flagged. On track is on track.
- **Direction:** Both ways
- **Reads:** `TRACKER.V_TRACKER_CAMPAIGN_PACING`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** Every current campaign with a budget has a pacing percent.
- **Status:** Built

### SPEND-02 · Off-pace campaigns are flagged

- **What is compared:** Pacing outside the band the team sets (not set yet) is a flag with the percent and the dollars.
- **Direction:** Both ways
- **Reads:** `TRACKER.V_TRACKER_CAMPAIGN_PACING`
- **Severity when it fails:** client-visible
- **Cadence:** daily
- **Pass when:** No campaign outside the band.
- **Status:** **Not built.** Needs: The team sets the off-pace threshold after the first weeks.

## Coverage and connections

Whether the hub could see everything it is supposed to see. A check that could not run is Blocked, never Pass.

### COV-01 · Every sheet in the registry is loaded into Snowflake

- **What is compared:** Each sheet listed for the client in config/sources.yaml is marked loaded, meaning the 12:00 UTC loader lands it in TRACKER. A sheet that is not loaded is invisible to every check above.
- **Direction:** Sheet only
- **Reads:** `config/sources.yaml`, `TRACKER.SOURCES`
- **Severity when it fails:** internal
- **Cadence:** daily
- **Pass when:** No sheet for the client is marked loaded false.
- **Status:** Built

### COV-02 · Snowflake rows are fresh

- **What is compared:** The delivery data the hub read (data_as_of in V_TRACKER_AD_GAPS) is at most 3 days old.
- **Direction:** Snowflake
- **Reads:** `TRACKER.V_TRACKER_AD_GAPS.data_as_of`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** data_as_of is within 3 days of the run.
- **Status:** Built

### COV-03 · Sisense is reachable and the client's dashboards exist

- **What is compared:** The hub can read each dashboard listed for the client in config/sources.yaml through the Sisense API.
- **Direction:** Snowflake → Sisense
- **Reads:** `Sisense /api/v1/dashboards`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** Every listed dashboard answered.
- **Status:** Built

### COV-04 · Violet is reachable

- **What is compared:** The hub reached Violet's Gateway API with the shared key (read from AWS SSM at run time, never stored) and the ThirdBase model is listed, so performance context and client wording can use her answers. Her answers stay context, never the check result.
- **Direction:** Snowflake
- **Reads:** `Violet gateway /v1/models`, `/v1/about`
- **Severity when it fails:** warning
- **Cadence:** daily
- **Pass when:** The gateway answered /v1/about with the hub's key and lists the ThirdBase model this run.
- **Status:** Built
