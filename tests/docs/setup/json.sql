COPY (SELECT 1 AS id, TIMESTAMP '2026-01-01' AS at, ['a'] AS tags, {'name': 'ada'} AS user, 2026 AS year) TO 'events.json';
COPY (SELECT 1 AS id, {'name': 'ada'} AS user, 2026 AS year) TO 'bucket/events/1/x.ndjson.gz';
COPY (SELECT 1 AS id) TO 'a.log' (FORMAT json);
COPY (SELECT 1 AS id) TO 'b.log' (FORMAT json);
