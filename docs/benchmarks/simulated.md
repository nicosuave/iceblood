# Methodology of the measurements on simulated S3

These setups are for the engine's development and use a simulated S3 store, `s3sim`. [Methodology](methodology.md) has the rules and definitions for all reports.

| Setup | Reports | Data | Machine |
|---|---|---|---|
| [Iceberg on simulated S3](#iceberg-on-simulated-s3) | [TPC-H SF10](tpch-sf10.md), [TPC-DS SF10](tpcds-sf10.md), [file layouts](tpch-sf10-layouts.md) | Iceberg tables over HTTPS | 4 x86 cores, 16 GB |
| [Concurrent streams](#concurrent-streams) | [TPC-H SF10 streams](tpch-sf10-streams.md) | Iceberg tables over HTTPS | 4 x86 cores, 16 GB |
| [DuckDB on Parquet files](#duckdb-on-parquet-files) | [DuckDB scan configurations](conditions.md), [DuckDB 2.1 alpha](duckdb-2.1.md) | Iceberg tables and their Parquet files over HTTPS | 4 x86 cores, 16 GB |
| [Event queries](#event-queries) | [Event query shapes](events.md) | Iceberg tables behind a REST catalog over HTTPS | 4 x86 cores |

| Engine | Version | Reports |
|---|---|---|
| iceblood | 9163e068 | TPC-H SF10, TPC-DS SF10 |
| | ed2da3db | File layouts, concurrent streams |
| | 0a1d2951 (SF10), baaf653e (SF1) | DuckDB scan configurations |
| | 8aa44f54 | DuckDB 2.1 alpha |
| | a0833b5f | Event query shapes |
| DuckDB | 2.0.1 | All |
| | 2.1.0-alpha62493 (168f583e39), extension `iceberg` 4c0c0874c4 | DuckDB 2.1 alpha |
| ClickHouse | 26.12.4.14 | TPC-H SF10, TPC-DS SF10, file layouts, concurrent streams |

- **Process time**: in [DuckDB scan configurations](conditions.md), iceblood's time is that of the whole process, DuckDB's that of the query alone.
- **Iceberg metadata**: on SF1 tables, reading metadata is a large part of a query. DuckDB is faster on many TPC-DS queries at SF1 when it reads the Parquet files directly with its metadata caches filled: see [DuckDB scan configurations](conditions.md).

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
