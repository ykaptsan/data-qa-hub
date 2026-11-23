-- UChicago Medicine Ad Cost and impressions by month from the facts view the Sisense cube is built from.
-- Compared with the 'UCM Investment' measure (sum of FACTS_AD.Ad_Cost) on dashboard 6a68db0de57060681f276f30.
-- Parameters: :start_date (inclusive), :end_date (exclusive). Bounded to one DIM_ALL client.
SELECT d.client, f.data_source, date_trunc('month', try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) AS month,
       sum(f.ad_cost) AS ad_cost, sum(f.ad_impressions) AS impressions, sum(f.ad_clicks) AS clicks, count(*) AS rows_
FROM DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD f
JOIN (SELECT DISTINCT dim_bpd_key, client FROM DB_BPD_P_RAW.REPORTING_LEVEL02.DIM_ALL) d ON d.dim_bpd_key = f.dim_bpd_key
WHERE d.client = 'University Of Chicago Medicine'
  AND try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS') >= %(start_date)s
  AND try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS') <  %(end_date)s
GROUP BY 1, 2, 3 ORDER BY 3, 2
