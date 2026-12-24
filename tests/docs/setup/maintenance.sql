-- first snapshot of sales.orders
CREATE TABLE sales.orders (id BIGINT, region VARCHAR, placed_at TIMESTAMP) PARTITIONED BY (month(placed_at));
INSERT INTO sales.orders SELECT i, 'eu', TIMESTAMP '2026-12-01' + to_hours(i) FROM range(100) t(i);
INSERT INTO sales.orders SELECT i, 'us', TIMESTAMP '2026-12-01' + to_hours(i) FROM range(100) t(i);
