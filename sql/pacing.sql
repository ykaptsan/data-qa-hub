SELECT client, campaign_name, campaign_code, channel_family, vendors, launch_date, end_date,
       gross_budget, net_budget, compare_basis, budget, delivered, last_delivery,
       flight_elapsed, expected_to_date, pace_pct
FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_CAMPAIGN_PACING
WHERE NOT historical AND budget > 0
