| System | Download |
|---|---|
| macOS 15 or newer, Apple Silicon | `macos-arm64.tar.gz` |
| Debian 12, Ubuntu 22.04 or newer | `.deb`: `sudo apt install ./iceblood_*.deb` |
| Fedora, RHEL 9 or newer | `.rpm`: `sudo dnf install ./iceblood-*.rpm` |
| Other Linux with glibc 2.34 or newer | `linux-x86_64.tar.gz`, `linux-arm64.tar.gz` |
| Windows, x86-64 | `windows-x86_64.zip` |
| [Notebook](https://github.com/nicosuave/iceblood/blob/main/docs/notebook.md), macOS 15 or newer, Apple Silicon | `notebook-…-macos-arm64.zip` |
| Notebook, Windows, x86-64 | `notebook-…-windows-x86_64.zip` |

x86-64 processors need AVX2. Every file has its SHA-256 in a file of the same name with `.sha256` after it.

The macOS command isn't notarized by Apple, unlike the notebook's app, so macOS refuses to open it when a browser downloaded it.

[Getting started](https://github.com/nicosuave/iceblood/blob/main/docs/getting-started.md) · [Documentation](https://iceblood.org)

**Upgrade if you use iceblood through a REST catalog with several writers.** In 0.1.1 to 0.1.5, a `CREATE OR REPLACE TABLE` that runs while another client adds a column can leave a table whose rows all read as `NULL`.

## New

- **[MCP server](https://github.com/nicosuave/iceblood/blob/main/docs/mcp.md)**: `iceblood mcp`, or `/mcp` in `iceblood serve`, offers tables and notebooks to AI models. The server also takes OAuth access tokens. The notebook window shows how to connect a client.
- **[dbt adapter](https://github.com/nicosuave/iceblood/blob/main/docs/dbt.md)**: `pip install dbt-iceblood`. From dbt-iceblood 0.2.0 on, iceblood enforces the `primary_key`, `unique` and `check` constraints of model contracts, so a model whose data violates one fails.
- **Constraints**: writes enforce `PRIMARY KEY`, `UNIQUE` and `CHECK`, with `INSERT .. ON CONFLICT`, `OR REPLACE` and `OR IGNORE`, `CREATE UNIQUE INDEX` and generated columns. They are stored as table properties, which other engines ignore.
- **Triggers and secure views**: `CREATE TRIGGER`, `CREATE SECURE VIEW`.
- **Column types that Iceberg lacks**: `BIGNUM`, `INTERVAL`, `HUGEINT`, `UHUGEINT`, `TIMETZ`, `TIME_NS`, `BIT`, `JSON`, `ENUM` and `UNION`. Other engines see the closest Iceberg type.
- **Databases**: `ATTACH ':memory:' AS x`, full names such as `x.main.t` in every statement, several schemas in `search_path`, `EXPORT DATABASE`, `IMPORT DATABASE` and `COPY FROM DATABASE`.
- **Catalogs**: `pg_catalog`, and macros, types and sequences in schemas.
- **SQL**: `EXPLAIN` of writes, `INSERT`, `UPDATE`, `DELETE` and `COPY` inside `WITH`, `DROP TABLE` in transactions, `ALTER COLUMN .. TYPE .. USING`, `UPDATE .. SET (a, b) = ..`, `SET default_collation`, `REMAP_STRUCT`, and settings for division by zero and integer division.
- **Files**: GeoJSON, Parquet pages compressed with Brotli, the `schema` option of `read_parquet`, `read_csv` and `read_json`, `FIELD_IDS` and `SHREDDING` in `COPY`, and `--verify-files`, which checks the checksums of Parquet pages.

## Faster, in less memory

- `iceblood serve` streams large results while their query runs, and starts threads as it needs them. Under a container's process limit, such as 512, 0.1.x could scan on a single core.
- `COPY` to CSV and JSON writes while the query runs. Writes to partitioned and sorted tables and compaction stay within `--memory`.
- Fewer and earlier requests to object storage, and more of them at once to distant stores.
- Joins on text, UUID and sparse keys, `ROLLUP`, `CUBE`, `GROUPING SETS`, grouping that spills, windows over texts, distinct counts of texts, and queries with thousands of columns or `UNION` branches.

## Fixed

The wrong results that the [notes of 0.1.5](https://github.com/nicosuave/iceblood/releases/tag/v0.1.5) list as remaining are fixed. So are, among others:

- **Tables.** A `DELETE` after a `FLOAT` partition column was widened to `DOUBLE`, and `DATE` to `TIMESTAMP` on a column with a default, left tables that no engine could read. 0.2.0 reads tables of the second kind again, but other engines may still not. So did adding a `DATE` or `TIMESTAMP` column with the default `'infinity'` or a year past 9999 in format version 3. Defaults of fields inside structs, lists and maps, and time zone offsets in `TIMESTAMP AS OF`, are honoured.
- **Transactions** that change a table after another session committed to it work from the snapshot that they read, and fail to commit if the changes conflict. Two clients that replace one view at once no longer lose one of the texts. A query that reads a table directly and through a view sees one version of it, also while others commit. Snapshots committed within one millisecond get times of their own, so `TIMESTAMP AS OF` finds each.
- **Joined groupings**: where groupings or totals of one table were joined beside another join, an `EXISTS` or an `IN`, a condition between them other than the grouping keys, such as `a.y = b.y`, was not asked, so rows were joined that don't match. 0.1.1 to 0.1.5 have this fault.
- **Views** find a table without a schema in the view's own schema first, as in DuckDB. They read the table of that name in the current schema, or failed.
- **Grouping sets**: `ROLLUP` and `CUBE` over one key given twice.
- **Joins and rewrites**: `random()` in a filter on a join key, `ASOF RIGHT` and `FULL` beside other `ASOF` joins over the same inputs, `EXISTS` with `HAVING`, and four or more `sum(CASE .. ELSE c END)` with an `ELSE` other than 0 over millions of rows.
- **Numbers**: `floor`, `ceil`, `round` and casts of `DECIMAL`s that drop 19 digits or more, `HUGEINT` arithmetic cast to `DECIMAL`, `AVG` of sums past 2^53, `approx_quantile` over `HUGEINT`, and `NaN` constants in lists and maps.
- **Quoted numbers** beside `BIGINT` and `DOUBLE` values, such as `'1.5' IN (1, 1.5)` and `'1.5' BETWEEN 2 AND 1.5`, and `NOT IN` over a `UNION` column, which ended the process. Quoted values beside lists, structs, `UUID`s and times in `list_contains`, `lag`, `lead`, `date_diff` and lookups in maps are cast as in DuckDB.
- **CSV and JSON files**: a column named like a partition key replaced the value from the directory's name, and `COPY` from CSV could load the header as data.
- **`ENUM`** values in `median`, `mode`, `quantile_disc`, `histogram` and `min(e, n)` go by the order of the type, not by text.
- **Times**: `INTERVAL`s of equal length as map keys and in `EXCEPT` and `INTERSECT`, times with time zones in nested `UNION`s, days across the date line, and `TIMESTAMP_NS` beside constants outside its range.
- **`JSON` and `VARIANT`**: comparisons with numbers, dates and times, casts to and from nested types, and groups of `VARIANT`s, which changed `1.500` to `1.5`.
- **`MATCH_RECOGNIZE`** that spills, and boxes of geometries with `NaN` coordinates.
- **`rowid`** could differ from run to run after `UPDATE` and `MERGE`.
- **Text search**: `ORDER BY bm25(..) DESC LIMIT n` with a filter could leave out better rows while the index didn't cover every row, such as after a small `INSERT`.
- **Avro files with equality deletes**: later queries of a session could count or return deleted rows.
- Recursive `UNION`s over intervals that ran forever, queries that spill and read a table twice, which failed with a missing file, results larger than `--memory` that ended as if complete, and several crashes.

## Changed

- Columns without an alias are named as in DuckDB: `sum(x)` and `count_star()`, before `sum` and `count`. Give an alias to columns that a program reads by name.
- Where several things in a query have the same name, `ORDER BY`, `GROUP BY`, `QUALIFY` and `HAVING` take the one that DuckDB takes.
- Tables of several files with at most 100,000 rows return them in insertion order without `ORDER BY`.
- `NATURAL JOIN` and `USING` refuse a name that one side has twice. `ALTER TABLE` refuses a path `b.c` where a column is itself named `"b.c"`.
- A cast that makes two keys of a map equal fails. `TRY_CAST` gives `NULL`.
- `TIMESTAMP` cast to `TIMETZ` is in UTC, as in DuckDB.
- `read_csv('')`, `read_parquet('')` and `read_json('')` fail instead of listing the whole file system.

Differences from DuckDB that remain are listed in the [SQL reference](https://github.com/nicosuave/iceblood/blob/main/docs/sql.md).
