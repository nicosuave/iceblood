CREATE TABLE sales.orders AS SELECT i AS id, 'eu' AS region, '01234' AS zip, 2026 AS year, 1.5 AS total FROM range(10) t(i);
COPY sales.orders TO 'orders.csv';
COPY sales.orders TO 'a.csv';
COPY sales.orders TO 'b.csv';
COPY sales.orders TO 'orders.txt' (DELIMITER '|');
COPY sales.orders TO 'big/x.parquet';
COPY sales.orders TO 'bucket/orders/1/x.csv.gz';
