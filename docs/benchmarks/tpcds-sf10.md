# TPC-DS SF10 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-29. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 3.6 to 20 Gbit/s over 256 connections, with a median of 66 to 77 ms to the first byte.

## Results

Geometric mean time per query (lower is better), over the 57 queries that every engine runs. Pivot 0.1.2 fails 41 of the 99 queries and ClickHouse 6 ([list](methodology.md#iceberg-on-r2)):

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **575&nbsp;ms** | **82&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **558&nbsp;ms** | **363&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,045&nbsp;ms | 501&nbsp;ms |
| Lakeserve 0.2.1 | 1,055&nbsp;ms | 107&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,077&nbsp;ms | 1,047&nbsp;ms |
| Pivot 0.1.2 | 1,371&nbsp;ms | 50&nbsp;ms |
| Polars 2.2.0 | 1,725&nbsp;ms | 964&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,044&nbsp;ms | 2,007&nbsp;ms |
| DuckDB 2.0.1 | 2,464&nbsp;ms | 1,160&nbsp;ms |
| ClickHouse 26.12.11.7 | 2,528&nbsp;ms | 622&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.82x | 6.11x | 1.87x | 1.38x |
| Lakeserve 0.2.1 | 1.83x | 1.31x | 1.89x | 0.30x |
| DataFusion 56.0.0, Parquet files | 1.87x | 12.77x | 1.93x | 2.89x |
| Pivot 0.1.2 | 2.38x | 0.62x | 2.46x | 0.14x |
| Polars 2.2.0 | 3.00x | 11.76x | 3.09x | 2.66x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.55x | 24.47x | 3.66x | 5.54x |
| DuckDB 2.0.1 | 4.28x | 14.14x | 4.41x | 3.20x |
| ClickHouse 26.12.11.7 | 4.39x | 7.59x | 4.53x | 1.72x |

Without Pivot, over the 93 queries that all others run:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **572&nbsp;ms** | **83&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **556&nbsp;ms** | **351&nbsp;ms** |
| DataFusion 56.0.0, Parquet files | 987&nbsp;ms | 963&nbsp;ms |
| Lakeserve 0.2.1 | 1,022&nbsp;ms | 114&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,089&nbsp;ms | 540&nbsp;ms |
| Polars 2.2.0 | 1,795&nbsp;ms | 1,025&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 1,844&nbsp;ms | 1,823&nbsp;ms |
| DuckDB 2.0.1 | 2,473&nbsp;ms | 1,205&nbsp;ms |
| ClickHouse 26.12.11.7 | 2,534&nbsp;ms | 660&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DataFusion 56.0.0, Parquet files | 1.73x | 11.64x | 1.77x | 2.75x |
| Lakeserve 0.2.1 | 1.79x | 1.38x | 1.84x | 0.33x |
| DuckDB 2.0.1, Parquet files | 1.90x | 6.53x | 1.96x | 1.54x |
| Polars 2.2.0 | 3.14x | 12.39x | 3.23x | 2.92x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.23x | 22.04x | 3.31x | 5.20x |
| DuckDB 2.0.1 | 4.33x | 14.57x | 4.45x | 3.44x |
| ClickHouse 26.12.11.7 | 4.43x | 7.98x | 4.56x | 1.88x |

- **Cold** is the first query of a new process, without opening the tables (`CREATE VIEW`, `CREATE TABLE` or attaching a catalog), which already reads metadata. The table below and [the per-query results](tpcds-sf10.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 92 of the 99 queries**, and DataFusion on Q3 (629 ms vs. 630 ms), Q5 (669 ms vs. 792 ms), Q12 (406 ms vs. 511 ms), Q33 (682 ms vs. 764 ms), Q36 (860 ms vs. 870 ms), Q76 (551 ms vs. 581 ms), Q86 (298 ms vs. 436 ms).
- **Warm, Pivot is the fastest where it runs**: 1.6x faster than iceblood by the geometric mean, and faster on 46 of the 57 queries. iceblood asks the store in every query whether the table has changed, which takes at least one round trip: no warm median is below 66 ms. Pivot refreshes its tables in the background, every 30 seconds by default, and answers from what it has. Lakeserve is faster than iceblood on 29 of 93 queries, and 1.38x slower by the geometric mean.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: over the 93 queries, it is 2.92x and 2.75x faster than these two. The others keep data between runs. Lakeserve is then faster than iceblood on 90 of 93, DuckDB on the Parquet files on 14, ClickHouse on 11, and Pivot on 55 of 57.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables, over the same 57 queries:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.1** | **939&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **923&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,764&nbsp;ms |
| Pivot 0.1.2 | 1,768&nbsp;ms |
| Lakeserve 0.2.1 | 1,829&nbsp;ms |
| Polars 2.2.0 | 1,903&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,965&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,882&nbsp;ms |
| DuckDB 2.0.1 | 3,774&nbsp;ms |
| ClickHouse 26.12.11.7 | 4,198&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables, Pivot through a local REST catalog because it needs one. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It is faster in total and slower on average.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.6.0 has no S3 client and no package for Linux on ARM64, blood_sql reads local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs, over the 57 queries that every engine runs:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.1 | 34.5&nbsp;s | 34.4&nbsp;s | 33.2&nbsp;s | 4.7&nbsp;s | 9.5 GB |
| iceblood 0.4.1, no data cache | 34.2&nbsp;s | 34.4&nbsp;s | 31.6&nbsp;s | 22.1&nbsp;s | 9.2 GB |
| DuckDB 2.0.1, Parquet files | 68.9&nbsp;s | 64.0&nbsp;s | 61.5&nbsp;s | 31.6&nbsp;s | 9.4 GB |
| Lakeserve 0.2.1 | 66.7&nbsp;s | 64.2&nbsp;s | 61.3&nbsp;s | 7.6&nbsp;s | 20.3 GB |
| DataFusion 56.0.0, Parquet files | 230.5&nbsp;s | 225.9&nbsp;s | 226.5&nbsp;s | 226.0&nbsp;s | 13.8 GB |
| Pivot 0.1.2 | 90.8&nbsp;s | 85.3&nbsp;s | 79.5&nbsp;s | 4.9&nbsp;s | 9.6 GB |
| Polars 2.2.0 | 106.8&nbsp;s | 102.4&nbsp;s | 96.8&nbsp;s | 60.4&nbsp;s | 10.5 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 144.8&nbsp;s | 136.7&nbsp;s | 129.6&nbsp;s | 133.7&nbsp;s | 12.0 GB |
| DuckDB 2.0.1 | 154.2&nbsp;s | 151.8&nbsp;s | 139.8&nbsp;s | 70.5&nbsp;s | 9.5 GB |
| ClickHouse 26.12.11.7 | 169.9&nbsp;s | 159.2&nbsp;s | 151.6&nbsp;s | 46.9&nbsp;s | 19.4 GB |

- **Totals** of DataFusion are dominated by Q72, which takes it 160 seconds with its default settings and 5 seconds with filter pushdown.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.1 | 369 | 701 | 75 | 25 |
| Q1 | iceblood 0.4.1, no data cache | 332 | 631 | 236 | 24 |
| Q1 | DuckDB 2.0.1, Parquet files | 582 | 1,146 | 350 | 24 |
| Q1 | Lakeserve 0.2.1 | 812 | 1,482 | 133 | 51 |
| Q1 | DataFusion 56.0.0, Parquet files | 647 | 1,300 | 605 | 47 |
| Q1 | Pivot 0.1.2 | 929 | 1,226 | 41 | 24 |
| Q1 | Polars 2.2.0 | 1,743 | 1,915 | 1,162 | 25 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,590 | 2,282 | 1,579 | 47 |
| Q1 | DuckDB 2.0.1 | 1,806 | 2,920 | 869 | 24 |
| Q1 | ClickHouse 26.12.11.7 | 1,812 | 3,202 | 516 | 46 |
| Q2 | iceblood 0.4.1 | 466 | 677 | 83 | 72 |
| Q2 | iceblood 0.4.1, no data cache | 424 | 689 | 330 | 63 |
| Q2 | DuckDB 2.0.1, Parquet files | 795 | 1,264 | 408 | 71 |
| Q2 | Lakeserve 0.2.1 | 752 | 1,226 | 86 | 192 |
| Q2 | DataFusion 56.0.0, Parquet files | 891 | 1,408 | 970 | 139 |
| Q2 | Pivot 0.1.2 | 938 | 1,233 | 164 | 69 |
| Q2 | Polars 2.2.0 | 1,633 | 1,808 | 1,220 | 71 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,471 | 1,949 | 1,603 | 91 |
| Q2 | DuckDB 2.0.1 | 1,582 | 2,441 | 800 | 71 |
| Q2 | ClickHouse 26.12.11.7 | 1,621 | 2,666 | 637 | 142 |
| Q3 | iceblood 0.4.1 | 630 | 854 | 72 | 172 |
| Q3 | iceblood 0.4.1, no data cache | 601 | 821 | 304 | 168 |
| Q3 | DuckDB 2.0.1, Parquet files | 678 | 1,138 | 248 | 167 |
| Q3 | Lakeserve 0.2.1 | 966 | 1,444 | 52 | 320 |
| Q3 | DataFusion 56.0.0, Parquet files | 629 | 1,183 | 648 | 178 |
| Q3 | Pivot 0.1.2 | 1,059 | 1,329 | 15 | 165 |
| Q3 | Polars 2.2.0 | 1,611 | 1,790 | 743 | 178 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,405 | 1,893 | 1,415 | 166 |
| Q3 | DuckDB 2.0.1 | 1,606 | 2,449 | 700 | 167 |
| Q3 | ClickHouse 26.12.11.7 | 1,375 | 2,416 | 244 | 259 |
| Q4 | iceblood 0.4.1 | 773 | 1,125 | 163 | 577 |
| Q4 | iceblood 0.4.1, no data cache | 864 | 1,230 | 696 | 548 |
| Q4 | DuckDB 2.0.1, Parquet files | 1,458 | 2,173 | 927 | 621 |
| Q4 | Lakeserve 0.2.1 | 2,141 | 2,876 | 558 | 973 |
| Q4 | DataFusion 56.0.0, Parquet files | 5,004 | 6,050 | 4,769 | 1,286 |
| Q4 | Pivot 0.1.2 | 1,874 | 2,304 | 491 | 617 |
| Q4 | Polars 2.2.0 | 3,282 | 3,456 | 2,577 | 647 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,548 | 8,430 | 7,321 | 1,117 |
| Q4 | DuckDB 2.0.1 | 2,946 | 4,261 | 1,828 | 621 |
| Q4 | ClickHouse 26.12.11.7 | 7,499 | 9,135 | 4,412 | 903 |
| Q5 | iceblood 0.4.1 | 793 | 1,473 | 83 | 417 |
| Q5 | iceblood 0.4.1, no data cache | 756 | 1,493 | 661 | 399 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,693 | 3,239 | 932 | 417 |
| Q5 | Lakeserve 0.2.1 | 905 | 2,361 | 128 | 856 |
| Q5 | DataFusion 56.0.0, Parquet files | 669 | 2,129 | 728 | 422 |
| Q5 | Polars 2.2.0 | 2,296 | 2,476 | 1,405 | 424 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,212 | 2,649 | 1,187 | 311 |
| Q5 | DuckDB 2.0.1 | 4,248 | 7,060 | 2,341 | 417 |
| Q5 | ClickHouse 26.12.11.7 | 2,798 | 6,263 | 1,063 | 726 |
| Q6 | iceblood 0.4.1 | 793 | 1,117 | 83 | 104 |
| Q6 | iceblood 0.4.1, no data cache | 576 | 958 | 365 | 101 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,219 | 1,934 | 553 | 101 |
| Q6 | Lakeserve 0.2.1 | 916 | 1,673 | 77 | 188 |
| Q6 | DataFusion 56.0.0, Parquet files | 978 | 1,853 | 969 | 114 |
| Q6 | Pivot 0.1.2 | 1,667 | 2,105 | 38 | 100 |
| Q6 | Polars 2.2.0 | 1,804 | 1,979 | 542 | 114 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,768 | 2,504 | 1,732 | 102 |
| Q6 | DuckDB 2.0.1 | 2,533 | 3,870 | 1,222 | 102 |
| Q6 | ClickHouse 26.12.11.7 | 2,402 | 4,171 | 546 | 170 |
| Q7 | iceblood 0.4.1 | 725 | 1,067 | 78 | 316 |
| Q7 | iceblood 0.4.1, no data cache | 628 | 973 | 511 | 311 |
| Q7 | DuckDB 2.0.1, Parquet files | 916 | 1,678 | 417 | 310 |
| Q7 | Lakeserve 0.2.1 | 1,147 | 1,881 | 106 | 571 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,019 | 1,863 | 943 | 379 |
| Q7 | Pivot 0.1.2 | 1,377 | 1,815 | 56 | 308 |
| Q7 | Polars 2.2.0 | 1,850 | 2,021 | 958 | 379 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,830 | 2,623 | 2,074 | 312 |
| Q7 | DuckDB 2.0.1 | 2,405 | 3,759 | 1,034 | 310 |
| Q7 | ClickHouse 26.12.11.7 | 2,512 | 4,199 | 465 | 509 |
| Q8 | iceblood 0.4.1 | 605 | 958 | 88 | 108 |
| Q8 | iceblood 0.4.1, no data cache | 568 | 917 | 463 | 105 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,178 | 1,841 | 461 | 106 |
| Q8 | Lakeserve 0.2.1 | 1,067 | 1,847 | 94 | 258 |
| Q8 | DataFusion 56.0.0, Parquet files | 803 | 1,520 | 776 | 106 |
| Q8 | Polars 2.2.0 | 1,350 | 1,520 | 582 | 106 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,825 | 2,600 | 1,866 | 106 |
| Q8 | DuckDB 2.0.1 | 2,588 | 4,101 | 1,161 | 106 |
| Q8 | ClickHouse 26.12.11.7 | 2,160 | 3,799 | 480 | 217 |
| Q9 | iceblood 0.4.1 | 656 | 808 | 66 | 146 |
| Q9 | iceblood 0.4.1, no data cache | 454 | 619 | 259 | 144 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,635 | 2,013 | 1,368 | 146 |
| Q9 | Lakeserve 0.2.1 | 799 | 1,139 | 221 | 336 |
| Q9 | DataFusion 56.0.0, Parquet files | 870 | 1,231 | 1,003 | 982 |
| Q9 | Polars 2.2.0 | 2,266 | 2,438 | 1,613 | 762 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 776 | 1,130 | 863 | 982 |
| Q9 | DuckDB 2.0.1 | 2,205 | 2,695 | 1,632 | 146 |
| Q9 | ClickHouse 26.12.11.7 | 3,457 | 4,108 | 1,527 | 279 |
| Q10 | iceblood 0.4.1 | 783 | 1,316 | 85 | 57 |
| Q10 | iceblood 0.4.1, no data cache | 571 | 1,165 | 403 | 52 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,648 | 2,588 | 708 | 54 |
| Q10 | Lakeserve 0.2.1 | 1,640 | 2,742 | 120 | 260 |
| Q10 | DataFusion 56.0.0, Parquet files | 971 | 2,329 | 893 | 56 |
| Q10 | Polars 2.2.0 | 2,082 | 2,265 | 1,282 | 57 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,910 | 3,056 | 1,914 | 46 |
| Q10 | DuckDB 2.0.1 | 3,713 | 5,677 | 1,713 | 54 |
| Q10 | ClickHouse 26.12.11.7 | 3,273 | 5,996 | 721 | 322 |
| Q11 | iceblood 0.4.1 | 756 | 1,086 | 124 | 211 |
| Q11 | iceblood 0.4.1, no data cache | 756 | 1,050 | 501 | 210 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,114 | 1,786 | 841 | 212 |
| Q11 | Lakeserve 0.2.1 | 1,412 | 2,036 | 447 | 565 |
| Q11 | DataFusion 56.0.0, Parquet files | 2,513 | 3,143 | 3,006 | 445 |
| Q11 | Pivot 0.1.2 | 1,336 | 1,656 | 324 | 209 |
| Q11 | Polars 2.2.0 | 2,086 | 2,264 | 1,644 | 225 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,565 | 5,300 | 4,778 | 443 |
| Q11 | DuckDB 2.0.1 | 2,500 | 3,778 | 1,374 | 212 |
| Q11 | ClickHouse 26.12.11.7 | 4,448 | 5,974 | 1,977 | 493 |
| Q12 | iceblood 0.4.1 | 511 | 742 | 75 | 47 |
| Q12 | iceblood 0.4.1, no data cache | 420 | 623 | 238 | 45 |
| Q12 | DuckDB 2.0.1, Parquet files | 552 | 962 | 248 | 47 |
| Q12 | Lakeserve 0.2.1 | 674 | 1,198 | 47 | 98 |
| Q12 | DataFusion 56.0.0, Parquet files | 406 | 908 | 384 | 47 |
| Q12 | Pivot 0.1.2 | 939 | 1,243 | 14 | 46 |
| Q12 | Polars 2.2.0 | 1,352 | 1,524 | 722 | 48 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 685 | 1,166 | 624 | 47 |
| Q12 | DuckDB 2.0.1 | 1,465 | 2,315 | 670 | 47 |
| Q12 | ClickHouse 26.12.11.7 | 1,247 | 2,352 | 250 | 84 |
| Q13 | iceblood 0.4.1 | 592 | 982 | 104 | 405 |
| Q13 | iceblood 0.4.1, no data cache | 682 | 1,210 | 515 | 406 |
| Q13 | DuckDB 2.0.1, Parquet files | 1,187 | 2,059 | 550 | 404 |
| Q13 | Lakeserve 0.2.1 | 1,262 | 2,166 | 190 | 681 |
| Q13 | DataFusion 56.0.0, Parquet files | 1,340 | 2,299 | 1,320 | 421 |
| Q13 | Pivot 0.1.2 | 1,666 | 2,176 | 66 | 401 |
| Q13 | Polars 2.2.0 | 1,820 | 1,995 | 884 | 421 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,351 | 4,283 | 3,140 | 401 |
| Q13 | DuckDB 2.0.1 | 2,721 | 4,459 | 1,347 | 404 |
| Q13 | ClickHouse 26.12.11.7 | 3,192 | 5,128 | 679 | 742 |
| Q14 | iceblood 0.4.1 | 1,283 | 1,725 | 123 | 293 |
| Q14 | iceblood 0.4.1, no data cache | 1,206 | 1,629 | 1,008 | 285 |
| Q14 | DuckDB 2.0.1, Parquet files | 2,399 | 3,243 | 2,031 | 288 |
| Q14 | Lakeserve 0.2.1 | 1,755 | 2,681 | 585 | 686 |
| Q14 | DataFusion 56.0.0, Parquet files | 2,201 | 3,331 | 2,119 | 908 |
| Q14 | Polars 2.2.0 | 5,130 | 5,304 | 3,870 | 627 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,017 | 4,981 | 4,061 | 791 |
| Q14 | DuckDB 2.0.1 | 3,938 | 5,586 | 2,870 | 287 |
| Q14 | ClickHouse 26.12.11.7 | 14,767 | 17,144 | 13,425 | 660 |
| Q15 | iceblood 0.4.1 | 477 | 811 | 83 | 44 |
| Q15 | iceblood 0.4.1, no data cache | 420 | 734 | 272 | 23 |
| Q15 | DuckDB 2.0.1, Parquet files | 843 | 1,462 | 345 | 47 |
| Q15 | Lakeserve 0.2.1 | 879 | 1,541 | 45 | 96 |
| Q15 | DataFusion 56.0.0, Parquet files | 767 | 1,465 | 686 | 47 |
| Q15 | Pivot 0.1.2 | 1,243 | 1,575 | 38 | 46 |
| Q15 | Polars 2.2.0 | 1,136 | 1,308 | 483 | 48 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,135 | 1,918 | 1,082 | 16 |
| Q15 | DuckDB 2.0.1 | 2,072 | 3,209 | 942 | 47 |
| Q15 | ClickHouse 26.12.11.7 | 1,756 | 3,196 | 355 | 121 |
| Q16 | iceblood 0.4.1 | 498 | 872 | 77 | 103 |
| Q16 | iceblood 0.4.1, no data cache | 494 | 882 | 278 | 79 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,064 | 1,767 | 430 | 72 |
| Q16 | Lakeserve 0.2.1 | 922 | 1,801 | 69 | 289 |
| Q16 | DataFusion 56.0.0, Parquet files | 747 | 1,582 | 684 | 100 |
| Q16 | Polars 2.2.0 | 1,929 | 2,114 | 1,120 | 152 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,492 | 2,280 | 1,551 | 77 |
| Q16 | DuckDB 2.0.1 | 2,598 | 3,983 | 1,191 | 72 |
| Q16 | ClickHouse 26.12.11.7 | 2,524 | 4,395 | 500 | 311 |
| Q17 | iceblood 0.4.1 | 950 | 1,375 | 83 | 232 |
| Q17 | iceblood 0.4.1, no data cache | 913 | 1,407 | 683 | 219 |
| Q17 | DuckDB 2.0.1, Parquet files | 2,051 | 2,908 | 661 | 166 |
| Q17 | Lakeserve 0.2.1 | 2,022 | 2,994 | 177 | 524 |
| Q17 | DataFusion 56.0.0, Parquet files | 1,168 | 2,210 | 1,202 | 253 |
| Q17 | Polars 2.2.0 | 2,413 | 2,583 | 2,142 | 254 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,039 | 4,106 | 2,943 | 187 |
| Q17 | DuckDB 2.0.1 | 3,959 | 5,648 | 1,469 | 166 |
| Q17 | ClickHouse 26.12.11.7 | 3,777 | 5,882 | 723 | 463 |
| Q18 | iceblood 0.4.1 | 645 | 1,104 | 93 | 212 |
| Q18 | iceblood 0.4.1, no data cache | 659 | 1,138 | 443 | 203 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,275 | 2,170 | 636 | 205 |
| Q18 | Lakeserve 0.2.1 | 1,255 | 2,216 | 163 | 427 |
| Q18 | DataFusion 56.0.0, Parquet files | 772 | 1,684 | 738 | 209 |
| Q18 | Polars 2.2.0 | 2,043 | 2,215 | 1,491 | 209 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,524 | 2,445 | 1,537 | 136 |
| Q18 | DuckDB 2.0.1 | 3,351 | 5,057 | 1,441 | 205 |
| Q18 | ClickHouse 26.12.11.7 | 3,075 | 5,274 | 672 | 361 |
| Q19 | iceblood 0.4.1 | 642 | 1,090 | 78 | 200 |
| Q19 | iceblood 0.4.1, no data cache | 546 | 1,042 | 333 | 194 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,232 | 2,145 | 489 | 192 |
| Q19 | Lakeserve 0.2.1 | 1,275 | 2,202 | 96 | 392 |
| Q19 | DataFusion 56.0.0, Parquet files | 1,006 | 2,042 | 869 | 209 |
| Q19 | Pivot 0.1.2 | 1,801 | 2,285 | 34 | 190 |
| Q19 | Polars 2.2.0 | 1,673 | 1,864 | 830 | 209 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,219 | 3,152 | 2,175 | 191 |
| Q19 | DuckDB 2.0.1 | 3,080 | 4,773 | 1,416 | 192 |
| Q19 | ClickHouse 26.12.11.7 | 2,764 | 4,915 | 514 | 332 |
| Q20 | iceblood 0.4.1 | 512 | 746 | 92 | 87 |
| Q20 | iceblood 0.4.1, no data cache | 485 | 748 | 296 | 79 |
| Q20 | DuckDB 2.0.1, Parquet files | 685 | 1,149 | 240 | 85 |
| Q20 | Lakeserve 0.2.1 | 799 | 1,312 | 47 | 154 |
| Q20 | DataFusion 56.0.0, Parquet files | 631 | 1,156 | 455 | 85 |
| Q20 | Polars 2.2.0 | 1,519 | 1,694 | 765 | 85 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 567 | 1,130 | 520 | 10 |
| Q20 | DuckDB 2.0.1 | 1,633 | 2,483 | 744 | 85 |
| Q20 | ClickHouse 26.12.11.7 | 1,420 | 2,453 | 260 | 52 |
| Q21 | iceblood 0.4.1 | 500 | 895 | 79 | 46 |
| Q21 | iceblood 0.4.1, no data cache | 446 | 767 | 151 | 45 |
| Q21 | DuckDB 2.0.1, Parquet files | 634 | 1,292 | 297 | 46 |
| Q21 | Lakeserve 0.2.1 | 825 | 1,488 | 39 | 65 |
| Q21 | DataFusion 56.0.0, Parquet files | 1,205 | 1,915 | 1,167 | 46 |
| Q21 | Pivot 0.1.2 | 1,192 | 1,538 | 19 | 45 |
| Q21 | Polars 2.2.0 | 1,385 | 1,559 | 560 | 46 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,853 | 2,505 | 1,932 | 23 |
| Q21 | DuckDB 2.0.1 | 1,846 | 2,996 | 869 | 46 |
| Q21 | ClickHouse 26.12.11.7 | 1,974 | 3,392 | 346 | 60 |
| Q22 | iceblood 0.4.1 | 515 | 740 | 86 | 100 |
| Q22 | iceblood 0.4.1, no data cache | 512 | 756 | 381 | 100 |
| Q22 | DuckDB 2.0.1, Parquet files | 724 | 1,170 | 472 | 97 |
| Q22 | Lakeserve 0.2.1 | 736 | 1,302 | 174 | 116 |
| Q22 | DataFusion 56.0.0, Parquet files | 3,315 | 3,855 | 3,118 | 97 |
| Q22 | Polars 2.2.0 | 1,879 | 2,054 | 1,185 | 98 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,274 | 4,748 | 4,415 | 83 |
| Q22 | DuckDB 2.0.1 | 1,744 | 2,575 | 964 | 98 |
| Q22 | ClickHouse 26.12.11.7 | 1,545 | 2,607 | 477 | 114 |
| Q23 | iceblood 0.4.1 | 957 | 1,397 | 148 | 325 |
| Q23 | iceblood 0.4.1, no data cache | 959 | 1,388 | 892 | 307 |
| Q23 | DuckDB 2.0.1, Parquet files | 2,480 | 3,397 | 1,386 | 324 |
| Q23 | Lakeserve 0.2.1 | 1,038 | 1,971 | 477 | 675 |
| Q23 | DataFusion 56.0.0, Parquet files | 1,878 | 3,065 | 1,987 | 749 |
| Q23 | Polars 2.2.0 | 3,195 | 3,366 | 2,471 | 450 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,969 | 4,195 | 3,167 | 643 |
| Q23 | DuckDB 2.0.1 | 4,257 | 5,907 | 2,429 | 325 |
| Q23 | ClickHouse 26.12.11.7 | 5,559 | 7,641 | 2,265 | 749 |
| Q24 | iceblood 0.4.1 | 658 | 1,156 | 79 | 212 |
| Q24 | iceblood 0.4.1, no data cache | 750 | 1,247 | 441 | 206 |
| Q24 | DuckDB 2.0.1, Parquet files | 1,185 | 2,127 | 545 | 205 |
| Q24 | Lakeserve 0.2.1 | 1,262 | 2,190 | 186 | 446 |
| Q24 | DataFusion 56.0.0, Parquet files | 2,097 | 3,149 | 2,017 | 434 |
| Q24 | Pivot 0.1.2 | 1,845 | 2,400 | 49 | 203 |
| Q24 | Polars 2.2.0 | 1,425 | 1,597 | 640 | 219 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,469 | 5,363 | 4,608 | 410 |
| Q24 | DuckDB 2.0.1 | 3,101 | 4,823 | 1,418 | 205 |
| Q24 | ClickHouse 26.12.11.7 | 3,430 | 5,544 | 1,102 | 387 |
| Q25 | iceblood 0.4.1 | 988 | 1,431 | 90 | 275 |
| Q25 | iceblood 0.4.1, no data cache | 992 | 1,472 | 721 | 254 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,101 | 3,001 | 670 | 206 |
| Q25 | Lakeserve 0.2.1 | 1,607 | 2,500 | 180 | 637 |
| Q25 | DataFusion 56.0.0, Parquet files | 1,516 | 2,598 | 1,497 | 352 |
| Q25 | Pivot 0.1.2 | 1,914 | 2,437 | 59 | 311 |
| Q25 | Polars 2.2.0 | 2,749 | 2,937 | 1,887 | 352 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,252 | 4,189 | 3,101 | 185 |
| Q25 | DuckDB 2.0.1 | 3,833 | 5,541 | 1,475 | 206 |
| Q25 | ClickHouse 26.12.11.7 | 3,815 | 6,049 | 686 | 556 |
| Q26 | iceblood 0.4.1 | 589 | 964 | 78 | 164 |
| Q26 | iceblood 0.4.1, no data cache | 582 | 990 | 303 | 160 |
| Q26 | DuckDB 2.0.1, Parquet files | 889 | 1,633 | 418 | 159 |
| Q26 | Lakeserve 0.2.1 | 930 | 1,740 | 76 | 354 |
| Q26 | DataFusion 56.0.0, Parquet files | 749 | 1,694 | 794 | 165 |
| Q26 | Pivot 0.1.2 | 1,365 | 1,787 | 34 | 157 |
| Q26 | Polars 2.2.0 | 1,756 | 1,930 | 773 | 165 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,711 | 2,567 | 1,622 | 141 |
| Q26 | DuckDB 2.0.1 | 2,210 | 3,594 | 1,104 | 159 |
| Q26 | ClickHouse 26.12.11.7 | 2,156 | 3,780 | 427 | 297 |
| Q27 | iceblood 0.4.1 | 657 | 1,053 | 79 | 285 |
| Q27 | iceblood 0.4.1, no data cache | 706 | 1,104 | 504 | 278 |
| Q27 | DuckDB 2.0.1, Parquet files | 1,094 | 1,812 | 431 | 281 |
| Q27 | Lakeserve 0.2.1 | 1,045 | 1,850 | 168 | 576 |
| Q27 | DataFusion 56.0.0, Parquet files | 1,154 | 1,948 | 1,186 | 1,017 |
| Q27 | Pivot 0.1.2 | 1,569 | 2,002 | 66 | 278 |
| Q27 | Polars 2.2.0 | 1,842 | 2,012 | 900 | 341 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,288 | 3,067 | 2,309 | 842 |
| Q27 | DuckDB 2.0.1 | 2,499 | 3,883 | 1,066 | 281 |
| Q27 | ClickHouse 26.12.11.7 | 3,024 | 4,784 | 1,311 | 1,299 |
| Q28 | iceblood 0.4.1 | 552 | 622 | 78 | 171 |
| Q28 | iceblood 0.4.1, no data cache | 461 | 532 | 260 | 171 |
| Q28 | DuckDB 2.0.1, Parquet files | 1,038 | 1,191 | 700 | 171 |
| Q28 | Lakeserve 0.2.1 | 705 | 924 | 196 | 317 |
| Q28 | DataFusion 56.0.0, Parquet files | 821 | 1,053 | 1,354 | 1,012 |
| Q28 | Polars 2.2.0 | 2,801 | 2,973 | 2,067 | 1,023 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 865 | 1,088 | 931 | 1,012 |
| Q28 | DuckDB 2.0.1 | 1,233 | 1,514 | 882 | 171 |
| Q28 | ClickHouse 26.12.11.7 | 1,732 | 2,138 | 741 | 257 |
| Q29 | iceblood 0.4.1 | 895 | 1,326 | 85 | 232 |
| Q29 | iceblood 0.4.1, no data cache | 856 | 1,287 | 615 | 227 |
| Q29 | DuckDB 2.0.1, Parquet files | 1,659 | 2,701 | 719 | 230 |
| Q29 | Lakeserve 0.2.1 | 2,010 | 2,971 | 169 | 530 |
| Q29 | DataFusion 56.0.0, Parquet files | 1,325 | 2,386 | 1,273 | 253 |
| Q29 | Pivot 0.1.2 | 1,917 | 2,381 | 98 | 227 |
| Q29 | Polars 2.2.0 | 2,848 | 3,018 | 2,177 | 254 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,418 | 4,412 | 3,143 | 199 |
| Q29 | DuckDB 2.0.1 | 4,069 | 5,765 | 1,589 | 226 |
| Q29 | ClickHouse 26.12.11.7 | 3,595 | 5,924 | 708 | 463 |
| Q30 | iceblood 0.4.1 | 475 | 801 | 76 | 27 |
| Q30 | iceblood 0.4.1, no data cache | 405 | 728 | 271 | 25 |
| Q30 | DuckDB 2.0.1, Parquet files | 891 | 1,574 | 498 | 24 |
| Q30 | Lakeserve 0.2.1 | 765 | 1,604 | 107 | 39 |
| Q30 | DataFusion 56.0.0, Parquet files | 745 | 1,527 | 624 | 33 |
| Q30 | Pivot 0.1.2 | 1,084 | 1,430 | 15 | 23 |
| Q30 | Polars 2.2.0 | 1,610 | 1,784 | 1,063 | 25 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,184 | 1,933 | 1,232 | 33 |
| Q30 | DuckDB 2.0.1 | 2,244 | 3,419 | 1,045 | 24 |
| Q30 | ClickHouse 26.12.11.7 | 2,152 | 3,469 | 696 | 39 |
| Q31 | iceblood 0.4.1 | 549 | 897 | 88 | 142 |
| Q31 | iceblood 0.4.1, no data cache | 461 | 774 | 333 | 139 |
| Q31 | DuckDB 2.0.1, Parquet files | 900 | 1,575 | 642 | 140 |
| Q31 | Lakeserve 0.2.1 | 1,636 | 2,304 | 273 | 407 |
| Q31 | DataFusion 56.0.0, Parquet files | 2,752 | 3,473 | 2,918 | 413 |
| Q31 | Pivot 0.1.2 | 1,103 | 1,434 | 72 | 137 |
| Q31 | Polars 2.2.0 | 2,078 | 2,250 | 1,610 | 141 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,617 | 7,341 | 7,005 | 411 |
| Q31 | DuckDB 2.0.1 | 2,569 | 3,655 | 1,092 | 140 |
| Q31 | ClickHouse 26.12.11.7 | 3,431 | 5,019 | 1,503 | 391 |
| Q32 | iceblood 0.4.1 | 427 | 671 | 75 | 87 |
| Q32 | iceblood 0.4.1, no data cache | 508 | 711 | 347 | 81 |
| Q32 | DuckDB 2.0.1, Parquet files | 975 | 1,407 | 385 | 84 |
| Q32 | Lakeserve 0.2.1 | 755 | 1,227 | 40 | 103 |
| Q32 | DataFusion 56.0.0, Parquet files | 762 | 1,262 | 708 | 160 |
| Q32 | Pivot 0.1.2 | 896 | 1,149 | 17 | 80 |
| Q32 | Polars 2.2.0 | 2,108 | 2,281 | 1,713 | 162 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,132 | 1,741 | 1,001 | 27 |
| Q32 | DuckDB 2.0.1 | 1,734 | 2,539 | 820 | 104 |
| Q32 | ClickHouse 26.12.11.7 | 1,975 | 2,946 | 381 | 153 |
| Q33 | iceblood 0.4.1 | 764 | 1,215 | 85 | 265 |
| Q33 | iceblood 0.4.1, no data cache | 600 | 1,056 | 493 | 260 |
| Q33 | DuckDB 2.0.1, Parquet files | 1,673 | 2,626 | 1,083 | 267 |
| Q33 | Lakeserve 0.2.1 | 967 | 1,869 | 99 | 555 |
| Q33 | DataFusion 56.0.0, Parquet files | 682 | 1,618 | 711 | 291 |
| Q33 | Pivot 0.1.2 | 1,743 | 2,315 | 69 | 263 |
| Q33 | Polars 2.2.0 | 2,295 | 2,465 | 1,764 | 289 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,761 | 2,782 | 1,723 | 238 |
| Q33 | DuckDB 2.0.1 | 3,363 | 4,880 | 2,004 | 266 |
| Q33 | ClickHouse 26.12.11.7 | 3,521 | 5,782 | 1,259 | 650 |
| Q34 | iceblood 0.4.1 | 425 | 768 | 79 | 54 |
| Q34 | iceblood 0.4.1, no data cache | 491 | 834 | 230 | 52 |
| Q34 | DuckDB 2.0.1, Parquet files | 893 | 1,838 | 416 | 54 |
| Q34 | Lakeserve 0.2.1 | 926 | 1,742 | 95 | 257 |
| Q34 | DataFusion 56.0.0, Parquet files | 659 | 1,436 | 624 | 92 |
| Q34 | Pivot 0.1.2 | 1,300 | 1,722 | 34 | 52 |
| Q34 | Polars 2.2.0 | 1,546 | 1,718 | 900 | 92 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,234 | 3,050 | 2,098 | 53 |
| Q34 | DuckDB 2.0.1 | 2,880 | 4,406 | 1,138 | 54 |
| Q34 | ClickHouse 26.12.11.7 | 2,150 | 3,883 | 405 | 249 |
| Q35 | iceblood 0.4.1 | 672 | 1,163 | 87 | 57 |
| Q35 | iceblood 0.4.1, no data cache | 660 | 1,296 | 344 | 52 |
| Q35 | DuckDB 2.0.1, Parquet files | 1,240 | 2,201 | 756 | 54 |
| Q35 | Lakeserve 0.2.1 | 1,377 | 2,396 | 158 | 319 |
| Q35 | DataFusion 56.0.0, Parquet files | 1,050 | 2,262 | 996 | 56 |
| Q35 | Polars 2.2.0 | 2,116 | 2,289 | 1,391 | 57 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,388 | 3,664 | 2,446 | 52 |
| Q35 | DuckDB 2.0.1 | 3,570 | 5,546 | 1,728 | 54 |
| Q35 | ClickHouse 26.12.11.7 | 3,349 | 5,651 | 745 | 322 |
| Q36 | iceblood 0.4.1 | 870 | 1,196 | 74 | 260 |
| Q36 | iceblood 0.4.1, no data cache | 675 | 987 | 408 | 258 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,076 | 1,622 | 411 | 260 |
| Q36 | Lakeserve 0.2.1 | 931 | 1,591 | 120 | 477 |
| Q36 | DataFusion 56.0.0, Parquet files | 860 | 1,452 | 818 | 806 |
| Q36 | Polars 2.2.0 | 1,684 | 1,861 | 779 | 271 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,039 | 2,700 | 1,818 | 769 |
| Q36 | DuckDB 2.0.1 | 2,267 | 3,369 | 935 | 260 |
| Q37 | iceblood 0.4.1 | 613 | 900 | 91 | 84 |
| Q37 | iceblood 0.4.1, no data cache | 524 | 819 | 396 | 82 |
| Q37 | DuckDB 2.0.1, Parquet files | 1,001 | 1,633 | 306 | 85 |
| Q37 | Lakeserve 0.2.1 | 975 | 1,630 | 42 | 141 |
| Q37 | DataFusion 56.0.0, Parquet files | 1,037 | 1,636 | 1,002 | 84 |
| Q37 | Pivot 0.1.2 | 1,289 | 1,616 | 24 | 81 |
| Q37 | Polars 2.2.0 | 1,664 | 1,836 | 870 | 84 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,694 | 2,446 | 1,600 | 57 |
| Q37 | DuckDB 2.0.1 | 2,496 | 3,565 | 868 | 85 |
| Q37 | ClickHouse 26.12.11.7 | 1,904 | 3,202 | 321 | 119 |
| Q38 | iceblood 0.4.1 | 567 | 981 | 76 | 50 |
| Q38 | iceblood 0.4.1, no data cache | 514 | 855 | 320 | 47 |
| Q38 | DuckDB 2.0.1, Parquet files | 1,363 | 2,093 | 730 | 49 |
| Q38 | Lakeserve 0.2.1 | 1,118 | 1,878 | 167 | 275 |
| Q38 | DataFusion 56.0.0, Parquet files | 1,024 | 1,881 | 916 | 54 |
| Q38 | Polars 2.2.0 | 1,708 | 1,880 | 941 | 49 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,956 | 2,801 | 1,863 | 53 |
| Q38 | DuckDB 2.0.1 | 2,631 | 4,174 | 1,438 | 49 |
| Q38 | ClickHouse 26.12.11.7 | 2,651 | 4,493 | 848 | 270 |
| Q39 | iceblood 0.4.1 | 447 | 758 | 80 | 54 |
| Q39 | iceblood 0.4.1, no data cache | 515 | 807 | 273 | 48 |
| Q39 | DuckDB 2.0.1, Parquet files | 663 | 1,245 | 366 | 49 |
| Q39 | Lakeserve 0.2.1 | 685 | 1,331 | 115 | 56 |
| Q39 | DataFusion 56.0.0, Parquet files | 2,186 | 2,781 | 1,912 | 90 |
| Q39 | Polars 2.2.0 | 1,315 | 1,486 | 1,007 | 49 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,148 | 5,837 | 4,949 | 55 |
| Q39 | DuckDB 2.0.1 | 1,780 | 2,893 | 894 | 48 |
| Q39 | ClickHouse 26.12.11.7 | 2,034 | 3,428 | 656 | 55 |
| Q40 | iceblood 0.4.1 | 468 | 830 | 81 | 95 |
| Q40 | iceblood 0.4.1, no data cache | 496 | 863 | 194 | 91 |
| Q40 | DuckDB 2.0.1, Parquet files | 980 | 1,708 | 375 | 89 |
| Q40 | Lakeserve 0.2.1 | 787 | 1,632 | 62 | 199 |
| Q40 | DataFusion 56.0.0, Parquet files | 670 | 1,427 | 688 | 106 |
| Q40 | Polars 2.2.0 | 1,573 | 1,745 | 677 | 107 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 775 | 1,577 | 714 | 23 |
| Q40 | DuckDB 2.0.1 | 2,464 | 3,840 | 1,075 | 90 |
| Q40 | ClickHouse 26.12.11.7 | 2,388 | 4,349 | 381 | 109 |
| Q41 | iceblood 0.4.1 | 214 | 301 | 75 | 6 |
| Q41 | iceblood 0.4.1, no data cache | 337 | 420 | 192 | 1 |
| Q41 | DuckDB 2.0.1, Parquet files | 348 | 482 | 146 | 1 |
| Q41 | Lakeserve 0.2.1 | 400 | 602 | 28 | 4 |
| Q41 | DataFusion 56.0.0, Parquet files | 254 | 471 | 242 | 2 |
| Q41 | Polars 2.2.0 | 1,308 | 1,480 | 1,133 | 2 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 455 | 653 | 503 | 2 |
| Q41 | DuckDB 2.0.1 | 686 | 975 | 289 | 1 |
| Q41 | ClickHouse 26.12.11.7 | 505 | 861 | 154 | 3 |
| Q42 | iceblood 0.4.1 | 625 | 837 | 74 | 167 |
| Q42 | iceblood 0.4.1, no data cache | 516 | 730 | 283 | 167 |
| Q42 | DuckDB 2.0.1, Parquet files | 652 | 1,117 | 243 | 167 |
| Q42 | Lakeserve 0.2.1 | 878 | 1,500 | 55 | 326 |
| Q42 | DataFusion 56.0.0, Parquet files | 661 | 1,161 | 754 | 177 |
| Q42 | Pivot 0.1.2 | 1,037 | 1,303 | 18 | 165 |
| Q42 | Polars 2.2.0 | 1,488 | 1,664 | 780 | 178 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,596 | 2,122 | 1,618 | 166 |
| Q42 | DuckDB 2.0.1 | 1,669 | 2,552 | 653 | 167 |
| Q42 | ClickHouse 26.12.11.7 | 1,561 | 2,552 | 260 | 259 |
| Q43 | iceblood 0.4.1 | 406 | 651 | 71 | 72 |
| Q43 | iceblood 0.4.1, no data cache | 435 | 658 | 206 | 71 |
| Q43 | DuckDB 2.0.1, Parquet files | 726 | 1,219 | 254 | 73 |
| Q43 | Lakeserve 0.2.1 | 699 | 1,203 | 61 | 269 |
| Q43 | DataFusion 56.0.0, Parquet files | 511 | 1,045 | 481 | 72 |
| Q43 | Pivot 0.1.2 | 829 | 1,063 | 59 | 71 |
| Q43 | Polars 2.2.0 | 1,214 | 1,389 | 504 | 72 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,320 | 1,899 | 1,280 | 72 |
| Q43 | DuckDB 2.0.1 | 1,681 | 2,524 | 649 | 73 |
| Q43 | ClickHouse 26.12.11.7 | 1,438 | 2,411 | 256 | 209 |
| Q44 | iceblood 0.4.1 | 630 | 804 | 72 | 182 |
| Q44 | iceblood 0.4.1, no data cache | 684 | 848 | 447 | 181 |
| Q44 | DuckDB 2.0.1, Parquet files | 1,049 | 1,353 | 544 | 183 |
| Q44 | Lakeserve 0.2.1 | 1,305 | 1,657 | 131 | 323 |
| Q44 | DataFusion 56.0.0, Parquet files | 1,210 | 1,621 | 1,229 | 439 |
| Q44 | Pivot 0.1.2 | 907 | 1,053 | 76 | 180 |
| Q44 | Polars 2.2.0 | 1,550 | 1,721 | 1,169 | 277 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,891 | 2,273 | 1,803 | 437 |
| Q44 | DuckDB 2.0.1 | 1,551 | 2,117 | 840 | 182 |
| Q44 | ClickHouse 26.12.11.7 | 2,283 | 3,059 | 524 | 319 |
| Q45 | iceblood 0.4.1 | 457 | 817 | 77 | 46 |
| Q45 | iceblood 0.4.1, no data cache | 436 | 793 | 222 | 43 |
| Q45 | DuckDB 2.0.1, Parquet files | 914 | 1,667 | 487 | 43 |
| Q45 | Lakeserve 0.2.1 | 1,008 | 1,858 | 62 | 103 |
| Q45 | DataFusion 56.0.0, Parquet files | 742 | 1,600 | 605 | 44 |
| Q45 | Pivot 0.1.2 | 1,326 | 1,705 | 38 | 42 |
| Q45 | Polars 2.2.0 | 1,215 | 1,387 | 563 | 44 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,462 | 2,285 | 1,276 | 44 |
| Q45 | DuckDB 2.0.1 | 2,688 | 4,023 | 1,165 | 43 |
| Q45 | ClickHouse 26.12.11.7 | 2,218 | 3,844 | 450 | 82 |
| Q46 | iceblood 0.4.1 | 504 | 952 | 79 | 193 |
| Q46 | iceblood 0.4.1, no data cache | 572 | 1,049 | 433 | 190 |
| Q46 | DuckDB 2.0.1, Parquet files | 1,431 | 2,249 | 603 | 192 |
| Q46 | Lakeserve 0.2.1 | 1,070 | 1,988 | 167 | 469 |
| Q46 | DataFusion 56.0.0, Parquet files | 839 | 1,765 | 818 | 215 |
| Q46 | Pivot 0.1.2 | 1,654 | 2,315 | 60 | 190 |
| Q46 | Polars 2.2.0 | 1,742 | 1,919 | 1,002 | 214 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,687 | 3,684 | 2,578 | 191 |
| Q46 | DuckDB 2.0.1 | 3,316 | 4,987 | 1,401 | 192 |
| Q46 | ClickHouse 26.12.11.7 | 2,893 | 5,036 | 638 | 442 |
| Q47 | iceblood 0.4.1 | 646 | 944 | 80 | 144 |
| Q47 | iceblood 0.4.1, no data cache | 656 | 940 | 227 | 143 |
| Q47 | DuckDB 2.0.1, Parquet files | 992 | 1,566 | 475 | 144 |
| Q47 | Lakeserve 0.2.1 | 1,209 | 1,834 | 213 | 346 |
| Q47 | DataFusion 56.0.0, Parquet files | 2,255 | 2,957 | 2,164 | 462 |
| Q47 | Polars 2.2.0 | 1,764 | 1,935 | 1,038 | 156 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,805 | 5,440 | 4,619 | 424 |
| Q47 | DuckDB 2.0.1 | 1,980 | 2,962 | 1,027 | 145 |
| Q48 | iceblood 0.4.1 | 544 | 956 | 77 | 226 |
| Q48 | iceblood 0.4.1, no data cache | 587 | 960 | 420 | 223 |
| Q48 | DuckDB 2.0.1, Parquet files | 904 | 1,661 | 448 | 224 |
| Q48 | Lakeserve 0.2.1 | 1,289 | 2,100 | 140 | 485 |
| Q48 | DataFusion 56.0.0, Parquet files | 1,128 | 2,041 | 1,097 | 238 |
| Q48 | Pivot 0.1.2 | 1,453 | 1,892 | 62 | 222 |
| Q48 | Polars 2.2.0 | 1,589 | 1,761 | 862 | 238 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,727 | 3,515 | 2,674 | 222 |
| Q48 | DuckDB 2.0.1 | 2,437 | 3,806 | 1,173 | 224 |
| Q48 | ClickHouse 26.12.11.7 | 2,508 | 4,253 | 527 | 541 |
| Q49 | iceblood 0.4.1 | 877 | 1,556 | 86 | 549 |
| Q49 | iceblood 0.4.1, no data cache | 838 | 1,473 | 647 | 535 |
| Q49 | DuckDB 2.0.1, Parquet files | 1,277 | 2,596 | 731 | 546 |
| Q49 | Lakeserve 0.2.1 | 1,066 | 2,427 | 169 | 960 |
| Q49 | DataFusion 56.0.0, Parquet files | 1,117 | 2,651 | 917 | 575 |
| Q49 | Polars 2.2.0 | 2,245 | 2,416 | 1,148 | 574 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,126 | 3,778 | 2,022 | 384 |
| Q49 | DuckDB 2.0.1 | 3,257 | 5,713 | 1,736 | 547 |
| Q50 | iceblood 0.4.1 | 581 | 874 | 76 | 135 |
| Q50 | iceblood 0.4.1, no data cache | 460 | 742 | 313 | 133 |
| Q50 | DuckDB 2.0.1, Parquet files | 969 | 1,567 | 439 | 136 |
| Q50 | Lakeserve 0.2.1 | 1,190 | 1,857 | 130 | 308 |
| Q50 | DataFusion 56.0.0, Parquet files | 984 | 1,636 | 1,177 | 158 |
| Q50 | Pivot 0.1.2 | 1,284 | 1,618 | 29 | 133 |
| Q50 | Polars 2.2.0 | 1,616 | 1,789 | 787 | 158 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,922 | 2,640 | 1,815 | 134 |
| Q50 | DuckDB 2.0.1 | 2,177 | 3,351 | 1,060 | 136 |
| Q50 | ClickHouse 26.12.11.7 | 1,929 | 3,314 | 418 | 278 |
| Q51 | iceblood 0.4.1 | 547 | 836 | 82 | 174 |
| Q51 | iceblood 0.4.1, no data cache | 564 | 837 | 347 | 173 |
| Q51 | DuckDB 2.0.1, Parquet files | 1,106 | 1,652 | 760 | 174 |
| Q51 | Lakeserve 0.2.1 | 1,375 | 2,000 | 652 | 380 |
| Q51 | DataFusion 56.0.0, Parquet files | 1,293 | 1,964 | 1,240 | 185 |
| Q51 | Polars 2.2.0 | 1,740 | 1,914 | 979 | 184 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,821 | 2,673 | 1,601 | 173 |
| Q51 | DuckDB 2.0.1 | 2,151 | 3,220 | 1,202 | 174 |
| Q51 | ClickHouse 26.12.11.7 | 2,134 | 3,547 | 623 | 299 |
| Q52 | iceblood 0.4.1 | 564 | 778 | 77 | 172 |
| Q52 | iceblood 0.4.1, no data cache | 602 | 893 | 235 | 168 |
| Q52 | DuckDB 2.0.1, Parquet files | 701 | 1,140 | 244 | 167 |
| Q52 | Lakeserve 0.2.1 | 896 | 1,399 | 54 | 324 |
| Q52 | DataFusion 56.0.0, Parquet files | 696 | 1,511 | 675 | 178 |
| Q52 | Pivot 0.1.2 | 988 | 1,211 | 18 | 165 |
| Q52 | Polars 2.2.0 | 1,484 | 1,656 | 759 | 178 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,640 | 2,146 | 1,647 | 166 |
| Q52 | DuckDB 2.0.1 | 1,476 | 2,353 | 666 | 167 |
| Q52 | ClickHouse 26.12.11.7 | 1,675 | 2,692 | 274 | 259 |
| Q53 | iceblood 0.4.1 | 533 | 811 | 77 | 144 |
| Q53 | iceblood 0.4.1, no data cache | 570 | 839 | 301 | 145 |
| Q53 | DuckDB 2.0.1, Parquet files | 734 | 1,357 | 311 | 145 |
| Q53 | Lakeserve 0.2.1 | 928 | 1,584 | 79 | 344 |
| Q53 | DataFusion 56.0.0, Parquet files | 544 | 1,223 | 566 | 156 |
| Q53 | Polars 2.2.0 | 1,421 | 1,593 | 771 | 156 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,434 | 2,083 | 1,376 | 144 |
| Q53 | DuckDB 2.0.1 | 1,837 | 2,899 | 855 | 145 |
| Q53 | ClickHouse 26.12.11.7 | 1,924 | 3,471 | 336 | 303 |
| Q54 | iceblood 0.4.1 | 707 | 1,271 | 80 | 181 |
| Q54 | iceblood 0.4.1, no data cache | 814 | 1,411 | 590 | 132 |
| Q54 | DuckDB 2.0.1, Parquet files | 1,925 | 3,076 | 780 | 188 |
| Q54 | Lakeserve 0.2.1 | 1,868 | 3,014 | 110 | 409 |
| Q54 | DataFusion 56.0.0, Parquet files | 1,507 | 2,806 | 1,349 | 188 |
| Q54 | Pivot 0.1.2 | 2,203 | 2,841 | 57 | 184 |
| Q54 | Polars 2.2.0 | 1,756 | 1,926 | 1,441 | 188 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,573 | 3,901 | 2,402 | 150 |
| Q54 | DuckDB 2.0.1 | 3,812 | 6,039 | 1,914 | 188 |
| Q54 | ClickHouse 26.12.11.7 | 3,492 | 6,215 | 853 | 446 |
| Q55 | iceblood 0.4.1 | 618 | 823 | 76 | 172 |
| Q55 | iceblood 0.4.1, no data cache | 487 | 753 | 359 | 168 |
| Q55 | DuckDB 2.0.1, Parquet files | 648 | 1,111 | 246 | 167 |
| Q55 | Lakeserve 0.2.1 | 928 | 1,461 | 54 | 324 |
| Q55 | DataFusion 56.0.0, Parquet files | 709 | 1,214 | 706 | 178 |
| Q55 | Pivot 0.1.2 | 1,064 | 1,320 | 18 | 165 |
| Q55 | Polars 2.2.0 | 1,598 | 1,768 | 700 | 178 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,586 | 2,225 | 1,412 | 166 |
| Q55 | DuckDB 2.0.1 | 1,698 | 2,538 | 645 | 167 |
| Q55 | ClickHouse 26.12.11.7 | 1,739 | 2,857 | 262 | 259 |
| Q56 | iceblood 0.4.1 | 673 | 1,107 | 81 | 298 |
| Q56 | iceblood 0.4.1, no data cache | 603 | 1,080 | 467 | 262 |
| Q56 | DuckDB 2.0.1, Parquet files | 1,652 | 2,587 | 1,073 | 321 |
| Q56 | Lakeserve 0.2.1 | 1,052 | 2,059 | 110 | 668 |
| Q56 | DataFusion 56.0.0, Parquet files | 854 | 1,814 | 731 | 345 |
| Q56 | Polars 2.2.0 | 2,727 | 2,898 | 1,997 | 343 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,784 | 2,976 | 1,775 | 239 |
| Q56 | DuckDB 2.0.1 | 3,481 | 5,088 | 1,984 | 321 |
| Q56 | ClickHouse 26.12.11.7 | 3,163 | 5,223 | 1,311 | 643 |
| Q57 | iceblood 0.4.1 | 553 | 843 | 79 | 70 |
| Q57 | iceblood 0.4.1, no data cache | 449 | 720 | 308 | 70 |
| Q57 | DuckDB 2.0.1, Parquet files | 796 | 1,387 | 356 | 69 |
| Q57 | Lakeserve 0.2.1 | 823 | 1,468 | 141 | 235 |
| Q57 | DataFusion 56.0.0, Parquet files | 1,310 | 1,963 | 1,334 | 204 |
| Q57 | Polars 2.2.0 | 1,504 | 1,675 | 952 | 69 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,990 | 3,573 | 3,101 | 127 |
| Q57 | DuckDB 2.0.1 | 2,016 | 3,161 | 888 | 69 |
| Q58 | iceblood 0.4.1 | 681 | 1,026 | 80 | 273 |
| Q58 | iceblood 0.4.1, no data cache | 600 | 971 | 468 | 258 |
| Q58 | DuckDB 2.0.1, Parquet files | 1,786 | 2,462 | 1,050 | 289 |
| Q58 | Lakeserve 0.2.1 | 1,430 | 2,220 | 134 | 555 |
| Q58 | DataFusion 56.0.0, Parquet files | 1,222 | 2,040 | 1,050 | 302 |
| Q58 | Pivot 0.1.2 | 1,878 | 2,255 | 57 | 286 |
| Q58 | Polars 2.2.0 | 1,925 | 2,096 | 1,422 | 301 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,985 | 2,849 | 2,029 | 217 |
| Q58 | DuckDB 2.0.1 | 2,988 | 4,376 | 1,775 | 290 |
| Q58 | ClickHouse 26.12.11.7 | 3,548 | 5,258 | 1,279 | 414 |
| Q59 | iceblood 0.4.1 | 491 | 710 | 77 | 72 |
| Q59 | iceblood 0.4.1, no data cache | 465 | 724 | 285 | 71 |
| Q59 | DuckDB 2.0.1, Parquet files | 788 | 1,222 | 543 | 73 |
| Q59 | Lakeserve 0.2.1 | 965 | 1,506 | 151 | 271 |
| Q59 | DataFusion 56.0.0, Parquet files | 1,460 | 1,948 | 1,339 | 142 |
| Q59 | Pivot 0.1.2 | 1,034 | 1,281 | 295 | 71 |
| Q59 | Polars 2.2.0 | 1,709 | 1,888 | 1,385 | 73 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,470 | 3,010 | 2,655 | 142 |
| Q59 | DuckDB 2.0.1 | 1,676 | 2,513 | 944 | 73 |
| Q59 | ClickHouse 26.12.11.7 | 1,920 | 2,886 | 703 | 210 |
| Q60 | iceblood 0.4.1 | 585 | 1,153 | 81 | 299 |
| Q60 | iceblood 0.4.1, no data cache | 807 | 1,235 | 539 | 273 |
| Q60 | DuckDB 2.0.1, Parquet files | 1,628 | 2,465 | 1,128 | 306 |
| Q60 | Lakeserve 0.2.1 | 1,060 | 2,028 | 115 | 653 |
| Q60 | DataFusion 56.0.0, Parquet files | 789 | 1,750 | 663 | 330 |
| Q60 | Pivot 0.1.2 | 1,630 | 2,076 | 67 | 303 |
| Q60 | Polars 2.2.0 | 2,174 | 2,346 | 1,824 | 328 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,735 | 2,792 | 1,727 | 240 |
| Q60 | DuckDB 2.0.1 | 3,508 | 5,228 | 1,991 | 306 |
| Q60 | ClickHouse 26.12.11.7 | 3,341 | 5,725 | 1,183 | 647 |
| Q61 | iceblood 0.4.1 | 702 | 1,226 | 78 | 227 |
| Q61 | iceblood 0.4.1, no data cache | 633 | 1,153 | 463 | 226 |
| Q61 | DuckDB 2.0.1, Parquet files | 2,120 | 3,070 | 1,016 | 225 |
| Q61 | Lakeserve 0.2.1 | 1,274 | 2,510 | 154 | 423 |
| Q61 | DataFusion 56.0.0, Parquet files | 894 | 2,047 | 944 | 446 |
| Q61 | Polars 2.2.0 | 1,465 | 1,640 | 648 | 242 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,504 | 3,540 | 2,453 | 411 |
| Q61 | DuckDB 2.0.1 | 3,872 | 5,802 | 2,052 | 225 |
| Q61 | ClickHouse 26.12.11.7 | 3,538 | 5,851 | 1,089 | 365 |
| Q62 | iceblood 0.4.1 | 438 | 818 | 78 | 27 |
| Q62 | iceblood 0.4.1, no data cache | 343 | 693 | 256 | 26 |
| Q62 | DuckDB 2.0.1, Parquet files | 554 | 1,446 | 354 | 26 |
| Q62 | Lakeserve 0.2.1 | 499 | 1,283 | 68 | 72 |
| Q62 | DataFusion 56.0.0, Parquet files | 482 | 1,367 | 476 | 29 |
| Q62 | Pivot 0.1.2 | 1,022 | 1,414 | 43 | 26 |
| Q62 | Polars 2.2.0 | 1,144 | 1,318 | 412 | 29 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 868 | 1,639 | 863 | 26 |
| Q62 | DuckDB 2.0.1 | 2,098 | 3,509 | 1,071 | 27 |
| Q62 | ClickHouse 26.12.11.7 | 1,854 | 3,610 | 429 | 51 |
| Q63 | iceblood 0.4.1 | 536 | 827 | 73 | 144 |
| Q63 | iceblood 0.4.1, no data cache | 578 | 904 | 184 | 143 |
| Q63 | DuckDB 2.0.1, Parquet files | 738 | 1,310 | 317 | 145 |
| Q63 | Lakeserve 0.2.1 | 877 | 1,492 | 75 | 346 |
| Q63 | DataFusion 56.0.0, Parquet files | 593 | 1,306 | 524 | 156 |
| Q63 | Polars 2.2.0 | 1,411 | 1,585 | 651 | 156 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,406 | 2,091 | 1,269 | 144 |
| Q63 | DuckDB 2.0.1 | 2,021 | 3,098 | 893 | 145 |
| Q63 | ClickHouse 26.12.11.7 | 1,859 | 3,271 | 339 | 303 |
| Q64 | iceblood 0.4.1 | 1,017 | 1,960 | 88 | 459 |
| Q64 | iceblood 0.4.1, no data cache | 1,003 | 2,037 | 817 | 459 |
| Q64 | DuckDB 2.0.1, Parquet files | 2,677 | 4,603 | 1,460 | 458 |
| Q64 | Lakeserve 0.2.1 | 2,157 | 4,032 | 421 | 793 |
| Q64 | DataFusion 56.0.0, Parquet files | 4,897 | 6,911 | 4,146 | 1,034 |
| Q64 | Pivot 0.1.2 | 3,344 | 4,280 | 105 | 455 |
| Q64 | Polars 2.2.0 | 3,466 | 3,638 | 2,153 | 521 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,572 | 11,583 | 9,699 | 921 |
| Q64 | DuckDB 2.0.1 | 6,094 | 9,786 | 3,297 | 458 |
| Q64 | ClickHouse 26.12.11.7 | 7,506 | 11,800 | 3,010 | 667 |
| Q65 | iceblood 0.4.1 | 717 | 991 | 78 | 147 |
| Q65 | iceblood 0.4.1, no data cache | 682 | 999 | 463 | 146 |
| Q65 | DuckDB 2.0.1, Parquet files | 865 | 1,494 | 590 | 148 |
| Q65 | Lakeserve 0.2.1 | 1,034 | 1,654 | 225 | 344 |
| Q65 | DataFusion 56.0.0, Parquet files | 1,056 | 1,906 | 1,074 | 312 |
| Q65 | Pivot 0.1.2 | 1,284 | 1,627 | 183 | 146 |
| Q65 | Polars 2.2.0 | 1,285 | 1,458 | 560 | 159 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,300 | 2,973 | 2,075 | 288 |
| Q65 | DuckDB 2.0.1 | 2,158 | 3,243 | 1,141 | 148 |
| Q65 | ClickHouse 26.12.11.7 | 2,016 | 3,532 | 608 | 304 |
| Q66 | iceblood 0.4.1 | 518 | 943 | 82 | 177 |
| Q66 | iceblood 0.4.1, no data cache | 488 | 917 | 390 | 175 |
| Q66 | DuckDB 2.0.1, Parquet files | 1,285 | 2,129 | 723 | 177 |
| Q66 | Lakeserve 0.2.1 | 851 | 1,806 | 121 | 436 |
| Q66 | DataFusion 56.0.0, Parquet files | 578 | 1,556 | 695 | 183 |
| Q66 | Polars 2.2.0 | 1,634 | 1,812 | 945 | 183 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,469 | 2,326 | 1,354 | 157 |
| Q66 | DuckDB 2.0.1 | 2,981 | 4,570 | 1,508 | 177 |
| Q67 | iceblood 0.4.1 | 637 | 966 | 99 | 171 |
| Q67 | iceblood 0.4.1, no data cache | 619 | 972 | 364 | 170 |
| Q67 | DuckDB 2.0.1, Parquet files | 1,442 | 2,034 | 1,006 | 172 |
| Q67 | Lakeserve 0.2.1 | 1,339 | 1,944 | 401 | 413 |
| Q67 | DataFusion 56.0.0, Parquet files | 1,815 | 2,415 | 1,848 | 189 |
| Q67 | Polars 2.2.0 | 1,858 | 2,038 | 1,065 | 189 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,855 | 3,483 | 2,882 | 170 |
| Q67 | DuckDB 2.0.1 | 2,597 | 3,592 | 1,566 | 172 |
| Q67 | ClickHouse 26.12.11.7 | 5,729 | 7,098 | 4,123 | 444 |
| Q68 | iceblood 0.4.1 | 689 | 1,139 | 79 | 307 |
| Q68 | iceblood 0.4.1, no data cache | 649 | 1,040 | 453 | 309 |
| Q68 | DuckDB 2.0.1, Parquet files | 1,280 | 2,099 | 585 | 306 |
| Q68 | Lakeserve 0.2.1 | 1,220 | 2,100 | 145 | 643 |
| Q68 | DataFusion 56.0.0, Parquet files | 901 | 1,853 | 910 | 328 |
| Q68 | Pivot 0.1.2 | 1,491 | 1,973 | 64 | 303 |
| Q68 | Polars 2.2.0 | 2,065 | 2,237 | 1,024 | 328 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,631 | 3,691 | 2,622 | 304 |
| Q68 | DuckDB 2.0.1 | 2,821 | 4,327 | 1,359 | 306 |
| Q68 | ClickHouse 26.12.11.7 | 2,933 | 4,922 | 584 | 614 |
| Q69 | iceblood 0.4.1 | 522 | 1,009 | 75 | 57 |
| Q69 | iceblood 0.4.1, no data cache | 575 | 1,142 | 462 | 52 |
| Q69 | DuckDB 2.0.1, Parquet files | 1,454 | 2,494 | 701 | 53 |
| Q69 | Lakeserve 0.2.1 | 1,613 | 2,620 | 122 | 281 |
| Q69 | DataFusion 56.0.0, Parquet files | 877 | 1,996 | 983 | 56 |
| Q69 | Pivot 0.1.2 | 1,883 | 2,478 | 41 | 50 |
| Q69 | Polars 2.2.0 | 1,985 | 2,157 | 1,083 | 55 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,999 | 3,119 | 1,966 | 45 |
| Q69 | DuckDB 2.0.1 | 3,659 | 5,437 | 1,626 | 54 |
| Q69 | ClickHouse 26.12.11.7 | 3,280 | 5,607 | 712 | 322 |
| Q70 | iceblood 0.4.1 | 446 | 670 | 74 | 103 |
| Q70 | iceblood 0.4.1, no data cache | 496 | 698 | 258 | 101 |
| Q70 | DuckDB 2.0.1, Parquet files | 780 | 1,336 | 495 | 103 |
| Q70 | Lakeserve 0.2.1 | 855 | 1,331 | 137 | 245 |
| Q70 | DataFusion 56.0.0, Parquet files | 1,284 | 1,800 | 1,045 | 203 |
| Q70 | Polars 2.2.0 | 1,604 | 1,778 | 869 | 205 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,121 | 2,613 | 2,237 | 202 |
| Q70 | DuckDB 2.0.1 | 1,828 | 2,591 | 920 | 103 |
| Q70 | ClickHouse 26.12.11.7 | 1,717 | 2,734 | 497 | 208 |
| Q71 | iceblood 0.4.1 | 625 | 1,135 | 80 | 314 |
| Q71 | iceblood 0.4.1, no data cache | 763 | 1,179 | 440 | 309 |
| Q71 | DuckDB 2.0.1, Parquet files | 1,342 | 2,165 | 618 | 311 |
| Q71 | Lakeserve 0.2.1 | 951 | 1,903 | 104 | 571 |
| Q71 | DataFusion 56.0.0, Parquet files | 774 | 1,758 | 659 | 318 |
| Q71 | Pivot 0.1.2 | 1,461 | 1,916 | 64 | 308 |
| Q71 | Polars 2.2.0 | 2,453 | 2,623 | 1,419 | 317 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,648 | 2,623 | 1,730 | 241 |
| Q71 | DuckDB 2.0.1 | 2,718 | 4,397 | 1,406 | 311 |
| Q71 | ClickHouse 26.12.11.7 | 2,464 | 4,466 | 670 | 427 |
| Q72 | iceblood 0.4.1 | 832 | 1,456 | 90 | 218 |
| Q72 | iceblood 0.4.1, no data cache | 708 | 1,339 | 445 | 214 |
| Q72 | DuckDB 2.0.1, Parquet files | 1,732 | 2,966 | 960 | 217 |
| Q72 | Lakeserve 0.2.1 | 1,370 | 2,664 | 162 | 349 |
| Q72 | DataFusion 56.0.0, Parquet files | 159,813 | 161,331 | 162,794 | 391 |
| Q72 | Pivot 0.1.2 | 3,109 | 3,798 | 715 | 370 |
| Q72 | Polars 2.2.0 | 2,017 | 2,191 | 1,186 | 237 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,022 | 6,557 | 4,717 | 393 |
| Q72 | DuckDB 2.0.1 | 4,296 | 6,793 | 2,188 | 218 |
| Q72 | ClickHouse 26.12.11.7 | 8,633 | 11,836 | 4,102 | 300 |
| Q73 | iceblood 0.4.1 | 433 | 769 | 76 | 54 |
| Q73 | iceblood 0.4.1, no data cache | 408 | 745 | 251 | 52 |
| Q73 | DuckDB 2.0.1, Parquet files | 900 | 1,579 | 386 | 54 |
| Q73 | Lakeserve 0.2.1 | 938 | 1,681 | 81 | 262 |
| Q73 | DataFusion 56.0.0, Parquet files | 664 | 1,496 | 599 | 92 |
| Q73 | Pivot 0.1.2 | 1,234 | 1,643 | 32 | 52 |
| Q73 | Polars 2.2.0 | 1,517 | 1,690 | 775 | 92 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,137 | 2,908 | 2,204 | 53 |
| Q73 | DuckDB 2.0.1 | 2,454 | 3,816 | 1,115 | 54 |
| Q73 | ClickHouse 26.12.11.7 | 1,921 | 3,554 | 396 | 249 |
| Q74 | iceblood 0.4.1 | 685 | 959 | 94 | 142 |
| Q74 | iceblood 0.4.1, no data cache | 597 | 910 | 374 | 140 |
| Q74 | DuckDB 2.0.1, Parquet files | 1,093 | 1,704 | 623 | 142 |
| Q74 | Lakeserve 0.2.1 | 1,258 | 1,896 | 281 | 411 |
| Q74 | DataFusion 56.0.0, Parquet files | 2,100 | 2,787 | 2,048 | 285 |
| Q74 | Pivot 0.1.2 | 1,220 | 1,555 | 198 | 139 |
| Q74 | Polars 2.2.0 | 1,712 | 1,886 | 1,189 | 145 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,191 | 4,952 | 4,075 | 284 |
| Q74 | DuckDB 2.0.1 | 2,155 | 3,238 | 1,178 | 142 |
| Q74 | ClickHouse 26.12.11.7 | 3,640 | 5,050 | 2,012 | 373 |
| Q75 | iceblood 0.4.1 | 970 | 1,556 | 95 | 392 |
| Q75 | iceblood 0.4.1, no data cache | 878 | 1,489 | 621 | 390 |
| Q75 | DuckDB 2.0.1, Parquet files | 2,509 | 3,699 | 1,120 | 392 |
| Q75 | Lakeserve 0.2.1 | 1,376 | 2,561 | 294 | 845 |
| Q75 | DataFusion 56.0.0, Parquet files | 1,615 | 2,952 | 1,624 | 838 |
| Q75 | Pivot 0.1.2 | 2,136 | 2,891 | 114 | 389 |
| Q75 | Polars 2.2.0 | 2,943 | 3,115 | 2,281 | 423 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,972 | 4,303 | 3,048 | 727 |
| Q75 | DuckDB 2.0.1 | 4,199 | 6,486 | 2,235 | 392 |
| Q76 | iceblood 0.4.1 | 581 | 1,040 | 77 | 309 |
| Q76 | iceblood 0.4.1, no data cache | 639 | 1,099 | 430 | 308 |
| Q76 | DuckDB 2.0.1, Parquet files | 1,291 | 2,279 | 718 | 310 |
| Q76 | Lakeserve 0.2.1 | 884 | 1,855 | 111 | 728 |
| Q76 | DataFusion 56.0.0, Parquet files | 551 | 1,543 | 698 | 322 |
| Q76 | Pivot 0.1.2 | 1,395 | 1,908 | 50 | 306 |
| Q76 | Polars 2.2.0 | 1,364 | 1,544 | 617 | 321 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,275 | 2,227 | 1,245 | 310 |
| Q76 | DuckDB 2.0.1 | 2,723 | 4,484 | 1,448 | 310 |
| Q76 | ClickHouse 26.12.11.7 | 2,260 | 4,409 | 730 | 613 |
| Q77 | iceblood 0.4.1 | 670 | 1,316 | 86 | 376 |
| Q77 | iceblood 0.4.1, no data cache | 660 | 1,356 | 439 | 367 |
| Q77 | DuckDB 2.0.1, Parquet files | 2,245 | 3,528 | 1,147 | 376 |
| Q77 | Lakeserve 0.2.1 | 1,293 | 2,667 | 140 | 784 |
| Q77 | DataFusion 56.0.0, Parquet files | 840 | 2,368 | 871 | 377 |
| Q77 | Polars 2.2.0 | 2,936 | 3,112 | 2,048 | 379 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,848 | 3,326 | 1,695 | 286 |
| Q77 | DuckDB 2.0.1 | 4,340 | 6,934 | 2,468 | 376 |
| Q77 | ClickHouse 26.12.11.7 | 3,770 | 7,074 | 1,258 | 652 |
| Q78 | iceblood 0.4.1 | 970 | 1,493 | 102 | 452 |
| Q78 | iceblood 0.4.1, no data cache | 1,079 | 1,572 | 822 | 450 |
| Q78 | DuckDB 2.0.1, Parquet files | 1,836 | 2,875 | 997 | 448 |
| Q78 | Lakeserve 0.2.1 | 2,028 | 3,205 | 366 | 891 |
| Q78 | DataFusion 56.0.0, Parquet files | 1,905 | 3,052 | 1,978 | 477 |
| Q78 | Pivot 0.1.2 | 2,611 | 3,205 | 317 | 444 |
| Q78 | Polars 2.2.0 | 2,290 | 2,464 | 1,488 | 476 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,770 | 3,955 | 2,685 | 436 |
| Q78 | DuckDB 2.0.1 | 3,235 | 5,197 | 1,898 | 448 |
| Q78 | ClickHouse 26.12.11.7 | 4,898 | 7,202 | 985 | 818 |
| Q79 | iceblood 0.4.1 | 579 | 1,029 | 87 | 189 |
| Q79 | iceblood 0.4.1, no data cache | 548 | 949 | 404 | 187 |
| Q79 | DuckDB 2.0.1, Parquet files | 936 | 1,722 | 481 | 189 |
| Q79 | Lakeserve 0.2.1 | 1,132 | 2,011 | 133 | 464 |
| Q79 | DataFusion 56.0.0, Parquet files | 698 | 1,492 | 659 | 211 |
| Q79 | Pivot 0.1.2 | 1,364 | 1,811 | 67 | 187 |
| Q79 | Polars 2.2.0 | 1,725 | 1,895 | 940 | 212 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,262 | 3,076 | 2,238 | 193 |
| Q79 | DuckDB 2.0.1 | 2,503 | 3,900 | 1,180 | 189 |
| Q79 | ClickHouse 26.12.11.7 | 2,402 | 4,376 | 451 | 433 |
| Q80 | iceblood 0.4.1 | 920 | 1,823 | 95 | 608 |
| Q80 | iceblood 0.4.1, no data cache | 881 | 1,757 | 613 | 605 |
| Q80 | DuckDB 2.0.1, Parquet files | 2,158 | 4,084 | 1,385 | 601 |
| Q80 | Lakeserve 0.2.1 | 1,285 | 3,234 | 220 | 1,066 |
| Q80 | DataFusion 56.0.0, Parquet files | 1,039 | 3,012 | 1,155 | 642 |
| Q80 | Polars 2.2.0 | 3,088 | 3,259 | 2,145 | 643 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,270 | 4,105 | 2,098 | 458 |
| Q80 | DuckDB 2.0.1 | 5,312 | 8,708 | 3,086 | 602 |
| Q80 | ClickHouse 26.12.11.7 | 4,695 | 8,876 | 1,434 | 955 |
| Q81 | iceblood 0.4.1 | 387 | 685 | 77 | 24 |
| Q81 | iceblood 0.4.1, no data cache | 451 | 713 | 241 | 24 |
| Q81 | DuckDB 2.0.1, Parquet files | 926 | 1,513 | 506 | 24 |
| Q81 | Lakeserve 0.2.1 | 926 | 1,597 | 134 | 53 |
| Q81 | DataFusion 56.0.0, Parquet files | 800 | 1,427 | 651 | 42 |
| Q81 | Pivot 0.1.2 | 1,077 | 1,431 | 18 | 23 |
| Q81 | Polars 2.2.0 | 1,731 | 1,906 | 1,126 | 25 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,687 | 2,352 | 1,672 | 34 |
| Q81 | DuckDB 2.0.1 | 2,140 | 3,221 | 1,003 | 24 |
| Q81 | ClickHouse 26.12.11.7 | 2,206 | 3,616 | 671 | 40 |
| Q82 | iceblood 0.4.1 | 585 | 884 | 79 | 124 |
| Q82 | iceblood 0.4.1, no data cache | 620 | 900 | 391 | 122 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,080 | 1,758 | 310 | 125 |
| Q82 | Lakeserve 0.2.1 | 1,034 | 1,696 | 57 | 217 |
| Q82 | DataFusion 56.0.0, Parquet files | 1,291 | 1,912 | 1,100 | 124 |
| Q82 | Pivot 0.1.2 | 1,503 | 1,945 | 71 | 121 |
| Q82 | Polars 2.2.0 | 1,776 | 1,947 | 862 | 124 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,297 | 3,027 | 2,328 | 105 |
| Q82 | DuckDB 2.0.1 | 2,496 | 3,616 | 864 | 126 |
| Q82 | ClickHouse 26.12.11.7 | 2,028 | 3,630 | 326 | 184 |
| Q83 | iceblood 0.4.1 | 394 | 779 | 83 | 27 |
| Q83 | iceblood 0.4.1, no data cache | 375 | 741 | 263 | 29 |
| Q83 | DuckDB 2.0.1, Parquet files | 1,387 | 2,082 | 1,046 | 26 |
| Q83 | Lakeserve 0.2.1 | 647 | 1,452 | 61 | 62 |
| Q83 | DataFusion 56.0.0, Parquet files | 864 | 1,672 | 796 | 29 |
| Q83 | Pivot 0.1.2 | 1,457 | 1,889 | 20 | 26 |
| Q83 | Polars 2.2.0 | 1,611 | 1,786 | 1,113 | 28 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,821 | 2,658 | 1,755 | 29 |
| Q83 | DuckDB 2.0.1 | 3,151 | 4,519 | 1,678 | 26 |
| Q83 | ClickHouse 26.12.11.7 | 3,268 | 5,043 | 1,127 | 53 |
| Q84 | iceblood 0.4.1 | 364 | 823 | 86 | 22 |
| Q84 | iceblood 0.4.1, no data cache | 387 | 842 | 219 | 21 |
| Q84 | DuckDB 2.0.1, Parquet files | 798 | 1,638 | 456 | 19 |
| Q84 | Lakeserve 0.2.1 | 722 | 1,603 | 56 | 33 |
| Q84 | DataFusion 56.0.0, Parquet files | 608 | 1,516 | 688 | 20 |
| Q84 | Polars 2.2.0 | 1,354 | 1,529 | 576 | 20 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 928 | 1,957 | 910 | 20 |
| Q84 | DuckDB 2.0.1 | 2,715 | 4,301 | 1,340 | 19 |
| Q84 | ClickHouse 26.12.11.7 | 2,411 | 4,580 | 454 | 29 |
| Q85 | iceblood 0.4.1 | 580 | 1,086 | 76 | 94 |
| Q85 | iceblood 0.4.1, no data cache | 525 | 1,055 | 390 | 92 |
| Q85 | DuckDB 2.0.1, Parquet files | 1,161 | 2,168 | 629 | 91 |
| Q85 | Lakeserve 0.2.1 | 909 | 1,980 | 190 | 210 |
| Q85 | DataFusion 56.0.0, Parquet files | 1,161 | 2,262 | 1,445 | 94 |
| Q85 | Pivot 0.1.2 | 1,763 | 2,325 | 27 | 90 |
| Q85 | Polars 2.2.0 | 1,335 | 1,507 | 504 | 92 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,926 | 2,983 | 1,870 | 93 |
| Q85 | DuckDB 2.0.1 | 3,278 | 5,310 | 1,585 | 91 |
| Q85 | ClickHouse 26.12.11.7 | 3,465 | 6,038 | 719 | 210 |
| Q86 | iceblood 0.4.1 | 436 | 659 | 92 | 44 |
| Q86 | iceblood 0.4.1, no data cache | 436 | 667 | 208 | 43 |
| Q86 | DuckDB 2.0.1, Parquet files | 512 | 950 | 236 | 43 |
| Q86 | Lakeserve 0.2.1 | 556 | 1,067 | 44 | 100 |
| Q86 | DataFusion 56.0.0, Parquet files | 298 | 792 | 302 | 43 |
| Q86 | Polars 2.2.0 | 1,095 | 1,267 | 403 | 44 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 629 | 1,240 | 701 | 43 |
| Q86 | DuckDB 2.0.1 | 1,563 | 2,374 | 668 | 43 |
| Q86 | ClickHouse 26.12.11.7 | 1,303 | 2,385 | 256 | 83 |
| Q87 | iceblood 0.4.1 | 531 | 874 | 80 | 50 |
| Q87 | iceblood 0.4.1, no data cache | 460 | 884 | 288 | 47 |
| Q87 | DuckDB 2.0.1, Parquet files | 1,288 | 2,019 | 784 | 49 |
| Q87 | Lakeserve 0.2.1 | 1,068 | 1,966 | 167 | 285 |
| Q87 | DataFusion 56.0.0, Parquet files | 924 | 1,698 | 997 | 54 |
| Q87 | Polars 2.2.0 | 1,917 | 2,091 | 955 | 49 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,855 | 2,714 | 1,816 | 53 |
| Q87 | DuckDB 2.0.1 | 2,666 | 4,004 | 1,379 | 49 |
| Q87 | ClickHouse 26.12.11.7 | 2,673 | 4,396 | 817 | 270 |
| Q88 | iceblood 0.4.1 | 406 | 697 | 80 | 27 |
| Q88 | iceblood 0.4.1, no data cache | 407 | 687 | 146 | 26 |
| Q88 | DuckDB 2.0.1, Parquet files | 2,699 | 3,254 | 2,241 | 28 |
| Q88 | Lakeserve 0.2.1 | 727 | 1,427 | 236 | 196 |
| Q88 | DataFusion 56.0.0, Parquet files | 635 | 1,300 | 602 | 326 |
| Q88 | Polars 2.2.0 | 3,489 | 3,662 | 2,794 | 172 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,552 | 2,153 | 1,672 | 199 |
| Q88 | DuckDB 2.0.1 | 3,824 | 4,883 | 3,006 | 28 |
| Q88 | ClickHouse 26.12.11.7 | 3,543 | 4,879 | 2,577 | 192 |
| Q89 | iceblood 0.4.1 | 504 | 802 | 83 | 144 |
| Q89 | iceblood 0.4.1, no data cache | 477 | 819 | 202 | 145 |
| Q89 | DuckDB 2.0.1, Parquet files | 794 | 1,345 | 324 | 144 |
| Q89 | Lakeserve 0.2.1 | 1,018 | 1,689 | 80 | 344 |
| Q89 | DataFusion 56.0.0, Parquet files | 613 | 1,252 | 657 | 156 |
| Q89 | Polars 2.2.0 | 1,485 | 1,658 | 820 | 156 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,416 | 2,052 | 1,735 | 144 |
| Q89 | DuckDB 2.0.1 | 1,923 | 3,151 | 869 | 145 |
| Q89 | ClickHouse 26.12.11.7 | 1,873 | 3,272 | 343 | 303 |
| Q90 | iceblood 0.4.1 | 373 | 719 | 78 | 13 |
| Q90 | iceblood 0.4.1, no data cache | 310 | 639 | 192 | 12 |
| Q90 | DuckDB 2.0.1, Parquet files | 896 | 1,487 | 563 | 13 |
| Q90 | Lakeserve 0.2.1 | 647 | 1,354 | 39 | 56 |
| Q90 | DataFusion 56.0.0, Parquet files | 432 | 1,064 | 289 | 32 |
| Q90 | Polars 2.2.0 | 1,455 | 1,632 | 913 | 17 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 821 | 1,447 | 817 | 24 |
| Q90 | DuckDB 2.0.1 | 2,123 | 3,202 | 1,118 | 13 |
| Q90 | ClickHouse 26.12.11.7 | 1,698 | 3,084 | 567 | 38 |
| Q91 | iceblood 0.4.1 | 411 | 923 | 101 | 23 |
| Q91 | iceblood 0.4.1, no data cache | 369 | 954 | 191 | 21 |
| Q91 | DuckDB 2.0.1, Parquet files | 860 | 1,863 | 511 | 13 |
| Q91 | Lakeserve 0.2.1 | 886 | 1,974 | 56 | 26 |
| Q91 | DataFusion 56.0.0, Parquet files | 1,071 | 2,115 | 939 | 14 |
| Q91 | Pivot 0.1.2 | 1,746 | 2,397 | 10 | 16 |
| Q91 | Polars 2.2.0 | 1,323 | 1,497 | 560 | 17 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,657 | 2,700 | 1,480 | 14 |
| Q91 | DuckDB 2.0.1 | 3,163 | 5,187 | 1,492 | 13 |
| Q91 | ClickHouse 26.12.11.7 | 2,660 | 5,002 | 576 | 34 |
| Q92 | iceblood 0.4.1 | 391 | 654 | 76 | 49 |
| Q92 | iceblood 0.4.1, no data cache | 457 | 668 | 264 | 43 |
| Q92 | DuckDB 2.0.1, Parquet files | 1,028 | 1,464 | 369 | 49 |
| Q92 | Lakeserve 0.2.1 | 826 | 1,334 | 48 | 100 |
| Q92 | DataFusion 56.0.0, Parquet files | 622 | 1,199 | 556 | 85 |
| Q92 | Pivot 0.1.2 | 953 | 1,227 | 14 | 43 |
| Q92 | Polars 2.2.0 | 2,095 | 2,269 | 1,571 | 87 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,117 | 1,602 | 1,164 | 85 |
| Q92 | DuckDB 2.0.1 | 1,903 | 2,762 | 816 | 49 |
| Q92 | ClickHouse 26.12.11.7 | 1,587 | 2,675 | 388 | 84 |
| Q93 | iceblood 0.4.1 | 494 | 703 | 76 | 200 |
| Q93 | iceblood 0.4.1, no data cache | 545 | 767 | 398 | 197 |
| Q93 | DuckDB 2.0.1, Parquet files | 1,087 | 1,497 | 283 | 199 |
| Q93 | Lakeserve 0.2.1 | 1,115 | 1,605 | 89 | 414 |
| Q93 | DataFusion 56.0.0, Parquet files | 633 | 1,153 | 751 | 198 |
| Q93 | Pivot 0.1.2 | 907 | 1,170 | 42 | 197 |
| Q93 | Polars 2.2.0 | 1,654 | 1,829 | 748 | 198 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 818 | 1,314 | 949 | 198 |
| Q93 | DuckDB 2.0.1 | 1,866 | 2,774 | 690 | 199 |
| Q93 | ClickHouse 26.12.11.7 | 1,871 | 2,939 | 292 | 442 |
| Q94 | iceblood 0.4.1 | 424 | 827 | 79 | 75 |
| Q94 | iceblood 0.4.1, no data cache | 507 | 858 | 254 | 72 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,031 | 1,808 | 455 | 72 |
| Q94 | Lakeserve 0.2.1 | 791 | 1,606 | 69 | 164 |
| Q94 | DataFusion 56.0.0, Parquet files | 696 | 1,556 | 702 | 99 |
| Q94 | Polars 2.2.0 | 1,888 | 2,061 | 994 | 100 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,161 | 2,003 | 1,109 | 82 |
| Q94 | DuckDB 2.0.1 | 2,508 | 4,023 | 1,157 | 72 |
| Q94 | ClickHouse 26.12.11.7 | 2,484 | 4,246 | 499 | 155 |
| Q95 | iceblood 0.4.1 | 536 | 915 | 81 | 75 |
| Q95 | iceblood 0.4.1, no data cache | 501 | 942 | 385 | 72 |
| Q95 | DuckDB 2.0.1, Parquet files | 1,366 | 2,054 | 829 | 72 |
| Q95 | Lakeserve 0.2.1 | 907 | 1,689 | 98 | 166 |
| Q95 | DataFusion 56.0.0, Parquet files | 805 | 1,671 | 681 | 118 |
| Q95 | Polars 2.2.0 | 1,945 | 2,116 | 1,036 | 99 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,301 | 2,060 | 1,346 | 91 |
| Q95 | DuckDB 2.0.1 | 2,575 | 3,984 | 1,444 | 72 |
| Q95 | ClickHouse 26.12.11.7 | 3,167 | 4,919 | 1,087 | 153 |
| Q96 | iceblood 0.4.1 | 437 | 732 | 71 | 27 |
| Q96 | iceblood 0.4.1, no data cache | 313 | 617 | 228 | 26 |
| Q96 | DuckDB 2.0.1, Parquet files | 778 | 1,343 | 300 | 28 |
| Q96 | Lakeserve 0.2.1 | 714 | 1,346 | 42 | 193 |
| Q96 | DataFusion 56.0.0, Parquet files | 570 | 1,206 | 509 | 43 |
| Q96 | Pivot 0.1.2 | 904 | 1,231 | 23 | 26 |
| Q96 | Polars 2.2.0 | 1,241 | 1,416 | 627 | 51 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,402 | 2,097 | 1,417 | 27 |
| Q96 | DuckDB 2.0.1 | 1,875 | 3,009 | 860 | 28 |
| Q96 | ClickHouse 26.12.11.7 | 1,539 | 2,941 | 310 | 192 |
| Q97 | iceblood 0.4.1 | 505 | 725 | 77 | 146 |
| Q97 | iceblood 0.4.1, no data cache | 523 | 746 | 301 | 144 |
| Q97 | DuckDB 2.0.1, Parquet files | 927 | 1,374 | 381 | 147 |
| Q97 | Lakeserve 0.2.1 | 1,040 | 1,533 | 116 | 318 |
| Q97 | DataFusion 56.0.0, Parquet files | 723 | 1,248 | 755 | 157 |
| Q97 | Polars 2.2.0 | 1,616 | 1,790 | 794 | 157 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,333 | 1,887 | 1,276 | 141 |
| Q97 | DuckDB 2.0.1 | 1,557 | 2,351 | 770 | 147 |
| Q97 | ClickHouse 26.12.11.7 | 1,735 | 2,707 | 421 | 268 |
| Q98 | iceblood 0.4.1 | 575 | 780 | 69 | 170 |
| Q98 | iceblood 0.4.1, no data cache | 554 | 748 | 336 | 167 |
| Q98 | DuckDB 2.0.1, Parquet files | 809 | 1,216 | 274 | 170 |
| Q98 | Lakeserve 0.2.1 | 1,046 | 1,523 | 122 | 324 |
| Q98 | DataFusion 56.0.0, Parquet files | 693 | 1,220 | 680 | 181 |
| Q98 | Polars 2.2.0 | 1,535 | 1,711 | 723 | 181 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,284 | 1,789 | 1,179 | 170 |
| Q98 | DuckDB 2.0.1 | 1,624 | 2,361 | 665 | 170 |
| Q98 | ClickHouse 26.12.11.7 | 1,492 | 2,570 | 250 | 259 |
| Q99 | iceblood 0.4.1 | 419 | 792 | 82 | 38 |
| Q99 | iceblood 0.4.1, no data cache | 433 | 819 | 256 | 36 |
| Q99 | DuckDB 2.0.1, Parquet files | 657 | 1,375 | 379 | 34 |
| Q99 | Lakeserve 0.2.1 | 660 | 1,549 | 70 | 134 |
| Q99 | DataFusion 56.0.0, Parquet files | 602 | 1,404 | 605 | 46 |
| Q99 | Pivot 0.1.2 | 1,164 | 1,573 | 61 | 37 |
| Q99 | Polars 2.2.0 | 1,263 | 1,435 | 639 | 51 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,393 | 2,261 | 1,174 | 38 |
| Q99 | DuckDB 2.0.1 | 2,165 | 3,532 | 1,038 | 34 |
| Q99 | ClickHouse 26.12.11.7 | 1,893 | 3,610 | 405 | 124 |
