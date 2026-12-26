CREATE TABLE loads AS SELECT DATE '2026-01-01' AS day;
CREATE TABLE visitors AS SELECT 'ada' AS name;
CREATE TABLE visits (id BIGINT, name VARCHAR);
CREATE TABLE orders AS SELECT 1 AS id, 'ada' AS customer, 'eu' AS region, DATE '2026-02-01' AS day, 2000.00 AS total;
CREATE TABLE ticks AS SELECT * FROM (VALUES ('a', TIMESTAMP '2026-01-01', 3), ('a', '2026-01-02', 1), ('a', '2026-01-03', 4)) t(symbol, ts, price);
CREATE TABLE target (id BIGINT, val INT);
CREATE TABLE audit (id BIGINT, before INT, after INT);
CREATE TABLE items (id BIGINT);
CREATE TABLE log (id BIGINT);
