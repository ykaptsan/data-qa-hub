-- Refresh evidence for the traffic sheets: the latest loader run and each sheet's status and last edit.
SELECT s.load_id, s.client, s.label, s.kind, s.partner, s.sheet_modified_at, s.status, s.error,
       s.plan_lines, s.traffic_ads, s.sem_campaigns, l.started_at, l.finished_at, l.status AS load_status, l.sources_ok, l.sources_failed
FROM DB_BPD_P_RAW.TRACKER.SOURCES s JOIN DB_BPD_P_RAW.TRACKER.LOADS l ON l.load_id = s.load_id
WHERE s.load_id = (SELECT max(load_id) FROM DB_BPD_P_RAW.TRACKER.LOADS) AND NOT s.historical
ORDER BY s.client, s.label
