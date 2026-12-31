| System | Download |
|---|---|
| macOS 15 or newer, Apple Silicon | `macos-arm64.tar.gz` |
| Debian 12, Ubuntu 22.04 or newer | `.deb`: `sudo apt install ./iceblood_*.deb` |
| Fedora, RHEL 9 or newer | `.rpm`: `sudo dnf install ./iceblood-*.rpm` |
| Other Linux with glibc 2.34 or newer | `linux-x86_64.tar.gz`, `linux-arm64.tar.gz` |
| Windows, x86-64 | `windows-x86_64.zip` |
| [Notebook](https://github.com/nicosuave/iceblood/blob/main/docs/notebook.md), macOS 15 or newer, Apple Silicon | `notebook-…-macos-arm64.zip` |
| Notebook, Windows, x86-64 | `notebook-…-windows-x86_64.zip` |

The archives and Linux packages include the [ADBC driver](https://github.com/nicosuave/iceblood/blob/main/docs/server.md#adbc-driver) for Python, Go, Rust, R and C/C++: `libadbc_driver_iceblood.so`, `.dylib` on macOS, `adbc_driver_iceblood.dll` on Windows.

x86-64 processors need AVX2. Every file has its SHA-256 in a file of the same name with `.sha256` after it.

The macOS command isn't notarized by Apple, unlike the notebook's app, so macOS refuses to open it when a browser downloaded it.

[Getting started](https://github.com/nicosuave/iceblood/blob/main/docs/getting-started.md) · [Documentation](https://iceblood.org)

## New

- **[Materialized views](https://github.com/nicosuave/iceblood/blob/main/docs/tables.md#materialized-views)**: `CREATE MATERIALIZED VIEW` stores a query's rows in an Iceberg table, and `REFRESH` updates only the rows or groups that changed since the last one, over joins, `GROUP BY`, `UNNEST`, `UNION ALL` and windows. A view whose sources changed answers from its query, unless it has a `GRACE PERIOD`. After changes to 1% of 6 million rows in 1.5 million groups, a refresh takes 0.02 s instead of 0.21.
- **[Attach a running server](https://github.com/nicosuave/iceblood/blob/main/docs/storage.md#attached-iceblood-servers)**: `ATTACH 'https://host' AS prod (TYPE iceblood)` makes the tables of an `iceblood serve` part of any session. Queries over them alone run there. Queries that mix them with local tables or files send filters, joins, groupings and join keys to the server. `INSERT`, `CREATE TABLE AS`, `COPY` and `MERGE` upload local rows.
- **[Excel](https://github.com/nicosuave/iceblood/blob/main/docs/xlsx.md) and [XML](https://github.com/nicosuave/iceblood/blob/main/docs/xml.md)**: `read_xlsx` and `read_xml`, and `FROM 'file.xlsx'` or `'file.xml'`, from local disk, object stores and HTTPS.
- **[ADBC driver](https://github.com/nicosuave/iceblood/blob/main/docs/server.md#adbc-driver) in the downloads**, for Python, Go, Rust, R and C/C++. Without `uri` it runs the engine in the client's process. With `uri` it connects to a server and can join its tables with local ones. It loads tables (bulk ingestion), binds several rows at once, and passes the ADBC Driver Foundry's validation suite.
- **`iceblood serve --query-timeout`** and **`--max-result`** limit how long a statement runs and how much it returns.
- **DuckDB's Iceberg calls**: `CALL iceberg_rewrite_data_files(..)`, `iceberg_expire_snapshots`, `iceberg_rollback_to_snapshot`, and table functions such as `iceberg_metadata`, `iceberg_files`, `iceberg_history`, `iceberg_partitions` and `iceberg_column_stats`.
- **Row groups and dictionaries**: tables follow `write.parquet.row-group-limit` and `write.parquet.row-group-size`, and dictionaries can hold more than 65,536 values with `write.parquet.dict-size-bytes`, or `dictionary_size_limit` in `COPY`.
- **Macros as lambdas**: `list_transform(l, my_macro)`, and macros that return a lambda.
- **`read_csv` and `read_json`** take `columns` as a `MAP` or a list too, which keeps their order.
- `iceberg_scan(..)` passes on `filename`, `file_row_number`, `_row_id` and `_last_updated_sequence_number`. `json_each` and `json_tree` have `rowid`. `hash()` takes `VARIANT`.

## Faster

- **The command for Linux x86-64** is optimized with a profile of a training run: TPC-H and TPC-DS at scale factor 1 take 5 to 10% less time than with 0.4.2 (4 cores).
- **`UPDATE` and `rewrite_data_files`** copy columns that don't change without decoding them. `UPDATE .. SET` of one column in 20 million rows takes 0.49 s instead of 1.00, compaction 0.45 instead of 0.67.
- **Small `INSERT`s** no longer slow down with a table's history: about 1 ms each after 1,500 commits to a local folder instead of 7, and 0.7 ms instead of 15 within a transaction.
- **Writes into many partitions**: `COPY` of 3 million rows into 2,526 partitions takes 0.18 s instead of 0.32 (36 cores).
- **Grouped results** go to the files of `COPY`, `CREATE TABLE AS` and `INSERT` while groups are merged, and overwriting existing files streams too.
- **Large row groups** that several workers share decode each dictionary once. An equality on text takes 24 ms instead of 69 (5 million rows in one row group, 4 cores).
- **Unpivots written by hand**, as `CASE slot WHEN 0 THEN a ..` over a cross join, group each column on its own over one scan. 21 columns of 20 million rows take 0.75 s instead of over 20.
- **`COUNT(DISTINCT x)`** without `GROUP BY` over numbers and dates, and `GROUP BY` of long texts.
- **Queries over object stores** with 16 or more workers: read-ahead is decoded by whichever worker is idle.
- **Recursive queries** compute less in each turn: 10,000 short turns take 0.50 s instead of 1.19. `WITH` queries that read the outer row are bound once for all their readers. Filters that can fail move below `UNNEST` of constant lists.
- **Joins on sums over several tables**, such as `a.x + b.y = c.z + d.w`, are hash joins: a search over five small tables takes 16 ms instead of 10.3 s.
- **Filters on `filename`** open only the files that they name. For CSV and JSON this also holds for expressions over `filename` and Hive partitions.
- **Memory**: tables between the steps of a query are freed once their last reader is done, and text functions over many different strings no longer cache each result. `--memory` holds in more queries, with 64 workers too.

## Changed

- **Iceberg data files whose types don't fit the table's** are refused, for example a `DECIMAL(18,2)` in a `BIGINT` column. They were read as wrong values.
- **`--workers`** is at most 64 by default. More have to be asked for.
- **`iceblood serve`** no longer reads its own program from disk when it starts, which 0.4.2 did. The first queries after a start with a cold page cache can take up to 0.1 s longer.
- **`--engine-memory`** is three times the machine's memory by default. With the old default, a query could end with "the engine that ran the query crashed" while memory was left.

## Fixed

- **Recursive queries** whose step joins a subquery that depends on the recursion's rows could return rows of the first turn in later ones. All earlier versions do.
- **`LEFT JOIN`s on an `OR` of equalities**, such as `a.k = b.k1 OR a.k = b.k2`, could return wrong rows when `b` was a larger CTE or subquery held in memory and its rows had many matches. 0.4.2 does.
- **Partitions by `truncate(W, x)`** of `DECIMAL`s of more than 18 digits: a few negative values, whose truncated value takes a byte more than they do, such as `-2361183241434822606847`, were filed under a positive partition value, so other engines skip those rows when they filter by `x`. `INSERT OVERWRITE t SELECT * FROM t` corrects a table, `rewrite_data_files` doesn't. Manifests of tables partitioned by `truncate` of a `FIXED` column were malformed.
- **Filters on shredded `VARIANT` fields** that also accept `NULL` could skip files and row groups with matching rows.
- `DECIMAL` sums over sliding windows and `MEDIAN` of `DECIMAL(38, s)` could overflow in between. Conditions that can fail, such as casts, no longer fail for rows that the other side of a join leaves out.
- **Python**: `arrow()` after `fetchone()` lost the rest of the batch.
- **S3-compatible stores** that return `Content-Encoding: aws-chunked`, such as SeaweedFS for files of Trino and Spark, can be read.
- **`iceblood-wasm`** stopped with "memory access out of bounds" on nested queries.
- `CREATE TABLE temp.main.x` made a permanent table.
