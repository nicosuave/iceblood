-- Regular expressions over lower(coalesce(..)), JSON extraction and a filter in local time.
SELECT regexp_extract(lower(coalesce(url, '')), 'example\.com/([a-z]+)/', 1) AS section, json_extract_string(properties, '$.variant') AS variant,
       count(*) AS n, sum((properties::JSON ->> '$.amount')::BIGINT) AS amount
FROM big.d.events
WHERE ts >= TIMESTAMPTZ '2025-11-06 00:00:00+00' AND (ts AT TIME ZONE 'America/New_York')::DATE = DATE '2025-11-07' AND event IN ('offer_viewed', 'survey_started', 'reward_completed')
  AND regexp_matches(lower(coalesce(url, '')), '(survey|offers|rewards)/[0-9]+\?ref=(mail|push)')
GROUP BY 1, 2 ORDER BY 1, 2;
