-- Every naming key on a current traffic sheet, with its DIM_ALL mapping and the V_FACTS_AD delivery behind it.
-- One row per (client, naming_key, DIM_ALL key, data_source). Window: facts loaded in the last :days days (default 120).
-- The hub2 delivery, naming-key and creative checks read this. Run per client to keep results bounded.
WITH sheet AS (
  SELECT DISTINCT client, naming_key FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_TRAFFIC_ADS
  WHERE NOT historical AND naming_key IS NOT NULL AND client = %(client)s
), dim AS (
  SELECT DISTINCT dim_bpd_key, namingconvention, client AS dim_client, campaign AS dim_campaign, creative AS dim_creative, variant AS dim_variant
  FROM DB_BPD_P_RAW.REPORTING_LEVEL02.DIM_ALL
)
SELECT s.client, s.naming_key, d.dim_bpd_key, d.namingconvention, d.dim_client, d.dim_campaign, d.dim_creative, d.dim_variant, f.data_source,
       min(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) AS first_date,
       max(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) AS last_date,
       count(f.dim_bpd_key) AS fact_rows, sum(f.ad_impressions) AS impressions, sum(f.ad_cost) AS cost,
       sum(CASE WHEN try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS') >= dateadd(day, -7, current_date) THEN f.ad_impressions ELSE 0 END) AS impressions_last_7d,
       sum(CASE WHEN coalesce(f.ad_impressions, 0) = 0 THEN 1 ELSE 0 END) AS zero_impression_rows,
       max(f.load_date) AS last_load
FROM sheet s
LEFT JOIN dim d ON lower(d.namingconvention) = s.naming_key
LEFT JOIN DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD f ON f.dim_bpd_key = d.dim_bpd_key AND f.load_date >= dateadd(day, -%(days)s, current_date)
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
ORDER BY 1, 2
