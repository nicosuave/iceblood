-- Three scans filtered by regular expressions under UNION ALL into one count(DISTINCT).
SELECT count(DISTINCT user_id) AS n FROM (
  SELECT user_id FROM big.d.events WHERE ts >= TIMESTAMPTZ '2025-11-07 00:00:00+00' AND regexp_matches(event, '^product_(clicked|completed)$')
  UNION ALL SELECT user_id FROM big.d.events WHERE ts >= TIMESTAMPTZ '2025-11-07 00:00:00+00' AND regexp_matches(event, '^cart_(started|completed)$')
  UNION ALL SELECT user_id FROM big.d.events WHERE ts >= TIMESTAMPTZ '2025-11-07 00:00:00+00' AND regexp_matches(event, 'shared$'));
