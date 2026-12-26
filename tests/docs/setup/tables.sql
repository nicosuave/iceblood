-- first snapshot of orders
CREATE TABLE sales.returns (id BIGINT);
CREATE TABLE sales.changes (id BIGINT, placed_at TIMESTAMP, region VARCHAR, total DECIMAL(12, 2), op VARCHAR, seq INT);
INSERT INTO sales.changes VALUES (2, '2026-02-03', 'us', 20, 'U', 1), (2, '2026-02-03', 'us', 25, 'U', 2), (3, NULL, NULL, NULL, 'D', 3), (4, '2026-03-01', 'eu', 5, 'I', 4);
CREATE TABLE staging.orders_february AS SELECT 7::BIGINT AS id, TIMESTAMP '2026-02-10' AS placed_at, 1.00::DECIMAL(12, 2) AS total;
CREATE TABLE sales.archive (id BIGINT, placed_at TIMESTAMP);
CREATE TABLE bank.accounts AS SELECT * FROM (VALUES (1, 100), (2, 50)) t(id, balance);
CREATE TABLE bank.transfers (a INT, b INT, amount INT);
COPY (SELECT 5::BIGINT AS id, TIMESTAMP '2026-03-02' AS placed_at) TO 'incoming/orders.parquet';
CREATE TABLE orders (id BIGINT, region VARCHAR, placed_at TIMESTAMP, day DATE) PARTITIONED BY (region);
INSERT INTO orders VALUES (1, 'EU', '2026-01-01', '2026-01-01');
INSERT INTO orders VALUES (2, 'us', '2026-12-02', '2026-12-02');
ALTER TABLE orders CREATE TAG audit;
ALTER TABLE orders CREATE BRANCH nightly;
CREATE TABLE incoming AS SELECT * FROM orders;
CREATE TABLE sales.new_customers (id BIGINT, email VARCHAR, age INT, first_order DATE, last_order DATE);
CREATE TABLE sales.quotas (region VARCHAR PRIMARY KEY, n INT);
