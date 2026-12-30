# TPC-DS SF100 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 64 GB. The link gave 4.4 to 17.7 Gbit/s over 256 connections. The median time to the first byte was 339 to 367 ms in round 1 and 62 to 116 ms in rounds 2 and 3; the engines take turns within each query, so a slow spell reaches all of them.

## Results

Geometric mean time per query (lower is better), over the 58 queries that every engine runs. Pivot 0.1.2 fails 40 of the 99 queries and DataFusion with its defaults 1 ([list](methodology.md#iceberg-on-r2)):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **1,145&nbsp;ms** | **94&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **1,157&nbsp;ms** | **790&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,667&nbsp;ms | 884&nbsp;ms |
| DuckDB 2.0.1 | 1,837&nbsp;ms | 425&nbsp;ms |
| Pivot 0.1.2 | 1,884&nbsp;ms | 282&nbsp;ms |
| Lakeserve 0.2.1 | 2,106&nbsp;ms | 453&nbsp;ms |
| Polars 2.2.0 | 2,135&nbsp;ms | 1,838&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,076&nbsp;ms | 3,048&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,109&nbsp;ms | 6,040&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.46x | 9.41x | 1.44x | 1.12x |
| DuckDB 2.0.1 | 1.60x | 4.52x | 1.59x | 0.54x |
| Pivot 0.1.2 | 1.65x | 3.00x | 1.63x | 0.36x |
| Lakeserve 0.2.1 | 1.84x | 4.82x | 1.82x | 0.57x |
| Polars 2.2.0 | 1.86x | 19.57x | 1.85x | 2.33x |
| DataFusion 56.0.0, Parquet files | 2.69x | 32.46x | 2.66x | 3.86x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.33x | 64.32x | 5.28x | 7.65x |

Without Pivot, over the 98 queries that all others run:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **1,140&nbsp;ms** | **110&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **1,151&nbsp;ms** | **790&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,824&nbsp;ms | 1,011&nbsp;ms |
| DuckDB 2.0.1 | 1,976&nbsp;ms | 499&nbsp;ms |
| Lakeserve 0.2.1 | 2,079&nbsp;ms | 506&nbsp;ms |
| Polars 2.2.0 | 2,297&nbsp;ms | 1,996&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,092&nbsp;ms | 3,070&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,020&nbsp;ms | 5,964&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.60x | 9.19x | 1.58x | 1.28x |
| DuckDB 2.0.1 | 1.73x | 4.53x | 1.72x | 0.63x |
| Lakeserve 0.2.1 | 1.82x | 4.60x | 1.81x | 0.64x |
| Polars 2.2.0 | 2.02x | 18.14x | 2.00x | 2.53x |
| DataFusion 56.0.0, Parquet files | 2.71x | 27.90x | 2.69x | 3.89x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.28x | 54.20x | 5.23x | 7.55x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpcds-sf100.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 94 of the 99 queries.** Faster than it: DuckDB on the Parquet files on Q3 (1,296 ms vs. 1,390 ms), Q41 (284 ms vs. 310 ms), Q55 (1,182 ms vs. 1,216 ms), Q68 (2,124 ms vs. 2,288 ms), Q98 (1,286 ms vs. 1,317 ms); Pivot on Q3 (1,388 ms vs. 1,390 ms); DataFusion on Q41 (251 ms vs. 310 ms). Without its data cache, iceblood is slower than DuckDB on the Parquet files on 6 of 99, DuckDB on Iceberg on 2 of 99, Pivot on 2 of 59, Lakeserve on 1 of 99, Polars on 1 of 99, DataFusion on 1 of 98.
- **Warm, iceblood is the fastest on every query.** Pivot's mean time is 3.00x as long. iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: over the 98 queries, it is 2.53x and 3.89x faster than these two. The others keep data between runs, and are then faster than iceblood: Pivot on 51 of 59, DuckDB on Iceberg on 81 of 99, Lakeserve on 78 of 99, DuckDB on the Parquet files on 29 of 99.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables, over the same 58 queries. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.1** | **1,150&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **1,162&nbsp;ms** |
| DuckDB 2.0.1 | 1,842&nbsp;ms |
| Polars 2.2.0 | 2,201&nbsp;ms |
| Pivot 0.1.2 | 2,240&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,304&nbsp;ms |
| Lakeserve 0.2.1 | 2,500&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 4,010&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 7,065&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. At SF10 all but Pivot read them by path, so the warm times of the two scales don't show how an engine scales. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 2.0x slower here by the geometric mean.
- **ClickHouse** is missing. A newer release came out after it was measured ([details](methodology.md#iceberg-on-r2)).
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.0 takes `s3://` and `https://` addresses for local paths, blood_sql reads local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs, over the 58 queries that every engine runs:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.1 | 75.0&nbsp;s | 74.6&nbsp;s | 74.1&nbsp;s | 8.2&nbsp;s | 88.8 GB |
| iceblood 0.4.1, no data cache | 77.9&nbsp;s | 78.4&nbsp;s | 78.8&nbsp;s | 56.3&nbsp;s | 89.7 GB |
| DuckDB 2.0.1, Parquet files | 114.3&nbsp;s | 111.9&nbsp;s | 111.4&nbsp;s | 62.4&nbsp;s | 88.9 GB |
| DuckDB 2.0.1 | 126.3&nbsp;s | 120.4&nbsp;s | 119.0&nbsp;s | 35.5&nbsp;s | 88.5 GB |
| Pivot 0.1.2 | 125.0&nbsp;s | 122.1&nbsp;s | 124.4&nbsp;s | 32.7&nbsp;s | 88.1 GB |
| Lakeserve 0.2.1 | 142.1&nbsp;s | 140.2&nbsp;s | 137.5&nbsp;s | 37.9&nbsp;s | 173.4 GB |
| Polars 2.2.0 | 144.6&nbsp;s | 137.2&nbsp;s | 137.8&nbsp;s | 123.5&nbsp;s | 95.3 GB |
| DataFusion 56.0.0, Parquet files | 230.4&nbsp;s | 232.4&nbsp;s | 231.1&nbsp;s | 228.6&nbsp;s | 129.3 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 465.6&nbsp;s | 466.9&nbsp;s | 470.1&nbsp;s | 463.0&nbsp;s | 118.4 GB |

- **Q72** isn't in these totals: DataFusion with its default settings reached the limit of 10 minutes.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.1 | 660 | 664 | 64 | 245 |
| Q1 | iceblood 0.4.1, no data cache | 682 | 686 | 378 | 244 |
| Q1 | DuckDB 2.0.1, Parquet files | 907 | 1,423 | 443 | 245 |
| Q1 | DuckDB 2.0.1 | 1,359 | 1,364 | 223 | 245 |
| Q1 | Pivot 0.1.2 | 995 | 1,271 | 103 | 242 |
| Q1 | Lakeserve 0.2.1 | 1,314 | 1,621 | 220 | 547 |
| Q1 | Polars 2.2.0 | 1,660 | 1,717 | 1,311 | 244 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,445 | 2,036 | 1,338 | 481 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,701 | 3,297 | 2,530 | 480 |
| Q2 | iceblood 0.4.1 | 705 | 709 | 89 | 475 |
| Q2 | iceblood 0.4.1, no data cache | 710 | 713 | 405 | 455 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,125 | 1,570 | 854 | 700 |
| Q2 | DuckDB 2.0.1 | 1,103 | 1,107 | 283 | 472 |
| Q2 | Pivot 0.1.2 | 2,343 | 2,566 | 1,518 | 684 |
| Q2 | Lakeserve 0.2.1 | 1,493 | 1,743 | 387 | 1,140 |
| Q2 | Polars 2.2.0 | 2,025 | 2,084 | 1,786 | 698 |
| Q2 | DataFusion 56.0.0, Parquet files | 3,136 | 3,965 | 3,104 | 1,374 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,938 | 3,594 | 2,866 | 695 |
| Q3 | iceblood 0.4.1 | 1,390 | 1,393 | 80 | 1,784 |
| Q3 | iceblood 0.4.1, no data cache | 1,389 | 1,392 | 951 | 1,769 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,296 | 1,763 | 541 | 1,774 |
| Q3 | DuckDB 2.0.1 | 1,513 | 1,517 | 353 | 1,774 |
| Q3 | Pivot 0.1.2 | 1,388 | 1,612 | 127 | 1,758 |
| Q3 | Lakeserve 0.2.1 | 2,057 | 2,294 | 341 | 3,032 |
| Q3 | Polars 2.2.0 | 1,917 | 1,975 | 1,482 | 1,880 |
| Q3 | DataFusion 56.0.0, Parquet files | 2,916 | 3,530 | 2,782 | 1,881 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,700 | 6,297 | 5,659 | 1,770 |
| Q4 | iceblood 0.4.1 | 3,536 | 3,541 | 678 | 5,044 |
| Q4 | iceblood 0.4.1, no data cache | 4,268 | 4,273 | 3,317 | 5,069 |
| Q4 | DuckDB 2.0.1, Parquet files | 3,729 | 4,416 | 2,708 | 5,166 |
| Q4 | DuckDB 2.0.1 | 4,497 | 4,503 | 2,174 | 5,159 |
| Q4 | Pivot 0.1.2 | 6,395 | 6,734 | 4,383 | 5,134 |
| Q4 | Lakeserve 0.2.1 | 7,573 | 7,962 | 3,046 | 7,924 |
| Q4 | Polars 2.2.0 | 6,602 | 6,662 | 6,621 | 5,250 |
| Q4 | DataFusion 56.0.0, Parquet files | 15,431 | 16,538 | 15,999 | 9,754 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 24,482 | 25,591 | 22,640 | 9,477 |
| Q5 | iceblood 0.4.1 | 1,849 | 1,856 | 175 | 3,213 |
| Q5 | iceblood 0.4.1, no data cache | 1,932 | 1,940 | 1,320 | 3,277 |
| Q5 | DuckDB 2.0.1, Parquet files | 2,632 | 3,887 | 1,649 | 3,181 |
| Q5 | DuckDB 2.0.1 | 2,934 | 2,945 | 918 | 3,170 |
| Q5 | Lakeserve 0.2.1 | 2,188 | 2,862 | 674 | 5,481 |
| Q5 | Polars 2.2.0 | 3,163 | 3,226 | 3,135 | 3,275 |
| Q5 | DataFusion 56.0.0, Parquet files | 3,187 | 4,727 | 3,193 | 3,226 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,719 | 7,302 | 5,844 | 3,117 |
| Q6 | iceblood 0.4.1 | 1,310 | 1,314 | 72 | 1,123 |
| Q6 | iceblood 0.4.1, no data cache | 1,098 | 1,102 | 640 | 1,108 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,855 | 2,510 | 1,030 | 1,117 |
| Q6 | DuckDB 2.0.1 | 1,829 | 1,835 | 476 | 1,117 |
| Q6 | Pivot 0.1.2 | 1,994 | 2,368 | 294 | 1,102 |
| Q6 | Lakeserve 0.2.1 | 1,988 | 2,368 | 360 | 1,828 |
| Q6 | Polars 2.2.0 | 2,261 | 2,321 | 1,334 | 1,225 |
| Q6 | DataFusion 56.0.0, Parquet files | 2,971 | 3,770 | 2,986 | 1,225 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,869 | 6,664 | 5,712 | 1,114 |
| Q7 | iceblood 0.4.1 | 1,381 | 1,385 | 94 | 3,404 |
| Q7 | iceblood 0.4.1, no data cache | 1,487 | 1,491 | 1,843 | 3,392 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,705 | 2,437 | 955 | 3,210 |
| Q7 | DuckDB 2.0.1 | 2,003 | 2,009 | 624 | 3,210 |
| Q7 | Pivot 0.1.2 | 2,270 | 2,584 | 487 | 3,194 |
| Q7 | Lakeserve 0.2.1 | 2,683 | 3,033 | 585 | 5,296 |
| Q7 | Polars 2.2.0 | 2,728 | 2,787 | 2,035 | 3,901 |
| Q7 | DataFusion 56.0.0, Parquet files | 3,996 | 4,842 | 3,846 | 3,902 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,111 | 10,069 | 9,003 | 3,203 |
| Q8 | iceblood 0.4.1 | 1,107 | 1,112 | 101 | 1,038 |
| Q8 | iceblood 0.4.1, no data cache | 1,125 | 1,129 | 715 | 1,027 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,592 | 2,225 | 764 | 1,039 |
| Q8 | DuckDB 2.0.1 | 1,791 | 1,797 | 430 | 1,039 |
| Q8 | Lakeserve 0.2.1 | 2,262 | 2,647 | 387 | 2,321 |
| Q8 | Polars 2.2.0 | 1,668 | 1,727 | 1,089 | 1,035 |
| Q8 | DataFusion 56.0.0, Parquet files | 2,737 | 3,649 | 2,668 | 1,037 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,890 | 6,693 | 5,901 | 1,036 |
| Q9 | iceblood 0.4.1 | 1,033 | 1,036 | 455 | 1,439 |
| Q9 | iceblood 0.4.1, no data cache | 1,134 | 1,136 | 930 | 1,436 |
| Q9 | DuckDB 2.0.1, Parquet files | 4,914 | 5,213 | 4,087 | 1,450 |
| Q9 | DuckDB 2.0.1 | 4,014 | 4,017 | 2,976 | 1,449 |
| Q9 | Lakeserve 0.2.1 | 3,068 | 3,236 | 1,757 | 3,544 |
| Q9 | Polars 2.2.0 | 5,250 | 5,307 | 5,352 | 7,594 |
| Q9 | DataFusion 56.0.0, Parquet files | 3,381 | 3,933 | 3,321 | 9,799 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,963 | 4,429 | 4,056 | 9,801 |
| Q10 | iceblood 0.4.1 | 1,158 | 1,164 | 105 | 402 |
| Q10 | iceblood 0.4.1, no data cache | 1,104 | 1,110 | 956 | 369 |
| Q10 | DuckDB 2.0.1, Parquet files | 2,052 | 2,914 | 874 | 391 |
| Q10 | DuckDB 2.0.1 | 2,432 | 2,440 | 354 | 380 |
| Q10 | Lakeserve 0.2.1 | 2,905 | 3,416 | 449 | 1,966 |
| Q10 | Polars 2.2.0 | 1,837 | 1,899 | 1,439 | 392 |
| Q10 | DataFusion 56.0.0, Parquet files | 2,671 | 3,865 | 2,740 | 391 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,577 | 7,019 | 5,582 | 386 |
| Q11 | iceblood 0.4.1 | 1,693 | 1,697 | 444 | 2,039 |
| Q11 | iceblood 0.4.1, no data cache | 1,843 | 1,847 | 1,492 | 2,039 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,963 | 2,511 | 1,565 | 2,051 |
| Q11 | DuckDB 2.0.1 | 2,142 | 2,147 | 1,238 | 2,052 |
| Q11 | Pivot 0.1.2 | 4,152 | 4,455 | 2,801 | 2,030 |
| Q11 | Lakeserve 0.2.1 | 4,774 | 5,133 | 2,176 | 5,317 |
| Q11 | Polars 2.2.0 | 4,232 | 4,291 | 4,171 | 2,090 |
| Q11 | DataFusion 56.0.0, Parquet files | 10,603 | 11,357 | 10,611 | 4,152 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 16,486 | 17,324 | 16,532 | 4,151 |
| Q12 | iceblood 0.4.1 | 657 | 660 | 26 | 456 |
| Q12 | iceblood 0.4.1, no data cache | 647 | 650 | 361 | 450 |
| Q12 | DuckDB 2.0.1, Parquet files | 996 | 1,388 | 312 | 456 |
| Q12 | DuckDB 2.0.1 | 1,083 | 1,087 | 147 | 456 |
| Q12 | Pivot 0.1.2 | 1,055 | 1,305 | 67 | 450 |
| Q12 | Lakeserve 0.2.1 | 1,195 | 1,474 | 138 | 923 |
| Q12 | Polars 2.2.0 | 1,292 | 1,356 | 871 | 456 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,180 | 1,642 | 1,149 | 456 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,837 | 2,289 | 1,861 | 455 |
| Q13 | iceblood 0.4.1 | 1,639 | 1,648 | 169 | 4,023 |
| Q13 | iceblood 0.4.1, no data cache | 1,661 | 1,666 | 1,524 | 4,018 |
| Q13 | DuckDB 2.0.1, Parquet files | 2,509 | 3,289 | 1,423 | 4,014 |
| Q13 | DuckDB 2.0.1 | 2,701 | 2,708 | 1,070 | 4,014 |
| Q13 | Pivot 0.1.2 | 2,698 | 3,088 | 540 | 3,998 |
| Q13 | Lakeserve 0.2.1 | 3,382 | 3,819 | 1,224 | 6,618 |
| Q13 | Polars 2.2.0 | 3,017 | 3,078 | 3,164 | 4,013 |
| Q13 | DataFusion 56.0.0, Parquet files | 4,691 | 5,696 | 4,731 | 4,015 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 14,208 | 15,150 | 14,359 | 4,003 |
| Q14 | iceblood 0.4.1 | 2,822 | 2,828 | 750 | 2,786 |
| Q14 | iceblood 0.4.1, no data cache | 3,659 | 3,664 | 3,482 | 4,263 |
| Q14 | DuckDB 2.0.1, Parquet files | 6,527 | 7,496 | 5,829 | 2,810 |
| Q14 | DuckDB 2.0.1 | 5,127 | 5,134 | 3,858 | 2,806 |
| Q14 | Lakeserve 0.2.1 | 6,201 | 6,659 | 3,760 | 6,107 |
| Q14 | Polars 2.2.0 | 8,464 | 8,532 | 9,166 | 5,564 |
| Q14 | DataFusion 56.0.0, Parquet files | 11,821 | 12,943 | 11,871 | 8,505 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,701 | 19,816 | 18,952 | 7,915 |
| Q15 | iceblood 0.4.1 | 764 | 768 | 34 | 93 |
| Q15 | iceblood 0.4.1, no data cache | 713 | 717 | 290 | 74 |
| Q15 | DuckDB 2.0.1, Parquet files | 1,038 | 1,525 | 469 | 94 |
| Q15 | DuckDB 2.0.1 | 1,462 | 1,467 | 242 | 84 |
| Q15 | Pivot 0.1.2 | 1,174 | 1,479 | 142 | 84 |
| Q15 | Lakeserve 0.2.1 | 1,051 | 1,361 | 118 | 243 |
| Q15 | Polars 2.2.0 | 1,078 | 1,137 | 788 | 94 |
| Q15 | DataFusion 56.0.0, Parquet files | 1,065 | 1,763 | 1,038 | 94 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,451 | 2,148 | 1,445 | 75 |
| Q16 | iceblood 0.4.1 | 670 | 675 | 29 | 253 |
| Q16 | iceblood 0.4.1, no data cache | 695 | 699 | 501 | 247 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,338 | 2,019 | 503 | 254 |
| Q16 | DuckDB 2.0.1 | 1,595 | 1,601 | 140 | 244 |
| Q16 | Lakeserve 0.2.1 | 933 | 1,308 | 130 | 691 |
| Q16 | Polars 2.2.0 | 1,515 | 1,582 | 1,128 | 382 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,273 | 2,137 | 1,170 | 297 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,234 | 3,059 | 2,116 | 262 |
| Q17 | iceblood 0.4.1 | 1,640 | 1,645 | 160 | 1,930 |
| Q17 | iceblood 0.4.1, no data cache | 1,617 | 1,622 | 1,567 | 1,906 |
| Q17 | DuckDB 2.0.1, Parquet files | 2,214 | 3,051 | 1,219 | 1,975 |
| Q17 | DuckDB 2.0.1 | 2,723 | 2,731 | 779 | 1,965 |
| Q17 | Lakeserve 0.2.1 | 3,590 | 4,029 | 697 | 3,975 |
| Q17 | Polars 2.2.0 | 3,081 | 3,148 | 3,670 | 2,087 |
| Q17 | DataFusion 56.0.0, Parquet files | 4,477 | 5,617 | 4,510 | 2,086 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,690 | 11,879 | 10,913 | 1,672 |
| Q18 | iceblood 0.4.1 | 1,061 | 1,066 | 64 | 492 |
| Q18 | iceblood 0.4.1, no data cache | 1,055 | 1,060 | 564 | 480 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,542 | 2,335 | 753 | 528 |
| Q18 | DuckDB 2.0.1 | 1,875 | 1,882 | 309 | 518 |
| Q18 | Lakeserve 0.2.1 | 1,407 | 1,857 | 284 | 992 |
| Q18 | Polars 2.2.0 | 1,970 | 2,038 | 1,734 | 532 |
| Q18 | DataFusion 56.0.0, Parquet files | 1,435 | 2,412 | 1,558 | 532 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,642 | 3,513 | 2,668 | 485 |
| Q19 | iceblood 0.4.1 | 1,462 | 1,467 | 108 | 2,105 |
| Q19 | iceblood 0.4.1, no data cache | 1,411 | 1,416 | 1,101 | 2,108 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,859 | 2,642 | 936 | 2,020 |
| Q19 | DuckDB 2.0.1 | 2,200 | 2,207 | 672 | 2,020 |
| Q19 | Pivot 0.1.2 | 2,115 | 2,545 | 265 | 2,003 |
| Q19 | Lakeserve 0.2.1 | 2,409 | 2,874 | 552 | 3,710 |
| Q19 | Polars 2.2.0 | 2,203 | 2,264 | 2,004 | 2,128 |
| Q19 | DataFusion 56.0.0, Parquet files | 3,366 | 4,319 | 3,236 | 2,128 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,031 | 8,940 | 7,646 | 2,015 |
| Q20 | iceblood 0.4.1 | 545 | 548 | 15 | 125 |
| Q20 | iceblood 0.4.1, no data cache | 578 | 582 | 270 | 116 |
| Q20 | DuckDB 2.0.1, Parquet files | 765 | 1,172 | 274 | 127 |
| Q20 | DuckDB 2.0.1 | 935 | 939 | 85 | 116 |
| Q20 | Pivot 0.1.2 | 1,048 | 1,303 | 33 | 117 |
| Q20 | Lakeserve 0.2.1 | 808 | 1,055 | 79 | 226 |
| Q20 | Polars 2.2.0 | 1,108 | 1,168 | 864 | 128 |
| Q20 | DataFusion 56.0.0, Parquet files | 913 | 1,512 | 761 | 128 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,180 | 1,756 | 986 | 63 |
| Q21 | iceblood 0.4.1 | 516 | 520 | 18 | 106 |
| Q21 | iceblood 0.4.1, no data cache | 524 | 527 | 220 | 103 |
| Q21 | DuckDB 2.0.1, Parquet files | 852 | 1,340 | 284 | 103 |
| Q21 | DuckDB 2.0.1 | 1,033 | 1,038 | 65 | 101 |
| Q21 | Pivot 0.1.2 | 1,029 | 1,309 | 33 | 101 |
| Q21 | Lakeserve 0.2.1 | 702 | 1,025 | 64 | 115 |
| Q21 | Polars 2.2.0 | 966 | 1,025 | 694 | 103 |
| Q21 | DataFusion 56.0.0, Parquet files | 2,424 | 3,108 | 2,402 | 103 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,865 | 5,491 | 5,148 | 72 |
| Q22 | iceblood 0.4.1 | 669 | 672 | 106 | 302 |
| Q22 | iceblood 0.4.1, no data cache | 670 | 673 | 362 | 300 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,589 | 2,001 | 1,099 | 301 |
| Q22 | DuckDB 2.0.1 | 1,732 | 1,736 | 945 | 299 |
| Q22 | Lakeserve 0.2.1 | 1,010 | 1,282 | 500 | 342 |
| Q22 | Polars 2.2.0 | 3,571 | 3,628 | 3,169 | 300 |
| Q22 | DataFusion 56.0.0, Parquet files | 3,099 | 3,614 | 3,137 | 300 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,791 | 7,245 | 6,640 | 271 |
| Q23 | iceblood 0.4.1 | 3,042 | 3,047 | 1,341 | 2,554 |
| Q23 | iceblood 0.4.1, no data cache | 3,320 | 3,326 | 2,766 | 3,036 |
| Q23 | DuckDB 2.0.1, Parquet files | 9,943 | 10,822 | 9,108 | 2,564 |
| Q23 | DuckDB 2.0.1 | 10,386 | 10,393 | 7,961 | 2,552 |
| Q23 | Lakeserve 0.2.1 | 5,860 | 6,317 | 4,218 | 5,104 |
| Q23 | Polars 2.2.0 | 8,917 | 8,978 | 9,740 | 3,800 |
| Q23 | DataFusion 56.0.0, Parquet files | 14,239 | 15,479 | 14,283 | 6,886 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,931 | 19,087 | 17,761 | 6,604 |
| Q24 | iceblood 0.4.1 | 1,807 | 1,812 | 131 | 2,163 |
| Q24 | iceblood 0.4.1, no data cache | 1,784 | 1,789 | 1,217 | 2,149 |
| Q24 | DuckDB 2.0.1, Parquet files | 1,831 | 2,600 | 1,164 | 2,162 |
| Q24 | DuckDB 2.0.1 | 2,483 | 2,490 | 986 | 2,162 |
| Q24 | Pivot 0.1.2 | 2,523 | 2,973 | 477 | 2,144 |
| Q24 | Lakeserve 0.2.1 | 2,834 | 3,316 | 1,110 | 4,299 |
| Q24 | Polars 2.2.0 | 2,126 | 2,186 | 1,827 | 2,162 |
| Q24 | DataFusion 56.0.0, Parquet files | 7,946 | 8,960 | 7,916 | 4,301 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,340 | 19,351 | 18,000 | 4,292 |
| Q25 | iceblood 0.4.1 | 1,667 | 1,672 | 145 | 1,727 |
| Q25 | iceblood 0.4.1, no data cache | 1,618 | 1,623 | 1,436 | 1,698 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,552 | 3,352 | 1,221 | 2,653 |
| Q25 | DuckDB 2.0.1 | 2,892 | 2,899 | 793 | 2,643 |
| Q25 | Pivot 0.1.2 | 3,061 | 3,471 | 397 | 2,627 |
| Q25 | Lakeserve 0.2.1 | 3,187 | 3,672 | 685 | 4,540 |
| Q25 | Polars 2.2.0 | 3,227 | 3,287 | 3,286 | 2,765 |
| Q25 | DataFusion 56.0.0, Parquet files | 5,107 | 6,196 | 4,676 | 2,765 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,276 | 11,374 | 10,090 | 1,657 |
| Q26 | iceblood 0.4.1 | 699 | 704 | 32 | 428 |
| Q26 | iceblood 0.4.1, no data cache | 670 | 674 | 522 | 418 |
| Q26 | DuckDB 2.0.1, Parquet files | 929 | 1,562 | 464 | 420 |
| Q26 | DuckDB 2.0.1 | 1,276 | 1,282 | 138 | 410 |
| Q26 | Pivot 0.1.2 | 1,274 | 1,616 | 85 | 409 |
| Q26 | Lakeserve 0.2.1 | 1,021 | 1,397 | 138 | 820 |
| Q26 | Polars 2.2.0 | 1,433 | 1,493 | 1,006 | 436 |
| Q26 | DataFusion 56.0.0, Parquet files | 926 | 1,694 | 1,005 | 436 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,897 | 2,640 | 2,068 | 411 |
| Q27 | iceblood 0.4.1 | 1,776 | 1,781 | 126 | 2,891 |
| Q27 | iceblood 0.4.1, no data cache | 1,654 | 1,658 | 1,517 | 2,880 |
| Q27 | DuckDB 2.0.1, Parquet files | 2,002 | 2,675 | 834 | 2,891 |
| Q27 | DuckDB 2.0.1 | 2,078 | 2,084 | 535 | 2,891 |
| Q27 | Pivot 0.1.2 | 2,143 | 2,511 | 479 | 2,873 |
| Q27 | Lakeserve 0.2.1 | 2,695 | 3,072 | 1,108 | 5,574 |
| Q27 | Polars 2.2.0 | 2,610 | 2,670 | 2,744 | 3,426 |
| Q27 | DataFusion 56.0.0, Parquet files | 4,113 | 4,889 | 4,318 | 10,237 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,743 | 9,632 | 8,873 | 8,604 |
| Q28 | iceblood 0.4.1 | 1,124 | 1,126 | 516 | 1,697 |
| Q28 | iceblood 0.4.1, no data cache | 1,060 | 1,062 | 846 | 1,688 |
| Q28 | DuckDB 2.0.1, Parquet files | 3,394 | 3,541 | 2,967 | 1,703 |
| Q28 | DuckDB 2.0.1 | 3,175 | 3,177 | 2,638 | 1,702 |
| Q28 | Lakeserve 0.2.1 | 2,735 | 2,843 | 1,647 | 3,142 |
| Q28 | Polars 2.2.0 | 4,892 | 4,948 | 4,863 | 10,188 |
| Q28 | DataFusion 56.0.0, Parquet files | 3,303 | 3,723 | 3,325 | 10,087 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,395 | 4,727 | 4,157 | 10,093 |
| Q29 | iceblood 0.4.1 | 1,797 | 1,802 | 214 | 2,302 |
| Q29 | iceblood 0.4.1, no data cache | 1,696 | 1,701 | 1,435 | 2,290 |
| Q29 | DuckDB 2.0.1, Parquet files | 2,518 | 3,260 | 1,329 | 2,282 |
| Q29 | DuckDB 2.0.1 | 3,032 | 3,039 | 933 | 2,278 |
| Q29 | Lakeserve 0.2.1 | 3,637 | 4,081 | 717 | 4,762 |
| Q29 | Polars 2.2.0 | 3,333 | 3,397 | 3,249 | 2,392 |
| Q29 | DataFusion 56.0.0, Parquet files | 5,316 | 6,493 | 5,448 | 2,391 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 12,091 | 13,157 | 12,162 | 2,028 |
| Q30 | iceblood 0.4.1 | 903 | 907 | 44 | 154 |
| Q30 | iceblood 0.4.1, no data cache | 792 | 796 | 464 | 151 |
| Q30 | DuckDB 2.0.1, Parquet files | 1,201 | 1,677 | 596 | 143 |
| Q30 | DuckDB 2.0.1 | 1,077 | 1,082 | 164 | 143 |
| Q30 | Pivot 0.1.2 | 1,038 | 1,298 | 83 | 142 |
| Q30 | Lakeserve 0.2.1 | 1,186 | 1,495 | 318 | 246 |
| Q30 | Polars 2.2.0 | 1,768 | 1,827 | 1,540 | 147 |
| Q30 | DataFusion 56.0.0, Parquet files | 1,253 | 1,821 | 1,231 | 229 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,133 | 2,692 | 1,897 | 227 |
| Q31 | iceblood 0.4.1 | 1,057 | 1,061 | 172 | 1,390 |
| Q31 | iceblood 0.4.1, no data cache | 1,061 | 1,065 | 826 | 1,379 |
| Q31 | DuckDB 2.0.1, Parquet files | 2,032 | 2,569 | 1,322 | 1,400 |
| Q31 | DuckDB 2.0.1 | 2,189 | 2,194 | 824 | 1,400 |
| Q31 | Pivot 0.1.2 | 1,716 | 1,998 | 547 | 1,380 |
| Q31 | Lakeserve 0.2.1 | 3,941 | 4,252 | 1,134 | 3,748 |
| Q31 | Polars 2.2.0 | 2,216 | 2,277 | 2,269 | 1,401 |
| Q31 | DataFusion 56.0.0, Parquet files | 9,272 | 10,058 | 9,389 | 4,145 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 22,042 | 22,780 | 22,395 | 4,138 |
| Q32 | iceblood 0.4.1 | 517 | 521 | 9 | 114 |
| Q32 | iceblood 0.4.1, no data cache | 522 | 526 | 236 | 109 |
| Q32 | DuckDB 2.0.1, Parquet files | 922 | 1,293 | 365 | 121 |
| Q32 | DuckDB 2.0.1 | 855 | 859 | 44 | 104 |
| Q32 | Pivot 0.1.2 | 844 | 1,051 | 22 | 106 |
| Q32 | Lakeserve 0.2.1 | 940 | 1,183 | 70 | 233 |
| Q32 | Polars 2.2.0 | 1,619 | 1,676 | 1,516 | 231 |
| Q32 | DataFusion 56.0.0, Parquet files | 1,072 | 1,586 | 1,015 | 217 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,872 | 2,387 | 1,741 | 135 |
| Q33 | iceblood 0.4.1 | 1,395 | 1,400 | 124 | 2,672 |
| Q33 | iceblood 0.4.1, no data cache | 1,539 | 1,544 | 1,205 | 2,623 |
| Q33 | DuckDB 2.0.1, Parquet files | 2,515 | 3,285 | 1,479 | 2,564 |
| Q33 | DuckDB 2.0.1 | 2,070 | 2,077 | 560 | 2,552 |
| Q33 | Pivot 0.1.2 | 2,522 | 2,927 | 446 | 2,533 |
| Q33 | Lakeserve 0.2.1 | 2,263 | 2,727 | 559 | 4,604 |
| Q33 | Polars 2.2.0 | 3,211 | 3,271 | 3,021 | 2,672 |
| Q33 | DataFusion 56.0.0, Parquet files | 2,966 | 4,293 | 2,928 | 2,677 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,206 | 8,496 | 7,277 | 2,491 |
| Q34 | iceblood 0.4.1 | 826 | 830 | 97 | 519 |
| Q34 | iceblood 0.4.1, no data cache | 783 | 788 | 498 | 512 |
| Q34 | DuckDB 2.0.1, Parquet files | 1,301 | 1,946 | 707 | 533 |
| Q34 | DuckDB 2.0.1 | 1,787 | 1,793 | 424 | 533 |
| Q34 | Pivot 0.1.2 | 1,402 | 1,774 | 238 | 520 |
| Q34 | Lakeserve 0.2.1 | 1,832 | 2,275 | 559 | 2,436 |
| Q34 | Polars 2.2.0 | 1,872 | 1,930 | 1,402 | 875 |
| Q34 | DataFusion 56.0.0, Parquet files | 2,574 | 3,409 | 2,465 | 875 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,918 | 8,751 | 8,037 | 524 |
| Q35 | iceblood 0.4.1 | 1,171 | 1,177 | 164 | 414 |
| Q35 | iceblood 0.4.1, no data cache | 1,200 | 1,206 | 750 | 380 |
| Q35 | DuckDB 2.0.1, Parquet files | 1,993 | 2,898 | 1,340 | 404 |
| Q35 | DuckDB 2.0.1 | 2,267 | 2,275 | 756 | 394 |
| Q35 | Lakeserve 0.2.1 | 2,604 | 3,096 | 654 | 2,002 |
| Q35 | Polars 2.2.0 | 1,894 | 1,958 | 1,510 | 404 |
| Q35 | DataFusion 56.0.0, Parquet files | 3,198 | 4,456 | 3,116 | 403 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,378 | 7,573 | 6,268 | 396 |
| Q36 | iceblood 0.4.1 | 1,659 | 1,663 | 157 | 2,708 |
| Q36 | iceblood 0.4.1, no data cache | 1,670 | 1,674 | 1,278 | 2,692 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,922 | 2,424 | 1,072 | 2,706 |
| Q36 | DuckDB 2.0.1 | 1,972 | 1,977 | 669 | 2,706 |
| Q36 | Lakeserve 0.2.1 | 2,459 | 2,770 | 740 | 4,639 |
| Q36 | Polars 2.2.0 | 2,180 | 2,238 | 1,832 | 2,808 |
| Q36 | DataFusion 56.0.0, Parquet files | 3,599 | 4,316 | 3,763 | 8,382 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,610 | 8,358 | 7,633 | 8,052 |
| Q37 | iceblood 0.4.1 | 808 | 812 | 22 | 474 |
| Q37 | iceblood 0.4.1, no data cache | 776 | 780 | 549 | 462 |
| Q37 | DuckDB 2.0.1, Parquet files | 1,215 | 1,718 | 337 | 480 |
| Q37 | DuckDB 2.0.1 | 1,433 | 1,438 | 102 | 478 |
| Q37 | Pivot 0.1.2 | 1,759 | 2,049 | 306 | 461 |
| Q37 | Lakeserve 0.2.1 | 1,849 | 2,161 | 107 | 822 |
| Q37 | Polars 2.2.0 | 1,626 | 1,685 | 1,237 | 473 |
| Q37 | DataFusion 56.0.0, Parquet files | 2,639 | 3,384 | 2,586 | 473 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,113 | 4,998 | 4,002 | 445 |
| Q38 | iceblood 0.4.1 | 1,199 | 1,204 | 367 | 382 |
| Q38 | iceblood 0.4.1, no data cache | 1,066 | 1,071 | 721 | 366 |
| Q38 | DuckDB 2.0.1, Parquet files | 2,150 | 2,844 | 1,432 | 394 |
| Q38 | DuckDB 2.0.1 | 2,204 | 2,210 | 947 | 385 |
| Q38 | Lakeserve 0.2.1 | 2,232 | 2,599 | 900 | 1,961 |
| Q38 | Polars 2.2.0 | 1,888 | 1,948 | 1,566 | 390 |
| Q38 | DataFusion 56.0.0, Parquet files | 3,097 | 4,052 | 3,206 | 408 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,920 | 6,894 | 5,917 | 407 |
| Q39 | iceblood 0.4.1 | 602 | 606 | 71 | 91 |
| Q39 | iceblood 0.4.1, no data cache | 566 | 570 | 344 | 88 |
| Q39 | DuckDB 2.0.1, Parquet files | 784 | 1,281 | 472 | 88 |
| Q39 | DuckDB 2.0.1 | 1,177 | 1,182 | 250 | 86 |
| Q39 | Lakeserve 0.2.1 | 1,017 | 1,315 | 168 | 98 |
| Q39 | Polars 2.2.0 | 1,097 | 1,157 | 933 | 89 |
| Q39 | DataFusion 56.0.0, Parquet files | 3,333 | 3,941 | 3,373 | 144 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,847 | 6,469 | 5,812 | 61 |
| Q40 | iceblood 0.4.1 | 605 | 610 | 18 | 212 |
| Q40 | iceblood 0.4.1, no data cache | 615 | 619 | 283 | 179 |
| Q40 | DuckDB 2.0.1, Parquet files | 971 | 1,606 | 370 | 153 |
| Q40 | DuckDB 2.0.1 | 1,374 | 1,380 | 85 | 141 |
| Q40 | Lakeserve 0.2.1 | 1,056 | 1,445 | 137 | 470 |
| Q40 | Polars 2.2.0 | 1,086 | 1,150 | 810 | 214 |
| Q40 | DataFusion 56.0.0, Parquet files | 1,035 | 1,803 | 1,083 | 213 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,644 | 2,424 | 1,707 | 182 |
| Q41 | iceblood 0.4.1 | 310 | 312 | 10 | 3 |
| Q41 | iceblood 0.4.1, no data cache | 312 | 313 | 210 | 2 |
| Q41 | DuckDB 2.0.1, Parquet files | 284 | 407 | 135 | 1 |
| Q41 | DuckDB 2.0.1 | 385 | 387 | 32 | 1 |
| Q41 | Lakeserve 0.2.1 | 373 | 489 | 33 | 6 |
| Q41 | Polars 2.2.0 | 953 | 1,014 | 909 | 3 |
| Q41 | DataFusion 56.0.0, Parquet files | 251 | 419 | 240 | 2 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 434 | 612 | 403 | 2 |
| Q42 | iceblood 0.4.1 | 1,106 | 1,109 | 76 | 1,850 |
| Q42 | iceblood 0.4.1, no data cache | 1,411 | 1,414 | 1,223 | 1,845 |
| Q42 | DuckDB 2.0.1, Parquet files | 1,128 | 1,500 | 529 | 1,774 |
| Q42 | DuckDB 2.0.1 | 1,475 | 1,479 | 354 | 1,774 |
| Q42 | Pivot 0.1.2 | 1,326 | 1,579 | 150 | 1,757 |
| Q42 | Lakeserve 0.2.1 | 2,020 | 2,259 | 379 | 3,062 |
| Q42 | Polars 2.2.0 | 1,910 | 1,972 | 1,451 | 1,880 |
| Q42 | DataFusion 56.0.0, Parquet files | 2,749 | 3,350 | 2,668 | 1,880 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,740 | 6,333 | 5,690 | 1,769 |
| Q43 | iceblood 0.4.1 | 810 | 814 | 153 | 713 |
| Q43 | iceblood 0.4.1, no data cache | 822 | 826 | 498 | 705 |
| Q43 | DuckDB 2.0.1, Parquet files | 1,031 | 1,396 | 685 | 722 |
| Q43 | DuckDB 2.0.1 | 1,249 | 1,253 | 508 | 722 |
| Q43 | Pivot 0.1.2 | 1,483 | 1,714 | 762 | 708 |
| Q43 | Lakeserve 0.2.1 | 1,527 | 1,763 | 499 | 2,412 |
| Q43 | Polars 2.2.0 | 1,472 | 1,534 | 1,033 | 717 |
| Q43 | DataFusion 56.0.0, Parquet files | 2,300 | 2,886 | 2,231 | 717 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,415 | 6,025 | 5,277 | 717 |
| Q44 | iceblood 0.4.1 | 1,448 | 1,451 | 127 | 1,957 |
| Q44 | iceblood 0.4.1, no data cache | 1,685 | 1,688 | 1,299 | 1,979 |
| Q44 | DuckDB 2.0.1, Parquet files | 2,378 | 2,654 | 1,611 | 1,957 |
| Q44 | DuckDB 2.0.1 | 1,458 | 1,461 | 610 | 1,957 |
| Q44 | Pivot 0.1.2 | 1,816 | 1,963 | 516 | 1,940 |
| Q44 | Lakeserve 0.2.1 | 3,108 | 3,287 | 437 | 3,273 |
| Q44 | Polars 2.2.0 | 3,072 | 3,133 | 3,849 | 2,898 |
| Q44 | DataFusion 56.0.0, Parquet files | 7,194 | 7,692 | 7,146 | 4,638 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,652 | 11,147 | 10,807 | 4,638 |
| Q45 | iceblood 0.4.1 | 1,118 | 1,123 | 97 | 430 |
| Q45 | iceblood 0.4.1, no data cache | 1,358 | 1,363 | 1,057 | 731 |
| Q45 | DuckDB 2.0.1, Parquet files | 1,371 | 1,983 | 685 | 428 |
| Q45 | DuckDB 2.0.1 | 1,593 | 1,599 | 295 | 428 |
| Q45 | Pivot 0.1.2 | 1,481 | 1,817 | 180 | 423 |
| Q45 | Lakeserve 0.2.1 | 1,644 | 2,020 | 189 | 847 |
| Q45 | Polars 2.2.0 | 1,429 | 1,494 | 922 | 429 |
| Q45 | DataFusion 56.0.0, Parquet files | 1,650 | 2,375 | 1,548 | 429 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,012 | 3,770 | 2,900 | 427 |
| Q46 | iceblood 0.4.1 | 1,684 | 1,689 | 195 | 1,904 |
| Q46 | iceblood 0.4.1, no data cache | 1,896 | 1,901 | 1,268 | 1,954 |
| Q46 | DuckDB 2.0.1, Parquet files | 1,898 | 2,656 | 1,307 | 1,905 |
| Q46 | DuckDB 2.0.1 | 2,337 | 2,344 | 927 | 1,905 |
| Q46 | Pivot 0.1.2 | 2,180 | 2,663 | 443 | 1,890 |
| Q46 | Lakeserve 0.2.1 | 2,672 | 3,126 | 1,062 | 4,324 |
| Q46 | Polars 2.2.0 | 2,541 | 2,605 | 2,229 | 2,078 |
| Q46 | DataFusion 56.0.0, Parquet files | 3,568 | 4,535 | 3,597 | 2,081 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,512 | 11,448 | 10,483 | 1,902 |
| Q47 | iceblood 0.4.1 | 1,139 | 1,143 | 401 | 1,628 |
| Q47 | iceblood 0.4.1, no data cache | 1,082 | 1,086 | 799 | 1,626 |
| Q47 | DuckDB 2.0.1, Parquet files | 2,147 | 2,674 | 1,651 | 1,553 |
| Q47 | DuckDB 2.0.1 | 2,483 | 2,488 | 1,470 | 1,553 |
| Q47 | Lakeserve 0.2.1 | 2,297 | 2,604 | 1,336 | 3,362 |
| Q47 | Polars 2.2.0 | 2,578 | 2,636 | 2,284 | 1,658 |
| Q47 | DataFusion 56.0.0, Parquet files | 9,607 | 10,357 | 9,546 | 4,934 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 21,574 | 22,364 | 21,800 | 4,601 |
| Q48 | iceblood 0.4.1 | 1,221 | 1,226 | 143 | 2,286 |
| Q48 | iceblood 0.4.1, no data cache | 1,160 | 1,201 | 893 | 2,275 |
| Q48 | DuckDB 2.0.1, Parquet files | 1,759 | 2,407 | 1,142 | 2,218 |
| Q48 | DuckDB 2.0.1 | 2,147 | 2,153 | 910 | 2,218 |
| Q48 | Pivot 0.1.2 | 1,946 | 2,286 | 413 | 2,202 |
| Q48 | Lakeserve 0.2.1 | 2,544 | 2,912 | 883 | 4,589 |
| Q48 | Polars 2.2.0 | 2,210 | 2,269 | 2,604 | 2,296 |
| Q48 | DataFusion 56.0.0, Parquet files | 3,841 | 4,656 | 4,000 | 2,296 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 12,146 | 12,957 | 12,051 | 2,210 |
| Q49 | iceblood 0.4.1 | 2,258 | 2,265 | 172 | 4,063 |
| Q49 | iceblood 0.4.1, no data cache | 1,933 | 1,940 | 1,586 | 4,035 |
| Q49 | DuckDB 2.0.1, Parquet files | 3,147 | 4,269 | 1,490 | 4,298 |
| Q49 | DuckDB 2.0.1 | 3,168 | 3,178 | 959 | 4,349 |
| Q49 | Lakeserve 0.2.1 | 3,046 | 3,666 | 845 | 7,035 |
| Q49 | Polars 2.2.0 | 3,909 | 3,974 | 3,889 | 4,463 |
| Q49 | DataFusion 56.0.0, Parquet files | 4,354 | 5,746 | 4,151 | 4,466 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,661 | 11,144 | 9,872 | 4,274 |
| Q50 | iceblood 0.4.1 | 1,260 | 1,264 | 139 | 1,594 |
| Q50 | iceblood 0.4.1, no data cache | 1,261 | 1,265 | 918 | 1,581 |
| Q50 | DuckDB 2.0.1, Parquet files | 1,744 | 2,233 | 1,120 | 1,504 |
| Q50 | DuckDB 2.0.1 | 2,024 | 2,029 | 860 | 1,504 |
| Q50 | Pivot 0.1.2 | 1,708 | 2,016 | 221 | 1,487 |
| Q50 | Lakeserve 0.2.1 | 2,551 | 2,849 | 610 | 3,118 |
| Q50 | Polars 2.2.0 | 2,036 | 2,100 | 1,792 | 1,614 |
| Q50 | DataFusion 56.0.0, Parquet files | 3,671 | 4,386 | 3,680 | 1,614 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,168 | 7,867 | 7,063 | 1,497 |
| Q51 | iceblood 0.4.1 | 1,776 | 1,784 | 514 | 1,956 |
| Q51 | iceblood 0.4.1, no data cache | 1,595 | 1,599 | 1,734 | 1,945 |
| Q51 | DuckDB 2.0.1, Parquet files | 4,087 | 4,618 | 4,583 | 1,869 |
| Q51 | DuckDB 2.0.1 | 5,239 | 5,244 | 4,454 | 1,869 |
| Q51 | Lakeserve 0.2.1 | 5,417 | 5,722 | 3,547 | 3,514 |
| Q51 | Polars 2.2.0 | 3,803 | 3,862 | 3,804 | 1,974 |
| Q51 | DataFusion 56.0.0, Parquet files | 6,267 | 7,019 | 6,124 | 1,975 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,957 | 8,728 | 8,017 | 1,863 |
| Q52 | iceblood 0.4.1 | 1,007 | 1,010 | 75 | 1,851 |
| Q52 | iceblood 0.4.1, no data cache | 1,305 | 1,309 | 848 | 1,844 |
| Q52 | DuckDB 2.0.1, Parquet files | 1,181 | 1,565 | 527 | 1,775 |
| Q52 | DuckDB 2.0.1 | 1,452 | 1,456 | 354 | 1,774 |
| Q52 | Pivot 0.1.2 | 1,362 | 1,596 | 150 | 1,758 |
| Q52 | Lakeserve 0.2.1 | 1,974 | 2,212 | 383 | 3,067 |
| Q52 | Polars 2.2.0 | 1,916 | 1,975 | 1,571 | 1,880 |
| Q52 | DataFusion 56.0.0, Parquet files | 2,600 | 3,168 | 2,715 | 1,880 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,355 | 5,987 | 5,619 | 1,769 |
| Q53 | iceblood 0.4.1 | 982 | 986 | 84 | 1,638 |
| Q53 | iceblood 0.4.1, no data cache | 969 | 973 | 629 | 1,634 |
| Q53 | DuckDB 2.0.1, Parquet files | 1,241 | 1,729 | 657 | 1,553 |
| Q53 | DuckDB 2.0.1 | 1,508 | 1,513 | 440 | 1,553 |
| Q53 | Lakeserve 0.2.1 | 1,937 | 2,261 | 518 | 3,339 |
| Q53 | Polars 2.2.0 | 1,875 | 1,934 | 1,558 | 1,658 |
| Q53 | DataFusion 56.0.0, Parquet files | 2,687 | 3,373 | 2,665 | 1,658 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,927 | 7,817 | 6,860 | 1,548 |
| Q54 | iceblood 0.4.1 | 1,341 | 1,348 | 85 | 831 |
| Q54 | iceblood 0.4.1, no data cache | 1,411 | 1,418 | 911 | 798 |
| Q54 | DuckDB 2.0.1, Parquet files | 2,397 | 3,415 | 998 | 1,475 |
| Q54 | DuckDB 2.0.1 | 2,285 | 2,294 | 346 | 1,463 |
| Q54 | Pivot 0.1.2 | 2,646 | 3,282 | 359 | 1,445 |
| Q54 | Lakeserve 0.2.1 | 3,328 | 3,927 | 519 | 3,594 |
| Q54 | Polars 2.2.0 | 2,378 | 2,445 | 2,619 | 1,473 |
| Q54 | DataFusion 56.0.0, Parquet files | 3,552 | 4,937 | 3,610 | 1,472 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,099 | 7,475 | 5,662 | 728 |
| Q55 | iceblood 0.4.1 | 1,216 | 1,219 | 74 | 1,848 |
| Q55 | iceblood 0.4.1, no data cache | 1,047 | 1,050 | 807 | 1,845 |
| Q55 | DuckDB 2.0.1, Parquet files | 1,182 | 1,547 | 530 | 1,774 |
| Q55 | DuckDB 2.0.1 | 1,334 | 1,338 | 353 | 1,774 |
| Q55 | Pivot 0.1.2 | 1,340 | 1,551 | 152 | 1,758 |
| Q55 | Lakeserve 0.2.1 | 2,046 | 2,318 | 378 | 3,064 |
| Q55 | Polars 2.2.0 | 1,927 | 1,984 | 1,526 | 1,880 |
| Q55 | DataFusion 56.0.0, Parquet files | 2,770 | 3,360 | 2,729 | 1,880 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,732 | 6,394 | 5,677 | 1,769 |
| Q56 | iceblood 0.4.1 | 1,374 | 1,379 | 119 | 2,676 |
| Q56 | iceblood 0.4.1, no data cache | 1,588 | 1,593 | 1,276 | 2,616 |
| Q56 | DuckDB 2.0.1, Parquet files | 2,574 | 3,359 | 1,485 | 2,571 |
| Q56 | DuckDB 2.0.1 | 2,102 | 2,109 | 529 | 2,560 |
| Q56 | Pivot 0.1.2 | 2,143 | 2,530 | 294 | 2,540 |
| Q56 | Lakeserve 0.2.1 | 2,318 | 2,740 | 555 | 4,566 |
| Q56 | Polars 2.2.0 | 3,118 | 3,177 | 3,428 | 2,679 |
| Q56 | DataFusion 56.0.0, Parquet files | 3,078 | 4,202 | 3,084 | 2,684 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,394 | 8,592 | 7,502 | 2,482 |
| Q57 | iceblood 0.4.1 | 643 | 647 | 143 | 280 |
| Q57 | iceblood 0.4.1, no data cache | 654 | 658 | 376 | 262 |
| Q57 | DuckDB 2.0.1, Parquet files | 1,132 | 1,620 | 735 | 269 |
| Q57 | DuckDB 2.0.1 | 1,386 | 1,391 | 511 | 260 |
| Q57 | Lakeserve 0.2.1 | 1,163 | 1,531 | 583 | 746 |
| Q57 | Polars 2.2.0 | 1,472 | 1,532 | 1,367 | 268 |
| Q57 | DataFusion 56.0.0, Parquet files | 3,670 | 4,314 | 3,683 | 774 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,892 | 7,705 | 6,895 | 653 |
| Q58 | iceblood 0.4.1 | 1,527 | 1,531 | 124 | 2,448 |
| Q58 | iceblood 0.4.1, no data cache | 1,340 | 1,345 | 955 | 2,384 |
| Q58 | DuckDB 2.0.1, Parquet files | 2,923 | 3,617 | 1,386 | 2,335 |
| Q58 | DuckDB 2.0.1 | 2,411 | 2,417 | 517 | 2,323 |
| Q58 | Pivot 0.1.2 | 2,518 | 2,885 | 359 | 2,304 |
| Q58 | Lakeserve 0.2.1 | 3,202 | 3,591 | 505 | 4,142 |
| Q58 | Polars 2.2.0 | 2,808 | 2,872 | 2,709 | 2,441 |
| Q58 | DataFusion 56.0.0, Parquet files | 4,366 | 5,422 | 4,582 | 3,140 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,569 | 8,537 | 7,546 | 2,249 |
| Q59 | iceblood 0.4.1 | 838 | 841 | 325 | 712 |
| Q59 | iceblood 0.4.1, no data cache | 880 | 883 | 540 | 704 |
| Q59 | DuckDB 2.0.1, Parquet files | 2,131 | 2,553 | 1,789 | 722 |
| Q59 | DuckDB 2.0.1 | 1,587 | 1,591 | 808 | 722 |
| Q59 | Pivot 0.1.2 | 3,458 | 3,686 | 2,770 | 708 |
| Q59 | Lakeserve 0.2.1 | 2,278 | 2,523 | 980 | 2,419 |
| Q59 | Polars 2.2.0 | 2,817 | 2,881 | 2,737 | 718 |
| Q59 | DataFusion 56.0.0, Parquet files | 6,771 | 7,469 | 6,700 | 1,414 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,698 | 11,277 | 10,732 | 1,414 |
| Q60 | iceblood 0.4.1 | 1,541 | 1,547 | 151 | 2,676 |
| Q60 | iceblood 0.4.1, no data cache | 1,566 | 1,571 | 1,171 | 2,606 |
| Q60 | DuckDB 2.0.1, Parquet files | 2,633 | 3,390 | 1,613 | 2,564 |
| Q60 | DuckDB 2.0.1 | 2,339 | 2,346 | 600 | 2,552 |
| Q60 | Pivot 0.1.2 | 2,279 | 2,744 | 407 | 2,533 |
| Q60 | Lakeserve 0.2.1 | 2,351 | 2,794 | 593 | 4,672 |
| Q60 | Polars 2.2.0 | 2,973 | 3,037 | 3,590 | 2,671 |
| Q60 | DataFusion 56.0.0, Parquet files | 3,106 | 4,187 | 2,925 | 2,676 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,130 | 8,189 | 7,336 | 2,517 |
| Q61 | iceblood 0.4.1 | 1,631 | 1,637 | 216 | 2,486 |
| Q61 | iceblood 0.4.1, no data cache | 2,431 | 2,436 | 1,793 | 3,729 |
| Q61 | DuckDB 2.0.1, Parquet files | 2,829 | 3,737 | 1,878 | 2,394 |
| Q61 | DuckDB 2.0.1 | 2,415 | 2,423 | 693 | 2,393 |
| Q61 | Lakeserve 0.2.1 | 2,301 | 2,903 | 767 | 4,118 |
| Q61 | Polars 2.2.0 | 2,382 | 2,443 | 1,924 | 2,500 |
| Q61 | DataFusion 56.0.0, Parquet files | 3,560 | 4,776 | 3,668 | 4,605 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,662 | 10,776 | 9,412 | 4,379 |
| Q62 | iceblood 0.4.1 | 634 | 643 | 70 | 253 |
| Q62 | iceblood 0.4.1, no data cache | 601 | 605 | 285 | 251 |
| Q62 | DuckDB 2.0.1, Parquet files | 726 | 1,366 | 466 | 256 |
| Q62 | DuckDB 2.0.1 | 1,122 | 1,128 | 192 | 256 |
| Q62 | Pivot 0.1.2 | 1,198 | 1,554 | 257 | 251 |
| Q62 | Lakeserve 0.2.1 | 894 | 1,249 | 204 | 579 |
| Q62 | Polars 2.2.0 | 968 | 1,029 | 538 | 280 |
| Q62 | DataFusion 56.0.0, Parquet files | 1,218 | 1,910 | 1,151 | 280 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,812 | 3,553 | 2,755 | 253 |
| Q63 | iceblood 0.4.1 | 966 | 970 | 83 | 1,639 |
| Q63 | iceblood 0.4.1, no data cache | 974 | 978 | 838 | 1,633 |
| Q63 | DuckDB 2.0.1, Parquet files | 1,245 | 1,736 | 662 | 1,553 |
| Q63 | DuckDB 2.0.1 | 1,537 | 1,542 | 440 | 1,553 |
| Q63 | Lakeserve 0.2.1 | 2,006 | 2,310 | 523 | 3,336 |
| Q63 | Polars 2.2.0 | 1,868 | 1,929 | 1,694 | 1,658 |
| Q63 | DataFusion 56.0.0, Parquet files | 2,944 | 3,699 | 2,650 | 1,658 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,924 | 7,653 | 6,772 | 1,548 |
| Q64 | iceblood 0.4.1 | 3,399 | 3,407 | 259 | 4,791 |
| Q64 | iceblood 0.4.1, no data cache | 3,257 | 3,266 | 3,070 | 4,987 |
| Q64 | DuckDB 2.0.1, Parquet files | 5,382 | 7,071 | 3,865 | 4,717 |
| Q64 | DuckDB 2.0.1 | 4,675 | 4,689 | 1,808 | 4,717 |
| Q64 | Pivot 0.1.2 | 4,746 | 5,662 | 706 | 4,689 |
| Q64 | Lakeserve 0.2.1 | 5,157 | 6,083 | 1,450 | 7,397 |
| Q64 | Polars 2.2.0 | 5,007 | 5,078 | 4,633 | 4,838 |
| Q64 | DataFusion 56.0.0, Parquet files | 17,838 | 19,939 | 17,380 | 10,164 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 44,594 | 46,613 | 45,320 | 9,398 |
| Q65 | iceblood 0.4.1 | 1,465 | 1,469 | 452 | 1,644 |
| Q65 | iceblood 0.4.1, no data cache | 1,523 | 1,527 | 1,116 | 1,637 |
| Q65 | DuckDB 2.0.1, Parquet files | 2,652 | 3,147 | 2,251 | 1,560 |
| Q65 | DuckDB 2.0.1 | 2,003 | 2,008 | 1,028 | 1,560 |
| Q65 | Pivot 0.1.2 | 2,757 | 3,047 | 1,693 | 1,544 |
| Q65 | Lakeserve 0.2.1 | 3,211 | 3,536 | 1,564 | 3,347 |
| Q65 | Polars 2.2.0 | 2,186 | 2,250 | 1,618 | 1,665 |
| Q65 | DataFusion 56.0.0, Parquet files | 5,435 | 6,126 | 5,640 | 3,302 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,475 | 12,188 | 11,485 | 3,080 |
| Q66 | iceblood 0.4.1 | 897 | 902 | 98 | 990 |
| Q66 | iceblood 0.4.1, no data cache | 874 | 879 | 551 | 996 |
| Q66 | DuckDB 2.0.1, Parquet files | 1,440 | 2,217 | 891 | 1,061 |
| Q66 | DuckDB 2.0.1 | 1,647 | 1,654 | 315 | 1,053 |
| Q66 | Lakeserve 0.2.1 | 1,295 | 1,747 | 398 | 2,316 |
| Q66 | Polars 2.2.0 | 1,542 | 1,602 | 1,736 | 1,058 |
| Q66 | DataFusion 56.0.0, Parquet files | 1,519 | 2,459 | 1,589 | 1,058 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,400 | 4,293 | 3,055 | 979 |
| Q67 | iceblood 0.4.1 | 1,595 | 1,599 | 822 | 1,900 |
| Q67 | iceblood 0.4.1, no data cache | 1,728 | 1,732 | 1,231 | 1,897 |
| Q67 | DuckDB 2.0.1, Parquet files | 7,482 | 8,024 | 6,998 | 1,821 |
| Q67 | DuckDB 2.0.1 | 7,540 | 7,545 | 6,541 | 1,821 |
| Q67 | Lakeserve 0.2.1 | 3,986 | 4,286 | 2,811 | 4,120 |
| Q67 | Polars 2.2.0 | 7,604 | 7,663 | 7,281 | 1,928 |
| Q67 | DataFusion 56.0.0, Parquet files | 33,719 | 34,468 | 33,838 | 1,928 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 36,242 | 37,206 | 36,516 | 1,814 |
| Q68 | iceblood 0.4.1 | 2,288 | 2,293 | 166 | 3,277 |
| Q68 | iceblood 0.4.1, no data cache | 2,475 | 2,480 | 1,427 | 3,283 |
| Q68 | DuckDB 2.0.1, Parquet files | 2,124 | 2,902 | 1,313 | 3,042 |
| Q68 | DuckDB 2.0.1 | 2,571 | 2,578 | 950 | 3,042 |
| Q68 | Pivot 0.1.2 | 2,607 | 3,089 | 456 | 3,025 |
| Q68 | Lakeserve 0.2.1 | 2,900 | 3,351 | 856 | 5,987 |
| Q68 | Polars 2.2.0 | 2,738 | 2,800 | 2,153 | 3,213 |
| Q68 | DataFusion 56.0.0, Parquet files | 3,891 | 5,008 | 4,139 | 3,216 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,760 | 11,648 | 10,631 | 3,037 |
| Q69 | iceblood 0.4.1 | 1,164 | 1,169 | 90 | 408 |
| Q69 | iceblood 0.4.1, no data cache | 1,137 | 1,143 | 872 | 372 |
| Q69 | DuckDB 2.0.1, Parquet files | 1,829 | 2,686 | 958 | 394 |
| Q69 | DuckDB 2.0.1 | 2,519 | 2,527 | 405 | 383 |
| Q69 | Pivot 0.1.2 | 2,070 | 2,543 | 189 | 365 |
| Q69 | Lakeserve 0.2.1 | 2,852 | 3,446 | 449 | 1,975 |
| Q69 | Polars 2.2.0 | 1,803 | 1,864 | 1,448 | 392 |
| Q69 | DataFusion 56.0.0, Parquet files | 2,863 | 4,110 | 2,881 | 392 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,791 | 7,040 | 6,054 | 386 |
| Q70 | iceblood 0.4.1 | 1,154 | 1,158 | 266 | 1,019 |
| Q70 | iceblood 0.4.1, no data cache | 1,076 | 1,079 | 823 | 1,013 |
| Q70 | DuckDB 2.0.1, Parquet files | 1,587 | 1,972 | 1,207 | 1,029 |
| Q70 | DuckDB 2.0.1 | 1,322 | 1,326 | 525 | 1,029 |
| Q70 | Lakeserve 0.2.1 | 2,167 | 2,412 | 796 | 2,246 |
| Q70 | Polars 2.2.0 | 2,498 | 2,555 | 2,523 | 2,049 |
| Q70 | DataFusion 56.0.0, Parquet files | 5,333 | 5,926 | 5,224 | 2,029 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,120 | 11,718 | 11,017 | 2,028 |
| Q71 | iceblood 0.4.1 | 1,492 | 1,498 | 131 | 2,474 |
| Q71 | iceblood 0.4.1, no data cache | 1,414 | 1,420 | 975 | 2,459 |
| Q71 | DuckDB 2.0.1, Parquet files | 2,807 | 3,587 | 1,049 | 2,491 |
| Q71 | DuckDB 2.0.1 | 3,084 | 3,091 | 591 | 2,480 |
| Q71 | Pivot 0.1.2 | 2,204 | 2,633 | 396 | 2,461 |
| Q71 | Lakeserve 0.2.1 | 2,394 | 2,843 | 620 | 4,268 |
| Q71 | Polars 2.2.0 | 2,936 | 2,995 | 3,243 | 2,488 |
| Q71 | DataFusion 56.0.0, Parquet files | 2,901 | 4,078 | 2,944 | 2,489 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,282 | 8,438 | 7,114 | 2,448 |
| Q72 | iceblood 0.4.1 | 1,005 | 1,011 | 143 | 794 |
| Q72 | iceblood 0.4.1, no data cache | 1,086 | 1,093 | 947 | 761 |
| Q72 | DuckDB 2.0.1, Parquet files | 2,983 | 4,201 | 1,801 | 761 |
| Q72 | DuckDB 2.0.1 | 3,075 | 3,085 | 854 | 1,474 |
| Q72 | Pivot 0.1.2 | 2,878 | 3,628 | 646 | 783 |
| Q72 | Lakeserve 0.2.1 | 3,225 | 3,881 | 1,738 | 2,313 |
| Q72 | Polars 2.2.0 | 1,999 | 2,062 | 1,514 | 869 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,562 | 18,985 | 17,447 | 1,677 |
| Q73 | iceblood 0.4.1 | 794 | 799 | 76 | 519 |
| Q73 | iceblood 0.4.1, no data cache | 796 | 800 | 488 | 512 |
| Q73 | DuckDB 2.0.1, Parquet files | 1,306 | 2,127 | 661 | 531 |
| Q73 | DuckDB 2.0.1 | 1,570 | 1,576 | 383 | 531 |
| Q73 | Pivot 0.1.2 | 1,494 | 1,850 | 240 | 520 |
| Q73 | Lakeserve 0.2.1 | 1,910 | 2,281 | 429 | 2,473 |
| Q73 | Polars 2.2.0 | 1,719 | 1,781 | 1,441 | 875 |
| Q73 | DataFusion 56.0.0, Parquet files | 2,587 | 3,595 | 2,511 | 875 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,002 | 8,893 | 8,062 | 524 |
| Q74 | iceblood 0.4.1 | 1,535 | 1,539 | 365 | 1,395 |
| Q74 | iceblood 0.4.1, no data cache | 1,434 | 1,438 | 1,208 | 1,387 |
| Q74 | DuckDB 2.0.1, Parquet files | 2,295 | 2,854 | 1,945 | 1,407 |
| Q74 | DuckDB 2.0.1 | 2,573 | 2,578 | 1,687 | 1,407 |
| Q74 | Pivot 0.1.2 | 2,846 | 3,146 | 1,611 | 1,386 |
| Q74 | Lakeserve 0.2.1 | 3,572 | 3,887 | 1,376 | 3,593 |
| Q74 | Polars 2.2.0 | 2,800 | 2,862 | 2,899 | 1,412 |
| Q74 | DataFusion 56.0.0, Parquet files | 8,251 | 9,074 | 8,228 | 2,796 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 15,113 | 15,848 | 14,967 | 2,795 |
| Q75 | iceblood 0.4.1 | 2,324 | 2,330 | 536 | 3,682 |
| Q75 | iceblood 0.4.1, no data cache | 2,353 | 2,360 | 1,886 | 3,795 |
| Q75 | DuckDB 2.0.1, Parquet files | 4,515 | 5,551 | 2,259 | 3,539 |
| Q75 | DuckDB 2.0.1 | 5,452 | 5,461 | 1,574 | 3,532 |
| Q75 | Pivot 0.1.2 | 3,143 | 3,734 | 931 | 3,544 |
| Q75 | Lakeserve 0.2.1 | 4,223 | 4,810 | 1,562 | 6,760 |
| Q75 | Polars 2.2.0 | 5,013 | 5,074 | 5,414 | 3,686 |
| Q75 | DataFusion 56.0.0, Parquet files | 8,078 | 9,566 | 7,693 | 6,957 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 13,882 | 15,355 | 13,857 | 6,620 |
| Q76 | iceblood 0.4.1 | 1,741 | 1,747 | 322 | 3,349 |
| Q76 | iceblood 0.4.1, no data cache | 1,718 | 1,723 | 1,564 | 3,338 |
| Q76 | DuckDB 2.0.1, Parquet files | 2,655 | 3,445 | 1,352 | 3,254 |
| Q76 | DuckDB 2.0.1 | 2,956 | 2,963 | 851 | 3,254 |
| Q76 | Lakeserve 0.2.1 | 2,162 | 2,581 | 773 | 5,684 |
| Q76 | Polars 2.2.0 | 2,742 | 2,802 | 2,276 | 3,357 |
| Q76 | DataFusion 56.0.0, Parquet files | 2,874 | 3,977 | 2,915 | 3,359 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,851 | 7,944 | 6,604 | 3,246 |
| Q77 | iceblood 0.4.1 | 1,405 | 1,412 | 146 | 3,059 |
| Q77 | iceblood 0.4.1, no data cache | 1,529 | 1,536 | 1,028 | 2,936 |
| Q77 | DuckDB 2.0.1, Parquet files | 4,113 | 5,224 | 1,680 | 3,010 |
| Q77 | DuckDB 2.0.1 | 3,769 | 3,779 | 770 | 3,000 |
| Q77 | Lakeserve 0.2.1 | 2,492 | 3,173 | 609 | 5,396 |
| Q77 | Polars 2.2.0 | 4,104 | 4,167 | 4,160 | 3,041 |
| Q77 | DataFusion 56.0.0, Parquet files | 3,236 | 4,774 | 3,349 | 3,005 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,877 | 8,379 | 6,782 | 2,871 |
| Q78 | iceblood 0.4.1 | 2,704 | 2,710 | 604 | 3,849 |
| Q78 | iceblood 0.4.1, no data cache | 3,100 | 3,106 | 3,190 | 4,764 |
| Q78 | DuckDB 2.0.1, Parquet files | 6,344 | 7,248 | 3,969 | 3,738 |
| Q78 | DuckDB 2.0.1 | 5,595 | 5,603 | 2,948 | 3,729 |
| Q78 | Pivot 0.1.2 | 5,660 | 6,126 | 3,025 | 3,706 |
| Q78 | Lakeserve 0.2.1 | 5,352 | 5,902 | 2,464 | 6,568 |
| Q78 | Polars 2.2.0 | 5,356 | 5,417 | 4,325 | 3,842 |
| Q78 | DataFusion 56.0.0, Parquet files | 6,978 | 8,331 | 7,384 | 3,845 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,782 | 10,029 | 8,681 | 3,727 |
| Q79 | iceblood 0.4.1 | 1,675 | 1,680 | 222 | 1,903 |
| Q79 | iceblood 0.4.1, no data cache | 1,475 | 1,479 | 979 | 1,892 |
| Q79 | DuckDB 2.0.1, Parquet files | 1,775 | 2,431 | 1,269 | 1,896 |
| Q79 | DuckDB 2.0.1 | 2,124 | 2,130 | 965 | 1,896 |
| Q79 | Pivot 0.1.2 | 2,017 | 2,389 | 562 | 1,881 |
| Q79 | Lakeserve 0.2.1 | 2,412 | 2,762 | 939 | 4,313 |
| Q79 | Polars 2.2.0 | 2,359 | 2,418 | 2,414 | 2,066 |
| Q79 | DataFusion 56.0.0, Parquet files | 3,492 | 4,336 | 3,415 | 2,067 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,032 | 9,855 | 9,097 | 1,891 |
| Q80 | iceblood 0.4.1 | 2,311 | 2,320 | 196 | 4,975 |
| Q80 | iceblood 0.4.1, no data cache | 2,782 | 2,791 | 1,740 | 5,100 |
| Q80 | DuckDB 2.0.1, Parquet files | 5,002 | 6,518 | 2,042 | 4,766 |
| Q80 | DuckDB 2.0.1 | 3,999 | 4,012 | 1,034 | 4,756 |
| Q80 | Lakeserve 0.2.1 | 3,222 | 4,110 | 1,103 | 7,965 |
| Q80 | Polars 2.2.0 | 4,435 | 4,500 | 4,117 | 5,003 |
| Q80 | DataFusion 56.0.0, Parquet files | 4,903 | 6,771 | 4,971 | 5,002 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,196 | 12,035 | 9,982 | 4,703 |
| Q81 | iceblood 0.4.1 | 747 | 751 | 60 | 164 |
| Q81 | iceblood 0.4.1, no data cache | 812 | 816 | 437 | 140 |
| Q81 | DuckDB 2.0.1, Parquet files | 1,668 | 2,154 | 948 | 141 |
| Q81 | DuckDB 2.0.1 | 1,106 | 1,111 | 263 | 141 |
| Q81 | Pivot 0.1.2 | 1,056 | 1,361 | 105 | 193 |
| Q81 | Lakeserve 0.2.1 | 1,146 | 1,464 | 276 | 323 |
| Q81 | Polars 2.2.0 | 1,696 | 1,760 | 1,531 | 199 |
| Q81 | DataFusion 56.0.0, Parquet files | 1,092 | 1,635 | 1,054 | 255 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,133 | 2,700 | 2,255 | 231 |
| Q82 | iceblood 0.4.1 | 1,097 | 1,101 | 37 | 960 |
| Q82 | iceblood 0.4.1, no data cache | 999 | 1,003 | 795 | 946 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,515 | 2,026 | 418 | 959 |
| Q82 | DuckDB 2.0.1 | 1,645 | 1,650 | 179 | 957 |
| Q82 | Pivot 0.1.2 | 1,772 | 2,042 | 86 | 937 |
| Q82 | Lakeserve 0.2.1 | 2,033 | 2,330 | 220 | 1,586 |
| Q82 | Polars 2.2.0 | 1,872 | 1,934 | 1,567 | 952 |
| Q82 | DataFusion 56.0.0, Parquet files | 3,740 | 4,480 | 3,789 | 952 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,418 | 7,220 | 6,465 | 924 |
| Q83 | iceblood 0.4.1 | 615 | 620 | 40 | 274 |
| Q83 | iceblood 0.4.1, no data cache | 615 | 619 | 418 | 257 |
| Q83 | DuckDB 2.0.1, Parquet files | 1,814 | 2,430 | 949 | 258 |
| Q83 | DuckDB 2.0.1 | 1,489 | 1,495 | 110 | 258 |
| Q83 | Pivot 0.1.2 | 1,653 | 1,996 | 47 | 276 |
| Q83 | Lakeserve 0.2.1 | 1,338 | 1,716 | 151 | 602 |
| Q83 | Polars 2.2.0 | 1,586 | 1,648 | 1,449 | 282 |
| Q83 | DataFusion 56.0.0, Parquet files | 1,582 | 2,356 | 1,426 | 284 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,861 | 3,562 | 2,807 | 249 |
| Q84 | iceblood 0.4.1 | 588 | 593 | 26 | 141 |
| Q84 | iceblood 0.4.1, no data cache | 542 | 547 | 286 | 136 |
| Q84 | DuckDB 2.0.1, Parquet files | 1,108 | 1,845 | 475 | 134 |
| Q84 | DuckDB 2.0.1 | 1,770 | 1,777 | 148 | 134 |
| Q84 | Lakeserve 0.2.1 | 1,072 | 1,512 | 138 | 207 |
| Q84 | Polars 2.2.0 | 1,394 | 1,454 | 932 | 135 |
| Q84 | DataFusion 56.0.0, Parquet files | 999 | 1,921 | 987 | 135 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,355 | 2,169 | 1,180 | 134 |
| Q85 | iceblood 0.4.1 | 1,184 | 1,190 | 58 | 957 |
| Q85 | iceblood 0.4.1, no data cache | 1,116 | 1,121 | 844 | 947 |
| Q85 | DuckDB 2.0.1, Parquet files | 1,708 | 2,595 | 780 | 946 |
| Q85 | DuckDB 2.0.1 | 2,243 | 2,251 | 343 | 946 |
| Q85 | Pivot 0.1.2 | 2,049 | 2,560 | 119 | 939 |
| Q85 | Lakeserve 0.2.1 | 1,741 | 2,241 | 348 | 1,825 |
| Q85 | Polars 2.2.0 | 1,746 | 1,813 | 1,194 | 944 |
| Q85 | DataFusion 56.0.0, Parquet files | 2,339 | 3,448 | 2,438 | 946 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,065 | 6,004 | 4,806 | 945 |
| Q86 | iceblood 0.4.1 | 721 | 725 | 38 | 448 |
| Q86 | iceblood 0.4.1, no data cache | 697 | 700 | 348 | 445 |
| Q86 | DuckDB 2.0.1, Parquet files | 895 | 1,325 | 365 | 448 |
| Q86 | DuckDB 2.0.1 | 1,009 | 1,013 | 194 | 448 |
| Q86 | Lakeserve 0.2.1 | 1,073 | 1,311 | 181 | 850 |
| Q86 | Polars 2.2.0 | 1,197 | 1,262 | 747 | 447 |
| Q86 | DataFusion 56.0.0, Parquet files | 995 | 1,498 | 935 | 447 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,995 | 2,476 | 2,096 | 446 |
| Q87 | iceblood 0.4.1 | 1,396 | 1,401 | 375 | 384 |
| Q87 | iceblood 0.4.1, no data cache | 1,477 | 1,481 | 890 | 367 |
| Q87 | DuckDB 2.0.1, Parquet files | 2,373 | 3,085 | 1,617 | 394 |
| Q87 | DuckDB 2.0.1 | 2,398 | 2,404 | 1,091 | 385 |
| Q87 | Lakeserve 0.2.1 | 2,480 | 2,848 | 951 | 1,962 |
| Q87 | Polars 2.2.0 | 2,238 | 2,297 | 1,884 | 390 |
| Q87 | DataFusion 56.0.0, Parquet files | 3,771 | 4,924 | 4,017 | 408 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,069 | 8,268 | 7,691 | 407 |
| Q88 | iceblood 0.4.1 | 728 | 732 | 88 | 265 |
| Q88 | iceblood 0.4.1, no data cache | 720 | 724 | 374 | 258 |
| Q88 | DuckDB 2.0.1, Parquet files | 4,738 | 5,351 | 4,179 | 276 |
| Q88 | DuckDB 2.0.1 | 1,294 | 1,299 | 375 | 275 |
| Q88 | Lakeserve 0.2.1 | 2,789 | 3,103 | 2,090 | 1,863 |
| Q88 | Polars 2.2.0 | 5,441 | 5,499 | 4,860 | 1,767 |
| Q88 | DataFusion 56.0.0, Parquet files | 3,096 | 3,983 | 3,150 | 3,393 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,921 | 6,714 | 5,904 | 2,017 |
| Q89 | iceblood 0.4.1 | 1,009 | 1,014 | 103 | 1,638 |
| Q89 | iceblood 0.4.1, no data cache | 1,123 | 1,127 | 728 | 1,632 |
| Q89 | DuckDB 2.0.1, Parquet files | 1,465 | 2,097 | 710 | 1,553 |
| Q89 | DuckDB 2.0.1 | 1,700 | 1,705 | 490 | 1,553 |
| Q89 | Lakeserve 0.2.1 | 2,043 | 2,350 | 567 | 3,337 |
| Q89 | Polars 2.2.0 | 2,147 | 2,207 | 1,642 | 1,658 |
| Q89 | DataFusion 56.0.0, Parquet files | 2,961 | 3,923 | 2,975 | 1,658 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,214 | 8,205 | 7,185 | 1,547 |
| Q90 | iceblood 0.4.1 | 541 | 545 | 18 | 154 |
| Q90 | iceblood 0.4.1, no data cache | 526 | 529 | 221 | 151 |
| Q90 | DuckDB 2.0.1, Parquet files | 1,214 | 1,803 | 571 | 157 |
| Q90 | DuckDB 2.0.1 | 1,088 | 1,093 | 69 | 157 |
| Q90 | Lakeserve 0.2.1 | 862 | 1,199 | 152 | 491 |
| Q90 | Polars 2.2.0 | 1,226 | 1,285 | 1,081 | 194 |
| Q90 | DataFusion 56.0.0, Parquet files | 1,007 | 1,606 | 947 | 380 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,032 | 2,649 | 2,032 | 302 |
| Q91 | iceblood 0.4.1 | 717 | 723 | 19 | 121 |
| Q91 | iceblood 0.4.1, no data cache | 800 | 806 | 397 | 112 |
| Q91 | DuckDB 2.0.1, Parquet files | 1,393 | 2,497 | 564 | 110 |
| Q91 | DuckDB 2.0.1 | 1,956 | 1,964 | 109 | 110 |
| Q91 | Pivot 0.1.2 | 1,865 | 2,407 | 21 | 145 |
| Q91 | Lakeserve 0.2.1 | 1,229 | 1,803 | 129 | 268 |
| Q91 | Polars 2.2.0 | 1,342 | 1,403 | 1,068 | 149 |
| Q91 | DataFusion 56.0.0, Parquet files | 1,001 | 2,027 | 1,103 | 111 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,024 | 3,091 | 1,896 | 69 |
| Q92 | iceblood 0.4.1 | 733 | 736 | 16 | 452 |
| Q92 | iceblood 0.4.1, no data cache | 684 | 688 | 441 | 447 |
| Q92 | DuckDB 2.0.1, Parquet files | 1,114 | 1,594 | 484 | 450 |
| Q92 | DuckDB 2.0.1 | 1,065 | 1,069 | 107 | 450 |
| Q92 | Pivot 0.1.2 | 1,019 | 1,264 | 63 | 444 |
| Q92 | Lakeserve 0.2.1 | 1,421 | 1,674 | 188 | 857 |
| Q92 | Polars 2.2.0 | 2,314 | 2,373 | 2,343 | 896 |
| Q92 | DataFusion 56.0.0, Parquet files | 2,107 | 2,596 | 2,007 | 889 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,982 | 4,503 | 3,803 | 886 |
| Q93 | iceblood 0.4.1 | 1,556 | 1,560 | 124 | 2,125 |
| Q93 | iceblood 0.4.1, no data cache | 1,347 | 1,351 | 1,142 | 2,115 |
| Q93 | DuckDB 2.0.1, Parquet files | 1,675 | 2,051 | 942 | 2,129 |
| Q93 | DuckDB 2.0.1 | 2,038 | 2,042 | 754 | 2,129 |
| Q93 | Pivot 0.1.2 | 2,176 | 2,420 | 237 | 2,113 |
| Q93 | Lakeserve 0.2.1 | 2,549 | 2,797 | 515 | 4,026 |
| Q93 | Polars 2.2.0 | 2,155 | 2,213 | 1,702 | 2,124 |
| Q93 | DataFusion 56.0.0, Parquet files | 3,585 | 4,212 | 3,687 | 2,124 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,655 | 4,320 | 3,829 | 2,124 |
| Q94 | iceblood 0.4.1 | 926 | 931 | 35 | 733 |
| Q94 | iceblood 0.4.1, no data cache | 782 | 787 | 568 | 730 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,375 | 2,073 | 583 | 708 |
| Q94 | DuckDB 2.0.1 | 1,629 | 1,635 | 199 | 708 |
| Q94 | Lakeserve 0.2.1 | 1,407 | 1,849 | 223 | 1,664 |
| Q94 | Polars 2.2.0 | 2,395 | 2,457 | 1,466 | 821 |
| Q94 | DataFusion 56.0.0, Parquet files | 1,811 | 2,585 | 1,684 | 815 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,790 | 4,562 | 3,607 | 768 |
| Q95 | iceblood 0.4.1 | 1,070 | 1,083 | 62 | 708 |
| Q95 | iceblood 0.4.1, no data cache | 1,031 | 1,036 | 706 | 705 |
| Q95 | DuckDB 2.0.1, Parquet files | 2,415 | 3,096 | 1,740 | 708 |
| Q95 | DuckDB 2.0.1 | 2,429 | 2,435 | 1,029 | 708 |
| Q95 | Lakeserve 0.2.1 | 1,700 | 2,165 | 313 | 1,671 |
| Q95 | Polars 2.2.0 | 3,863 | 3,922 | 3,544 | 810 |
| Q95 | DataFusion 56.0.0, Parquet files | 4,401 | 5,118 | 4,212 | 922 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,258 | 9,118 | 8,123 | 919 |
| Q96 | iceblood 0.4.1 | 640 | 644 | 49 | 264 |
| Q96 | iceblood 0.4.1, no data cache | 655 | 659 | 329 | 257 |
| Q96 | DuckDB 2.0.1, Parquet files | 841 | 1,418 | 469 | 275 |
| Q96 | DuckDB 2.0.1 | 1,176 | 1,181 | 234 | 275 |
| Q96 | Pivot 0.1.2 | 1,104 | 1,419 | 171 | 263 |
| Q96 | Lakeserve 0.2.1 | 1,566 | 1,898 | 298 | 1,744 |
| Q96 | Polars 2.2.0 | 1,266 | 1,329 | 1,030 | 517 |
| Q96 | DataFusion 56.0.0, Parquet files | 2,118 | 2,919 | 2,024 | 442 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,170 | 5,937 | 5,010 | 269 |
| Q97 | iceblood 0.4.1 | 1,626 | 1,629 | 616 | 1,258 |
| Q97 | iceblood 0.4.1, no data cache | 1,674 | 1,677 | 1,359 | 1,235 |
| Q97 | DuckDB 2.0.1, Parquet files | 1,982 | 2,430 | 1,367 | 1,245 |
| Q97 | DuckDB 2.0.1 | 2,181 | 2,185 | 1,110 | 1,236 |
| Q97 | Lakeserve 0.2.1 | 2,262 | 2,533 | 913 | 2,108 |
| Q97 | Polars 2.2.0 | 3,118 | 3,184 | 2,850 | 1,352 |
| Q97 | DataFusion 56.0.0, Parquet files | 3,238 | 4,187 | 3,119 | 1,352 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,326 | 6,075 | 5,920 | 1,237 |
| Q98 | iceblood 0.4.1 | 1,317 | 1,321 | 85 | 1,860 |
| Q98 | iceblood 0.4.1, no data cache | 1,218 | 1,221 | 798 | 1,851 |
| Q98 | DuckDB 2.0.1, Parquet files | 1,286 | 1,752 | 657 | 1,781 |
| Q98 | DuckDB 2.0.1 | 1,743 | 1,747 | 467 | 1,781 |
| Q98 | Pivot 0.1.2 | 1,689 | 1,929 | 312 | 1,765 |
| Q98 | Lakeserve 0.2.1 | 2,846 | 3,129 | 467 | 3,056 |
| Q98 | Polars 2.2.0 | 2,206 | 2,265 | 1,774 | 1,887 |
| Q98 | DataFusion 56.0.0, Parquet files | 3,604 | 4,219 | 3,655 | 1,888 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,887 | 6,492 | 5,813 | 1,777 |
| Q99 | iceblood 0.4.1 | 584 | 588 | 88 | 146 |
| Q99 | iceblood 0.4.1, no data cache | 645 | 649 | 283 | 140 |
| Q99 | DuckDB 2.0.1, Parquet files | 849 | 1,582 | 541 | 149 |
| Q99 | DuckDB 2.0.1 | 1,321 | 1,327 | 242 | 141 |
| Q99 | Pivot 0.1.2 | 1,429 | 1,895 | 444 | 142 |
| Q99 | Lakeserve 0.2.1 | 883 | 1,292 | 336 | 476 |
| Q99 | Polars 2.2.0 | 1,046 | 1,106 | 694 | 177 |
| Q99 | DataFusion 56.0.0, Parquet files | 1,206 | 2,022 | 1,305 | 176 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,100 | 3,906 | 3,154 | 150 |
