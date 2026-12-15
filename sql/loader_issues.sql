-- Parse issues the sheet loader raised on the latest load.
SELECT s.client, s.label AS sheet, i.tab, i.row_num, i.severity, i.code, i.detail, i.load_id
FROM DB_BPD_P_RAW.TRACKER.ISSUES i
JOIN DB_BPD_P_RAW.TRACKER.SOURCES s ON s.load_id = i.load_id AND s.file_id = i.file_id
WHERE i.load_id = (SELECT max(load_id) FROM DB_BPD_P_RAW.TRACKER.LOADS)
  AND NOT s.historical
