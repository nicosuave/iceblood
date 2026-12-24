CREATE TABLE sales.orders (id BIGINT);
CREATE TEMP TABLE e AS SELECT TIMESTAMP '2026-05-01' + to_minutes(i * 9) AS ts, i % 100 AS user_id, 'purchase' AS kind, 'de' AS country, 1.5::DECIMAL(9, 2) AS amount FROM range(9000) t(i);
CREATE TABLE staging AS SELECT * FROM e;
CREATE TABLE demo.users AS SELECT id, 'user ' || id AS name, id = 7 AS vip FROM range(100) t(id);
