# TPC-DS SF100 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30 to 2026-12-31. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 64 GB. The link gave 3.3 to 19.1 Gbit/s over 256 connections, with a median of 63 to 81 ms to the first byte.

## Results

Geometric mean time per query (lower is better), over the 57 queries that every engine runs. Pivot 0.1.2 fails 40 of the 99 queries, ClickHouse 7 and DataFusion with its defaults 1 ([list](methodology.md#iceberg-on-r2)):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **1,156&nbsp;ms** | **90&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **1,189&nbsp;ms** | **789&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,662&nbsp;ms | 898&nbsp;ms |
| DuckDB 2.0.1 | 1,888&nbsp;ms | 411&nbsp;ms |
| Pivot 0.1.2 | 1,975&nbsp;ms | 273&nbsp;ms |
| Lakeserve 0.2.1 | 2,153&nbsp;ms | 437&nbsp;ms |
| Polars 2.2.0 | 2,212&nbsp;ms | 1,831&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,185&nbsp;ms | 3,195&nbsp;ms |
| ClickHouse 26.12.12.6 | 3,938&nbsp;ms | 1,062&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,605&nbsp;ms | 6,608&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.44x | 9.95x | 1.40x | 1.14x |
| DuckDB 2.0.1 | 1.63x | 4.55x | 1.59x | 0.52x |
| Pivot 0.1.2 | 1.71x | 3.03x | 1.66x | 0.35x |
| Lakeserve 0.2.1 | 1.86x | 4.84x | 1.81x | 0.55x |
| Polars 2.2.0 | 1.91x | 20.28x | 1.86x | 2.32x |
| DataFusion 56.0.0, Parquet files | 2.75x | 35.40x | 2.68x | 4.05x |
| ClickHouse 26.12.12.6 | 3.41x | 11.77x | 3.31x | 1.35x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.71x | 73.20x | 5.56x | 8.37x |

Without Pivot, over the 91 queries that all others run:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **1,147&nbsp;ms** | **102&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **1,166&nbsp;ms** | **782&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,809&nbsp;ms | 1,006&nbsp;ms |
| DuckDB 2.0.1 | 2,024&nbsp;ms | 467&nbsp;ms |
| Lakeserve 0.2.1 | 2,138&nbsp;ms | 474&nbsp;ms |
| Polars 2.2.0 | 2,335&nbsp;ms | 1,971&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,108&nbsp;ms | 3,110&nbsp;ms |
| ClickHouse 26.12.12.6 | 4,182&nbsp;ms | 1,230&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,275&nbsp;ms | 6,279&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.58x | 9.86x | 1.55x | 1.29x |
| DuckDB 2.0.1 | 1.76x | 4.58x | 1.74x | 0.60x |
| Lakeserve 0.2.1 | 1.86x | 4.65x | 1.83x | 0.61x |
| Polars 2.2.0 | 2.04x | 19.31x | 2.00x | 2.52x |
| DataFusion 56.0.0, Parquet files | 2.71x | 30.48x | 2.66x | 3.98x |
| ClickHouse 26.12.12.6 | 3.64x | 12.05x | 3.59x | 1.57x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.47x | 61.54x | 5.38x | 8.03x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpcds-sf100.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 93 of the 99 queries.** Faster than it: DuckDB on the Parquet files on Q3 (1,202 ms vs. 1,276 ms), Q41 (333 ms vs. 345 ms), Q68 (2,140 ms vs. 2,363 ms), Q79 (1,913 ms vs. 1,956 ms), Q98 (1,358 ms vs. 1,386 ms); DuckDB on Iceberg on Q44 (1,481 ms vs. 1,626 ms); DataFusion on Q41 (261 ms vs. 345 ms). Without its data cache, iceblood is slower than DuckDB on the Parquet files on 7 of 99, DuckDB on Iceberg on 2 of 99, Pivot on 2 of 59, DataFusion on 1 of 98.
- **Warm, iceblood is the fastest on every query.** Pivot's mean time is 3.03x as long. iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: over the 91 queries, it is 2.52x and 3.98x faster than these two. The others keep data between runs, and are then faster than iceblood: Pivot on 50 of 59, DuckDB on Iceberg on 82 of 99, Lakeserve on 79 of 99, DuckDB on the Parquet files on 35 of 99, ClickHouse on 24 of 92.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables, over the same 57 queries. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.2** | **1,162&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **1,193&nbsp;ms** |
| DuckDB 2.0.1 | 1,894&nbsp;ms |
| Polars 2.2.0 | 2,275&nbsp;ms |
| Pivot 0.1.2 | 2,362&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,368&nbsp;ms |
| Lakeserve 0.2.1 | 2,582&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 4,231&nbsp;ms |
| ClickHouse 26.12.12.6 | 5,233&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 7,657&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 2.1x slower here by the geometric mean.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.2 and blood_sql read local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs, over the 57 queries that every engine runs:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.2 | 76.9&nbsp;s | 74.5&nbsp;s | 71.1&nbsp;s | 7.7&nbsp;s | 85.1 GB |
| iceblood 0.4.2, no data cache | 77.6&nbsp;s | 77.6&nbsp;s | 72.8&nbsp;s | 54.8&nbsp;s | 86.0 GB |
| DuckDB 2.0.1, Parquet files | 111.3&nbsp;s | 107.6&nbsp;s | 105.9&nbsp;s | 61.9&nbsp;s | 85.4 GB |
| DuckDB 2.0.1 | 123.0&nbsp;s | 119.4&nbsp;s | 111.3&nbsp;s | 33.6&nbsp;s | 85.0 GB |
| Pivot 0.1.2 | 127.8&nbsp;s | 128.7&nbsp;s | 120.5&nbsp;s | 31.5&nbsp;s | 84.6 GB |
| Lakeserve 0.2.1 | 141.9&nbsp;s | 147.8&nbsp;s | 135.2&nbsp;s | 35.9&nbsp;s | 165.6 GB |
| Polars 2.2.0 | 141.9&nbsp;s | 140.6&nbsp;s | 134.7&nbsp;s | 120.1&nbsp;s | 91.7 GB |
| DataFusion 56.0.0, Parquet files | 247.1&nbsp;s | 235.6&nbsp;s | 222.0&nbsp;s | 235.1&nbsp;s | 122.3 GB |
| ClickHouse 26.12.12.6 | 266.6&nbsp;s | 250.1&nbsp;s | 229.6&nbsp;s | 79.6&nbsp;s | 171.6 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 524.7&nbsp;s | 501.2&nbsp;s | 454.8&nbsp;s | 496.3&nbsp;s | 111.7 GB |

- **Q72** isn't in these totals: DataFusion with its default settings reached the limit of 10 minutes.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.2 | 625 | 629 | 63 | 245 |
| Q1 | iceblood 0.4.2, no data cache | 619 | 622 | 404 | 245 |
| Q1 | DuckDB 2.0.1, Parquet files | 888 | 1,477 | 481 | 245 |
| Q1 | DuckDB 2.0.1 | 1,413 | 1,418 | 220 | 245 |
| Q1 | Pivot 0.1.2 | 1,166 | 1,470 | 103 | 242 |
| Q1 | Lakeserve 0.2.1 | 1,037 | 1,394 | 228 | 547 |
| Q1 | Polars 2.2.0 | 1,643 | 1,701 | 1,445 | 244 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,367 | 1,937 | 1,411 | 481 |
| Q1 | ClickHouse 26.12.12.6 | 2,338 | 3,421 | 845 | 480 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,776 | 3,417 | 2,654 | 480 |
| Q2 | iceblood 0.4.2 | 811 | 815 | 88 | 476 |
| Q2 | iceblood 0.4.2, no data cache | 821 | 824 | 446 | 464 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,122 | 1,603 | 870 | 700 |
| Q2 | DuckDB 2.0.1 | 1,190 | 1,194 | 281 | 472 |
| Q2 | Pivot 0.1.2 | 2,437 | 2,687 | 1,515 | 684 |
| Q2 | Lakeserve 0.2.1 | 1,404 | 1,702 | 384 | 1,139 |
| Q2 | Polars 2.2.0 | 2,147 | 2,205 | 2,135 | 698 |
| Q2 | DataFusion 56.0.0, Parquet files | 3,676 | 4,464 | 3,146 | 1,374 |
| Q2 | ClickHouse 26.12.12.6 | 2,548 | 3,377 | 866 | 915 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,209 | 3,894 | 3,043 | 695 |
| Q3 | iceblood 0.4.2 | 1,276 | 1,279 | 80 | 1,785 |
| Q3 | iceblood 0.4.2, no data cache | 1,261 | 1,264 | 815 | 1,771 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,202 | 1,628 | 551 | 1,775 |
| Q3 | DuckDB 2.0.1 | 1,446 | 1,450 | 353 | 1,774 |
| Q3 | Pivot 0.1.2 | 1,446 | 1,677 | 125 | 1,758 |
| Q3 | Lakeserve 0.2.1 | 2,105 | 2,372 | 339 | 3,036 |
| Q3 | Polars 2.2.0 | 1,981 | 2,037 | 1,510 | 1,881 |
| Q3 | DataFusion 56.0.0, Parquet files | 2,889 | 3,517 | 2,806 | 1,881 |
| Q3 | ClickHouse 26.12.12.6 | 2,632 | 3,411 | 580 | 2,650 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,972 | 6,646 | 6,220 | 1,770 |
| Q4 | iceblood 0.4.2 | 3,502 | 3,507 | 720 | 5,034 |
| Q4 | iceblood 0.4.2, no data cache | 3,353 | 3,358 | 3,567 | 5,050 |
| Q4 | DuckDB 2.0.1, Parquet files | 4,287 | 4,970 | 2,725 | 5,167 |
| Q4 | DuckDB 2.0.1 | 3,792 | 3,798 | 2,170 | 5,160 |
| Q4 | Pivot 0.1.2 | 6,477 | 6,860 | 4,290 | 5,134 |
| Q4 | Lakeserve 0.2.1 | 7,722 | 8,190 | 2,899 | 7,931 |
| Q4 | Polars 2.2.0 | 6,695 | 6,753 | 6,443 | 5,249 |
| Q4 | DataFusion 56.0.0, Parquet files | 16,910 | 18,209 | 16,652 | 9,755 |
| Q4 | ClickHouse 26.12.12.6 | 12,577 | 13,901 | 8,229 | 7,473 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 24,618 | 25,689 | 25,481 | 9,477 |
| Q5 | iceblood 0.4.2 | 1,782 | 1,789 | 175 | 3,209 |
| Q5 | iceblood 0.4.2, no data cache | 1,829 | 1,836 | 1,566 | 3,320 |
| Q5 | DuckDB 2.0.1, Parquet files | 2,922 | 4,311 | 1,716 | 3,181 |
| Q5 | DuckDB 2.0.1 | 3,142 | 3,153 | 916 | 3,170 |
| Q5 | Lakeserve 0.2.1 | 2,142 | 2,926 | 689 | 5,477 |
| Q5 | Polars 2.2.0 | 3,052 | 3,115 | 3,452 | 3,275 |
| Q5 | DataFusion 56.0.0, Parquet files | 2,959 | 5,078 | 3,151 | 3,226 |
| Q5 | ClickHouse 26.12.12.6 | 4,753 | 7,573 | 1,590 | 6,064 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,912 | 7,801 | 5,929 | 3,117 |
| Q6 | iceblood 0.4.2 | 1,091 | 1,095 | 73 | 1,118 |
| Q6 | iceblood 0.4.2, no data cache | 1,349 | 1,353 | 678 | 1,105 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,711 | 2,610 | 1,065 | 1,117 |
| Q6 | DuckDB 2.0.1 | 2,003 | 2,009 | 466 | 1,117 |
| Q6 | Pivot 0.1.2 | 1,963 | 2,368 | 292 | 1,102 |
| Q6 | Lakeserve 0.2.1 | 2,294 | 2,718 | 355 | 1,830 |
| Q6 | Polars 2.2.0 | 2,451 | 2,510 | 1,825 | 1,225 |
| Q6 | DataFusion 56.0.0, Parquet files | 3,106 | 4,012 | 3,355 | 1,225 |
| Q6 | ClickHouse 26.12.12.6 | 3,292 | 4,764 | 969 | 1,671 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,486 | 7,429 | 6,270 | 1,114 |
| Q7 | iceblood 0.4.2 | 1,433 | 1,438 | 92 | 3,408 |
| Q7 | iceblood 0.4.2, no data cache | 1,437 | 1,442 | 1,107 | 3,391 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,746 | 2,438 | 961 | 3,210 |
| Q7 | DuckDB 2.0.1 | 2,039 | 2,045 | 620 | 3,211 |
| Q7 | Pivot 0.1.2 | 2,272 | 2,685 | 483 | 3,194 |
| Q7 | Lakeserve 0.2.1 | 2,854 | 3,259 | 578 | 5,143 |
| Q7 | Polars 2.2.0 | 2,980 | 3,039 | 2,360 | 3,901 |
| Q7 | DataFusion 56.0.0, Parquet files | 4,111 | 5,078 | 4,214 | 3,902 |
| Q7 | ClickHouse 26.12.12.6 | 4,135 | 5,413 | 1,169 | 5,176 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,595 | 10,477 | 9,559 | 3,203 |
| Q8 | iceblood 0.4.2 | 1,250 | 1,255 | 101 | 1,039 |
| Q8 | iceblood 0.4.2, no data cache | 1,192 | 1,197 | 928 | 1,027 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,402 | 2,065 | 789 | 1,039 |
| Q8 | DuckDB 2.0.1 | 1,895 | 1,901 | 430 | 1,039 |
| Q8 | Lakeserve 0.2.1 | 2,396 | 2,776 | 383 | 2,318 |
| Q8 | Polars 2.2.0 | 1,507 | 1,566 | 1,177 | 1,035 |
| Q8 | DataFusion 56.0.0, Parquet files | 2,797 | 3,632 | 2,688 | 1,037 |
| Q8 | ClickHouse 26.12.12.6 | 3,887 | 5,177 | 711 | 1,798 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,338 | 7,295 | 6,290 | 1,036 |
| Q9 | iceblood 0.4.2 | 1,185 | 1,188 | 453 | 1,440 |
| Q9 | iceblood 0.4.2, no data cache | 1,079 | 1,082 | 896 | 1,436 |
| Q9 | DuckDB 2.0.1, Parquet files | 5,321 | 5,697 | 4,164 | 1,450 |
| Q9 | DuckDB 2.0.1 | 4,117 | 4,120 | 2,958 | 1,449 |
| Q9 | Lakeserve 0.2.1 | 2,961 | 3,126 | 1,724 | 3,519 |
| Q9 | Polars 2.2.0 | 5,231 | 5,287 | 5,347 | 7,594 |
| Q9 | DataFusion 56.0.0, Parquet files | 3,317 | 3,792 | 3,381 | 9,799 |
| Q9 | ClickHouse 26.12.12.6 | 6,829 | 7,336 | 4,209 | 2,524 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,270 | 4,756 | 4,084 | 9,801 |
| Q10 | iceblood 0.4.2 | 1,284 | 1,290 | 103 | 402 |
| Q10 | iceblood 0.4.2, no data cache | 1,332 | 1,338 | 913 | 366 |
| Q10 | DuckDB 2.0.1, Parquet files | 2,261 | 3,356 | 963 | 391 |
| Q10 | DuckDB 2.0.1 | 2,656 | 2,664 | 353 | 380 |
| Q10 | Lakeserve 0.2.1 | 3,602 | 4,225 | 443 | 1,976 |
| Q10 | Polars 2.2.0 | 2,127 | 2,188 | 1,758 | 392 |
| Q10 | DataFusion 56.0.0, Parquet files | 3,295 | 4,853 | 3,125 | 391 |
| Q10 | ClickHouse 26.12.12.6 | 6,105 | 8,056 | 1,400 | 2,228 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,799 | 8,158 | 6,946 | 386 |
| Q11 | iceblood 0.4.2 | 1,812 | 1,816 | 475 | 2,040 |
| Q11 | iceblood 0.4.2, no data cache | 2,002 | 2,006 | 1,947 | 2,033 |
| Q11 | DuckDB 2.0.1, Parquet files | 2,013 | 2,631 | 1,604 | 2,052 |
| Q11 | DuckDB 2.0.1 | 2,254 | 2,259 | 1,218 | 2,052 |
| Q11 | Pivot 0.1.2 | 4,346 | 4,718 | 2,769 | 2,030 |
| Q11 | Lakeserve 0.2.1 | 4,827 | 5,149 | 2,262 | 5,327 |
| Q11 | Polars 2.2.0 | 4,139 | 4,198 | 4,072 | 2,090 |
| Q11 | DataFusion 56.0.0, Parquet files | 11,318 | 12,227 | 11,558 | 4,152 |
| Q11 | ClickHouse 26.12.12.6 | 8,775 | 9,955 | 3,735 | 4,477 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 19,449 | 20,429 | 18,967 | 4,151 |
| Q12 | iceblood 0.4.2 | 791 | 800 | 25 | 455 |
| Q12 | iceblood 0.4.2, no data cache | 731 | 735 | 382 | 451 |
| Q12 | DuckDB 2.0.1, Parquet files | 930 | 1,404 | 339 | 457 |
| Q12 | DuckDB 2.0.1 | 1,274 | 1,278 | 145 | 456 |
| Q12 | Pivot 0.1.2 | 1,149 | 1,388 | 66 | 451 |
| Q12 | Lakeserve 0.2.1 | 1,376 | 1,636 | 138 | 914 |
| Q12 | Polars 2.2.0 | 1,423 | 1,481 | 884 | 457 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,227 | 1,917 | 1,174 | 456 |
| Q12 | ClickHouse 26.12.12.6 | 2,196 | 3,062 | 337 | 774 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,207 | 2,736 | 2,266 | 455 |
| Q13 | iceblood 0.4.2 | 2,126 | 2,132 | 172 | 4,016 |
| Q13 | iceblood 0.4.2, no data cache | 1,657 | 1,662 | 1,406 | 4,008 |
| Q13 | DuckDB 2.0.1, Parquet files | 2,693 | 3,577 | 1,464 | 4,015 |
| Q13 | DuckDB 2.0.1 | 2,863 | 2,870 | 1,060 | 4,014 |
| Q13 | Pivot 0.1.2 | 3,147 | 3,642 | 536 | 3,998 |
| Q13 | Lakeserve 0.2.1 | 3,316 | 3,829 | 1,217 | 6,610 |
| Q13 | Polars 2.2.0 | 3,225 | 3,285 | 2,501 | 4,013 |
| Q13 | DataFusion 56.0.0, Parquet files | 5,052 | 6,168 | 5,019 | 4,015 |
| Q13 | ClickHouse 26.12.12.6 | 6,404 | 8,089 | 1,560 | 7,424 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,869 | 19,019 | 17,827 | 4,002 |
| Q14 | iceblood 0.4.2 | 2,926 | 2,931 | 775 | 2,785 |
| Q14 | iceblood 0.4.2, no data cache | 4,135 | 4,140 | 3,400 | 4,252 |
| Q14 | DuckDB 2.0.1, Parquet files | 6,719 | 7,652 | 5,932 | 2,810 |
| Q14 | DuckDB 2.0.1 | 5,386 | 5,393 | 3,797 | 2,806 |
| Q14 | Lakeserve 0.2.1 | 6,348 | 7,000 | 3,662 | 6,150 |
| Q14 | Polars 2.2.0 | 11,110 | 11,169 | 9,067 | 5,566 |
| Q14 | DataFusion 56.0.0, Parquet files | 12,486 | 14,042 | 12,361 | 8,505 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 21,238 | 22,571 | 21,419 | 7,914 |
| Q15 | iceblood 0.4.2 | 864 | 868 | 32 | 95 |
| Q15 | iceblood 0.4.2, no data cache | 829 | 833 | 303 | 75 |
| Q15 | DuckDB 2.0.1, Parquet files | 1,075 | 1,730 | 489 | 94 |
| Q15 | DuckDB 2.0.1 | 1,492 | 1,497 | 236 | 84 |
| Q15 | Pivot 0.1.2 | 1,394 | 1,731 | 138 | 84 |
| Q15 | Lakeserve 0.2.1 | 1,051 | 1,485 | 115 | 246 |
| Q15 | Polars 2.2.0 | 1,284 | 1,344 | 844 | 94 |
| Q15 | DataFusion 56.0.0, Parquet files | 1,070 | 1,820 | 1,255 | 94 |
| Q15 | ClickHouse 26.12.12.6 | 2,271 | 3,434 | 514 | 507 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,887 | 2,750 | 1,922 | 75 |
| Q16 | iceblood 0.4.2 | 859 | 863 | 29 | 237 |
| Q16 | iceblood 0.4.2, no data cache | 742 | 747 | 427 | 238 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,346 | 2,148 | 540 | 254 |
| Q16 | DuckDB 2.0.1 | 1,643 | 1,649 | 135 | 244 |
| Q16 | Lakeserve 0.2.1 | 1,346 | 1,714 | 127 | 691 |
| Q16 | Polars 2.2.0 | 1,700 | 1,762 | 1,299 | 382 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,340 | 2,264 | 1,246 | 297 |
| Q16 | ClickHouse 26.12.12.6 | 3,982 | 5,450 | 771 | 1,022 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,543 | 3,526 | 2,593 | 262 |
| Q17 | iceblood 0.4.2 | 1,815 | 1,820 | 158 | 1,914 |
| Q17 | iceblood 0.4.2, no data cache | 1,662 | 1,667 | 1,523 | 1,899 |
| Q17 | DuckDB 2.0.1, Parquet files | 2,218 | 3,154 | 1,275 | 1,975 |
| Q17 | DuckDB 2.0.1 | 2,721 | 2,728 | 771 | 1,965 |
| Q17 | Lakeserve 0.2.1 | 3,502 | 4,091 | 702 | 3,953 |
| Q17 | Polars 2.2.0 | 3,085 | 3,144 | 3,534 | 2,087 |
| Q17 | DataFusion 56.0.0, Parquet files | 4,861 | 6,124 | 4,702 | 2,086 |
| Q17 | ClickHouse 26.12.12.6 | 5,388 | 7,064 | 1,295 | 4,081 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 12,169 | 13,536 | 12,656 | 1,672 |
| Q18 | iceblood 0.4.2 | 1,153 | 1,158 | 63 | 489 |
| Q18 | iceblood 0.4.2, no data cache | 1,223 | 1,228 | 584 | 476 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,575 | 2,457 | 781 | 528 |
| Q18 | DuckDB 2.0.1 | 2,020 | 2,027 | 305 | 518 |
| Q18 | Lakeserve 0.2.1 | 1,516 | 1,988 | 283 | 990 |
| Q18 | Polars 2.2.0 | 1,961 | 2,024 | 1,702 | 532 |
| Q18 | DataFusion 56.0.0, Parquet files | 1,417 | 2,357 | 1,403 | 532 |
| Q18 | ClickHouse 26.12.12.6 | 5,619 | 7,349 | 1,668 | 3,357 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,730 | 3,767 | 2,565 | 485 |
| Q19 | iceblood 0.4.2 | 1,404 | 1,409 | 108 | 2,107 |
| Q19 | iceblood 0.4.2, no data cache | 1,413 | 1,418 | 963 | 2,103 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,706 | 3,013 | 943 | 2,020 |
| Q19 | DuckDB 2.0.1 | 2,384 | 2,391 | 658 | 2,020 |
| Q19 | Pivot 0.1.2 | 2,174 | 2,634 | 262 | 2,004 |
| Q19 | Lakeserve 0.2.1 | 2,380 | 2,894 | 550 | 3,718 |
| Q19 | Polars 2.2.0 | 2,182 | 2,241 | 1,898 | 2,128 |
| Q19 | DataFusion 56.0.0, Parquet files | 3,535 | 4,631 | 3,445 | 2,128 |
| Q19 | ClickHouse 26.12.12.6 | 4,124 | 5,852 | 885 | 3,298 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,709 | 9,766 | 8,487 | 2,015 |
| Q20 | iceblood 0.4.2 | 528 | 532 | 15 | 126 |
| Q20 | iceblood 0.4.2, no data cache | 566 | 570 | 291 | 117 |
| Q20 | DuckDB 2.0.1, Parquet files | 885 | 1,294 | 272 | 127 |
| Q20 | DuckDB 2.0.1 | 907 | 911 | 83 | 116 |
| Q20 | Pivot 0.1.2 | 985 | 1,198 | 32 | 117 |
| Q20 | Lakeserve 0.2.1 | 813 | 1,082 | 77 | 226 |
| Q20 | Polars 2.2.0 | 1,123 | 1,180 | 939 | 128 |
| Q20 | DataFusion 56.0.0, Parquet files | 830 | 1,474 | 808 | 128 |
| Q20 | ClickHouse 26.12.12.6 | 3,031 | 3,879 | 614 | 1,113 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,100 | 1,723 | 1,273 | 63 |
| Q21 | iceblood 0.4.2 | 550 | 554 | 17 | 106 |
| Q21 | iceblood 0.4.2, no data cache | 543 | 547 | 175 | 103 |
| Q21 | DuckDB 2.0.1, Parquet files | 659 | 1,211 | 311 | 103 |
| Q21 | DuckDB 2.0.1 | 1,001 | 1,006 | 67 | 101 |
| Q21 | Pivot 0.1.2 | 1,164 | 1,487 | 32 | 101 |
| Q21 | Lakeserve 0.2.1 | 795 | 1,132 | 62 | 113 |
| Q21 | Polars 2.2.0 | 1,059 | 1,116 | 610 | 103 |
| Q21 | DataFusion 56.0.0, Parquet files | 2,378 | 2,999 | 2,543 | 103 |
| Q21 | ClickHouse 26.12.12.6 | 1,745 | 2,796 | 342 | 111 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,431 | 6,097 | 5,418 | 72 |
| Q22 | iceblood 0.4.2 | 689 | 693 | 121 | 304 |
| Q22 | iceblood 0.4.2, no data cache | 705 | 708 | 344 | 300 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,481 | 1,893 | 1,094 | 301 |
| Q22 | DuckDB 2.0.1 | 2,004 | 2,008 | 931 | 299 |
| Q22 | Lakeserve 0.2.1 | 1,175 | 1,468 | 498 | 341 |
| Q22 | Polars 2.2.0 | 3,487 | 3,544 | 3,229 | 300 |
| Q22 | DataFusion 56.0.0, Parquet files | 3,924 | 4,467 | 3,617 | 300 |
| Q22 | ClickHouse 26.12.12.6 | 2,163 | 3,010 | 919 | 324 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,908 | 8,665 | 8,026 | 271 |
| Q23 | iceblood 0.4.2 | 3,060 | 3,065 | 1,220 | 2,550 |
| Q23 | iceblood 0.4.2, no data cache | 3,222 | 3,227 | 2,693 | 3,037 |
| Q23 | DuckDB 2.0.1, Parquet files | 9,683 | 10,618 | 8,945 | 2,564 |
| Q23 | DuckDB 2.0.1 | 9,739 | 9,746 | 7,659 | 2,552 |
| Q23 | Lakeserve 0.2.1 | 5,843 | 6,372 | 4,112 | 5,107 |
| Q23 | Polars 2.2.0 | 9,781 | 9,840 | 8,939 | 3,800 |
| Q23 | DataFusion 56.0.0, Parquet files | 14,042 | 15,350 | 14,377 | 6,886 |
| Q23 | ClickHouse 26.12.12.6 | 16,513 | 18,294 | 12,286 | 7,871 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,194 | 19,455 | 17,974 | 6,604 |
| Q24 | iceblood 0.4.2 | 1,802 | 1,812 | 130 | 2,159 |
| Q24 | iceblood 0.4.2, no data cache | 1,827 | 1,831 | 1,314 | 2,149 |
| Q24 | DuckDB 2.0.1, Parquet files | 1,913 | 2,771 | 1,184 | 2,162 |
| Q24 | DuckDB 2.0.1 | 2,608 | 2,615 | 971 | 2,162 |
| Q24 | Pivot 0.1.2 | 2,471 | 2,932 | 469 | 2,144 |
| Q24 | Lakeserve 0.2.1 | 3,056 | 3,567 | 1,124 | 4,292 |
| Q24 | Polars 2.2.0 | 2,210 | 2,269 | 1,706 | 2,162 |
| Q24 | DataFusion 56.0.0, Parquet files | 8,429 | 9,610 | 8,283 | 4,301 |
| Q24 | ClickHouse 26.12.12.6 | 5,875 | 7,502 | 1,929 | 3,754 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 20,843 | 21,951 | 20,296 | 4,292 |
| Q25 | iceblood 0.4.2 | 1,633 | 1,638 | 142 | 1,741 |
| Q25 | iceblood 0.4.2, no data cache | 1,763 | 1,768 | 1,406 | 1,702 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,675 | 3,531 | 1,260 | 2,653 |
| Q25 | DuckDB 2.0.1 | 2,721 | 2,728 | 781 | 2,643 |
| Q25 | Pivot 0.1.2 | 2,821 | 3,291 | 394 | 2,627 |
| Q25 | Lakeserve 0.2.1 | 4,237 | 4,785 | 663 | 4,543 |
| Q25 | Polars 2.2.0 | 3,331 | 3,390 | 4,030 | 2,765 |
| Q25 | DataFusion 56.0.0, Parquet files | 5,399 | 6,647 | 4,966 | 2,765 |
| Q25 | ClickHouse 26.12.12.6 | 6,117 | 7,718 | 1,305 | 4,675 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,108 | 12,388 | 11,467 | 1,657 |
| Q26 | iceblood 0.4.2 | 655 | 659 | 31 | 425 |
| Q26 | iceblood 0.4.2, no data cache | 702 | 706 | 475 | 421 |
| Q26 | DuckDB 2.0.1, Parquet files | 914 | 1,610 | 464 | 420 |
| Q26 | DuckDB 2.0.1 | 1,343 | 1,349 | 132 | 410 |
| Q26 | Pivot 0.1.2 | 1,456 | 1,839 | 84 | 409 |
| Q26 | Lakeserve 0.2.1 | 1,172 | 1,585 | 137 | 820 |
| Q26 | Polars 2.2.0 | 1,667 | 1,724 | 1,015 | 436 |
| Q26 | DataFusion 56.0.0, Parquet files | 1,015 | 1,936 | 1,024 | 436 |
| Q26 | ClickHouse 26.12.12.6 | 4,472 | 5,815 | 730 | 2,809 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,120 | 3,022 | 2,200 | 411 |
| Q27 | iceblood 0.4.2 | 1,712 | 1,716 | 125 | 2,888 |
| Q27 | iceblood 0.4.2, no data cache | 1,520 | 1,525 | 1,195 | 2,878 |
| Q27 | DuckDB 2.0.1, Parquet files | 1,792 | 2,429 | 871 | 2,891 |
| Q27 | DuckDB 2.0.1 | 2,240 | 2,246 | 534 | 2,891 |
| Q27 | Pivot 0.1.2 | 2,359 | 2,717 | 472 | 2,873 |
| Q27 | Lakeserve 0.2.1 | 2,969 | 3,427 | 1,053 | 5,573 |
| Q27 | Polars 2.2.0 | 2,768 | 2,827 | 2,121 | 3,427 |
| Q27 | DataFusion 56.0.0, Parquet files | 4,324 | 5,229 | 4,780 | 10,238 |
| Q27 | ClickHouse 26.12.12.6 | 5,252 | 6,536 | 3,280 | 6,846 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,776 | 10,675 | 10,284 | 8,604 |
| Q28 | iceblood 0.4.2 | 1,219 | 1,221 | 514 | 1,694 |
| Q28 | iceblood 0.4.2, no data cache | 1,190 | 1,192 | 844 | 1,689 |
| Q28 | DuckDB 2.0.1, Parquet files | 3,374 | 3,524 | 2,987 | 1,703 |
| Q28 | DuckDB 2.0.1 | 3,187 | 3,189 | 2,619 | 1,703 |
| Q28 | Lakeserve 0.2.1 | 2,831 | 2,957 | 1,642 | 3,125 |
| Q28 | Polars 2.2.0 | 5,354 | 5,408 | 4,272 | 10,187 |
| Q28 | DataFusion 56.0.0, Parquet files | 3,411 | 3,803 | 3,442 | 10,089 |
| Q28 | ClickHouse 26.12.12.6 | 4,384 | 4,662 | 2,972 | 2,507 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,581 | 4,955 | 4,820 | 10,094 |
| Q29 | iceblood 0.4.2 | 1,915 | 1,920 | 211 | 2,298 |
| Q29 | iceblood 0.4.2, no data cache | 1,896 | 1,901 | 1,465 | 2,281 |
| Q29 | DuckDB 2.0.1, Parquet files | 2,437 | 3,261 | 1,376 | 2,282 |
| Q29 | DuckDB 2.0.1 | 2,951 | 2,958 | 923 | 2,278 |
| Q29 | Lakeserve 0.2.1 | 3,846 | 4,353 | 735 | 4,766 |
| Q29 | Polars 2.2.0 | 3,761 | 3,820 | 3,355 | 2,392 |
| Q29 | DataFusion 56.0.0, Parquet files | 5,605 | 6,898 | 5,801 | 2,391 |
| Q29 | ClickHouse 26.12.12.6 | 5,754 | 7,482 | 1,378 | 4,609 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 15,166 | 16,453 | 14,283 | 2,028 |
| Q30 | iceblood 0.4.2 | 734 | 738 | 44 | 155 |
| Q30 | iceblood 0.4.2, no data cache | 867 | 871 | 530 | 149 |
| Q30 | DuckDB 2.0.1, Parquet files | 1,139 | 1,788 | 629 | 143 |
| Q30 | DuckDB 2.0.1 | 1,214 | 1,219 | 163 | 143 |
| Q30 | Pivot 0.1.2 | 1,109 | 1,428 | 82 | 142 |
| Q30 | Lakeserve 0.2.1 | 1,224 | 1,533 | 312 | 245 |
| Q30 | Polars 2.2.0 | 1,919 | 1,976 | 1,842 | 147 |
| Q30 | DataFusion 56.0.0, Parquet files | 1,280 | 1,847 | 1,340 | 229 |
| Q30 | ClickHouse 26.12.12.6 | 3,538 | 4,643 | 1,033 | 236 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,342 | 2,972 | 2,186 | 227 |
| Q31 | iceblood 0.4.2 | 1,157 | 1,161 | 174 | 1,389 |
| Q31 | iceblood 0.4.2, no data cache | 1,107 | 1,111 | 844 | 1,381 |
| Q31 | DuckDB 2.0.1, Parquet files | 2,104 | 2,911 | 1,407 | 1,400 |
| Q31 | DuckDB 2.0.1 | 2,340 | 2,345 | 814 | 1,400 |
| Q31 | Pivot 0.1.2 | 1,812 | 2,146 | 543 | 1,380 |
| Q31 | Lakeserve 0.2.1 | 4,147 | 4,487 | 1,132 | 3,768 |
| Q31 | Polars 2.2.0 | 2,331 | 2,389 | 2,172 | 1,401 |
| Q31 | DataFusion 56.0.0, Parquet files | 10,607 | 11,675 | 10,802 | 4,145 |
| Q31 | ClickHouse 26.12.12.6 | 6,265 | 7,412 | 2,518 | 2,786 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 25,633 | 26,562 | 24,908 | 4,138 |
| Q32 | iceblood 0.4.2 | 517 | 521 | 9 | 114 |
| Q32 | iceblood 0.4.2, no data cache | 543 | 546 | 263 | 109 |
| Q32 | DuckDB 2.0.1, Parquet files | 994 | 1,408 | 377 | 121 |
| Q32 | DuckDB 2.0.1 | 1,051 | 1,055 | 43 | 104 |
| Q32 | Pivot 0.1.2 | 833 | 1,079 | 22 | 106 |
| Q32 | Lakeserve 0.2.1 | 913 | 1,208 | 70 | 233 |
| Q32 | Polars 2.2.0 | 1,843 | 1,900 | 1,474 | 231 |
| Q32 | DataFusion 56.0.0, Parquet files | 1,048 | 1,719 | 1,132 | 217 |
| Q32 | ClickHouse 26.12.12.6 | 3,290 | 4,251 | 756 | 916 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,235 | 2,846 | 1,989 | 135 |
| Q33 | iceblood 0.4.2 | 1,475 | 1,481 | 124 | 2,668 |
| Q33 | iceblood 0.4.2, no data cache | 1,719 | 1,725 | 1,189 | 2,610 |
| Q33 | DuckDB 2.0.1, Parquet files | 2,627 | 3,440 | 1,576 | 2,564 |
| Q33 | DuckDB 2.0.1 | 2,215 | 2,222 | 559 | 2,552 |
| Q33 | Pivot 0.1.2 | 2,461 | 2,966 | 446 | 2,533 |
| Q33 | Lakeserve 0.2.1 | 2,460 | 2,932 | 554 | 4,362 |
| Q33 | Polars 2.2.0 | 3,091 | 3,151 | 3,060 | 2,672 |
| Q33 | DataFusion 56.0.0, Parquet files | 3,285 | 4,757 | 3,207 | 2,677 |
| Q33 | ClickHouse 26.12.12.6 | 4,890 | 6,580 | 1,984 | 6,095 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,148 | 9,479 | 8,172 | 2,491 |
| Q34 | iceblood 0.4.2 | 923 | 928 | 99 | 519 |
| Q34 | iceblood 0.4.2, no data cache | 908 | 912 | 527 | 513 |
| Q34 | DuckDB 2.0.1, Parquet files | 1,444 | 2,123 | 722 | 533 |
| Q34 | DuckDB 2.0.1 | 1,916 | 1,922 | 427 | 533 |
| Q34 | Pivot 0.1.2 | 1,443 | 1,861 | 237 | 520 |
| Q34 | Lakeserve 0.2.1 | 1,886 | 2,304 | 551 | 2,434 |
| Q34 | Polars 2.2.0 | 1,790 | 1,848 | 1,463 | 875 |
| Q34 | DataFusion 56.0.0, Parquet files | 2,561 | 3,573 | 2,658 | 875 |
| Q34 | ClickHouse 26.12.12.6 | 2,778 | 4,162 | 692 | 2,602 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,131 | 10,096 | 8,820 | 524 |
| Q35 | iceblood 0.4.2 | 1,289 | 1,295 | 164 | 416 |
| Q35 | iceblood 0.4.2, no data cache | 1,272 | 1,277 | 853 | 378 |
| Q35 | DuckDB 2.0.1, Parquet files | 2,077 | 3,073 | 1,392 | 404 |
| Q35 | DuckDB 2.0.1 | 2,415 | 2,423 | 747 | 394 |
| Q35 | Lakeserve 0.2.1 | 2,701 | 3,232 | 663 | 2,006 |
| Q35 | Polars 2.2.0 | 2,009 | 2,070 | 1,706 | 404 |
| Q35 | DataFusion 56.0.0, Parquet files | 3,300 | 4,632 | 3,398 | 403 |
| Q35 | ClickHouse 26.12.12.6 | 5,848 | 7,893 | 1,602 | 2,227 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,875 | 8,293 | 7,103 | 396 |
| Q36 | iceblood 0.4.2 | 1,501 | 1,505 | 159 | 2,710 |
| Q36 | iceblood 0.4.2, no data cache | 1,690 | 1,694 | 1,087 | 2,694 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,981 | 2,480 | 1,079 | 2,706 |
| Q36 | DuckDB 2.0.1 | 1,970 | 1,975 | 668 | 2,706 |
| Q36 | Lakeserve 0.2.1 | 2,569 | 2,922 | 742 | 4,640 |
| Q36 | Polars 2.2.0 | 2,098 | 2,157 | 1,822 | 2,808 |
| Q36 | DataFusion 56.0.0, Parquet files | 3,946 | 4,680 | 3,823 | 8,383 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,260 | 9,024 | 8,386 | 8,051 |
| Q37 | iceblood 0.4.2 | 839 | 843 | 22 | 473 |
| Q37 | iceblood 0.4.2, no data cache | 792 | 796 | 535 | 462 |
| Q37 | DuckDB 2.0.1, Parquet files | 1,282 | 1,786 | 347 | 480 |
| Q37 | DuckDB 2.0.1 | 1,560 | 1,565 | 102 | 478 |
| Q37 | Pivot 0.1.2 | 1,747 | 2,028 | 306 | 461 |
| Q37 | Lakeserve 0.2.1 | 1,843 | 2,205 | 105 | 823 |
| Q37 | Polars 2.2.0 | 1,675 | 1,733 | 1,059 | 473 |
| Q37 | DataFusion 56.0.0, Parquet files | 2,751 | 3,463 | 2,933 | 473 |
| Q37 | ClickHouse 26.12.12.6 | 2,647 | 3,742 | 367 | 741 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,943 | 5,752 | 4,834 | 445 |
| Q38 | iceblood 0.4.2 | 1,211 | 1,216 | 317 | 383 |
| Q38 | iceblood 0.4.2, no data cache | 1,338 | 1,343 | 821 | 365 |
| Q38 | DuckDB 2.0.1, Parquet files | 2,210 | 2,923 | 1,488 | 394 |
| Q38 | DuckDB 2.0.1 | 2,337 | 2,343 | 937 | 385 |
| Q38 | Lakeserve 0.2.1 | 2,517 | 2,905 | 894 | 1,960 |
| Q38 | Polars 2.2.0 | 1,922 | 1,981 | 1,765 | 390 |
| Q38 | DataFusion 56.0.0, Parquet files | 3,316 | 4,365 | 3,470 | 408 |
| Q38 | ClickHouse 26.12.12.6 | 4,582 | 5,939 | 2,199 | 2,347 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,542 | 7,701 | 6,571 | 407 |
| Q39 | iceblood 0.4.2 | 498 | 502 | 70 | 91 |
| Q39 | iceblood 0.4.2, no data cache | 587 | 591 | 350 | 88 |
| Q39 | DuckDB 2.0.1, Parquet files | 1,034 | 1,588 | 520 | 88 |
| Q39 | DuckDB 2.0.1 | 1,148 | 1,153 | 250 | 86 |
| Q39 | Lakeserve 0.2.1 | 854 | 1,198 | 162 | 97 |
| Q39 | Polars 2.2.0 | 1,067 | 1,125 | 1,053 | 89 |
| Q39 | DataFusion 56.0.0, Parquet files | 3,838 | 4,666 | 3,747 | 144 |
| Q39 | ClickHouse 26.12.12.6 | 1,974 | 3,091 | 739 | 93 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,319 | 6,963 | 6,439 | 61 |
| Q40 | iceblood 0.4.2 | 597 | 602 | 16 | 213 |
| Q40 | iceblood 0.4.2, no data cache | 580 | 584 | 289 | 180 |
| Q40 | DuckDB 2.0.1, Parquet files | 1,078 | 1,850 | 389 | 153 |
| Q40 | DuckDB 2.0.1 | 1,457 | 1,463 | 83 | 141 |
| Q40 | Lakeserve 0.2.1 | 1,115 | 1,490 | 135 | 469 |
| Q40 | Polars 2.2.0 | 1,111 | 1,170 | 684 | 214 |
| Q40 | DataFusion 56.0.0, Parquet files | 1,040 | 1,992 | 1,050 | 213 |
| Q40 | ClickHouse 26.12.12.6 | 3,276 | 4,583 | 662 | 991 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,673 | 2,619 | 1,733 | 182 |
| Q41 | iceblood 0.4.2 | 345 | 347 | 10 | 3 |
| Q41 | iceblood 0.4.2, no data cache | 355 | 357 | 245 | 3 |
| Q41 | DuckDB 2.0.1, Parquet files | 333 | 477 | 150 | 1 |
| Q41 | DuckDB 2.0.1 | 401 | 403 | 31 | 1 |
| Q41 | Lakeserve 0.2.1 | 441 | 568 | 32 | 6 |
| Q41 | Polars 2.2.0 | 1,166 | 1,221 | 1,016 | 3 |
| Q41 | DataFusion 56.0.0, Parquet files | 261 | 465 | 268 | 2 |
| Q41 | ClickHouse 26.12.12.6 | 582 | 879 | 249 | 4 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 548 | 744 | 514 | 2 |
| Q42 | iceblood 0.4.2 | 1,107 | 1,111 | 73 | 1,852 |
| Q42 | iceblood 0.4.2, no data cache | 1,421 | 1,424 | 809 | 1,848 |
| Q42 | DuckDB 2.0.1, Parquet files | 1,225 | 1,721 | 534 | 1,774 |
| Q42 | DuckDB 2.0.1 | 1,690 | 1,694 | 354 | 1,774 |
| Q42 | Pivot 0.1.2 | 1,398 | 1,625 | 147 | 1,758 |
| Q42 | Lakeserve 0.2.1 | 2,094 | 2,367 | 372 | 3,058 |
| Q42 | Polars 2.2.0 | 1,954 | 2,013 | 1,472 | 1,880 |
| Q42 | DataFusion 56.0.0, Parquet files | 2,964 | 3,704 | 2,844 | 1,880 |
| Q42 | ClickHouse 26.12.12.6 | 2,797 | 3,747 | 584 | 2,649 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,322 | 7,025 | 6,149 | 1,769 |
| Q43 | iceblood 0.4.2 | 854 | 858 | 152 | 713 |
| Q43 | iceblood 0.4.2, no data cache | 845 | 848 | 501 | 704 |
| Q43 | DuckDB 2.0.1, Parquet files | 1,011 | 1,475 | 703 | 722 |
| Q43 | DuckDB 2.0.1 | 1,320 | 1,324 | 505 | 722 |
| Q43 | Pivot 0.1.2 | 1,546 | 1,808 | 758 | 708 |
| Q43 | Lakeserve 0.2.1 | 1,579 | 1,848 | 490 | 2,404 |
| Q43 | Polars 2.2.0 | 1,476 | 1,536 | 1,107 | 718 |
| Q43 | DataFusion 56.0.0, Parquet files | 2,403 | 3,044 | 2,494 | 717 |
| Q43 | ClickHouse 26.12.12.6 | 3,351 | 4,191 | 672 | 1,749 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,057 | 6,817 | 6,153 | 717 |
| Q44 | iceblood 0.4.2 | 1,626 | 1,629 | 125 | 1,957 |
| Q44 | iceblood 0.4.2, no data cache | 1,578 | 1,581 | 1,350 | 1,985 |
| Q44 | DuckDB 2.0.1, Parquet files | 2,453 | 2,745 | 1,662 | 1,957 |
| Q44 | DuckDB 2.0.1 | 1,481 | 1,484 | 609 | 1,957 |
| Q44 | Pivot 0.1.2 | 1,750 | 1,906 | 510 | 1,940 |
| Q44 | Lakeserve 0.2.1 | 3,266 | 3,456 | 434 | 3,274 |
| Q44 | Polars 2.2.0 | 3,470 | 3,526 | 3,859 | 2,898 |
| Q44 | DataFusion 56.0.0, Parquet files | 7,653 | 8,195 | 7,632 | 4,638 |
| Q44 | ClickHouse 26.12.12.6 | 3,628 | 4,157 | 1,071 | 3,325 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,568 | 12,110 | 11,622 | 4,638 |
| Q45 | iceblood 0.4.2 | 1,092 | 1,096 | 90 | 429 |
| Q45 | iceblood 0.4.2, no data cache | 1,423 | 1,428 | 1,017 | 721 |
| Q45 | DuckDB 2.0.1, Parquet files | 1,319 | 1,986 | 707 | 429 |
| Q45 | DuckDB 2.0.1 | 1,710 | 1,716 | 292 | 429 |
| Q45 | Pivot 0.1.2 | 1,656 | 2,036 | 174 | 423 |
| Q45 | Lakeserve 0.2.1 | 1,539 | 1,986 | 186 | 846 |
| Q45 | Polars 2.2.0 | 1,476 | 1,536 | 902 | 429 |
| Q45 | DataFusion 56.0.0, Parquet files | 1,577 | 2,472 | 1,391 | 429 |
| Q45 | ClickHouse 26.12.12.6 | 2,771 | 4,145 | 604 | 769 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,251 | 3,986 | 3,136 | 427 |
| Q46 | iceblood 0.4.2 | 1,697 | 1,702 | 199 | 1,906 |
| Q46 | iceblood 0.4.2, no data cache | 1,984 | 1,989 | 1,432 | 1,961 |
| Q46 | DuckDB 2.0.1, Parquet files | 1,798 | 2,596 | 1,369 | 1,905 |
| Q46 | DuckDB 2.0.1 | 2,514 | 2,521 | 926 | 1,905 |
| Q46 | Pivot 0.1.2 | 2,273 | 2,695 | 440 | 1,890 |
| Q46 | Lakeserve 0.2.1 | 2,616 | 3,108 | 1,049 | 4,326 |
| Q46 | Polars 2.2.0 | 2,424 | 2,482 | 2,198 | 2,078 |
| Q46 | DataFusion 56.0.0, Parquet files | 3,717 | 4,807 | 3,836 | 2,081 |
| Q46 | ClickHouse 26.12.12.6 | 4,848 | 6,508 | 1,095 | 4,161 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,600 | 12,646 | 11,343 | 1,902 |
| Q47 | iceblood 0.4.2 | 1,171 | 1,175 | 396 | 1,630 |
| Q47 | iceblood 0.4.2, no data cache | 1,159 | 1,163 | 788 | 1,622 |
| Q47 | DuckDB 2.0.1, Parquet files | 2,123 | 2,702 | 1,625 | 1,553 |
| Q47 | DuckDB 2.0.1 | 2,545 | 2,550 | 1,439 | 1,553 |
| Q47 | Lakeserve 0.2.1 | 2,513 | 2,857 | 1,324 | 3,362 |
| Q47 | Polars 2.2.0 | 2,580 | 2,637 | 2,417 | 1,658 |
| Q47 | DataFusion 56.0.0, Parquet files | 9,826 | 10,736 | 9,971 | 4,934 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 23,686 | 24,497 | 23,740 | 4,600 |
| Q48 | iceblood 0.4.2 | 1,260 | 1,265 | 144 | 2,281 |
| Q48 | iceblood 0.4.2, no data cache | 1,244 | 1,248 | 952 | 2,276 |
| Q48 | DuckDB 2.0.1, Parquet files | 1,820 | 2,512 | 1,166 | 2,218 |
| Q48 | DuckDB 2.0.1 | 2,412 | 2,418 | 906 | 2,218 |
| Q48 | Pivot 0.1.2 | 2,156 | 2,589 | 411 | 2,202 |
| Q48 | Lakeserve 0.2.1 | 2,702 | 3,078 | 875 | 4,585 |
| Q48 | Polars 2.2.0 | 2,056 | 2,114 | 1,830 | 2,296 |
| Q48 | DataFusion 56.0.0, Parquet files | 4,182 | 5,142 | 3,811 | 2,296 |
| Q48 | ClickHouse 26.12.12.6 | 5,166 | 6,495 | 1,599 | 5,455 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 13,429 | 14,309 | 13,205 | 2,210 |
| Q49 | iceblood 0.4.2 | 1,917 | 1,944 | 167 | 4,049 |
| Q49 | iceblood 0.4.2, no data cache | 2,156 | 2,163 | 1,565 | 4,034 |
| Q49 | DuckDB 2.0.1, Parquet files | 3,271 | 4,495 | 1,512 | 4,299 |
| Q49 | DuckDB 2.0.1 | 3,275 | 3,285 | 956 | 4,349 |
| Q49 | Lakeserve 0.2.1 | 3,049 | 3,761 | 841 | 6,700 |
| Q49 | Polars 2.2.0 | 4,014 | 4,076 | 3,972 | 4,464 |
| Q49 | DataFusion 56.0.0, Parquet files | 3,899 | 5,599 | 4,327 | 4,466 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,032 | 12,823 | 10,641 | 4,274 |
| Q50 | iceblood 0.4.2 | 1,608 | 1,612 | 141 | 1,594 |
| Q50 | iceblood 0.4.2, no data cache | 1,364 | 1,368 | 1,002 | 1,581 |
| Q50 | DuckDB 2.0.1, Parquet files | 1,764 | 2,333 | 1,139 | 1,504 |
| Q50 | DuckDB 2.0.1 | 2,055 | 2,060 | 847 | 1,504 |
| Q50 | Pivot 0.1.2 | 2,231 | 2,505 | 219 | 1,487 |
| Q50 | Lakeserve 0.2.1 | 2,514 | 2,847 | 622 | 3,121 |
| Q50 | Polars 2.2.0 | 2,337 | 2,395 | 2,237 | 1,614 |
| Q50 | DataFusion 56.0.0, Parquet files | 3,966 | 4,920 | 3,886 | 1,614 |
| Q50 | ClickHouse 26.12.12.6 | 3,097 | 4,237 | 737 | 2,953 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,623 | 8,416 | 7,871 | 1,497 |
| Q51 | iceblood 0.4.2 | 1,735 | 1,739 | 471 | 1,953 |
| Q51 | iceblood 0.4.2, no data cache | 1,712 | 1,716 | 1,329 | 1,944 |
| Q51 | DuckDB 2.0.1, Parquet files | 4,028 | 4,678 | 4,488 | 1,869 |
| Q51 | DuckDB 2.0.1 | 5,074 | 5,079 | 3,386 | 1,869 |
| Q51 | Lakeserve 0.2.1 | 5,570 | 5,923 | 3,543 | 3,502 |
| Q51 | Polars 2.2.0 | 3,739 | 3,797 | 3,714 | 1,974 |
| Q51 | DataFusion 56.0.0, Parquet files | 6,249 | 7,183 | 6,844 | 1,975 |
| Q51 | ClickHouse 26.12.12.6 | 5,803 | 6,850 | 2,274 | 3,046 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,396 | 9,385 | 8,532 | 1,863 |
| Q52 | iceblood 0.4.2 | 1,133 | 1,136 | 73 | 1,854 |
| Q52 | iceblood 0.4.2, no data cache | 1,187 | 1,190 | 963 | 1,849 |
| Q52 | DuckDB 2.0.1, Parquet files | 1,370 | 1,901 | 568 | 1,775 |
| Q52 | DuckDB 2.0.1 | 1,608 | 1,612 | 353 | 1,775 |
| Q52 | Pivot 0.1.2 | 1,609 | 1,865 | 148 | 1,758 |
| Q52 | Lakeserve 0.2.1 | 2,263 | 2,603 | 369 | 3,004 |
| Q52 | Polars 2.2.0 | 2,446 | 2,506 | 1,585 | 1,880 |
| Q52 | DataFusion 56.0.0, Parquet files | 3,424 | 4,190 | 3,091 | 1,880 |
| Q52 | ClickHouse 26.12.12.6 | 3,062 | 4,006 | 598 | 2,650 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,977 | 7,737 | 7,087 | 1,769 |
| Q53 | iceblood 0.4.2 | 1,110 | 1,114 | 85 | 1,642 |
| Q53 | iceblood 0.4.2, no data cache | 1,056 | 1,059 | 661 | 1,631 |
| Q53 | DuckDB 2.0.1, Parquet files | 1,312 | 1,907 | 698 | 1,554 |
| Q53 | DuckDB 2.0.1 | 1,739 | 1,744 | 436 | 1,553 |
| Q53 | Lakeserve 0.2.1 | 2,223 | 2,585 | 513 | 3,279 |
| Q53 | Polars 2.2.0 | 1,945 | 2,002 | 1,888 | 1,658 |
| Q53 | DataFusion 56.0.0, Parquet files | 3,049 | 3,874 | 2,895 | 1,658 |
| Q53 | ClickHouse 26.12.12.6 | 3,569 | 4,674 | 697 | 2,994 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,941 | 8,854 | 7,976 | 1,548 |
| Q54 | iceblood 0.4.2 | 1,460 | 1,466 | 82 | 823 |
| Q54 | iceblood 0.4.2, no data cache | 1,604 | 1,610 | 965 | 793 |
| Q54 | DuckDB 2.0.1, Parquet files | 3,084 | 4,378 | 1,121 | 1,475 |
| Q54 | DuckDB 2.0.1 | 2,444 | 2,453 | 340 | 1,464 |
| Q54 | Pivot 0.1.2 | 3,027 | 3,823 | 357 | 1,445 |
| Q54 | Lakeserve 0.2.1 | 3,766 | 4,417 | 517 | 3,596 |
| Q54 | Polars 2.2.0 | 2,542 | 2,604 | 2,285 | 1,473 |
| Q54 | DataFusion 56.0.0, Parquet files | 4,089 | 6,236 | 4,456 | 1,472 |
| Q54 | ClickHouse 26.12.12.6 | 5,754 | 8,083 | 1,369 | 4,325 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,316 | 9,008 | 7,145 | 728 |
| Q55 | iceblood 0.4.2 | 1,195 | 1,198 | 73 | 1,852 |
| Q55 | iceblood 0.4.2, no data cache | 1,523 | 1,526 | 1,309 | 1,844 |
| Q55 | DuckDB 2.0.1, Parquet files | 1,250 | 1,749 | 544 | 1,775 |
| Q55 | DuckDB 2.0.1 | 1,510 | 1,514 | 352 | 1,774 |
| Q55 | Pivot 0.1.2 | 1,411 | 1,734 | 150 | 1,758 |
| Q55 | Lakeserve 0.2.1 | 2,019 | 2,277 | 372 | 3,039 |
| Q55 | Polars 2.2.0 | 1,955 | 2,012 | 1,479 | 1,880 |
| Q55 | DataFusion 56.0.0, Parquet files | 2,996 | 3,832 | 3,392 | 1,880 |
| Q55 | ClickHouse 26.12.12.6 | 2,672 | 3,469 | 575 | 2,650 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,694 | 7,358 | 6,905 | 1,769 |
| Q56 | iceblood 0.4.2 | 1,515 | 1,521 | 118 | 2,673 |
| Q56 | iceblood 0.4.2, no data cache | 1,494 | 1,499 | 1,208 | 2,617 |
| Q56 | DuckDB 2.0.1, Parquet files | 3,104 | 3,861 | 1,562 | 2,571 |
| Q56 | DuckDB 2.0.1 | 2,480 | 2,487 | 522 | 2,560 |
| Q56 | Pivot 0.1.2 | 2,528 | 3,050 | 291 | 2,540 |
| Q56 | Lakeserve 0.2.1 | 2,558 | 3,074 | 541 | 4,264 |
| Q56 | Polars 2.2.0 | 3,112 | 3,173 | 3,145 | 2,679 |
| Q56 | DataFusion 56.0.0, Parquet files | 3,050 | 4,234 | 3,261 | 2,684 |
| Q56 | ClickHouse 26.12.12.6 | 4,893 | 6,594 | 1,866 | 5,204 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,054 | 9,496 | 8,023 | 2,482 |
| Q57 | iceblood 0.4.2 | 636 | 640 | 141 | 279 |
| Q57 | iceblood 0.4.2, no data cache | 627 | 631 | 356 | 264 |
| Q57 | DuckDB 2.0.1, Parquet files | 1,129 | 1,803 | 763 | 269 |
| Q57 | DuckDB 2.0.1 | 1,450 | 1,455 | 503 | 261 |
| Q57 | Lakeserve 0.2.1 | 1,273 | 1,616 | 566 | 743 |
| Q57 | Polars 2.2.0 | 1,514 | 1,572 | 1,310 | 268 |
| Q57 | DataFusion 56.0.0, Parquet files | 3,368 | 4,252 | 3,577 | 774 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,748 | 8,590 | 7,551 | 653 |
| Q58 | iceblood 0.4.2 | 1,756 | 1,761 | 122 | 2,442 |
| Q58 | iceblood 0.4.2, no data cache | 1,372 | 1,376 | 926 | 2,374 |
| Q58 | DuckDB 2.0.1, Parquet files | 2,796 | 3,489 | 1,456 | 2,335 |
| Q58 | DuckDB 2.0.1 | 2,590 | 2,596 | 517 | 2,323 |
| Q58 | Pivot 0.1.2 | 2,457 | 2,862 | 355 | 2,304 |
| Q58 | Lakeserve 0.2.1 | 3,120 | 3,531 | 504 | 4,148 |
| Q58 | Polars 2.2.0 | 2,973 | 3,032 | 2,714 | 2,442 |
| Q58 | DataFusion 56.0.0, Parquet files | 4,887 | 6,022 | 4,901 | 3,141 |
| Q58 | ClickHouse 26.12.12.6 | 6,061 | 7,476 | 1,971 | 4,281 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,977 | 10,164 | 8,392 | 2,249 |
| Q59 | iceblood 0.4.2 | 890 | 893 | 321 | 711 |
| Q59 | iceblood 0.4.2, no data cache | 917 | 921 | 539 | 705 |
| Q59 | DuckDB 2.0.1, Parquet files | 2,128 | 2,562 | 1,813 | 722 |
| Q59 | DuckDB 2.0.1 | 1,672 | 1,676 | 807 | 722 |
| Q59 | Pivot 0.1.2 | 3,509 | 3,782 | 2,751 | 708 |
| Q59 | Lakeserve 0.2.1 | 2,424 | 2,682 | 968 | 2,413 |
| Q59 | Polars 2.2.0 | 2,884 | 2,942 | 2,760 | 718 |
| Q59 | DataFusion 56.0.0, Parquet files | 7,194 | 7,908 | 7,463 | 1,414 |
| Q59 | ClickHouse 26.12.12.6 | 4,494 | 5,310 | 1,850 | 1,749 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,684 | 12,412 | 11,653 | 1,414 |
| Q60 | iceblood 0.4.2 | 1,494 | 1,499 | 151 | 2,664 |
| Q60 | iceblood 0.4.2, no data cache | 1,710 | 1,715 | 1,207 | 2,621 |
| Q60 | DuckDB 2.0.1, Parquet files | 2,994 | 3,930 | 1,700 | 2,564 |
| Q60 | DuckDB 2.0.1 | 2,217 | 2,224 | 595 | 2,552 |
| Q60 | Pivot 0.1.2 | 2,413 | 2,916 | 400 | 2,533 |
| Q60 | Lakeserve 0.2.1 | 2,473 | 2,949 | 584 | 4,471 |
| Q60 | Polars 2.2.0 | 3,133 | 3,193 | 3,933 | 2,671 |
| Q60 | DataFusion 56.0.0, Parquet files | 3,100 | 4,290 | 3,005 | 2,676 |
| Q60 | ClickHouse 26.12.12.6 | 4,923 | 6,453 | 1,928 | 6,181 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,182 | 9,394 | 7,997 | 2,517 |
| Q61 | iceblood 0.4.2 | 1,729 | 1,735 | 217 | 2,484 |
| Q61 | iceblood 0.4.2, no data cache | 2,075 | 2,081 | 1,763 | 3,734 |
| Q61 | DuckDB 2.0.1, Parquet files | 3,019 | 4,002 | 1,929 | 2,393 |
| Q61 | DuckDB 2.0.1 | 2,486 | 2,494 | 690 | 2,393 |
| Q61 | Lakeserve 0.2.1 | 2,331 | 2,957 | 819 | 4,130 |
| Q61 | Polars 2.2.0 | 2,406 | 2,467 | 2,029 | 2,500 |
| Q61 | DataFusion 56.0.0, Parquet files | 3,745 | 4,896 | 3,641 | 4,605 |
| Q61 | ClickHouse 26.12.12.6 | 6,259 | 8,229 | 2,439 | 3,650 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,075 | 11,424 | 10,306 | 4,378 |
| Q62 | iceblood 0.4.2 | 580 | 585 | 70 | 253 |
| Q62 | iceblood 0.4.2, no data cache | 613 | 618 | 282 | 250 |
| Q62 | DuckDB 2.0.1, Parquet files | 761 | 1,527 | 477 | 256 |
| Q62 | DuckDB 2.0.1 | 1,192 | 1,198 | 191 | 256 |
| Q62 | Pivot 0.1.2 | 1,251 | 1,665 | 256 | 251 |
| Q62 | Lakeserve 0.2.1 | 909 | 1,389 | 202 | 580 |
| Q62 | Polars 2.2.0 | 1,041 | 1,100 | 595 | 280 |
| Q62 | DataFusion 56.0.0, Parquet files | 1,354 | 2,163 | 1,399 | 280 |
| Q62 | ClickHouse 26.12.12.6 | 2,632 | 3,879 | 579 | 475 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,069 | 3,830 | 3,061 | 253 |
| Q63 | iceblood 0.4.2 | 1,021 | 1,025 | 84 | 1,644 |
| Q63 | iceblood 0.4.2, no data cache | 969 | 973 | 688 | 1,639 |
| Q63 | DuckDB 2.0.1, Parquet files | 1,315 | 1,901 | 672 | 1,553 |
| Q63 | DuckDB 2.0.1 | 1,497 | 1,502 | 438 | 1,553 |
| Q63 | Lakeserve 0.2.1 | 2,186 | 2,531 | 518 | 3,333 |
| Q63 | Polars 2.2.0 | 1,807 | 1,866 | 1,436 | 1,658 |
| Q63 | DataFusion 56.0.0, Parquet files | 2,795 | 3,523 | 2,671 | 1,658 |
| Q63 | ClickHouse 26.12.12.6 | 3,006 | 3,974 | 675 | 2,995 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,526 | 8,355 | 7,496 | 1,548 |
| Q64 | iceblood 0.4.2 | 2,807 | 2,816 | 245 | 4,800 |
| Q64 | iceblood 0.4.2, no data cache | 3,498 | 3,507 | 3,075 | 4,985 |
| Q64 | DuckDB 2.0.1, Parquet files | 5,215 | 6,940 | 3,851 | 4,717 |
| Q64 | DuckDB 2.0.1 | 4,772 | 4,786 | 1,729 | 4,717 |
| Q64 | Pivot 0.1.2 | 4,965 | 6,063 | 699 | 4,689 |
| Q64 | Lakeserve 0.2.1 | 5,350 | 6,315 | 1,447 | 7,391 |
| Q64 | Polars 2.2.0 | 5,956 | 6,020 | 5,597 | 4,840 |
| Q64 | DataFusion 56.0.0, Parquet files | 17,166 | 19,280 | 17,958 | 10,164 |
| Q64 | ClickHouse 26.12.12.6 | 11,173 | 14,488 | 4,933 | 6,602 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 47,286 | 49,670 | 47,330 | 9,398 |
| Q65 | iceblood 0.4.2 | 1,379 | 1,383 | 412 | 1,645 |
| Q65 | iceblood 0.4.2, no data cache | 1,352 | 1,356 | 1,466 | 1,640 |
| Q65 | DuckDB 2.0.1, Parquet files | 2,619 | 3,186 | 2,259 | 1,560 |
| Q65 | DuckDB 2.0.1 | 2,066 | 2,071 | 1,018 | 1,560 |
| Q65 | Pivot 0.1.2 | 2,896 | 3,210 | 1,671 | 1,544 |
| Q65 | Lakeserve 0.2.1 | 3,299 | 3,619 | 1,532 | 3,351 |
| Q65 | Polars 2.2.0 | 2,068 | 2,127 | 1,640 | 1,665 |
| Q65 | DataFusion 56.0.0, Parquet files | 5,749 | 6,575 | 5,718 | 3,302 |
| Q65 | ClickHouse 26.12.12.6 | 4,085 | 5,173 | 1,761 | 2,998 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 12,440 | 13,279 | 12,331 | 3,080 |
| Q66 | iceblood 0.4.2 | 898 | 903 | 99 | 979 |
| Q66 | iceblood 0.4.2, no data cache | 876 | 881 | 593 | 984 |
| Q66 | DuckDB 2.0.1, Parquet files | 1,555 | 2,343 | 907 | 1,061 |
| Q66 | DuckDB 2.0.1 | 1,661 | 1,668 | 321 | 1,053 |
| Q66 | Lakeserve 0.2.1 | 1,281 | 1,754 | 396 | 2,282 |
| Q66 | Polars 2.2.0 | 1,656 | 1,715 | 1,393 | 1,057 |
| Q66 | DataFusion 56.0.0, Parquet files | 1,509 | 2,528 | 1,634 | 1,058 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,292 | 4,271 | 3,324 | 979 |
| Q67 | iceblood 0.4.2 | 1,576 | 1,580 | 813 | 1,894 |
| Q67 | iceblood 0.4.2, no data cache | 1,648 | 1,652 | 1,235 | 1,895 |
| Q67 | DuckDB 2.0.1, Parquet files | 7,190 | 7,766 | 6,792 | 1,821 |
| Q67 | DuckDB 2.0.1 | 7,596 | 7,601 | 6,362 | 1,821 |
| Q67 | Lakeserve 0.2.1 | 3,832 | 4,141 | 2,792 | 4,115 |
| Q67 | Polars 2.2.0 | 7,626 | 7,684 | 7,407 | 1,928 |
| Q67 | DataFusion 56.0.0, Parquet files | 33,095 | 33,924 | 33,480 | 1,928 |
| Q67 | ClickHouse 26.12.12.6 | 44,509 | 45,587 | 43,009 | 4,548 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 36,736 | 37,556 | 36,871 | 1,814 |
| Q68 | iceblood 0.4.2 | 2,363 | 2,368 | 168 | 3,290 |
| Q68 | iceblood 0.4.2, no data cache | 2,262 | 2,267 | 1,466 | 3,279 |
| Q68 | DuckDB 2.0.1, Parquet files | 2,140 | 3,058 | 1,338 | 3,042 |
| Q68 | DuckDB 2.0.1 | 2,584 | 2,591 | 935 | 3,042 |
| Q68 | Pivot 0.1.2 | 2,789 | 3,276 | 453 | 3,025 |
| Q68 | Lakeserve 0.2.1 | 2,807 | 3,298 | 853 | 5,857 |
| Q68 | Polars 2.2.0 | 2,971 | 3,030 | 2,160 | 3,213 |
| Q68 | DataFusion 56.0.0, Parquet files | 4,140 | 5,231 | 4,168 | 3,216 |
| Q68 | ClickHouse 26.12.12.6 | 4,469 | 6,049 | 1,085 | 6,132 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,452 | 12,519 | 11,542 | 3,037 |
| Q69 | iceblood 0.4.2 | 1,272 | 1,277 | 87 | 405 |
| Q69 | iceblood 0.4.2, no data cache | 1,205 | 1,210 | 836 | 372 |
| Q69 | DuckDB 2.0.1, Parquet files | 2,214 | 3,289 | 992 | 394 |
| Q69 | DuckDB 2.0.1 | 2,626 | 2,634 | 398 | 383 |
| Q69 | Pivot 0.1.2 | 2,440 | 2,974 | 187 | 365 |
| Q69 | Lakeserve 0.2.1 | 3,160 | 3,741 | 444 | 1,991 |
| Q69 | Polars 2.2.0 | 1,959 | 2,020 | 1,444 | 392 |
| Q69 | DataFusion 56.0.0, Parquet files | 3,187 | 4,798 | 3,334 | 392 |
| Q69 | ClickHouse 26.12.12.6 | 6,067 | 8,016 | 1,475 | 2,309 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,471 | 7,762 | 6,519 | 386 |
| Q70 | iceblood 0.4.2 | 1,156 | 1,160 | 266 | 1,020 |
| Q70 | iceblood 0.4.2, no data cache | 1,103 | 1,106 | 867 | 1,012 |
| Q70 | DuckDB 2.0.1, Parquet files | 1,733 | 2,193 | 1,224 | 1,029 |
| Q70 | DuckDB 2.0.1 | 1,468 | 1,472 | 521 | 1,029 |
| Q70 | Lakeserve 0.2.1 | 2,381 | 2,632 | 774 | 2,251 |
| Q70 | Polars 2.2.0 | 2,797 | 2,853 | 2,184 | 2,049 |
| Q70 | DataFusion 56.0.0, Parquet files | 5,334 | 5,987 | 5,514 | 2,029 |
| Q70 | ClickHouse 26.12.12.6 | 3,714 | 4,560 | 1,413 | 1,775 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,925 | 12,749 | 11,857 | 2,028 |
| Q71 | iceblood 0.4.2 | 1,512 | 1,517 | 130 | 2,478 |
| Q71 | iceblood 0.4.2, no data cache | 1,561 | 1,566 | 944 | 2,448 |
| Q71 | DuckDB 2.0.1, Parquet files | 2,538 | 3,272 | 1,090 | 2,491 |
| Q71 | DuckDB 2.0.1 | 2,978 | 2,985 | 583 | 2,480 |
| Q71 | Pivot 0.1.2 | 2,450 | 2,897 | 392 | 2,461 |
| Q71 | Lakeserve 0.2.1 | 2,189 | 2,696 | 619 | 4,264 |
| Q71 | Polars 2.2.0 | 2,996 | 3,057 | 3,398 | 2,488 |
| Q71 | DataFusion 56.0.0, Parquet files | 3,235 | 4,409 | 2,981 | 2,489 |
| Q71 | ClickHouse 26.12.12.6 | 3,489 | 5,067 | 1,119 | 4,510 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,760 | 9,108 | 7,633 | 2,448 |
| Q72 | iceblood 0.4.2 | 1,096 | 1,102 | 134 | 800 |
| Q72 | iceblood 0.4.2, no data cache | 1,031 | 1,037 | 999 | 753 |
| Q72 | DuckDB 2.0.1, Parquet files | 2,877 | 4,064 | 1,817 | 761 |
| Q72 | DuckDB 2.0.1 | 3,080 | 3,090 | 843 | 1,474 |
| Q72 | Pivot 0.1.2 | 2,954 | 3,613 | 642 | 783 |
| Q72 | Lakeserve 0.2.1 | 3,332 | 4,020 | 1,694 | 2,310 |
| Q72 | Polars 2.2.0 | 1,969 | 2,032 | 1,556 | 869 |
| Q72 | ClickHouse 26.12.12.6 | 69,953 | 72,286 | 75,589 | 1,915 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,125 | 19,435 | 18,275 | 1,677 |
| Q73 | iceblood 0.4.2 | 847 | 851 | 77 | 519 |
| Q73 | iceblood 0.4.2, no data cache | 882 | 886 | 528 | 512 |
| Q73 | DuckDB 2.0.1, Parquet files | 1,243 | 1,881 | 699 | 531 |
| Q73 | DuckDB 2.0.1 | 1,822 | 1,828 | 380 | 531 |
| Q73 | Pivot 0.1.2 | 1,596 | 2,108 | 240 | 520 |
| Q73 | Lakeserve 0.2.1 | 2,056 | 2,428 | 422 | 2,481 |
| Q73 | Polars 2.2.0 | 1,763 | 1,822 | 1,415 | 875 |
| Q73 | DataFusion 56.0.0, Parquet files | 2,548 | 3,460 | 2,578 | 875 |
| Q73 | ClickHouse 26.12.12.6 | 2,822 | 4,036 | 669 | 2,602 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,455 | 9,339 | 8,487 | 524 |
| Q74 | iceblood 0.4.2 | 1,427 | 1,431 | 398 | 1,397 |
| Q74 | iceblood 0.4.2, no data cache | 1,519 | 1,524 | 1,232 | 1,389 |
| Q74 | DuckDB 2.0.1, Parquet files | 2,317 | 2,889 | 1,961 | 1,407 |
| Q74 | DuckDB 2.0.1 | 2,624 | 2,629 | 1,644 | 1,407 |
| Q74 | Pivot 0.1.2 | 2,869 | 3,168 | 1,594 | 1,386 |
| Q74 | Lakeserve 0.2.1 | 3,741 | 4,069 | 1,342 | 3,589 |
| Q74 | Polars 2.2.0 | 3,051 | 3,108 | 3,173 | 1,412 |
| Q74 | DataFusion 56.0.0, Parquet files | 8,002 | 8,819 | 8,081 | 2,796 |
| Q74 | ClickHouse 26.12.12.6 | 6,133 | 7,214 | 3,072 | 3,359 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 15,631 | 16,392 | 15,763 | 2,795 |
| Q75 | iceblood 0.4.2 | 2,289 | 2,295 | 506 | 3,676 |
| Q75 | iceblood 0.4.2, no data cache | 2,345 | 2,351 | 2,304 | 3,791 |
| Q75 | DuckDB 2.0.1, Parquet files | 4,359 | 5,430 | 2,275 | 3,539 |
| Q75 | DuckDB 2.0.1 | 4,771 | 4,780 | 1,571 | 3,532 |
| Q75 | Pivot 0.1.2 | 3,302 | 3,903 | 926 | 3,543 |
| Q75 | Lakeserve 0.2.1 | 4,275 | 4,856 | 1,582 | 6,762 |
| Q75 | Polars 2.2.0 | 5,862 | 5,923 | 5,584 | 3,686 |
| Q75 | DataFusion 56.0.0, Parquet files | 7,986 | 9,479 | 7,548 | 6,957 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 13,886 | 15,290 | 14,135 | 6,619 |
| Q76 | iceblood 0.4.2 | 1,804 | 1,809 | 319 | 3,347 |
| Q76 | iceblood 0.4.2, no data cache | 1,793 | 1,798 | 1,475 | 3,330 |
| Q76 | DuckDB 2.0.1, Parquet files | 2,805 | 3,638 | 1,380 | 3,254 |
| Q76 | DuckDB 2.0.1 | 3,229 | 3,236 | 851 | 3,254 |
| Q76 | Lakeserve 0.2.1 | 2,300 | 2,735 | 765 | 5,647 |
| Q76 | Polars 2.2.0 | 3,344 | 3,404 | 2,970 | 3,357 |
| Q76 | DataFusion 56.0.0, Parquet files | 2,854 | 3,985 | 2,934 | 3,359 |
| Q76 | ClickHouse 26.12.12.6 | 4,183 | 5,635 | 1,254 | 6,123 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,100 | 8,279 | 7,221 | 3,246 |
| Q77 | iceblood 0.4.2 | 1,507 | 1,514 | 147 | 3,053 |
| Q77 | iceblood 0.4.2, no data cache | 1,527 | 1,534 | 1,158 | 2,928 |
| Q77 | DuckDB 2.0.1, Parquet files | 3,896 | 5,418 | 1,756 | 3,010 |
| Q77 | DuckDB 2.0.1 | 4,042 | 4,052 | 765 | 3,000 |
| Q77 | Lakeserve 0.2.1 | 2,674 | 3,560 | 608 | 5,432 |
| Q77 | Polars 2.2.0 | 4,144 | 4,208 | 3,688 | 3,041 |
| Q77 | DataFusion 56.0.0, Parquet files | 3,744 | 5,305 | 3,816 | 3,005 |
| Q77 | ClickHouse 26.12.12.6 | 5,364 | 7,552 | 1,532 | 5,497 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,982 | 8,705 | 6,772 | 2,871 |
| Q78 | iceblood 0.4.2 | 2,300 | 2,316 | 596 | 3,851 |
| Q78 | iceblood 0.4.2, no data cache | 3,202 | 3,207 | 2,827 | 4,808 |
| Q78 | DuckDB 2.0.1, Parquet files | 5,894 | 6,782 | 3,959 | 3,739 |
| Q78 | DuckDB 2.0.1 | 5,767 | 5,775 | 2,907 | 3,729 |
| Q78 | Pivot 0.1.2 | 5,791 | 6,325 | 3,003 | 3,706 |
| Q78 | Lakeserve 0.2.1 | 5,632 | 6,160 | 2,421 | 6,560 |
| Q78 | Polars 2.2.0 | 5,720 | 5,781 | 4,506 | 3,843 |
| Q78 | DataFusion 56.0.0, Parquet files | 7,243 | 8,539 | 7,778 | 3,845 |
| Q78 | ClickHouse 26.12.12.6 | 8,846 | 10,850 | 3,906 | 7,488 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,780 | 10,123 | 9,206 | 3,727 |
| Q79 | iceblood 0.4.2 | 1,956 | 1,960 | 226 | 1,900 |
| Q79 | iceblood 0.4.2, no data cache | 1,626 | 1,630 | 1,096 | 1,889 |
| Q79 | DuckDB 2.0.1, Parquet files | 1,913 | 2,661 | 1,295 | 1,896 |
| Q79 | DuckDB 2.0.1 | 2,365 | 2,371 | 959 | 1,896 |
| Q79 | Pivot 0.1.2 | 2,506 | 3,024 | 559 | 1,881 |
| Q79 | Lakeserve 0.2.1 | 2,614 | 3,031 | 926 | 4,310 |
| Q79 | Polars 2.2.0 | 2,711 | 2,770 | 2,290 | 2,067 |
| Q79 | DataFusion 56.0.0, Parquet files | 3,523 | 4,894 | 3,832 | 2,067 |
| Q79 | ClickHouse 26.12.12.6 | 4,268 | 5,654 | 962 | 4,138 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,325 | 11,539 | 10,743 | 1,891 |
| Q80 | iceblood 0.4.2 | 2,418 | 2,427 | 197 | 4,972 |
| Q80 | iceblood 0.4.2, no data cache | 2,558 | 2,567 | 2,006 | 5,103 |
| Q80 | DuckDB 2.0.1, Parquet files | 5,116 | 7,058 | 2,245 | 4,768 |
| Q80 | DuckDB 2.0.1 | 5,876 | 5,889 | 1,028 | 4,757 |
| Q80 | Lakeserve 0.2.1 | 3,235 | 4,291 | 1,078 | 7,396 |
| Q80 | Polars 2.2.0 | 4,780 | 4,844 | 4,727 | 5,002 |
| Q80 | DataFusion 56.0.0, Parquet files | 5,061 | 7,225 | 5,175 | 5,002 |
| Q80 | ClickHouse 26.12.12.6 | 7,217 | 10,606 | 2,290 | 8,345 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,819 | 14,529 | 11,739 | 4,704 |
| Q81 | iceblood 0.4.2 | 986 | 990 | 59 | 158 |
| Q81 | iceblood 0.4.2, no data cache | 911 | 915 | 578 | 141 |
| Q81 | DuckDB 2.0.1, Parquet files | 1,807 | 2,317 | 1,016 | 141 |
| Q81 | DuckDB 2.0.1 | 1,410 | 1,415 | 267 | 141 |
| Q81 | Pivot 0.1.2 | 1,278 | 1,723 | 104 | 193 |
| Q81 | Lakeserve 0.2.1 | 1,302 | 1,693 | 245 | 325 |
| Q81 | Polars 2.2.0 | 2,218 | 2,276 | 2,059 | 199 |
| Q81 | DataFusion 56.0.0, Parquet files | 1,416 | 2,206 | 1,313 | 255 |
| Q81 | ClickHouse 26.12.12.6 | 3,424 | 4,557 | 1,164 | 274 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,618 | 3,279 | 2,603 | 231 |
| Q82 | iceblood 0.4.2 | 1,201 | 1,205 | 36 | 956 |
| Q82 | iceblood 0.4.2, no data cache | 1,282 | 1,286 | 728 | 944 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,508 | 2,414 | 481 | 959 |
| Q82 | DuckDB 2.0.1 | 1,754 | 1,759 | 178 | 957 |
| Q82 | Pivot 0.1.2 | 2,009 | 2,420 | 85 | 937 |
| Q82 | Lakeserve 0.2.1 | 2,384 | 2,738 | 215 | 1,593 |
| Q82 | Polars 2.2.0 | 2,091 | 2,148 | 1,826 | 952 |
| Q82 | DataFusion 56.0.0, Parquet files | 4,878 | 5,866 | 4,575 | 952 |
| Q82 | ClickHouse 26.12.12.6 | 3,026 | 4,398 | 526 | 1,434 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,932 | 8,865 | 7,591 | 924 |
| Q83 | iceblood 0.4.2 | 683 | 687 | 39 | 269 |
| Q83 | iceblood 0.4.2, no data cache | 709 | 713 | 429 | 258 |
| Q83 | DuckDB 2.0.1, Parquet files | 2,242 | 2,990 | 1,220 | 258 |
| Q83 | DuckDB 2.0.1 | 1,688 | 1,694 | 106 | 258 |
| Q83 | Pivot 0.1.2 | 1,895 | 2,368 | 46 | 276 |
| Q83 | Lakeserve 0.2.1 | 1,705 | 2,164 | 154 | 602 |
| Q83 | Polars 2.2.0 | 2,080 | 2,138 | 1,618 | 282 |
| Q83 | DataFusion 56.0.0, Parquet files | 1,669 | 2,577 | 1,846 | 284 |
| Q83 | ClickHouse 26.12.12.6 | 5,268 | 6,774 | 2,045 | 537 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,694 | 4,674 | 3,259 | 249 |
| Q84 | iceblood 0.4.2 | 691 | 696 | 26 | 141 |
| Q84 | iceblood 0.4.2, no data cache | 651 | 655 | 313 | 138 |
| Q84 | DuckDB 2.0.1, Parquet files | 1,265 | 2,204 | 551 | 134 |
| Q84 | DuckDB 2.0.1 | 2,011 | 2,018 | 146 | 134 |
| Q84 | Lakeserve 0.2.1 | 1,227 | 1,836 | 138 | 209 |
| Q84 | Polars 2.2.0 | 1,472 | 1,531 | 1,088 | 135 |
| Q84 | DataFusion 56.0.0, Parquet files | 1,159 | 2,093 | 1,247 | 135 |
| Q84 | ClickHouse 26.12.12.6 | 3,245 | 5,291 | 604 | 194 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,579 | 2,557 | 1,467 | 134 |
| Q85 | iceblood 0.4.2 | 1,115 | 1,120 | 57 | 950 |
| Q85 | iceblood 0.4.2, no data cache | 1,276 | 1,282 | 988 | 947 |
| Q85 | DuckDB 2.0.1, Parquet files | 1,875 | 2,884 | 792 | 946 |
| Q85 | DuckDB 2.0.1 | 2,567 | 2,575 | 342 | 946 |
| Q85 | Pivot 0.1.2 | 2,313 | 2,801 | 118 | 939 |
| Q85 | Lakeserve 0.2.1 | 1,865 | 2,545 | 348 | 1,818 |
| Q85 | Polars 2.2.0 | 1,757 | 1,817 | 1,503 | 944 |
| Q85 | DataFusion 56.0.0, Parquet files | 2,394 | 3,649 | 2,392 | 946 |
| Q85 | ClickHouse 26.12.12.6 | 5,127 | 7,041 | 1,000 | 2,056 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,171 | 6,263 | 5,651 | 945 |
| Q86 | iceblood 0.4.2 | 734 | 737 | 37 | 447 |
| Q86 | iceblood 0.4.2, no data cache | 708 | 712 | 383 | 446 |
| Q86 | DuckDB 2.0.1, Parquet files | 881 | 1,347 | 357 | 448 |
| Q86 | DuckDB 2.0.1 | 1,078 | 1,082 | 190 | 448 |
| Q86 | Lakeserve 0.2.1 | 1,203 | 1,437 | 181 | 844 |
| Q86 | Polars 2.2.0 | 1,209 | 1,266 | 732 | 447 |
| Q86 | DataFusion 56.0.0, Parquet files | 880 | 1,439 | 905 | 447 |
| Q86 | ClickHouse 26.12.12.6 | 1,734 | 2,527 | 372 | 777 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,982 | 2,503 | 2,170 | 446 |
| Q87 | iceblood 0.4.2 | 1,284 | 1,289 | 321 | 382 |
| Q87 | iceblood 0.4.2, no data cache | 1,302 | 1,307 | 794 | 366 |
| Q87 | DuckDB 2.0.1, Parquet files | 2,491 | 3,265 | 1,590 | 394 |
| Q87 | DuckDB 2.0.1 | 2,589 | 2,595 | 1,066 | 385 |
| Q87 | Lakeserve 0.2.1 | 2,546 | 3,024 | 937 | 1,963 |
| Q87 | Polars 2.2.0 | 1,973 | 2,031 | 1,685 | 390 |
| Q87 | DataFusion 56.0.0, Parquet files | 3,317 | 4,261 | 3,298 | 408 |
| Q87 | ClickHouse 26.12.12.6 | 4,295 | 5,639 | 2,270 | 2,347 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,600 | 7,675 | 6,467 | 407 |
| Q88 | iceblood 0.4.2 | 677 | 681 | 89 | 265 |
| Q88 | iceblood 0.4.2, no data cache | 660 | 664 | 334 | 258 |
| Q88 | DuckDB 2.0.1, Parquet files | 4,417 | 5,041 | 4,076 | 276 |
| Q88 | DuckDB 2.0.1 | 1,367 | 1,372 | 371 | 275 |
| Q88 | Lakeserve 0.2.1 | 2,519 | 2,847 | 2,072 | 1,846 |
| Q88 | Polars 2.2.0 | 4,655 | 4,712 | 4,623 | 1,767 |
| Q88 | DataFusion 56.0.0, Parquet files | 2,966 | 3,662 | 2,972 | 3,393 |
| Q88 | ClickHouse 26.12.12.6 | 5,959 | 7,066 | 4,163 | 2,034 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,460 | 6,167 | 5,656 | 2,017 |
| Q89 | iceblood 0.4.2 | 1,145 | 1,153 | 102 | 1,640 |
| Q89 | iceblood 0.4.2, no data cache | 1,023 | 1,027 | 664 | 1,632 |
| Q89 | DuckDB 2.0.1, Parquet files | 1,293 | 1,823 | 696 | 1,553 |
| Q89 | DuckDB 2.0.1 | 1,556 | 1,561 | 484 | 1,553 |
| Q89 | Lakeserve 0.2.1 | 1,978 | 2,319 | 548 | 3,333 |
| Q89 | Polars 2.2.0 | 1,916 | 1,974 | 1,436 | 1,658 |
| Q89 | DataFusion 56.0.0, Parquet files | 3,157 | 3,992 | 2,749 | 1,658 |
| Q89 | ClickHouse 26.12.12.6 | 3,021 | 4,006 | 770 | 2,994 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,321 | 8,057 | 7,160 | 1,547 |
| Q90 | iceblood 0.4.2 | 552 | 556 | 19 | 154 |
| Q90 | iceblood 0.4.2, no data cache | 521 | 525 | 198 | 151 |
| Q90 | DuckDB 2.0.1, Parquet files | 1,029 | 1,577 | 588 | 157 |
| Q90 | DuckDB 2.0.1 | 1,209 | 1,214 | 71 | 157 |
| Q90 | Lakeserve 0.2.1 | 1,006 | 1,327 | 151 | 498 |
| Q90 | Polars 2.2.0 | 1,304 | 1,363 | 1,108 | 194 |
| Q90 | DataFusion 56.0.0, Parquet files | 940 | 1,575 | 819 | 380 |
| Q90 | ClickHouse 26.12.12.6 | 2,330 | 3,472 | 609 | 400 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,980 | 2,642 | 1,960 | 302 |
| Q91 | iceblood 0.4.2 | 682 | 687 | 18 | 122 |
| Q91 | iceblood 0.4.2, no data cache | 781 | 786 | 406 | 112 |
| Q91 | DuckDB 2.0.1, Parquet files | 1,004 | 2,024 | 524 | 110 |
| Q91 | DuckDB 2.0.1 | 1,849 | 1,857 | 108 | 110 |
| Q91 | Pivot 0.1.2 | 1,730 | 2,218 | 21 | 145 |
| Q91 | Lakeserve 0.2.1 | 1,051 | 1,537 | 125 | 267 |
| Q91 | Polars 2.2.0 | 1,248 | 1,309 | 971 | 149 |
| Q91 | DataFusion 56.0.0, Parquet files | 1,139 | 2,097 | 936 | 111 |
| Q91 | ClickHouse 26.12.12.6 | 3,416 | 5,325 | 576 | 229 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,794 | 2,758 | 1,912 | 69 |
| Q92 | iceblood 0.4.2 | 631 | 635 | 16 | 450 |
| Q92 | iceblood 0.4.2, no data cache | 678 | 681 | 446 | 447 |
| Q92 | DuckDB 2.0.1, Parquet files | 989 | 1,378 | 442 | 450 |
| Q92 | DuckDB 2.0.1 | 1,030 | 1,034 | 104 | 450 |
| Q92 | Pivot 0.1.2 | 932 | 1,149 | 62 | 444 |
| Q92 | Lakeserve 0.2.1 | 1,469 | 1,711 | 181 | 860 |
| Q92 | Polars 2.2.0 | 2,319 | 2,376 | 2,028 | 896 |
| Q92 | DataFusion 56.0.0, Parquet files | 2,050 | 2,497 | 1,846 | 889 |
| Q92 | ClickHouse 26.12.12.6 | 2,761 | 3,465 | 636 | 769 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,625 | 4,219 | 3,656 | 886 |
| Q93 | iceblood 0.4.2 | 1,409 | 1,412 | 123 | 2,124 |
| Q93 | iceblood 0.4.2, no data cache | 1,364 | 1,367 | 1,090 | 2,115 |
| Q93 | DuckDB 2.0.1, Parquet files | 1,795 | 2,205 | 918 | 2,129 |
| Q93 | DuckDB 2.0.1 | 2,011 | 2,015 | 746 | 2,129 |
| Q93 | Pivot 0.1.2 | 2,042 | 2,250 | 233 | 2,113 |
| Q93 | Lakeserve 0.2.1 | 2,626 | 2,899 | 508 | 4,024 |
| Q93 | Polars 2.2.0 | 2,060 | 2,115 | 1,651 | 2,124 |
| Q93 | DataFusion 56.0.0, Parquet files | 3,666 | 4,272 | 3,660 | 2,124 |
| Q93 | ClickHouse 26.12.12.6 | 3,251 | 3,988 | 633 | 4,610 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,541 | 4,171 | 3,855 | 2,124 |
| Q94 | iceblood 0.4.2 | 796 | 801 | 34 | 735 |
| Q94 | iceblood 0.4.2, no data cache | 781 | 785 | 766 | 734 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,451 | 2,066 | 531 | 708 |
| Q94 | DuckDB 2.0.1 | 1,789 | 1,795 | 203 | 708 |
| Q94 | Lakeserve 0.2.1 | 1,539 | 1,893 | 220 | 1,668 |
| Q94 | Polars 2.2.0 | 1,860 | 1,920 | 1,532 | 821 |
| Q94 | DataFusion 56.0.0, Parquet files | 1,915 | 2,743 | 1,921 | 814 |
| Q94 | ClickHouse 26.12.12.6 | 3,517 | 4,717 | 764 | 1,337 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,753 | 4,594 | 3,720 | 768 |
| Q95 | iceblood 0.4.2 | 949 | 954 | 61 | 706 |
| Q95 | iceblood 0.4.2, no data cache | 983 | 987 | 857 | 709 |
| Q95 | DuckDB 2.0.1, Parquet files | 2,289 | 2,939 | 1,663 | 708 |
| Q95 | DuckDB 2.0.1 | 2,232 | 2,238 | 1,015 | 708 |
| Q95 | Lakeserve 0.2.1 | 1,723 | 2,117 | 313 | 1,678 |
| Q95 | Polars 2.2.0 | 3,609 | 3,670 | 3,871 | 810 |
| Q95 | DataFusion 56.0.0, Parquet files | 3,958 | 4,664 | 3,967 | 922 |
| Q95 | ClickHouse 26.12.12.6 | 33,616 | 34,789 | 28,209 | 1,318 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,662 | 8,391 | 7,613 | 919 |
| Q96 | iceblood 0.4.2 | 668 | 672 | 49 | 265 |
| Q96 | iceblood 0.4.2, no data cache | 644 | 648 | 353 | 257 |
| Q96 | DuckDB 2.0.1, Parquet files | 821 | 1,361 | 486 | 275 |
| Q96 | DuckDB 2.0.1 | 1,182 | 1,187 | 234 | 275 |
| Q96 | Pivot 0.1.2 | 1,021 | 1,313 | 171 | 263 |
| Q96 | Lakeserve 0.2.1 | 1,490 | 1,790 | 294 | 1,750 |
| Q96 | Polars 2.2.0 | 1,282 | 1,343 | 1,025 | 517 |
| Q96 | DataFusion 56.0.0, Parquet files | 2,079 | 2,958 | 2,130 | 442 |
| Q96 | ClickHouse 26.12.12.6 | 2,284 | 3,236 | 505 | 2,034 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,114 | 5,803 | 5,552 | 269 |
| Q97 | iceblood 0.4.2 | 1,663 | 1,666 | 594 | 1,250 |
| Q97 | iceblood 0.4.2, no data cache | 1,682 | 1,685 | 1,379 | 1,233 |
| Q97 | DuckDB 2.0.1, Parquet files | 1,911 | 2,362 | 1,320 | 1,246 |
| Q97 | DuckDB 2.0.1 | 2,095 | 2,099 | 1,095 | 1,236 |
| Q97 | Lakeserve 0.2.1 | 2,293 | 2,547 | 889 | 2,100 |
| Q97 | Polars 2.2.0 | 3,121 | 3,178 | 2,526 | 1,352 |
| Q97 | DataFusion 56.0.0, Parquet files | 3,197 | 3,898 | 3,228 | 1,352 |
| Q97 | ClickHouse 26.12.12.6 | 3,902 | 4,595 | 1,460 | 2,373 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,885 | 5,624 | 5,055 | 1,237 |
| Q98 | iceblood 0.4.2 | 1,386 | 1,409 | 83 | 1,859 |
| Q98 | iceblood 0.4.2, no data cache | 1,139 | 1,142 | 883 | 1,852 |
| Q98 | DuckDB 2.0.1, Parquet files | 1,358 | 1,784 | 640 | 1,781 |
| Q98 | DuckDB 2.0.1 | 1,419 | 1,423 | 461 | 1,781 |
| Q98 | Pivot 0.1.2 | 1,595 | 1,800 | 306 | 1,764 |
| Q98 | Lakeserve 0.2.1 | 2,258 | 2,501 | 461 | 3,065 |
| Q98 | Polars 2.2.0 | 1,990 | 2,048 | 1,696 | 1,887 |
| Q98 | DataFusion 56.0.0, Parquet files | 3,444 | 4,057 | 3,401 | 1,888 |
| Q98 | ClickHouse 26.12.12.6 | 2,549 | 3,415 | 528 | 2,656 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,532 | 6,134 | 5,448 | 1,777 |
| Q99 | iceblood 0.4.2 | 554 | 559 | 87 | 146 |
| Q99 | iceblood 0.4.2, no data cache | 582 | 587 | 252 | 140 |
| Q99 | DuckDB 2.0.1, Parquet files | 748 | 1,381 | 537 | 149 |
| Q99 | DuckDB 2.0.1 | 1,205 | 1,211 | 241 | 141 |
| Q99 | Pivot 0.1.2 | 1,450 | 1,813 | 442 | 142 |
| Q99 | Lakeserve 0.2.1 | 850 | 1,215 | 333 | 476 |
| Q99 | Polars 2.2.0 | 944 | 1,003 | 609 | 177 |
| Q99 | DataFusion 56.0.0, Parquet files | 1,185 | 1,954 | 1,218 | 176 |
| Q99 | ClickHouse 26.12.12.6 | 2,806 | 4,077 | 650 | 800 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,856 | 3,594 | 2,951 | 150 |
