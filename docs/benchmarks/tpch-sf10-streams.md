# TPC-H SF10: concurrent streams

Throughput of `iceblood serve`, a ClickHouse server and in-process DuckDB at 1, 4 and 8 concurrent query streams over the same Iceberg tables,
2026-12-24. Each stream executes all 22 queries in its own permutation. Harness: [concurrent.py](../../tests/benchmark/README.md).

## Results

Queries per hour (higher is better). Pass 1 starts with empty caches, pass 2 with populated caches:

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#concurrent-streams)

| Streams | Pass | iceblood | DuckDB | ClickHouse |
|---:|---:|---:|---:|---:|
| 1 | 1 | **4,365** | 2,245 (iceblood 1.9x higher) | 1,990 (iceblood 2.2x higher) |
| 1 | 2 | **5,319** | 2,341 (iceblood 2.3x higher) | 2,394 (iceblood 2.2x higher) |
| 4 | 1 | **4,861** | 3,399 (iceblood 1.4x higher) | 2,857 (iceblood 1.7x higher) |
| 4 | 2 | **5,254** | 3,282 (iceblood 1.6x higher) | 2,875 (iceblood 1.8x higher) |
| 8 | 1 | **4,178** | 2,875 (iceblood 1.5x higher) | 2,540 (iceblood 1.6x higher) |
| 8 | 2 | **4,317** | 2,621 (iceblood 1.6x higher) | 2,623 (iceblood 1.6x higher) |

Versions: iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](methodology.md#concurrent-streams)

| Engine | Streams | Pass | Seconds | Queries/h | p50 s | p95 s | GB read | Incorrect or failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| iceblood | 1 | 1 | 18.1 | 4365 | 0.80 | 1.64 | 1.5 | 0 |
| iceblood | 1 | 2 | 14.9 | 5319 | 0.71 | 1.19 | 0.0 | 0 |
| duckdb | 1 | 1 | 35.3 | 2245 | 1.56 | 3.36 | 1.5 | 0 |
| duckdb | 1 | 2 | 33.8 | 2341 | 1.44 | 2.92 | 0.0 | 0 |
| clickhouse | 1 | 1 | 39.8 | 1990 | 1.73 | 3.02 | 1.7 | 1 |
| clickhouse | 1 | 2 | 33.1 | 2394 | 1.55 | 2.40 | 0.0 | 1 |
| iceblood | 4 | 1 | 65.2 | 4861 | 2.94 | 6.23 | 1.5 | 0 |
| iceblood | 4 | 2 | 60.3 | 5254 | 2.70 | 5.90 | 0.0 | 0 |
| duckdb | 4 | 1 | 93.2 | 3399 | 3.46 | 10.12 | 1.5 | 0 |
| duckdb | 4 | 2 | 96.5 | 3282 | 3.53 | 9.75 | 0.0 | 0 |
| clickhouse | 4 | 1 | 110.9 | 2857 | 5.12 | 8.48 | 1.9 | 1 |
| clickhouse | 4 | 2 | 110.2 | 2875 | 5.02 | 9.49 | 0.0 | 1 |
| iceblood | 8 | 1 | 151.6 | 4178 | 6.82 | 14.94 | 1.6 | 0 |
| iceblood | 8 | 2 | 146.8 | 4317 | 6.32 | 14.28 | 0.0 | 0 |
| duckdb | 8 | 1 | 220.4 | 2875 | 7.85 | 22.67 | 1.5 | 0 |
| duckdb | 8 | 2 | 241.7 | 2621 | 8.23 | 25.65 | 0.0 | 0 |
| clickhouse | 8 | 1 | 249.4 | 2540 | 11.20 | 23.86 | 1.8 | 1 |
| clickhouse | 8 | 2 | 241.5 | 2623 | 11.35 | 23.08 | 0.0 | 1 |

- **ClickHouse**: Q8 is incorrect (decimal division limited to scale 4).
- **8 streams**: the iceblood rows are from a build with the [#593](https://github.com/nicosuave/iceblood/pull/593) fix, taken an hour after the other engines. Without it, 7 of the 22 queries failed at least
  once, because engine processes hit the default `--engine-memory`.
- **iceblood**: engine processes share one data cache in shared memory (Linux only). A page is kept decompressed from its second read on, so with 1 stream
  pass 2 still decompresses most pages.

## Setup

| Parameter | Value |
|---|---|
| Versions | iceblood ed2da3db, DuckDB 2.0.1, ClickHouse 26.12.4.14 |
| Host | 4 cores; engine pinned to 3, store on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Memory limit | 10 GB per engine, including a 4 GB data cache for iceblood and ClickHouse |
| Threads | iceblood 3 per query, ClickHouse 12 per query, DuckDB 12 in total |
| Passes | Pass 1 with empty caches, pass 2 with populated caches; one measurement each |

- DuckDB and ClickHouse bind the tables before pass 1, which favors both.
- Differences under 10% are within noise.
