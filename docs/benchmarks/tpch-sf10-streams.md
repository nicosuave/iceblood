# TPC-H in several streams at once

`iceblood serve`, a ClickHouse server and DuckDB in one process, each answering 1, 4 or 8 streams at once on the same
Iceberg tables: scale factor 10 on a simulated S3 store over HTTPS, 2026-12-23. Each stream runs all 22 queries in its
own order. [tests/benchmark/concurrent.py](../../tests/benchmark/README.md) runs it.

- One small machine: three cores for the engine, one for the store, which takes 20 ms to the first byte and sends
  100 MB/s per connection, 600 MB/s in all.
- Every engine may use 10 GB of memory. iceblood and ClickHouse may keep 4 GB of file contents in it.
- iceblood runs 3 threads for each query, the others 12 (ClickHouse for each query, DuckDB in all).
- Pass 1 starts empty, and pass 2 repeats it with the caches filled. DuckDB and ClickHouse have opened the tables
  before pass 1, which favours them. Each pass was timed once, so treat gaps under 10% as noise.
- The runs with one stream are from an hour earlier and an iceblood from before #179.

**iceblood is ahead of both with one, four and eight streams.** With eight it took 163 and 164 s against DuckDB's 195 and
187, and both read about as little.

## With a shared cache

iceblood at a81b905, whose engine processes share one cache (#181, Linux only), and DuckDB beside it:

| Engine | Streams | Pass | Seconds | Queries an hour | Middle s | 95th percentile s | GB read | Wrong or failed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| iceblood | 8 | 1 | 163.2 | 3882 | 6.00 | 18.95 | 1.7 | 0 |
| iceblood | 8 | 2 | 164.3 | 3857 | 6.08 | 19.58 | 0.0 | 0 |
| duckdb | 8 | 1 | 194.6 | 3256 | 6.95 | 19.45 | 1.5 | 0 |
| duckdb | 8 | 2 | 186.5 | 3397 | 6.03 | 20.48 | 0.0 | 0 |

## Before that

Each engine process had a cache of its own, a tenth of the 4 GB with four streams and an eighteenth with eight. That is
less than the queries read, so iceblood read everything again and was only level with DuckDB with eight streams.

| Engine | Streams | Pass | Seconds | Queries an hour | Middle s | 95th percentile s | GB read | Wrong or failed |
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

ClickHouse's one wrong answer is Q8, whose decimal division keeps four digits.

Before #179 iceblood ran out of memory with four streams and lost queries in every run.
