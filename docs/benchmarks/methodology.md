# Benchmark methodology

How the published numbers were measured, by setup. Each report names its build, engine versions and date, and lists where iceblood is slower.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Local Parquet, laptop](#local-parquet-laptop) | [TPC-H SF100](local-parquet.md), [TPC-H SF10](tpch-sf10-local.md), [ClickBench](clickbench.md) | Local Parquet files | Apple M5 Pro, 18 threads, 64 GB |

## Engine versions

| Engine | Version | Reports |
|---|---|---|
| iceblood | 0.4.2 (669ff66e), a public release | All |
| DuckDB | 2.0.1 (8d78114e90) | All |
| ClickHouse | 26.12.12.6, on ClickBench as a server and as `clickhouse-local` | ClickBench |
| Quixote | 0.7.1, from source (5b50389a) and from PyPI | TPC-H SF100, TPC-H SF10, ClickBench |
| Polars | 2.2.0 | TPC-H SF100, TPC-H SF10 |
| DataFusion | 56.0.0, Python package | All |
| blood_sql | 0.1.0 at [adf9c346](https://github.com/pauldix/blood_sql) | TPC-H SF100, TPC-H SF10, ClickBench |
| Pivot | [0.1.2](https://github.com/pivotlake/pivot) (5ea1eb68), on the laptop built from source for macOS without profile-guided optimization, as its authors have no macOS release | All |
| Lakeserve | [0.2.1](https://github.com/contrastdata/lakeserve), on the laptop its macOS release | All |

iceblood's versions are releases or commits of this repository. Releases after 0.4.2 for Linux x86-64 are built with profile-guided optimization, trained on [queries over a made-up web shop](https://github.com/nicosuave/iceblood/blob/main/packaging/train.py) and on no data or query of a benchmark published here. Builds for macOS, as on the laptop, have none.

## Rules for every setup

- **SQL through the planner**: iceblood and the engines in rows without a remark start from SQL text, the same for all except where a setup says otherwise. No query has a hand-written plan or special handling in iceblood. Rows with hand-written plans of other engines are labeled.
- **Same data**: all engines of a table read the same files, unless the report is about different sources.
- **Speedup** is the geometric mean over the queries of the other engine's time divided by iceblood's. Below 1x iceblood is slower.
- **Cold, first run**: a new process. Files are in the operating system's page cache.
- **Warm**: the query is repeated in the same process, except for `clickhouse-local` and blood_sql in the laptop reports.
- **Queries that an engine can't run** are listed. A geometric mean covers the queries that all engines of its table run.

## What favors iceblood

- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, and uses more memory for it. DuckDB and ClickHouse, as configured here, cache file contents as stored; on local files, the other engines except Pivot and Lakeserve, which also keep decompressed pages, read them again from the page cache. The local reports have a row without the data cache.
- **Tuning**: iceblood was developed against an S3 simulator and these query sets. The other engines run with their defaults and the settings listed below.
- **Output**: on local files, iceblood prints CSV from a native process, while Quixote, Polars and DuckDB build Arrow tables in Python.
- **A process per query**: in the laptop reports, `clickhouse-local` and blood_sql start a new process for each query, the others run all queries in one.

## What favors the other engines

- **Opening tables**: on local files, `CREATE VIEW` isn't part of the other engines' warm times. iceblood opens its tables inside the query, so its times always include it.
- **Opened scans**: Quixote's SQL row in the laptop reports reads the files' footers before the timer starts.
- **Hand-written plans** of Quixote and Polars skip SQL parsing and optimization.

## Local Parquet, laptop

[Quixote](https://quixote.sh)'s own benchmark suite with iceblood, Pivot, Lakeserve, blood_sql, a ClickHouse server and settings for DataFusion added. The suite is that of version 0.6.0 for the rows of 2026-12-29 and of 0.7.0 and 0.7.1 for those since 2026-12-30; its queries, settings and timing are the same in all three. The other engines' settings and queries, and Quixote itself, are unchanged.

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
| Time | iceblood: planning, execution and writing CSV to `/dev/null`, as it reports them itself. blood_sql: up to the complete result, by its own `--timing`, without printing it. Python packages: the call, up to a finished Arrow table, timed by the suite. Pivot and Lakeserve are servers on the same machine, asked over PostgreSQL's protocol and Spark Connect: the client's time up to the complete result |
| Results | Every query of every engine is checked in every round against DuckDB 2.0.1 on the same files. All were correct. Lakeserve's Q28 of ClickBench is checked against DuckDB's answer under Java's rule for patterns, where a dot matches no carriage return: 5 of 100 million rows fall into other groups |

| Engine | Build | Settings (18 threads for all) | Kept in memory between queries |
|---|---|---|---|
| iceblood | Release build of the tagged commit for macOS ARM64 | `--workers 18 --without join-cache`: by default it keeps the hash tables of joins over Iceberg tables between queries, which the suite doesn't allow | File contents and decompressed pages, up to a quarter of the memory; footers |
| iceblood, no data cache | The same | The same, and `--cache-memory 0` | Footers |
| Quixote, hand-written plans | From source, `-O2` | One runtime for all queries. Defaults: 8 I/O threads, 55 GB memory limit, 13.7 GB per query, no spilling | See its suite |
| Quixote, SQL | The same | The same, over opened scans: footers are read before the timer starts | Footers |
| Quixote, SQL, PyPI package | PyPI, `quixote-engine` 0.7.1 | As the row above. The README shows the build from source | Footers |
| Polars, hand-written plans | PyPI | `collect()` with the engine `auto` | See Quixote's suite |
| DuckDB | PyPI | Default memory limit. The metadata cache row sets `parquet_metadata_cache = true` | Footers, with the metadata cache |
| blood_sql | Built for macOS ARM64 with Blood 0.0.21, without two `mallopt` calls that macOS lacks | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`, no memory limit | Nothing between queries |
| Pivot | Rust release build of 0.1.2 for macOS ARM64, without profile-guided optimization, which its authors' Linux releases have, so it may be slower than one of those. It reads with blocking calls there, on Linux through io_uring | `workers: 18`, `compact: false`, so that it reads the same files; otherwise defaults, with a buffer pool of 80% of the memory. `_RJEM_MALLOC_CONF=background_thread:false`, as jemalloc's background thread doesn't start on macOS | Compressed and decompressed pages, and query plans. With `PIVOT_DECOMPRESSED_CACHE=false` compressed pages and plans |
| Lakeserve | Official release | `execution.default_parallelism=18`, `memory.fraction=0.85`, `memory.query_fraction=1`, `lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`. The row that keeps join tables has `lakeserve.reuse.rows=false` instead of `lakeserve.reuse.enabled=false` | Decompressed pages, except in the row without the data cache |
| DataFusion | PyPI | Defaults, with `target_partitions` and `TOKIO_WORKER_THREADS` at 18. Filter pushdown, a row of the suite, sets `pushdown_filters` and a metadata cache of 4 GB. Filter pushdown and reordering, our addition, sets `pushdown_filters` and `reorder_filters` | Not examined |
| ClickHouse, server | Official release | As `clickhouse-local`, otherwise default. One process for all queries of a round, started with an empty state folder. Its times are from `system.query_log` | Footers, schemas, row counts, sizes of earlier hash tables and compiled expressions, but no file data and no results |
| ClickHouse, `clickhouse-local` | The same | `max_threads = 18, use_query_condition_cache = 0`, default memory limit. Its times are in whole milliseconds | Footers, schemas, row counts and join sizes, between the runs of one query |

blood_sql reads the files instead of mapping them. Mapping is its default and takes the same time on Linux, by its author's measurements. On macOS it is much slower: 41.5 s instead of 21.8 s on TPC-H SF100, and 9.53 s instead of 8.90 s on ClickBench.

iceblood 0.4.2, ClickHouse 26.12.12.6 and Quixote 0.7.1 were measured on 2026-12-30. The other engines had no new version since 2026-12-29, and their rows can stay from that day if a check passes that was set beforehand: Pivot runs again beside iceblood, and its times must be within 3% of the earlier ones by the geometric mean, 5% on TPC-H SF100, where its totals vary more. Otherwise the whole table is measured again. In the first run of ClickBench, Pivot without decompressed pages decides, because its times with them varied by 29% on 2026-12-29. The check passed for TPC-H SF10 and the first run of ClickBench. It failed for ClickBench, warm, and for TPC-H SF100, so all rows of those tables were measured again after it. Each report states the times and differences.

Lakeserve's condition cache remembers which blocks of 8,192 rows a filter matched nowhere, so that a repeated query skips them. That is part of a result, which the suite doesn't allow to be kept. ClickHouse's query condition cache does the same and is off as well.  Pivot has no such cache. DataFusion's filter pushdown and reordering are the settings of `clickbench_pushdown` in its own `benchmarks/bench.sh`, which has no such row for TPC-H.

TPC-H uses the suite's SQL text for iceblood and Quixote, and DuckDB's built-in text for DuckDB and DataFusion. ClickBench uses the suite's SQL for all, with ClickHouse's names for a few functions. Quixote has no hand-written plans for ClickBench.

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
