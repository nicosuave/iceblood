# TPC-H SF10 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 7.0 to 18.8 Gbit/s over 256 connections, with a median of 67 to 77 ms to the first byte.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **810&nbsp;ms** | **27&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **776&nbsp;ms** | **447&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,077&nbsp;ms | 413&nbsp;ms |
| Pivot 0.1.2 | 1,196&nbsp;ms | 40&nbsp;ms |
| Lakeserve 0.2.1 | 1,211&nbsp;ms | 168&nbsp;ms |
| DuckDB 2.0.1 | 1,376&nbsp;ms | 172&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,396&nbsp;ms | 1,090&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,420&nbsp;ms | 1,425&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,244&nbsp;ms | 485&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,393&nbsp;ms | 2,413&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.33x | 15.21x | 1.39x | 0.92x |
| Pivot 0.1.2 | 1.48x | 1.46x | 1.54x | 0.09x |
| Lakeserve 0.2.1 | 1.50x | 6.18x | 1.56x | 0.38x |
| DuckDB 2.0.1 | 1.70x | 6.34x | 1.77x | 0.39x |
| Polars 2.2.0, hand-written plans | 1.72x | 40.11x | 1.80x | 2.44x |
| DataFusion 56.0.0, Parquet files | 1.75x | 52.45x | 1.83x | 3.19x |
| ClickHouse 26.12.12.6 | 2.77x | 17.86x | 2.89x | 1.08x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.96x | 88.80x | 3.08x | 5.40x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpch-sf10.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 18 of the 22 queries.** Faster than it: DuckDB on the Parquet files on Q1 (607 ms vs. 864 ms), Q6 (509 ms vs. 879 ms), Q14 (870 ms vs. 921 ms), Q15 (672 ms vs. 736 ms); Pivot on Q1 (574 ms vs. 864 ms), Q6 (603 ms vs. 879 ms); Lakeserve on Q1 (837 ms vs. 864 ms), Q6 (788 ms vs. 879 ms); DuckDB on Iceberg on Q1 (848 ms vs. 864 ms), Q6 (652 ms vs. 879 ms). Without its data cache, iceblood is slower than DuckDB on the Parquet files on 3 of 22, Pivot on 3 of 22, DuckDB on Iceberg on 1 of 22.
- **Warm, iceblood has the lowest mean time**; Pivot's is 1.46x as long. Pivot is faster on 5 of the 22 queries: Q2 (13 ms vs. 16 ms), Q3 (37 ms vs. 40 ms), Q7 (40 ms vs. 47 ms), Q8 (38 ms vs. 48 ms), Q20 (29 ms vs. 34 ms). iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: it is 2.44x and 3.19x faster than these two. The others keep data between runs, and are then faster than iceblood: Pivot on 22 of 22, Lakeserve on 22 of 22, DuckDB on Iceberg on 21 of 22, ClickHouse on 13 of 22, DuckDB on the Parquet files on 12 of 22.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.2** | **813&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **780&nbsp;ms** |
| DuckDB 2.0.1 | 1,380&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,409&nbsp;ms |
| Pivot 0.1.2 | 1,462&nbsp;ms |
| Lakeserve 0.2.1 | 1,501&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,542&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 2,065&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3,036&nbsp;ms |
| ClickHouse 26.12.12.6 | 3,135&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, ClickHouse, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 1.7x slower here by the geometric mean.
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.2 and blood_sql read local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.2 | 17.9&nbsp;s | 18.1&nbsp;s | 19.0&nbsp;s | 0.8&nbsp;s | 8.8 GB |
| iceblood 0.4.2, no data cache | 17.4&nbsp;s | 18.0&nbsp;s | 17.9&nbsp;s | 10.8&nbsp;s | 8.5 GB |
| DuckDB 2.0.1, Parquet files | 24.7&nbsp;s | 27.2&nbsp;s | 25.6&nbsp;s | 10.0&nbsp;s | 8.7 GB |
| Pivot 0.1.2 | 27.5&nbsp;s | 28.0&nbsp;s | 29.7&nbsp;s | 1.1&nbsp;s | 8.7 GB |
| Lakeserve 0.2.1 | 28.4&nbsp;s | 27.3&nbsp;s | 29.2&nbsp;s | 4.2&nbsp;s | 14.3 GB |
| DuckDB 2.0.1 | 32.0&nbsp;s | 33.1&nbsp;s | 32.7&nbsp;s | 4.5&nbsp;s | 8.7 GB |
| Polars 2.2.0, hand-written plans | 31.3&nbsp;s | 32.5&nbsp;s | 33.2&nbsp;s | 25.7&nbsp;s | 9.6 GB |
| DataFusion 56.0.0, Parquet files | 33.9&nbsp;s | 34.9&nbsp;s | 35.1&nbsp;s | 34.7&nbsp;s | 10.8 GB |
| ClickHouse 26.12.12.6 | 52.6&nbsp;s | 53.9&nbsp;s | 57.8&nbsp;s | 11.9&nbsp;s | 13.3 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 59.6&nbsp;s | 59.1&nbsp;s | 59.9&nbsp;s | 59.4&nbsp;s | 10.3 GB |

- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.2 | 864 | 866 | 72 | 432 |
| Q1 | iceblood 0.4.2, no data cache | 733 | 735 | 421 | 432 |
| Q1 | DuckDB 2.0.1, Parquet files | 607 | 775 | 246 | 432 |
| Q1 | Pivot 0.1.2 | 574 | 668 | 150 | 429 |
| Q1 | Lakeserve 0.2.1 | 837 | 958 | 211 | 540 |
| Q1 | DuckDB 2.0.1 | 848 | 850 | 185 | 432 |
| Q1 | Polars 2.2.0, hand-written plans | 1,244 | 1,256 | 837 | 431 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,405 | 1,663 | 1,218 | 431 |
| Q1 | ClickHouse 26.12.12.6 | 1,119 | 1,410 | 299 | 508 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,682 | 1,955 | 1,785 | 431 |
| Q2 | iceblood 0.4.2 | 636 | 640 | 16 | 56 |
| Q2 | iceblood 0.4.2, no data cache | 551 | 555 | 368 | 55 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,215 | 1,862 | 674 | 53 |
| Q2 | Pivot 0.1.2 | 1,301 | 1,740 | 13 | 53 |
| Q2 | Lakeserve 0.2.1 | 970 | 1,388 | 97 | 110 |
| Q2 | DuckDB 2.0.1 | 1,586 | 1,592 | 57 | 53 |
| Q2 | Polars 2.2.0, hand-written plans | 1,001 | 1,013 | 932 | 57 |
| Q2 | DataFusion 56.0.0, Parquet files | 792 | 1,693 | 928 | 100 |
| Q2 | ClickHouse 26.12.12.6 | 2,987 | 4,552 | 993 | 86 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,647 | 2,463 | 1,546 | 97 |
| Q3 | iceblood 0.4.2 | 1,070 | 1,073 | 40 | 461 |
| Q3 | iceblood 0.4.2, no data cache | 1,000 | 1,003 | 679 | 457 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,308 | 1,754 | 393 | 457 |
| Q3 | Pivot 0.1.2 | 1,459 | 1,775 | 37 | 454 |
| Q3 | Lakeserve 0.2.1 | 1,088 | 1,370 | 191 | 877 |
| Q3 | DuckDB 2.0.1 | 1,474 | 1,478 | 183 | 457 |
| Q3 | Polars 2.2.0, hand-written plans | 1,680 | 1,693 | 1,308 | 496 |
| Q3 | DataFusion 56.0.0, Parquet files | 1,485 | 2,004 | 1,353 | 496 |
| Q3 | ClickHouse 26.12.12.6 | 3,025 | 3,861 | 394 | 786 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,884 | 3,399 | 3,014 | 455 |
| Q4 | iceblood 0.4.2 | 730 | 732 | 18 | 257 |
| Q4 | iceblood 0.4.2, no data cache | 781 | 783 | 362 | 233 |
| Q4 | DuckDB 2.0.1, Parquet files | 957 | 1,417 | 250 | 255 |
| Q4 | Pivot 0.1.2 | 995 | 1,170 | 32 | 252 |
| Q4 | Lakeserve 0.2.1 | 1,013 | 1,223 | 98 | 598 |
| Q4 | DuckDB 2.0.1 | 1,292 | 1,295 | 116 | 255 |
| Q4 | Polars 2.2.0, hand-written plans | 938 | 950 | 741 | 254 |
| Q4 | DataFusion 56.0.0, Parquet files | 1,058 | 1,490 | 1,181 | 254 |
| Q4 | ClickHouse 26.12.12.6 | 1,903 | 2,441 | 292 | 449 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,583 | 2,210 | 1,687 | 254 |
| Q5 | iceblood 0.4.2 | 791 | 796 | 44 | 521 |
| Q5 | iceblood 0.4.2, no data cache | 820 | 824 | 448 | 518 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,474 | 2,311 | 574 | 514 |
| Q5 | Pivot 0.1.2 | 1,849 | 2,313 | 49 | 511 |
| Q5 | Lakeserve 0.2.1 | 1,343 | 1,819 | 203 | 890 |
| Q5 | DuckDB 2.0.1 | 2,214 | 2,221 | 203 | 514 |
| Q5 | Polars 2.2.0, hand-written plans | 1,853 | 1,865 | 1,565 | 569 |
| Q5 | DataFusion 56.0.0, Parquet files | 1,472 | 2,549 | 1,595 | 569 |
| Q5 | ClickHouse 26.12.12.6 | 3,506 | 5,439 | 629 | 958 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,665 | 3,653 | 2,618 | 569 |
| Q6 | iceblood 0.4.2 | 879 | 881 | 10 | 391 |
| Q6 | iceblood 0.4.2, no data cache | 714 | 716 | 400 | 393 |
| Q6 | DuckDB 2.0.1, Parquet files | 509 | 688 | 141 | 391 |
| Q6 | Pivot 0.1.2 | 603 | 675 | 17 | 389 |
| Q6 | Lakeserve 0.2.1 | 788 | 911 | 82 | 536 |
| Q6 | DuckDB 2.0.1 | 652 | 654 | 80 | 392 |
| Q6 | Polars 2.2.0, hand-written plans | 1,222 | 1,235 | 803 | 431 |
| Q6 | DataFusion 56.0.0, Parquet files | 1,059 | 1,350 | 1,168 | 431 |
| Q6 | ClickHouse 26.12.12.6 | 1,109 | 1,419 | 159 | 508 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,400 | 2,631 | 2,202 | 390 |
| Q7 | iceblood 0.4.2 | 883 | 887 | 47 | 592 |
| Q7 | iceblood 0.4.2, no data cache | 763 | 767 | 634 | 591 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,426 | 2,150 | 584 | 585 |
| Q7 | Pivot 0.1.2 | 1,595 | 1,981 | 40 | 582 |
| Q7 | Lakeserve 0.2.1 | 1,688 | 2,135 | 227 | 971 |
| Q7 | DuckDB 2.0.1 | 1,762 | 1,768 | 191 | 585 |
| Q7 | Polars 2.2.0, hand-written plans | 1,784 | 1,796 | 1,390 | 681 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,872 | 2,637 | 1,764 | 681 |
| Q7 | ClickHouse 26.12.12.6 | 2,980 | 4,356 | 626 | 1,005 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,505 | 4,454 | 3,440 | 583 |
| Q8 | iceblood 0.4.2 | 964 | 970 | 48 | 742 |
| Q8 | iceblood 0.4.2, no data cache | 1,008 | 1,013 | 552 | 738 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,717 | 2,827 | 765 | 732 |
| Q8 | Pivot 0.1.2 | 2,332 | 2,946 | 38 | 729 |
| Q8 | Lakeserve 0.2.1 | 1,708 | 2,276 | 267 | 989 |
| Q8 | DuckDB 2.0.1 | 2,403 | 2,411 | 239 | 732 |
| Q8 | Polars 2.2.0, hand-written plans | 2,053 | 2,065 | 2,107 | 788 |
| Q8 | DataFusion 56.0.0, Parquet files | 2,093 | 3,385 | 2,044 | 787 |
| Q8 | ClickHouse 26.12.12.6 | 4,061 | 6,092 | 794 | 968 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,512 | 4,671 | 3,631 | 731 |
| Q9 | iceblood 0.4.2 | 1,140 | 1,145 | 81 | 799 |
| Q9 | iceblood 0.4.2, no data cache | 1,114 | 1,119 | 942 | 790 |
| Q9 | DuckDB 2.0.1, Parquet files | 2,064 | 2,918 | 812 | 783 |
| Q9 | Pivot 0.1.2 | 2,527 | 3,061 | 129 | 779 |
| Q9 | Lakeserve 0.2.1 | 2,124 | 2,615 | 383 | 1,037 |
| Q9 | DuckDB 2.0.1 | 2,141 | 2,148 | 433 | 783 |
| Q9 | Polars 2.2.0, hand-written plans | 2,099 | 2,111 | 2,186 | 793 |
| Q9 | DataFusion 56.0.0, Parquet files | 1,875 | 2,950 | 1,852 | 793 |
| Q9 | ClickHouse 26.12.12.6 | 3,500 | 5,145 | 770 | 948 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,759 | 4,896 | 3,920 | 784 |
| Q10 | iceblood 0.4.2 | 1,261 | 1,264 | 37 | 411 |
| Q10 | iceblood 0.4.2, no data cache | 1,091 | 1,094 | 581 | 356 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,617 | 2,195 | 719 | 454 |
| Q10 | Pivot 0.1.2 | 1,518 | 1,870 | 49 | 451 |
| Q10 | Lakeserve 0.2.1 | 1,636 | 1,971 | 395 | 831 |
| Q10 | DuckDB 2.0.1 | 2,218 | 2,223 | 468 | 454 |
| Q10 | Polars 2.2.0, hand-written plans | 1,802 | 1,815 | 1,957 | 477 |
| Q10 | DataFusion 56.0.0, Parquet files | 2,300 | 3,069 | 2,304 | 478 |
| Q10 | ClickHouse 26.12.12.6 | 3,296 | 4,524 | 567 | 744 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,698 | 4,494 | 3,588 | 454 |
| Q11 | iceblood 0.4.2 | 477 | 480 | 9 | 63 |
| Q11 | iceblood 0.4.2, no data cache | 456 | 459 | 195 | 59 |
| Q11 | DuckDB 2.0.1, Parquet files | 785 | 1,219 | 429 | 57 |
| Q11 | Pivot 0.1.2 | 1,065 | 1,327 | 14 | 56 |
| Q11 | Lakeserve 0.2.1 | 792 | 1,076 | 50 | 86 |
| Q11 | DuckDB 2.0.1 | 990 | 994 | 39 | 57 |
| Q11 | Polars 2.2.0, hand-written plans | 859 | 871 | 739 | 57 |
| Q11 | DataFusion 56.0.0, Parquet files | 660 | 1,177 | 641 | 111 |
| Q11 | ClickHouse 26.12.12.6 | 1,440 | 2,278 | 507 | 72 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 958 | 1,480 | 1,155 | 111 |
| Q12 | iceblood 0.4.2 | 793 | 796 | 10 | 349 |
| Q12 | iceblood 0.4.2, no data cache | 736 | 743 | 172 | 185 |
| Q12 | DuckDB 2.0.1, Parquet files | 985 | 1,402 | 251 | 349 |
| Q12 | Pivot 0.1.2 | 1,055 | 1,246 | 31 | 347 |
| Q12 | Lakeserve 0.2.1 | 1,316 | 1,508 | 97 | 722 |
| Q12 | DuckDB 2.0.1 | 1,167 | 1,170 | 123 | 349 |
| Q12 | Polars 2.2.0, hand-written plans | 1,435 | 1,447 | 958 | 363 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,487 | 1,949 | 1,438 | 363 |
| Q12 | ClickHouse 26.12.12.6 | 1,972 | 2,555 | 360 | 565 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,040 | 3,444 | 3,034 | 347 |
| Q13 | iceblood 0.4.2 | 667 | 670 | 54 | 270 |
| Q13 | iceblood 0.4.2, no data cache | 691 | 694 | 441 | 267 |
| Q13 | DuckDB 2.0.1, Parquet files | 953 | 1,239 | 482 | 279 |
| Q13 | Pivot 0.1.2 | 958 | 1,176 | 103 | 278 |
| Q13 | Lakeserve 0.2.1 | 1,149 | 1,385 | 238 | 326 |
| Q13 | DuckDB 2.0.1 | 1,281 | 1,284 | 362 | 279 |
| Q13 | Polars 2.2.0, hand-written plans | 1,383 | 1,395 | 1,036 | 266 |
| Q13 | DataFusion 56.0.0, Parquet files | 704 | 1,260 | 955 | 279 |
| Q13 | ClickHouse 26.12.12.6 | 1,522 | 2,322 | 350 | 306 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,305 | 1,694 | 1,203 | 279 |
| Q14 | iceblood 0.4.2 | 921 | 923 | 14 | 572 |
| Q14 | iceblood 0.4.2, no data cache | 856 | 859 | 460 | 571 |
| Q14 | DuckDB 2.0.1, Parquet files | 870 | 1,208 | 284 | 563 |
| Q14 | Pivot 0.1.2 | 1,274 | 1,484 | 21 | 560 |
| Q14 | Lakeserve 0.2.1 | 1,036 | 1,269 | 154 | 896 |
| Q14 | DuckDB 2.0.1 | 1,203 | 1,206 | 168 | 563 |
| Q14 | Polars 2.2.0, hand-written plans | 1,262 | 1,274 | 752 | 602 |
| Q14 | DataFusion 56.0.0, Parquet files | 1,145 | 1,566 | 1,201 | 602 |
| Q14 | ClickHouse 26.12.12.6 | 1,972 | 2,609 | 282 | 897 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,812 | 2,224 | 1,802 | 561 |
| Q15 | iceblood 0.4.2 | 736 | 738 | 17 | 500 |
| Q15 | iceblood 0.4.2, no data cache | 803 | 806 | 478 | 505 |
| Q15 | DuckDB 2.0.1, Parquet files | 672 | 1,016 | 233 | 499 |
| Q15 | Pivot 0.1.2 | 773 | 947 | 26 | 496 |
| Q15 | Lakeserve 0.2.1 | 1,167 | 1,361 | 213 | 722 |
| Q15 | DuckDB 2.0.1 | 866 | 869 | 109 | 499 |
| Q15 | Polars 2.2.0, hand-written plans | 1,226 | 1,239 | 898 | 594 |
| Q15 | DataFusion 56.0.0, Parquet files | 2,626 | 2,961 | 2,636 | 1,182 |
| Q15 | ClickHouse 26.12.12.6 | 1,928 | 2,562 | 424 | 687 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,181 | 3,580 | 3,483 | 1,099 |
| Q16 | iceblood 0.4.2 | 569 | 572 | 14 | 35 |
| Q16 | iceblood 0.4.2, no data cache | 584 | 588 | 160 | 28 |
| Q16 | DuckDB 2.0.1, Parquet files | 830 | 1,408 | 326 | 30 |
| Q16 | Pivot 0.1.2 | 1,215 | 1,598 | 42 | 29 |
| Q16 | Lakeserve 0.2.1 | 952 | 1,329 | 87 | 63 |
| Q16 | DuckDB 2.0.1 | 1,268 | 1,273 | 108 | 30 |
| Q16 | Polars 2.2.0, hand-written plans | 1,007 | 1,019 | 755 | 30 |
| Q16 | DataFusion 56.0.0, Parquet files | 597 | 1,325 | 481 | 31 |
| Q16 | ClickHouse 26.12.12.6 | 1,698 | 2,871 | 375 | 52 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,084 | 1,829 | 905 | 31 |
| Q17 | iceblood 0.4.2 | 791 | 793 | 16 | 492 |
| Q17 | iceblood 0.4.2, no data cache | 743 | 745 | 557 | 495 |
| Q17 | DuckDB 2.0.1, Parquet files | 1,015 | 1,335 | 395 | 489 |
| Q17 | Pivot 0.1.2 | 984 | 1,238 | 24 | 486 |
| Q17 | Lakeserve 0.2.1 | 1,214 | 1,407 | 152 | 771 |
| Q17 | DuckDB 2.0.1 | 1,292 | 1,295 | 189 | 489 |
| Q17 | Polars 2.2.0, hand-written plans | 1,291 | 1,303 | 881 | 488 |
| Q17 | DataFusion 56.0.0, Parquet files | 2,129 | 2,507 | 2,192 | 749 |
| Q17 | ClickHouse 26.12.12.6 | 1,997 | 2,600 | 516 | 749 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,196 | 3,716 | 3,427 | 749 |
| Q18 | iceblood 0.4.2 | 926 | 929 | 62 | 227 |
| Q18 | iceblood 0.4.2, no data cache | 917 | 920 | 951 | 225 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,089 | 1,542 | 517 | 224 |
| Q18 | Pivot 0.1.2 | 1,214 | 1,444 | 91 | 222 |
| Q18 | Lakeserve 0.2.1 | 1,231 | 1,504 | 279 | 481 |
| Q18 | DuckDB 2.0.1 | 1,272 | 1,276 | 228 | 224 |
| Q18 | Polars 2.2.0, hand-written plans | 1,396 | 1,408 | 1,009 | 227 |
| Q18 | DataFusion 56.0.0, Parquet files | 2,125 | 2,644 | 2,108 | 293 |
| Q18 | ClickHouse 26.12.12.6 | 2,518 | 3,313 | 570 | 405 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,917 | 3,537 | 2,722 | 291 |
| Q19 | iceblood 0.4.2 | 883 | 886 | 16 | 561 |
| Q19 | iceblood 0.4.2, no data cache | 802 | 805 | 600 | 561 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,148 | 1,476 | 304 | 557 |
| Q19 | Pivot 0.1.2 | 959 | 1,115 | 28 | 555 |
| Q19 | Lakeserve 0.2.1 | 1,411 | 1,609 | 180 | 978 |
| Q19 | DuckDB 2.0.1 | 1,434 | 1,437 | 177 | 557 |
| Q19 | Polars 2.2.0, hand-written plans | 1,238 | 1,251 | 817 | 557 |
| Q19 | DataFusion 56.0.0, Parquet files | 2,293 | 2,694 | 2,287 | 557 |
| Q19 | ClickHouse 26.12.12.6 | 1,837 | 2,503 | 363 | 900 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,067 | 4,475 | 4,382 | 556 |
| Q20 | iceblood 0.4.2 | 796 | 800 | 34 | 581 |
| Q20 | iceblood 0.4.2, no data cache | 893 | 897 | 535 | 575 |
| Q20 | DuckDB 2.0.1, Parquet files | 1,371 | 2,070 | 535 | 571 |
| Q20 | Pivot 0.1.2 | 1,678 | 2,094 | 29 | 568 |
| Q20 | Lakeserve 0.2.1 | 1,654 | 2,125 | 185 | 869 |
| Q20 | DuckDB 2.0.1 | 1,792 | 1,798 | 193 | 571 |
| Q20 | Polars 2.2.0, hand-written plans | 2,106 | 2,118 | 1,483 | 579 |
| Q20 | DataFusion 56.0.0, Parquet files | 1,631 | 2,597 | 1,617 | 579 |
| Q20 | ClickHouse 26.12.12.6 | 4,428 | 5,914 | 1,216 | 753 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,193 | 4,078 | 3,242 | 569 |
| Q21 | iceblood 0.4.2 | 770 | 774 | 105 | 385 |
| Q21 | iceblood 0.4.2, no data cache | 757 | 761 | 442 | 382 |
| Q21 | DuckDB 2.0.1, Parquet files | 1,490 | 2,096 | 725 | 380 |
| Q21 | Pivot 0.1.2 | 1,360 | 1,709 | 134 | 378 |
| Q21 | Lakeserve 0.2.1 | 1,269 | 1,611 | 265 | 853 |
| Q21 | DuckDB 2.0.1 | 1,680 | 1,685 | 464 | 380 |
| Q21 | Polars 2.2.0, hand-written plans | 1,984 | 1,996 | 1,667 | 741 |
| Q21 | DataFusion 56.0.0, Parquet files | 2,929 | 3,660 | 3,055 | 908 |
| Q21 | ClickHouse 26.12.12.6 | 3,138 | 4,304 | 1,020 | 828 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,528 | 6,207 | 5,534 | 908 |
| Q22 | iceblood 0.4.2 | 681 | 683 | 15 | 77 |
| Q22 | iceblood 0.4.2, no data cache | 638 | 641 | 402 | 76 |
| Q22 | DuckDB 2.0.1, Parquet files | 966 | 1,284 | 391 | 72 |
| Q22 | Pivot 0.1.2 | 893 | 1,086 | 35 | 72 |
| Q22 | Lakeserve 0.2.1 | 1,169 | 1,371 | 127 | 117 |
| Q22 | DuckDB 2.0.1 | 1,087 | 1,090 | 200 | 73 |
| Q22 | Polars 2.2.0, hand-written plans | 1,010 | 1,022 | 831 | 73 |
| Q22 | DataFusion 56.0.0, Parquet files | 795 | 1,197 | 671 | 90 |
| Q22 | ClickHouse 26.12.12.6 | 1,418 | 2,020 | 438 | 114 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 990 | 1,374 | 1,043 | 90 |
