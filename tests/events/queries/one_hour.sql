-- One hour of one event on a table partitioned by day, whose files are not ordered by time.
SELECT count(*) AS n, count(DISTINCT session_id) AS sessions FROM big.d.events
WHERE ts >= TIMESTAMPTZ '2025-11-08 13:00:00+00' AND ts < TIMESTAMPTZ '2025-11-08 14:00:00+00' AND event = 'page_loaded';
