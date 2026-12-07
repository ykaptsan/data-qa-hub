-- All current traffic-sheet ads (for row-level checks).
SELECT a.client, a.sheet, a.sheet_kind, a.file_id, a.tab, a.row_num, a.ad_seq, a.campaign_name, a.channel, a.channel_family,
       a.ad_type, a.naming_convention, a.creative_name, a.launch_date, a.end_date,
       a.buyer_status_raw, a.data_confirmation_raw, a.expected_state,
       a.landing_url, a.utm_source, a.utm_medium, a.utm_campaign, a.utm_content, a.notes
FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_TRAFFIC_ADS a
WHERE NOT a.historical
