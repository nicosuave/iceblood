CREATE TABLE sales.orders AS SELECT i AS id, 2026 AS year, 1 + i % 2 AS month, 1.5 AS total FROM range(10) t(i);
COPY sales.orders TO 'orders.parquet';
COPY sales.orders TO 'a.parquet';
COPY sales.orders TO 'big/x.parquet';
COPY sales.orders TO 'data/x.parquet';
COPY sales.orders TO 'bucket/b/c/x.parquet';
COPY sales.orders TO 'bucket/orders' (FORMAT parquet, PARTITION_BY (year));
COPY (SELECT 1 AS id, 'app' AS source) TO 'events/a.parquet';
