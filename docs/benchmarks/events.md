# Event query shapes

Cold latency, CPU time and peak RSS of iceblood and DuckDB 2.0.1 on query shapes common in product analytics, over synthetic Iceberg tables behind a REST catalog.
Tables, queries and reproduction: [tests/events](../../tests/events/README.md).

## 1-2 ms TTFB, 1,250 MB/s

Median of three runs, iceblood / DuckDB. Speedup is DuckDB's latency over iceblood's.

| Query | Latency, ms | Speedup | CPU, ms | Peak RSS, MB | Requests | MB |
|---|---:|---:|---:|---:|---:|---:|
| `constants_cte` | 475 / 1,425 | 3.00x | 430 / 2,706 | 161 / 640 | 64 / 50 | 21.9 / 30.3 |
| `correlated_empty` | 3,390 / 330 | **0.10x** | 9,601 / 569 | 1,305 / 303 | 387 / 255 | 204.7 / 103.0 |
| `correlated_few` | 3,404 / 1,253 | **0.37x** | 9,600 / 3,407 | 1,310 / 647 | 381 / 493 | 205.3 / 200.8 |
| `count_deletes` | 367 / 553 | 1.51x | 874 / 1,449 | 98 / 142 | 104 / 25 | 18.0 / 17.8 |
| `distinct_union` | 273 / 1,595 | 5.84x | 281 / 1,892 | 123 / 743 | 75 / 34 | 22.5 / 46.6 |
| `distinct_wide` | 1,209 / 2,151 | 1.78x | 2,735 / 3,160 | 1,052 / 1,346 | 57 / 92 | 132.8 / 165.3 |
| `distinct_wide`, 64 threads | 2,217 / 1,971 | **0.89x** | 5,660 / 3,171 | 1,496 / 1,365 | 80 / 92 | 132.8 / 165.3 |
| `json_carried` | 503 / 432 | **0.86x** | 906 / 880 | 300 / 413 | 128 / 59 | 96.0 / 64.3 |
| `nine_ranges` | 3,037 / 4,611 | 1.52x | 7,978 / 13,367 | 1,459 / 857 | 394 / 391 | 166.9 / 165.6 |
| `one_hour` | 302 / 1,950 | 6.46x | 285 / 2,261 | 121 / 608 | 32 / 37 | 24.8 / 27.8 |
| `small_table` | 59 / 93 | 1.58x | 46 / 83 | 30 / 101 | 5 / 5 | 4.3 / 4.3 |
| `text_functions` | 413 / 2,106 | 5.10x | 463 / 4,157 | 148 / 684 | 91 / 94 | 42.1 / 44.1 |

## 40 ms TTFB, 88 MB/s

Median of three runs, iceblood / DuckDB. Speedup is DuckDB's latency over iceblood's.

| Query | Latency, ms | Speedup | CPU, ms | Peak RSS, MB | Requests | MB |
|---|---:|---:|---:|---:|---:|---:|
| `constants_cte` | 1,033 / 2,098 | 2.03x | 538 / 1,698 | 163 / 639 | 64 / 50 | 22.4 / 30.3 |
| `correlated_empty` | 3,878 / 1,683 | **0.43x** | 9,617 / 798 | 1,308 / 306 | 395 / 270 | 205.7 / 103.3 |
| `correlated_few` | 3,790 / 2,925 | **0.77x** | 9,028 / 3,395 | 1,306 / 560 | 404 / 493 | 205.9 / 200.8 |
| `count_deletes` | 733 / 885 | 1.21x | 1,021 / 1,459 | 99 / 142 | 104 / 25 | 19.4 / 17.8 |
| `distinct_union` | 819 / 2,363 | 2.89x | 390 / 2,157 | 123 / 705 | 72 / 34 | 24.3 / 46.6 |
| `distinct_wide` | 2,565 / 3,799 | 1.48x | 3,004 / 3,045 | 1,122 / 1,263 | 40 / 92 | 132.8 / 165.3 |
| `distinct_wide`, 64 threads | 2,916 / 4,107 | 1.41x | 6,581 / 3,348 | 1,431 / 1,323 | 53 / 92 | 143.4 / 165.3 |
| `json_carried` | 1,623 / 1,244 | **0.77x** | 1,069 / 889 | 303 / 375 | 75 / 59 | 99.1 / 64.3 |
| `nine_ranges` | 4,140 / 5,722 | 1.38x | 7,368 / 14,653 | 1,445 / 858 | 275 / 391 | 168.4 / 165.6 |
| `one_hour` | 749 / 1,854 | 2.48x | 269 / 1,383 | 122 / 610 | 32 / 37 | 24.8 / 27.8 |
| `small_table` | 285 / 312 | 1.09x | 47 / 76 | 31 / 101 | 5 / 5 | 4.3 / 4.3 |
| `text_functions` | 999 / 2,318 | 2.32x | 457 / 3,477 | 144 / 672 | 91 / 94 | 42.1 / 44.1 |

## Slower than DuckDB

- **`correlated_empty`, `correlated_few`**: the subqueries become left joins on aggregates over all 18M rows of `payments`. The keys of the outer side, none or three, don't reach the
  aggregates' scans. DuckDB semi-joins the scan with them.
- **`json_carried`**: a CTE referenced on both sides of a `UNION` is scanned twice, with its wide column.
- **`distinct_wide`, 64 threads**: the threads are oversubscribed 21 times on three cores, which costs iceblood twice the CPU time of three threads and DuckDB nothing.

## Methodology

| Parameter | Value |
|---|---|
| Build | iceblood 8aa44f54, DuckDB 2.0.1, 2026-12-24 |
| Host | 4 cores; engine pinned to 3, store and TLS termination on the fourth |
| Threads | iceblood 3, DuckDB 12, except where stated |
| Object store | Simulated S3 over HTTPS; TCP and TLS handshakes are not delayed. TLS termination limits throughput to about 750 MB/s |
| Tables | 5,200 snapshots each; `events` has 400 day partitions, a manifest of 10 MB and files of 456 MB |

- iceblood's latency and CPU time are the whole process's. DuckDB's are those of `ATTACH` and the query, without process startup and extension loading.
- Both engines return the same results for every query.
