# DuckDB Iceberg: every speedup since June 2026, checked by running

*Written on 23 December 2026. What iceblood does about each technique is kept up to date in [the list](../research.md).*

We went through 739 pull requests and 189 issues of DuckDB's Iceberg extension from the last six months, open ones
included, and the titles of about 4,300 pull requests of DuckDB, of which we read those about Parquet, planning and
remote reads, with those of its httpfs and Avro extensions. An [earlier review](duckdb.md) read much of the same code.
This one asked each question of both engines: 73 queries on one Iceberg table of 20 files and 4 million rows that hardly
compress, plus writes, deletes and partition edge cases. The script is
[tests/file-skipping](../../tests/file-skipping/README.md).

**The outcome:** most of it is built, and iceblood read more than DuckDB 2.0.1 in three of the 73 queries. What is
missing is mostly about skipping files, and DuckDB lacks most of that too. We also found that iceblood lost rows in one
kind of partition, which is fixed.

Numbers are for iceblood at commit ad9d70b and DuckDB 2.0.1 with its Iceberg extension, on local files with 4 cores. MB
is what was read of data files. Times are single runs. Nothing here was timed over a network.

## Missing, by what it should save on remote tables

The order is our judgement: how much less would be read, and how common such queries are.

| # | What | iceblood today | DuckDB 2.0.1 | DuckDB's work on it |
|---|---|---|---|---|
| 1 | `MIN` and `MAX` of a column, also under a filter | 19 to 26 MB: the column in all 20 files | The same | Asked for in [1176](https://github.com/duckdb/duckdb-iceberg/issues/1176). [1173](https://github.com/duckdb/duckdb-iceberg/pull/1173) was closed unmerged |
| 2 | `x IS NOT NULL` where no value is null | 21 MB for `count(*)`, 53 MB for a sum of another column, which needs 32 | The same | [1833](https://github.com/duckdb/duckdb-iceberg/issues/1833), open |
| 3 | `x IS NULL OR d = 3` where no `x` is null | 22 MB, all 20 files; one is enough | 53 MB | [1833](https://github.com/duckdb/duckdb-iceberg/issues/1833), open |
| 4 | The first groups by key: `GROUP BY x ORDER BY x LIMIT 10` | Every group was made; now only the first ones (L24) | 21 MB, every group is made | Merged after 2.0.1: [28809](https://github.com/duckdb/duckdb/pull/28809) |
| 5 | Several days: `ts::DATE IN (a, b)` | 18.5 MB, 16 files between the two days; 2 are enough | 52 MB | None found |
| 6 | Functions that keep a range: `coalesce(x, 0) < 10`, `greatest(x, 5) < 10`, `round(x / c) = 3` | 20.9, 20.9 and 24.0 MB | **0.5, 3.0 and 5.6 MB** | In 2.0.1 |
| 7 | Reuse of a table's metadata from the catalog when nothing changed (`If-None-Match`) | One full `LoadTable` a table for each process | Asks with the ETag | In 2.0.1: [1724](https://github.com/duckdb/duckdb-iceberg/pull/1724). [1841](https://github.com/duckdb/duckdb-iceberg/pull/1841), open, renews keys that ran out |
| 8 | Comparison of two columns by their bounds: `x < z` | 42 MB, no file skipped | 74 MB | [24805](https://github.com/duckdb/duckdb/pull/24805), for its own tables. After 2.0.1, Parquet scans compare before they read other columns: [30369](https://github.com/duckdb/duckdb/pull/30369) |
| 9 | Row comparison: `(ts, x) > (a, b)` | 42 MB, 600 to 780 ms | 72 MB, 33 to 46 ms | None found |
| 10 | Filter columns that a partition decides, inside `abs`, `CASE`, `IF`, a cast to text or `IS NOT DISTINCT FROM` | Opens all 20 files, though it then reads 1.6 MB from one | Up to 32 MB | None found |
| 11 | Parsed manifests and delete indexes kept between queries | Only their bytes are kept | Kept | [1741](https://github.com/duckdb/duckdb-iceberg/pull/1741), [1737](https://github.com/duckdb/duckdb-iceberg/pull/1737) |
| 12 | Bloom filters in the files we write, by `write.parquet.bloom-filter-enabled.column.<name>` | The property is ignored | Ignored for Iceberg | [1031](https://github.com/duckdb/duckdb-iceberg/issues/1031), open. Plain Parquet: [28038](https://github.com/duckdb/duckdb/pull/28038) |
| 13 | `DELETE` and `UPDATE` that drop whole files without looking at rows | The file goes, but its rows are listed first: 12 ms for 200,000 | Not run | [1990](https://github.com/duckdb/duckdb-iceberg/pull/1990) and [1260](https://github.com/duckdb/duckdb-iceberg/issues/1260), both open |
| 14 | Row groups skipped by the pair of join keys | Each key on its own | As here | Merged after 2.0.1: [30206](https://github.com/duckdb/duckdb/pull/30206), [30163](https://github.com/duckdb/duckdb/pull/30163) |
| 15 | The catalog plans the scan | No | Yes | [1204](https://github.com/duckdb/duckdb-iceberg/pull/1204), [1375](https://github.com/duckdb/duckdb-iceberg/pull/1375) |
| 16 | Server addresses with small network packets are passed over | No | No | [httpfs 555](https://github.com/duckdb/duckdb-httpfs/pull/555), open. Its author saw S3 give 13 of 113 connections packets a sixth of the size |

### How to do the first five

- **1, `MIN` and `MAX`.** Iceberg's bounds may be wider than the values, so they can't be the answer. They can choose the
  files: `ORDER BY x LIMIT 1` already opens one file here, by the bar in rows L2 and L3 of the list. `MIN` and `MAX` over a
  scan are that query with nulls left out. This stays right with deletes and under filters, where DuckDB's closed attempt
  had to give up. `arg_max(y, x)`, which takes 290 ms against DuckDB's 40, is the same query with one more column. It must
  ignore ties and nulls as the aggregate does.
- **2 and 3, nulls.** A file has none when its null count is 0 beside bounds, or when the column is required. Then `IS NOT
  NULL` is proven, as other filters are (P7), and an `IS NULL` branch of an `OR` can't match. Null counts of old writers
  can't be trusted (B7).
- **4, first groups.** With a limit of n, a row can't matter once n smaller keys were seen. DuckDB drops such rows before
  they are grouped. Here the bar could also skip files. It must not be used with `HAVING`, with grouping sets, or when the
  order starts with an aggregate.
- **5, several days.** Each day is a range, and the scan takes sets of ranges already (P3).

### Processor time

These read no more than DuckDB but take longer. Each is one run, so only the large gaps mean something.

| Query | iceblood | DuckDB |
|---|---|---|
| `(ts, x) > (a, b)` | 776 ms | 46 ms |
| `arg_max(y, x)` | 298 ms | 44 ms |
| `d::VARCHAR = '3'` | 202 ms | 14 ms |
| `strftime(ts, '%Y-%m-%d') = '2026-01-05'` | 295 ms | 107 ms |
| `x::VARCHAR = '5'` | 234 ms | 77 ms |
| `upper(s) = 'ABC'` | 440 ms | 219 ms |
| `row_number() OVER (PARTITION BY d ORDER BY x DESC) = 1` | 90 ms | 40 ms |

## Rows that were lost: fixed

`truncate(10, k)` of the smallest integer doesn't fit an integer. Iceberg's writers let it wrap round, so −2147483648 is
filed under **2**147483646. iceblood took such a partition to hold large numbers and skipped it for `k < 0`. The rows were
missing from the answer without an error. DuckDB had the same fault
([1837](https://github.com/duckdb/duckdb-iceberg/issues/1837)) and has fixed it after 2.0.1
([1916](https://github.com/duckdb/duckdb-iceberg/pull/1916)). Our list said that iceblood was right, by reading the code.

It takes a table partitioned by `truncate` of an integer, a width that isn't a power of two, and a value less than one width
above the smallest integer. Of about 2,700 filters on such tables, written by PyIceberg and by iceblood, 384 gave wrong counts
before the fix and none after it. iceblood also wrote these partition values unwrapped, unlike other writers. It now writes
what Java writes.

## Built already, and checked by running

- **Counts.** `count(*)`, also with deletion vectors, `count(y)` and `DISTINCT` of a partition column read no data. DuckDB's
  version for deletion vectors is open ([1852](https://github.com/duckdb/duckdb-iceberg/pull/1852)); for `count(y)` it reads
  32 MB.
- **Filters that a partition proves** aren't read or tested again. Open in DuckDB
  ([1855](https://github.com/duckdb/duckdb-iceberg/issues/1855)).
- **Dates.** `year(ts) = 2026 AND month(ts) = 1 AND day(ts) = 5` and `ts + INTERVAL 1 DAY < t` open one file and read 2.6 MB.
  DuckDB opens all 20 and reads 52.
- **Numbers of other types.** `x::DOUBLE < 100`, `x < 1e6` and `x / 2 < 100` open one file, where DuckDB opens 20.
- **Join keys.** A join or `EXISTS` with a small table opens the files that have its keys. For one `EXISTS` with a filter
  inside, DuckDB reads 187 MB and iceblood 0.3.
- **Long `IN` lists with many deletes.** 600 values, 3,000 files and 10 vectors take 60 ms, `BETWEEN` 55. The reporter of
  [1654](https://github.com/duckdb/duckdb-iceberg/issues/1654), open, had 95 s with 800 vectors.
- **`LIMIT`.** 10 rows cost 2.8 MB against 150. Only the first manifests are read
  ([1369](https://github.com/duckdb/duckdb-iceberg/issues/1369), open).
- **Strict ranges at a partition's edge** open only the partitions that they need when files have no statistics
  ([1861](https://github.com/duckdb/duckdb-iceberg/pull/1861), open).
- **Commits** don't read old manifests unless they merge small ones
  ([1848](https://github.com/duckdb/duckdb-iceberg/pull/1848), open). A statement's deletion vectors go in one file, uploads run
  side by side, and `DELETE` without a filter only touches metadata: 4 million rows in 5 ms.
- **Bounds inside structs**: `s.a > 100500` and `s.b.c < 50` skip the other file.
- **By reading only:** table metadata in one request without a `HEAD`, parallel manifests and delete files, distinct counts from
  statistics files, and writing those files.

## Left out on purpose

- **Iceberg V4**, which DuckDB reads since December: the format isn't settled (I16).
- **Settings for memory accounting** ([1981](https://github.com/duckdb/duckdb-iceberg/pull/1981) and its follow-ups): they repair
  how DuckDB's own buffer manager counts Iceberg's metadata.
- **Work for machines with 96 cores and more**, such as scans that stay near their memory
  ([28865](https://github.com/duckdb/duckdb/pull/28865)). We can't measure it here.
- **Faster Parquet decoding** ([29515](https://github.com/duckdb/duckdb/pull/29515),
  [30012](https://github.com/duckdb/duckdb/pull/30012), [30072](https://github.com/duckdb/duckdb/pull/30072),
  [30112](https://github.com/duckdb/duckdb/pull/30112)): read, but not compared with our decoder.

## Not checked

The times say nothing about a network. We didn't read all of DuckDB's 3,771 merged pull requests, only their titles and about
100 texts. We didn't run DuckDB's development version, so where a change came after 2.0.1 the effect is what its author reports.
