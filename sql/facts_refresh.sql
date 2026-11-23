-- Refresh evidence per delivery data source: when V_FACTS_AD last loaded and the latest business date it holds.
-- A delivery check is only allowed to flag 'missing' when the source's last_date covers the date in question.
SELECT f.data_source, max(f.load_date) AS last_load,
       max(try_to_date(f.dim_calendar_key, 'MM/DD/YYYY HH24:MI:SS')) AS last_date,
       count(DISTINCT f.load_date) AS load_days_60d,
       sum(CASE WHEN f.load_date = current_date THEN 1 ELSE 0 END) AS rows_loaded_today
FROM DB_BPD_P_RAW.REPORTING_LEVEL02.V_FACTS_AD f
WHERE f.load_date >= dateadd(day, -60, current_date)
GROUP BY 1 ORDER BY 1
