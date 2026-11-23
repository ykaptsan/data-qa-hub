-- Reverse check (Jigna, 2026-11-23): names delivering in Snowflake that are on NO traffic sheet.
-- The sheet-to-Snowflake direction is stages.sql; this is Snowflake-to-sheet.
WITH sheet AS (
  SELECT DISTINCT naming_key k FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_TRAFFIC_ADS WHERE naming_key IS NOT NULL
), fa AS (
  SELECT f.dim_bpd_key,
         min(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) first_d,
         max(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) last_d,
         sum(f.ad_impressions) impressions, sum(f.ad_cost) cost,
         listagg(DISTINCT f.data_source, ',') sources
  FROM DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD f
  WHERE f.load_date >= dateadd(day, -45, current_date)
  GROUP BY 1
), dim AS (
  SELECT DISTINCT dim_bpd_key, client, campaign, namingconvention FROM DB_BPD_P_RAW.REPORTING_LEVEL02.DIM_ALL
)
SELECT d.client, d.campaign, d.namingconvention AS naming_convention, fa.first_d AS first_delivery, fa.last_d AS last_delivery,
       fa.impressions, fa.cost, fa.sources
FROM fa JOIN dim d ON d.dim_bpd_key = fa.dim_bpd_key
LEFT JOIN sheet ON sheet.k = lower(d.namingconvention)
WHERE sheet.k IS NULL AND fa.last_d >= dateadd(day, -30, current_date) AND fa.impressions > 0
ORDER BY d.client, d.campaign, fa.impressions DESC
