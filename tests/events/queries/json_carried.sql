-- A wide JSON column carried through a CTE, UNION and LEFT JOIN, and read at the end.
WITH recent AS (SELECT id, email, created_at, profile FROM big.d.users WHERE created_at >= TIMESTAMPTZ '2025-10-15 00:00:00+00'),
picked AS (SELECT * FROM recent WHERE id % 7 = 0 UNION SELECT * FROM recent WHERE id % 11 = 0),
paid AS (SELECT user_ref::BIGINT AS id, sum(amount) AS total FROM big.d.payments WHERE created_at >= TIMESTAMPTZ '2025-11-01 00:00:00+00' GROUP BY 1)
SELECT profile::JSON ->> '$.plan' AS plan, count(*) AS n, count(p.total) AS payers, sum(p.total) AS total, max(length(k.profile)) AS longest
FROM picked k LEFT JOIN paid p USING (id) GROUP BY 1 ORDER BY 1;
