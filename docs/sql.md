# SQL reference

iceblood implements a DuckDB-compatible SQL dialect. This page summarizes supported statements, data types, semi-structured and spatial types, differences from DuckDB, and unsupported features. See the [function list](functions-list.md) for all built-in functions and [Functions](functions.md) for behavioral differences.

Multiple semicolon-separated statements can be passed in a single CLI invocation or `--file` script.

## Queries

- `SELECT` with `WHERE`, `GROUP BY` (including `GROUP BY ALL`, `ROLLUP`, `CUBE`, and `GROUPING SETS`), `HAVING`, window functions with frames, `QUALIFY`, `ORDER BY` (including `ORDER BY ALL`, `NULLS FIRST`/`LAST`), `LIMIT`, `OFFSET`, and `FROM`-first syntax (`FROM t SELECT a`)
- `INNER`, `LEFT`, `RIGHT`, `FULL`, `CROSS`, `SEMI`, `ANTI`, and `NATURAL` joins with `ON` or `USING`; `ASOF` joins of every kind, and `POSITIONAL` joins
- Scalar, `EXISTS`, `IN`, and lateral/correlated subqueries; CTEs (`WITH`, including `WITH RECURSIVE`)
- `FROM t, LATERAL (SELECT ... WHERE x = t.x ORDER BY y LIMIT 3)`: subqueries in `FROM` can read the tables before them, with or without `LATERAL`
- Set operations: `UNION [ALL] [BY NAME]`, `INTERSECT [ALL]`, `EXCEPT [ALL]`, `VALUES`, and `TABLE t` for `SELECT * FROM t`
- `SELECT DISTINCT ON (a, b) ...`: the first row in the `ORDER BY` for each `a` and `b`
- `PIVOT t ON month USING sum(sales) GROUP BY region` and `UNPIVOT t ON jan, feb INTO NAME month VALUE sales`, both also after a table in `FROM` (`FROM t PIVOT (sum(sales) FOR month IN ('jan', 'feb'))`). Without a list of values, `PIVOT` first reads them from the table
- Samples: `FROM t TABLESAMPLE 10%` for one table, `USING SAMPLE 1000 ROWS` at the end of a `SELECT` for all of `FROM`. Percentages draw each row on its own (`BERNOULLI`); `RESERVOIR` and numbers of rows are exact. `REPEATABLE (42)` sets the seed
- `LIMIT 10%`, `LIMIT (SELECT ...)`, and `OFFSET (SELECT ...)`
- Projection modifiers: `SELECT * EXCLUDE (...)`, `REPLACE (...)`, `RENAME (...)`, `* LIKE 'x%'`
- `COLUMNS(...)` for one expression over many columns: `max(COLUMNS(*))`, `COLUMNS('^pay_(.*)') AS '\1'`, `COLUMNS(['a', 'b']) > 1` in `WHERE`, `COLUMNS(lambda c: c LIKE 'a%')`, and `coalesce(*COLUMNS(...))` for all of them as arguments
- Names of the select list in the rest of it and in `WHERE`: `SELECT a + b AS c, c * 2 WHERE c > 1`. A column goes before a name
- Window frames by `ROWS`, `RANGE`, and `GROUPS`, with `EXCLUDE CURRENT ROW`, `GROUP`, or `TIES`; `lag(x IGNORE NULLS)`; `DISTINCT` aggregates; and functions with an order of their own, which looks at the frame only: `rank(ORDER BY x) OVER (ORDER BY day ROWS 6 PRECEDING)`
- Named windows: `WINDOW w AS (PARTITION BY a)`, then `OVER w` and `OVER (w ORDER BY b)`
- `x > ANY (SELECT ...)` and `ALL`, `x IN list`, `x IS TRUE`, `GLOB`, `ARRAY(SELECT ...)`, functions as methods (`name.upper().length()`), `INTEGER '5'`, `1_000_000`, aliases in front (`total: sum(x)`), and a comma after the last item of a list
- Positional (`?`, `$1`) bound parameters via the [HTTP server and ADBC driver](server.md)

## Statements

| Category | Statements |
|---|---|
| Session & catalogs | `ATTACH`, `DETACH`, `USE`, `CREATE [OR REPLACE] SECRET`, `DROP SECRET` |
| DDL | `CREATE [OR REPLACE] TABLE [AS]`, `ALTER TABLE`, `DROP TABLE`, `TRUNCATE`, `CREATE [OR REPLACE] VIEW`, `ALTER VIEW`, `DROP VIEW`, `CREATE SCHEMA`, `DROP SCHEMA` |
| DML | `INSERT`, `UPDATE`, `DELETE`, `MERGE` (all supporting `WITH` CTEs and `RETURNING`) |
| [Transactions](tables.md#transactions) | `BEGIN [TRANSACTION] [READ ONLY]`, `COMMIT`, `ROLLBACK` |
| Introspection | `SHOW DATABASES`, `SHOW SCHEMAS`, `SHOW TABLES`, `SHOW ALL TABLES`, `DESCRIBE`, `SUMMARIZE`, `EXPLAIN [ANALYZE]` (queries only) |
| Import / export | `COPY ... TO`, `COPY ... FROM` |
| [Time travel & CDC](tables.md#time-travel-and-branching) | `VERSION AS OF`, `TIMESTAMP AS OF`, `AT (...)`, `table_changes(...)`, metadata tables (`t.files`, `t.snapshots`, etc.) |
| Maintenance | `CALL system.<procedure>(...)` |
| Search indexes | `CREATE INDEX`, `REINDEX`, `DROP INDEX`, `SHOW INDEXES FROM <table>` |

See [Tables and maintenance](tables.md), [Parquet files](parquet.md), [CSV files](csv.md), [JSON files](json.md), [Storage and catalogs](storage.md), and [Full-text and vector search](search.md) for statement details.

## Data types

| Category | Supported types |
|---|---|
| Primitives | `BOOLEAN`, `INTEGER`, `BIGINT`, `FLOAT`, `DOUBLE`, `DECIMAL(p, s)` (up to precision 38), `VARCHAR`, `BLOB`, `UUID` |
| Temporal | `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMPTZ`, `TIMESTAMP_NS` |
| Nested | Lists (`INT[]`), fixed-length vector lists (`FLOAT[3]`), structs (`STRUCT(a INT)`), maps (`MAP(VARCHAR, INT)`) |
| Semi-structured & spatial | `VARIANT`, `GEOMETRY`, `GEOGRAPHY` |

Notes:
- `TINYINT` and `SMALLINT` are mapped to `INTEGER` in table schemas.
- `JSON` columns are stored as `VARCHAR`.
- `HUGEINT`, unsigned integer types, and `INTERVAL` cannot be used as table column types.
- `TIMESTAMPTZ` values are always displayed in UTC; the session time zone is fixed to UTC.

## Nested types and lambdas

```sql
SELECT [1, 2, 3][2:], {'a': 1}.a, MAP {'k': 1}['k'];
SELECT [x * 2 FOR x IN [1, 2, 3] IF x > 1], list_transform([1, 2], lambda x: x + 1);
SELECT unnest([1, 2]), '[1, 2]'::INT[], '{a: 1}'::STRUCT(a INT);
```

Lists, structs, and maps can be compared, sorted, grouped, joined on, and unnested. Subqueries inside lambda expressions are not supported.

## Row pattern matching

`MATCH_RECOGNIZE` (SQL:2016) matches a regular expression over ordered rows. This query finds V-shaped price movements:

```sql
SELECT * FROM ticks MATCH_RECOGNIZE (
  PARTITION BY symbol ORDER BY ts
  MEASURES first(ts) AS start_ts, last(down.price) AS low, last(up.price) AS high, count(*) AS n
  ONE ROW PER MATCH
  AFTER MATCH SKIP PAST LAST ROW
  PATTERN (top down+ up+)
  DEFINE down AS price < PREV(price), up AS price > PREV(price)
);
```

| Clause | Supported syntax |
|---|---|
| `PATTERN` | Concatenation, `a \| b`, grouping, `*`, `+`, `?`, `{n}`, `{n,}`, `{,m}`, `{n,m}`, reluctant quantifiers (`*?`), anchors (`^`, `$`), `PERMUTE(a, b)`, exclusion (`{- a -}`) |
| `DEFINE`, `MEASURES` | `a.x`, `PREV`, `NEXT`, `FIRST`, `LAST`, `CLASSIFIER()`, `MATCH_NUMBER()`, `RUNNING`, aggregates |
| `MEASURES` only | `FINAL` and aggregates such as `median` and `list` |
| Output | `ONE ROW PER MATCH` (default), `ALL ROWS PER MATCH` with `SHOW EMPTY MATCHES` (default), `OMIT EMPTY MATCHES`, or `WITH UNMATCHED ROWS` |
| `AFTER MATCH SKIP` | `PAST LAST ROW` (default), `TO NEXT ROW`, `TO FIRST a`, `TO LAST a` |
| `SUBSET` | `u = (a, b)` |

Notes:
- Variables without a `DEFINE` condition match any row.
- `MEASURES` expressions require `AS`.
- Patterns are limited to 64 variables, and `PERMUTE` to 7 elements.
- Subqueries in `DEFINE` are not supported.

### Row patterns in window functions

A window with a `PATTERN` limits its frame to the match that begins at the current row:

```sql
SELECT ts, price, count(*) OVER w AS n, last_value(price) OVER w AS last_price, low OVER w
FROM ticks
WINDOW w AS (
  PARTITION BY symbol ORDER BY ts
  MEASURES last(down.price) AS low
  ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING
  AFTER MATCH SKIP PAST LAST ROW
  PATTERN (top down+ up+)
  DEFINE down AS price < PREV(price), up AS price > PREV(price)
);
```

| Topic | Behavior |
|---|---|
| Frame | `ROWS BETWEEN CURRENT ROW AND` `UNBOUNDED FOLLOWING`, `n FOLLOWING` or `CURRENT ROW`. A match has to fit in the frame |
| Rows without a match | Empty frame: `count` is 0, other aggregates, `first_value`, `last_value`, `nth_value` and measures are `NULL`. The same goes for rows skipped by an earlier match |
| Measures | `name OVER w` |
| Ranking functions, `lag`, `lead` | Ignore the frame and the pattern |
| `PREV`, `NEXT` | Reach any row of the partition, as in PostgreSQL's proposed patch. In Trino they stop at the frame |
| Unsupported | `SEEK`, `MATCH_NUMBER()`, `^`, `$`, `{- a -}`, and aggregates such as `median` and `list` |

See the [`MATCH_RECOGNIZE` research](research/match-recognize.md) for the algorithm and benchmarks.

## Differences from DuckDB

- **Empty iterations in row patterns**: A quantifier stops after an iteration that matches no rows, so `(a? | b)*` stops at the first `b`. DuckDB 2.1 continues with `b`.
- **Integer arithmetic**: Computed integers are `BIGINT` and automatically widen to 128-bit arithmetic instead of overflowing at 64 bits (for example, `9223372036854775807 + 1` evaluates to `9223372036854775808`).
- **Intervals**: `INTERVAL` values work in queries and expressions, but cannot be stored as table or Parquet column types.
- **Samples**: `SYSTEM` draws single rows like `BERNOULLI`, where DuckDB draws blocks of 2,048 rows. A seed gives the same rows again only with `--workers 1`.
- **`lag` and `lead` with `IGNORE NULLS` and an `ORDER BY` of their own**: both the current row's position and the offset count only rows with a value. DuckDB counts the position among all rows.
- **DML duplicate-match semantics**: `UPDATE ... FROM` and `DELETE ... USING` modify each target row at most once; `MERGE` raises an error if multiple source rows match the same target row.
- **`COMMIT` after an error**: Fails and rolls the transaction back. DuckDB rolls back without an error.

See [Functions](functions.md#intentional-differences-from-duckdb) for function-level differences.

## Unsupported SQL features

The most used first. `tests/syntax` tries each form in DuckDB's documentation.

- `SET` and variables, `CREATE MACRO`, temporary tables, `PREPARE`
- `AT TIME ZONE`, `COLLATE`
- `SAVEPOINT`, and transactions over HTTP or ADBC
- CSV file reader (`read_csv`)
- `query(...)`, `rowid`, `CREATE TYPE`, `CREATE SEQUENCE`
- Subqueries inside lambdas and map-producing aggregate functions

## `VARIANT`

The `VARIANT` type stores arbitrary semi-structured values using the Parquet/Iceberg Variant binary encoding.

### Constructing and querying variants

- **Create**: cast any value (`{'a': 1}::VARIANT`) or parse JSON (`'{"a": 1}'::JSON::VARIANT`, `parse_json(...)`).
- **Extract**: access object fields (`v.a.b`, `v['a']` — case-sensitive) and 1-based array elements (`v[1]`). Missing fields or out-of-bounds indices evaluate to `NULL`.
- **Cast back**: cast extracted values to concrete SQL types (`v.a::BIGINT`, `v.l::VARCHAR[]`), or serialize to JSON (`v::JSON`, `to_json(v)`).
- **Functions**: `variant_extract`, `variant_extract_string`, `variant_exists`, `variant_contains`, `variant_keys`, `variant_array_length`, `variant_type`, `variant_typeof`.

### Comparison, ordering, and coercion

- Variants of different underlying types are never equal.
- Ordering groups values by type in this order: booleans, integers and decimals, doubles, strings, binary, UUIDs, timestamps, times, arrays, objects.
- `GROUP BY` and `DISTINCT` normalize equal values to their canonical shortest representation (for example, `1.50` becomes `1.5`).
- In binary arithmetic with a typed number, a variant is coerced to that number's type; `sum()` coerces variants to integers (matching DuckDB). Use explicit casts when specific types are required.

### Storage, shredding, and Arrow

- **Reading**: Supported in Parquet, ORC, and Avro, including inside structs, lists, and maps. Shredded variant columns are reconstructed across heterogeneous file schemas. Field-only projections (`v.a`, `v.b.c::DATE`, `v.l[1].x`) read only the relevant shredded sub-columns, and predicates on shredded fields prune files and row groups using column min/max bounds.
- **Writing & Spark interop**: Variant shredding is controlled by the table property `write.parquet.shred-variants = 'true'` (off by default in Iceberg). When creating a table with a `VARIANT` column, `CREATE TABLE` automatically sets `write.parquet.shred-variants = 'true'` (unless overridden) for fast field projections, and sets `read.parquet.vectorization.enabled = 'false'` so Spark (Iceberg 1.12's vectorized reader currently fails on files containing shredded variants) can still read the table. If Spark is the primary reader, set `write.parquet.shred-variants = 'false'` instead.
- **Shredding layout**: When enabled, top-level `VARIANT` columns are shredded per insert: any object field present in at least 10% of rows is promoted to a typed sub-column using its dominant type (up to 300 shredded columns), with min/max bounds written to Parquet and (when all values match the shredded type) Iceberg manifests. Mixed integer widths in a shredded field are widened to the largest integer type present. Variants nested inside lists or structs are written unshredded.
- **Arrow**: Exposed as the `arrow.parquet.variant` extension type (a struct of `metadata` and `value` binary fields).

## `GEOMETRY` and `GEOGRAPHY`

`GEOMETRY` and `GEOGRAPHY` columns store Well-Known Binary (WKB) geometries.

- **Formatting & casts**: Printed as Well-Known Text (`POINT (1 2)`), castable to and from WKT (`VARCHAR`) and WKB (`BLOB`), and comparable/sortable/groupable/joinable by WKB bytes (matching DuckDB).
- **DDL**: `GEOMETRY`, `GEOMETRY('EPSG:3857')`, `GEOGRAPHY`, and `GEOGRAPHY('OGC:CRS84', 'karney')` (specifying the CRS and edge interpolation algorithm). When omitted, the default CRS is Iceberg's default (longitude/latitude, `OGC:CRS84`).
- **Functions & operators**: `st_astext`, `st_aswkb`, `st_asgeojson`, `st_geomfromtext`, `st_geomfromwkb`, `st_geomfromgeojson`, `st_point`, `st_x`–`st_m`, `st_xmin`–`st_mmax`, `st_geometrytype`, `st_crs`, `st_setcrs`, `vertex_extract`, and bounding-box intersection `&&` (`st_intersects_extent`).
- **Pruning**: Parquet footers and Iceberg manifests record bounding boxes for `GEOMETRY` columns (and for point-only `GEOGRAPHY` columns, since spherical edges can extend outside endpoint bounding boxes). Filtering with `&&` against a constant prunes files and row groups.
- **Arrow**: Exposed as GeoArrow `geoarrow.wkb` with CRS metadata.
- **Limitation**: Geometric computations (such as distance, area, buffer, or exact topological predicates) are not implemented.
