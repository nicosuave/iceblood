# Queries

This page walks through the clauses of `SELECT` with examples and their results. iceblood follows DuckDB's dialect, so queries written for DuckDB or PostgreSQL usually run unchanged. The [SQL reference](sql.md) lists statements, data types, limits, and differences from DuckDB.

The examples use two small tables. Run them in the [shell](shell.md) with `iceblood --folder demo`:

```sql
CREATE TABLE orders AS SELECT * FROM (VALUES
    (1, 'ada',   'eu', DATE '2026-01-05', 40.00),
    (2, 'ben',   'us', DATE '2026-01-20', 12.50),
    (3, 'ada',   'eu', DATE '2026-02-09', 99.00),
    (4, 'chloe', 'us', DATE '2026-02-11', 60.00),
    (5, 'ben',   'us', DATE '2026-03-02', 25.00),
    (6, 'dan',   'eu', DATE '2026-03-15', 8.00)
) t(id, customer, region, day, total);

CREATE TABLE customers AS SELECT * FROM (VALUES
    ('ada', 'gold'), ('ben', 'basic'), ('chloe', 'gold'), ('eve', 'basic')
) t(name, tier);
```

## Select list

An alias can be used in the rest of the select list, and in `WHERE`, `GROUP BY`, and `HAVING`, unless a column has the same name. `FROM` may come first, and without `SELECT` it returns all columns (`FROM orders`):

```sql
FROM orders
SELECT id, total * 0.19 AS vat, total + vat AS gross
WHERE gross > 50
ORDER BY id;
```

```text
┌───────┬──────────────┬──────────────┐
│  id   │     vat      │    gross     │
│ int32 │ decimal(7,4) │ decimal(8,4) │
├───────┼──────────────┼──────────────┤
│     3 │      18.8100 │     117.8100 │
│     4 │      11.4000 │      71.4000 │
└───────┴──────────────┴──────────────┘
```

Without an alias, a column is named after its expression as DuckDB writes it: `max(a)` for `MAX(a)`, `(a + 1)` for `a+1`, `count_star()` for `count(*)`, `CAST(a AS INTEGER)` for `a::int`. In double quotes these names work in outer queries: `SELECT "max(a)" FROM (SELECT max(a) FROM t)`. An expression with a subquery inside keeps the text of the query.

`*` takes modifiers, and `COLUMNS` applies an expression to several columns:

| Syntax | Result |
|---|---|
| `* EXCLUDE (day)` | All columns but `day`. With `USING (day)`, `EXCLUDE (a.day)` drops only the column of `a`, and that of the other table is shown |
| `* REPLACE (upper(region) AS region)` | All columns, with `region` computed |
| `* RENAME (total AS amount)` | All columns, with `total` renamed |
| `* LIKE 'c%'` | Columns whose name matches |
| `max(COLUMNS(*))` | One `max` per column |
| `COLUMNS('^(day\|total)$')` | Columns whose name matches a regular expression. `AS '\1_x'` names them by its groups |
| `COLUMNS(lambda c: c LIKE 't%')` | Columns for whose name the lambda is true |
| `COLUMNS([c FOR c IN * IF c <> 'day'])` | The same as a list comprehension |
| `coalesce(*COLUMNS(...))` | All matching columns as arguments of one call |

```sql
SELECT region, min(COLUMNS(['day', 'total'])) AS 'min_\0' FROM orders GROUP BY region ORDER BY region;
```

```text
┌─────────┬────────────┬──────────────┐
│ region  │  min_day   │  min_total   │
│ varchar │    date    │ decimal(4,2) │
├─────────┼────────────┼──────────────┤
│ eu      │ 2026-01-05 │         8.00 │
│ us      │ 2026-01-20 │        12.50 │
└─────────┴────────────┴──────────────┘
```

## Joins

| Join | Returns |
|---|---|
| `[INNER] JOIN ... ON` / `USING (key)` | Matching pairs. `USING` returns the key once |
| `LEFT`, `RIGHT`, `FULL JOIN` | Also the unmatched rows of the left, right, or both sides, with `NULL`s |
| `SEMI JOIN`, `ANTI JOIN` | Rows of the left side that have a match, or none. Never duplicates them |
| `ASOF JOIN` | For each left row, the closest right row by an inequality |
| `CROSS JOIN` | All pairs |
| `NATURAL JOIN` | Matches on all columns of the same name |
| `POSITIONAL JOIN` | The first row with the first, the second with the second |

```sql
SELECT o.customer, c.tier, sum(o.total) AS total
FROM orders o LEFT JOIN customers c ON o.customer = c.name
GROUP BY ALL ORDER BY total DESC;

SELECT name FROM customers ANTI JOIN orders ON name = customer;    -- customers without an order
```

```text
┌──────────┬─────────┬───────────────┐
│ customer │  tier   │     total     │
│ varchar  │ varchar │ decimal(38,2) │
├──────────┼─────────┼───────────────┤
│ ada      │ gold    │        139.00 │
│ chloe    │ gold    │         60.00 │
│ ben      │ basic   │         37.50 │
│ dan      │ NULL    │          8.00 │
└──────────┴─────────┴───────────────┘
┌─────────┐
│  name   │
│ varchar │
├─────────┤
│ eve     │
└─────────┘
```

The order in which joins are written doesn't affect performance: iceblood picks it from the sizes that it observes (see [Performance](performance.md#example-a-join)).

### `ASOF` joins

An `ASOF` join finds the value that was valid at a point in time, without a range for each row. Equalities are optional, and exactly one inequality orders the candidates:

```sql
WITH rates(region, since, rate) AS (
    VALUES ('eu', DATE '2026-01-01', 1.00), ('eu', DATE '2026-02-01', 1.10), ('us', DATE '2026-02-10', 0.90)
)
SELECT o.id, o.region, o.day, r.rate
FROM orders o ASOF LEFT JOIN rates r ON o.region = r.region AND o.day >= r.since
ORDER BY o.id;
```

```text
┌───────┬─────────┬────────────┬──────────────┐
│  id   │ region  │    day     │     rate     │
│ int32 │ varchar │    date    │ decimal(3,2) │
├───────┼─────────┼────────────┼──────────────┤
│     1 │ eu      │ 2026-01-05 │         1.00 │
│     2 │ us      │ 2026-01-20 │         NULL │
│     3 │ eu      │ 2026-02-09 │         1.10 │
│     4 │ us      │ 2026-02-11 │         0.90 │
│     5 │ us      │ 2026-03-02 │         0.90 │
│     6 │ eu      │ 2026-03-15 │         1.10 │
└───────┴─────────┴────────────┴──────────────┘
```

Order 2 has no rate, as the first one for `us` starts later. A plain `ASOF JOIN` would drop it.

The columns of the inequality may have any type that sorts, texts and intervals included.

### Mark joins

`JOIN BY (TYPE MARK)` is DuckDB's syntax for the join behind `IN`: it returns each left row once, with a column `__mark_join_marker` that is `true` if the condition holds for some right row, `NULL` if it is `NULL` for one and holds for none, and `false` otherwise. `JOIN BY` also takes `INNER`, `LEFT`, `RIGHT`, `FULL`, `SEMI`, `ANTI`, `RIGHT_SEMI`, `RIGHT_ANTI`, and `SINGLE`, a left join that fails if a left row has more than one match. DuckDB refuses to plan some mark conditions, such as `a = b AND c > d`, which iceblood evaluates.

### `NEAREST` joins

`NEAREST n BY DISTANCE e` joins each row to the `n` rows of the right table with the smallest `e`, `BY SIMILARITY e` to those with the largest. Without `n` it is one. Rows where `e` is `NULL` never match:

```sql
WITH shops(shop, x) AS (VALUES ('a', 10), ('b', 20)), depots(depot, y) AS (VALUES (1, 12), (2, 19), (3, 100))
SELECT shop, depot FROM shops LEFT JOIN depots NEAREST 1 BY DISTANCE abs(x - y) ORDER BY shop;
```

```text
┌─────────┬───────┐
│  shop   │ depot │
│ varchar │ int32 │
├─────────┼───────┤
│ a       │     1 │
│ b       │     2 │
└─────────┴───────┘
```

### `LATERAL` subqueries

A subquery in `FROM` can refer to tables before it. This returns the two largest orders per region:

```sql
SELECT r.region, t.id, t.total
FROM (SELECT DISTINCT region FROM orders) r,
     LATERAL (SELECT id, total FROM orders o WHERE o.region = r.region ORDER BY total DESC LIMIT 2) t
ORDER BY r.region, t.total DESC;
```

```text
┌─────────┬───────┬──────────────┐
│ region  │  id   │    total     │
│ varchar │ int32 │ decimal(4,2) │
├─────────┼───────┼──────────────┤
│ eu      │     3 │        99.00 │
│ eu      │     1 │        40.00 │
│ us      │     4 │        60.00 │
│ us      │     5 │        25.00 │
└─────────┴───────┴──────────────┘
```

## Aggregation

`GROUP BY ALL` groups by every select item that has no aggregate, and by columns that only `HAVING` uses. `FILTER` restricts one aggregate, and `ORDER BY` inside it sets the order for functions such as `list`:

```sql
SELECT region,
       count(*) AS n,
       sum(total) FILTER (WHERE day >= '2026-02-01') AS since_feb,
       list(customer ORDER BY total DESC) AS by_size
FROM orders GROUP BY ALL ORDER BY region;
```

```text
┌─────────┬───────┬───────────────┬───────────────────┐
│ region  │   n   │   since_feb   │      by_size      │
│ varchar │ int64 │ decimal(38,2) │     varchar[]     │
├─────────┼───────┼───────────────┼───────────────────┤
│ eu      │     3 │        107.00 │ [ada, ada, dan]   │
│ us      │     3 │         85.00 │ [chloe, ben, ben] │
└─────────┴───────┴───────────────┴───────────────────┘
```

`ROLLUP`, `CUBE`, and `GROUPING SETS` compute several groupings in one pass. `grouping(x)` is 1 in the subtotals over `x`, which tells their `NULL` from one in the data. `grouping(x, y)` puts the bits of several columns into one number, with the last column's lowest. Without arguments, `grouping()` takes all keys. Parentheses make one key of several, as in `ROLLUP ((region, country), month)`, `()` is the grand total, and `GROUPING SETS` can contain `ROLLUP`, `CUBE`, and further `GROUPING SETS`. This returns the months of one region, the subtotals of both, and the total:

```sql
SELECT region, date_trunc('month', day) AS month, sum(total) AS total
FROM orders GROUP BY ROLLUP (region, month)
HAVING grouping(month) = 1 OR region = 'eu'
ORDER BY region, month;
```

```text
┌─────────┬─────────────────────┬───────────────┐
│ region  │        month        │     total     │
│ varchar │      timestamp      │ decimal(38,2) │
├─────────┼─────────────────────┼───────────────┤
│ eu      │ 2026-01-01 00:00:00 │         40.00 │
│ eu      │ 2026-02-01 00:00:00 │         99.00 │
│ eu      │ 2026-03-01 00:00:00 │          8.00 │
│ eu      │ NULL                │        147.00 │
│ us      │ NULL                │         97.50 │
│ NULL    │ NULL                │        244.50 │
└─────────┴─────────────────────┴───────────────┘
```

## Window functions

A window function computes a value for each row from related rows. `QUALIFY` filters by its result, as `HAVING` does for aggregates:

```sql
SELECT customer, id, total,
       sum(total) OVER (PARTITION BY customer ORDER BY day) AS running,
       total - lag(total) OVER (PARTITION BY customer ORDER BY day) AS change
FROM orders ORDER BY customer, id;

SELECT * FROM orders
QUALIFY row_number() OVER (PARTITION BY customer ORDER BY day DESC) = 1    -- latest order per customer
ORDER BY id;
```

```text
┌──────────┬───────┬──────────────┬───────────────┬──────────────┐
│ customer │  id   │    total     │    running    │    change    │
│ varchar  │ int32 │ decimal(4,2) │ decimal(38,2) │ decimal(5,2) │
├──────────┼───────┼──────────────┼───────────────┼──────────────┤
│ ada      │     1 │        40.00 │         40.00 │         NULL │
│ ada      │     3 │        99.00 │        139.00 │        59.00 │
│ ben      │     2 │        12.50 │         12.50 │         NULL │
│ ben      │     5 │        25.00 │         37.50 │        12.50 │
│ chloe    │     4 │        60.00 │         60.00 │         NULL │
│ dan      │     6 │         8.00 │          8.00 │         NULL │
└──────────┴───────┴──────────────┴───────────────┴──────────────┘
┌───────┬──────────┬─────────┬────────────┬──────────────┐
│  id   │ customer │ region  │    day     │    total     │
│ int32 │ varchar  │ varchar │    date    │ decimal(4,2) │
├───────┼──────────┼─────────┼────────────┼──────────────┤
│     3 │ ada      │ eu      │ 2026-02-09 │        99.00 │
│     4 │ chloe    │ us      │ 2026-02-11 │        60.00 │
│     5 │ ben      │ us      │ 2026-03-02 │        25.00 │
│     6 │ dan      │ eu      │ 2026-03-15 │         8.00 │
└───────┴──────────┴─────────┴────────────┴──────────────┘
```

- **Frames**: `ROWS`, `RANGE`, and `GROUPS` with `BETWEEN ... AND ...`, and `EXCLUDE CURRENT ROW`, `GROUP`, or `TIES`. `RANGE BETWEEN INTERVAL 30 DAYS PRECEDING AND CURRENT ROW` covers a time span regardless of the number of rows. A `RANGE` bound past the last value of the key's type is past every key, so such a frame can be empty; DuckDB fails with an overflow there.
- **Shared windows**: `WINDOW w AS (PARTITION BY a)`, then `OVER w` or `OVER (w ORDER BY b)`.
- **`NULL`s and duplicates**: `lag(x IGNORE NULLS)`, and `count(DISTINCT x) OVER (...)`.
- **Without an `ORDER BY`**: `row_number() OVER ()`, `lag`, and `ROWS` frames go through the rows of a table in the order in which they were inserted (that of [`rowid`](#queries-over-other-sources)), through files in the order of their lines or rows, and through an ordered subquery that is alone in `FROM` in its order. After joins and groupings the order is undefined. `row_number() OVER ()` over a whole table or one Parquet file needs no sort.
- **An order of its own**: `rank(ORDER BY x) OVER (ORDER BY day ROWS 6 PRECEDING)` ranks within the frame.
- **Row patterns**: [`MATCH_RECOGNIZE`](sql.md#row-pattern-matching) finds sequences of rows that a window can't express.

Ranks, running totals, `lag` and `lead` also work over partitions larger than memory; other calls need [each partition in memory](performance.md#memory).

## Subqueries and CTEs

Subqueries can be scalar, or used with `EXISTS`, `IN`, `ANY`, and `ALL`, and can refer to the outer query. `ARRAY(SELECT ...)` collects one into a list. A `WITH` clause names subqueries. One that is never read is parsed but not bound, so its tables needn't exist:

```sql
WITH totals AS (SELECT customer, sum(total) AS total FROM orders GROUP BY customer)
SELECT customer, total, total / (SELECT sum(total) FROM totals) AS share
FROM totals WHERE total > (SELECT avg(total) FROM totals)
ORDER BY total DESC;
```

```text
┌──────────┬───────────────┬────────────────────┐
│ customer │     total     │       share        │
│ varchar  │ decimal(38,2) │       double       │
├──────────┼───────────────┼────────────────────┤
│ ada      │        139.00 │ 0.5685071574642127 │
└──────────┴───────────────┴────────────────────┘
```

### Recursive CTEs

`WITH RECURSIVE` runs its second part on the rows of the previous iteration until none are left. `UNION` instead of `UNION ALL` drops rows that were already found, which ends cycles:

```sql
WITH RECURSIVE edges(a, b) AS (VALUES (1, 2), (2, 3), (3, 1), (3, 4)),
reachable(node) AS (
    SELECT 1
    UNION
    SELECT b FROM reachable JOIN edges ON a = node
)
SELECT list(node ORDER BY node) AS nodes FROM reachable;
```

```text
┌──────────────┐
│    nodes     │
│   int32[]    │
├──────────────┤
│ [1, 2, 3, 4] │
└──────────────┘
```

A query that stops at `LIMIT` stops the recursion too, also through filters, so a recursion without an end of its own can be read in part. An iteration that `LIMIT` does not need is not run. For `UNION ALL` without `USING KEY` or `recurring`, a reader's deterministic filters over the CTE's columns are applied as each iteration's rows are stored, and only the columns it reads are kept in the result while the working table for the next iteration stays whole.

With `USING KEY`, the CTE keeps one row per key and updates it, instead of adding rows. This computes shortest paths without enumerating all of them:

```sql
WITH RECURSIVE edges(a, b, cost) AS (VALUES (1, 2, 1), (2, 3, 1), (1, 3, 5), (3, 4, 1)),
paths(node, cost) USING KEY (node, min(cost)) AS (
    SELECT 1, 0
    UNION
    SELECT e.b, p.cost + e.cost FROM paths p JOIN edges e ON e.a = p.node
)
FROM paths ORDER BY node;
```

```text
┌───────┬───────┐
│ node  │ cost  │
│ int32 │ int32 │
├───────┼───────┤
│     1 │     0 │
│     2 │     1 │
│     3 │     2 │
│     4 │     3 │
└───────┴───────┘
```

Columns outside the key are aggregated, by default with `last`. In the recursive part, `paths` holds the rows changed by the last iteration and `recurring.paths` the whole table. Without `USING KEY`, `recurring.paths` holds all rows found so far. The recursive part can contain further recursive CTEs, which run once per iteration.

## Set operations

`UNION`, `INTERSECT`, and `EXCEPT` remove duplicates; with `ALL` they keep them. `UNION [ALL] BY NAME` matches columns by name instead of position and fills missing ones with `NULL`:

```sql
SELECT customer AS name, region FROM orders WHERE id = 1
UNION ALL BY NAME
SELECT name, tier FROM customers WHERE name = 'eve';
```

```text
┌─────────┬─────────┬─────────┐
│  name   │ region  │  tier   │
│ varchar │ varchar │ varchar │
├─────────┼─────────┼─────────┤
│ ada     │ eu      │ NULL    │
│ eve     │ NULL    │ basic   │
└─────────┴─────────┴─────────┘
```

## `PIVOT` and `UNPIVOT`

`PIVOT` turns the values of a column into columns, `UNPIVOT` does the reverse:

```sql
PIVOT orders ON monthname(day) IN ('January', 'February', 'March') USING sum(total) GROUP BY region ORDER BY region;
```

```text
┌─────────┬───────────────┬───────────────┬───────────────┐
│ region  │    January    │   February    │     March     │
│ varchar │ decimal(38,2) │ decimal(38,2) │ decimal(38,2) │
├─────────┼───────────────┼───────────────┼───────────────┤
│ eu      │         40.00 │         99.00 │          8.00 │
│ us      │         12.50 │         60.00 │         25.00 │
└─────────┴───────────────┴───────────────┴───────────────┘
```

`SET pivot_limit` changes how many columns a `PIVOT` may make, below 100,000 by default. Without the `IN` list, `PIVOT` runs a query first to find the values. Both also work after a table in `FROM`, in the syntax of the SQL standard: `FROM orders PIVOT (sum(total) FOR region IN ('eu', 'us'))`.

```sql
UNPIVOT (SELECT id, day::VARCHAR AS day, region FROM orders WHERE id = 1) ON day, region INTO NAME field VALUE value;
```

```text
┌───────┬─────────┬────────────┐
│  id   │  field  │   value    │
│ int32 │ varchar │  varchar   │
├───────┼─────────┼────────────┤
│     1 │ day     │ 2026-01-05 │
│     1 │ region  │ eu         │
└───────┴─────────┴────────────┘
```

## Ordering, limits, and samples

| Syntax | Result |
|---|---|
| `ORDER BY total DESC NULLS FIRST` | `NULL`s sort last by default, in both directions |
| `ORDER BY ALL` | By all columns from left to right |
| `LIMIT 10 OFFSET 20`, `LIMIT 10%`, `LIMIT (SELECT ...)` | A number of rows, a share, or the result of a query |
| `SELECT DISTINCT ON (customer) ... ORDER BY customer, day DESC` | The first row for each customer |
| `FROM orders TABLESAMPLE 10%` | Each row of one table with a probability of 10% (`BERNOULLI`). `reservoir(10%)` is exact |
| `... USING SAMPLE 1000 ROWS` | Exactly 1,000 rows of the whole `FROM` clause |
| `... TABLESAMPLE bernoulli(10%) REPEATABLE (42)` | A seed gives the same rows again while the files are the same: Iceberg tables, Parquet files, `range()`, and joins of those. Over subqueries, views, temporary tables and text files only with `--workers 1` |

Without `ORDER BY`, the order in which rows are returned is undefined and changes between runs, since files are scanned in parallel. Tables of up to 100,000 rows are an exception where a query only selects, filters or unnests their rows, combines them with `UNION ALL`, or aggregates them: they are returned in table order, and `list`, `string_agg`, `first`, `last` and `any_value` without an `ORDER BY` go by it, as do `arg_min` and `arg_max` between equal values. Groups that are written to disk under a memory limit are merged in any order, so there these aggregates need an `ORDER BY`. Which rows are returned doesn't change where a query reads one table or one list of files, possibly through filters and expressions:

- `LIMIT` and `OFFSET` count rows in table order, so `LIMIT 10` always selects the same rows of a snapshot. Rows that `UPDATE`, `MERGE` or an upsert changes are written to new files, which moves them to the end, while DuckDB keeps their place.
- Window functions without an `ORDER BY`, such as `row_number() OVER ()`, `lag` and `ROWS` frames, [go through the rows in table order](#window-functions). Where the rows come straight from the scan of one table and fit in memory, nothing is sorted for it.

Table order is that of `rowid`: data files by sequence number and then path, and rows by position in the file. For Parquet, CSV, JSON, Avro and ORC files it is the order of the list or of the sorted glob, and rows by position. An `INSERT` without `ORDER BY` [keeps the order of its source](tables.md#order-of-rows) in an unpartitioned table, and compaction can change the order. With joins, groupings, `UNION` and `DISTINCT` below them, `LIMIT` and windows without an order take rows in any order. This differs from DuckDB, where `preserve_insertion_order` also determines the order of a query's result and covers more operators.

`SET preserve_insertion_order = false` gives up table order for `LIMIT`, `OFFSET` and windows, which then take rows in the order in which the scan delivers them. A `LIMIT` with a selective filter stops at the first matches of any file, and windows don't sort.

A query that only selects and filters the rows of a subquery, view or `WITH` query keeps the order of that one's `ORDER BY`, also through `unnest` in its select list, and window functions without an order go by it.

## Text, time zones, and collations

- **Patterns**: `LIKE` and `ILIKE` (ignores case), also with a pattern from a column, `GLOB` (`*`, `?`, `[a-z]`, `[!a-z]`), and `SIMILAR TO` or `regexp_matches` for regular expressions.
- **Collations**: `name COLLATE NOCASE`, `NOACCENT`, or `NOCASE.NOACCENT` compares without regard to case or accents, `NFC` treats composed and decomposed characters as equal, and `COLLATE de` orders text as German does. They apply to `=`, `IN`, joins, `GROUP BY`, `DISTINCT`, and `ORDER BY`, also for text inside lists and structs. `LIKE`, `GLOB`, `contains` and `strpos` follow `NOCASE` and `NOACCENT` but not `NFC` or a language, as in DuckDB. A collation passes through expressions, subqueries, and views, and a table column [can have one](tables.md#creating-tables). Each group returns one of its input values. `SET default_collation = 'NOCASE'` applies a collation to all text that has none of its own, for the session; `COLLATE "binary"` compares by bytes again, and tables created meanwhile do not store it. `mode`, `median`, `quantile_disc`, `entropy`, `histogram`, `greatest`, and `least` always compare bytes.
- **Collations of languages**: `PRAGMA collations` lists 140 languages and regions, such as `sv` and `fr_ca`. They use the Unicode collation algorithm with the rules of CLDR 48, and `NOCASE.de` combines both kinds. `icu_sort_key(text, 'en-u-ka-shifted')` returns the sort key for any language tag.
- **Time zones**: `ts AT TIME ZONE 'Europe/Berlin'` converts a local `TIMESTAMP` in that zone to a `TIMESTAMPTZ`, and a `TIMESTAMPTZ` to local time. Zones are IANA names or offsets such as `GMT+3`, and can come from a column.
- **Literals**: `TIMESTAMP` and `DATE` ignore a zone in the text; `TIMESTAMPTZ '2026-09-21 00:00:00 America/Los_Angeles'` applies it.

To group events by local day, convert before truncating:

```sql
SELECT (ts AT TIME ZONE 'America/New_York')::DATE AS local_day, count(*) AS n
FROM (VALUES (TIMESTAMPTZ '2026-03-01 03:00:00+00'), (TIMESTAMPTZ '2026-03-01 12:00:00+00')) t(ts)
GROUP BY ALL ORDER BY ALL;
```

```text
┌────────────┬───────┐
│ local_day  │   n   │
│    date    │ int64 │
├────────────┼───────┤
│ 2026-02-28 │     1 │
│ 2026-03-01 │     1 │
└────────────┴───────┘
```

## Nested values

Lists, structs, and maps are ordinary column types. List positions start at 1, and `unnest` turns a list into rows:

```sql
CREATE TABLE carts AS SELECT * FROM (VALUES
    (1, [{'sku': 'pen', 'n': 2, 'price': 1.50}, {'sku': 'ink', 'n': 1, 'price': 8.00}], MAP {'channel': 'web'}),
    (2, [{'sku': 'pen', 'n': 10, 'price': 1.20}], MAP {'channel': 'app'})
) t(id, items, tags);
```

```sql
SELECT id, items[1].sku AS first, len(items) AS n, tags['channel'] AS channel FROM carts ORDER BY id;

SELECT id, item.sku, item.n * item.price AS amount
FROM carts, unnest(items) AS u(item) ORDER BY id, amount DESC;
```

```text
┌───────┬─────────┬───────┬─────────┐
│  id   │  first  │   n   │ channel │
│ int32 │ varchar │ int64 │ varchar │
├───────┼─────────┼───────┼─────────┤
│     1 │ pen     │     2 │ web     │
│     2 │ pen     │     1 │ app     │
└───────┴─────────┴───────┴─────────┘
┌───────┬─────────┬───────────────┐
│  id   │   sku   │    amount     │
│ int32 │ varchar │ decimal(13,2) │
├───────┼─────────┼───────────────┤
│     1 │ ink     │          8.00 │
│     1 │ pen     │          3.00 │
│     2 │ pen     │         12.00 │
└───────┴─────────┴───────────────┘
```

List functions with a lambda compute within a row, which avoids unnesting and grouping again. A list comprehension is a shorter form of `list_transform` and `list_filter`:

```sql
SELECT id,
       list_sum(list_transform(items, lambda i: i.n * i.price)) AS amount,
       [i.sku FOR i IN items IF i.n > 1] AS several
FROM carts ORDER BY id;
```

```text
┌───────┬───────────────┬───────────┐
│  id   │    amount     │  several  │
│ int32 │ decimal(38,2) │ varchar[] │
├───────┼───────────────┼───────────┤
│     1 │         11.00 │ [pen]     │
│     2 │         12.00 │ [pen]     │
└───────┴───────────────┴───────────┘
```

Parquet stores each struct field as a column of its own, so `items[1].sku` doesn't read `price`. For values without a fixed schema, use [`VARIANT`](sql.md#variant) or `JSON`.

## Queries over other sources

`FROM` accepts more than tables:

| Source | Example |
|---|---|
| Files and URLs | `FROM 's3://bucket/logs/*.parquet'`, see [Parquet](parquet.md), [CSV](csv.md), [JSON](json.md), [XML](xml.md), and [Excel](xlsx.md) |
| Earlier table states | `FROM orders TIMESTAMP AS OF '2026-12-01'`, see [Time travel](tables.md#time-travel-and-branching) |
| Table metadata | `FROM orders.files`, see [Metadata tables](tables.md#metadata-tables) |
| Results of statements | `FROM (DESCRIBE orders)`, `FROM (SUMMARIZE orders)`, `FROM (SHOW TABLES)` |
| The same row n times | `FROM repeat('a', 3)`, `FROM repeat_row(1, 'a', num_rows = 3)` |
| Generated rows | `FROM range(10)`, `FROM generate_series(DATE '2026-01-01', DATE '2026-12-31', INTERVAL 1 MONTH)` |
| Names in variables | `FROM query_table('orders')`, `FROM IDENTIFIER($tbl)`, `FROM query_table(['a', 'b'])`, `FROM query('SELECT 42')` (Spark's `IDENTIFIER(...)` is also accepted on DML/DDL targets; DuckDB lacks it) |

`rowid` numbers the rows of a table within a snapshot, starting at 0. Range predicates on it prune data files and row groups. Values are stable under appends and merge-on-read deletes. `UPDATE` gives modified rows new ones, and compaction or dropping a fully deleted data file renumbers later rows.

Iceberg tables also have these virtual columns, which `*` leaves out. A column of the table with the same name takes precedence.

| Column | Value |
|---|---|
| `filename` | Path of the data file |
| `file_row_number` | Position in the data file, starting at 0, deleted rows included |
| `_row_id` | Format version 3: the row's id, which updates and compaction keep |
| `_last_updated_sequence_number` | Format version 3: sequence number of the commit that last changed the row |

The last two are `NULL` in a snapshot from before the upgrade to version 3. Filters on `filename` skip data files, filters on the others read all of them.

## Other syntax

- **Names**: matched ignoring case, quoted or not. If no table, view, or namespace is stored under the name as written, the only one that differs in case is used, so `FROM orders` finds `"Orders"`. This lookup lists the namespace, and only happens when the exact name isn't found. A folder can't hold two tables whose names differ only in case; in a catalog that allows it, the exact name wins.
- **Operators**: `x > ANY (SELECT ...)`, `name ~ ANY(['^a', 'b$'])` and `!~* ALL(list)` with a list of patterns, `x IN list`, `x IS TRUE`, list operators `@>`, `<@` (containment), and `&&` (overlap).
- **Method calls**: `name.upper().length()` is `length(upper(name))`.
- **Shorthand**: aliases in front (`total: sum(x)`), a comma after the last list item, `1_000_000`, `INTEGER '5'`, `FROM VALUES (1), (2) AS t(x)`, `TABLE t`, and columns by position (`SELECT #2, #1 FROM t`).
- **Implicit casts**: numbers, `VARCHAR`, and `JSON` in boolean context; `VARCHAR` to the type of the other operand in `=`, `<>`, `IN`, `IS DISTINCT FROM`, and equi-joins (`ON a.code = b.id`).
- **PostgreSQL and other dialects**: `E'a\n'` strings, backtick-quoted identifiers, `m.key` for `m['key']` on a `MAP`, `INTERVAL DAY TO SECOND` as a cast target, and `CURRENT_USER`, `CURRENT_SCHEMA`, and `CURRENT_CATALOG` without parentheses. `x OPERATOR(+) y`, also with a schema (`OPERATOR(pg_catalog.~)`), binds looser than arithmetic regardless of the operator. Functions can be qualified by `main`, `pg_catalog`, or `system.main`.
- **PostgreSQL catalog functions**: `format_type`, `pg_get_expr`, `pg_size_pretty`, `current_schemas`, `pg_*_is_visible`, `has_*_privilege`, `obj_description`, and `inet_*_addr`. As in DuckDB, privileges and visibility are always `true`, and descriptions and addresses `NULL`.
- **Parameters**: `?` and `$1`, through the [HTTP server and ADBC driver](server.md) or `PREPARE`. In a prepared `COPY` they may also stand for the file and for options, as in `COPY t TO $1 (FORMAT csv, DELIMITER $2)`.
