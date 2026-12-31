# TPC-DS SF10 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 7.0 to 18.8 Gbit/s over 256 connections, with a median of 67 to 77 ms to the first byte.

## Results

Geometric mean time per query (lower is better), over the 57 queries that every engine runs. Pivot 0.1.2 fails 41 of the 99 queries and ClickHouse 6 ([list](methodology.md#iceberg-on-r2)):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **668&nbsp;ms** | **23&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **678&nbsp;ms** | **349&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,078&nbsp;ms | 520&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,132&nbsp;ms | 1,138&nbsp;ms |
| Lakeserve 0.2.1 | 1,135&nbsp;ms | 105&nbsp;ms |
| Polars 2.2.0 | 1,403&nbsp;ms | 1,006&nbsp;ms |
| Pivot 0.1.2 | 1,448&nbsp;ms | 50&nbsp;ms |
| DuckDB 2.0.1 | 1,457&nbsp;ms | 101&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,164&nbsp;ms | 2,138&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,736&nbsp;ms | 695&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.61x | 22.27x | 1.59x | 1.49x |
| DataFusion 56.0.0, Parquet files | 1.69x | 48.78x | 1.67x | 3.26x |
| Lakeserve 0.2.1 | 1.70x | 4.48x | 1.68x | 0.30x |
| Polars 2.2.0 | 2.10x | 43.11x | 2.07x | 2.88x |
| Pivot 0.1.2 | 2.17x | 2.16x | 2.14x | 0.14x |
| DuckDB 2.0.1 | 2.18x | 4.32x | 2.15x | 0.29x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.24x | 91.64x | 3.19x | 6.13x |
| ClickHouse 26.12.12.6 | 4.09x | 29.79x | 4.04x | 1.99x |

Without Pivot, over the 93 queries that all others run:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **671&nbsp;ms** | **25&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **675&nbsp;ms** | **339&nbsp;ms** |
| DataFusion 56.0.0, Parquet files | 1,034&nbsp;ms | 1,037&nbsp;ms |
| Lakeserve 0.2.1 | 1,104&nbsp;ms | 111&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,131&nbsp;ms | 562&nbsp;ms |
| DuckDB 2.0.1 | 1,471&nbsp;ms | 108&nbsp;ms |
| Polars 2.2.0 | 1,480&nbsp;ms | 1,086&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 1,961&nbsp;ms | 1,942&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,773&nbsp;ms | 746&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DataFusion 56.0.0, Parquet files | 1.54x | 42.13x | 1.53x | 3.06x |
| Lakeserve 0.2.1 | 1.65x | 4.53x | 1.64x | 0.33x |
| DuckDB 2.0.1, Parquet files | 1.68x | 22.84x | 1.68x | 1.66x |
| DuckDB 2.0.1 | 2.19x | 4.40x | 2.18x | 0.32x |
| Polars 2.2.0 | 2.20x | 44.11x | 2.19x | 3.20x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.92x | 78.85x | 2.91x | 5.73x |
| ClickHouse 26.12.12.6 | 4.13x | 30.29x | 4.11x | 2.20x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpcds-sf10.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 80 of the 99 queries.** Faster than it: DuckDB on the Parquet files on Q42 (694 ms vs. 705 ms); DataFusion on 17 of 99; Lakeserve on Q23 (1,104 ms vs. 1,173 ms), Q49 (1,162 ms vs. 1,200 ms); DataFusion with filter pushdown on Q20 (549 ms vs. 628 ms). Without its data cache, iceblood is slower than DuckDB on the Parquet files on 2 of 99, DataFusion on 18 of 99, Lakeserve on 1 of 99, DataFusion with filter pushdown on 1 of 99.
- **Warm, iceblood has the lowest mean time**; Pivot's is 2.16x as long. Pivot is faster on 3 of the 58 queries that it runs: Q30 (15 ms vs. 20 ms), Q85 (27 ms vs. 38 ms), Q91 (9 ms vs. 13 ms). iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: over the 93 queries, it is 3.20x and 3.06x faster than these two. The others keep data between runs, and are then faster than iceblood: Lakeserve on 97 of 99, Pivot on 56 of 58, DuckDB on Iceberg on 94 of 99, DuckDB on the Parquet files on 12 of 99, ClickHouse on 6 of 93.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables, over the same 57 queries. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.2** | **673&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **682&nbsp;ms** |
| DuckDB 2.0.1 | 1,463&nbsp;ms |
| Polars 2.2.0 | 1,465&nbsp;ms |
| Lakeserve 0.2.1 | 1,594&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,825&nbsp;ms |
| Pivot 0.1.2 | 1,864&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 2,072&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3,048&nbsp;ms |
| ClickHouse 26.12.12.6 | 4,203&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 1.9x slower here by the geometric mean.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.2 and blood_sql read local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs, over the 57 queries that every engine runs:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.2 | 40.0&nbsp;s | 40.5&nbsp;s | 38.4&nbsp;s | 1.7&nbsp;s | 9.7 GB |
| iceblood 0.4.2, no data cache | 41.6&nbsp;s | 39.6&nbsp;s | 39.5&nbsp;s | 21.8&nbsp;s | 9.4 GB |
| DuckDB 2.0.1, Parquet files | 68.2&nbsp;s | 65.8&nbsp;s | 65.2&nbsp;s | 32.8&nbsp;s | 9.4 GB |
| DataFusion 56.0.0, Parquet files | 229.5&nbsp;s | 227.4&nbsp;s | 225.3&nbsp;s | 228.2&nbsp;s | 13.8 GB |
| Lakeserve 0.2.1 | 70.2&nbsp;s | 67.2&nbsp;s | 67.8&nbsp;s | 7.4&nbsp;s | 20.3 GB |
| Polars 2.2.0 | 85.9&nbsp;s | 83.0&nbsp;s | 85.4&nbsp;s | 63.3&nbsp;s | 10.5 GB |
| Pivot 0.1.2 | 89.7&nbsp;s | 89.9&nbsp;s | 87.5&nbsp;s | 4.8&nbsp;s | 9.6 GB |
| DuckDB 2.0.1 | 89.3&nbsp;s | 87.3&nbsp;s | 90.2&nbsp;s | 7.1&nbsp;s | 9.4 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 147.2&nbsp;s | 145.0&nbsp;s | 143.2&nbsp;s | 143.0&nbsp;s | 12.0 GB |
| ClickHouse 26.12.12.6 | 177.2&nbsp;s | 178.1&nbsp;s | 173.3&nbsp;s | 52.5&nbsp;s | 19.4 GB |

- **Totals** of DataFusion are dominated by Q72, which takes it 158 seconds with its default settings and 6 seconds with filter pushdown.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.2 | 520 | 524 | 15 | 27 |
| Q1 | iceblood 0.4.2, no data cache | 486 | 490 | 150 | 25 |
| Q1 | DuckDB 2.0.1, Parquet files | 602 | 1,193 | 352 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files | 710 | 1,337 | 728 | 47 |
| Q1 | Lakeserve 0.2.1 | 844 | 1,247 | 136 | 50 |
| Q1 | Polars 2.2.0 | 1,269 | 1,327 | 1,252 | 25 |
| Q1 | Pivot 0.1.2 | 975 | 1,319 | 41 | 24 |
| Q1 | DuckDB 2.0.1 | 1,189 | 1,194 | 99 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,657 | 2,321 | 1,615 | 47 |
| Q1 | ClickHouse 26.12.12.6 | 2,254 | 3,644 | 659 | 46 |
| Q2 | iceblood 0.4.2 | 514 | 518 | 17 | 74 |
| Q2 | iceblood 0.4.2, no data cache | 541 | 545 | 255 | 72 |
| Q2 | DuckDB 2.0.1, Parquet files | 689 | 1,153 | 428 | 71 |
| Q2 | DataFusion 56.0.0, Parquet files | 938 | 1,463 | 929 | 139 |
| Q2 | Lakeserve 0.2.1 | 782 | 1,069 | 82 | 189 |
| Q2 | Polars 2.2.0 | 1,324 | 1,385 | 1,306 | 71 |
| Q2 | Pivot 0.1.2 | 983 | 1,242 | 164 | 69 |
| Q2 | DuckDB 2.0.1 | 871 | 875 | 67 | 71 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,537 | 2,091 | 1,594 | 91 |
| Q2 | ClickHouse 26.12.12.6 | 1,536 | 2,541 | 672 | 142 |
| Q3 | iceblood 0.4.2 | 597 | 601 | 14 | 172 |
| Q3 | iceblood 0.4.2, no data cache | 751 | 755 | 371 | 168 |
| Q3 | DuckDB 2.0.1, Parquet files | 798 | 1,246 | 242 | 167 |
| Q3 | DataFusion 56.0.0, Parquet files | 626 | 1,204 | 671 | 178 |
| Q3 | Lakeserve 0.2.1 | 896 | 1,159 | 51 | 319 |
| Q3 | Polars 2.2.0 | 1,236 | 1,293 | 706 | 178 |
| Q3 | Pivot 0.1.2 | 1,055 | 1,354 | 15 | 165 |
| Q3 | DuckDB 2.0.1 | 1,089 | 1,093 | 53 | 167 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,248 | 1,813 | 1,482 | 166 |
| Q3 | ClickHouse 26.12.12.6 | 1,636 | 2,621 | 268 | 259 |
| Q4 | iceblood 0.4.2 | 889 | 894 | 152 | 624 |
| Q4 | iceblood 0.4.2, no data cache | 888 | 893 | 746 | 592 |
| Q4 | DuckDB 2.0.1, Parquet files | 1,717 | 2,593 | 943 | 620 |
| Q4 | DataFusion 56.0.0, Parquet files | 5,027 | 5,968 | 5,285 | 1,286 |
| Q4 | Lakeserve 0.2.1 | 2,429 | 2,913 | 590 | 974 |
| Q4 | Polars 2.2.0 | 3,161 | 3,219 | 2,834 | 647 |
| Q4 | Pivot 0.1.2 | 1,808 | 2,218 | 500 | 617 |
| Q4 | DuckDB 2.0.1 | 1,735 | 1,741 | 587 | 621 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 8,048 | 8,977 | 8,801 | 1,117 |
| Q4 | ClickHouse 26.12.12.6 | 7,979 | 9,509 | 4,740 | 902 |
| Q5 | iceblood 0.4.2 | 900 | 907 | 38 | 420 |
| Q5 | iceblood 0.4.2, no data cache | 1,016 | 1,023 | 585 | 399 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,582 | 3,064 | 1,017 | 417 |
| Q5 | DataFusion 56.0.0, Parquet files | 682 | 2,348 | 601 | 422 |
| Q5 | Lakeserve 0.2.1 | 1,027 | 2,043 | 130 | 858 |
| Q5 | Polars 2.2.0 | 1,930 | 1,993 | 1,701 | 424 |
| Q5 | DuckDB 2.0.1 | 2,031 | 2,042 | 142 | 417 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,262 | 2,832 | 1,242 | 311 |
| Q5 | ClickHouse 26.12.12.6 | 3,015 | 5,834 | 1,133 | 739 |
| Q6 | iceblood 0.4.2 | 647 | 651 | 18 | 111 |
| Q6 | iceblood 0.4.2, no data cache | 608 | 612 | 319 | 105 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,190 | 1,931 | 603 | 101 |
| Q6 | DataFusion 56.0.0, Parquet files | 1,049 | 1,939 | 1,052 | 114 |
| Q6 | Lakeserve 0.2.1 | 1,074 | 1,527 | 74 | 190 |
| Q6 | Polars 2.2.0 | 1,420 | 1,479 | 573 | 113 |
| Q6 | Pivot 0.1.2 | 1,633 | 2,052 | 38 | 100 |
| Q6 | DuckDB 2.0.1 | 1,476 | 1,482 | 115 | 102 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,081 | 3,027 | 2,125 | 102 |
| Q6 | ClickHouse 26.12.12.6 | 2,649 | 4,111 | 690 | 170 |
| Q7 | iceblood 0.4.2 | 702 | 707 | 22 | 316 |
| Q7 | iceblood 0.4.2, no data cache | 747 | 751 | 495 | 314 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,089 | 1,980 | 461 | 310 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,137 | 2,014 | 1,056 | 379 |
| Q7 | Lakeserve 0.2.1 | 1,349 | 1,873 | 105 | 570 |
| Q7 | Polars 2.2.0 | 1,781 | 1,842 | 1,082 | 379 |
| Q7 | Pivot 0.1.2 | 1,599 | 2,053 | 55 | 308 |
| Q7 | DuckDB 2.0.1 | 1,444 | 1,450 | 99 | 310 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,147 | 3,035 | 2,371 | 312 |
| Q7 | ClickHouse 26.12.12.6 | 2,499 | 4,001 | 503 | 509 |
| Q8 | iceblood 0.4.2 | 684 | 688 | 32 | 110 |
| Q8 | iceblood 0.4.2, no data cache | 716 | 720 | 477 | 107 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,091 | 1,865 | 521 | 106 |
| Q8 | DataFusion 56.0.0, Parquet files | 875 | 1,733 | 966 | 106 |
| Q8 | Lakeserve 0.2.1 | 1,196 | 1,656 | 91 | 262 |
| Q8 | Polars 2.2.0 | 966 | 1,025 | 577 | 106 |
| Q8 | DuckDB 2.0.1 | 1,747 | 1,753 | 101 | 106 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,015 | 2,890 | 2,113 | 106 |
| Q8 | ClickHouse 26.12.12.6 | 2,663 | 4,413 | 511 | 217 |
| Q9 | iceblood 0.4.2 | 623 | 625 | 53 | 146 |
| Q9 | iceblood 0.4.2, no data cache | 544 | 547 | 218 | 144 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,824 | 2,205 | 1,447 | 146 |
| Q9 | DataFusion 56.0.0, Parquet files | 766 | 1,142 | 986 | 982 |
| Q9 | Lakeserve 0.2.1 | 755 | 958 | 205 | 338 |
| Q9 | Polars 2.2.0 | 2,202 | 2,258 | 1,702 | 762 |
| Q9 | DuckDB 2.0.1 | 1,078 | 1,081 | 320 | 146 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 956 | 1,339 | 868 | 982 |
| Q9 | ClickHouse 26.12.12.6 | 3,180 | 3,806 | 1,645 | 278 |
| Q10 | iceblood 0.4.2 | 783 | 789 | 26 | 59 |
| Q10 | iceblood 0.4.2, no data cache | 764 | 770 | 588 | 54 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,652 | 2,765 | 718 | 54 |
| Q10 | DataFusion 56.0.0, Parquet files | 879 | 2,122 | 951 | 56 |
| Q10 | Lakeserve 0.2.1 | 1,859 | 2,505 | 118 | 259 |
| Q10 | Polars 2.2.0 | 1,702 | 1,763 | 1,350 | 57 |
| Q10 | DuckDB 2.0.1 | 2,460 | 2,468 | 110 | 54 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,990 | 3,258 | 2,020 | 46 |
| Q10 | ClickHouse 26.12.12.6 | 4,117 | 6,294 | 1,229 | 322 |
| Q11 | iceblood 0.4.2 | 761 | 765 | 118 | 215 |
| Q11 | iceblood 0.4.2, no data cache | 759 | 763 | 430 | 211 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,152 | 1,853 | 850 | 212 |
| Q11 | DataFusion 56.0.0, Parquet files | 3,021 | 3,901 | 2,704 | 445 |
| Q11 | Lakeserve 0.2.1 | 1,423 | 1,837 | 380 | 561 |
| Q11 | Polars 2.2.0 | 1,769 | 1,829 | 1,621 | 225 |
| Q11 | Pivot 0.1.2 | 1,666 | 2,043 | 321 | 209 |
| Q11 | DuckDB 2.0.1 | 1,475 | 1,480 | 451 | 212 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,820 | 5,561 | 4,805 | 443 |
| Q11 | ClickHouse 26.12.12.6 | 4,914 | 6,089 | 2,160 | 493 |
| Q12 | iceblood 0.4.2 | 543 | 546 | 9 | 50 |
| Q12 | iceblood 0.4.2, no data cache | 562 | 565 | 182 | 46 |
| Q12 | DuckDB 2.0.1, Parquet files | 628 | 1,108 | 258 | 47 |
| Q12 | DataFusion 56.0.0, Parquet files | 444 | 943 | 500 | 47 |
| Q12 | Lakeserve 0.2.1 | 944 | 1,264 | 45 | 100 |
| Q12 | Polars 2.2.0 | 971 | 1,028 | 703 | 47 |
| Q12 | Pivot 0.1.2 | 921 | 1,196 | 13 | 46 |
| Q12 | DuckDB 2.0.1 | 963 | 967 | 49 | 47 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 766 | 1,252 | 721 | 47 |
| Q12 | ClickHouse 26.12.12.6 | 1,408 | 2,355 | 258 | 84 |
| Q13 | iceblood 0.4.2 | 771 | 776 | 32 | 409 |
| Q13 | iceblood 0.4.2, no data cache | 784 | 788 | 505 | 411 |
| Q13 | DuckDB 2.0.1, Parquet files | 1,078 | 2,085 | 591 | 404 |
| Q13 | DataFusion 56.0.0, Parquet files | 1,448 | 2,542 | 1,326 | 421 |
| Q13 | Lakeserve 0.2.1 | 1,409 | 1,910 | 177 | 682 |
| Q13 | Polars 2.2.0 | 1,629 | 1,690 | 1,082 | 421 |
| Q13 | Pivot 0.1.2 | 1,740 | 2,260 | 65 | 402 |
| Q13 | DuckDB 2.0.1 | 1,599 | 1,606 | 175 | 404 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,553 | 4,655 | 3,519 | 401 |
| Q13 | ClickHouse 26.12.12.6 | 3,567 | 5,497 | 734 | 742 |
| Q14 | iceblood 0.4.2 | 1,385 | 1,391 | 121 | 295 |
| Q14 | iceblood 0.4.2, no data cache | 1,398 | 1,403 | 1,043 | 289 |
| Q14 | DuckDB 2.0.1, Parquet files | 2,648 | 3,624 | 2,259 | 288 |
| Q14 | DataFusion 56.0.0, Parquet files | 2,256 | 3,377 | 2,387 | 908 |
| Q14 | Lakeserve 0.2.1 | 1,787 | 2,406 | 521 | 687 |
| Q14 | Polars 2.2.0 | 4,650 | 4,711 | 4,329 | 627 |
| Q14 | DuckDB 2.0.1 | 1,789 | 1,796 | 422 | 287 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,511 | 5,574 | 4,497 | 791 |
| Q14 | ClickHouse 26.12.12.6 | 15,832 | 17,977 | 14,756 | 660 |
| Q15 | iceblood 0.4.2 | 577 | 581 | 15 | 52 |
| Q15 | iceblood 0.4.2, no data cache | 540 | 544 | 291 | 38 |
| Q15 | DuckDB 2.0.1, Parquet files | 856 | 1,564 | 372 | 47 |
| Q15 | DataFusion 56.0.0, Parquet files | 741 | 1,424 | 739 | 47 |
| Q15 | Lakeserve 0.2.1 | 875 | 1,311 | 42 | 96 |
| Q15 | Polars 2.2.0 | 994 | 1,052 | 549 | 47 |
| Q15 | Pivot 0.1.2 | 1,361 | 1,692 | 37 | 46 |
| Q15 | DuckDB 2.0.1 | 1,328 | 1,333 | 94 | 47 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,246 | 2,113 | 1,318 | 16 |
| Q15 | ClickHouse 26.12.12.6 | 1,992 | 3,252 | 373 | 121 |
| Q16 | iceblood 0.4.2 | 730 | 735 | 12 | 76 |
| Q16 | iceblood 0.4.2, no data cache | 637 | 641 | 299 | 76 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,199 | 1,980 | 497 | 72 |
| Q16 | DataFusion 56.0.0, Parquet files | 837 | 1,675 | 750 | 100 |
| Q16 | Lakeserve 0.2.1 | 940 | 1,485 | 67 | 290 |
| Q16 | Polars 2.2.0 | 1,819 | 1,879 | 1,251 | 152 |
| Q16 | DuckDB 2.0.1 | 1,659 | 1,665 | 65 | 72 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,833 | 2,848 | 1,846 | 77 |
| Q16 | ClickHouse 26.12.12.6 | 3,082 | 4,642 | 681 | 311 |
| Q17 | iceblood 0.4.2 | 1,094 | 1,099 | 38 | 240 |
| Q17 | iceblood 0.4.2, no data cache | 1,125 | 1,130 | 673 | 227 |
| Q17 | DuckDB 2.0.1, Parquet files | 2,074 | 3,284 | 745 | 166 |
| Q17 | DataFusion 56.0.0, Parquet files | 1,241 | 2,217 | 1,212 | 253 |
| Q17 | Lakeserve 0.2.1 | 1,761 | 2,398 | 171 | 519 |
| Q17 | Polars 2.2.0 | 2,087 | 2,147 | 1,929 | 254 |
| Q17 | DuckDB 2.0.1 | 2,930 | 2,937 | 123 | 166 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,120 | 4,141 | 3,390 | 187 |
| Q17 | ClickHouse 26.12.12.6 | 3,815 | 5,758 | 750 | 463 |
| Q18 | iceblood 0.4.2 | 663 | 669 | 30 | 214 |
| Q18 | iceblood 0.4.2, no data cache | 701 | 706 | 368 | 204 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,501 | 2,425 | 642 | 205 |
| Q18 | DataFusion 56.0.0, Parquet files | 827 | 1,915 | 794 | 209 |
| Q18 | Lakeserve 0.2.1 | 1,234 | 1,791 | 168 | 428 |
| Q18 | Polars 2.2.0 | 1,806 | 1,865 | 1,500 | 209 |
| Q18 | DuckDB 2.0.1 | 2,093 | 2,100 | 147 | 205 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,366 | 2,354 | 1,398 | 136 |
| Q18 | ClickHouse 26.12.12.6 | 3,634 | 5,370 | 659 | 361 |
| Q19 | iceblood 0.4.2 | 753 | 758 | 19 | 200 |
| Q19 | iceblood 0.4.2, no data cache | 745 | 750 | 325 | 196 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,227 | 2,169 | 507 | 192 |
| Q19 | DataFusion 56.0.0, Parquet files | 1,082 | 2,061 | 980 | 209 |
| Q19 | Lakeserve 0.2.1 | 1,408 | 2,011 | 97 | 393 |
| Q19 | Polars 2.2.0 | 1,297 | 1,358 | 795 | 209 |
| Q19 | Pivot 0.1.2 | 1,801 | 2,324 | 34 | 190 |
| Q19 | DuckDB 2.0.1 | 1,845 | 1,852 | 144 | 192 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,418 | 3,464 | 2,332 | 191 |
| Q19 | ClickHouse 26.12.12.6 | 2,838 | 4,702 | 522 | 332 |
| Q20 | iceblood 0.4.2 | 628 | 631 | 9 | 86 |
| Q20 | iceblood 0.4.2, no data cache | 811 | 814 | 232 | 83 |
| Q20 | DuckDB 2.0.1, Parquet files | 680 | 1,157 | 259 | 85 |
| Q20 | DataFusion 56.0.0, Parquet files | 554 | 1,069 | 540 | 85 |
| Q20 | Lakeserve 0.2.1 | 853 | 1,141 | 46 | 155 |
| Q20 | Polars 2.2.0 | 1,113 | 1,170 | 801 | 85 |
| Q20 | DuckDB 2.0.1 | 1,082 | 1,086 | 49 | 85 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 549 | 1,133 | 568 | 10 |
| Q20 | ClickHouse 26.12.12.6 | 1,498 | 2,482 | 278 | 52 |
| Q21 | iceblood 0.4.2 | 595 | 599 | 9 | 53 |
| Q21 | iceblood 0.4.2, no data cache | 536 | 540 | 215 | 48 |
| Q21 | DuckDB 2.0.1, Parquet files | 731 | 1,343 | 337 | 46 |
| Q21 | DataFusion 56.0.0, Parquet files | 1,356 | 2,030 | 1,253 | 46 |
| Q21 | Lakeserve 0.2.1 | 743 | 1,147 | 38 | 66 |
| Q21 | Polars 2.2.0 | 1,053 | 1,112 | 646 | 46 |
| Q21 | Pivot 0.1.2 | 1,265 | 1,630 | 18 | 45 |
| Q21 | DuckDB 2.0.1 | 1,129 | 1,134 | 38 | 46 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,055 | 2,801 | 2,067 | 23 |
| Q21 | ClickHouse 26.12.12.6 | 2,036 | 3,351 | 374 | 60 |
| Q22 | iceblood 0.4.2 | 705 | 708 | 33 | 105 |
| Q22 | iceblood 0.4.2, no data cache | 547 | 550 | 308 | 101 |
| Q22 | DuckDB 2.0.1, Parquet files | 937 | 1,400 | 478 | 97 |
| Q22 | DataFusion 56.0.0, Parquet files | 3,101 | 3,734 | 3,403 | 97 |
| Q22 | Lakeserve 0.2.1 | 784 | 1,090 | 174 | 113 |
| Q22 | Polars 2.2.0 | 1,673 | 1,731 | 1,205 | 98 |
| Q22 | DuckDB 2.0.1 | 1,086 | 1,090 | 278 | 98 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,520 | 5,121 | 4,413 | 83 |
| Q22 | ClickHouse 26.12.12.6 | 1,776 | 2,824 | 482 | 114 |
| Q23 | iceblood 0.4.2 | 1,173 | 1,178 | 136 | 328 |
| Q23 | iceblood 0.4.2, no data cache | 1,179 | 1,184 | 733 | 323 |
| Q23 | DuckDB 2.0.1, Parquet files | 2,471 | 3,335 | 1,346 | 324 |
| Q23 | DataFusion 56.0.0, Parquet files | 1,952 | 3,140 | 2,064 | 749 |
| Q23 | Lakeserve 0.2.1 | 1,104 | 1,617 | 463 | 676 |
| Q23 | Polars 2.2.0 | 3,244 | 3,304 | 2,672 | 450 |
| Q23 | DuckDB 2.0.1 | 2,285 | 2,292 | 647 | 325 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,006 | 4,220 | 3,018 | 643 |
| Q23 | ClickHouse 26.12.12.6 | 6,037 | 7,777 | 2,767 | 760 |
| Q24 | iceblood 0.4.2 | 899 | 904 | 25 | 215 |
| Q24 | iceblood 0.4.2, no data cache | 1,014 | 1,019 | 429 | 208 |
| Q24 | DuckDB 2.0.1, Parquet files | 1,166 | 2,113 | 573 | 205 |
| Q24 | DataFusion 56.0.0, Parquet files | 2,213 | 3,223 | 2,220 | 434 |
| Q24 | Lakeserve 0.2.1 | 1,356 | 1,935 | 189 | 447 |
| Q24 | Polars 2.2.0 | 1,227 | 1,287 | 743 | 219 |
| Q24 | Pivot 0.1.2 | 1,875 | 2,353 | 48 | 203 |
| Q24 | DuckDB 2.0.1 | 1,765 | 1,772 | 210 | 205 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,504 | 5,590 | 4,680 | 410 |
| Q24 | ClickHouse 26.12.12.6 | 4,021 | 5,860 | 1,098 | 387 |
| Q25 | iceblood 0.4.2 | 1,132 | 1,137 | 40 | 269 |
| Q25 | iceblood 0.4.2, no data cache | 984 | 989 | 653 | 268 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,017 | 2,825 | 655 | 206 |
| Q25 | DataFusion 56.0.0, Parquet files | 1,461 | 2,581 | 1,393 | 352 |
| Q25 | Lakeserve 0.2.1 | 1,943 | 2,473 | 175 | 634 |
| Q25 | Polars 2.2.0 | 2,264 | 2,324 | 2,122 | 352 |
| Q25 | Pivot 0.1.2 | 2,066 | 2,572 | 59 | 311 |
| Q25 | DuckDB 2.0.1 | 2,505 | 2,512 | 129 | 206 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,472 | 4,502 | 3,340 | 185 |
| Q25 | ClickHouse 26.12.12.6 | 4,502 | 6,289 | 773 | 556 |
| Q26 | iceblood 0.4.2 | 622 | 626 | 18 | 165 |
| Q26 | iceblood 0.4.2, no data cache | 658 | 662 | 390 | 160 |
| Q26 | DuckDB 2.0.1, Parquet files | 928 | 1,778 | 430 | 159 |
| Q26 | DataFusion 56.0.0, Parquet files | 873 | 1,682 | 942 | 165 |
| Q26 | Lakeserve 0.2.1 | 991 | 1,507 | 78 | 354 |
| Q26 | Polars 2.2.0 | 1,186 | 1,245 | 870 | 165 |
| Q26 | Pivot 0.1.2 | 1,534 | 1,981 | 33 | 157 |
| Q26 | DuckDB 2.0.1 | 1,328 | 1,334 | 60 | 159 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,632 | 2,444 | 1,555 | 141 |
| Q26 | ClickHouse 26.12.12.6 | 2,571 | 4,088 | 473 | 297 |
| Q27 | iceblood 0.4.2 | 764 | 768 | 32 | 288 |
| Q27 | iceblood 0.4.2, no data cache | 804 | 808 | 517 | 281 |
| Q27 | DuckDB 2.0.1, Parquet files | 1,143 | 1,903 | 447 | 281 |
| Q27 | DataFusion 56.0.0, Parquet files | 1,462 | 2,361 | 1,628 | 1,017 |
| Q27 | Lakeserve 0.2.1 | 1,195 | 1,701 | 185 | 577 |
| Q27 | Polars 2.2.0 | 1,750 | 1,808 | 1,112 | 341 |
| Q27 | Pivot 0.1.2 | 1,549 | 1,978 | 65 | 278 |
| Q27 | DuckDB 2.0.1 | 1,644 | 1,650 | 99 | 281 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,345 | 3,206 | 2,230 | 842 |
| Q27 | ClickHouse 26.12.12.6 | 3,280 | 4,877 | 1,396 | 1,328 |
| Q28 | iceblood 0.4.2 | 551 | 553 | 62 | 171 |
| Q28 | iceblood 0.4.2, no data cache | 654 | 656 | 227 | 170 |
| Q28 | DuckDB 2.0.1, Parquet files | 990 | 1,159 | 691 | 171 |
| Q28 | DataFusion 56.0.0, Parquet files | 694 | 960 | 1,047 | 1,012 |
| Q28 | Lakeserve 0.2.1 | 714 | 853 | 189 | 318 |
| Q28 | Polars 2.2.0 | 2,693 | 2,748 | 2,137 | 1,023 |
| Q28 | DuckDB 2.0.1 | 754 | 756 | 286 | 171 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 882 | 1,129 | 1,009 | 1,012 |
| Q28 | ClickHouse 26.12.12.6 | 1,982 | 2,328 | 759 | 257 |
| Q29 | iceblood 0.4.2 | 994 | 999 | 44 | 237 |
| Q29 | iceblood 0.4.2, no data cache | 965 | 971 | 752 | 231 |
| Q29 | DuckDB 2.0.1, Parquet files | 1,465 | 2,401 | 731 | 230 |
| Q29 | DataFusion 56.0.0, Parquet files | 1,391 | 2,475 | 1,645 | 253 |
| Q29 | Lakeserve 0.2.1 | 1,848 | 2,409 | 165 | 521 |
| Q29 | Polars 2.2.0 | 2,326 | 2,386 | 2,047 | 254 |
| Q29 | Pivot 0.1.2 | 1,918 | 2,418 | 98 | 227 |
| Q29 | DuckDB 2.0.1 | 2,644 | 2,651 | 158 | 226 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,433 | 4,485 | 3,309 | 199 |
| Q29 | ClickHouse 26.12.12.6 | 3,527 | 5,430 | 717 | 463 |
| Q30 | iceblood 0.4.2 | 379 | 383 | 20 | 28 |
| Q30 | iceblood 0.4.2, no data cache | 446 | 450 | 273 | 25 |
| Q30 | DuckDB 2.0.1, Parquet files | 897 | 1,497 | 510 | 24 |
| Q30 | DataFusion 56.0.0, Parquet files | 893 | 1,559 | 705 | 33 |
| Q30 | Lakeserve 0.2.1 | 879 | 1,246 | 107 | 39 |
| Q30 | Polars 2.2.0 | 1,069 | 1,128 | 956 | 25 |
| Q30 | Pivot 0.1.2 | 1,054 | 1,383 | 15 | 23 |
| Q30 | DuckDB 2.0.1 | 1,255 | 1,260 | 140 | 24 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,128 | 1,799 | 1,086 | 33 |
| Q30 | ClickHouse 26.12.12.6 | 2,656 | 3,954 | 940 | 39 |
| Q31 | iceblood 0.4.2 | 635 | 639 | 30 | 144 |
| Q31 | iceblood 0.4.2, no data cache | 665 | 669 | 319 | 140 |
| Q31 | DuckDB 2.0.1, Parquet files | 1,051 | 1,681 | 638 | 140 |
| Q31 | DataFusion 56.0.0, Parquet files | 2,597 | 3,422 | 2,655 | 413 |
| Q31 | Lakeserve 0.2.1 | 1,552 | 1,952 | 252 | 407 |
| Q31 | Polars 2.2.0 | 1,932 | 1,989 | 1,784 | 141 |
| Q31 | Pivot 0.1.2 | 1,239 | 1,610 | 72 | 137 |
| Q31 | DuckDB 2.0.1 | 1,542 | 1,547 | 144 | 140 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,165 | 7,921 | 7,040 | 412 |
| Q31 | ClickHouse 26.12.12.6 | 3,871 | 5,151 | 1,627 | 391 |
| Q32 | iceblood 0.4.2 | 643 | 647 | 5 | 87 |
| Q32 | iceblood 0.4.2, no data cache | 553 | 556 | 338 | 83 |
| Q32 | DuckDB 2.0.1, Parquet files | 990 | 1,431 | 387 | 84 |
| Q32 | DataFusion 56.0.0, Parquet files | 900 | 1,484 | 902 | 160 |
| Q32 | Lakeserve 0.2.1 | 747 | 1,068 | 36 | 103 |
| Q32 | Polars 2.2.0 | 1,884 | 1,940 | 1,738 | 162 |
| Q32 | Pivot 0.1.2 | 865 | 1,149 | 17 | 80 |
| Q32 | DuckDB 2.0.1 | 1,017 | 1,021 | 25 | 82 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,060 | 1,619 | 1,154 | 27 |
| Q32 | ClickHouse 26.12.12.6 | 1,959 | 2,915 | 574 | 152 |
| Q33 | iceblood 0.4.2 | 729 | 734 | 27 | 280 |
| Q33 | iceblood 0.4.2, no data cache | 756 | 761 | 497 | 259 |
| Q33 | DuckDB 2.0.1, Parquet files | 1,802 | 2,766 | 1,071 | 267 |
| Q33 | DataFusion 56.0.0, Parquet files | 813 | 1,851 | 714 | 291 |
| Q33 | Lakeserve 0.2.1 | 995 | 1,554 | 98 | 555 |
| Q33 | Polars 2.2.0 | 2,066 | 2,126 | 1,652 | 289 |
| Q33 | Pivot 0.1.2 | 1,790 | 2,284 | 67 | 263 |
| Q33 | DuckDB 2.0.1 | 1,536 | 1,543 | 95 | 266 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,935 | 2,901 | 1,803 | 238 |
| Q33 | ClickHouse 26.12.12.6 | 3,382 | 5,123 | 1,605 | 647 |
| Q34 | iceblood 0.4.2 | 571 | 576 | 20 | 56 |
| Q34 | iceblood 0.4.2, no data cache | 645 | 650 | 204 | 53 |
| Q34 | DuckDB 2.0.1, Parquet files | 926 | 1,733 | 430 | 54 |
| Q34 | DataFusion 56.0.0, Parquet files | 554 | 1,327 | 553 | 92 |
| Q34 | Lakeserve 0.2.1 | 906 | 1,411 | 95 | 257 |
| Q34 | Polars 2.2.0 | 1,160 | 1,220 | 766 | 92 |
| Q34 | Pivot 0.1.2 | 1,344 | 1,813 | 33 | 52 |
| Q34 | DuckDB 2.0.1 | 1,584 | 1,590 | 86 | 54 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,372 | 3,133 | 2,202 | 53 |
| Q34 | ClickHouse 26.12.12.6 | 2,266 | 3,792 | 419 | 249 |
| Q35 | iceblood 0.4.2 | 813 | 819 | 43 | 60 |
| Q35 | iceblood 0.4.2, no data cache | 848 | 853 | 351 | 54 |
| Q35 | DuckDB 2.0.1, Parquet files | 1,343 | 2,551 | 795 | 53 |
| Q35 | DataFusion 56.0.0, Parquet files | 1,134 | 2,354 | 1,124 | 56 |
| Q35 | Lakeserve 0.2.1 | 1,671 | 2,323 | 159 | 319 |
| Q35 | Polars 2.2.0 | 1,720 | 1,781 | 1,336 | 57 |
| Q35 | DuckDB 2.0.1 | 2,095 | 2,103 | 166 | 53 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,788 | 3,972 | 2,755 | 52 |
| Q35 | ClickHouse 26.12.12.6 | 4,374 | 6,494 | 1,238 | 322 |
| Q36 | iceblood 0.4.2 | 772 | 776 | 27 | 265 |
| Q36 | iceblood 0.4.2, no data cache | 783 | 787 | 349 | 261 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,040 | 1,680 | 414 | 260 |
| Q36 | DataFusion 56.0.0, Parquet files | 1,167 | 1,905 | 830 | 806 |
| Q36 | Lakeserve 0.2.1 | 924 | 1,363 | 116 | 477 |
| Q36 | Polars 2.2.0 | 1,405 | 1,463 | 857 | 271 |
| Q36 | DuckDB 2.0.1 | 1,456 | 1,461 | 113 | 260 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,938 | 2,614 | 1,934 | 769 |
| Q37 | iceblood 0.4.2 | 782 | 785 | 8 | 88 |
| Q37 | iceblood 0.4.2, no data cache | 651 | 655 | 370 | 82 |
| Q37 | DuckDB 2.0.1, Parquet files | 993 | 1,694 | 332 | 85 |
| Q37 | DataFusion 56.0.0, Parquet files | 1,238 | 2,015 | 1,160 | 84 |
| Q37 | Lakeserve 0.2.1 | 1,391 | 1,823 | 41 | 139 |
| Q37 | Polars 2.2.0 | 1,284 | 1,341 | 1,062 | 84 |
| Q37 | Pivot 0.1.2 | 1,377 | 1,740 | 24 | 81 |
| Q37 | DuckDB 2.0.1 | 1,509 | 1,514 | 45 | 85 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,830 | 2,640 | 1,731 | 57 |
| Q37 | ClickHouse 26.12.12.6 | 2,092 | 3,352 | 335 | 119 |
| Q38 | iceblood 0.4.2 | 628 | 633 | 52 | 53 |
| Q38 | iceblood 0.4.2, no data cache | 523 | 528 | 308 | 48 |
| Q38 | DuckDB 2.0.1, Parquet files | 1,350 | 2,134 | 787 | 49 |
| Q38 | DataFusion 56.0.0, Parquet files | 1,095 | 1,981 | 1,120 | 54 |
| Q38 | Lakeserve 0.2.1 | 1,363 | 1,881 | 162 | 278 |
| Q38 | Polars 2.2.0 | 1,405 | 1,465 | 1,079 | 49 |
| Q38 | DuckDB 2.0.1 | 1,365 | 1,371 | 147 | 49 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,957 | 2,834 | 1,945 | 53 |
| Q38 | ClickHouse 26.12.12.6 | 2,773 | 4,348 | 882 | 270 |
| Q39 | iceblood 0.4.2 | 618 | 622 | 32 | 56 |
| Q39 | iceblood 0.4.2, no data cache | 536 | 540 | 334 | 52 |
| Q39 | DuckDB 2.0.1, Parquet files | 766 | 1,332 | 382 | 49 |
| Q39 | DataFusion 56.0.0, Parquet files | 2,235 | 2,933 | 2,246 | 90 |
| Q39 | Lakeserve 0.2.1 | 915 | 1,275 | 111 | 61 |
| Q39 | Polars 2.2.0 | 1,160 | 1,218 | 1,018 | 49 |
| Q39 | DuckDB 2.0.1 | 1,231 | 1,236 | 101 | 48 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,190 | 5,909 | 5,258 | 55 |
| Q39 | ClickHouse 26.12.12.6 | 2,106 | 3,308 | 737 | 54 |
| Q40 | iceblood 0.4.2 | 650 | 654 | 9 | 95 |
| Q40 | iceblood 0.4.2, no data cache | 650 | 654 | 190 | 91 |
| Q40 | DuckDB 2.0.1, Parquet files | 1,074 | 1,926 | 406 | 89 |
| Q40 | DataFusion 56.0.0, Parquet files | 641 | 1,461 | 653 | 107 |
| Q40 | Lakeserve 0.2.1 | 891 | 1,295 | 60 | 193 |
| Q40 | Polars 2.2.0 | 1,056 | 1,115 | 739 | 106 |
| Q40 | DuckDB 2.0.1 | 1,826 | 1,832 | 55 | 89 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 874 | 1,651 | 773 | 23 |
| Q40 | ClickHouse 26.12.12.6 | 2,320 | 3,844 | 422 | 88 |
| Q41 | iceblood 0.4.2 | 280 | 282 | 8 | 6 |
| Q41 | iceblood 0.4.2, no data cache | 280 | 283 | 206 | 3 |
| Q41 | DuckDB 2.0.1, Parquet files | 340 | 476 | 147 | 1 |
| Q41 | DataFusion 56.0.0, Parquet files | 289 | 502 | 258 | 2 |
| Q41 | Lakeserve 0.2.1 | 415 | 550 | 27 | 4 |
| Q41 | Polars 2.2.0 | 1,098 | 1,154 | 1,107 | 2 |
| Q41 | DuckDB 2.0.1 | 471 | 473 | 21 | 1 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 501 | 690 | 492 | 2 |
| Q41 | ClickHouse 26.12.12.6 | 548 | 825 | 240 | 3 |
| Q42 | iceblood 0.4.2 | 705 | 708 | 11 | 172 |
| Q42 | iceblood 0.4.2, no data cache | 699 | 702 | 295 | 168 |
| Q42 | DuckDB 2.0.1, Parquet files | 694 | 1,301 | 238 | 167 |
| Q42 | DataFusion 56.0.0, Parquet files | 718 | 1,332 | 691 | 177 |
| Q42 | Lakeserve 0.2.1 | 1,039 | 1,330 | 54 | 323 |
| Q42 | Polars 2.2.0 | 1,222 | 1,280 | 684 | 178 |
| Q42 | Pivot 0.1.2 | 1,082 | 1,333 | 17 | 165 |
| Q42 | DuckDB 2.0.1 | 959 | 963 | 54 | 167 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,550 | 2,060 | 1,474 | 166 |
| Q42 | ClickHouse 26.12.12.6 | 1,519 | 2,358 | 272 | 259 |
| Q43 | iceblood 0.4.2 | 586 | 589 | 17 | 73 |
| Q43 | iceblood 0.4.2, no data cache | 585 | 588 | 244 | 72 |
| Q43 | DuckDB 2.0.1, Parquet files | 774 | 1,230 | 258 | 73 |
| Q43 | DataFusion 56.0.0, Parquet files | 513 | 1,130 | 616 | 72 |
| Q43 | Lakeserve 0.2.1 | 744 | 1,023 | 62 | 268 |
| Q43 | Polars 2.2.0 | 959 | 1,019 | 628 | 72 |
| Q43 | Pivot 0.1.2 | 1,109 | 1,388 | 58 | 71 |
| Q43 | DuckDB 2.0.1 | 1,050 | 1,054 | 71 | 73 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,411 | 1,926 | 1,469 | 72 |
| Q43 | ClickHouse 26.12.12.6 | 1,959 | 2,896 | 288 | 209 |
| Q44 | iceblood 0.4.2 | 756 | 759 | 26 | 188 |
| Q44 | iceblood 0.4.2, no data cache | 750 | 753 | 467 | 184 |
| Q44 | DuckDB 2.0.1, Parquet files | 957 | 1,260 | 528 | 183 |
| Q44 | DataFusion 56.0.0, Parquet files | 1,363 | 1,794 | 1,352 | 439 |
| Q44 | Lakeserve 0.2.1 | 1,462 | 1,666 | 123 | 324 |
| Q44 | Polars 2.2.0 | 1,502 | 1,559 | 1,056 | 277 |
| Q44 | Pivot 0.1.2 | 953 | 1,128 | 75 | 180 |
| Q44 | DuckDB 2.0.1 | 844 | 847 | 96 | 183 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,894 | 2,246 | 1,868 | 437 |
| Q44 | ClickHouse 26.12.12.6 | 2,361 | 2,979 | 479 | 319 |
| Q45 | iceblood 0.4.2 | 456 | 461 | 19 | 53 |
| Q45 | iceblood 0.4.2, no data cache | 516 | 520 | 279 | 47 |
| Q45 | DuckDB 2.0.1, Parquet files | 976 | 1,682 | 493 | 43 |
| Q45 | DataFusion 56.0.0, Parquet files | 631 | 1,435 | 755 | 44 |
| Q45 | Lakeserve 0.2.1 | 1,008 | 1,473 | 65 | 103 |
| Q45 | Polars 2.2.0 | 945 | 1,004 | 427 | 44 |
| Q45 | Pivot 0.1.2 | 1,337 | 1,777 | 36 | 42 |
| Q45 | DuckDB 2.0.1 | 1,498 | 1,504 | 106 | 43 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,418 | 2,263 | 1,396 | 44 |
| Q45 | ClickHouse 26.12.12.6 | 2,467 | 3,894 | 584 | 82 |
| Q46 | iceblood 0.4.2 | 639 | 644 | 37 | 195 |
| Q46 | iceblood 0.4.2, no data cache | 649 | 653 | 330 | 191 |
| Q46 | DuckDB 2.0.1, Parquet files | 1,276 | 2,209 | 612 | 192 |
| Q46 | DataFusion 56.0.0, Parquet files | 877 | 1,885 | 819 | 215 |
| Q46 | Lakeserve 0.2.1 | 1,185 | 1,752 | 165 | 470 |
| Q46 | Polars 2.2.0 | 1,349 | 1,408 | 883 | 214 |
| Q46 | Pivot 0.1.2 | 1,564 | 2,093 | 60 | 190 |
| Q46 | DuckDB 2.0.1 | 1,945 | 1,952 | 174 | 192 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,593 | 3,571 | 2,728 | 191 |
| Q46 | ClickHouse 26.12.12.6 | 2,847 | 4,644 | 597 | 442 |
| Q47 | iceblood 0.4.2 | 557 | 561 | 67 | 150 |
| Q47 | iceblood 0.4.2, no data cache | 642 | 646 | 228 | 145 |
| Q47 | DuckDB 2.0.1, Parquet files | 906 | 1,637 | 447 | 144 |
| Q47 | DataFusion 56.0.0, Parquet files | 2,180 | 2,834 | 2,403 | 462 |
| Q47 | Lakeserve 0.2.1 | 1,216 | 1,564 | 206 | 346 |
| Q47 | Polars 2.2.0 | 1,146 | 1,204 | 1,090 | 156 |
| Q47 | DuckDB 2.0.1 | 1,194 | 1,199 | 197 | 144 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,995 | 5,659 | 4,925 | 424 |
| Q48 | iceblood 0.4.2 | 631 | 635 | 24 | 226 |
| Q48 | iceblood 0.4.2, no data cache | 688 | 692 | 325 | 225 |
| Q48 | DuckDB 2.0.1, Parquet files | 975 | 1,811 | 485 | 223 |
| Q48 | DataFusion 56.0.0, Parquet files | 1,428 | 2,308 | 1,140 | 238 |
| Q48 | Lakeserve 0.2.1 | 1,168 | 1,594 | 140 | 487 |
| Q48 | Polars 2.2.0 | 1,383 | 1,442 | 757 | 238 |
| Q48 | Pivot 0.1.2 | 1,491 | 1,901 | 61 | 222 |
| Q48 | DuckDB 2.0.1 | 1,345 | 1,351 | 149 | 224 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,813 | 3,559 | 2,851 | 222 |
| Q48 | ClickHouse 26.12.12.6 | 2,713 | 4,149 | 574 | 541 |
| Q49 | iceblood 0.4.2 | 1,200 | 1,206 | 35 | 522 |
| Q49 | iceblood 0.4.2, no data cache | 987 | 994 | 592 | 512 |
| Q49 | DuckDB 2.0.1, Parquet files | 1,349 | 2,686 | 764 | 546 |
| Q49 | DataFusion 56.0.0, Parquet files | 1,001 | 2,453 | 870 | 575 |
| Q49 | Lakeserve 0.2.1 | 1,162 | 1,878 | 166 | 957 |
| Q49 | Polars 2.2.0 | 1,949 | 2,013 | 1,312 | 574 |
| Q49 | DuckDB 2.0.1 | 1,836 | 1,846 | 157 | 547 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,116 | 3,545 | 2,170 | 384 |
| Q50 | iceblood 0.4.2 | 669 | 673 | 25 | 137 |
| Q50 | iceblood 0.4.2, no data cache | 618 | 621 | 288 | 134 |
| Q50 | DuckDB 2.0.1, Parquet files | 968 | 1,528 | 441 | 136 |
| Q50 | DataFusion 56.0.0, Parquet files | 1,071 | 1,705 | 968 | 158 |
| Q50 | Lakeserve 0.2.1 | 1,233 | 1,625 | 126 | 310 |
| Q50 | Polars 2.2.0 | 1,147 | 1,205 | 803 | 158 |
| Q50 | Pivot 0.1.2 | 1,293 | 1,661 | 29 | 133 |
| Q50 | DuckDB 2.0.1 | 1,401 | 1,406 | 130 | 136 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,883 | 2,596 | 2,016 | 134 |
| Q50 | ClickHouse 26.12.12.6 | 1,898 | 3,015 | 433 | 278 |
| Q51 | iceblood 0.4.2 | 663 | 667 | 66 | 176 |
| Q51 | iceblood 0.4.2, no data cache | 679 | 683 | 355 | 173 |
| Q51 | DuckDB 2.0.1, Parquet files | 1,015 | 1,618 | 739 | 174 |
| Q51 | DataFusion 56.0.0, Parquet files | 1,288 | 1,926 | 1,190 | 185 |
| Q51 | Lakeserve 0.2.1 | 1,377 | 1,718 | 649 | 383 |
| Q51 | Polars 2.2.0 | 1,351 | 1,412 | 993 | 184 |
| Q51 | DuckDB 2.0.1 | 1,374 | 1,379 | 720 | 174 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,725 | 2,445 | 1,757 | 173 |
| Q51 | ClickHouse 26.12.12.6 | 2,037 | 3,239 | 621 | 299 |
| Q52 | iceblood 0.4.2 | 543 | 547 | 11 | 172 |
| Q52 | iceblood 0.4.2, no data cache | 612 | 615 | 279 | 169 |
| Q52 | DuckDB 2.0.1, Parquet files | 851 | 1,291 | 242 | 167 |
| Q52 | DataFusion 56.0.0, Parquet files | 703 | 1,299 | 690 | 178 |
| Q52 | Lakeserve 0.2.1 | 887 | 1,181 | 55 | 325 |
| Q52 | Polars 2.2.0 | 1,190 | 1,249 | 681 | 178 |
| Q52 | Pivot 0.1.2 | 1,041 | 1,300 | 18 | 165 |
| Q52 | DuckDB 2.0.1 | 1,018 | 1,022 | 55 | 167 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,619 | 2,139 | 1,520 | 166 |
| Q52 | ClickHouse 26.12.12.6 | 1,743 | 2,593 | 287 | 259 |
| Q53 | iceblood 0.4.2 | 668 | 672 | 14 | 150 |
| Q53 | iceblood 0.4.2, no data cache | 598 | 602 | 213 | 145 |
| Q53 | DuckDB 2.0.1, Parquet files | 753 | 1,306 | 311 | 145 |
| Q53 | DataFusion 56.0.0, Parquet files | 529 | 1,178 | 522 | 156 |
| Q53 | Lakeserve 0.2.1 | 999 | 1,385 | 82 | 345 |
| Q53 | Polars 2.2.0 | 1,103 | 1,160 | 716 | 156 |
| Q53 | DuckDB 2.0.1 | 1,206 | 1,211 | 69 | 145 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,326 | 1,996 | 1,307 | 144 |
| Q53 | ClickHouse 26.12.12.6 | 2,010 | 3,135 | 362 | 304 |
| Q54 | iceblood 0.4.2 | 688 | 694 | 20 | 134 |
| Q54 | iceblood 0.4.2, no data cache | 776 | 782 | 361 | 144 |
| Q54 | DuckDB 2.0.1, Parquet files | 1,862 | 2,979 | 818 | 188 |
| Q54 | DataFusion 56.0.0, Parquet files | 1,354 | 2,678 | 1,384 | 188 |
| Q54 | Lakeserve 0.2.1 | 1,641 | 2,284 | 105 | 414 |
| Q54 | Polars 2.2.0 | 1,452 | 1,514 | 1,345 | 188 |
| Q54 | Pivot 0.1.2 | 2,602 | 3,275 | 57 | 184 |
| Q54 | DuckDB 2.0.1 | 1,867 | 1,876 | 89 | 188 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,726 | 3,990 | 2,675 | 150 |
| Q54 | ClickHouse 26.12.12.6 | 3,492 | 5,860 | 957 | 446 |
| Q55 | iceblood 0.4.2 | 560 | 563 | 11 | 172 |
| Q55 | iceblood 0.4.2, no data cache | 558 | 562 | 200 | 169 |
| Q55 | DuckDB 2.0.1, Parquet files | 644 | 1,056 | 243 | 167 |
| Q55 | DataFusion 56.0.0, Parquet files | 717 | 1,295 | 723 | 178 |
| Q55 | Lakeserve 0.2.1 | 948 | 1,268 | 53 | 322 |
| Q55 | Polars 2.2.0 | 1,165 | 1,223 | 682 | 178 |
| Q55 | Pivot 0.1.2 | 1,261 | 1,500 | 18 | 165 |
| Q55 | DuckDB 2.0.1 | 1,086 | 1,090 | 56 | 167 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,634 | 2,181 | 1,464 | 166 |
| Q55 | ClickHouse 26.12.12.6 | 1,665 | 2,519 | 278 | 259 |
| Q56 | iceblood 0.4.2 | 672 | 677 | 29 | 278 |
| Q56 | iceblood 0.4.2, no data cache | 684 | 688 | 538 | 266 |
| Q56 | DuckDB 2.0.1, Parquet files | 1,620 | 2,575 | 1,065 | 321 |
| Q56 | DataFusion 56.0.0, Parquet files | 683 | 1,614 | 726 | 345 |
| Q56 | Lakeserve 0.2.1 | 1,105 | 1,611 | 98 | 665 |
| Q56 | Polars 2.2.0 | 2,029 | 2,088 | 1,770 | 343 |
| Q56 | DuckDB 2.0.1 | 1,620 | 1,627 | 96 | 321 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,663 | 2,781 | 1,787 | 239 |
| Q56 | ClickHouse 26.12.12.6 | 3,633 | 5,295 | 1,472 | 637 |
| Q57 | iceblood 0.4.2 | 469 | 473 | 39 | 75 |
| Q57 | iceblood 0.4.2, no data cache | 601 | 605 | 268 | 71 |
| Q57 | DuckDB 2.0.1, Parquet files | 720 | 1,342 | 360 | 69 |
| Q57 | DataFusion 56.0.0, Parquet files | 1,563 | 2,263 | 1,526 | 204 |
| Q57 | Lakeserve 0.2.1 | 848 | 1,199 | 133 | 236 |
| Q57 | Polars 2.2.0 | 1,067 | 1,125 | 1,135 | 69 |
| Q57 | DuckDB 2.0.1 | 1,195 | 1,200 | 105 | 69 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,230 | 3,858 | 3,282 | 127 |
| Q58 | iceblood 0.4.2 | 648 | 653 | 39 | 298 |
| Q58 | iceblood 0.4.2, no data cache | 739 | 743 | 458 | 282 |
| Q58 | DuckDB 2.0.1, Parquet files | 1,705 | 2,590 | 1,061 | 289 |
| Q58 | DataFusion 56.0.0, Parquet files | 1,184 | 2,111 | 1,211 | 302 |
| Q58 | Lakeserve 0.2.1 | 1,447 | 1,883 | 128 | 563 |
| Q58 | Polars 2.2.0 | 1,857 | 1,916 | 1,737 | 301 |
| Q58 | Pivot 0.1.2 | 1,932 | 2,389 | 56 | 286 |
| Q58 | DuckDB 2.0.1 | 1,301 | 1,307 | 88 | 290 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,330 | 3,247 | 2,233 | 217 |
| Q58 | ClickHouse 26.12.12.6 | 4,210 | 5,773 | 1,442 | 409 |
| Q59 | iceblood 0.4.2 | 503 | 506 | 47 | 74 |
| Q59 | iceblood 0.4.2, no data cache | 512 | 516 | 217 | 72 |
| Q59 | DuckDB 2.0.1, Parquet files | 767 | 1,248 | 567 | 73 |
| Q59 | DataFusion 56.0.0, Parquet files | 1,391 | 2,076 | 1,440 | 142 |
| Q59 | Lakeserve 0.2.1 | 956 | 1,253 | 147 | 271 |
| Q59 | Polars 2.2.0 | 1,335 | 1,392 | 1,221 | 73 |
| Q59 | Pivot 0.1.2 | 1,030 | 1,286 | 295 | 71 |
| Q59 | DuckDB 2.0.1 | 987 | 991 | 119 | 73 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,614 | 3,145 | 2,522 | 142 |
| Q59 | ClickHouse 26.12.12.6 | 1,982 | 2,908 | 733 | 209 |
| Q60 | iceblood 0.4.2 | 636 | 641 | 38 | 291 |
| Q60 | iceblood 0.4.2, no data cache | 718 | 723 | 597 | 266 |
| Q60 | DuckDB 2.0.1, Parquet files | 1,676 | 2,515 | 1,136 | 306 |
| Q60 | DataFusion 56.0.0, Parquet files | 703 | 1,809 | 772 | 330 |
| Q60 | Lakeserve 0.2.1 | 1,224 | 1,754 | 109 | 652 |
| Q60 | Polars 2.2.0 | 2,231 | 2,291 | 1,736 | 328 |
| Q60 | Pivot 0.1.2 | 1,692 | 2,203 | 66 | 303 |
| Q60 | DuckDB 2.0.1 | 1,571 | 1,578 | 102 | 306 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,913 | 2,916 | 1,977 | 240 |
| Q60 | ClickHouse 26.12.12.6 | 3,466 | 5,241 | 1,488 | 647 |
| Q61 | iceblood 0.4.2 | 879 | 884 | 35 | 238 |
| Q61 | iceblood 0.4.2, no data cache | 903 | 909 | 464 | 229 |
| Q61 | DuckDB 2.0.1, Parquet files | 1,973 | 2,956 | 1,072 | 225 |
| Q61 | DataFusion 56.0.0, Parquet files | 1,127 | 2,291 | 870 | 446 |
| Q61 | Lakeserve 0.2.1 | 1,251 | 1,842 | 147 | 425 |
| Q61 | Polars 2.2.0 | 1,215 | 1,274 | 690 | 242 |
| Q61 | DuckDB 2.0.1 | 1,909 | 1,917 | 114 | 225 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,936 | 4,094 | 2,379 | 411 |
| Q61 | ClickHouse 26.12.12.6 | 4,336 | 6,522 | 1,143 | 365 |
| Q62 | iceblood 0.4.2 | 566 | 570 | 13 | 28 |
| Q62 | iceblood 0.4.2, no data cache | 485 | 490 | 194 | 26 |
| Q62 | DuckDB 2.0.1, Parquet files | 646 | 1,417 | 402 | 26 |
| Q62 | DataFusion 56.0.0, Parquet files | 483 | 1,272 | 485 | 29 |
| Q62 | Lakeserve 0.2.1 | 566 | 1,065 | 67 | 72 |
| Q62 | Polars 2.2.0 | 873 | 932 | 415 | 29 |
| Q62 | Pivot 0.1.2 | 1,130 | 1,550 | 42 | 26 |
| Q62 | DuckDB 2.0.1 | 1,094 | 1,100 | 49 | 27 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 923 | 1,827 | 872 | 26 |
| Q62 | ClickHouse 26.12.12.6 | 1,863 | 3,399 | 420 | 51 |
| Q63 | iceblood 0.4.2 | 646 | 650 | 14 | 150 |
| Q63 | iceblood 0.4.2, no data cache | 544 | 547 | 195 | 145 |
| Q63 | DuckDB 2.0.1, Parquet files | 749 | 1,281 | 319 | 145 |
| Q63 | DataFusion 56.0.0, Parquet files | 599 | 1,355 | 617 | 156 |
| Q63 | Lakeserve 0.2.1 | 1,091 | 1,495 | 73 | 346 |
| Q63 | Polars 2.2.0 | 1,229 | 1,287 | 756 | 156 |
| Q63 | DuckDB 2.0.1 | 1,304 | 1,309 | 73 | 145 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,392 | 2,069 | 1,423 | 144 |
| Q63 | ClickHouse 26.12.12.6 | 1,900 | 3,077 | 364 | 303 |
| Q64 | iceblood 0.4.2 | 1,326 | 1,335 | 78 | 472 |
| Q64 | iceblood 0.4.2, no data cache | 1,170 | 1,179 | 898 | 464 |
| Q64 | DuckDB 2.0.1, Parquet files | 2,754 | 4,719 | 1,614 | 458 |
| Q64 | DataFusion 56.0.0, Parquet files | 5,305 | 7,930 | 5,022 | 1,034 |
| Q64 | Lakeserve 0.2.1 | 2,421 | 3,659 | 351 | 792 |
| Q64 | Polars 2.2.0 | 2,683 | 2,748 | 2,187 | 521 |
| Q64 | Pivot 0.1.2 | 3,709 | 4,859 | 105 | 455 |
| Q64 | DuckDB 2.0.1 | 3,621 | 3,635 | 321 | 458 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,644 | 13,138 | 10,350 | 921 |
| Q64 | ClickHouse 26.12.12.6 | 8,742 | 12,369 | 3,179 | 667 |
| Q65 | iceblood 0.4.2 | 749 | 753 | 56 | 150 |
| Q65 | iceblood 0.4.2, no data cache | 731 | 735 | 432 | 148 |
| Q65 | DuckDB 2.0.1, Parquet files | 1,060 | 1,614 | 627 | 148 |
| Q65 | DataFusion 56.0.0, Parquet files | 1,192 | 1,909 | 1,122 | 312 |
| Q65 | Lakeserve 0.2.1 | 1,075 | 1,443 | 217 | 345 |
| Q65 | Polars 2.2.0 | 1,013 | 1,072 | 574 | 159 |
| Q65 | Pivot 0.1.2 | 1,310 | 1,664 | 182 | 146 |
| Q65 | DuckDB 2.0.1 | 1,156 | 1,161 | 133 | 148 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,386 | 3,093 | 2,550 | 288 |
| Q65 | ClickHouse 26.12.12.6 | 2,179 | 3,315 | 654 | 304 |
| Q66 | iceblood 0.4.2 | 849 | 854 | 33 | 164 |
| Q66 | iceblood 0.4.2, no data cache | 685 | 690 | 340 | 169 |
| Q66 | DuckDB 2.0.1, Parquet files | 1,380 | 2,364 | 766 | 177 |
| Q66 | DataFusion 56.0.0, Parquet files | 700 | 1,744 | 669 | 183 |
| Q66 | Lakeserve 0.2.1 | 894 | 1,482 | 120 | 436 |
| Q66 | Polars 2.2.0 | 1,453 | 1,516 | 971 | 183 |
| Q66 | DuckDB 2.0.1 | 1,638 | 1,645 | 90 | 177 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,554 | 2,558 | 1,543 | 157 |
| Q67 | iceblood 0.4.2 | 619 | 624 | 96 | 177 |
| Q67 | iceblood 0.4.2, no data cache | 742 | 746 | 369 | 174 |
| Q67 | DuckDB 2.0.1, Parquet files | 1,439 | 2,026 | 1,016 | 172 |
| Q67 | DataFusion 56.0.0, Parquet files | 2,006 | 2,728 | 2,021 | 189 |
| Q67 | Lakeserve 0.2.1 | 1,317 | 1,679 | 389 | 414 |
| Q67 | Polars 2.2.0 | 1,581 | 1,640 | 1,174 | 189 |
| Q67 | DuckDB 2.0.1 | 2,009 | 2,014 | 745 | 172 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,127 | 3,781 | 2,980 | 171 |
| Q67 | ClickHouse 26.12.12.6 | 5,656 | 6,837 | 4,135 | 444 |
| Q68 | iceblood 0.4.2 | 794 | 799 | 38 | 313 |
| Q68 | iceblood 0.4.2, no data cache | 768 | 773 | 481 | 309 |
| Q68 | DuckDB 2.0.1, Parquet files | 1,363 | 2,360 | 626 | 306 |
| Q68 | DataFusion 56.0.0, Parquet files | 1,019 | 1,972 | 903 | 328 |
| Q68 | Lakeserve 0.2.1 | 1,422 | 1,942 | 145 | 644 |
| Q68 | Polars 2.2.0 | 1,496 | 1,556 | 970 | 328 |
| Q68 | Pivot 0.1.2 | 1,763 | 2,229 | 64 | 303 |
| Q68 | DuckDB 2.0.1 | 1,909 | 1,916 | 145 | 306 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,000 | 4,027 | 2,824 | 304 |
| Q68 | ClickHouse 26.12.12.6 | 3,085 | 5,173 | 628 | 614 |
| Q69 | iceblood 0.4.2 | 781 | 786 | 24 | 59 |
| Q69 | iceblood 0.4.2, no data cache | 861 | 867 | 488 | 54 |
| Q69 | DuckDB 2.0.1, Parquet files | 1,612 | 2,708 | 784 | 53 |
| Q69 | DataFusion 56.0.0, Parquet files | 1,083 | 2,334 | 1,064 | 56 |
| Q69 | Lakeserve 0.2.1 | 1,776 | 2,408 | 122 | 283 |
| Q69 | Polars 2.2.0 | 1,631 | 1,691 | 1,314 | 55 |
| Q69 | Pivot 0.1.2 | 2,098 | 2,791 | 41 | 50 |
| Q69 | DuckDB 2.0.1 | 2,496 | 2,504 | 118 | 53 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,431 | 3,707 | 2,150 | 45 |
| Q69 | ClickHouse 26.12.12.6 | 4,122 | 6,464 | 1,289 | 322 |
| Q70 | iceblood 0.4.2 | 564 | 568 | 34 | 104 |
| Q70 | iceblood 0.4.2, no data cache | 552 | 555 | 217 | 102 |
| Q70 | DuckDB 2.0.1, Parquet files | 887 | 1,440 | 559 | 103 |
| Q70 | DataFusion 56.0.0, Parquet files | 1,287 | 1,818 | 1,088 | 203 |
| Q70 | Lakeserve 0.2.1 | 991 | 1,260 | 133 | 247 |
| Q70 | Polars 2.2.0 | 1,594 | 1,652 | 1,076 | 205 |
| Q70 | DuckDB 2.0.1 | 1,118 | 1,122 | 82 | 103 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,477 | 3,202 | 2,718 | 202 |
| Q70 | ClickHouse 26.12.12.6 | 2,219 | 3,269 | 788 | 208 |
| Q71 | iceblood 0.4.2 | 637 | 642 | 22 | 320 |
| Q71 | iceblood 0.4.2, no data cache | 790 | 795 | 357 | 306 |
| Q71 | DuckDB 2.0.1, Parquet files | 1,464 | 2,524 | 669 | 311 |
| Q71 | DataFusion 56.0.0, Parquet files | 706 | 1,853 | 780 | 318 |
| Q71 | Lakeserve 0.2.1 | 1,178 | 1,690 | 107 | 572 |
| Q71 | Polars 2.2.0 | 2,052 | 2,115 | 1,610 | 317 |
| Q71 | Pivot 0.1.2 | 1,705 | 2,200 | 64 | 308 |
| Q71 | DuckDB 2.0.1 | 1,677 | 1,684 | 90 | 311 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,873 | 3,190 | 1,824 | 241 |
| Q71 | ClickHouse 26.12.12.6 | 2,558 | 4,380 | 750 | 427 |
| Q72 | iceblood 0.4.2 | 881 | 888 | 56 | 224 |
| Q72 | iceblood 0.4.2, no data cache | 914 | 920 | 433 | 217 |
| Q72 | DuckDB 2.0.1, Parquet files | 1,906 | 3,294 | 997 | 217 |
| Q72 | DataFusion 56.0.0, Parquet files | 158,068 | 159,521 | 159,604 | 391 |
| Q72 | Lakeserve 0.2.1 | 1,623 | 2,492 | 160 | 344 |
| Q72 | Polars 2.2.0 | 1,609 | 1,670 | 1,257 | 237 |
| Q72 | Pivot 0.1.2 | 3,268 | 4,107 | 713 | 370 |
| Q72 | DuckDB 2.0.1 | 3,012 | 3,022 | 269 | 217 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,614 | 7,371 | 5,346 | 393 |
| Q72 | ClickHouse 26.12.12.6 | 9,578 | 12,121 | 4,250 | 300 |
| Q73 | iceblood 0.4.2 | 567 | 571 | 16 | 55 |
| Q73 | iceblood 0.4.2, no data cache | 672 | 676 | 244 | 53 |
| Q73 | DuckDB 2.0.1, Parquet files | 971 | 1,766 | 416 | 54 |
| Q73 | DataFusion 56.0.0, Parquet files | 602 | 1,456 | 554 | 92 |
| Q73 | Lakeserve 0.2.1 | 1,139 | 1,548 | 79 | 260 |
| Q73 | Polars 2.2.0 | 1,401 | 1,460 | 951 | 92 |
| Q73 | Pivot 0.1.2 | 1,353 | 1,851 | 31 | 52 |
| Q73 | DuckDB 2.0.1 | 1,676 | 1,682 | 75 | 54 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,328 | 3,235 | 2,269 | 53 |
| Q73 | ClickHouse 26.12.12.6 | 2,081 | 3,534 | 427 | 249 |
| Q74 | iceblood 0.4.2 | 687 | 691 | 91 | 145 |
| Q74 | iceblood 0.4.2, no data cache | 742 | 751 | 463 | 142 |
| Q74 | DuckDB 2.0.1, Parquet files | 1,025 | 1,682 | 612 | 142 |
| Q74 | DataFusion 56.0.0, Parquet files | 2,187 | 2,950 | 2,219 | 285 |
| Q74 | Lakeserve 0.2.1 | 1,346 | 1,722 | 248 | 410 |
| Q74 | Polars 2.2.0 | 1,793 | 1,851 | 1,541 | 145 |
| Q74 | Pivot 0.1.2 | 1,360 | 1,764 | 197 | 139 |
| Q74 | DuckDB 2.0.1 | 1,411 | 1,416 | 237 | 142 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,306 | 5,062 | 4,329 | 284 |
| Q74 | ClickHouse 26.12.12.6 | 3,978 | 5,202 | 2,033 | 373 |
| Q75 | iceblood 0.4.2 | 825 | 831 | 72 | 404 |
| Q75 | iceblood 0.4.2, no data cache | 994 | 1,000 | 643 | 397 |
| Q75 | DuckDB 2.0.1, Parquet files | 2,183 | 3,442 | 1,112 | 392 |
| Q75 | DataFusion 56.0.0, Parquet files | 1,798 | 3,166 | 1,595 | 838 |
| Q75 | Lakeserve 0.2.1 | 1,549 | 2,268 | 329 | 845 |
| Q75 | Polars 2.2.0 | 2,757 | 2,821 | 2,654 | 423 |
| Q75 | Pivot 0.1.2 | 2,505 | 3,209 | 113 | 389 |
| Q75 | DuckDB 2.0.1 | 2,185 | 2,194 | 277 | 392 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,158 | 4,651 | 2,942 | 727 |
| Q76 | iceblood 0.4.2 | 703 | 708 | 41 | 317 |
| Q76 | iceblood 0.4.2, no data cache | 744 | 749 | 428 | 312 |
| Q76 | DuckDB 2.0.1, Parquet files | 1,236 | 2,253 | 676 | 310 |
| Q76 | DataFusion 56.0.0, Parquet files | 541 | 1,465 | 735 | 322 |
| Q76 | Lakeserve 0.2.1 | 878 | 1,378 | 108 | 727 |
| Q76 | Polars 2.2.0 | 984 | 1,043 | 491 | 321 |
| Q76 | Pivot 0.1.2 | 1,358 | 1,892 | 50 | 306 |
| Q76 | DuckDB 2.0.1 | 1,438 | 1,445 | 108 | 310 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,452 | 2,607 | 1,326 | 310 |
| Q76 | ClickHouse 26.12.12.6 | 2,539 | 4,274 | 741 | 613 |
| Q77 | iceblood 0.4.2 | 699 | 706 | 28 | 381 |
| Q77 | iceblood 0.4.2, no data cache | 755 | 762 | 331 | 376 |
| Q77 | DuckDB 2.0.1, Parquet files | 2,060 | 3,337 | 1,159 | 376 |
| Q77 | DataFusion 56.0.0, Parquet files | 830 | 2,261 | 970 | 377 |
| Q77 | Lakeserve 0.2.1 | 1,553 | 2,325 | 133 | 784 |
| Q77 | Polars 2.2.0 | 2,554 | 2,616 | 2,057 | 378 |
| Q77 | DuckDB 2.0.1 | 2,553 | 2,563 | 134 | 377 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,934 | 3,450 | 1,820 | 286 |
| Q77 | ClickHouse 26.12.12.6 | 3,986 | 6,522 | 1,309 | 651 |
| Q78 | iceblood 0.4.2 | 1,263 | 1,269 | 85 | 456 |
| Q78 | iceblood 0.4.2, no data cache | 1,318 | 1,323 | 963 | 454 |
| Q78 | DuckDB 2.0.1, Parquet files | 2,020 | 3,123 | 962 | 448 |
| Q78 | DataFusion 56.0.0, Parquet files | 1,926 | 3,082 | 2,172 | 477 |
| Q78 | Lakeserve 0.2.1 | 2,064 | 2,700 | 365 | 905 |
| Q78 | Polars 2.2.0 | 2,201 | 2,261 | 1,576 | 476 |
| Q78 | Pivot 0.1.2 | 2,607 | 3,242 | 313 | 444 |
| Q78 | DuckDB 2.0.1 | 2,005 | 2,013 | 296 | 448 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,874 | 4,072 | 2,696 | 436 |
| Q78 | ClickHouse 26.12.12.6 | 5,072 | 7,205 | 1,000 | 818 |
| Q79 | iceblood 0.4.2 | 784 | 788 | 36 | 190 |
| Q79 | iceblood 0.4.2, no data cache | 728 | 732 | 321 | 188 |
| Q79 | DuckDB 2.0.1, Parquet files | 949 | 1,727 | 521 | 189 |
| Q79 | DataFusion 56.0.0, Parquet files | 753 | 1,643 | 719 | 211 |
| Q79 | Lakeserve 0.2.1 | 1,197 | 1,653 | 133 | 464 |
| Q79 | Polars 2.2.0 | 1,435 | 1,493 | 859 | 212 |
| Q79 | Pivot 0.1.2 | 1,313 | 1,764 | 67 | 187 |
| Q79 | DuckDB 2.0.1 | 1,523 | 1,529 | 142 | 189 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,317 | 3,213 | 2,255 | 193 |
| Q79 | ClickHouse 26.12.12.6 | 2,510 | 4,111 | 461 | 433 |
| Q80 | iceblood 0.4.2 | 1,265 | 1,274 | 40 | 626 |
| Q80 | iceblood 0.4.2, no data cache | 1,010 | 1,018 | 713 | 612 |
| Q80 | DuckDB 2.0.1, Parquet files | 2,533 | 4,422 | 1,343 | 602 |
| Q80 | DataFusion 56.0.0, Parquet files | 1,190 | 3,210 | 1,175 | 642 |
| Q80 | Lakeserve 0.2.1 | 1,458 | 2,616 | 200 | 1,067 |
| Q80 | Polars 2.2.0 | 2,668 | 2,733 | 2,645 | 643 |
| Q80 | DuckDB 2.0.1 | 2,643 | 2,656 | 186 | 601 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,672 | 4,652 | 2,288 | 458 |
| Q80 | ClickHouse 26.12.12.6 | 5,257 | 8,740 | 1,580 | 959 |
| Q81 | iceblood 0.4.2 | 580 | 584 | 25 | 29 |
| Q81 | iceblood 0.4.2, no data cache | 495 | 499 | 234 | 26 |
| Q81 | DuckDB 2.0.1, Parquet files | 934 | 1,572 | 524 | 24 |
| Q81 | DataFusion 56.0.0, Parquet files | 738 | 1,364 | 783 | 42 |
| Q81 | Lakeserve 0.2.1 | 894 | 1,264 | 129 | 53 |
| Q81 | Polars 2.2.0 | 1,245 | 1,303 | 1,225 | 25 |
| Q81 | Pivot 0.1.2 | 1,156 | 1,477 | 35 | 23 |
| Q81 | DuckDB 2.0.1 | 1,314 | 1,319 | 120 | 24 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,854 | 2,622 | 1,855 | 34 |
| Q81 | ClickHouse 26.12.12.6 | 2,571 | 3,704 | 925 | 40 |
| Q82 | iceblood 0.4.2 | 752 | 756 | 10 | 130 |
| Q82 | iceblood 0.4.2, no data cache | 745 | 749 | 468 | 120 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,021 | 1,647 | 317 | 125 |
| Q82 | DataFusion 56.0.0, Parquet files | 1,385 | 2,067 | 1,517 | 124 |
| Q82 | Lakeserve 0.2.1 | 1,143 | 1,511 | 55 | 211 |
| Q82 | Polars 2.2.0 | 1,341 | 1,403 | 1,073 | 124 |
| Q82 | Pivot 0.1.2 | 1,562 | 1,990 | 70 | 121 |
| Q82 | DuckDB 2.0.1 | 1,570 | 1,575 | 52 | 126 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,639 | 3,398 | 2,526 | 105 |
| Q82 | ClickHouse 26.12.12.6 | 2,316 | 3,973 | 360 | 184 |
| Q83 | iceblood 0.4.2 | 603 | 608 | 17 | 37 |
| Q83 | iceblood 0.4.2, no data cache | 516 | 520 | 231 | 30 |
| Q83 | DuckDB 2.0.1, Parquet files | 1,593 | 2,315 | 1,088 | 26 |
| Q83 | DataFusion 56.0.0, Parquet files | 1,062 | 1,951 | 883 | 29 |
| Q83 | Lakeserve 0.2.1 | 701 | 1,165 | 56 | 62 |
| Q83 | Polars 2.2.0 | 1,191 | 1,250 | 1,239 | 28 |
| Q83 | Pivot 0.1.2 | 1,721 | 2,232 | 19 | 26 |
| Q83 | DuckDB 2.0.1 | 1,501 | 1,507 | 49 | 26 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,808 | 2,621 | 1,833 | 29 |
| Q83 | ClickHouse 26.12.12.6 | 3,973 | 5,560 | 2,004 | 53 |
| Q84 | iceblood 0.4.2 | 481 | 486 | 12 | 25 |
| Q84 | iceblood 0.4.2, no data cache | 526 | 531 | 246 | 22 |
| Q84 | DuckDB 2.0.1, Parquet files | 846 | 1,817 | 485 | 19 |
| Q84 | DataFusion 56.0.0, Parquet files | 727 | 1,735 | 701 | 20 |
| Q84 | Lakeserve 0.2.1 | 873 | 1,442 | 60 | 33 |
| Q84 | Polars 2.2.0 | 1,078 | 1,137 | 655 | 20 |
| Q84 | DuckDB 2.0.1 | 2,037 | 2,044 | 79 | 19 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,103 | 2,079 | 1,043 | 20 |
| Q84 | ClickHouse 26.12.12.6 | 2,478 | 4,351 | 468 | 29 |
| Q85 | iceblood 0.4.2 | 705 | 711 | 38 | 96 |
| Q85 | iceblood 0.4.2, no data cache | 735 | 741 | 546 | 93 |
| Q85 | DuckDB 2.0.1, Parquet files | 1,175 | 2,335 | 691 | 91 |
| Q85 | DataFusion 56.0.0, Parquet files | 1,278 | 2,688 | 1,242 | 94 |
| Q85 | Lakeserve 0.2.1 | 1,054 | 1,821 | 178 | 210 |
| Q85 | Polars 2.2.0 | 1,160 | 1,220 | 653 | 92 |
| Q85 | Pivot 0.1.2 | 1,949 | 2,601 | 27 | 90 |
| Q85 | DuckDB 2.0.1 | 1,962 | 1,970 | 151 | 91 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,166 | 3,304 | 2,209 | 93 |
| Q85 | ClickHouse 26.12.12.6 | 3,460 | 5,479 | 764 | 209 |
| Q86 | iceblood 0.4.2 | 564 | 567 | 8 | 50 |
| Q86 | iceblood 0.4.2, no data cache | 492 | 495 | 194 | 46 |
| Q86 | DuckDB 2.0.1, Parquet files | 675 | 1,241 | 264 | 43 |
| Q86 | DataFusion 56.0.0, Parquet files | 371 | 891 | 298 | 43 |
| Q86 | Lakeserve 0.2.1 | 647 | 937 | 45 | 102 |
| Q86 | Polars 2.2.0 | 961 | 1,022 | 497 | 44 |
| Q86 | DuckDB 2.0.1 | 998 | 1,002 | 47 | 43 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 689 | 1,250 | 688 | 43 |
| Q86 | ClickHouse 26.12.12.6 | 1,567 | 2,629 | 271 | 83 |
| Q87 | iceblood 0.4.2 | 549 | 553 | 51 | 53 |
| Q87 | iceblood 0.4.2, no data cache | 572 | 576 | 273 | 48 |
| Q87 | DuckDB 2.0.1, Parquet files | 1,488 | 2,275 | 782 | 49 |
| Q87 | DataFusion 56.0.0, Parquet files | 1,121 | 2,094 | 1,158 | 54 |
| Q87 | Lakeserve 0.2.1 | 1,253 | 1,732 | 162 | 281 |
| Q87 | Polars 2.2.0 | 1,405 | 1,464 | 1,145 | 49 |
| Q87 | DuckDB 2.0.1 | 1,379 | 1,385 | 161 | 49 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,099 | 3,224 | 1,954 | 53 |
| Q87 | ClickHouse 26.12.12.6 | 2,652 | 4,204 | 873 | 270 |
| Q88 | iceblood 0.4.2 | 496 | 500 | 17 | 28 |
| Q88 | iceblood 0.4.2, no data cache | 529 | 533 | 237 | 26 |
| Q88 | DuckDB 2.0.1, Parquet files | 2,929 | 3,522 | 2,514 | 28 |
| Q88 | DataFusion 56.0.0, Parquet files | 713 | 1,391 | 774 | 326 |
| Q88 | Lakeserve 0.2.1 | 887 | 1,320 | 224 | 199 |
| Q88 | Polars 2.2.0 | 3,744 | 3,802 | 3,191 | 172 |
| Q88 | DuckDB 2.0.1 | 1,284 | 1,289 | 91 | 28 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,827 | 2,519 | 1,749 | 199 |
| Q88 | ClickHouse 26.12.12.6 | 4,275 | 5,527 | 2,729 | 192 |
| Q89 | iceblood 0.4.2 | 671 | 675 | 16 | 150 |
| Q89 | iceblood 0.4.2, no data cache | 666 | 670 | 170 | 146 |
| Q89 | DuckDB 2.0.1, Parquet files | 854 | 1,600 | 328 | 144 |
| Q89 | DataFusion 56.0.0, Parquet files | 631 | 1,352 | 613 | 156 |
| Q89 | Lakeserve 0.2.1 | 1,057 | 1,451 | 79 | 344 |
| Q89 | Polars 2.2.0 | 1,144 | 1,201 | 744 | 156 |
| Q89 | DuckDB 2.0.1 | 1,343 | 1,348 | 73 | 145 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,463 | 2,234 | 1,519 | 144 |
| Q89 | ClickHouse 26.12.12.6 | 2,150 | 3,516 | 378 | 303 |
| Q90 | iceblood 0.4.2 | 428 | 431 | 6 | 14 |
| Q90 | iceblood 0.4.2, no data cache | 449 | 453 | 156 | 13 |
| Q90 | DuckDB 2.0.1, Parquet files | 1,007 | 1,561 | 588 | 13 |
| Q90 | DataFusion 56.0.0, Parquet files | 346 | 1,013 | 352 | 32 |
| Q90 | Lakeserve 0.2.1 | 643 | 1,021 | 39 | 56 |
| Q90 | Polars 2.2.0 | 1,261 | 1,318 | 1,155 | 16 |
| Q90 | DuckDB 2.0.1 | 1,138 | 1,143 | 25 | 13 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 923 | 1,575 | 902 | 24 |
| Q90 | ClickHouse 26.12.12.6 | 2,014 | 3,283 | 629 | 38 |
| Q91 | iceblood 0.4.2 | 607 | 613 | 13 | 19 |
| Q91 | iceblood 0.4.2, no data cache | 554 | 560 | 248 | 17 |
| Q91 | DuckDB 2.0.1, Parquet files | 948 | 2,001 | 591 | 13 |
| Q91 | DataFusion 56.0.0, Parquet files | 1,081 | 2,281 | 1,193 | 14 |
| Q91 | Lakeserve 0.2.1 | 1,076 | 1,679 | 58 | 26 |
| Q91 | Polars 2.2.0 | 960 | 1,021 | 755 | 17 |
| Q91 | Pivot 0.1.2 | 1,778 | 2,520 | 9 | 16 |
| Q91 | DuckDB 2.0.1 | 2,029 | 2,037 | 74 | 13 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,758 | 2,914 | 1,740 | 14 |
| Q91 | ClickHouse 26.12.12.6 | 3,014 | 5,195 | 615 | 34 |
| Q92 | iceblood 0.4.2 | 558 | 561 | 6 | 50 |
| Q92 | iceblood 0.4.2, no data cache | 496 | 499 | 258 | 46 |
| Q92 | DuckDB 2.0.1, Parquet files | 1,072 | 1,521 | 379 | 49 |
| Q92 | DataFusion 56.0.0, Parquet files | 641 | 1,497 | 631 | 85 |
| Q92 | Lakeserve 0.2.1 | 778 | 1,100 | 44 | 100 |
| Q92 | Polars 2.2.0 | 1,907 | 1,964 | 1,848 | 87 |
| Q92 | Pivot 0.1.2 | 838 | 1,086 | 14 | 43 |
| Q92 | DuckDB 2.0.1 | 939 | 943 | 32 | 44 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,238 | 1,779 | 1,247 | 85 |
| Q92 | ClickHouse 26.12.12.6 | 1,882 | 2,807 | 579 | 84 |
| Q93 | iceblood 0.4.2 | 725 | 728 | 18 | 201 |
| Q93 | iceblood 0.4.2, no data cache | 797 | 800 | 365 | 198 |
| Q93 | DuckDB 2.0.1, Parquet files | 985 | 1,445 | 297 | 199 |
| Q93 | DataFusion 56.0.0, Parquet files | 770 | 1,304 | 1,078 | 198 |
| Q93 | Lakeserve 0.2.1 | 1,163 | 1,446 | 88 | 415 |
| Q93 | Polars 2.2.0 | 1,239 | 1,295 | 771 | 198 |
| Q93 | Pivot 0.1.2 | 1,028 | 1,303 | 42 | 197 |
| Q93 | DuckDB 2.0.1 | 1,336 | 1,340 | 100 | 199 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 890 | 1,408 | 855 | 198 |
| Q93 | ClickHouse 26.12.12.6 | 1,805 | 2,680 | 319 | 442 |
| Q94 | iceblood 0.4.2 | 637 | 642 | 11 | 77 |
| Q94 | iceblood 0.4.2, no data cache | 583 | 588 | 274 | 73 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,072 | 1,931 | 453 | 72 |
| Q94 | DataFusion 56.0.0, Parquet files | 920 | 1,812 | 649 | 99 |
| Q94 | Lakeserve 0.2.1 | 867 | 1,334 | 68 | 162 |
| Q94 | Polars 2.2.0 | 1,588 | 1,647 | 1,245 | 100 |
| Q94 | DuckDB 2.0.1 | 1,596 | 1,602 | 66 | 72 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,256 | 2,127 | 1,347 | 82 |
| Q94 | ClickHouse 26.12.12.6 | 2,724 | 4,272 | 777 | 155 |
| Q95 | iceblood 0.4.2 | 728 | 732 | 17 | 77 |
| Q95 | iceblood 0.4.2, no data cache | 718 | 723 | 451 | 74 |
| Q95 | DuckDB 2.0.1, Parquet files | 1,544 | 2,316 | 929 | 72 |
| Q95 | DataFusion 56.0.0, Parquet files | 1,045 | 2,120 | 826 | 118 |
| Q95 | Lakeserve 0.2.1 | 1,040 | 1,546 | 95 | 167 |
| Q95 | Polars 2.2.0 | 1,519 | 1,579 | 1,202 | 99 |
| Q95 | DuckDB 2.0.1 | 1,466 | 1,472 | 132 | 72 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,712 | 2,639 | 1,712 | 91 |
| Q95 | ClickHouse 26.12.12.6 | 4,036 | 5,543 | 1,521 | 152 |
| Q96 | iceblood 0.4.2 | 462 | 465 | 9 | 28 |
| Q96 | iceblood 0.4.2, no data cache | 480 | 483 | 179 | 26 |
| Q96 | DuckDB 2.0.1, Parquet files | 707 | 1,329 | 298 | 28 |
| Q96 | DataFusion 56.0.0, Parquet files | 563 | 1,260 | 543 | 43 |
| Q96 | Lakeserve 0.2.1 | 1,053 | 1,430 | 41 | 195 |
| Q96 | Polars 2.2.0 | 1,001 | 1,060 | 646 | 51 |
| Q96 | Pivot 0.1.2 | 1,018 | 1,350 | 22 | 26 |
| Q96 | DuckDB 2.0.1 | 1,073 | 1,078 | 45 | 28 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,686 | 2,577 | 1,511 | 27 |
| Q96 | ClickHouse 26.12.12.6 | 1,616 | 2,781 | 338 | 192 |
| Q97 | iceblood 0.4.2 | 662 | 665 | 62 | 149 |
| Q97 | iceblood 0.4.2, no data cache | 651 | 654 | 260 | 145 |
| Q97 | DuckDB 2.0.1, Parquet files | 991 | 1,477 | 423 | 147 |
| Q97 | DataFusion 56.0.0, Parquet files | 817 | 1,397 | 1,116 | 157 |
| Q97 | Lakeserve 0.2.1 | 1,012 | 1,309 | 116 | 325 |
| Q97 | Polars 2.2.0 | 1,282 | 1,341 | 1,051 | 157 |
| Q97 | DuckDB 2.0.1 | 1,034 | 1,038 | 130 | 147 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,423 | 2,057 | 1,359 | 141 |
| Q97 | ClickHouse 26.12.12.6 | 1,887 | 2,774 | 468 | 268 |
| Q98 | iceblood 0.4.2 | 613 | 616 | 17 | 172 |
| Q98 | iceblood 0.4.2, no data cache | 667 | 670 | 294 | 168 |
| Q98 | DuckDB 2.0.1, Parquet files | 752 | 1,231 | 294 | 170 |
| Q98 | DataFusion 56.0.0, Parquet files | 679 | 1,366 | 729 | 181 |
| Q98 | Lakeserve 0.2.1 | 1,222 | 1,586 | 120 | 322 |
| Q98 | Polars 2.2.0 | 1,265 | 1,322 | 910 | 181 |
| Q98 | DuckDB 2.0.1 | 1,274 | 1,278 | 95 | 170 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,213 | 1,769 | 1,331 | 170 |
| Q98 | ClickHouse 26.12.12.6 | 2,019 | 3,018 | 296 | 259 |
| Q99 | iceblood 0.4.2 | 444 | 449 | 19 | 35 |
| Q99 | iceblood 0.4.2, no data cache | 468 | 472 | 162 | 34 |
| Q99 | DuckDB 2.0.1, Parquet files | 617 | 1,453 | 394 | 34 |
| Q99 | DataFusion 56.0.0, Parquet files | 620 | 1,571 | 626 | 46 |
| Q99 | Lakeserve 0.2.1 | 625 | 1,077 | 68 | 135 |
| Q99 | Polars 2.2.0 | 780 | 840 | 686 | 51 |
| Q99 | Pivot 0.1.2 | 1,133 | 1,549 | 62 | 37 |
| Q99 | DuckDB 2.0.1 | 1,178 | 1,184 | 56 | 34 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,264 | 2,092 | 1,344 | 38 |
| Q99 | ClickHouse 26.12.12.6 | 1,870 | 3,392 | 417 | 124 |
