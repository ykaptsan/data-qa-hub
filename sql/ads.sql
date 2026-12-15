-- All current traffic-sheet ads (for row-level checks). Every column hub2 reads: raw and parsed status columns,
-- naming_key (the lower-cased join key), rotation, optimization, the sheet file id and landing URL, and the load id. Not the free-text notes column: nothing reads it and it is where passwords could appear.
SELECT a.client, a.sheet, a.sheet_kind, a.file_id, a.tab, a.row_num, a.ad_seq, a.campaign_name, a.channel, a.channel_family,
       a.optimization, a.ad_type, a.traffic_direction, a.buyer_status, a.data_confirmation,
       a.buyer_status_raw, a.data_confirmation_raw, a.launch_date, a.end_date, a.expected_state, a.rotation,
       a.creative_name, a.naming_convention, a.naming_key,
       a.landing_url, a.utm_source, a.utm_medium, a.utm_campaign, a.utm_content, a.sf_campaign_id, a.load_id
FROM DB_BPD_P_RAW.TRACKER.V_TRACKER_TRAFFIC_ADS a
WHERE NOT a.historical
