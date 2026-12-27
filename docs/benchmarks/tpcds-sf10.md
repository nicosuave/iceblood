# TPC-DS SF10 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-25. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 7 to 21 Gbit/s over 64 connections, with a median of 61 to 75 ms to the first byte.

## Results

Geometric mean time per query (lower is better), over the 93 queries that every engine runs. ClickHouse fails Q36, Q47, Q49, Q57, Q66 and Q75:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.1.2** | **752&nbsp;ms** | **83&nbsp;ms** |
| **iceblood 0.1.2, no data cache** | **976&nbsp;ms** | **604&nbsp;ms** |
| DataFusion 56.0.0, Parquet files | 1,014&nbsp;ms | 960&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,162&nbsp;ms | 504&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 1,737&nbsp;ms | 1,681&nbsp;ms |
| Polars 2.2.0 | 1,814&nbsp;ms | 995&nbsp;ms |
| ClickHouse 26.12.7.8 | 2,383&nbsp;ms | 614&nbsp;ms |
| DuckDB 2.0.1 | 2,436&nbsp;ms | 1,114&nbsp;ms |

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DataFusion 56.0.0, Parquet files | 1.35x | 11.50x | 1.04x | 1.59x |
| DuckDB 2.0.1, Parquet files | 1.54x | 6.04x | 1.19x | 0.84x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.31x | 20.13x | 1.78x | 2.78x |
| Polars 2.2.0 | 2.41x | 11.92x | 1.86x | 1.65x |
| ClickHouse 26.12.7.8 | 3.17x | 7.36x | 2.44x | 1.02x |
| DuckDB 2.0.1 | 3.24x | 13.34x | 2.50x | 1.84x |

All 99 queries, without ClickHouse:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.1.2** | **758&nbsp;ms** | **84&nbsp;ms** |
| **iceblood 0.1.2, no data cache** | **974&nbsp;ms** | **602&nbsp;ms** |
| DataFusion 56.0.0, Parquet files | 1,027&nbsp;ms | 976&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,170&nbsp;ms | 507&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 1,773&nbsp;ms | 1,716&nbsp;ms |
| Polars 2.2.0 | 1,824&nbsp;ms | 1,003&nbsp;ms |
| DuckDB 2.0.1 | 2,446&nbsp;ms | 1,119&nbsp;ms |

- **Cold** is the first query of a new process. Before it, the other engines open their tables with `CREATE VIEW` or `CREATE TABLE`, which already reads metadata in DuckDB, ClickHouse and DataFusion. That time isn't counted here; [the per-query results](tpcds-sf10.md#per-query-results) list it.
- **Cold, iceblood is the fastest on 68 of the 99 queries.** DataFusion is faster on the other 31, by the most on Q76, Q5, Q33 and Q18 (0.2 to 0.3 s). On average iceblood is 1.35x faster than DataFusion and 1.54x faster than DuckDB on the Parquet files.
- **Cold without its data cache**, iceblood is about as fast as DataFusion (1.05x faster on average, slower on 59 of 99) and 1.20x faster than DuckDB on the Parquet files (slower on 17).
- **With the other engines' opening counted**, iceblood is the fastest cold on all 99 queries. Without its data cache it is then slower only than DataFusion on Q29 (2,461 ms vs. 2,153 ms).
- **Warm, the data cache decides.** iceblood keeps decompressed pages, and is the fastest on all 99 queries. DuckDB and ClickHouse cache file contents as stored.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run. That is the fair comparison with these two when warm: 1.67x and 1.62x faster on average, and slower on 11 and 14 of the 99 queries. DuckDB and ClickHouse keep their caches in memory: DuckDB on the Parquet files is then faster than iceblood on 73 of 99, ClickHouse on 54 of 93.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

## What the rows read

- **iceblood, DuckDB, ClickHouse and Polars** read the Iceberg tables. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It is faster in total and slower on average.
- **Quixote and blood_sql** are missing because the versions tested only read local files.

## Spread between rounds

Total of the cold times in each round, without the other engines' opening, total of the warm medians, and data received for the cold runs, over the 93 queries that every engine runs:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.1.2 | 74.9&nbsp;s | 73.9&nbsp;s | 73.1&nbsp;s | 8.0&nbsp;s | 14.6 GB |
| iceblood 0.1.2, no data cache | 98.1&nbsp;s | 99.3&nbsp;s | 95.7&nbsp;s | 62.6&nbsp;s | 15.7 GB |
| DataFusion 56.0.0, Parquet files | 259.7&nbsp;s | 263.0&nbsp;s | 267.8&nbsp;s | 262.6&nbsp;s | 22.4 GB |
| DuckDB 2.0.1, Parquet files | 118.0&nbsp;s | 117.9&nbsp;s | 116.0&nbsp;s | 54.4&nbsp;s | 14.4 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 191.8&nbsp;s | 191.0&nbsp;s | 189.2&nbsp;s | 184.1&nbsp;s | 19.2 GB |
| Polars 2.2.0 | 175.9&nbsp;s | 176.9&nbsp;s | 175.2&nbsp;s | 104.0&nbsp;s | 18.0 GB |
| ClickHouse 26.12.7.8 | 251.5&nbsp;s | 251.0&nbsp;s | 251.9&nbsp;s | 84.8&nbsp;s | 29.8 GB |
| DuckDB 2.0.1 | 241.1&nbsp;s | 241.8&nbsp;s | 240.0&nbsp;s | 113.3&nbsp;s | 14.4 GB |

- **Totals** of DataFusion are dominated by Q72, which takes it 162 seconds with its default settings and 6 seconds with filter pushdown.
- **The link** was weaker before the first round (7 Gbit/s) than before the others (14.5 and 21). The totals hardly show it.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time in which the other engines open their tables:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.1.2 | 519 |  | 77 | 24 |
| Q1 | iceblood 0.1.2, no data cache | 673 |  | 420 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files | 589 | 1,138 | 659 | 46 |
| Q1 | DuckDB 2.0.1, Parquet files | 593 | 1,144 | 325 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,477 | 2,045 | 1,489 | 46 |
| Q1 | Polars 2.2.0 | 1,643 | 1,862 | 1,109 | 24 |
| Q1 | ClickHouse 26.12.7.8 | 1,769 | 3,214 | 493 | 45 |
| Q1 | DuckDB 2.0.1 | 1,834 | 2,866 | 826 | 24 |
| Q2 | iceblood 0.1.2 | 576 |  | 78 | 69 |
| Q2 | iceblood 0.1.2, no data cache | 861 |  | 443 | 68 |
| Q2 | DataFusion 56.0.0, Parquet files | 965 | 1,496 | 981 | 135 |
| Q2 | DuckDB 2.0.1, Parquet files | 812 | 1,319 | 387 | 69 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,510 | 1,973 | 1,344 | 89 |
| Q2 | Polars 2.2.0 | 1,813 | 2,030 | 1,258 | 69 |
| Q2 | ClickHouse 26.12.7.8 | 1,426 | 2,372 | 565 | 138 |
| Q2 | DuckDB 2.0.1 | 1,661 | 2,416 | 751 | 69 |
| Q3 | iceblood 0.1.2 | 793 |  | 70 | 162 |
| Q3 | iceblood 0.1.2, no data cache | 927 |  | 616 | 163 |
| Q3 | DataFusion 56.0.0, Parquet files | 625 | 1,100 | 765 | 173 |
| Q3 | DuckDB 2.0.1, Parquet files | 954 | 1,379 | 233 | 162 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,358 | 1,856 | 1,271 | 162 |
| Q3 | Polars 2.2.0 | 1,487 | 1,706 | 684 | 173 |
| Q3 | ClickHouse 26.12.7.8 | 1,497 | 2,401 | 235 | 251 |
| Q3 | DuckDB 2.0.1 | 1,744 | 2,511 | 593 | 163 |
| Q4 | iceblood 0.1.2 | 1,188 |  | 152 | 553 |
| Q4 | iceblood 0.1.2, no data cache | 1,288 |  | 833 | 617 |
| Q4 | DataFusion 56.0.0, Parquet files | 4,347 | 5,100 | 4,433 | 1,247 |
| Q4 | DuckDB 2.0.1, Parquet files | 1,657 | 2,300 | 902 | 603 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,125 | 7,889 | 6,928 | 1,084 |
| Q4 | Polars 2.2.0 | 3,086 | 3,301 | 2,413 | 627 |
| Q4 | ClickHouse 26.12.7.8 | 7,171 | 8,789 | 4,048 | 875 |
| Q4 | DuckDB 2.0.1 | 3,008 | 4,225 | 1,748 | 603 |
| Q5 | iceblood 0.1.2 | 1,330 |  | 127 | 404 |
| Q5 | iceblood 0.1.2, no data cache | 1,408 |  | 781 | 407 |
| Q5 | DataFusion 56.0.0, Parquet files | 1,015 | 2,530 | 650 | 410 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,493 | 2,798 | 886 | 405 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,175 | 2,573 | 1,059 | 302 |
| Q5 | Polars 2.2.0 | 2,495 | 2,714 | 1,572 | 412 |
| Q5 | ClickHouse 26.12.7.8 | 2,745 | 5,993 | 1,142 | 717 |
| Q5 | DuckDB 2.0.1 | 4,084 | 6,678 | 2,108 | 405 |
| Q6 | iceblood 0.1.2 | 645 |  | 73 | 101 |
| Q6 | iceblood 0.1.2, no data cache | 1,119 |  | 874 | 99 |
| Q6 | DataFusion 56.0.0, Parquet files | 944 | 1,715 | 872 | 111 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,256 | 1,916 | 523 | 99 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,658 | 2,498 | 1,686 | 99 |
| Q6 | Polars 2.2.0 | 1,817 | 2,034 | 518 | 110 |
| Q6 | ClickHouse 26.12.7.8 | 2,278 | 3,845 | 514 | 165 |
| Q6 | DuckDB 2.0.1 | 2,582 | 3,950 | 1,184 | 99 |
| Q7 | iceblood 0.1.2 | 950 |  | 75 | 300 |
| Q7 | iceblood 0.1.2, no data cache | 1,127 |  | 741 | 299 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,014 | 1,775 | 793 | 368 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,079 | 1,770 | 413 | 301 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,783 | 2,512 | 1,740 | 303 |
| Q7 | Polars 2.2.0 | 1,983 | 2,204 | 991 | 367 |
| Q7 | ClickHouse 26.12.7.8 | 2,209 | 3,861 | 442 | 494 |
| Q7 | DuckDB 2.0.1 | 2,462 | 3,718 | 1,016 | 301 |
| Q8 | iceblood 0.1.2 | 845 |  | 74 | 105 |
| Q8 | iceblood 0.1.2, no data cache | 918 |  | 684 | 103 |
| Q8 | DataFusion 56.0.0, Parquet files | 889 | 1,621 | 775 | 103 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,184 | 1,841 | 434 | 103 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,741 | 2,460 | 1,789 | 103 |
| Q8 | Polars 2.2.0 | 1,399 | 1,617 | 577 | 103 |
| Q8 | ClickHouse 26.12.7.8 | 2,199 | 3,793 | 433 | 211 |
| Q8 | DuckDB 2.0.1 | 2,607 | 3,878 | 1,065 | 103 |
| Q9 | iceblood 0.1.2 | 592 |  | 65 | 141 |
| Q9 | iceblood 0.1.2, no data cache | 608 |  | 361 | 140 |
| Q9 | DataFusion 56.0.0, Parquet files | 976 | 1,303 | 862 | 956 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,659 | 1,980 | 1,281 | 141 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,048 | 1,417 | 733 | 954 |
| Q9 | Polars 2.2.0 | 2,253 | 2,471 | 1,751 | 741 |
| Q9 | ClickHouse 26.12.7.8 | 2,974 | 3,639 | 1,417 | 270 |
| Q9 | DuckDB 2.0.1 | 2,343 | 2,983 | 1,560 | 141 |
| Q10 | iceblood 0.1.2 | 763 |  | 71 | 55 |
| Q10 | iceblood 0.1.2, no data cache | 1,228 |  | 856 | 53 |
| Q10 | DataFusion 56.0.0, Parquet files | 834 | 1,890 | 762 | 54 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,601 | 2,496 | 640 | 52 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,632 | 2,644 | 1,650 | 45 |
| Q10 | Polars 2.2.0 | 1,813 | 2,027 | 1,022 | 55 |
| Q10 | ClickHouse 26.12.7.8 | 3,237 | 5,586 | 657 | 312 |
| Q10 | DuckDB 2.0.1 | 3,583 | 5,377 | 1,530 | 52 |
| Q11 | iceblood 0.1.2 | 834 |  | 108 | 205 |
| Q11 | iceblood 0.1.2, no data cache | 1,092 |  | 623 | 203 |
| Q11 | DataFusion 56.0.0, Parquet files | 2,552 | 3,201 | 2,652 | 432 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,140 | 1,735 | 797 | 206 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,368 | 5,056 | 4,280 | 430 |
| Q11 | Polars 2.2.0 | 2,105 | 2,320 | 1,624 | 219 |
| Q11 | ClickHouse 26.12.7.8 | 4,224 | 5,614 | 1,873 | 478 |
| Q11 | DuckDB 2.0.1 | 2,387 | 3,361 | 1,322 | 206 |
| Q12 | iceblood 0.1.2 | 569 |  | 70 | 46 |
| Q12 | iceblood 0.1.2, no data cache | 718 |  | 555 | 45 |
| Q12 | DataFusion 56.0.0, Parquet files | 492 | 953 | 415 | 46 |
| Q12 | DuckDB 2.0.1, Parquet files | 582 | 974 | 223 | 46 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 694 | 1,224 | 646 | 46 |
| Q12 | Polars 2.2.0 | 1,387 | 1,606 | 661 | 46 |
| Q12 | ClickHouse 26.12.7.8 | 1,528 | 2,577 | 227 | 82 |
| Q12 | DuckDB 2.0.1 | 1,522 | 2,317 | 613 | 46 |
| Q13 | iceblood 0.1.2 | 1,012 |  | 79 | 393 |
| Q13 | iceblood 0.1.2, no data cache | 1,186 |  | 782 | 392 |
| Q13 | DataFusion 56.0.0, Parquet files | 1,214 | 2,062 | 1,116 | 409 |
| Q13 | DuckDB 2.0.1, Parquet files | 1,226 | 2,023 | 527 | 392 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,005 | 3,832 | 2,980 | 389 |
| Q13 | Polars 2.2.0 | 1,841 | 2,060 | 769 | 409 |
| Q13 | ClickHouse 26.12.7.8 | 2,985 | 4,824 | 544 | 720 |
| Q13 | DuckDB 2.0.1 | 2,790 | 4,315 | 1,247 | 392 |
| Q14 | iceblood 0.1.2 | 1,343 |  | 218 | 279 |
| Q14 | iceblood 0.1.2, no data cache | 2,460 |  | 2,028 | 555 |
| Q14 | DataFusion 56.0.0, Parquet files | 2,143 | 3,166 | 2,199 | 882 |
| Q14 | DuckDB 2.0.1, Parquet files | 2,567 | 3,361 | 1,921 | 279 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,899 | 4,794 | 3,771 | 768 |
| Q14 | Polars 2.2.0 | 4,556 | 4,789 | 3,897 | 609 |
| Q14 | ClickHouse 26.12.7.8 | 13,296 | 15,234 | 12,558 | 641 |
| Q14 | DuckDB 2.0.1 | 4,003 | 5,566 | 2,696 | 279 |
| Q15 | iceblood 0.1.2 | 593 |  | 76 | 48 |
| Q15 | iceblood 0.1.2, no data cache | 730 |  | 452 | 46 |
| Q15 | DataFusion 56.0.0, Parquet files | 674 | 1,305 | 664 | 46 |
| Q15 | DuckDB 2.0.1, Parquet files | 889 | 1,464 | 313 | 46 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,011 | 1,712 | 964 | 15 |
| Q15 | Polars 2.2.0 | 1,315 | 1,539 | 446 | 46 |
| Q15 | ClickHouse 26.12.7.8 | 1,811 | 3,123 | 329 | 117 |
| Q15 | DuckDB 2.0.1 | 1,985 | 2,973 | 810 | 46 |
| Q16 | iceblood 0.1.2 | 625 |  | 72 | 99 |
| Q16 | iceblood 0.1.2, no data cache | 997 |  | 585 | 81 |
| Q16 | DataFusion 56.0.0, Parquet files | 789 | 1,500 | 697 | 98 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,113 | 1,781 | 408 | 70 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,408 | 2,121 | 1,372 | 75 |
| Q16 | Polars 2.2.0 | 1,928 | 2,150 | 1,102 | 147 |
| Q16 | ClickHouse 26.12.7.8 | 2,129 | 3,879 | 466 | 302 |
| Q16 | DuckDB 2.0.1 | 2,504 | 3,701 | 1,014 | 71 |
| Q17 | iceblood 0.1.2 | 1,166 |  | 73 | 217 |
| Q17 | iceblood 0.1.2, no data cache | 1,367 |  | 896 | 208 |
| Q17 | DataFusion 56.0.0, Parquet files | 1,351 | 2,197 | 1,219 | 246 |
| Q17 | DuckDB 2.0.1, Parquet files | 2,304 | 3,058 | 612 | 161 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,767 | 3,676 | 2,687 | 182 |
| Q17 | Polars 2.2.0 | 2,346 | 2,565 | 1,880 | 246 |
| Q17 | ClickHouse 26.12.7.8 | 3,085 | 4,969 | 637 | 449 |
| Q17 | DuckDB 2.0.1 | 3,548 | 5,106 | 1,320 | 161 |
| Q18 | iceblood 0.1.2 | 1,062 |  | 78 | 197 |
| Q18 | iceblood 0.1.2, no data cache | 1,279 |  | 890 | 183 |
| Q18 | DataFusion 56.0.0, Parquet files | 832 | 1,699 | 832 | 203 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,394 | 2,175 | 588 | 199 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,273 | 2,104 | 1,318 | 132 |
| Q18 | Polars 2.2.0 | 2,033 | 2,250 | 1,398 | 203 |
| Q18 | ClickHouse 26.12.7.8 | 2,904 | 4,898 | 596 | 350 |
| Q18 | DuckDB 2.0.1 | 3,284 | 4,764 | 1,300 | 199 |
| Q19 | iceblood 0.1.2 | 928 |  | 74 | 190 |
| Q19 | iceblood 0.1.2, no data cache | 1,062 |  | 795 | 186 |
| Q19 | DataFusion 56.0.0, Parquet files | 778 | 1,675 | 866 | 203 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,215 | 2,000 | 455 | 186 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,922 | 2,813 | 1,864 | 186 |
| Q19 | Polars 2.2.0 | 1,609 | 1,827 | 758 | 203 |
| Q19 | ClickHouse 26.12.7.8 | 2,505 | 4,383 | 457 | 323 |
| Q19 | DuckDB 2.0.1 | 2,800 | 4,282 | 1,228 | 187 |
| Q20 | iceblood 0.1.2 | 691 |  | 71 | 83 |
| Q20 | iceblood 0.1.2, no data cache | 708 |  | 542 | 75 |
| Q20 | DataFusion 56.0.0, Parquet files | 500 | 1,051 | 608 | 83 |
| Q20 | DuckDB 2.0.1, Parquet files | 753 | 1,176 | 221 | 82 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 481 | 949 | 477 | 10 |
| Q20 | Polars 2.2.0 | 1,528 | 1,744 | 663 | 83 |
| Q20 | ClickHouse 26.12.7.8 | 1,297 | 2,290 | 238 | 51 |
| Q20 | DuckDB 2.0.1 | 1,507 | 2,296 | 594 | 83 |
| Q21 | iceblood 0.1.2 | 617 |  | 77 | 45 |
| Q21 | iceblood 0.1.2, no data cache | 620 |  | 416 | 45 |
| Q21 | DataFusion 56.0.0, Parquet files | 1,490 | 2,173 | 1,264 | 45 |
| Q21 | DuckDB 2.0.1, Parquet files | 665 | 1,169 | 268 | 45 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,676 | 2,328 | 1,634 | 22 |
| Q21 | Polars 2.2.0 | 1,296 | 1,513 | 643 | 45 |
| Q21 | ClickHouse 26.12.7.8 | 1,494 | 2,823 | 299 | 58 |
| Q21 | DuckDB 2.0.1 | 1,735 | 2,804 | 770 | 45 |
| Q22 | iceblood 0.1.2 | 619 |  | 77 | 100 |
| Q22 | iceblood 0.1.2, no data cache | 682 |  | 459 | 94 |
| Q22 | DataFusion 56.0.0, Parquet files | 2,965 | 3,468 | 3,036 | 95 |
| Q22 | DuckDB 2.0.1, Parquet files | 839 | 1,240 | 458 | 95 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,553 | 5,048 | 4,247 | 81 |
| Q22 | Polars 2.2.0 | 1,876 | 2,092 | 1,196 | 95 |
| Q22 | ClickHouse 26.12.7.8 | 1,479 | 2,509 | 457 | 109 |
| Q22 | DuckDB 2.0.1 | 1,615 | 2,366 | 862 | 95 |
| Q23 | iceblood 0.1.2 | 1,307 |  | 171 | 315 |
| Q23 | iceblood 0.1.2, no data cache | 2,270 |  | 1,688 | 420 |
| Q23 | DataFusion 56.0.0, Parquet files | 1,970 | 2,867 | 1,905 | 727 |
| Q23 | DuckDB 2.0.1, Parquet files | 2,450 | 3,243 | 1,310 | 315 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,848 | 3,807 | 2,774 | 625 |
| Q23 | Polars 2.2.0 | 3,266 | 3,481 | 2,447 | 437 |
| Q23 | ClickHouse 26.12.7.8 | 5,266 | 7,217 | 2,086 | 748 |
| Q23 | DuckDB 2.0.1 | 4,108 | 5,637 | 2,322 | 315 |
| Q24 | iceblood 0.1.2 | 1,093 |  | 85 | 201 |
| Q24 | iceblood 0.1.2, no data cache | 1,197 |  | 785 | 199 |
| Q24 | DataFusion 56.0.0, Parquet files | 2,205 | 3,136 | 2,097 | 421 |
| Q24 | DuckDB 2.0.1, Parquet files | 1,320 | 2,214 | 527 | 199 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,880 | 4,755 | 4,058 | 398 |
| Q24 | Polars 2.2.0 | 1,606 | 1,826 | 728 | 212 |
| Q24 | ClickHouse 26.12.7.8 | 3,129 | 4,972 | 949 | 376 |
| Q24 | DuckDB 2.0.1 | 3,047 | 4,525 | 1,331 | 199 |
| Q25 | iceblood 0.1.2 | 1,566 |  | 95 | 314 |
| Q25 | iceblood 0.1.2, no data cache | 2,232 |  | 1,797 | 532 |
| Q25 | DataFusion 56.0.0, Parquet files | 1,440 | 2,364 | 1,383 | 341 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,056 | 2,808 | 609 | 200 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,022 | 3,863 | 2,757 | 180 |
| Q25 | Polars 2.2.0 | 2,695 | 2,910 | 1,880 | 342 |
| Q25 | ClickHouse 26.12.7.8 | 3,546 | 5,603 | 617 | 540 |
| Q25 | DuckDB 2.0.1 | 3,580 | 5,100 | 1,373 | 200 |
| Q26 | iceblood 0.1.2 | 882 |  | 94 | 154 |
| Q26 | iceblood 0.1.2, no data cache | 1,216 |  | 738 | 154 |
| Q26 | DataFusion 56.0.0, Parquet files | 752 | 1,497 | 727 | 160 |
| Q26 | DuckDB 2.0.1, Parquet files | 1,115 | 1,770 | 395 | 154 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,596 | 2,343 | 1,708 | 137 |
| Q26 | Polars 2.2.0 | 1,569 | 1,786 | 764 | 160 |
| Q26 | ClickHouse 26.12.7.8 | 2,161 | 3,793 | 404 | 288 |
| Q26 | DuckDB 2.0.1 | 2,406 | 3,747 | 957 | 154 |
| Q27 | iceblood 0.1.2 | 759 |  | 72 | 276 |
| Q27 | iceblood 0.1.2, no data cache | 1,095 |  | 657 | 272 |
| Q27 | DataFusion 56.0.0, Parquet files | 1,198 | 1,920 | 1,175 | 988 |
| Q27 | DuckDB 2.0.1, Parquet files | 1,214 | 1,852 | 442 | 272 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,059 | 2,762 | 1,899 | 818 |
| Q27 | Polars 2.2.0 | 1,768 | 1,984 | 999 | 331 |
| Q27 | ClickHouse 26.12.7.8 | 3,055 | 4,623 | 1,311 | 1,316 |
| Q27 | DuckDB 2.0.1 | 2,383 | 3,673 | 1,025 | 273 |
| Q28 | iceblood 0.1.2 | 510 |  | 86 | 166 |
| Q28 | iceblood 0.1.2, no data cache | 575 |  | 410 | 165 |
| Q28 | DataFusion 56.0.0, Parquet files | 911 | 1,143 | 729 | 983 |
| Q28 | DuckDB 2.0.1, Parquet files | 1,022 | 1,170 | 657 | 166 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 870 | 1,084 | 817 | 983 |
| Q28 | Polars 2.2.0 | 2,826 | 3,040 | 1,922 | 993 |
| Q28 | ClickHouse 26.12.7.8 | 1,454 | 1,795 | 680 | 249 |
| Q28 | DuckDB 2.0.1 | 1,343 | 1,630 | 791 | 166 |
| Q29 | iceblood 0.1.2 | 1,386 |  | 98 | 225 |
| Q29 | iceblood 0.1.2, no data cache | 2,461 |  | 2,011 | 427 |
| Q29 | DataFusion 56.0.0, Parquet files | 1,246 | 2,153 | 1,261 | 246 |
| Q29 | DuckDB 2.0.1, Parquet files | 1,832 | 2,664 | 632 | 223 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,222 | 4,062 | 2,914 | 193 |
| Q29 | Polars 2.2.0 | 2,852 | 3,068 | 1,931 | 246 |
| Q29 | ClickHouse 26.12.7.8 | 3,110 | 5,081 | 621 | 449 |
| Q29 | DuckDB 2.0.1 | 3,534 | 5,179 | 1,399 | 219 |
| Q30 | iceblood 0.1.2 | 530 |  | 88 | 26 |
| Q30 | iceblood 0.1.2, no data cache | 732 |  | 510 | 25 |
| Q30 | DataFusion 56.0.0, Parquet files | 806 | 1,385 | 640 | 32 |
| Q30 | DuckDB 2.0.1, Parquet files | 755 | 1,326 | 474 | 23 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,052 | 1,628 | 1,044 | 32 |
| Q30 | Polars 2.2.0 | 1,434 | 1,652 | 836 | 24 |
| Q30 | ClickHouse 26.12.7.8 | 2,086 | 3,390 | 660 | 38 |
| Q30 | DuckDB 2.0.1 | 1,904 | 2,935 | 959 | 23 |
| Q31 | iceblood 0.1.2 | 714 |  | 87 | 138 |
| Q31 | iceblood 0.1.2, no data cache | 869 |  | 583 | 135 |
| Q31 | DataFusion 56.0.0, Parquet files | 2,757 | 3,410 | 2,605 | 401 |
| Q31 | DuckDB 2.0.1, Parquet files | 1,015 | 1,533 | 586 | 136 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,317 | 6,990 | 6,528 | 400 |
| Q31 | Polars 2.2.0 | 2,155 | 2,371 | 1,439 | 137 |
| Q31 | ClickHouse 26.12.7.8 | 3,245 | 4,647 | 1,337 | 380 |
| Q31 | DuckDB 2.0.1 | 2,429 | 3,453 | 1,020 | 136 |
| Q32 | iceblood 0.1.2 | 655 |  | 82 | 79 |
| Q32 | iceblood 0.1.2, no data cache | 772 |  | 456 | 78 |
| Q32 | DataFusion 56.0.0, Parquet files | 836 | 1,341 | 863 | 156 |
| Q32 | DuckDB 2.0.1, Parquet files | 991 | 1,408 | 335 | 82 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,007 | 1,468 | 1,030 | 26 |
| Q32 | Polars 2.2.0 | 2,127 | 2,342 | 1,668 | 158 |
| Q32 | ClickHouse 26.12.7.8 | 1,793 | 2,745 | 363 | 148 |
| Q32 | DuckDB 2.0.1 | 1,844 | 2,630 | 746 | 82 |
| Q33 | iceblood 0.1.2 | 941 |  | 90 | 302 |
| Q33 | iceblood 0.1.2, no data cache | 1,178 |  | 801 | 258 |
| Q33 | DataFusion 56.0.0, Parquet files | 652 | 1,548 | 660 | 283 |
| Q33 | DuckDB 2.0.1, Parquet files | 1,650 | 2,553 | 973 | 259 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,755 | 2,808 | 1,524 | 232 |
| Q33 | Polars 2.2.0 | 2,481 | 2,707 | 1,606 | 281 |
| Q33 | ClickHouse 26.12.7.8 | 2,821 | 4,743 | 1,060 | 627 |
| Q33 | DuckDB 2.0.1 | 3,323 | 4,836 | 1,813 | 259 |
| Q34 | iceblood 0.1.2 | 539 |  | 71 | 52 |
| Q34 | iceblood 0.1.2, no data cache | 674 |  | 424 | 50 |
| Q34 | DataFusion 56.0.0, Parquet files | 542 | 1,328 | 533 | 90 |
| Q34 | DuckDB 2.0.1, Parquet files | 963 | 1,650 | 367 | 53 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,975 | 2,758 | 2,019 | 51 |
| Q34 | Polars 2.2.0 | 1,455 | 1,673 | 746 | 90 |
| Q34 | ClickHouse 26.12.7.8 | 1,808 | 3,391 | 374 | 241 |
| Q34 | DuckDB 2.0.1 | 2,283 | 3,549 | 1,039 | 53 |
| Q35 | iceblood 0.1.2 | 826 |  | 86 | 55 |
| Q35 | iceblood 0.1.2, no data cache | 1,180 |  | 842 | 52 |
| Q35 | DataFusion 56.0.0, Parquet files | 984 | 2,021 | 871 | 54 |
| Q35 | DuckDB 2.0.1, Parquet files | 1,204 | 2,132 | 691 | 52 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,199 | 3,355 | 2,195 | 51 |
| Q35 | Polars 2.2.0 | 1,895 | 2,117 | 1,215 | 55 |
| Q35 | ClickHouse 26.12.7.8 | 3,491 | 5,657 | 697 | 312 |
| Q35 | DuckDB 2.0.1 | 3,162 | 4,952 | 1,569 | 52 |
| Q36 | iceblood 0.1.2 | 869 |  | 81 | 252 |
| Q36 | iceblood 0.1.2, no data cache | 1,010 |  | 549 | 250 |
| Q36 | DataFusion 56.0.0, Parquet files | 1,009 | 1,662 | 860 | 783 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,202 | 1,722 | 389 | 252 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,718 | 2,319 | 1,684 | 747 |
| Q36 | Polars 2.2.0 | 1,645 | 1,862 | 740 | 263 |
| Q36 | DuckDB 2.0.1 | 2,113 | 3,115 | 848 | 252 |
| Q37 | iceblood 0.1.2 | 837 |  | 74 | 81 |
| Q37 | iceblood 0.1.2, no data cache | 1,015 |  | 592 | 80 |
| Q37 | DataFusion 56.0.0, Parquet files | 1,162 | 1,850 | 1,027 | 81 |
| Q37 | DuckDB 2.0.1, Parquet files | 1,061 | 1,613 | 265 | 82 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,531 | 2,268 | 1,537 | 56 |
| Q37 | Polars 2.2.0 | 1,618 | 1,840 | 935 | 81 |
| Q37 | ClickHouse 26.12.7.8 | 1,771 | 3,073 | 294 | 116 |
| Q37 | DuckDB 2.0.1 | 2,136 | 3,306 | 794 | 82 |
| Q38 | iceblood 0.1.2 | 555 |  | 73 | 48 |
| Q38 | iceblood 0.1.2, no data cache | 839 |  | 405 | 46 |
| Q38 | DataFusion 56.0.0, Parquet files | 1,025 | 1,813 | 1,163 | 53 |
| Q38 | DuckDB 2.0.1, Parquet files | 1,308 | 1,971 | 694 | 48 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,845 | 2,614 | 1,744 | 52 |
| Q38 | Polars 2.2.0 | 1,602 | 1,817 | 899 | 48 |
| Q38 | ClickHouse 26.12.7.8 | 2,453 | 4,107 | 763 | 262 |
| Q38 | DuckDB 2.0.1 | 2,270 | 3,481 | 1,337 | 48 |
| Q39 | iceblood 0.1.2 | 599 |  | 73 | 48 |
| Q39 | iceblood 0.1.2, no data cache | 625 |  | 440 | 47 |
| Q39 | DataFusion 56.0.0, Parquet files | 2,084 | 2,728 | 1,818 | 87 |
| Q39 | DuckDB 2.0.1, Parquet files | 791 | 1,311 | 337 | 47 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,554 | 5,169 | 4,482 | 54 |
| Q39 | Polars 2.2.0 | 1,461 | 1,677 | 905 | 47 |
| Q39 | ClickHouse 26.12.7.8 | 1,709 | 2,973 | 597 | 54 |
| Q39 | DuckDB 2.0.1 | 1,759 | 2,758 | 853 | 47 |
| Q40 | iceblood 0.1.2 | 729 |  | 88 | 85 |
| Q40 | iceblood 0.1.2, no data cache | 855 |  | 559 | 86 |
| Q40 | DataFusion 56.0.0, Parquet files | 647 | 1,401 | 595 | 103 |
| Q40 | DuckDB 2.0.1, Parquet files | 1,073 | 1,737 | 346 | 87 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 745 | 1,475 | 695 | 22 |
| Q40 | Polars 2.2.0 | 1,664 | 1,879 | 675 | 103 |
| Q40 | ClickHouse 26.12.7.8 | 2,230 | 3,884 | 376 | 86 |
| Q40 | DuckDB 2.0.1 | 2,346 | 3,650 | 1,008 | 87 |
| Q41 | iceblood 0.1.2 | 334 |  | 64 | 1 |
| Q41 | iceblood 0.1.2, no data cache | 421 |  | 163 | 1 |
| Q41 | DataFusion 56.0.0, Parquet files | 253 | 454 | 300 | 2 |
| Q41 | DuckDB 2.0.1, Parquet files | 360 | 527 | 133 | 1 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 466 | 669 | 452 | 2 |
| Q41 | Polars 2.2.0 | 1,268 | 1,483 | 933 | 2 |
| Q41 | ClickHouse 26.12.7.8 | 435 | 810 | 151 | 3 |
| Q41 | DuckDB 2.0.1 | 693 | 1,019 | 283 | 1 |
| Q42 | iceblood 0.1.2 | 879 |  | 80 | 167 |
| Q42 | iceblood 0.1.2, no data cache | 896 |  | 550 | 164 |
| Q42 | DataFusion 56.0.0, Parquet files | 705 | 1,221 | 729 | 172 |
| Q42 | DuckDB 2.0.1, Parquet files | 918 | 1,392 | 224 | 162 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,431 | 1,898 | 1,358 | 161 |
| Q42 | Polars 2.2.0 | 1,541 | 1,761 | 709 | 172 |
| Q42 | ClickHouse 26.12.7.8 | 1,474 | 2,543 | 249 | 251 |
| Q42 | DuckDB 2.0.1 | 1,821 | 2,573 | 587 | 162 |
| Q43 | iceblood 0.1.2 | 605 |  | 75 | 70 |
| Q43 | iceblood 0.1.2, no data cache | 619 |  | 424 | 69 |
| Q43 | DataFusion 56.0.0, Parquet files | 596 | 1,066 | 534 | 70 |
| Q43 | DuckDB 2.0.1, Parquet files | 754 | 1,255 | 233 | 71 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,319 | 1,825 | 1,246 | 70 |
| Q43 | Polars 2.2.0 | 1,370 | 1,606 | 495 | 70 |
| Q43 | ClickHouse 26.12.7.8 | 1,484 | 2,465 | 251 | 203 |
| Q43 | DuckDB 2.0.1 | 1,587 | 2,374 | 634 | 71 |
| Q44 | iceblood 0.1.2 | 868 |  | 73 | 178 |
| Q44 | iceblood 0.1.2, no data cache | 1,030 |  | 726 | 265 |
| Q44 | DataFusion 56.0.0, Parquet files | 1,291 | 1,627 | 1,358 | 426 |
| Q44 | DuckDB 2.0.1, Parquet files | 1,150 | 1,419 | 507 | 177 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,813 | 2,159 | 1,797 | 424 |
| Q44 | Polars 2.2.0 | 1,870 | 2,084 | 1,172 | 269 |
| Q44 | ClickHouse 26.12.7.8 | 2,167 | 2,791 | 491 | 310 |
| Q44 | DuckDB 2.0.1 | 1,621 | 2,139 | 774 | 177 |
| Q45 | iceblood 0.1.2 | 532 |  | 86 | 44 |
| Q45 | iceblood 0.1.2, no data cache | 1,006 |  | 611 | 44 |
| Q45 | DataFusion 56.0.0, Parquet files | 691 | 1,394 | 679 | 43 |
| Q45 | DuckDB 2.0.1, Parquet files | 913 | 1,593 | 448 | 42 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,255 | 2,001 | 1,256 | 43 |
| Q45 | Polars 2.2.0 | 1,264 | 1,480 | 474 | 43 |
| Q45 | ClickHouse 26.12.7.8 | 2,084 | 3,745 | 429 | 80 |
| Q45 | DuckDB 2.0.1 | 2,358 | 3,605 | 1,129 | 42 |
| Q46 | iceblood 0.1.2 | 809 |  | 76 | 188 |
| Q46 | iceblood 0.1.2, no data cache | 1,072 |  | 623 | 185 |
| Q46 | DataFusion 56.0.0, Parquet files | 832 | 1,707 | 822 | 208 |
| Q46 | DuckDB 2.0.1, Parquet files | 1,423 | 2,193 | 578 | 186 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,339 | 3,220 | 2,276 | 185 |
| Q46 | Polars 2.2.0 | 1,663 | 1,891 | 822 | 208 |
| Q46 | ClickHouse 26.12.7.8 | 2,468 | 4,304 | 539 | 428 |
| Q46 | DuckDB 2.0.1 | 3,183 | 4,722 | 1,345 | 186 |
| Q47 | iceblood 0.1.2 | 824 |  | 86 | 140 |
| Q47 | iceblood 0.1.2, no data cache | 814 |  | 496 | 138 |
| Q47 | DataFusion 56.0.0, Parquet files | 2,166 | 2,832 | 2,429 | 448 |
| Q47 | DuckDB 2.0.1, Parquet files | 1,049 | 1,601 | 433 | 140 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,463 | 5,148 | 4,510 | 412 |
| Q47 | Polars 2.2.0 | 1,704 | 1,922 | 1,066 | 151 |
| Q47 | DuckDB 2.0.1 | 2,083 | 3,095 | 959 | 140 |
| Q48 | iceblood 0.1.2 | 758 |  | 71 | 218 |
| Q48 | iceblood 0.1.2, no data cache | 1,042 |  | 685 | 217 |
| Q48 | DataFusion 56.0.0, Parquet files | 1,130 | 1,883 | 948 | 231 |
| Q48 | DuckDB 2.0.1, Parquet files | 1,057 | 1,754 | 445 | 217 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,546 | 3,365 | 2,591 | 216 |
| Q48 | Polars 2.2.0 | 1,858 | 2,085 | 737 | 231 |
| Q48 | ClickHouse 26.12.7.8 | 2,449 | 4,113 | 526 | 525 |
| Q48 | DuckDB 2.0.1 | 2,465 | 3,810 | 1,090 | 217 |
| Q49 | iceblood 0.1.2 | 1,093 |  | 78 | 479 |
| Q49 | iceblood 0.1.2, no data cache | 1,090 |  | 685 | 451 |
| Q49 | DataFusion 56.0.0, Parquet files | 1,007 | 2,387 | 1,197 | 558 |
| Q49 | DuckDB 2.0.1, Parquet files | 1,499 | 2,745 | 677 | 530 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,988 | 3,289 | 1,995 | 373 |
| Q49 | Polars 2.2.0 | 2,437 | 2,656 | 1,185 | 557 |
| Q49 | DuckDB 2.0.1 | 3,147 | 5,535 | 1,577 | 531 |
| Q50 | iceblood 0.1.2 | 634 |  | 74 | 131 |
| Q50 | iceblood 0.1.2, no data cache | 1,022 |  | 670 | 130 |
| Q50 | DataFusion 56.0.0, Parquet files | 1,023 | 1,687 | 1,230 | 153 |
| Q50 | DuckDB 2.0.1, Parquet files | 1,083 | 1,605 | 405 | 132 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,847 | 2,463 | 1,614 | 130 |
| Q50 | Polars 2.2.0 | 1,601 | 1,815 | 891 | 153 |
| Q50 | ClickHouse 26.12.7.8 | 1,783 | 3,049 | 393 | 270 |
| Q50 | DuckDB 2.0.1 | 2,412 | 3,401 | 924 | 132 |
| Q51 | iceblood 0.1.2 | 663 |  | 80 | 168 |
| Q51 | iceblood 0.1.2, no data cache | 882 |  | 466 | 167 |
| Q51 | DataFusion 56.0.0, Parquet files | 1,247 | 1,894 | 1,306 | 179 |
| Q51 | DuckDB 2.0.1, Parquet files | 1,342 | 1,857 | 711 | 169 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,720 | 2,333 | 1,643 | 168 |
| Q51 | Polars 2.2.0 | 1,897 | 2,115 | 1,144 | 179 |
| Q51 | ClickHouse 26.12.7.8 | 2,122 | 3,529 | 602 | 290 |
| Q51 | DuckDB 2.0.1 | 2,114 | 3,178 | 1,067 | 169 |
| Q52 | iceblood 0.1.2 | 729 |  | 78 | 162 |
| Q52 | iceblood 0.1.2, no data cache | 938 |  | 625 | 160 |
| Q52 | DataFusion 56.0.0, Parquet files | 640 | 1,205 | 764 | 173 |
| Q52 | DuckDB 2.0.1, Parquet files | 855 | 1,274 | 228 | 162 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,417 | 1,956 | 1,406 | 161 |
| Q52 | Polars 2.2.0 | 1,429 | 1,651 | 661 | 172 |
| Q52 | ClickHouse 26.12.7.8 | 1,543 | 2,485 | 235 | 251 |
| Q52 | DuckDB 2.0.1 | 1,765 | 2,507 | 616 | 162 |
| Q53 | iceblood 0.1.2 | 760 |  | 74 | 140 |
| Q53 | iceblood 0.1.2, no data cache | 898 |  | 503 | 139 |
| Q53 | DataFusion 56.0.0, Parquet files | 560 | 1,163 | 500 | 151 |
| Q53 | DuckDB 2.0.1, Parquet files | 974 | 1,543 | 296 | 141 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,310 | 1,901 | 1,360 | 140 |
| Q53 | Polars 2.2.0 | 1,474 | 1,688 | 757 | 151 |
| Q53 | ClickHouse 26.12.7.8 | 1,830 | 3,081 | 316 | 294 |
| Q53 | DuckDB 2.0.1 | 2,068 | 3,107 | 810 | 141 |
| Q54 | iceblood 0.1.2 | 967 |  | 77 | 139 |
| Q54 | iceblood 0.1.2, no data cache | 1,213 |  | 935 | 113 |
| Q54 | DataFusion 56.0.0, Parquet files | 1,480 | 2,725 | 1,265 | 183 |
| Q54 | DuckDB 2.0.1, Parquet files | 1,718 | 2,804 | 736 | 182 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,269 | 3,445 | 2,206 | 145 |
| Q54 | Polars 2.2.0 | 1,938 | 2,152 | 1,382 | 183 |
| Q54 | ClickHouse 26.12.7.8 | 3,350 | 5,861 | 826 | 433 |
| Q54 | DuckDB 2.0.1 | 3,799 | 5,817 | 1,779 | 183 |
| Q55 | iceblood 0.1.2 | 850 |  | 72 | 167 |
| Q55 | iceblood 0.1.2, no data cache | 948 |  | 542 | 160 |
| Q55 | DataFusion 56.0.0, Parquet files | 827 | 1,337 | 628 | 172 |
| Q55 | DuckDB 2.0.1, Parquet files | 858 | 1,309 | 234 | 162 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,418 | 1,922 | 1,319 | 161 |
| Q55 | Polars 2.2.0 | 1,438 | 1,657 | 743 | 172 |
| Q55 | ClickHouse 26.12.7.8 | 1,505 | 2,489 | 250 | 251 |
| Q55 | DuckDB 2.0.1 | 1,775 | 2,702 | 601 | 162 |
| Q56 | iceblood 0.1.2 | 1,029 |  | 103 | 313 |
| Q56 | iceblood 0.1.2, no data cache | 1,422 |  | 789 | 308 |
| Q56 | DataFusion 56.0.0, Parquet files | 919 | 1,785 | 717 | 335 |
| Q56 | DuckDB 2.0.1, Parquet files | 1,654 | 2,494 | 1,032 | 312 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,694 | 2,585 | 1,547 | 242 |
| Q56 | Polars 2.2.0 | 2,411 | 2,626 | 1,835 | 333 |
| Q56 | ClickHouse 26.12.7.8 | 2,951 | 4,775 | 1,056 | 621 |
| Q56 | DuckDB 2.0.1 | 3,336 | 4,962 | 1,755 | 312 |
| Q57 | iceblood 0.1.2 | 668 |  | 78 | 67 |
| Q57 | iceblood 0.1.2, no data cache | 743 |  | 475 | 66 |
| Q57 | DataFusion 56.0.0, Parquet files | 1,328 | 1,946 | 1,369 | 198 |
| Q57 | DuckDB 2.0.1, Parquet files | 916 | 1,437 | 334 | 67 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,845 | 3,445 | 2,810 | 124 |
| Q57 | Polars 2.2.0 | 1,573 | 1,791 | 904 | 67 |
| Q57 | DuckDB 2.0.1 | 1,864 | 2,887 | 844 | 68 |
| Q58 | iceblood 0.1.2 | 872 |  | 80 | 281 |
| Q58 | iceblood 0.1.2, no data cache | 1,102 |  | 672 | 279 |
| Q58 | DataFusion 56.0.0, Parquet files | 1,338 | 2,059 | 1,207 | 293 |
| Q58 | DuckDB 2.0.1, Parquet files | 1,943 | 2,597 | 990 | 281 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,873 | 2,709 | 1,962 | 210 |
| Q58 | Polars 2.2.0 | 2,265 | 2,483 | 1,650 | 292 |
| Q58 | ClickHouse 26.12.7.8 | 3,429 | 4,943 | 1,170 | 428 |
| Q58 | DuckDB 2.0.1 | 3,073 | 4,361 | 1,650 | 281 |
| Q59 | iceblood 0.1.2 | 599 |  | 72 | 70 |
| Q59 | iceblood 0.1.2, no data cache | 819 |  | 471 | 69 |
| Q59 | DataFusion 56.0.0, Parquet files | 1,407 | 1,885 | 1,377 | 138 |
| Q59 | DuckDB 2.0.1, Parquet files | 839 | 1,307 | 531 | 71 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,386 | 2,861 | 2,310 | 138 |
| Q59 | Polars 2.2.0 | 1,763 | 1,986 | 1,117 | 71 |
| Q59 | ClickHouse 26.12.7.8 | 1,808 | 2,819 | 653 | 204 |
| Q59 | DuckDB 2.0.1 | 1,763 | 2,528 | 845 | 71 |
| Q60 | iceblood 0.1.2 | 957 |  | 78 | 305 |
| Q60 | iceblood 0.1.2, no data cache | 1,235 |  | 812 | 296 |
| Q60 | DataFusion 56.0.0, Parquet files | 875 | 1,912 | 754 | 321 |
| Q60 | DuckDB 2.0.1, Parquet files | 1,755 | 2,556 | 1,024 | 297 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,744 | 2,653 | 1,580 | 233 |
| Q60 | Polars 2.2.0 | 2,348 | 2,569 | 1,724 | 319 |
| Q60 | ClickHouse 26.12.7.8 | 3,156 | 5,102 | 1,124 | 627 |
| Q60 | DuckDB 2.0.1 | 3,302 | 4,865 | 1,777 | 297 |
| Q61 | iceblood 0.1.2 | 901 |  | 78 | 221 |
| Q61 | iceblood 0.1.2, no data cache | 1,640 |  | 1,288 | 399 |
| Q61 | DataFusion 56.0.0, Parquet files | 1,031 | 2,022 | 972 | 433 |
| Q61 | DuckDB 2.0.1, Parquet files | 1,996 | 3,021 | 969 | 219 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,301 | 3,336 | 2,254 | 399 |
| Q61 | Polars 2.2.0 | 1,669 | 1,887 | 619 | 235 |
| Q61 | ClickHouse 26.12.7.8 | 3,502 | 5,788 | 1,029 | 354 |
| Q61 | DuckDB 2.0.1 | 3,695 | 5,493 | 1,886 | 219 |
| Q62 | iceblood 0.1.2 | 728 |  | 79 | 26 |
| Q62 | iceblood 0.1.2, no data cache | 544 |  | 284 | 25 |
| Q62 | DataFusion 56.0.0, Parquet files | 564 | 1,291 | 516 | 28 |
| Q62 | DuckDB 2.0.1, Parquet files | 619 | 1,270 | 360 | 26 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 871 | 1,637 | 796 | 25 |
| Q62 | Polars 2.2.0 | 1,153 | 1,370 | 453 | 28 |
| Q62 | ClickHouse 26.12.7.8 | 1,670 | 3,334 | 375 | 50 |
| Q62 | DuckDB 2.0.1 | 1,948 | 3,305 | 1,013 | 26 |
| Q63 | iceblood 0.1.2 | 831 |  | 90 | 140 |
| Q63 | iceblood 0.1.2, no data cache | 916 |  | 511 | 139 |
| Q63 | DataFusion 56.0.0, Parquet files | 628 | 1,219 | 524 | 151 |
| Q63 | DuckDB 2.0.1, Parquet files | 942 | 1,535 | 299 | 140 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,189 | 1,831 | 1,220 | 140 |
| Q63 | Polars 2.2.0 | 1,548 | 1,762 | 690 | 152 |
| Q63 | ClickHouse 26.12.7.8 | 1,905 | 3,177 | 320 | 294 |
| Q63 | DuckDB 2.0.1 | 2,164 | 3,210 | 832 | 141 |
| Q64 | iceblood 0.1.2 | 1,237 |  | 131 | 446 |
| Q64 | iceblood 0.1.2, no data cache | 2,310 |  | 1,772 | 448 |
| Q64 | DataFusion 56.0.0, Parquet files | 4,180 | 6,016 | 4,749 | 1,003 |
| Q64 | DuckDB 2.0.1, Parquet files | 2,900 | 4,690 | 1,483 | 445 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,365 | 11,365 | 9,077 | 895 |
| Q64 | Polars 2.2.0 | 2,849 | 3,063 | 2,249 | 506 |
| Q64 | ClickHouse 26.12.7.8 | 7,822 | 11,952 | 2,965 | 647 |
| Q64 | DuckDB 2.0.1 | 6,073 | 9,399 | 3,204 | 445 |
| Q65 | iceblood 0.1.2 | 688 |  | 84 | 143 |
| Q65 | iceblood 0.1.2, no data cache | 977 |  | 594 | 141 |
| Q65 | DataFusion 56.0.0, Parquet files | 1,194 | 1,797 | 1,064 | 303 |
| Q65 | DuckDB 2.0.1, Parquet files | 1,019 | 1,549 | 568 | 144 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,163 | 2,793 | 2,247 | 279 |
| Q65 | Polars 2.2.0 | 1,434 | 1,652 | 653 | 155 |
| Q65 | ClickHouse 26.12.7.8 | 1,981 | 3,289 | 579 | 294 |
| Q65 | DuckDB 2.0.1 | 2,304 | 3,310 | 1,114 | 144 |
| Q66 | iceblood 0.1.2 | 793 |  | 81 | 171 |
| Q66 | iceblood 0.1.2, no data cache | 908 |  | 528 | 161 |
| Q66 | DataFusion 56.0.0, Parquet files | 737 | 1,710 | 672 | 178 |
| Q66 | DuckDB 2.0.1, Parquet files | 1,216 | 2,010 | 683 | 172 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,448 | 2,324 | 1,368 | 153 |
| Q66 | Polars 2.2.0 | 1,907 | 2,124 | 1,049 | 177 |
| Q66 | DuckDB 2.0.1 | 2,922 | 4,597 | 1,441 | 172 |
| Q67 | iceblood 0.1.2 | 821 |  | 112 | 166 |
| Q67 | iceblood 0.1.2, no data cache | 910 |  | 528 | 167 |
| Q67 | DataFusion 56.0.0, Parquet files | 2,048 | 2,698 | 2,154 | 184 |
| Q67 | DuckDB 2.0.1, Parquet files | 1,540 | 2,086 | 987 | 167 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,194 | 3,865 | 3,036 | 166 |
| Q67 | Polars 2.2.0 | 1,930 | 2,145 | 1,257 | 184 |
| Q67 | ClickHouse 26.12.7.8 | 5,808 | 7,091 | 4,267 | 430 |
| Q67 | DuckDB 2.0.1 | 2,716 | 3,721 | 1,504 | 167 |
| Q68 | iceblood 0.1.2 | 796 |  | 84 | 298 |
| Q68 | iceblood 0.1.2, no data cache | 1,269 |  | 837 | 297 |
| Q68 | DataFusion 56.0.0, Parquet files | 922 | 1,850 | 893 | 319 |
| Q68 | DuckDB 2.0.1, Parquet files | 1,380 | 2,190 | 554 | 296 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,446 | 3,381 | 2,410 | 296 |
| Q68 | Polars 2.2.0 | 1,862 | 2,080 | 901 | 318 |
| Q68 | ClickHouse 26.12.7.8 | 2,665 | 4,757 | 550 | 595 |
| Q68 | DuckDB 2.0.1 | 2,974 | 4,482 | 1,311 | 297 |
| Q69 | iceblood 0.1.2 | 674 |  | 81 | 55 |
| Q69 | iceblood 0.1.2, no data cache | 1,309 |  | 770 | 52 |
| Q69 | DataFusion 56.0.0, Parquet files | 911 | 1,998 | 844 | 54 |
| Q69 | DuckDB 2.0.1, Parquet files | 1,432 | 2,368 | 668 | 52 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,732 | 3,010 | 1,797 | 44 |
| Q69 | Polars 2.2.0 | 1,962 | 2,183 | 961 | 54 |
| Q69 | ClickHouse 26.12.7.8 | 3,280 | 5,478 | 670 | 312 |
| Q69 | DuckDB 2.0.1 | 3,565 | 5,349 | 1,565 | 52 |
| Q70 | iceblood 0.1.2 | 668 |  | 77 | 100 |
| Q70 | iceblood 0.1.2, no data cache | 1,084 |  | 738 | 195 |
| Q70 | DataFusion 56.0.0, Parquet files | 1,154 | 1,689 | 1,116 | 197 |
| Q70 | DuckDB 2.0.1, Parquet files | 1,049 | 1,496 | 487 | 100 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,017 | 2,485 | 2,113 | 196 |
| Q70 | Polars 2.2.0 | 1,776 | 2,000 | 873 | 199 |
| Q70 | ClickHouse 26.12.7.8 | 1,682 | 2,622 | 482 | 202 |
| Q70 | DuckDB 2.0.1 | 1,847 | 2,622 | 886 | 101 |
| Q71 | iceblood 0.1.2 | 844 |  | 84 | 302 |
| Q71 | iceblood 0.1.2, no data cache | 1,064 |  | 584 | 293 |
| Q71 | DataFusion 56.0.0, Parquet files | 678 | 1,603 | 618 | 309 |
| Q71 | DuckDB 2.0.1, Parquet files | 1,592 | 2,384 | 555 | 302 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,612 | 2,517 | 1,586 | 234 |
| Q71 | Polars 2.2.0 | 2,476 | 2,696 | 1,579 | 308 |
| Q71 | ClickHouse 26.12.7.8 | 2,269 | 4,173 | 725 | 458 |
| Q71 | DuckDB 2.0.1 | 2,691 | 4,226 | 1,323 | 302 |
| Q72 | iceblood 0.1.2 | 1,133 |  | 133 | 210 |
| Q72 | iceblood 0.1.2, no data cache | 1,765 |  | 1,225 | 204 |
| Q72 | DataFusion 56.0.0, Parquet files | 160,889 | 162,169 | 165,179 | 385 |
| Q72 | DuckDB 2.0.1, Parquet files | 1,880 | 3,162 | 881 | 211 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,816 | 6,097 | 4,476 | 382 |
| Q72 | Polars 2.2.0 | 2,248 | 2,469 | 1,276 | 230 |
| Q72 | ClickHouse 26.12.7.8 | 8,456 | 11,245 | 4,072 | 292 |
| Q72 | DuckDB 2.0.1 | 4,694 | 6,982 | 2,067 | 211 |
| Q73 | iceblood 0.1.2 | 571 |  | 76 | 52 |
| Q73 | iceblood 0.1.2, no data cache | 763 |  | 429 | 50 |
| Q73 | DataFusion 56.0.0, Parquet files | 611 | 1,334 | 559 | 90 |
| Q73 | DuckDB 2.0.1, Parquet files | 911 | 1,559 | 354 | 53 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,901 | 2,602 | 1,914 | 51 |
| Q73 | Polars 2.2.0 | 1,819 | 2,041 | 771 | 90 |
| Q73 | ClickHouse 26.12.7.8 | 1,894 | 3,505 | 375 | 241 |
| Q73 | DuckDB 2.0.1 | 2,296 | 3,573 | 1,001 | 53 |
| Q74 | iceblood 0.1.2 | 838 |  | 87 | 138 |
| Q74 | iceblood 0.1.2, no data cache | 877 |  | 623 | 136 |
| Q74 | DataFusion 56.0.0, Parquet files | 2,182 | 2,787 | 1,938 | 276 |
| Q74 | DuckDB 2.0.1, Parquet files | 1,103 | 1,643 | 584 | 138 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,944 | 4,587 | 3,730 | 275 |
| Q74 | Polars 2.2.0 | 1,978 | 2,194 | 1,347 | 141 |
| Q74 | ClickHouse 26.12.7.8 | 3,525 | 4,750 | 1,734 | 362 |
| Q74 | DuckDB 2.0.1 | 2,275 | 3,304 | 1,137 | 138 |
| Q75 | iceblood 0.1.2 | 986 |  | 101 | 381 |
| Q75 | iceblood 0.1.2, no data cache | 1,223 |  | 743 | 372 |
| Q75 | DataFusion 56.0.0, Parquet files | 1,707 | 3,023 | 1,831 | 814 |
| Q75 | DuckDB 2.0.1, Parquet files | 2,434 | 3,486 | 1,054 | 380 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,206 | 4,336 | 2,980 | 706 |
| Q75 | Polars 2.2.0 | 3,047 | 3,264 | 2,425 | 411 |
| Q75 | DuckDB 2.0.1 | 4,070 | 6,142 | 2,060 | 381 |
| Q76 | iceblood 0.1.2 | 982 |  | 79 | 300 |
| Q76 | iceblood 0.1.2, no data cache | 876 |  | 437 | 297 |
| Q76 | DataFusion 56.0.0, Parquet files | 663 | 1,603 | 585 | 313 |
| Q76 | DuckDB 2.0.1, Parquet files | 1,355 | 2,127 | 638 | 301 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,267 | 2,136 | 1,105 | 301 |
| Q76 | Polars 2.2.0 | 1,366 | 1,605 | 491 | 311 |
| Q76 | ClickHouse 26.12.7.8 | 2,197 | 4,073 | 634 | 595 |
| Q76 | DuckDB 2.0.1 | 2,654 | 4,101 | 1,277 | 301 |
| Q77 | iceblood 0.1.2 | 869 |  | 126 | 365 |
| Q77 | iceblood 0.1.2, no data cache | 964 |  | 437 | 362 |
| Q77 | DataFusion 56.0.0, Parquet files | 938 | 2,373 | 952 | 366 |
| Q77 | DuckDB 2.0.1, Parquet files | 2,264 | 3,533 | 1,070 | 365 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,723 | 3,029 | 1,660 | 277 |
| Q77 | Polars 2.2.0 | 3,121 | 3,341 | 2,249 | 368 |
| Q77 | ClickHouse 26.12.7.8 | 3,616 | 6,419 | 1,111 | 632 |
| Q77 | DuckDB 2.0.1 | 4,112 | 6,415 | 2,277 | 366 |
| Q78 | iceblood 0.1.2 | 1,246 |  | 127 | 435 |
| Q78 | iceblood 0.1.2, no data cache | 1,901 |  | 1,454 | 604 |
| Q78 | DataFusion 56.0.0, Parquet files | 1,951 | 3,215 | 1,730 | 463 |
| Q78 | DuckDB 2.0.1, Parquet files | 1,963 | 2,953 | 939 | 435 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,492 | 3,567 | 2,563 | 423 |
| Q78 | Polars 2.2.0 | 2,586 | 2,814 | 1,601 | 462 |
| Q78 | ClickHouse 26.12.7.8 | 4,072 | 6,338 | 943 | 793 |
| Q78 | DuckDB 2.0.1 | 3,363 | 5,082 | 1,745 | 435 |
| Q79 | iceblood 0.1.2 | 792 |  | 72 | 183 |
| Q79 | iceblood 0.1.2, no data cache | 984 |  | 552 | 181 |
| Q79 | DataFusion 56.0.0, Parquet files | 744 | 1,559 | 637 | 205 |
| Q79 | DuckDB 2.0.1, Parquet files | 1,054 | 1,702 | 428 | 184 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,887 | 2,651 | 1,967 | 188 |
| Q79 | Polars 2.2.0 | 1,658 | 1,876 | 801 | 205 |
| Q79 | ClickHouse 26.12.7.8 | 2,246 | 3,759 | 408 | 420 |
| Q79 | DuckDB 2.0.1 | 2,516 | 3,729 | 1,069 | 184 |
| Q80 | iceblood 0.1.2 | 1,177 |  | 131 | 584 |
| Q80 | iceblood 0.1.2, no data cache | 1,370 |  | 726 | 535 |
| Q80 | DataFusion 56.0.0, Parquet files | 1,158 | 2,796 | 1,217 | 623 |
| Q80 | DuckDB 2.0.1, Parquet files | 2,265 | 3,858 | 1,268 | 584 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,122 | 3,864 | 2,016 | 445 |
| Q80 | Polars 2.2.0 | 3,103 | 3,317 | 2,111 | 624 |
| Q80 | ClickHouse 26.12.7.8 | 4,526 | 8,584 | 1,297 | 927 |
| Q80 | DuckDB 2.0.1 | 5,254 | 8,309 | 2,849 | 584 |
| Q81 | iceblood 0.1.2 | 419 |  | 83 | 24 |
| Q81 | iceblood 0.1.2, no data cache | 888 |  | 531 | 27 |
| Q81 | DataFusion 56.0.0, Parquet files | 723 | 1,398 | 685 | 40 |
| Q81 | DuckDB 2.0.1, Parquet files | 878 | 1,413 | 465 | 23 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,626 | 2,227 | 1,524 | 33 |
| Q81 | Polars 2.2.0 | 1,628 | 1,847 | 1,024 | 25 |
| Q81 | ClickHouse 26.12.7.8 | 2,110 | 3,403 | 631 | 39 |
| Q81 | DuckDB 2.0.1 | 1,978 | 3,015 | 907 | 23 |
| Q82 | iceblood 0.1.2 | 991 |  | 79 | 120 |
| Q82 | iceblood 0.1.2, no data cache | 970 |  | 619 | 119 |
| Q82 | DataFusion 56.0.0, Parquet files | 1,278 | 1,999 | 1,325 | 120 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,175 | 1,710 | 286 | 122 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,095 | 2,733 | 2,056 | 102 |
| Q82 | Polars 2.2.0 | 1,704 | 1,920 | 968 | 120 |
| Q82 | ClickHouse 26.12.7.8 | 1,696 | 3,003 | 306 | 179 |
| Q82 | DuckDB 2.0.1 | 2,189 | 3,226 | 799 | 122 |
| Q83 | iceblood 0.1.2 | 515 |  | 79 | 26 |
| Q83 | iceblood 0.1.2, no data cache | 851 |  | 441 | 26 |
| Q83 | DataFusion 56.0.0, Parquet files | 836 | 1,607 | 754 | 28 |
| Q83 | DuckDB 2.0.1, Parquet files | 1,324 | 2,084 | 926 | 25 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,543 | 2,255 | 1,650 | 28 |
| Q83 | Polars 2.2.0 | 1,503 | 1,718 | 896 | 27 |
| Q83 | ClickHouse 26.12.7.8 | 2,786 | 4,287 | 988 | 54 |
| Q83 | DuckDB 2.0.1 | 2,767 | 4,004 | 1,640 | 25 |
| Q84 | iceblood 0.1.2 | 429 |  | 79 | 22 |
| Q84 | iceblood 0.1.2, no data cache | 773 |  | 467 | 21 |
| Q84 | DataFusion 56.0.0, Parquet files | 656 | 1,523 | 605 | 19 |
| Q84 | DuckDB 2.0.1, Parquet files | 768 | 1,574 | 420 | 19 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,019 | 1,830 | 1,033 | 20 |
| Q84 | Polars 2.2.0 | 1,528 | 1,743 | 557 | 20 |
| Q84 | ClickHouse 26.12.7.8 | 2,146 | 4,045 | 423 | 28 |
| Q84 | DuckDB 2.0.1 | 2,704 | 4,236 | 1,198 | 19 |
| Q85 | iceblood 0.1.2 | 825 |  | 77 | 91 |
| Q85 | iceblood 0.1.2, no data cache | 1,278 |  | 805 | 92 |
| Q85 | DataFusion 56.0.0, Parquet files | 1,169 | 2,286 | 1,256 | 92 |
| Q85 | DuckDB 2.0.1, Parquet files | 1,298 | 2,220 | 601 | 89 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,069 | 3,057 | 2,050 | 91 |
| Q85 | Polars 2.2.0 | 1,360 | 1,576 | 608 | 90 |
| Q85 | ClickHouse 26.12.7.8 | 3,128 | 5,568 | 675 | 204 |
| Q85 | DuckDB 2.0.1 | 3,157 | 5,107 | 1,492 | 89 |
| Q86 | iceblood 0.1.2 | 560 |  | 75 | 42 |
| Q86 | iceblood 0.1.2, no data cache | 641 |  | 357 | 42 |
| Q86 | DataFusion 56.0.0, Parquet files | 401 | 906 | 368 | 42 |
| Q86 | DuckDB 2.0.1, Parquet files | 630 | 1,071 | 223 | 42 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 662 | 1,133 | 497 | 42 |
| Q86 | Polars 2.2.0 | 1,207 | 1,423 | 355 | 42 |
| Q86 | ClickHouse 26.12.7.8 | 1,471 | 2,478 | 231 | 80 |
| Q86 | DuckDB 2.0.1 | 1,496 | 2,268 | 596 | 42 |
| Q87 | iceblood 0.1.2 | 662 |  | 89 | 48 |
| Q87 | iceblood 0.1.2, no data cache | 815 |  | 410 | 46 |
| Q87 | DataFusion 56.0.0, Parquet files | 994 | 1,816 | 1,083 | 53 |
| Q87 | DuckDB 2.0.1, Parquet files | 1,279 | 1,912 | 706 | 48 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,758 | 2,646 | 1,901 | 52 |
| Q87 | Polars 2.2.0 | 1,693 | 1,910 | 820 | 48 |
| Q87 | ClickHouse 26.12.7.8 | 2,598 | 4,257 | 775 | 262 |
| Q87 | DuckDB 2.0.1 | 2,348 | 3,676 | 1,451 | 48 |
| Q88 | iceblood 0.1.2 | 483 |  | 84 | 27 |
| Q88 | iceblood 0.1.2, no data cache | 562 |  | 274 | 25 |
| Q88 | DataFusion 56.0.0, Parquet files | 823 | 1,408 | 599 | 318 |
| Q88 | DuckDB 2.0.1, Parquet files | 2,682 | 3,218 | 2,187 | 27 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,550 | 2,115 | 1,432 | 194 |
| Q88 | Polars 2.2.0 | 3,609 | 3,838 | 2,605 | 167 |
| Q88 | ClickHouse 26.12.7.8 | 3,456 | 4,713 | 2,306 | 186 |
| Q88 | DuckDB 2.0.1 | 3,961 | 5,070 | 2,938 | 27 |
| Q89 | iceblood 0.1.2 | 827 |  | 77 | 140 |
| Q89 | iceblood 0.1.2, no data cache | 835 |  | 533 | 138 |
| Q89 | DataFusion 56.0.0, Parquet files | 693 | 1,310 | 600 | 151 |
| Q89 | DuckDB 2.0.1, Parquet files | 909 | 1,455 | 302 | 140 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,488 | 2,091 | 1,251 | 140 |
| Q89 | Polars 2.2.0 | 1,501 | 1,716 | 708 | 151 |
| Q89 | ClickHouse 26.12.7.8 | 1,723 | 2,987 | 337 | 294 |
| Q89 | DuckDB 2.0.1 | 2,086 | 3,290 | 798 | 141 |
| Q90 | iceblood 0.1.2 | 422 |  | 80 | 13 |
| Q90 | iceblood 0.1.2, no data cache | 533 |  | 236 | 12 |
| Q90 | DataFusion 56.0.0, Parquet files | 395 | 993 | 328 | 31 |
| Q90 | DuckDB 2.0.1, Parquet files | 829 | 1,575 | 502 | 12 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 748 | 1,342 | 719 | 24 |
| Q90 | Polars 2.2.0 | 1,411 | 1,628 | 1,022 | 16 |
| Q90 | ClickHouse 26.12.7.8 | 1,645 | 2,962 | 541 | 37 |
| Q90 | DuckDB 2.0.1 | 2,005 | 3,049 | 1,004 | 13 |
| Q91 | iceblood 0.1.2 | 481 |  | 75 | 23 |
| Q91 | iceblood 0.1.2, no data cache | 817 |  | 469 | 15 |
| Q91 | DataFusion 56.0.0, Parquet files | 912 | 1,915 | 905 | 14 |
| Q91 | DuckDB 2.0.1, Parquet files | 815 | 1,815 | 471 | 12 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,359 | 2,325 | 1,443 | 14 |
| Q91 | Polars 2.2.0 | 1,276 | 1,493 | 522 | 17 |
| Q91 | ClickHouse 26.12.7.8 | 2,424 | 4,684 | 521 | 33 |
| Q91 | DuckDB 2.0.1 | 2,815 | 4,560 | 1,341 | 13 |
| Q92 | iceblood 0.1.2 | 674 |  | 73 | 43 |
| Q92 | iceblood 0.1.2, no data cache | 696 |  | 337 | 42 |
| Q92 | DataFusion 56.0.0, Parquet files | 685 | 1,215 | 708 | 83 |
| Q92 | DuckDB 2.0.1, Parquet files | 1,001 | 1,398 | 328 | 47 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,168 | 1,655 | 1,111 | 83 |
| Q92 | Polars 2.2.0 | 2,140 | 2,369 | 1,543 | 84 |
| Q92 | ClickHouse 26.12.7.8 | 1,563 | 2,565 | 356 | 82 |
| Q92 | DuckDB 2.0.1 | 1,949 | 2,799 | 722 | 47 |
| Q93 | iceblood 0.1.2 | 727 |  | 73 | 193 |
| Q93 | iceblood 0.1.2, no data cache | 969 |  | 527 | 191 |
| Q93 | DataFusion 56.0.0, Parquet files | 831 | 1,302 | 826 | 192 |
| Q93 | DuckDB 2.0.1, Parquet files | 1,075 | 1,503 | 263 | 193 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 968 | 1,498 | 808 | 192 |
| Q93 | Polars 2.2.0 | 1,603 | 1,821 | 936 | 192 |
| Q93 | ClickHouse 26.12.7.8 | 1,586 | 2,595 | 277 | 429 |
| Q93 | DuckDB 2.0.1 | 2,028 | 2,773 | 662 | 193 |
| Q94 | iceblood 0.1.2 | 651 |  | 76 | 72 |
| Q94 | iceblood 0.1.2, no data cache | 941 |  | 662 | 76 |
| Q94 | DataFusion 56.0.0, Parquet files | 745 | 1,466 | 691 | 96 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,095 | 1,748 | 416 | 70 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,051 | 1,814 | 1,088 | 80 |
| Q94 | Polars 2.2.0 | 1,811 | 2,025 | 1,084 | 97 |
| Q94 | ClickHouse 26.12.7.8 | 2,439 | 4,205 | 461 | 150 |
| Q94 | DuckDB 2.0.1 | 2,403 | 3,644 | 1,023 | 70 |
| Q95 | iceblood 0.1.2 | 689 |  | 76 | 72 |
| Q95 | iceblood 0.1.2, no data cache | 1,168 |  | 881 | 89 |
| Q95 | DataFusion 56.0.0, Parquet files | 729 | 1,546 | 836 | 115 |
| Q95 | DuckDB 2.0.1, Parquet files | 1,297 | 2,020 | 748 | 70 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,259 | 2,061 | 1,225 | 88 |
| Q95 | Polars 2.2.0 | 1,821 | 2,040 | 1,054 | 96 |
| Q95 | ClickHouse 26.12.7.8 | 3,138 | 4,740 | 1,063 | 148 |
| Q95 | DuckDB 2.0.1 | 2,548 | 3,825 | 1,349 | 70 |
| Q96 | iceblood 0.1.2 | 483 |  | 78 | 27 |
| Q96 | iceblood 0.1.2, no data cache | 766 |  | 289 | 25 |
| Q96 | DataFusion 56.0.0, Parquet files | 451 | 1,079 | 427 | 42 |
| Q96 | DuckDB 2.0.1, Parquet files | 721 | 1,253 | 285 | 27 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,359 | 1,966 | 1,324 | 26 |
| Q96 | Polars 2.2.0 | 1,276 | 1,492 | 573 | 49 |
| Q96 | ClickHouse 26.12.7.8 | 1,499 | 2,754 | 282 | 186 |
| Q96 | DuckDB 2.0.1 | 1,746 | 2,826 | 773 | 27 |
| Q97 | iceblood 0.1.2 | 749 |  | 78 | 142 |
| Q97 | iceblood 0.1.2, no data cache | 750 |  | 450 | 140 |
| Q97 | DataFusion 56.0.0, Parquet files | 865 | 1,422 | 777 | 153 |
| Q97 | DuckDB 2.0.1, Parquet files | 1,083 | 1,487 | 370 | 142 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,311 | 2,010 | 1,205 | 137 |
| Q97 | Polars 2.2.0 | 1,677 | 1,892 | 879 | 153 |
| Q97 | ClickHouse 26.12.7.8 | 1,693 | 2,658 | 404 | 260 |
| Q97 | DuckDB 2.0.1 | 1,734 | 2,555 | 739 | 143 |
| Q98 | iceblood 0.1.2 | 764 |  | 71 | 165 |
| Q98 | iceblood 0.1.2, no data cache | 929 |  | 649 | 164 |
| Q98 | DataFusion 56.0.0, Parquet files | 845 | 1,329 | 719 | 176 |
| Q98 | DuckDB 2.0.1, Parquet files | 1,062 | 1,472 | 271 | 165 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,017 | 1,586 | 1,159 | 165 |
| Q98 | Polars 2.2.0 | 1,538 | 1,756 | 759 | 176 |
| Q98 | ClickHouse 26.12.7.8 | 1,552 | 2,472 | 241 | 251 |
| Q98 | DuckDB 2.0.1 | 1,721 | 2,494 | 629 | 166 |
| Q99 | iceblood 0.1.2 | 527 |  | 74 | 37 |
| Q99 | iceblood 0.1.2, no data cache | 570 |  | 229 | 32 |
| Q99 | DataFusion 56.0.0, Parquet files | 763 | 1,457 | 532 | 45 |
| Q99 | DuckDB 2.0.1, Parquet files | 656 | 1,326 | 345 | 33 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,193 | 1,929 | 1,120 | 37 |
| Q99 | Polars 2.2.0 | 1,139 | 1,371 | 476 | 49 |
| Q99 | ClickHouse 26.12.7.8 | 1,661 | 3,269 | 416 | 120 |
| Q99 | DuckDB 2.0.1 | 2,077 | 3,307 | 1,000 | 33 |

## Answers

Every answer was compared with DuckDB on native tables. Some averages and ratios have fewer digits, because the decimal division of DataFusion, ClickHouse and Polars keeps fewer. In two queries that shows in another way: in Q49 a rank is 340 instead of 342, because ratios with fewer digits tie (Polars, DataFusion), and in Q78 a ratio of 0.975 is rounded up instead of down. DuckDB gives the same values when its ratios are cut to 8 decimals.
