-- Every ad on a current (non-historical) sheet with a delivery gap.
SELECT client, sheet, tab, row_num, campaign_name, channel, channel_family,
       naming_convention, creative_name, launch_date, end_date,
       buyer_status_raw, data_confirmation_raw, expected_state, status_conflict,
       first_delivery, last_delivery, data_as_of, datasources,
       impressions_in_flight, impressions_last_7d, impressions_after_end,
       gross_in_flight, matched_to_delivery, gap
FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_AD_GAPS
WHERE NOT historical
ORDER BY client, gap, campaign_name
