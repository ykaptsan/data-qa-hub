-- Where each expected-live ad stands in the pipeline (name-matched channels only).
-- Two dashboard sources, both checked (Yaniv, 2026-11-11):
--   facts     = REPORTING_LEVEL02.V_FACTS_AD, what the Sisense cube is built from (what the client sees)
--   dashboard = SEMANTIC.V_THIRDBASE_DAILY, what Violet reads
WITH ads AS (
  SELECT DISTINCT client, naming_key, naming_convention, campaign_name, channel_family, tab
  FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_TRAFFIC_ADS
  WHERE NOT historical AND expected_state = 'SHOULD_BE_LIVE'
    AND naming_key IS NOT NULL AND channel_family NOT IN ('SEARCH', 'YOUTUBE')
), dim AS (SELECT DISTINCT lower(namingconvention) k FROM DB_BPD_P_RAW.REPORTING_LEVEL02.DIM_ALL),
pl AS (SELECT DISTINCT lower(naming_convention) k FROM DB_BPD_P_RAW.SEMANTIC.DIM_PLACEMENT),
fa AS (SELECT lower(coalesce(d.namingconvention, f.dim_bpd_key)) k,
              max(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) last_d
       FROM DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD f
       LEFT JOIN (SELECT DISTINCT dim_bpd_key, namingconvention FROM DB_BPD_P_RAW.REPORTING_LEVEL02.DIM_ALL) d
              ON d.dim_bpd_key = f.dim_bpd_key
       WHERE f.load_date >= dateadd(month, -6, current_date) GROUP BY 1),
tb AS (SELECT lower(naming_convention) k, client, max(date) last_d
       FROM DB_BPD_P_RAW.SEMANTIC.V_THIRDBASE_DAILY
       WHERE date >= dateadd(month, -6, current_date) GROUP BY 1, 2)
SELECT a.client, a.campaign_name, a.channel_family, a.tab, a.naming_convention,
       dim.k IS NOT NULL AS in_dim_all,
       fa.k IS NOT NULL AS in_facts,
       fa.last_d AS last_facts,
       pl.k IS NOT NULL AS in_placement,
       tb.k IS NOT NULL AS in_dashboard_view,
       tb.last_d AS last_delivery,
       tb.last_d >= dateadd(day, -%(fresh_days)s, current_date) AS fresh
FROM ads a
LEFT JOIN dim ON dim.k = a.naming_key
LEFT JOIN fa ON fa.k = a.naming_key
LEFT JOIN pl ON pl.k = a.naming_key
LEFT JOIN tb ON tb.k = a.naming_key AND tb.client = a.client
