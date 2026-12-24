# TPC-H SF10: concurrent streams

Throughput of `iceblood serve`, a ClickHouse server and in-process DuckDB at 1, 4 and 8 concurrent query streams over the same Iceberg tables,
2026-12-23. Each stream executes all 22 queries in its own permutation. Harness: [concurrent.py](../../tests/benchmark/README.md).

## Results

At 8 streams iceblood completes in 163 s (cold cache) and 164 s (warm), vs. 195 s and 187 s for DuckDB, at comparable bytes read. It has the highest
throughput at 1, 4 and 8 streams.

### Shared data cache

iceblood a81b905, with the data cache in shared memory across engine processes (#181, Linux only):

| Engine | Streams | Pass | Seconds | Queries/h | p50 s | p95 s | GB read | Incorrect or failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| iceblood | 8 | 1 | 163.2 | 3882 | 6.00 | 18.95 | 1.7 | 0 |
| iceblood | 8 | 2 | 164.3 | 3857 | 6.08 | 19.58 | 0.0 | 0 |
| duckdb | 8 | 1 | 194.6 | 3256 | 6.95 | 19.45 | 1.5 | 0 |
| duckdb | 8 | 2 | 186.5 | 3397 | 6.03 | 20.48 | 0.0 | 0 |

### Per-process data cache

Before #181 the 4 GB cache was partitioned per engine process (1/10 each at 4 streams, 1/18 at 8). Each partition was smaller than the working set, so
iceblood re-read evicted data and only matched DuckDB at 8 streams.

| Engine | Streams | Pass | Seconds | Queries/h | p50 s | p95 s | GB read | Incorrect or failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| iceblood | 1 | 1 | 20.7 | 3817 | 0.86 | 1.73 | 2.2 | 0 |
| iceblood | 1 | 2 | 19.4 | 4077 | 0.79 | 1.68 | 1.7 | 0 |
| duckdb | 1 | 1 | 32.3 | 2450 | 1.26 | 3.02 | 1.5 | 0 |
| duckdb | 1 | 2 | 29.2 | 2715 | 1.18 | 2.56 | 0.0 | 0 |
| clickhouse | 1 | 1 | 34.9 | 2268 | 1.45 | 2.73 | 1.7 | 1 |
| clickhouse | 1 | 2 | 29.3 | 2708 | 1.38 | 2.27 | 0.0 | 1 |
| iceblood | 4 | 1 | 89.9 | 3522 | 3.67 | 10.69 | 24.5 | 0 |
| iceblood | 4 | 2 | 83.2 | 3808 | 3.36 | 9.26 | 22.8 | 0 |
| duckdb | 4 | 1 | 106.0 | 2989 | 4.07 | 10.23 | 1.5 | 0 |
| duckdb | 4 | 2 | 106.3 | 2980 | 3.78 | 10.34 | 0.0 | 0 |
| clickhouse | 4 | 1 | 118.8 | 2666 | 5.07 | 10.60 | 1.9 | 1 |
| clickhouse | 4 | 2 | 108.3 | 2924 | 5.06 | 11.01 | 0.0 | 1 |
| iceblood | 8 | 1 | 200.0 | 3169 | 7.95 | 25.66 | 59.4 | 0 |
| iceblood | 8 | 2 | 194.0 | 3265 | 7.71 | 24.60 | 58.4 | 0 |
| duckdb | 8 | 1 | 208.2 | 3043 | 7.49 | 23.28 | 1.5 | 0 |
| duckdb | 8 | 2 | 190.5 | 3326 | 6.17 | 20.40 | 0.0 | 0 |
| clickhouse | 8 | 1 | 219.5 | 2887 | 10.05 | 19.91 | 1.9 | 1 |
| clickhouse | 8 | 2 | 223.4 | 2836 | 10.14 | 21.09 | 0.9 | 1 |

- ClickHouse's one incorrect result is Q8 (decimal division limited to scale 4).
- The single-stream runs were taken an hour earlier, with an iceblood build that predates #179. Before #179, iceblood was OOM-killed at 4 streams and dropped queries in every run.

## Setup

| Parameter | Value |
|---|---|
| Host | 4 cores; engine pinned to 3, store on the fourth |
| Object store | Simulated S3 over HTTPS: 20 ms TTFB, 100 MB/s per connection, 600 MB/s aggregate |
| Memory limit | 10 GB per engine, including a 4 GB data cache for iceblood and ClickHouse |
| Threads | iceblood 3 per query, ClickHouse 12 per query, DuckDB 12 in total |
| Passes | Pass 1 with empty caches, pass 2 with populated caches; one measurement each |

- DuckDB and ClickHouse bind the tables before pass 1, which favors both.
- Differences under 10% are within noise.
