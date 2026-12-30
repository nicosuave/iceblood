# TPC-H SF10 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-29. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 3.6 to 20 Gbit/s over 256 connections, with a median of 66 to 77 ms to the first byte.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **692&nbsp;ms** | **87&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **724&nbsp;ms** | **449&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,090&nbsp;ms | 413&nbsp;ms |
| Pivot 0.1.2 | 1,175&nbsp;ms | 40&nbsp;ms |
| Lakeserve 0.2.1 | 1,205&nbsp;ms | 170&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,428&nbsp;ms | 1,397&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,831&nbsp;ms | 1,257&nbsp;ms |
| DuckDB 2.0.1 | 2,057&nbsp;ms | 837&nbsp;ms |
| ClickHouse 26.12.11.7 | 2,200&nbsp;ms | 429&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,440&nbsp;ms | 2,374&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.58x | 4.77x | 1.51x | 0.92x |
| Pivot 0.1.2 | 1.70x | 0.46x | 1.62x | 0.09x |
| Lakeserve 0.2.1 | 1.74x | 1.96x | 1.66x | 0.38x |
| DataFusion 56.0.0, Parquet files | 2.06x | 16.12x | 1.97x | 3.11x |
| Polars 2.2.0, hand-written plans | 2.64x | 14.51x | 2.53x | 2.80x |
| DuckDB 2.0.1 | 2.97x | 9.66x | 2.84x | 1.86x |
| ClickHouse 26.12.11.7 | 3.18x | 4.96x | 3.04x | 0.96x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.52x | 27.40x | 3.37x | 5.29x |

- **Cold** is the first query of a new process, without opening the tables (`CREATE VIEW`, `CREATE TABLE` or attaching a catalog), which already reads metadata. The table below and [the per-query results](tpch-sf10.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 21 of the 22 queries.** On Q1, DuckDB on the Parquet files (614 ms) and Pivot (750 ms) are faster than iceblood (975 ms). Without its data cache, iceblood is slower than DuckDB on the Parquet files on Q1 and Q15, and than Pivot on Q6.
- **Warm, Pivot is the fastest**: 2.2x faster than iceblood by the geometric mean, and faster on 17 of the 22 queries. iceblood asks the store in every query whether the table has changed, which takes at least one round trip: no warm median is below 67 ms. Pivot refreshes its tables in the background, every 30 seconds by default, and answers from what it has. Lakeserve is faster than iceblood on Q11.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: it is 2.80x and 3.11x faster than these two. The others keep data between runs. Pivot and Lakeserve are then faster than iceblood on all 22 queries, ClickHouse on 14, DuckDB on the Parquet files on 13, and DuckDB on Iceberg on 3.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.1** | **940&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **976&nbsp;ms** |
| Pivot 0.1.2 | 1,431&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,575&nbsp;ms |
| Lakeserve 0.2.1 | 1,725&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,845&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 2,076&nbsp;ms |
| DuckDB 2.0.1 | 2,911&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3,046&nbsp;ms |
| ClickHouse 26.12.11.7 | 3,280&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables, Pivot through a local REST catalog because it needs one. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It reads slightly less and is slower here.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.6.0 has no S3 client and no package for Linux on ARM64, blood_sql reads local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.1 | 16.3&nbsp;s | 14.7&nbsp;s | 15.8&nbsp;s | 1.9&nbsp;s | 8.8 GB |
| iceblood 0.4.1, no data cache | 18.7&nbsp;s | 15.7&nbsp;s | 15.9&nbsp;s | 11.0&nbsp;s | 8.5 GB |
| DuckDB 2.0.1, Parquet files | 27.6&nbsp;s | 23.9&nbsp;s | 26.1&nbsp;s | 10.1&nbsp;s | 8.7 GB |
| Pivot 0.1.2 | 31.3&nbsp;s | 26.2&nbsp;s | 28.0&nbsp;s | 1.1&nbsp;s | 8.7 GB |
| Lakeserve 0.2.1 | 31.4&nbsp;s | 26.5&nbsp;s | 28.3&nbsp;s | 4.2&nbsp;s | 14.2 GB |
| DataFusion 56.0.0, Parquet files | 39.1&nbsp;s | 33.9&nbsp;s | 33.9&nbsp;s | 34.1&nbsp;s | 10.8 GB |
| Polars 2.2.0, hand-written plans | 46.4&nbsp;s | 39.9&nbsp;s | 39.9&nbsp;s | 28.9&nbsp;s | 9.6 GB |
| DuckDB 2.0.1 | 53.4&nbsp;s | 47.7&nbsp;s | 47.8&nbsp;s | 20.7&nbsp;s | 8.7 GB |
| ClickHouse 26.12.11.7 | 56.7&nbsp;s | 49.3&nbsp;s | 50.7&nbsp;s | 10.3&nbsp;s | 13.3 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 67.8&nbsp;s | 55.6&nbsp;s | 58.7&nbsp;s | 58.3&nbsp;s | 10.3 GB |

Received data is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.1, DuckDB 2.0.1, ClickHouse 26.12.11.7, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.1 | 975 | 1,071 | 83 | 439 |
| Q1 | iceblood 0.4.1, no data cache | 736 | 828 | 409 | 434 |
| Q1 | DuckDB 2.0.1, Parquet files | 614 | 815 | 248 | 432 |
| Q1 | Pivot 0.1.2 | 750 | 844 | 149 | 429 |
| Q1 | Lakeserve 0.2.1 | 994 | 1,193 | 211 | 537 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,190 | 1,438 | 1,427 | 431 |
| Q1 | Polars 2.2.0, hand-written plans | 1,599 | 1,613 | 1,002 | 431 |
| Q1 | DuckDB 2.0.1 | 1,222 | 1,490 | 372 | 432 |
| Q1 | ClickHouse 26.12.11.7 | 1,167 | 1,587 | 301 | 508 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,867 | 2,133 | 1,774 | 431 |
| Q2 | iceblood 0.4.1 | 416 | 791 | 87 | 54 |
| Q2 | iceblood 0.4.1, no data cache | 428 | 803 | 308 | 54 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,361 | 2,105 | 764 | 53 |
| Q2 | Pivot 0.1.2 | 1,308 | 1,799 | 14 | 53 |
| Q2 | Lakeserve 0.2.1 | 1,057 | 1,900 | 92 | 107 |
| Q2 | DataFusion 56.0.0, Parquet files | 1,060 | 2,030 | 1,020 | 100 |
| Q2 | Polars 2.2.0, hand-written plans | 1,516 | 1,530 | 1,024 | 57 |
| Q2 | DuckDB 2.0.1 | 3,246 | 4,903 | 1,541 | 53 |
| Q2 | ClickHouse 26.12.11.7 | 2,702 | 4,732 | 750 | 86 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,811 | 2,700 | 1,657 | 97 |
| Q3 | iceblood 0.4.1 | 1,051 | 1,310 | 99 | 458 |
| Q3 | iceblood 0.4.1, no data cache | 1,137 | 1,390 | 724 | 458 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,196 | 1,723 | 375 | 457 |
| Q3 | Pivot 0.1.2 | 1,271 | 1,512 | 37 | 454 |
| Q3 | Lakeserve 0.2.1 | 1,316 | 1,848 | 196 | 878 |
| Q3 | DataFusion 56.0.0, Parquet files | 1,365 | 1,985 | 1,565 | 496 |
| Q3 | Polars 2.2.0, hand-written plans | 2,331 | 2,345 | 1,691 | 497 |
| Q3 | DuckDB 2.0.1 | 2,133 | 3,093 | 814 | 457 |
| Q3 | ClickHouse 26.12.11.7 | 2,224 | 3,222 | 389 | 786 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,176 | 3,852 | 2,851 | 455 |
| Q4 | iceblood 0.4.1 | 606 | 755 | 79 | 254 |
| Q4 | iceblood 0.4.1, no data cache | 639 | 780 | 323 | 232 |
| Q4 | DuckDB 2.0.1, Parquet files | 938 | 1,263 | 234 | 255 |
| Q4 | Pivot 0.1.2 | 885 | 1,095 | 32 | 252 |
| Q4 | Lakeserve 0.2.1 | 1,012 | 1,424 | 103 | 596 |
| Q4 | DataFusion 56.0.0, Parquet files | 992 | 1,504 | 1,029 | 254 |
| Q4 | Polars 2.2.0, hand-written plans | 1,275 | 1,289 | 874 | 254 |
| Q4 | DuckDB 2.0.1 | 1,573 | 2,170 | 555 | 255 |
| Q4 | ClickHouse 26.12.11.7 | 1,742 | 2,482 | 213 | 449 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,736 | 2,085 | 1,539 | 254 |
| Q5 | iceblood 0.4.1 | 807 | 1,236 | 94 | 520 |
| Q5 | iceblood 0.4.1, no data cache | 699 | 1,086 | 449 | 517 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,446 | 2,461 | 598 | 514 |
| Q5 | Pivot 0.1.2 | 1,907 | 2,467 | 49 | 511 |
| Q5 | Lakeserve 0.2.1 | 1,742 | 2,707 | 208 | 891 |
| Q5 | DataFusion 56.0.0, Parquet files | 1,644 | 2,698 | 1,715 | 569 |
| Q5 | Polars 2.2.0, hand-written plans | 2,249 | 2,263 | 1,414 | 570 |
| Q5 | DuckDB 2.0.1 | 3,642 | 5,226 | 1,529 | 514 |
| Q5 | ClickHouse 26.12.11.7 | 3,576 | 5,696 | 590 | 958 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,596 | 3,536 | 2,714 | 569 |
| Q6 | iceblood 0.4.1 | 571 | 653 | 67 | 393 |
| Q6 | iceblood 0.4.1, no data cache | 682 | 761 | 441 | 391 |
| Q6 | DuckDB 2.0.1, Parquet files | 747 | 905 | 142 | 391 |
| Q6 | Pivot 0.1.2 | 646 | 732 | 17 | 389 |
| Q6 | Lakeserve 0.2.1 | 703 | 891 | 85 | 535 |
| Q6 | DataFusion 56.0.0, Parquet files | 882 | 1,273 | 856 | 431 |
| Q6 | Polars 2.2.0, hand-written plans | 1,486 | 1,500 | 837 | 431 |
| Q6 | DuckDB 2.0.1 | 1,029 | 1,337 | 281 | 392 |
| Q6 | ClickHouse 26.12.11.7 | 1,438 | 1,786 | 152 | 508 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,267 | 2,493 | 2,460 | 390 |
| Q7 | iceblood 0.4.1 | 791 | 1,142 | 113 | 589 |
| Q7 | iceblood 0.4.1, no data cache | 982 | 1,421 | 668 | 588 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,275 | 2,004 | 571 | 585 |
| Q7 | Pivot 0.1.2 | 1,733 | 2,134 | 40 | 582 |
| Q7 | Lakeserve 0.2.1 | 1,654 | 2,444 | 246 | 972 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,822 | 2,637 | 1,631 | 681 |
| Q7 | Polars 2.2.0, hand-written plans | 2,068 | 2,082 | 1,424 | 681 |
| Q7 | DuckDB 2.0.1 | 3,069 | 4,709 | 1,296 | 585 |
| Q7 | ClickHouse 26.12.11.7 | 2,810 | 4,515 | 630 | 1,005 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,723 | 4,586 | 3,667 | 583 |
| Q8 | iceblood 0.4.1 | 908 | 1,386 | 114 | 740 |
| Q8 | iceblood 0.4.1, no data cache | 1,324 | 1,921 | 758 | 738 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,777 | 2,957 | 779 | 732 |
| Q8 | Pivot 0.1.2 | 2,260 | 2,845 | 39 | 729 |
| Q8 | Lakeserve 0.2.1 | 1,862 | 2,994 | 260 | 992 |
| Q8 | DataFusion 56.0.0, Parquet files | 2,380 | 3,673 | 1,889 | 787 |
| Q8 | Polars 2.2.0, hand-written plans | 2,844 | 2,858 | 2,192 | 788 |
| Q8 | DuckDB 2.0.1 | 3,951 | 6,110 | 1,758 | 732 |
| Q8 | ClickHouse 26.12.11.7 | 4,050 | 6,507 | 783 | 968 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,620 | 4,962 | 3,546 | 731 |
| Q9 | iceblood 0.4.1 | 946 | 1,367 | 92 | 788 |
| Q9 | iceblood 0.4.1, no data cache | 862 | 1,302 | 947 | 789 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,744 | 2,637 | 829 | 783 |
| Q9 | Pivot 0.1.2 | 2,503 | 2,989 | 130 | 779 |
| Q9 | Lakeserve 0.2.1 | 2,082 | 3,089 | 389 | 1,031 |
| Q9 | DataFusion 56.0.0, Parquet files | 1,981 | 3,262 | 1,911 | 793 |
| Q9 | Polars 2.2.0, hand-written plans | 2,818 | 2,831 | 2,055 | 793 |
| Q9 | DuckDB 2.0.1 | 3,596 | 5,354 | 1,683 | 783 |
| Q9 | ClickHouse 26.12.11.7 | 3,700 | 5,708 | 719 | 948 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,020 | 5,038 | 3,572 | 784 |
| Q10 | iceblood 0.4.1 | 884 | 1,186 | 98 | 436 |
| Q10 | iceblood 0.4.1, no data cache | 943 | 1,243 | 536 | 357 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,723 | 2,466 | 719 | 453 |
| Q10 | Pivot 0.1.2 | 2,038 | 2,421 | 48 | 451 |
| Q10 | Lakeserve 0.2.1 | 1,889 | 2,511 | 400 | 831 |
| Q10 | DataFusion 56.0.0, Parquet files | 2,321 | 2,946 | 2,105 | 478 |
| Q10 | Polars 2.2.0, hand-written plans | 2,420 | 2,434 | 1,687 | 477 |
| Q10 | DuckDB 2.0.1 | 3,040 | 4,161 | 1,296 | 454 |
| Q10 | ClickHouse 26.12.11.7 | 3,183 | 4,719 | 557 | 744 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,934 | 4,574 | 3,334 | 454 |
| Q11 | iceblood 0.4.1 | 363 | 607 | 77 | 63 |
| Q11 | iceblood 0.4.1, no data cache | 439 | 721 | 200 | 59 |
| Q11 | DuckDB 2.0.1, Parquet files | 758 | 1,183 | 451 | 57 |
| Q11 | Pivot 0.1.2 | 902 | 1,162 | 14 | 56 |
| Q11 | Lakeserve 0.2.1 | 770 | 1,286 | 56 | 82 |
| Q11 | DataFusion 56.0.0, Parquet files | 756 | 1,369 | 522 | 111 |
| Q11 | Polars 2.2.0, hand-written plans | 1,437 | 1,451 | 929 | 57 |
| Q11 | DuckDB 2.0.1 | 1,800 | 2,714 | 883 | 57 |
| Q11 | ClickHouse 26.12.11.7 | 1,598 | 2,652 | 496 | 72 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 936 | 1,423 | 933 | 111 |
| Q12 | iceblood 0.4.1 | 779 | 921 | 75 | 348 |
| Q12 | iceblood 0.4.1, no data cache | 767 | 926 | 155 | 184 |
| Q12 | DuckDB 2.0.1, Parquet files | 976 | 1,251 | 248 | 349 |
| Q12 | Pivot 0.1.2 | 914 | 1,075 | 32 | 347 |
| Q12 | Lakeserve 0.2.1 | 1,160 | 1,537 | 97 | 726 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,614 | 2,056 | 1,642 | 363 |
| Q12 | Polars 2.2.0, hand-written plans | 1,717 | 1,730 | 1,311 | 363 |
| Q12 | DuckDB 2.0.1 | 1,536 | 2,108 | 538 | 349 |
| Q12 | ClickHouse 26.12.11.7 | 1,898 | 2,627 | 352 | 565 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,112 | 3,518 | 3,314 | 347 |
| Q13 | iceblood 0.4.1 | 586 | 775 | 79 | 266 |
| Q13 | iceblood 0.4.1, no data cache | 637 | 806 | 352 | 266 |
| Q13 | DuckDB 2.0.1, Parquet files | 825 | 1,157 | 486 | 279 |
| Q13 | Pivot 0.1.2 | 824 | 1,027 | 103 | 278 |
| Q13 | Lakeserve 0.2.1 | 913 | 1,239 | 235 | 324 |
| Q13 | DataFusion 56.0.0, Parquet files | 916 | 1,280 | 794 | 279 |
| Q13 | Polars 2.2.0, hand-written plans | 1,454 | 1,468 | 1,038 | 266 |
| Q13 | DuckDB 2.0.1 | 1,569 | 2,121 | 784 | 279 |
| Q13 | ClickHouse 26.12.11.7 | 1,737 | 2,471 | 331 | 308 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,238 | 1,583 | 1,166 | 279 |
| Q14 | iceblood 0.4.1 | 640 | 818 | 81 | 562 |
| Q14 | iceblood 0.4.1, no data cache | 603 | 747 | 482 | 567 |
| Q14 | DuckDB 2.0.1, Parquet files | 970 | 1,308 | 312 | 563 |
| Q14 | Pivot 0.1.2 | 882 | 1,050 | 21 | 560 |
| Q14 | Lakeserve 0.2.1 | 976 | 1,324 | 159 | 895 |
| Q14 | DataFusion 56.0.0, Parquet files | 1,188 | 1,544 | 1,250 | 602 |
| Q14 | Polars 2.2.0, hand-written plans | 1,478 | 1,492 | 1,057 | 602 |
| Q14 | DuckDB 2.0.1 | 1,713 | 2,278 | 562 | 563 |
| Q14 | ClickHouse 26.12.11.7 | 1,863 | 2,650 | 264 | 897 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,675 | 2,048 | 1,808 | 561 |
| Q15 | iceblood 0.4.1 | 652 | 804 | 77 | 500 |
| Q15 | iceblood 0.4.1, no data cache | 684 | 835 | 434 | 504 |
| Q15 | DuckDB 2.0.1, Parquet files | 656 | 1,000 | 222 | 499 |
| Q15 | Pivot 0.1.2 | 797 | 956 | 25 | 496 |
| Q15 | Lakeserve 0.2.1 | 1,170 | 1,566 | 215 | 721 |
| Q15 | DataFusion 56.0.0, Parquet files | 2,337 | 2,799 | 2,165 | 1,182 |
| Q15 | Polars 2.2.0, hand-written plans | 1,782 | 1,796 | 994 | 594 |
| Q15 | DuckDB 2.0.1 | 1,298 | 1,844 | 485 | 499 |
| Q15 | ClickHouse 26.12.11.7 | 1,642 | 2,302 | 405 | 687 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,085 | 3,487 | 3,225 | 1,099 |
| Q16 | iceblood 0.4.1 | 451 | 741 | 74 | 34 |
| Q16 | iceblood 0.4.1, no data cache | 455 | 754 | 168 | 27 |
| Q16 | DuckDB 2.0.1, Parquet files | 930 | 1,542 | 299 | 30 |
| Q16 | Pivot 0.1.2 | 896 | 1,193 | 43 | 29 |
| Q16 | Lakeserve 0.2.1 | 906 | 1,566 | 88 | 63 |
| Q16 | DataFusion 56.0.0, Parquet files | 490 | 1,168 | 586 | 31 |
| Q16 | Polars 2.2.0, hand-written plans | 1,458 | 1,472 | 915 | 30 |
| Q16 | DuckDB 2.0.1 | 1,737 | 2,834 | 754 | 30 |
| Q16 | ClickHouse 26.12.11.7 | 1,559 | 3,009 | 310 | 52 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,016 | 1,694 | 986 | 31 |
| Q17 | iceblood 0.4.1 | 812 | 978 | 81 | 494 |
| Q17 | iceblood 0.4.1, no data cache | 794 | 934 | 572 | 497 |
| Q17 | DuckDB 2.0.1, Parquet files | 1,102 | 1,455 | 378 | 489 |
| Q17 | Pivot 0.1.2 | 997 | 1,159 | 24 | 486 |
| Q17 | Lakeserve 0.2.1 | 1,189 | 1,548 | 152 | 771 |
| Q17 | DataFusion 56.0.0, Parquet files | 2,372 | 2,770 | 2,108 | 749 |
| Q17 | Polars 2.2.0, hand-written plans | 1,806 | 1,819 | 1,208 | 488 |
| Q17 | DuckDB 2.0.1 | 1,698 | 2,258 | 676 | 489 |
| Q17 | ClickHouse 26.12.11.7 | 2,429 | 3,186 | 450 | 749 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,195 | 3,566 | 3,115 | 749 |
| Q18 | iceblood 0.4.1 | 811 | 1,039 | 85 | 225 |
| Q18 | iceblood 0.4.1, no data cache | 891 | 1,108 | 1,035 | 223 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,255 | 1,807 | 529 | 224 |
| Q18 | Pivot 0.1.2 | 1,263 | 1,560 | 91 | 222 |
| Q18 | Lakeserve 0.2.1 | 1,269 | 1,738 | 280 | 482 |
| Q18 | DataFusion 56.0.0, Parquet files | 2,206 | 2,910 | 2,034 | 293 |
| Q18 | Polars 2.2.0, hand-written plans | 1,926 | 1,940 | 1,407 | 227 |
| Q18 | DuckDB 2.0.1 | 2,146 | 2,985 | 979 | 224 |
| Q18 | ClickHouse 26.12.11.7 | 2,241 | 3,320 | 501 | 405 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,858 | 3,422 | 2,715 | 291 |
| Q19 | iceblood 0.4.1 | 802 | 951 | 82 | 561 |
| Q19 | iceblood 0.4.1, no data cache | 886 | 1,062 | 526 | 556 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,043 | 1,403 | 299 | 557 |
| Q19 | Pivot 0.1.2 | 927 | 1,083 | 28 | 555 |
| Q19 | Lakeserve 0.2.1 | 1,263 | 1,579 | 182 | 980 |
| Q19 | DataFusion 56.0.0, Parquet files | 2,200 | 2,571 | 2,247 | 557 |
| Q19 | Polars 2.2.0, hand-written plans | 1,585 | 1,599 | 1,023 | 557 |
| Q19 | DuckDB 2.0.1 | 1,775 | 2,338 | 595 | 557 |
| Q19 | ClickHouse 26.12.11.7 | 1,973 | 2,674 | 375 | 900 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,982 | 4,327 | 3,929 | 556 |
| Q20 | iceblood 0.4.1 | 670 | 1,047 | 93 | 573 |
| Q20 | iceblood 0.4.1, no data cache | 810 | 1,163 | 591 | 572 |
| Q20 | DuckDB 2.0.1, Parquet files | 1,514 | 2,260 | 505 | 571 |
| Q20 | Pivot 0.1.2 | 1,833 | 2,229 | 30 | 568 |
| Q20 | Lakeserve 0.2.1 | 1,529 | 2,330 | 189 | 866 |
| Q20 | DataFusion 56.0.0, Parquet files | 1,406 | 2,253 | 1,635 | 579 |
| Q20 | Polars 2.2.0, hand-written plans | 2,373 | 2,387 | 1,914 | 579 |
| Q20 | DuckDB 2.0.1 | 2,648 | 4,103 | 1,227 | 571 |
| Q20 | ClickHouse 26.12.11.7 | 3,189 | 4,977 | 515 | 753 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,246 | 4,070 | 3,019 | 570 |
| Q21 | iceblood 0.4.1 | 737 | 1,020 | 129 | 385 |
| Q21 | iceblood 0.4.1, no data cache | 662 | 947 | 508 | 381 |
| Q21 | DuckDB 2.0.1, Parquet files | 1,423 | 1,975 | 695 | 380 |
| Q21 | Pivot 0.1.2 | 1,417 | 1,717 | 136 | 378 |
| Q21 | Lakeserve 0.2.1 | 1,200 | 1,853 | 251 | 852 |
| Q21 | DataFusion 56.0.0, Parquet files | 2,818 | 3,502 | 3,307 | 908 |
| Q21 | Polars 2.2.0, hand-written plans | 2,484 | 2,497 | 1,841 | 741 |
| Q21 | DuckDB 2.0.1 | 2,584 | 3,790 | 1,445 | 380 |
| Q21 | ClickHouse 26.12.11.7 | 3,051 | 4,555 | 859 | 828 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,311 | 6,113 | 5,874 | 908 |
| Q22 | iceblood 0.4.1 | 527 | 678 | 72 | 75 |
| Q22 | iceblood 0.4.1, no data cache | 528 | 721 | 408 | 75 |
| Q22 | DuckDB 2.0.1, Parquet files | 869 | 1,193 | 407 | 72 |
| Q22 | Pivot 0.1.2 | 990 | 1,164 | 38 | 72 |
| Q22 | Lakeserve 0.2.1 | 996 | 1,368 | 125 | 119 |
| Q22 | DataFusion 56.0.0, Parquet files | 740 | 1,145 | 654 | 90 |
| Q22 | Polars 2.2.0, hand-written plans | 1,387 | 1,401 | 1,065 | 73 |
| Q22 | DuckDB 2.0.1 | 1,585 | 2,086 | 674 | 73 |
| Q22 | ClickHouse 26.12.11.7 | 1,552 | 2,283 | 354 | 114 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,197 | 1,626 | 1,123 | 90 |
