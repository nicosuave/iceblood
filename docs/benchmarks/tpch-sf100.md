# TPC-H SF100 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30 to 2026-12-31. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 64 GB. The link gave 3.3 to 19.1 Gbit/s over 256 connections, with a median of 63 to 81 ms to the first byte.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **2,060&nbsp;ms** | **279&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **2,022&nbsp;ms** | **1,728&nbsp;ms** |
| Pivot 0.1.2 | 2,533&nbsp;ms | 352&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,754&nbsp;ms | 1,594&nbsp;ms |
| DuckDB 2.0.1 | 2,944&nbsp;ms | 1,219&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,255&nbsp;ms | 2,903&nbsp;ms |
| Lakeserve 0.2.1 | 3,581&nbsp;ms | 1,195&nbsp;ms |
| ClickHouse 26.12.12.6 | 4,860&nbsp;ms | 1,727&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 7,843&nbsp;ms | 7,907&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 13,812&nbsp;ms | 13,759&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.23x | 1.26x | 1.25x | 0.20x |
| DuckDB 2.0.1, Parquet files | 1.34x | 5.71x | 1.36x | 0.92x |
| DuckDB 2.0.1 | 1.43x | 4.37x | 1.46x | 0.71x |
| Polars 2.2.0, hand-written plans | 1.58x | 10.40x | 1.61x | 1.68x |
| Lakeserve 0.2.1 | 1.74x | 4.28x | 1.77x | 0.69x |
| ClickHouse 26.12.12.6 | 2.36x | 6.19x | 2.40x | 1.00x |
| DataFusion 56.0.0, Parquet files | 3.81x | 28.32x | 3.88x | 4.58x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6.71x | 49.29x | 6.83x | 7.96x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpch-sf100.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 19 of the 22 queries.** Faster than it: Pivot on Q3 (2,594 ms vs. 2,698 ms), Q6 (1,617 ms vs. 1,630 ms); DuckDB on the Parquet files on Q1 (2,289 ms vs. 2,345 ms). Without its data cache, iceblood is slower than Pivot on 1 of 22, DuckDB on the Parquet files on 1 of 22.
- **Warm, iceblood has the lowest mean time**; Pivot's is 1.26x as long. Pivot is faster on 8 of the 22 queries: Q2 (53 ms vs. 55 ms), Q3 (432 ms vs. 500 ms), Q5 (503 ms vs. 635 ms), Q7 (344 ms vs. 813 ms), Q8 (309 ms vs. 1,057 ms), Q9 (1,196 ms vs. 1,405 ms), Q10 (445 ms vs. 471 ms), Q20 (232 ms vs. 381 ms). iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: it is 1.68x and 4.58x faster than these two. The others keep data between runs, and are then faster than iceblood: Pivot on 22 of 22, Lakeserve on 22 of 22, DuckDB on Iceberg on 19 of 22, DuckDB on the Parquet files on 16 of 22, ClickHouse on 12 of 22.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.2** | **2,064&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **2,026&nbsp;ms** |
| Pivot 0.1.2 | 2,828&nbsp;ms |
| DuckDB 2.0.1 | 2,949&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,269&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 3,294&nbsp;ms |
| Lakeserve 0.2.1 | 3,889&nbsp;ms |
| ClickHouse 26.12.12.6 | 5,807&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 8,805&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 14,849&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 1.8x slower here by the geometric mean.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.2 and blood_sql read local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.2 | 50.1&nbsp;s | 50.3&nbsp;s | 49.7&nbsp;s | 9.4&nbsp;s | 91.3 GB |
| iceblood 0.4.2, no data cache | 51.0&nbsp;s | 52.6&nbsp;s | 48.1&nbsp;s | 43.9&nbsp;s | 92.4 GB |
| Pivot 0.1.2 | 64.8&nbsp;s | 61.3&nbsp;s | 57.6&nbsp;s | 10.7&nbsp;s | 91.2 GB |
| DuckDB 2.0.1, Parquet files | 69.9&nbsp;s | 66.3&nbsp;s | 65.8&nbsp;s | 40.7&nbsp;s | 91.7 GB |
| DuckDB 2.0.1 | 78.0&nbsp;s | 69.9&nbsp;s | 70.9&nbsp;s | 33.6&nbsp;s | 91.7 GB |
| Polars 2.2.0, hand-written plans | 83.6&nbsp;s | 80.0&nbsp;s | 74.4&nbsp;s | 72.6&nbsp;s | 99.2 GB |
| Lakeserve 0.2.1 | 92.6&nbsp;s | 87.5&nbsp;s | 85.8&nbsp;s | 31.6&nbsp;s | 143.6 GB |
| ClickHouse 26.12.12.6 | 131.5&nbsp;s | 120.2&nbsp;s | 103.0&nbsp;s | 43.1&nbsp;s | 136.7 GB |
| DataFusion 56.0.0, Parquet files | 220.0&nbsp;s | 210.2&nbsp;s | 174.7&nbsp;s | 205.8&nbsp;s | 113.8 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 395.3&nbsp;s | 371.1&nbsp;s | 317.1&nbsp;s | 369.2&nbsp;s | 109.0 GB |

- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.2 | 2,345 | 2,352 | 672 | 4,310 |
| Q1 | iceblood 0.4.2, no data cache | 2,026 | 2,028 | 2,001 | 4,296 |
| Q1 | Pivot 0.1.2 | 2,543 | 2,622 | 1,431 | 4,283 |
| Q1 | DuckDB 2.0.1, Parquet files | 2,289 | 2,483 | 1,674 | 4,308 |
| Q1 | DuckDB 2.0.1 | 2,356 | 2,358 | 1,599 | 4,308 |
| Q1 | Polars 2.2.0, hand-written plans | 4,690 | 4,702 | 4,743 | 4,302 |
| Q1 | Lakeserve 0.2.1 | 3,283 | 3,406 | 1,936 | 5,517 |
| Q1 | ClickHouse 26.12.12.6 | 3,178 | 3,460 | 2,239 | 5,225 |
| Q1 | DataFusion 56.0.0, Parquet files | 8,762 | 9,277 | 8,864 | 4,304 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,808 | 12,364 | 11,854 | 4,304 |
| Q2 | iceblood 0.4.2 | 1,031 | 1,035 | 55 | 434 |
| Q2 | iceblood 0.4.2, no data cache | 1,095 | 1,099 | 777 | 431 |
| Q2 | Pivot 0.1.2 | 1,594 | 1,941 | 53 | 427 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,783 | 2,442 | 986 | 433 |
| Q2 | DuckDB 2.0.1 | 1,960 | 1,966 | 320 | 433 |
| Q2 | Polars 2.2.0, hand-written plans | 1,408 | 1,420 | 1,170 | 447 |
| Q2 | Lakeserve 0.2.1 | 2,065 | 2,455 | 415 | 846 |
| Q2 | ClickHouse 26.12.12.6 | 3,655 | 5,027 | 1,229 | 743 |
| Q2 | DataFusion 56.0.0, Parquet files | 2,955 | 3,758 | 2,944 | 759 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,672 | 5,713 | 4,926 | 745 |
| Q3 | iceblood 0.4.2 | 2,698 | 2,701 | 500 | 4,554 |
| Q3 | iceblood 0.4.2, no data cache | 2,199 | 2,202 | 2,188 | 4,547 |
| Q3 | Pivot 0.1.2 | 2,594 | 2,825 | 432 | 4,536 |
| Q3 | DuckDB 2.0.1, Parquet files | 2,831 | 3,278 | 1,744 | 4,569 |
| Q3 | DuckDB 2.0.1 | 3,051 | 3,055 | 1,533 | 4,568 |
| Q3 | Polars 2.2.0, hand-written plans | 4,498 | 4,511 | 3,832 | 4,967 |
| Q3 | Lakeserve 0.2.1 | 3,683 | 3,945 | 1,678 | 8,426 |
| Q3 | ClickHouse 26.12.12.6 | 5,378 | 6,181 | 1,821 | 7,761 |
| Q3 | DataFusion 56.0.0, Parquet files | 8,544 | 9,450 | 8,276 | 4,967 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,475 | 18,341 | 17,102 | 4,558 |
| Q4 | iceblood 0.4.2 | 1,604 | 1,606 | 316 | 2,531 |
| Q4 | iceblood 0.4.2, no data cache | 1,553 | 1,556 | 1,248 | 2,525 |
| Q4 | Pivot 0.1.2 | 2,004 | 2,182 | 375 | 2,518 |
| Q4 | DuckDB 2.0.1, Parquet files | 1,858 | 2,219 | 1,133 | 2,548 |
| Q4 | DuckDB 2.0.1 | 2,011 | 2,014 | 925 | 2,548 |
| Q4 | Polars 2.2.0, hand-written plans | 2,468 | 2,480 | 2,262 | 2,541 |
| Q4 | Lakeserve 0.2.1 | 2,963 | 3,139 | 891 | 5,424 |
| Q4 | ClickHouse 26.12.12.6 | 5,791 | 6,567 | 1,073 | 4,404 |
| Q4 | DataFusion 56.0.0, Parquet files | 5,552 | 6,332 | 6,760 | 2,541 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,138 | 11,894 | 10,981 | 2,541 |
| Q5 | iceblood 0.4.2 | 2,883 | 2,887 | 635 | 5,687 |
| Q5 | iceblood 0.4.2, no data cache | 3,147 | 3,152 | 2,482 | 5,674 |
| Q5 | Pivot 0.1.2 | 3,828 | 4,431 | 503 | 5,668 |
| Q5 | DuckDB 2.0.1, Parquet files | 3,731 | 4,748 | 2,205 | 5,700 |
| Q5 | DuckDB 2.0.1 | 4,227 | 4,234 | 1,788 | 5,700 |
| Q5 | Polars 2.2.0, hand-written plans | 4,426 | 4,438 | 4,293 | 6,254 |
| Q5 | Lakeserve 0.2.1 | 4,879 | 5,386 | 2,122 | 9,464 |
| Q5 | ClickHouse 26.12.12.6 | 7,018 | 8,751 | 2,106 | 10,382 |
| Q5 | DataFusion 56.0.0, Parquet files | 10,747 | 12,217 | 11,617 | 6,256 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,178 | 19,608 | 17,488 | 6,256 |
| Q6 | iceblood 0.4.2 | 1,630 | 1,633 | 79 | 3,906 |
| Q6 | iceblood 0.4.2, no data cache | 1,858 | 1,860 | 1,446 | 3,889 |
| Q6 | Pivot 0.1.2 | 1,617 | 1,723 | 147 | 3,876 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,653 | 1,866 | 756 | 3,901 |
| Q6 | DuckDB 2.0.1 | 2,048 | 2,050 | 659 | 3,902 |
| Q6 | Polars 2.2.0, hand-written plans | 2,845 | 2,857 | 2,474 | 4,303 |
| Q6 | Lakeserve 0.2.1 | 2,262 | 2,394 | 802 | 5,518 |
| Q6 | ClickHouse 26.12.12.6 | 2,310 | 2,740 | 793 | 5,225 |
| Q6 | DataFusion 56.0.0, Parquet files | 6,566 | 7,191 | 6,439 | 4,304 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 16,476 | 17,040 | 16,392 | 3,895 |
| Q7 | iceblood 0.4.2 | 3,284 | 3,288 | 813 | 6,397 |
| Q7 | iceblood 0.4.2, no data cache | 2,992 | 2,996 | 2,523 | 6,381 |
| Q7 | Pivot 0.1.2 | 3,421 | 3,812 | 344 | 6,374 |
| Q7 | DuckDB 2.0.1, Parquet files | 4,022 | 4,964 | 2,132 | 6,408 |
| Q7 | DuckDB 2.0.1 | 4,587 | 4,593 | 1,675 | 6,408 |
| Q7 | Polars 2.2.0, hand-written plans | 4,577 | 4,589 | 4,162 | 6,963 |
| Q7 | Lakeserve 0.2.1 | 5,603 | 6,081 | 2,151 | 10,107 |
| Q7 | ClickHouse 26.12.12.6 | 6,768 | 8,427 | 2,258 | 10,780 |
| Q7 | DataFusion 56.0.0, Parquet files | 11,184 | 12,551 | 11,454 | 7,371 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 23,294 | 24,472 | 22,757 | 6,397 |
| Q8 | iceblood 0.4.2 | 3,666 | 3,671 | 1,057 | 8,490 |
| Q8 | iceblood 0.4.2, no data cache | 4,052 | 4,057 | 4,282 | 9,420 |
| Q8 | Pivot 0.1.2 | 4,734 | 5,288 | 309 | 8,026 |
| Q8 | DuckDB 2.0.1, Parquet files | 4,278 | 5,496 | 2,631 | 8,059 |
| Q8 | DuckDB 2.0.1 | 4,884 | 4,892 | 2,093 | 8,058 |
| Q8 | Polars 2.2.0, hand-written plans | 5,703 | 5,715 | 5,269 | 8,057 |
| Q8 | Lakeserve 0.2.1 | 6,450 | 7,055 | 2,361 | 10,616 |
| Q8 | ClickHouse 26.12.12.6 | 7,959 | 9,912 | 2,462 | 10,467 |
| Q8 | DataFusion 56.0.0, Parquet files | 11,067 | 12,584 | 11,232 | 8,619 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 22,062 | 23,822 | 21,803 | 8,054 |
| Q9 | iceblood 0.4.2 | 4,311 | 4,316 | 1,405 | 8,548 |
| Q9 | iceblood 0.4.2, no data cache | 4,265 | 4,270 | 4,396 | 8,812 |
| Q9 | Pivot 0.1.2 | 5,859 | 6,421 | 1,196 | 8,427 |
| Q9 | DuckDB 2.0.1, Parquet files | 5,274 | 6,115 | 3,892 | 8,458 |
| Q9 | DuckDB 2.0.1 | 5,648 | 5,655 | 3,447 | 8,457 |
| Q9 | Polars 2.2.0, hand-written plans | 6,062 | 6,074 | 6,522 | 8,544 |
| Q9 | Lakeserve 0.2.1 | 7,072 | 7,530 | 3,374 | 10,745 |
| Q9 | ClickHouse 26.12.12.6 | 8,854 | 10,643 | 3,712 | 10,150 |
| Q9 | DataFusion 56.0.0, Parquet files | 14,339 | 15,710 | 13,834 | 8,549 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 28,806 | 30,497 | 30,051 | 8,455 |
| Q10 | iceblood 0.4.2 | 2,764 | 2,768 | 471 | 3,908 |
| Q10 | iceblood 0.4.2, no data cache | 2,871 | 2,875 | 2,241 | 3,854 |
| Q10 | Pivot 0.1.2 | 3,590 | 4,030 | 445 | 4,502 |
| Q10 | DuckDB 2.0.1, Parquet files | 4,026 | 4,572 | 2,174 | 4,533 |
| Q10 | DuckDB 2.0.1 | 4,504 | 4,509 | 1,868 | 4,533 |
| Q10 | Polars 2.2.0, hand-written plans | 4,357 | 4,369 | 4,004 | 4,775 |
| Q10 | Lakeserve 0.2.1 | 5,206 | 5,529 | 2,093 | 8,030 |
| Q10 | ClickHouse 26.12.12.6 | 8,588 | 9,931 | 2,390 | 7,104 |
| Q10 | DataFusion 56.0.0, Parquet files | 13,555 | 14,711 | 12,980 | 4,781 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 21,140 | 22,329 | 21,912 | 4,540 |
| Q11 | iceblood 0.4.2 | 886 | 889 | 45 | 466 |
| Q11 | iceblood 0.4.2, no data cache | 832 | 835 | 484 | 464 |
| Q11 | Pivot 0.1.2 | 1,358 | 1,777 | 122 | 461 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,357 | 1,840 | 729 | 465 |
| Q11 | DuckDB 2.0.1 | 1,347 | 1,351 | 223 | 465 |
| Q11 | Polars 2.2.0, hand-written plans | 1,548 | 1,560 | 988 | 463 |
| Q11 | Lakeserve 0.2.1 | 1,295 | 1,611 | 283 | 633 |
| Q11 | ClickHouse 26.12.12.6 | 2,216 | 3,220 | 724 | 580 |
| Q11 | DataFusion 56.0.0, Parquet files | 2,611 | 3,193 | 3,019 | 900 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,633 | 5,275 | 4,505 | 958 |
| Q12 | iceblood 0.4.2 | 1,890 | 1,892 | 213 | 3,620 |
| Q12 | iceblood 0.4.2, no data cache | 1,792 | 1,795 | 1,456 | 3,596 |
| Q12 | Pivot 0.1.2 | 2,151 | 2,314 | 285 | 3,456 |
| Q12 | DuckDB 2.0.1, Parquet files | 2,051 | 2,360 | 1,036 | 3,487 |
| Q12 | DuckDB 2.0.1 | 2,317 | 2,320 | 882 | 3,487 |
| Q12 | Polars 2.2.0, hand-written plans | 3,089 | 3,101 | 2,662 | 3,635 |
| Q12 | Lakeserve 0.2.1 | 2,874 | 3,080 | 794 | 6,126 |
| Q12 | ClickHouse 26.12.12.6 | 5,338 | 5,917 | 1,903 | 5,356 |
| Q12 | DataFusion 56.0.0, Parquet files | 9,991 | 10,831 | 10,794 | 3,635 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 22,624 | 23,445 | 21,977 | 3,477 |
| Q13 | iceblood 0.4.2 | 2,240 | 2,243 | 535 | 2,668 |
| Q13 | iceblood 0.4.2, no data cache | 1,986 | 1,988 | 1,984 | 2,672 |
| Q13 | Pivot 0.1.2 | 2,680 | 2,818 | 1,101 | 2,787 |
| Q13 | DuckDB 2.0.1, Parquet files | 3,699 | 4,063 | 2,940 | 2,796 |
| Q13 | DuckDB 2.0.1 | 3,939 | 3,942 | 2,826 | 2,796 |
| Q13 | Polars 2.2.0, hand-written plans | 2,972 | 2,985 | 3,125 | 2,664 |
| Q13 | Lakeserve 0.2.1 | 3,118 | 3,341 | 1,884 | 3,195 |
| Q13 | ClickHouse 26.12.12.6 | 4,551 | 5,142 | 1,969 | 3,009 |
| Q13 | DataFusion 56.0.0, Parquet files | 4,749 | 5,148 | 4,531 | 2,794 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,058 | 8,477 | 8,063 | 2,794 |
| Q14 | iceblood 0.4.2 | 2,348 | 2,350 | 147 | 6,146 |
| Q14 | iceblood 0.4.2, no data cache | 2,310 | 2,313 | 2,343 | 6,129 |
| Q14 | Pivot 0.1.2 | 2,627 | 2,798 | 224 | 5,771 |
| Q14 | DuckDB 2.0.1, Parquet files | 2,406 | 2,831 | 1,313 | 5,795 |
| Q14 | DuckDB 2.0.1 | 3,406 | 3,409 | 1,183 | 5,794 |
| Q14 | Polars 2.2.0, hand-written plans | 3,445 | 3,457 | 2,902 | 6,195 |
| Q14 | Lakeserve 0.2.1 | 3,758 | 3,957 | 1,369 | 8,704 |
| Q14 | ClickHouse 26.12.12.6 | 3,592 | 4,101 | 1,199 | 7,791 |
| Q14 | DataFusion 56.0.0, Parquet files | 7,486 | 8,245 | 7,388 | 6,198 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,150 | 12,032 | 10,489 | 5,788 |
| Q15 | iceblood 0.4.2 | 2,001 | 2,004 | 135 | 5,542 |
| Q15 | iceblood 0.4.2, no data cache | 2,011 | 2,014 | 1,885 | 5,501 |
| Q15 | Pivot 0.1.2 | 2,155 | 2,321 | 159 | 5,506 |
| Q15 | DuckDB 2.0.1, Parquet files | 2,804 | 3,152 | 1,326 | 5,530 |
| Q15 | DuckDB 2.0.1 | 2,134 | 2,137 | 1,126 | 5,531 |
| Q15 | Polars 2.2.0, hand-written plans | 3,192 | 3,205 | 2,799 | 6,091 |
| Q15 | Lakeserve 0.2.1 | 4,871 | 5,051 | 669 | 7,710 |
| Q15 | ClickHouse 26.12.12.6 | 4,215 | 4,755 | 2,190 | 7,347 |
| Q15 | DataFusion 56.0.0, Parquet files | 14,686 | 15,252 | 14,140 | 12,932 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 22,250 | 22,997 | 22,622 | 11,548 |
| Q16 | iceblood 0.4.2 | 850 | 854 | 100 | 203 |
| Q16 | iceblood 0.4.2, no data cache | 734 | 738 | 476 | 189 |
| Q16 | Pivot 0.1.2 | 1,305 | 1,681 | 232 | 197 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,211 | 1,804 | 640 | 202 |
| Q16 | DuckDB 2.0.1 | 1,566 | 1,571 | 447 | 202 |
| Q16 | Polars 2.2.0, hand-written plans | 1,244 | 1,256 | 974 | 202 |
| Q16 | Lakeserve 0.2.1 | 1,656 | 1,980 | 441 | 458 |
| Q16 | ClickHouse 26.12.12.6 | 2,342 | 3,444 | 690 | 364 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,576 | 2,226 | 1,637 | 204 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,692 | 3,412 | 2,722 | 203 |
| Q17 | iceblood 0.4.2 | 2,101 | 2,103 | 151 | 5,055 |
| Q17 | iceblood 0.4.2, no data cache | 2,013 | 2,015 | 2,757 | 5,046 |
| Q17 | Pivot 0.1.2 | 2,395 | 2,593 | 274 | 5,033 |
| Q17 | DuckDB 2.0.1, Parquet files | 3,673 | 4,193 | 1,945 | 5,060 |
| Q17 | DuckDB 2.0.1 | 3,021 | 3,024 | 1,629 | 5,060 |
| Q17 | Polars 2.2.0, hand-written plans | 2,863 | 2,875 | 2,798 | 5,053 |
| Q17 | Lakeserve 0.2.1 | 3,422 | 3,601 | 1,229 | 7,901 |
| Q17 | ClickHouse 26.12.12.6 | 5,056 | 5,582 | 1,823 | 8,181 |
| Q17 | DataFusion 56.0.0, Parquet files | 12,441 | 13,103 | 12,178 | 7,847 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 19,767 | 20,403 | 19,785 | 7,846 |
| Q18 | iceblood 0.4.2 | 2,034 | 2,037 | 478 | 1,628 |
| Q18 | iceblood 0.4.2, no data cache | 1,985 | 1,989 | 1,625 | 1,608 |
| Q18 | Pivot 0.1.2 | 2,607 | 2,878 | 897 | 2,227 |
| Q18 | DuckDB 2.0.1, Parquet files | 4,146 | 4,634 | 2,875 | 2,257 |
| Q18 | DuckDB 2.0.1 | 3,710 | 3,714 | 2,161 | 2,257 |
| Q18 | Polars 2.2.0, hand-written plans | 4,178 | 4,191 | 3,677 | 2,275 |
| Q18 | Lakeserve 0.2.1 | 4,407 | 4,697 | 1,532 | 5,169 |
| Q18 | ClickHouse 26.12.12.6 | 6,446 | 7,353 | 2,642 | 4,086 |
| Q18 | DataFusion 56.0.0, Parquet files | 14,174 | 15,634 | 13,944 | 2,944 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,914 | 18,818 | 18,253 | 2,918 |
| Q19 | iceblood 0.4.2 | 2,114 | 2,116 | 166 | 5,729 |
| Q19 | iceblood 0.4.2, no data cache | 2,224 | 2,226 | 1,627 | 5,688 |
| Q19 | Pivot 0.1.2 | 2,635 | 2,809 | 256 | 5,713 |
| Q19 | DuckDB 2.0.1, Parquet files | 2,596 | 2,956 | 1,456 | 5,739 |
| Q19 | DuckDB 2.0.1 | 3,090 | 3,093 | 1,271 | 5,740 |
| Q19 | Polars 2.2.0, hand-written plans | 3,392 | 3,404 | 2,831 | 5,747 |
| Q19 | Lakeserve 0.2.1 | 4,475 | 4,724 | 1,401 | 9,523 |
| Q19 | ClickHouse 26.12.12.6 | 4,999 | 5,664 | 1,833 | 9,516 |
| Q19 | DataFusion 56.0.0, Parquet files | 13,630 | 14,353 | 13,094 | 5,751 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 26,716 | 27,565 | 26,062 | 5,731 |
| Q20 | iceblood 0.4.2 | 2,977 | 2,981 | 381 | 6,428 |
| Q20 | iceblood 0.4.2, no data cache | 2,999 | 3,003 | 2,553 | 6,407 |
| Q20 | Pivot 0.1.2 | 3,877 | 4,329 | 232 | 6,319 |
| Q20 | DuckDB 2.0.1, Parquet files | 3,486 | 4,316 | 1,690 | 6,348 |
| Q20 | DuckDB 2.0.1 | 3,511 | 3,517 | 1,366 | 6,348 |
| Q20 | Polars 2.2.0, hand-written plans | 4,273 | 4,285 | 3,592 | 6,433 |
| Q20 | Lakeserve 0.2.1 | 4,984 | 5,448 | 1,517 | 9,172 |
| Q20 | ClickHouse 26.12.12.6 | 7,292 | 8,827 | 2,377 | 8,117 |
| Q20 | DataFusion 56.0.0, Parquet files | 8,634 | 9,710 | 8,585 | 6,435 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 20,243 | 21,479 | 20,528 | 6,340 |
| Q21 | iceblood 0.4.2 | 2,675 | 2,678 | 985 | 4,336 |
| Q21 | iceblood 0.4.2, no data cache | 2,839 | 2,842 | 2,334 | 4,483 |
| Q21 | Pivot 0.1.2 | 3,475 | 3,832 | 1,395 | 4,326 |
| Q21 | DuckDB 2.0.1, Parquet files | 5,766 | 6,698 | 4,713 | 4,358 |
| Q21 | DuckDB 2.0.1 | 5,671 | 5,676 | 4,140 | 4,359 |
| Q21 | Polars 2.2.0, hand-written plans | 5,663 | 5,676 | 6,311 | 8,529 |
| Q21 | Lakeserve 0.2.1 | 6,570 | 6,879 | 2,170 | 9,199 |
| Q21 | ClickHouse 26.12.12.6 | 9,138 | 10,388 | 4,938 | 9,002 |
| Q21 | DataFusion 56.0.0, Parquet files | 19,970 | 20,960 | 19,667 | 10,767 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 35,521 | 36,436 | 35,836 | 10,767 |
| Q22 | iceblood 0.4.2 | 1,056 | 1,059 | 85 | 743 |
| Q22 | iceblood 0.4.2, no data cache | 1,064 | 1,067 | 808 | 740 |
| Q22 | Pivot 0.1.2 | 1,338 | 1,555 | 321 | 728 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,473 | 1,742 | 688 | 736 |
| Q22 | DuckDB 2.0.1 | 1,539 | 1,542 | 486 | 736 |
| Q22 | Polars 2.2.0, hand-written plans | 1,555 | 1,568 | 1,208 | 734 |
| Q22 | Lakeserve 0.2.1 | 1,831 | 2,023 | 465 | 1,155 |
| Q22 | ClickHouse 26.12.12.6 | 2,570 | 3,064 | 734 | 1,131 |
| Q22 | DataFusion 56.0.0, Parquet files | 2,573 | 3,050 | 2,384 | 905 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,155 | 3,577 | 3,054 | 905 |
