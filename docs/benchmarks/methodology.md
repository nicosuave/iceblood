# Benchmark methodology

How the published numbers were measured, by setup. Each report names its build, engine versions and date, and lists where iceblood is slower.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Local Parquet, laptop](#local-parquet-laptop) | [TPC-H SF100](local-parquet.md), [ClickBench](clickbench.md) | Local Parquet files | Apple M5 Pro, 18 threads, 64 GB |
| [Iceberg on simulated S3](#iceberg-on-simulated-s3) | [TPC-H SF10](tpch-sf10.md), [TPC-DS SF10](tpcds-sf10.md), [file layouts](tpch-sf10-layouts.md) | Iceberg tables over HTTPS | 4 x86 cores, 16 GB |
| [Concurrent streams](#concurrent-streams) | [TPC-H SF10 streams](tpch-sf10-streams.md) | Iceberg tables over HTTPS | 4 x86 cores, 16 GB |
| [DuckDB on Parquet files](#duckdb-on-parquet-files) | [DuckDB scan configurations](conditions.md), [DuckDB 2.1 alpha](duckdb-2.1.md) | Iceberg tables and their Parquet files over HTTPS | 4 x86 cores, 16 GB |
| [Event queries](#event-queries) | [Event query shapes](events.md) | Iceberg tables behind a REST catalog over HTTPS | 4 x86 cores |
| [Local Parquet, x86](#local-parquet-x86) | [Quixote on local Parquet](quixote.md) | Local Parquet files | 4 x86 cores, 16 GB |

## Engine versions

| Engine | Version | Reports |
|---|---|---|
| iceblood | 1ffc6b3f | TPC-H SF100, ClickBench |
| | 9163e068 | TPC-H SF10, TPC-DS SF10 |
| | ed2da3db | File layouts, concurrent streams |
| | 0a1d2951 (SF10), baaf653e (SF1) | DuckDB scan configurations |
| | 8aa44f54 | DuckDB 2.1 alpha |
| | a0833b5f | Event query shapes |
| | d0fc1b74, and 2bb1fd09 where stated | Quixote on local Parquet |
| DuckDB | 2.0.1 (8d78114e90), extensions `iceberg` f979b5b28a and `httpfs` f71cfdb4bf | All |
| | 2.1.0-alpha62493 (168f583e39), extension `iceberg` 4c0c0874c4 | DuckDB 2.1 alpha |
| ClickHouse | `clickhouse-local` 26.12.2.9 | ClickBench |
| | 26.12.4.14 | TPC-H SF10, TPC-DS SF10, file layouts, concurrent streams |
| Quixote | main at aed2abd9, reports 0.5.1 | TPC-H SF100, ClickBench |
| | 0.5.1 from PyPI | Quixote on local Parquet |
| Polars | 2.2.0 | TPC-H SF100 |

iceblood's versions are commits of this repository.

## Rules for every setup

- **SQL through the planner**: iceblood starts from the same SQL text as the other SQL engines. No query has a hand-written plan or special handling in iceblood. Rows with hand-written plans of other engines are labeled.
- **Same data**: all engines of a table read the same files, unless the report is about different sources.
- **Speedup** is the geometric mean over the queries of the other engine's time divided by iceblood's. Below 1x iceblood is slower.
- **Cold, first run**: a new process. Files are in the operating system's page cache, or in the store's.
- **Warm**: the query is repeated in the same process, except for ClickHouse in the ClickBench report.
- **Queries that an engine can't run** are listed. A geometric mean covers the queries that all engines of its table run.

## What favors iceblood

- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, and uses more memory for it. DuckDB and ClickHouse, as configured here, cache file contents as stored; on local files, the other engines read them again from the page cache. The local reports have a row without the data cache.
- **Tuning**: iceblood was developed against the S3 simulator and these query sets. The other engines run with their defaults and the settings listed below.
- **Iceberg metadata**: on SF1 tables, reading metadata is a large part of a query. DuckDB is faster on many TPC-DS queries at SF1 when it reads the Parquet files directly with its metadata caches filled: see [DuckDB scan configurations](conditions.md).
- **Warm only**: the laptop reports have no first runs. In an earlier build iceblood was slower than Quixote on them: see [Quixote on local Parquet](quixote.md).

## What favors the other engines

- **Opening tables**: `CREATE VIEW` and `CREATE TABLE`, which already read metadata in DuckDB and ClickHouse, aren't part of their times. iceblood reads all metadata during the query.
- **Process time**: in [DuckDB scan configurations](conditions.md), iceblood's time is that of the whole process, DuckDB's that of the query alone.
- **Threads**: on simulated S3, DuckDB and ClickHouse get four threads per core, because they are mostly faster with them.
- **Hand-written plans** of Quixote and Polars skip SQL parsing and optimization.

## Local Parquet, laptop

| Parameter | Value |
|---|---|
| Machine | Apple M5 Pro laptop, 18 threads, 64 GB, macOS 27.2.1 |
| Harness | [Quixote](https://quixote.sh)'s own benchmark suite, with iceblood added |
| TPC-H SF100 | 600 million lineitem rows, 23 GB of Parquet written by DuckDB 2.0.1: ZSTD, 65,536 rows per row group, no page index |
| ClickBench | 43 queries over 100 million rows |
| Rounds | 3, in a different engine order each |
| Runs | Per round, each query once untimed and three times timed. Reported: the median of the nine timed runs |
| Processes | One per engine and round. ClickHouse: one per query |
| Cooldown | Before every engine, until the laptop is at about 45 °C. An engine that starts on a cool laptop is otherwise favored |
| Caches | Files in the OS page cache; warm runs only |

| Engine | Settings |
|---|---|
| iceblood | Defaults, with a data cache up to a quarter of the memory. Without the data cache: `--cache-memory 0` |
| Quixote | One runtime, no memory limit. TPC-H: hand-written plans, and SQL over opened scans. ClickBench: SQL only, its suite has no hand-written plans for it |
| Polars | Hand-written plans |
| DuckDB | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| ClickHouse | 18 threads, query condition cache off, other caches at their defaults. Its times are in whole milliseconds |

Every timed run is in the reports' medians; both list the totals of each round.

## Iceberg on simulated S3

| Parameter | Value |
|---|---|
| Machine | 4 x86 cores, 16 GB, Linux. The engine is pinned to 3 cores, the store and TLS termination to the fourth |
| Store | [s3sim](../../apps/bench/README.md) over HTTPS (nginx, TLS 1.3): 20 ms to the first byte, 100 MB/s per connection, 600 MB/s in total |
| Tables | Iceberg, data files of about 128 MB written by DuckDB, Zstandard, row groups of a million rows, page indexes. [Other layouts](../../apps/bench/README.md#layouts) in the layouts report |
| Threads | iceblood 3, DuckDB and ClickHouse 12 |
| Data cache | iceblood and ClickHouse 4,000 MB. DuckDB: within its default `memory_limit`, 80% of the memory |
| Runs | 2 cold processes, then one process with 3 warm runs (TPC-H) or 2 (TPC-DS, layouts). Reported: the median, the lower of two |
| Order | Random for each query and round |
| Results | Every result is compared with DuckDB's native tables |

ClickHouse rejects TPC-DS Q36, Q47, Q49, Q57, Q66 and Q75, and its result of TPC-H Q8 differs, because its decimal division has fewer digits. Settings for each engine and the simulator's limitations: [benchmark harness](../../apps/bench/README.md).

```sh
blood build bench_app.main --release -o bench
blood build s3sim_app.main --release -o s3sim
blood build iceblood.main --release -o iceblood
./bench make --suite tpch --sf 10 --root s3root --extensions "$EXT" plain          # also: snappy fallback skewed
taskset -c 3 ./s3sim --port 9100 s3root &
python3 tests/benchmark/tls.py /tmp/tls
python3 tests/benchmark/pin.py s3root/lake/tpch-sf10-plain &
./bench run --suite tpch --sf 10 --root s3root --extensions "$EXT" --tls localhost:9443 --ca /tmp/tls/ca.pem \
  --cpus 0-2 --threads 3 --other-threads 12 --total-mbps 600 --engines iceblood,duckdb,clickhouse \
  --rounds 2 --again 3 --queries all plain                                         # TPC-DS, layouts: --again 2
```

## Concurrent streams

Same machine, store and tables. Each stream runs the 22 queries in an order of its own. iceblood and ClickHouse run as servers, DuckDB in the client's process.

| Parameter | Value |
|---|---|
| Memory limit | 10 GB per engine, including a data cache of 4 GB for iceblood and ClickHouse |
| Threads | iceblood 3 per query, ClickHouse 12 per query, DuckDB 12 in total |
| Passes | One with empty caches, one with filled caches, each measured once. DuckDB and ClickHouse open the tables before the first |

```sh
python3 tests/benchmark/concurrent.py iceblood 4 --reference tpch-sf10.duckdb --ca /tmp/tls/ca.pem --extensions "$EXT"
```

## DuckDB on Parquet files

Same machine type and store. DuckDB reads the Iceberg tables, or their Parquet files with and without its metadata caches. Each run is a new process; the lower of two runs counts, or the only one for TPC-DS SF10. Results aren't compared in these runs. Details: [DuckDB scan configurations](conditions.md#methodology).

```sh
python3 tests/benchmark/conditions.py tpch lake/tpch-sf10-plain --root s3root --ca /tmp/tls/ca.pem --extensions "$EXT"
```

## Event queries

Synthetic tables with 5,000 snapshots each behind a REST catalog; the median of three new processes, in random order, on a near link (1-2 ms, 1,250 MB/s) and a far one (40 ms, 88 MB/s). Results are compared. Tables, queries and commands: [tests/events](../../tests/events/README.md).

## Local Parquet, x86

TPC-H and TPC-DS at SF1 and SF10, 4 threads and 8 GiB for each engine, process startup and `CREATE VIEW` excluded, random engine order, results compared. First run is the first execution in a new process, warm the faster of the next two; medians over 3 rounds for TPC-H SF1, 2 otherwise. DuckDB runs with `parquet_metadata_cache`. Details: [Quixote on local Parquet](quixote.md#setup).

```sh
python3 tests/benchmark/make_local.py tpch 10 DIR EXTENSION
python3 tests/benchmark/local_parquet.py tpch DATA_DIR REFERENCE_DB iceblood=iceblood:./iceblood quixote=quixote:PYTHON duckdb=duckdb:PYTHON --out samples.jsonl
```
