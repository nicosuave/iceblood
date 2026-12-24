-- Bounds from a one-row CTE of constants, read by two scans: date minus integer, casts through text, timestamptz minus interval.
WITH bounds AS (SELECT DATE '2025-11-08' AS last, 3 AS days, 'product_clicked' AS name)
SELECT (SELECT count(*) FROM big.d.events e, bounds b WHERE e.ts >= (b.last - b.days)::VARCHAR::TIMESTAMPTZ AND e.ts < b.last::VARCHAR::TIMESTAMPTZ AND e.event = b.name) AS clicks,
       (SELECT count(*) FROM big.d.users u, bounds b WHERE u.created_at >= b.last::VARCHAR::TIMESTAMPTZ - INTERVAL 45 DAY AND u.created_at < b.last::VARCHAR::TIMESTAMPTZ) AS signups;
