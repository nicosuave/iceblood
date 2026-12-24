-- Four independent aggregates over nine ranges of seven days, joined at the end.
WITH weeks AS (SELECT i AS week, DATE '2025-11-08' - 7 * (i + 1)::INTEGER AS low, DATE '2025-11-08' - 7 * i::INTEGER AS high FROM range(9) t(i)),
purchases AS (SELECT week, count(*) AS n, sum(amount) AS total FROM big.d.payments JOIN weeks ON created_at >= low::TIMESTAMPTZ AND created_at < high::TIMESTAMPTZ WHERE kind = 'purchase' GROUP BY week),
failures AS (SELECT week, count(*) AS n FROM big.d.payments JOIN weeks ON created_at >= low::TIMESTAMPTZ AND created_at < high::TIMESTAMPTZ WHERE status = 'failed' GROUP BY week),
payers AS (SELECT week, count(DISTINCT user_ref) AS n FROM big.d.payments JOIN weeks ON created_at >= low::TIMESTAMPTZ AND created_at < high::TIMESTAMPTZ GROUP BY week),
signups AS (SELECT week, count(*) AS n FROM big.d.users JOIN weeks ON created_at >= low::TIMESTAMPTZ AND created_at < high::TIMESTAMPTZ GROUP BY week)
SELECT w.week, w.low, d.n AS purchases, d.total, f.n AS failures, p.n AS payers, s.n AS signups
FROM weeks w LEFT JOIN purchases d USING (week) LEFT JOIN failures f USING (week) LEFT JOIN payers p USING (week) LEFT JOIN signups s USING (week) ORDER BY w.week;
