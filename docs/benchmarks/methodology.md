# Benchmark methodology

How the published numbers were measured, by setup. Each report names its build, engine versions and date, and lists where iceblood is slower.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Local Parquet, laptop](#local-parquet-laptop) | [TPC-H SF100](local-parquet.md), [TPC-H SF10](tpch-sf10-local.md), [ClickBench](clickbench.md) | Local Parquet files | Apple M5 Pro, 18 threads, 64 GB |
| [Iceberg on R2](#iceberg-on-r2) | [TPC-H SF10](tpch-sf10.md), [TPC-DS SF10](tpcds-sf10.md), [TPC-H SF100](tpch-sf100.md), [TPC-DS SF100](tpcds-sf100.md) | Iceberg tables in Cloudflare R2 over HTTPS | 64-core ARM, 16 cores and 32 GB (SF10) or 64 GB (SF100) per engine |

## Engine versions

| Engine | Version | Reports |
|---|---|---|
| iceblood | 0.4.2 (669ff66e), a public release | All |
| DuckDB | 2.0.1 (8d78114e90) | All |
| ClickHouse | 26.12.13.5, as a server and as `clickhouse-local` | ClickBench |
| ClickHouse | 26.12.12.6, the newest when R2 was measured | R2 |
| Quixote | 0.7.2, from source (0b897f46) and from PyPI | TPC-H SF100, TPC-H SF10, ClickBench |
| Polars | 2.2.0 | TPC-H SF100, TPC-H SF10, R2 |
| DataFusion | 56.0.0, Python package | All |
| blood_sql | 0.1.0 at [adf9c346](https://github.com/pauldix/blood_sql) | TPC-H SF100, TPC-H SF10, ClickBench |
| Pivot | [0.1.2](https://github.com/pivotlake/pivot) (5ea1eb68), on the laptop built from source for macOS without profile-guided optimization, as its authors have no macOS release | All |
| Lakeserve | [0.2.1](https://github.com/contrastdata/lakeserve), on the laptop its macOS release | All |

iceblood's versions are releases or commits of this repository. Releases after 0.4.2 for Linux x86-64 are built with profile-guided optimization, trained on [queries over a made-up web shop](https://github.com/nicosuave/iceblood/blob/main/packaging/train.py) and on no data or query of a benchmark published here. Builds for macOS, as on the laptop, have none.

## Rules for every setup

- **Derived from TPC-H and TPC-DS**: the workloads use their data generators and queries, and are not TPC benchmark results. They aren't comparable to published ones: there are no refresh functions, no throughput test, no ACID tests, no pricing and no audit, and the queries have fixed parameters.
- **SQL through the planner**: iceblood and the engines in rows without a remark start from SQL text, the same for all except where a setup says otherwise. No query has a hand-written plan or special handling in iceblood. Rows with hand-written plans of other engines are labeled.
- **Same data**: all engines of a table read the same files, unless the report is about different sources.
- **Speedup** is the geometric mean over the queries of the other engine's time divided by iceblood's. Below 1x iceblood is slower.
- **Cold, first run**: a new process. Files are in the operating system's page cache, or in the object store.
- **Warm**: the query is repeated in the same process, except for `clickhouse-local` and blood_sql in the laptop reports.
- **Queries that an engine can't run** are listed. A geometric mean covers the queries that all engines of its table run.

## What favors iceblood

- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, and uses more memory for it. DuckDB and ClickHouse, as configured here, cache file contents as stored; on local files, the other engines except Pivot and Lakeserve, which also keep decompressed pages, read them again from the page cache. The local reports have a row without the data cache.
- **Join tables on R2**: iceblood's warm runs, with and without the data cache, reuse hash tables of joins from the run before (`join-cache`, on by default), while Lakeserve's reuse was off. On the laptop it was off in both.
- **Tuning**: iceblood was developed against an S3 simulator and these query sets. The other engines run with their defaults and the settings listed below.
- **Output**: on local files, iceblood's times end before it writes its CSV, while those of Quixote, Polars and DuckDB include building an Arrow table in Python.
- **A process per query**: in the laptop reports, `clickhouse-local` and blood_sql start a new process for each query, the others run all queries in one.

## What favors the other engines

- **Opening tables**: on local files, `CREATE VIEW` isn't part of the other engines' warm times. iceblood opens its tables inside the query, so its times always include it. On R2 opening is timed apart for every engine.
- **Threads**: on R2, DuckDB and ClickHouse get four threads per core, because they are mostly faster with them.
- **Memory**: on R2, Polars and DataFusion run without a memory limit.
- **Checking for changes**: on R2, iceblood asks the catalog in every query whether each table has changed, and returns the result only once it is confirmed unchanged. Pivot refreshes its tables in the background, every 30 seconds by default, so its warm times include no such request.
- **Opened scans**: Quixote's SQL row in the laptop reports reads the files' footers before the timer starts.
- **Hand-written plans** of Quixote and Polars skip SQL parsing and optimization.

## Local Parquet, laptop

[Quixote](https://quixote.sh)'s own benchmark suite with iceblood, Pivot, Lakeserve, blood_sql, a ClickHouse server and settings for DataFusion added. The suite is that of version 0.6.0 for the rows of 2026-12-29 and of 0.7.0 to 0.7.2 for those since 2026-12-30; its queries, settings and timing are the same in all four. The other engines' settings and queries, and Quixote itself, are unchanged.

| Parameter | Value |
|---|---|
| Machine | Apple M5 Pro laptop (Mac17,9), 18 cores, 64 GB, macOS 27.2.1, on AC power, lid closed. CPU clocks weren't recorded |
| TPC-H SF100 | 600 million lineitem rows; 24.3 GB of Parquet, one file per table, written by DuckDB 2.0.1: Zstandard, 65,536 rows per row group, no page index |
| TPC-H SF10 | 60 million lineitem rows, from the same generator |
| ClickBench | 99,997,497 rows; ClickHouse's official 100-file Parquet set, converted once by the suite with PyArrow 26.0.0 (text as UTF-8, real dates and timestamps): 10.9 GB, Zstandard, 250,000 rows per row group, no page index |
| Runs, first run | ClickBench and TPC-H SF100: per round, each query three times, each in a new process, including opening the table. Reported: the median of the rounds' medians |
| Runs, warm | Per round, each query once untimed and three times timed. Reported: the median of the three rounds' medians |
| Processes, warm | One per engine and round for all queries. **`clickhouse-local` and blood_sql get a new process for each query**, which also makes the untimed run |
| Rounds | 3, and a fourth for a row whose totals differ by more than 5%. Round 2 has the engine order of round 1 backwards; round 3 starts a third of the way into it |
| Cooldown | Before every engine: until the GPU sensor reads 45 °C or less, for at most 20 minutes, and five minutes without keyboard or trackpad input. On 2026-12-29 also at least 60 seconds without load. In an earlier series, engines that started on a warm laptop were about 20% slower |
| Caches | Before every engine in every round, a script drops the Parquet files from memory (`msync` with `MS_INVALIDATE`), reads them again in order, and waits 15 seconds, since 2026-12-30 5 seconds and then for the laptop to cool. Where macOS keeps the pages of a file changes scan times: in the worst state seen, single iceblood queries were up to 24% slower. In the series before, without the reload, the other engines' totals on TPC-H were within 1.5% of these. The reload changes totals on ClickBench by 2% or less |
| Time | iceblood: planning and execution, as it reports them itself, without writing the CSV, which goes to `/dev/null`. blood_sql: up to the complete result, by its own `--timing`, without printing it. Python packages: the call, up to a finished Arrow table, timed by the suite. Pivot and Lakeserve are servers on the same machine, asked over PostgreSQL's protocol and Spark Connect: the client's time up to the complete result |
| Results | Every query of every engine is checked in every round against DuckDB 2.0.1 on the same files. All were correct. Lakeserve's Q28 of ClickBench is checked against DuckDB's answer under Java's rule for patterns, where a dot matches no carriage return: 5 of 100 million rows fall into other groups |

| Engine | Build | Settings (18 threads for all) | Kept in memory between queries |
|---|---|---|---|
| iceblood | Release build of the tagged commit for macOS ARM64 | `--workers 18 --without join-cache`: by default it keeps the hash tables of joins over Iceberg tables between queries, which the suite doesn't allow | File contents and decompressed pages, up to a quarter of the memory; footers |
| iceblood, no data cache | The same | The same, and `--cache-memory 0` | Footers |
| Quixote, hand-written plans | From source, `-O2` | One runtime for all queries. Defaults: 8 I/O threads, 55 GB memory limit, 13.7 GB per query, no spilling | See its suite |
| Quixote, SQL | The same | The same, over opened scans: footers are read before the timer starts | Footers |
| Quixote, SQL, PyPI package | PyPI, `quixote-engine` 0.7.2 | As the row above. The README shows the build from source | Footers |
| Polars, hand-written plans | PyPI | `collect()` with the engine `auto` | See Quixote's suite |
| DuckDB | PyPI | Default memory limit. The metadata cache row sets `parquet_metadata_cache = true` | Footers, with the metadata cache |
| blood_sql | Built for macOS ARM64 with Blood 0.0.21, without two `mallopt` calls that macOS lacks | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`, no memory limit | Nothing between queries |
| Pivot | Rust release build of 0.1.2 for macOS ARM64, without profile-guided optimization, which its authors' Linux releases have, so it may be slower than one of those. It reads with blocking calls there, on Linux through io_uring | `workers: 18`, `compact: false`, so that it reads the same files; otherwise defaults, with a buffer pool of 80% of the memory. `_RJEM_MALLOC_CONF=background_thread:false`, as jemalloc's background thread doesn't start on macOS | Compressed and decompressed pages, and query plans. With `PIVOT_DECOMPRESSED_CACHE=false` compressed pages and plans |
| Lakeserve | Official release | `execution.default_parallelism=18`, `memory.fraction=0.85`, `memory.query_fraction=1`, `lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`. The row that keeps join tables has `lakeserve.reuse.rows=false` instead of `lakeserve.reuse.enabled=false` | Decompressed pages, except in the row without the data cache |
| DataFusion | PyPI | Defaults, with `target_partitions` and `TOKIO_WORKER_THREADS` at 18. Filter pushdown, a row of the suite, sets `pushdown_filters` and a metadata cache of 4 GB. Filter pushdown and reordering, our addition, sets `pushdown_filters` and `reorder_filters` | Not examined |
| ClickHouse, server | Official release | As `clickhouse-local`, otherwise default. One process for all queries of a round, started with an empty state folder. Its times are from `system.query_log` | Footers, schemas, row counts, sizes of earlier hash tables and compiled expressions, but no file data and no results |
| ClickHouse, `clickhouse-local` | The same | `max_threads = 18, use_query_condition_cache = 0`, default memory limit. Its times are in whole milliseconds | Footers, schemas, row counts and join sizes, between the runs of one query |

blood_sql reads the files instead of mapping them. Mapping is its default and takes the same time on Linux, by its author's measurements. On macOS it is much slower: 41.5 s instead of 21.8 s on TPC-H SF100, and 9.53 s instead of 8.90 s on ClickBench.

iceblood 0.4.2 was measured on 2026-12-30, Quixote 0.7.2 and ClickHouse 26.12.13.5 on 2026-12-31. The other engines had no new version since 2026-12-29, and their rows can stay from that day if a check passes that was set beforehand: Pivot runs again beside iceblood, and its times must be within 3% of the earlier ones by the geometric mean, 5% on TPC-H SF100, where its totals vary more. Otherwise the whole table is measured again. In the first run of ClickBench, Pivot without decompressed pages decides, because its times with them varied by 29% on 2026-12-29; for Quixote 0.7.2 the same on TPC-H SF100, where they varied by 19%. On 2026-12-30 the check passed for TPC-H SF10 and the first run of ClickBench. It failed for ClickBench, warm, and for TPC-H SF100, so all rows of those tables were measured again after it. On 2026-12-31 it passed for all five. ClickHouse ran without a check of its own, two hours after ClickBench's. Each report states the times and differences.

Lakeserve's condition cache remembers which blocks of 8,192 rows a filter matched nowhere, so that a repeated query skips them. That is part of a result, which the suite doesn't allow to be kept. ClickHouse's query condition cache does the same and is off as well.  Pivot has no such cache. DataFusion's filter pushdown and reordering are the settings of `clickbench_pushdown` in its own `benchmarks/bench.sh`, which has no such row for TPC-H.

TPC-H uses the suite's SQL text for iceblood and Quixote, and DuckDB's built-in text for DuckDB and DataFusion. Both have Q11's threshold for SF1, 0.0001, at every scale factor; the specification divides it by the scale factor. ClickBench uses the suite's SQL for all, with ClickHouse's names for a few functions. Quixote has no hand-written plans for ClickBench.

In Quixote's repository, with the runner for iceblood added:

```sh
uv run --no-sync python benchmarks/tpch/generate.py                                # TPC-H SF100
uv run --no-sync python benchmarks/tpch/generate.py build/tpch-data/sf10 --scale 10   # TPC-H SF10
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
| Date | 2026-12-30 | 2026-12-30 to 2026-12-31 |
| Network | Median time to the first byte 67 to 77 ms; 7.0 to 18.8 Gbit/s over 256 connections | 63 to 81 ms; 3.3 to 19.1 Gbit/s |
| Parquet | 2.33 GB for TPC-H in 22 objects, 2.74 GB for TPC-DS in 39 | 24.0 GB for TPC-H in 183 objects, 26.3 GB for TPC-DS in 191 |
| Memory limit | 32 GB, 8 GB of data cache | 64 GB, 16 GB of data cache. A process is stopped above 100 GB |

Both series:

| Parameter | Value |
|---|---|
| Machine | 64 ARM cores. Every engine is pinned to the same 16 |
| Store | A private Cloudflare R2 bucket over HTTPS |
| Tables | Iceberg, the same for every engine: one snapshot per table, no deletes, no partitions |
| Opening | Each query gets a new process, which opens only the tables that the query uses. That time is measured apart; the reports list the cold times with it too |
| Cold | The first query of the process |
| Warm | The next runs in the same process: three for engines that keep data between runs, one for iceblood without its data cache, Polars and DataFusion, which download the data again |
| Time limit | A process is stopped after 10 minutes |
| Rounds | 3. The engines take turns within each query, and the one that starts changes with the query and the round. A query that fails in round 1 isn't repeated |
| Reported | Medians over the 3 cold runs and over all warm runs |
| Received data | What the network interface received during the process |
| Results | Compared with DuckDB's on the same data |
| Queries | The threshold of TPC-H Q11 is 0.000001 at SF100, the specification's 0.0001 divided by the scale factor |

No engine keeps anything on disk from one process to the next.

| Engine | Reads | Threads | Memory |
|---|---|---:|---|
| iceblood | Iceberg, through the catalog | 16 | The limit, the data cache included |
| iceblood, no data cache | The same | 16 | The limit |
| DuckDB | Iceberg, through the catalog | 64 | The limit, its cache included |
| DuckDB, Parquet files | The tables' Parquet files, with `enable_http_metadata_cache` and `parquet_metadata_cache` | 64 | The limit, its cache included |
| ClickHouse | Iceberg, through the catalog (`DataLakeCatalog`) | 64 | The limit, and a page cache of the data cache's size |
| Pivot | Iceberg, through the catalog | 16 | The limit and the size of the data cache, where it has such settings |
| Lakeserve | Iceberg, through the catalog; reuse of results off | 16 | A block cache on local disk of the data cache's size; the limit where it has such a setting |
| Polars | Iceberg, through the catalog with PyIceberg (`scan_iceberg`, native reader); the hand-written plans of Quixote's suite for TPC-H, the SQL text for TPC-DS | 16 | No limit |
| DataFusion | The tables' Parquet files | 16 | No limit |
| DataFusion, filter pushdown | The same, with `pushdown_filters` and `reorder_filters` | 16 | No limit |

- **Catalog**: one REST catalog for all engines that read Iceberg. It runs on the same machine, outside the 16 cores, keeps the tables' metadata JSON in memory and answers with an ETag. Manifests and data come from R2.
- **Requests when warm**: in a test of four queries, iceblood and DuckDB asked the catalog for every query and got "not modified". ClickHouse fetched the metadata again for every query. Polars loads the metadata once or for every run, depending on the suite. Pivot and Lakeserve asked once, before the warm runs. A catalog further away adds its round trip for the engines that ask every time.
- **Opening**: through the catalog it takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata. The rows on Parquet files read the footers while opening the tables, so their cold times without opening leave that out.
- **Pivot fails 41 of the 99 TPC-DS queries at SF10**: cross products (Q9, Q23, Q28, Q61, Q77, Q88, Q90), rollups (Q18, Q22, Q67, Q70, Q86), window averages (Q47, Q53, Q57, Q63, Q89), NULLs in columns it declares non-nullable (Q20, Q40, Q56, Q66, Q98), `concat` (Q5, Q80, Q84), joins without an equality condition (Q14, Q38, Q87), mark joins (Q10, Q35), `count(DISTINCT)` in this form (Q16, Q94), `stddev_samp` (Q17, Q39), full joins (Q51, Q97), grouping by a floating-point column (Q36, Q49), range semi and right joins (Q8, Q41), and a table name that it doesn't resolve (Q95). **At SF100 it fails 40**: the same, but the NULLs stop Q29, Q40, Q66 and Q76.
- **ClickHouse fails 6 at SF10** (Q36, Q47, Q49, Q57, Q66, Q75) with errors about names, nested aggregates or types; the published query text is used unchanged. **At SF100 it fails 7**: Q14 as well, which reached the time limit.
- **DataFusion** with its default settings reached the limit of 10 minutes in TPC-DS Q72 at SF100.
- **Answers**: iceblood, DuckDB on the Parquet files and Pivot give DuckDB's answer on every query that they run. Where a query leaves the order of equal rows open, any order counts as right.
    - DataFusion, ClickHouse and Polars return fewer decimal digits in some: TPC-H Q1 and Q8; TPC-DS Q7, Q9, Q18, Q26 to Q28, Q58, Q59, Q61, Q66, Q83, Q85, Q90 and Q98.
    - ClickHouse has a different second decimal in TPC-DS Q2 and Q78. At SF100 it returns NaN instead of NULL in Q17, and in Q4 it compares two ratios as decimals with few digits, so some customers differ.
    - Polars, DataFusion and Lakeserve differ in one value in TPC-DS Q49, and at SF10 in Q78.
    - Lakeserve's last digits differ in TPC-DS Q66. It sorts NULL first, as Spark does, which changes Q12, and at SF100 also Q43, Q45, Q50 and Q63.
- **Quixote, blood_sql and ZeroDuck** aren't included. Quixote 0.7.2 and blood_sql read local files only, and ZeroDuck supports neither Iceberg nor object stores.
- The tables are made by [remote.py](../../tests/benchmark/remote.py) from [the record of every run](https://github.com/nicosuave/iceblood/tree/main/tests/benchmark/r2).
