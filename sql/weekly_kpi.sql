-- Week-over-week KPI per campaign/channel from the view Sisense reads.
SELECT client, campaign, channel, datasource,
       date_trunc('week', date) AS week,
       sum(impressions) impressions, sum(clicks) clicks,
       sum(gross_investment) gross, sum(video_completes) completes, sum(views) views
FROM DB_BPD_P_RAW.SEMANTIC.V_THIRDBASE_DAILY
WHERE date >= dateadd(week, -10, current_date)
GROUP BY 1, 2, 3, 4, 5
