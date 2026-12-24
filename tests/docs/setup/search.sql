CREATE TABLE tickets AS SELECT i AS id, 'disk failure ' || i AS body, 'title' AS title FROM range(100) t(i);
CREATE TABLE docs AS SELECT i AS id, 'title' AS title, 'disk failure ' || i AS body, [i, 1, 2]::FLOAT[3] AS embedding FROM range(500) t(i);
