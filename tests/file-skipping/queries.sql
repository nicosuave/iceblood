SELECT max(ts) FROM r
SELECT min(x), max(x) FROM r
SELECT max(x) FROM r WHERE g = 3
SELECT arg_max(y, x) FROM r
SELECT d, max(x) FROM r GROUP BY d
SELECT count(*) FROM r WHERE x IS NOT NULL
SELECT count(*) FROM r WHERE n IS NOT NULL
SELECT sum(y) FROM r WHERE x IS NOT NULL
SELECT count(*) FROM r WHERE x IS NULL
SELECT sum(y) FROM r WHERE x IS NULL OR d = 3
SELECT sum(y) FROM r WHERE n IS NULL AND d > 5
SELECT sum(y) FROM r WHERE flag
SELECT sum(y) FROM r WHERE coalesce(x,0) < 10
SELECT sum(y) FROM r WHERE coalesce(d,0) = 3
SELECT sum(y) FROM r WHERE greatest(x, 5) < 10
SELECT sum(y) FROM r WHERE x < z
SELECT sum(y) FROM r WHERE x < g
SELECT sum(y) FROM r WHERE ts::DATE IN ('2026-01-05','2026-01-20')
SELECT sum(y) FROM r WHERE date_trunc('day', ts) IN (TIMESTAMP '2026-01-05', TIMESTAMP '2026-01-20')
SELECT sum(y) FROM r WHERE (ts, x) > (TIMESTAMP '2026-01-20', 5)
SELECT sum(y) FROM r WHERE strftime(ts, '%Y-%m-%d') = '2026-01-05'
SELECT sum(y) FROM r WHERE d % 2 = 3
SELECT sum(y) FROM r WHERE CASE WHEN d = 3 THEN true ELSE false END
SELECT sum(y) FROM r WHERE abs(d) = 3
SELECT sum(y) FROM r WHERE d::VARCHAR = '3'
SELECT sum(y) FROM r WHERE x BETWEEN 5 AND 1000 OR x BETWEEN 5*1099511627776 AND 5*1099511627776+9
SELECT d, x, y FROM r ORDER BY abs(x), x LIMIT 10
SELECT count(DISTINCT d) FROM r
SELECT DISTINCT d FROM r
SELECT * FROM r ORDER BY x DESC LIMIT 10 OFFSET 100
SELECT count(*) FROM r WHERE d = 3
SELECT count(y) FROM r
SELECT count(*), min(x) FROM r WHERE d >= 18
SELECT x, count(*) FROM r GROUP BY x ORDER BY x LIMIT 10
SELECT x, count(*) FROM r GROUP BY x ORDER BY x DESC LIMIT 10
SELECT DISTINCT x FROM r ORDER BY x LIMIT 10
SELECT d, count(*), sum(y) FROM r GROUP BY d ORDER BY d DESC LIMIT 2
SELECT x, sum(y) FROM r GROUP BY x HAVING x > 21000000000000 ORDER BY x LIMIT 3
SELECT * FROM r WHERE x = (SELECT max(x) FROM r)
SELECT * FROM r WHERE ts >= (SELECT max(ts) - INTERVAL 1 DAY FROM r) AND g = 3
SELECT count(*) FROM r a WHERE EXISTS (SELECT 1 FROM small WHERE g = a.g AND a.d = 3)
SELECT sum(y) FROM r JOIN small ON r.g = small.g AND r.d = 3
SELECT sum(y) FROM (SELECT *, row_number() OVER (PARTITION BY d ORDER BY x DESC) rn FROM r) WHERE rn = 1
SELECT sum(y) FROM r WHERE d = 3 OR (d = 4 AND g = 5)
SELECT sum(y) FROM r WHERE NOT (d <> 3)
SELECT sum(y) FROM r WHERE n = 5
SELECT sum(y) FROM r WHERE s LIKE '%zzz%'
SELECT sum(y) FROM r WHERE upper(s) = 'ABC'
SELECT sum(y) FROM r WHERE length(s) > 40
SELECT sum(y) FROM r WHERE s IS NOT NULL AND d = 2
SELECT sum(y) FROM r WHERE x + 5 < 100
SELECT sum(y) FROM r WHERE x / 2 < 100
SELECT sum(y) FROM r WHERE x::DOUBLE < 100
SELECT sum(y) FROM r WHERE x::VARCHAR = '5'
SELECT sum(y) FROM r WHERE x < 1e6
SELECT sum(y) FROM r WHERE ts + INTERVAL 1 DAY < TIMESTAMP '2026-01-03'
SELECT sum(y) FROM r WHERE year(ts) = 2026 AND month(ts) = 1 AND day(ts) = 5
SELECT sum(y) FROM r WHERE epoch(ts) < 1767312000
SELECT sum(y) FROM r WHERE d IN (SELECT g FROM small WHERE g IN (3, 7))
SELECT sum(y) FROM r WHERE d NOT IN (SELECT g FROM small WHERE g > 2)
SELECT max(x) FROM r WHERE d < 5
SELECT max(d) FROM r
SELECT sum(y) FROM r WHERE d = (SELECT max(d) FROM r)
SELECT max(x) - min(x), count(*) FROM r
SELECT sum(y) FROM r WHERE COALESCE(d = 3, false)
SELECT sum(y) FROM r WHERE CASE WHEN d > 3 THEN d ELSE 0 END = 7
SELECT sum(y) FROM r WHERE d IS NOT DISTINCT FROM 3
SELECT sum(y) FROM r WHERE if(d = 3, true, false)
SELECT sum(y) FROM r WHERE abs(x) < 1000
SELECT sum(y) FROM r WHERE round(x / 1099511627776.0) = 3
SELECT sum(y) FROM r WHERE least(x, y) < 10 AND d = 1
SELECT sum(a.y) FROM r a JOIN r b ON a.x = b.x WHERE b.g = 3 AND b.d = 7
SELECT sum(a.y) FROM r a LEFT JOIN r b ON a.x = b.x AND b.g = 3 WHERE a.d = 7
