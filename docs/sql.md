# SQL reference

iceblood implements a DuckDB-compatible SQL dialect. This page summarizes supported statements, data types, semi-structured and spatial types, differences from DuckDB, and unsupported features. See the [function list](functions-list.md) for all built-in functions and [Functions](functions.md) for behavioral differences.

Multiple semicolon-separated statements can be passed in a single CLI invocation or `--file` script.

## Queries

- `SELECT` with `WHERE`, `GROUP BY` (including `GROUP BY ALL`, `ROLLUP`, `CUBE`, and `GROUPING SETS`), `HAVING`, window functions with frames, `QUALIFY`, `ORDER BY` (including `ORDER BY ALL`, `NULLS FIRST`/`LAST`), `LIMIT`, `OFFSET`, and `FROM`-first syntax (`FROM t SELECT a`)
- `INNER`, `LEFT`, `RIGHT`, `FULL`, `CROSS`, `SEMI`, `ANTI`, and `NATURAL` joins with `ON` or `USING`; `ASOF` joins of every kind, and `POSITIONAL` joins
- Scalar, `EXISTS`, `IN`, and lateral/correlated subqueries; CTEs (`WITH`, including `WITH RECURSIVE`)
- `WITH RECURSIVE t(n, d) USING KEY (n, min(d)) AS (...)`: keeps one row per key across iterations instead of all rows. Columns outside the key are aggregated, by default with `last`. In the recursive term `t` holds the rows changed by the last iteration and `recurring.t` the whole keyed table
- `FROM t, LATERAL (SELECT ... WHERE x = t.x ORDER BY y LIMIT 3)`: subqueries in `FROM` can read the tables before them, with or without `LATERAL`
- Set operations: `UNION [ALL] [BY NAME]`, `INTERSECT [ALL]`, `EXCEPT [ALL]`, `VALUES`, and `TABLE t` for `SELECT * FROM t`
- `SELECT DISTINCT ON (a, b) ...`: the first row in the `ORDER BY` for each `a` and `b`
- `PIVOT t ON month USING sum(sales) GROUP BY region` and `UNPIVOT t ON jan, feb INTO NAME month VALUE sales`, both also after a table in `FROM` (`FROM t PIVOT (sum(sales) FOR month IN ('jan', 'feb'))`). Without a list of values, `PIVOT` first reads them from the table
- Samples: `FROM t TABLESAMPLE 10%` for one table, `USING SAMPLE 1000 ROWS` at the end of a `SELECT` for all of `FROM`. Percentages draw each row on its own (`BERNOULLI`); `RESERVOIR` and numbers of rows are exact. `REPEATABLE (42)` sets the seed
- `LIMIT 10%`, `LIMIT (SELECT ...)`, and `OFFSET (SELECT ...)`
- Projection modifiers: `SELECT * EXCLUDE (...)`, `REPLACE (...)`, `RENAME (...)`, `* LIKE 'x%'`
- `COLUMNS(...)` for one expression over many columns: `max(COLUMNS(*))`, `COLUMNS('^pay_(.*)') AS '\1'`, `COLUMNS(['a', 'b']) > 1` in `WHERE`, `COLUMNS(lambda c: c LIKE 'a%')`, and `coalesce(*COLUMNS(...))` for all of them as arguments
- Names of the select list in the rest of it and in `WHERE`: `SELECT a + b AS c, c * 2 WHERE c > 1`. Column references take precedence over aliases
- Window frames by `ROWS`, `RANGE`, and `GROUPS`, with `EXCLUDE CURRENT ROW`, `GROUP`, or `TIES`; `lag(x IGNORE NULLS)`; `DISTINCT` aggregates; and functions with an order of their own, which looks at the frame only: `rank(ORDER BY x) OVER (ORDER BY day ROWS 6 PRECEDING)`
- Named windows: `WINDOW w AS (PARTITION BY a)`, then `OVER w` and `OVER (w ORDER BY b)`
- `x > ANY (SELECT ...)` and `ALL`, `x IN list`, `x IS TRUE`, `GLOB`, `ARRAY(SELECT ...)`, functions as methods (`name.upper().length()`), `INTEGER '5'`, `1_000_000`, aliases in front (`total: sum(x)`), and a comma after the last item of a list
- `rowid` pseudo-column (`BIGINT`, 0-based), for example for deduplication: `DELETE FROM t WHERE rowid NOT IN (SELECT min(rowid) FROM t GROUP BY a, b)`. Range predicates on `rowid` prune data files and row groups
- `TIMESTAMP '2026-09-21 00:00:00 America/Los_Angeles'`: `TIMESTAMP` and `DATE` ignore a trailing zone name or offset; `TIMESTAMPTZ` applies it
- `ts AT TIME ZONE 'Europe/Berlin'`: converts a local `TIMESTAMP` in that zone to `TIMESTAMPTZ`, and a `TIMESTAMPTZ` to local `TIMESTAMP`. Zones are IANA names or offsets such as `GMT+3`, and can come from a column
- `s COLLATE NOCASE`, `NOACCENT`, or both as `NOCASE.NOACCENT`: comparison, `LIKE`, `IN`, joins, `GROUP BY`, `DISTINCT`, and `ORDER BY` without regard to case or accents. The collation passes through expressions, subqueries, and views. Each group returns one of its input values
- `FROM (DESCRIBE t)`, `FROM (SUMMARIZE t)`, and `FROM (SHOW TABLES)`: the results of these statements as tables
- `FROM query('SELECT ...')` and `FROM query_table('t')`, or `query_table(['t', 'u'])` for several tables: queries and table names from constant text, such as variables
- Column references by position in `FROM`: `SELECT #2, #1 FROM t`; in `ORDER BY`, `#1` is the first output column
- `LIKE` and `ILIKE` with a pattern from a column or expression; list operators `@>`, `<@` (containment), and `&&` (overlap); PostgreSQL escape strings (`E'a\n'`)
- Backtick-quoted identifiers, `FROM VALUES (1), (2) AS t(x)` without parentheses, `CURRENT_USER`, `CURRENT_SCHEMA`, and `CURRENT_CATALOG` without parentheses, `INTERVAL DAY TO SECOND` as a cast target, and `m.key` for `m['key']` on a `MAP`
- `x OPERATOR(+) y`, also with a schema (`OPERATOR(pg_catalog.~)`), which binds looser than arithmetic regardless of the operator, and functions qualified by `main`, `pg_catalog`, or `system.main`
- PostgreSQL catalog functions: `format_type`, `pg_get_expr`, `pg_size_pretty`, `current_schemas`, `pg_*_is_visible`, `has_*_privilege`, `obj_description`, and `inet_*_addr`. As in DuckDB, privileges and visibility are always `true`, and descriptions and addresses `NULL`
- Implicit casts: numbers, `VARCHAR`, and `JSON` in boolean context; `VARCHAR` to the type of the other operand in `=`, `<>`, `IN`, `IS DISTINCT FROM`, and equi-joins (`ON a.code = b.id`)
- Positional (`?`, `$1`) bound parameters via the [HTTP server and ADBC driver](server.md)

## Statements

| Category | Statements |
|---|---|
| Session & catalogs | `ATTACH`, `DETACH`, `USE`, `CREATE [OR REPLACE] SECRET`, `DROP SECRET` |
| [Session state](#session-state) | `SET`, `RESET`, `SET VARIABLE`, `CREATE [OR REPLACE] MACRO`, `DROP MACRO`, `CREATE [OR REPLACE] TYPE`, `DROP TYPE`, `CREATE [OR REPLACE] SEQUENCE`, `DROP SEQUENCE`, `PREPARE`, `EXECUTE`, `DEALLOCATE`, `CREATE [OR REPLACE] TEMP TABLE`, `CREATE [OR REPLACE] TEMP VIEW` |
| DDL | `CREATE [OR REPLACE] TABLE [AS]`, `ALTER TABLE`, `DROP TABLE`, `TRUNCATE`, `CREATE [OR REPLACE] VIEW`, `ALTER VIEW`, `DROP VIEW`, `CREATE SCHEMA`, `DROP SCHEMA` |
| DML | `INSERT`, `UPDATE`, `DELETE`, `MERGE` (all supporting `WITH` CTEs and `RETURNING`) |
| [Transactions](tables.md#transactions) | `BEGIN [TRANSACTION] [READ ONLY]`, `COMMIT`, `ROLLBACK` |
| Introspection | `SHOW DATABASES`, `SHOW SCHEMAS`, `SHOW TABLES`, `SHOW ALL TABLES`, `DESCRIBE`, `SUMMARIZE`, `EXPLAIN [ANALYZE]` (queries only), `PRAGMA table_info('t')`, `PRAGMA show_tables`, `PRAGMA database_list`, `PRAGMA version` |
| Catalog views | `information_schema.tables`, `.columns`, and `.schemata`; `duckdb_tables()`, `duckdb_columns()`, `duckdb_views()`, `duckdb_schemas()`, `duckdb_databases()`, `duckdb_constraints()`, `duckdb_settings()`, `duckdb_variables()`, `duckdb_sequences()`, `duckdb_types()`, `duckdb_keywords()`, `duckdb_functions()`, and `duckdb_extensions()`; `current_schema()`, `current_database()` |
| Import / export | `COPY ... TO`, `COPY ... FROM` |
| [Time travel & CDC](tables.md#time-travel-and-branching) | `VERSION AS OF`, `TIMESTAMP AS OF`, `AT (...)`, `table_changes(...)`, metadata tables (`t.files`, `t.snapshots`, etc.) |
| Maintenance | `CALL system.<procedure>(...)` |
| Search indexes | `CREATE INDEX`, `REINDEX`, `DROP INDEX`, `SHOW INDEXES FROM <table>` |

See [Tables and maintenance](tables.md), [Parquet files](parquet.md), [CSV files](csv.md), [JSON files](json.md), [Storage and catalogs](storage.md), and [Full-text and vector search](search.md) for statement details.

## Session state

```sql
SET VARIABLE since = (SELECT max(day) FROM loads);
CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy');
CREATE SEQUENCE ids START 100;
INSERT INTO visits SELECT NEXTVAL('ids'), name FROM visitors;

CREATE MACRO margin(price, cost := 0) AS (price - cost) / price;
CREATE MACRO top_customers(n) AS TABLE SELECT customer, sum(total) AS total FROM orders GROUP BY ALL ORDER BY total DESC LIMIT n;
PREPARE recent AS SELECT * FROM orders WHERE day > getvariable('since') AND region = $region;

CREATE TEMP TABLE big AS SELECT * FROM orders WHERE total > 1000;
CREATE TEMP VIEW big_eu AS SELECT * FROM big WHERE region = 'eu';

SELECT margin(total, cost := 3) FROM top_customers(10);
EXECUTE recent(region := 'eu');
```

- **Lifetime**: Everything lasts until the session ends. Put statements into [`init.sql`](storage.md#configuring-catalogs-with-initsql-and-attach) to have them in every session. `SET VARIABLE` there takes a constant, not a query.
- **Server**: Clients can use the macros, variables, and prepared statements of the server's `init.sql`, but can't change them or create temporary tables and views. Sequences are not available there, since every request starts from the same session.
- **Macros**: Overloading by arity (`AS a, (a, b) AS a + b`), defaults, named arguments, and `AS TABLE` for use in `FROM`. Column references in arguments always resolve in the calling query.
- **Temporary tables**: Support everything that Iceberg tables do, including `UPDATE`, `MERGE`, `ALTER TABLE`, and indexes. Their files are kept in `temp_directory` and removed when the session ends.
- **Temporary names**: `big`, `temp.big`, and `temp.main.big` are the same table. A temporary table or view hides a table of the same name in the current schema. No catalog is needed.
- **Types**: `CREATE TYPE name AS` any type, or `AS ENUM (SELECT ...)` for the distinct values of a query. A name works in casts, columns, macro parameters, and other types. It is resolved at statement execution, so dropping it does not affect dependent objects.
- **Sequences**: `NEXTVAL`, `CURRVAL`, and `SETVAL`, with `START`, `INCREMENT`, `MINVALUE`, `MAXVALUE`, and `CYCLE`. Numbers follow the row order of an ordered subquery. A table scan has no guaranteed order. `ROLLBACK` does not return numbers.
- **Transactions**: `ROLLBACK` reverts changes to temporary tables, temporary views, macros, types, and sequences, but not to variables. A transaction can change any number of temporary tables besides the tables that [its catalog allows](tables.md#transactions).
- **Temporary views** can use macros, variables, and temporary tables, whose values are read each time that the view is.
- **Views** can't use macros, types, sequences, variables, or temporary tables, since other sessions and engines read them.

| Option | Default | Description |
|---|---|---|
| `threads` | `--workers` | Threads for each query |
| `memory_limit` | `--memory` | Memory for each query before it spills to disk, such as `'4GB'` |
| `temp_directory` | `--temp` | Directory for spilled data and temporary tables |
| `default_null_order` | `NULLS_LAST` | `NULLS_FIRST`, `NULLS_LAST`, `NULLS_FIRST_ON_ASC_LAST_ON_DESC`, or `NULLS_LAST_ON_ASC_FIRST_ON_DESC` |
| `schema`, `search_path` | | One schema, as with `USE` |
| `lambda_syntax` | `DEFAULT` | `ENABLE_SINGLE_ARROW` accepts lambdas written `x -> x + 1`; `DEFAULT` and `DISABLE_SINGLE_ARROW` reject them |
| `TimeZone` | `UTC` | Any IANA zone, such as `'Europe/Berlin'`, or an offset such as `'GMT+3'` |

Options about DuckDB's progress bar, caches, extensions, and file format are accepted and have no effect. `current_setting('threads')` reads an option as text, `duckdb_settings()` lists all of them, and `SHOW timezone`, `memory_limit`, `search_path`, `temp_directory`, or `default_null_order` returns one. `SHOW` followed by any other name describes a table. All other options are errors.

## Data types

Literals, casts, arithmetic, comparisons, and result types follow DuckDB 2.0.1. Iceberg and Parquet have fewer types, so some values are stored as another type or cannot be stored:

| Type | In queries | Iceberg column (`CREATE TABLE`, CTAS) | Parquet column (`COPY`) |
|---|---|---|---|
| `BOOLEAN`, `BIGINT`, `DOUBLE`, `FLOAT` | Yes | Same type | Same type |
| `TINYINT`, `SMALLINT`, `INTEGER` | Yes | `INTEGER` | `INTEGER` |
| `UTINYINT`, `USMALLINT` | Yes | `INTEGER` | `INTEGER` |
| `UINTEGER` | Yes | `BIGINT` | `BIGINT` |
| `UBIGINT` | Yes | `DECIMAL(20, 0)` | `DECIMAL(20, 0)` |
| `HUGEINT` | Yes | `DECIMAL(38, 0)` | `DECIMAL(38, 0)` |
| `UHUGEINT` | Yes | Error | `VARCHAR` |
| `DECIMAL(p, s)` (precision up to 38) | Yes | Same type | Same type |
| `VARCHAR`, `BLOB`, `UUID` | Yes | Same type | Same type |
| `JSON` | Yes | `VARCHAR` | `VARCHAR` |
| `ENUM(...)` | Yes | `VARCHAR` | `VARCHAR` |
| `BIT` | Yes | Error | `VARCHAR` |
| `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMPTZ`, `TIMESTAMP_NS` | Yes | Same type | Same type |
| `TIMESTAMP_S`, `TIMESTAMP_MS` | Yes | `TIMESTAMP` | `TIMESTAMP` |
| `TIME_NS`, `TIMETZ` | Yes | Error | `VARCHAR` |
| `INTERVAL` | Yes | Error | Error |
| Lists (`INT[]`), fixed-length lists (`FLOAT[3]`), structs (`STRUCT(a INT)`), maps (`MAP(VARCHAR, INT)`) | Yes | Same type, elements as above | Same type, elements as above |
| `VARIANT`, `GEOMETRY`, `GEOGRAPHY` | Yes | Same type | Same type |
| `BIGNUM` | No | Error | Error |

Notes:
- **Literals**: Integer literals are `INTEGER`, `BIGINT`, `HUGEINT`, or `UHUGEINT`, whichever fits first, and adopt the type of the other operand when they fit.
- **Overflow**: Results outside the range of their type raise an error.
- **Parquet integers**: Parquet files keep `TINYINT` through `UBIGINT` column types when read.
- **Time zone**: The session time zone is UTC unless `SET TimeZone = 'Europe/Berlin'` changes it. It determines how `TIMESTAMPTZ` values are displayed and read, their parts, casts to and from types without a zone, and the length of days in interval arithmetic. The rules of all zones (IANA database 2026f) are built in.

## Nested types and lambdas

```sql
SELECT [1, 2, 3][2:], {'a': 1}.a, MAP {'k': 1}['k'];
SELECT [x * 2 FOR x IN [1, 2, 3] IF x > 1], list_transform([1, 2], lambda x: x + 1);
SELECT unnest([1, 2]), '[1, 2]'::INT[], '{a: 1}'::STRUCT(a INT);
```

Lists, structs, and maps can be compared, sorted, grouped, joined on, and unnested. `GROUP BY`, `DISTINCT`, and an ungrouped `max` or `min` of a struct with up to 8 scalar fields run on its fields as separate columns; other nested keys are serialized per row. Subqueries inside lambda expressions are not supported.

As in DuckDB 2.0.1, the deprecated arrow syntax, `list_transform(l, x -> x + 1)` or `list_reduce(l, (a, b) -> a + b)`, needs `SET lambda_syntax = 'ENABLE_SINGLE_ARROW'`. In the lambda argument of a list function and in `COLUMNS(...)`, `->` always introduces a lambda; everywhere else, including inside the lambda body, it extracts from JSON: `list_transform(l, x -> (x -> 'a'))`.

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
- **`VARCHAR` operands**: Comparisons, `CASE`, and `COALESCE` cast a constant `VARCHAR` to the type of the other operand, even with an explicit `::VARCHAR`. DuckDB requires a cast.
- **`DECIMAL` arithmetic**: `DECIMAL` sums and products that exceed the declared precision but fit in 128 bits are returned instead of raising an error.
- **`ENUM` values**: `ENUM` elements of lists and structs, and the results of `mode`, `median`, `quantile_disc`, and `arg_max` over `ENUM`, are `VARCHAR`.
- **Fixed-length lists**: The length in `INT[2]` is checked on cast but is not part of the result type.
- **`infinity`**: `DATE` and `TIMESTAMP` do not support `infinity`.
- **`HUGEINT` in files**: `COPY` writes `HUGEINT` as `DECIMAL(38, 0)`, where DuckDB writes `DOUBLE`. Values with more than 38 digits raise an error.
- **Time zone**: The default is UTC, where DuckDB takes the system's zone. `TIMESTAMPTZ` values inside lists and structs, and in the CSV and JSON files that `COPY` writes, are always in UTC (`+00`). Outside UTC, `generate_series` by days or months, `date_part` with a list of parts, and `%z` in `strftime` are not supported for `TIMESTAMPTZ`.
- **`CREATE TYPE` and `CREATE SEQUENCE`**: Both last for the session, while DuckDB stores them in the database file. A column of an `ENUM` type is stored as `VARCHAR`, which does not check values or keep the order of the names.
- **`rowid`**: Computed as file row offset plus position, with data files ordered by sequence number. Values are deterministic within a snapshot and stable under appends and merge-on-read deletes. `UPDATE` assigns new values to modified rows; compaction, or dropping a fully deleted data file, renumbers later rows.
- **`duckdb_functions()`**: Lists DuckDB's overloads and types of the functions that iceblood has, and the session's macros with `macro_definition` `NULL`. Functions that only iceblood has are not listed.
- **Catalog views**: Cover the current catalog and the session's temporary relations. Object ids are 0. `estimated_size` is `total-records` from the snapshot summary. Tables at the root of `--folder` have an empty `table_schema`, where DuckDB uses `main`.
- **`COLLATE`**: Lists and structs, `mode`, and `GLOB` compare text without its collation, and `CREATE TABLE AS` does not store it.
- **Samples**: `SYSTEM` draws single rows like `BERNOULLI`, where DuckDB draws blocks of 2,048 rows. A seed gives the same rows again only with `--workers 1`.
- **`lag` and `lead` with `IGNORE NULLS` and an `ORDER BY` of their own**: both the current row's position and the offset count only rows with a value. DuckDB counts the position among all rows.
- **DML duplicate-match semantics**: `UPDATE ... FROM` and `DELETE ... USING` modify each target row at most once; `MERGE` raises an error if multiple source rows match the same target row.
- **`COMMIT` after an error**: Fails and rolls the transaction back. DuckDB rolls back without an error.

See [Functions](functions.md#intentional-differences-from-duckdb) for function-level differences.

## Unsupported SQL features

Ordered by expected usage. `tests/syntax` covers every form in DuckDB's documentation.

- Collations of a language (`COLLATE de`), `COLLATE` in `CREATE TABLE`, and `SET default_collation`
- `BIGNUM`
- Fixed-length lists inside lists (`INT[3][2]`) as column types in `CREATE TABLE`. Casts to them work
- In recursive CTEs with `USING KEY`: `ORDER BY` and `LIMIT`, and `FILTER`, `DISTINCT` or `ORDER BY` in the aggregates of the key list. `recurring.t` without `USING KEY`
- `SAVEPOINT`
- `DEFAULT NEXTVAL(...)` in `CREATE TABLE`: Iceberg stores only constant defaults. Use `INSERT INTO ... SELECT NEXTVAL(...)`
- Subqueries that read both sides in the `ON` condition of an outer, `SEMI`, or `ANTI` join, and any subquery in the condition of an `ASOF` join
- Subqueries inside lambdas

### Planner limits

A query that exceeds one of these fails with an error that names the limit.

| Limit | Value |
|---|---|
| Expressions after view expansion | 3,000,000 |
| Expressions from macros and variables, per statement | 1,000,000 |
| Expressions from lateral aliases, `COLUMNS`, and macros, per select list | 500,000 |
| Terms in an `AND` or `OR` chain | 10,000 (`IN` lists can be longer) |
| Other chained binary operators | 1,000 |
| Expression and subquery nesting | 200 levels; `CASE` and some other forms count as two |
| Plan depth, with CTEs and views inlined | About 500 operators other than projections |
| Chained CTEs that each aggregate, sort, or join | About 80 to 120 |
| Nested list and struct levels | 60 |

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
