# Benchmark methodology

How the published numbers were measured, by setup. Each report names its build, engine versions and date, and lists where iceblood is slower.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Local Parquet, laptop](#local-parquet-laptop) | [TPC-H SF100](local-parquet.md), [TPC-H SF10](tpch-sf10-local.md), [ClickBench](clickbench.md) | Local Parquet files | Apple M5 Pro, 18 threads, 64 GB |
| [Iceberg on R2](#iceberg-on-r2) | [TPC-H SF10](tpch-sf10.md), [TPC-DS SF10](tpcds-sf10.md), [TPC-H SF100](tpch-sf100.md), [TPC-DS SF100](tpcds-sf100.md) | Iceberg tables in Cloudflare R2 over HTTPS | 64-core ARM, 16 cores and 32 GB (SF10) or 64 GB (SF100) per engine |

## Engine versions

| Engine | Version | Reports |
|---|---|---|
| iceblood | 0.4.1 (b17272ae), a public release | All |
| DuckDB | 2.0.1 (8d78114e90) | All |
| ClickHouse | 26.12.11.7, on ClickBench as a server and as `clickhouse-local` | ClickBench |
| Quixote | 0.6.0, from source (61c1107c) and from PyPI | TPC-H SF100, TPC-H SF10, ClickBench |
| Polars | 2.2.0 | TPC-H SF100, TPC-H SF10, R2 |
| DataFusion | 56.0.0, Python package | All |
| blood_sql | 0.1.0 at [adf9c346](https://github.com/pauldix/blood_sql) | TPC-H SF100, TPC-H SF10, ClickBench |
| Pivot | [0.1.2](https://github.com/pivotlake/pivot) (5ea1eb68), on the laptop built from source for macOS without profile-guided optimization, as its authors have no macOS release | All |
| Lakeserve | [0.2.1](https://github.com/contrastdata/lakeserve), on the laptop its macOS release | All |

iceblood's versions are releases or commits of this repository.

## Rules for every setup

- **SQL through the planner**: iceblood and the engines in rows without a remark start from SQL text, the same for all except where a setup says otherwise. No query has a hand-written plan or special handling in iceblood. Rows with hand-written plans of other engines are labeled.
- **Same data**: all engines of a table read the same files, unless the report is about different sources.
- **Speedup** is the geometric mean over the queries of the other engine's time divided by iceblood's. Below 1x iceblood is slower.
- **Cold, first run**: a new process. Files are in the operating system's page cache, or in the object store.
- **Warm**: the query is repeated in the same process, except for `clickhouse-local` and blood_sql in the laptop reports.
- **Queries that an engine can't run** are listed. A geometric mean covers the queries that all engines of its table run.

## What favors iceblood

- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, and uses more memory for it. DuckDB and ClickHouse, as configured here, cache file contents as stored; on local files, the other engines except Pivot and Lakeserve, which also keep decompressed pages, read them again from the page cache. The local reports have a row without the data cache.
- **Tuning**: iceblood was developed against an S3 simulator and these query sets. The other engines run with their defaults and the settings listed below.
- **Output**: on local files, iceblood prints CSV from a native process, while Quixote, Polars and DuckDB build Arrow tables in Python.
- **A process per query**: in the laptop reports, `clickhouse-local` and blood_sql start a new process for each query, the others run all queries in one.

## What favors the other engines

- **Opening tables**: on local files, `CREATE VIEW` isn't part of the other engines' warm times. iceblood opens its tables inside the query, so its times always include it. On R2 opening is timed apart for every engine.
- **Threads**: on R2, DuckDB and ClickHouse get four threads per core, because they are mostly faster with them.
- **Memory**: on R2, Polars and DataFusion run without a memory limit.
- **Checking for changes**: on R2, iceblood asks in every query whether each table has changed, the store at SF10 and the catalog at SF100, and returns the result only once it is confirmed unchanged. Pivot refreshes its tables in the background, every 30 seconds by default, so its warm times include no such request.
- **Opened scans**: Quixote's SQL row in the laptop reports reads the files' footers before the timer starts.
- **Hand-written plans** of Quixote and Polars skip SQL parsing and optimization.

## Local Parquet, laptop

[Quixote](https://quixote.sh)'s own benchmark suite with iceblood, Pivot, Lakeserve, blood_sql, a ClickHouse server and settings for DataFusion added. The suite is that of version 0.6.0. The other engines' settings and queries, and Quixote itself, are unchanged.

| Parameter | Value |
|---|---|
| Machine | Apple M5 Pro laptop (Mac17,9), 18 cores, 64 GB, macOS 27.2.1, on AC power, lid closed. CPU clocks weren't recorded |
| TPC-H SF100 | 600 million lineitem rows; 24.3 GB of Parquet, one file per table, written by DuckDB 2.0.1: Zstandard, 65,536 rows per row group, no page index |
| TPC-H SF10 | 60 million lineitem rows, from the same generator |
| ClickBench | 99,997,497 rows; ClickHouse's official 100-file Parquet set, converted once by the suite with PyArrow 26.0.0 (text as UTF-8, real dates and timestamps): 10.9 GB, Zstandard, 250,000 rows per row group, no page index |
| Runs, first run | ClickBench and TPC-H SF100: per round, each query three times, each in a new process, including opening the table. Reported: the median of the rounds' medians |
| Runs, warm | Per round, each query once untimed and three times timed. Reported: the median of the three rounds' medians |
| Processes, warm | One per engine and round for all queries. **`clickhouse-local` and blood_sql get a new process for each query**, which also makes the untimed run |
| Rounds | 3, on TPC-H SF100 a fourth for the rows whose totals differed by more than 5%. Round 2 has the engine order of round 1 backwards; round 3 starts a third of the way into it |
| Cooldown | Before every engine: at least 60 seconds without load, then until the GPU sensor reads 45 °C or less, for at most 20 minutes, and five minutes without keyboard or trackpad input. In an earlier series, engines that started on a warm laptop were about 20% slower |
| Caches | Before every engine in every round, a script drops the Parquet files from memory (`msync` with `MS_INVALIDATE`), reads them again in order, and waits 15 seconds. Where macOS keeps the pages of a file changes scan times: in the worst state seen, single iceblood queries were up to 24% slower. In the series before, without the reload, the other engines' totals on TPC-H were within 1.5% of these. The reload changes totals on ClickBench by 2% or less |
| Time | iceblood: planning, execution and writing CSV to `/dev/null`, as it reports them itself. blood_sql: up to the complete result, by its own `--timing`, without printing it. Python packages: the call, up to a finished Arrow table, timed by the suite. Pivot and Lakeserve are servers on the same machine, asked over PostgreSQL's protocol and Spark Connect: the client's time up to the complete result |
| Results | Every query of every engine is checked in every round against DuckDB 2.0.1 on the same files. All were correct. Lakeserve's Q28 of ClickBench is checked against DuckDB's answer under Java's rule for patterns, where a dot matches no carriage return: 5 of 100 million rows fall into other groups |

| Engine | Build | Settings (18 threads for all) | Kept in memory between queries |
|---|---|---|---|
| iceblood | Release build of the tagged commit for macOS ARM64 | `--workers 18 --without join-cache`: by default it keeps the hash tables of joins over Iceberg tables between queries, which the suite doesn't allow | File contents and decompressed pages, up to a quarter of the memory; footers |
| iceblood, no data cache | The same | The same, and `--cache-memory 0` | Footers |
| Quixote, hand-written plans | From source, `-O2` | One runtime for all queries. Defaults: 8 I/O threads, 55 GB memory limit, 13.7 GB per query, no spilling | See its suite |
| Quixote, SQL | The same | The same, over opened scans: footers are read before the timer starts | Footers |
| Quixote, SQL, PyPI package | PyPI, `quixote-engine` 0.6.0 | As the row above. The README shows the faster build | Footers |
| Polars, hand-written plans | PyPI | `collect()` with the engine `auto` | See Quixote's suite |
| DuckDB | PyPI | Default memory limit. The metadata cache row sets `parquet_metadata_cache = true` | Footers, with the metadata cache |
| blood_sql | Built for macOS ARM64 with Blood 0.0.21, without two `mallopt` calls that macOS lacks | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`, no memory limit | Nothing between queries |
| Pivot | Rust release build of 0.1.2 for macOS ARM64, without profile-guided optimization, which its authors' Linux releases have, so it may be slower than one of those. It reads with blocking calls there, on Linux through io_uring | `workers: 18`, `compact: false`, so that it reads the same files; otherwise defaults, with a buffer pool of 80% of the memory. `_RJEM_MALLOC_CONF=background_thread:false`, as jemalloc's background thread doesn't start on macOS | Compressed and decompressed pages, and query plans. With `PIVOT_DECOMPRESSED_CACHE=false` compressed pages and plans |
| Lakeserve | Official release | `execution.default_parallelism=18`, `memory.fraction=0.85`, `memory.query_fraction=1`, `lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`. The row that keeps join tables has `lakeserve.reuse.rows=false` instead of `lakeserve.reuse.enabled=false` | Decompressed pages, except in the row without the data cache |
| DataFusion | PyPI | Defaults, with `target_partitions` and `TOKIO_WORKER_THREADS` at 18. Filter pushdown, a row of the suite, sets `pushdown_filters` and a metadata cache of 4 GB. Filter pushdown and reordering, our addition, sets `pushdown_filters` and `reorder_filters` | Not examined |
| ClickHouse, server | Official release | As `clickhouse-local`, otherwise default. One process for all queries of a round, started with an empty state folder. Its times are from `system.query_log` | Footers, schemas, row counts, sizes of earlier hash tables and compiled expressions, but no file data and no results |
| ClickHouse, `clickhouse-local` | The same | `max_threads = 18, use_query_condition_cache = 0`, default memory limit. Its times are in whole milliseconds | Footers, schemas, row counts and join sizes, between the runs of one query |

blood_sql reads the files instead of mapping them. Mapping is its default and takes the same time on Linux, by its author's measurements. On macOS it is much slower: 41.5 s instead of 21.8 s on TPC-H SF100, and 9.53 s instead of 8.90 s on ClickBench.

The other engines' rows of a table are from one session, in which they took turns, except ClickHouse's of ClickBench, warm: they were measured later the same day, 15:41 to 16:01 UTC; the others 06:53 to 09:37.

In the first run of TPC-H SF100, iceblood 0.4.1 took turns with the other engines. It was released after the sessions of the other tables. There its rows were measured afterwards, 21:10 UTC to 00:26 UTC the next day, in at least three rounds with the same procedure, and Pivot ran again beside it as a check. The rule was set before: the rows count only if Pivot's times are within 3% of the first session's by the geometric mean, 5% on TPC-H SF100, where its totals vary more; otherwise all engines are measured again. In the first run of ClickBench, Pivot without decompressed pages decides, because its times with them varied by 29% in the first session. Each report states the differences. The tables show Pivot's times from the first session.

Lakeserve's condition cache remembers which blocks of 8,192 rows a filter matched nowhere, so that a repeated query skips them. That is part of a result, which the suite doesn't allow to be kept. ClickHouse's query condition cache does the same and is off as well.  Pivot has no such cache. DataFusion's filter pushdown and reordering are the settings of `clickbench_pushdown` in its own `benchmarks/bench.sh`, which has no such row for TPC-H.

TPC-H uses the suite's SQL text for iceblood and Quixote, and DuckDB's built-in text for DuckDB and DataFusion. ClickBench uses the suite's SQL for all, with ClickHouse's names for a few functions. Quixote has no hand-written plans for ClickBench.

In Quixote's repository, with the runner for iceblood added:

```sh
uv run --no-sync python benchmarks/tpch/generate.py                                # TPC-H SF100
uv run --no-sync python benchmarks/clickbench/prepare.py                           # ClickBench
uv run --no-sync python benchmarks/tpch/suite.py --condition warm-session --data-dir build/tpch-data/sf100 \
  --out-dir OUT --engines ENGINE --threads 18 --runs 3 --lock LOCKFILE
uv run --no-sync python benchmarks/clickbench/suite.py --condition warm-session --data-dir build/clickbench-data/partitioned \
  --out-dir OUT --engines ENGINE --threads 18 --runs 3 --lock LOCKFILE
```


`ENGINE` is `iceblood`, `iceblood-no-data-cache`, `quixote` (hand-written plans), `quixote-sql-open`, `polars`, `duckdb`, `duckdb-metadata-cache`, `blood-sql`, `clickhouse-local`, `pivot`, `pivot-no-data-cache`, `lakeserve`, `lakeserve-no-data-cache` or `lakeserve-join-reuse`. The runner starts iceblood as:

```sh
iceblood --no-init --mode csv --workers 18 --without join-cache --temp DIR [--cache-memory 0]
```

## Iceberg on R2

| Parameter | SF10 | SF100 |
|---|---|---|
| Date | 2026-12-29 | 2026-12-30 |
| Machine | 64 ARM cores. Every engine is pinned to the same 16 | The same |
| Store | A private Cloudflare R2 bucket over HTTPS. Median time to the first byte 66 to 77 ms; 3.6 to 20 Gbit/s over 256 connections | The same bucket. Median time to the first byte 339 and 367 ms in round 1, 62 to 116 ms in rounds 2 and 3; 4.4 to 17.7 Gbit/s |
| Parquet | 2.33 GB for TPC-H, 2.74 GB for TPC-DS | 24.0 GB for TPC-H in 183 objects, 26.3 GB for TPC-DS in 191 |
| Access | By path, except Pivot, which needs a catalog | One REST catalog for all engines that read Iceberg |
| Memory limit | 32 GB, 8 GB of data cache | 64 GB, 16 GB of data cache. A process is stopped above 100 GB, or after 10 minutes |

Both series:

| Parameter | Value |
|---|---|
| Tables | Iceberg, the same for every engine: one snapshot per table, no deletes, no partitions |
| Opening | Each query gets a new process, which opens only the tables that the query uses. That time is measured apart; the reports list the cold times with it too |
| Cold | The first query of the process |
| Warm | The next runs in the same process: three for engines that keep data between runs, one for iceblood without its data cache, Polars and DataFusion, which download the data again |
| Rounds | 3. The engines take turns within each query, and the one that starts changes with the query and the round. A query that fails in round 1 isn't repeated |
| Reported | Medians over the 3 cold runs and over all warm runs |
| Received data | What the network interface received during the process |
| Results | Compared with DuckDB's on the same data |
| Queries | The threshold of TPC-H Q11 is 0.000001 at SF100, the specification's 0.0001 divided by the scale factor |

No engine keeps anything on disk from one process to the next.

| Engine | Reads | Threads | Memory |
|---|---|---:|---|
| iceblood | Iceberg: SF10 `iceberg_scan` of the metadata file, SF100 the catalog | 16 | The limit, the data cache included |
| iceblood, no data cache | The same | 16 | The limit |
| DuckDB | Iceberg: SF10 `iceberg_scan`, SF100 the catalog | 64 | The limit, its cache included |
| DuckDB, Parquet files | The tables' Parquet files, with `enable_http_metadata_cache` and `parquet_metadata_cache` | 64 | The limit, its cache included |
| Pivot | Iceberg, through the catalog | 16 | The limit and the size of the data cache, where it has such settings |
| Lakeserve | Iceberg: SF10 by path, SF100 the catalog; reuse of results off | 16 | A block cache on local disk of the data cache's size; the limit where it has such a setting |
| Polars | Iceberg (`scan_iceberg`, native reader), at SF100 through the catalog with PyIceberg; the hand-written plans of Quixote's suite for TPC-H, the SQL text for TPC-DS | 16 | No limit |
| DataFusion | The tables' Parquet files | 16 | No limit |
| DataFusion, filter pushdown | The same, with `pushdown_filters` and `reorder_filters` | 16 | No limit |

- **Catalog**: it runs on the same machine, outside the 16 cores, keeps the tables' metadata JSON in memory and answers with an ETag. Manifests and data come from R2. Because SF10 mostly went without it, the warm times of the two scales don't show how an engine scales.
- **Requests when warm, SF100**: in a test of four queries, iceblood and DuckDB asked the catalog for every query and got "not modified". Polars loads the metadata once or for every run, depending on the suite. Pivot and Lakeserve asked once, before the warm runs. A catalog further away adds its round trip for the engines that ask every time.
- **Opening**: through the catalog it takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata. The rows on Parquet files read the footers while opening the tables, so their cold times without opening leave that out.
- **Pivot fails 41 of the 99 TPC-DS queries at SF10**: cross products (Q9, Q23, Q28, Q61, Q77, Q88, Q90), rollups (Q18, Q22, Q67, Q70, Q86), window averages (Q47, Q53, Q57, Q63, Q89), NULLs in columns it declares non-nullable (Q20, Q40, Q56, Q66, Q98), `concat` (Q5, Q80, Q84), joins without an equality condition (Q14, Q38, Q87), mark joins (Q10, Q35), `count(DISTINCT)` in this form (Q16, Q94), `stddev_samp` (Q17, Q39), full joins (Q51, Q97), grouping by a floating-point column (Q36, Q49), range semi and right joins (Q8, Q41), and a table name that it doesn't resolve (Q95). **At SF100 it fails 40**: the same, but the NULLs stop Q29, Q40, Q66 and Q76.
- **DataFusion** with its default settings reached the limit of 10 minutes in TPC-DS Q72 at SF100.
- **Answers**: iceblood, DuckDB on the Parquet files and Pivot give DuckDB's answer on every query that they run. DataFusion and Polars return fewer decimal digits in some (TPC-H Q1 and Q8; TPC-DS Q7, Q9, Q18, Q26 to Q28, Q58, Q59, Q61, Q66, Q83, Q85, Q90 and Q98). In TPC-DS Q49, and at SF10 in Q78, Polars, DataFusion and Lakeserve differ in one value. Lakeserve's last digits differ in Q66, and it sorts NULL first, as Spark does, which changes Q12, and at SF100 also Q43, Q45, Q50 and Q63. Where a query leaves the order of equal rows open, any order counts as right.
- **ClickHouse** isn't shown. It was measured in both series with 26.12.11.7, and a newer release has come out since. Its runs are in [the record](https://github.com/nicosuave/iceblood/tree/main/tests/benchmark/r2).
- **Quixote, blood_sql and ZeroDuck** aren't included. Quixote 0.7.0 takes `s3://` and `https://` addresses for local paths and has no client for object stores, blood_sql reads local files only, and ZeroDuck supports neither Iceberg nor object stores.
- The tables are made by [remote.py](../../tests/benchmark/remote.py) from [the record of every run](https://github.com/nicosuave/iceblood/tree/main/tests/benchmark/r2).
