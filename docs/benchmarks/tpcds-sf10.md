# TPC-DS SF10 on Iceberg in R2

The 99 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-25. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 7 to 21 Gbit/s over 64 connections, with a median of 61 to 75 ms to the first byte.

## Results

Geometric mean time per query (lower is better), over the 93 queries that every engine runs. ClickHouse fails Q36, Q47, Q49, Q57, Q66 and Q75:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Cold without opening, Warm -->

| Engine | Cold | Cold without opening | Warm |
|---|---:|---:|---:|
| **iceblood 0.1.2** | **752 ms** | **752 ms** (included) | **83 ms** |
| **iceblood 0.1.2, no data cache** | **976 ms** | **976 ms** (included) | **604 ms** |
| DataFusion 56.0.0, Parquet files | 1,806 ms | 1,014 ms | 960 ms |
| DuckDB 2.0.1, Parquet files | 1,812 ms | 1,162 ms | 504 ms |
| Polars 2.2.0 | 2,039 ms | 1,814 ms | 995 ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,507 ms | 1,737 ms | 1,681 ms |
| DuckDB 2.0.1 | 3,628 ms | 2,436 ms | 1,114 ms |
| ClickHouse 26.12.7.8 | 3,916 ms | 2,383 ms | 614 ms |

| iceblood's speedup over | Cold | Cold without opening | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|---:|
| DataFusion 56.0.0, Parquet files | 2.40x | 1.35x | 11.50x | 1.85x | 1.59x |
| DuckDB 2.0.1, Parquet files | 2.41x | 1.54x | 6.04x | 1.86x | 0.84x |
| Polars 2.2.0 | 2.71x | 2.41x | 11.92x | 2.09x | 1.65x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.33x | 2.31x | 20.13x | 2.57x | 2.78x |
| DuckDB 2.0.1 | 4.82x | 3.24x | 13.34x | 3.72x | 1.84x |
| ClickHouse 26.12.7.8 | 5.21x | 3.17x | 7.36x | 4.01x | 1.02x |

All 99 queries, without ClickHouse:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold | Cold without opening | Warm |
|---|---:|---:|---:|
| **iceblood 0.1.2** | **758 ms** | **758 ms** (included) | **84 ms** |
| **iceblood 0.1.2, no data cache** | **974 ms** | **974 ms** (included) | **602 ms** |
| DuckDB 2.0.1, Parquet files | 1,826 ms | 1,170 ms | 507 ms |
| DataFusion 56.0.0, Parquet files | 1,828 ms | 1,027 ms | 976 ms |
| Polars 2.2.0 | 2,049 ms | 1,824 ms | 1,003 ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,551 ms | 1,773 ms | 1,716 ms |
| DuckDB 2.0.1 | 3,652 ms | 2,446 ms | 1,119 ms |

- **Cold** is the first query of a new process, with opening its tables: `CREATE VIEW` or `CREATE TABLE`, which already reads metadata in DuckDB, ClickHouse and DataFusion. iceblood opens its tables inside the query, so its time always includes it.
- **Cold, iceblood is the fastest on all 99 queries.** Without its data cache it is slower than DataFusion on one, Q29 (2,461 ms vs. 2,153 ms).
- **Without opening**, which favors the other engines, iceblood is slower than DataFusion on 31 of the 99 queries, by the most on Q76, Q5, Q33 and Q18 (0.2 to 0.3 s), and than DuckDB on the Parquet files on Q62. On average it is 1.35x and 1.54x faster than these two.
- **Warm, the data cache decides.** iceblood keeps decompressed pages, and is the fastest on all 99 queries. DuckDB and ClickHouse cache file contents as stored.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run. That is the fair comparison with these two when warm: 1.67x and 1.62x faster on average, and slower on 11 and 14 of the 99 queries. DuckDB and ClickHouse keep their caches in memory: DuckDB on the Parquet files is then faster than iceblood on 73 of 99, ClickHouse on 54 of 93.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

## What the rows read

- **iceblood, DuckDB, ClickHouse and Polars** read the Iceberg tables. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **SQL**: all engines start from the same SQL text, Polars included.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It is faster in total and slower on average.
- **Quixote and blood_sql** are missing because the versions tested only read local files.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs, over the 93 queries that every engine runs:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.1.2 | 74.9 s | 73.9 s | 73.1 s | 8.0 s | 14.6 GB |
| iceblood 0.1.2, no data cache | 98.1 s | 99.3 s | 95.7 s | 62.6 s | 15.7 GB |
| DataFusion 56.0.0, Parquet files | 330.5 s | 334.7 s | 339.1 s | 262.6 s | 22.4 GB |
| DuckDB 2.0.1, Parquet files | 180.6 s | 181.0 s | 178.7 s | 54.4 s | 14.4 GB |
| Polars 2.2.0 | 196.2 s | 197.2 s | 195.6 s | 104.0 s | 18.0 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 262.4 s | 262.2 s | 260.7 s | 184.1 s | 19.2 GB |
| DuckDB 2.0.1 | 358.6 s | 361.1 s | 357.1 s | 113.3 s | 14.4 GB |
| ClickHouse 26.12.7.8 | 400.1 s | 399.9 s | 399.7 s | 84.8 s | 29.8 GB |

- **Totals** of DataFusion are dominated by Q72, which takes it 162 seconds with its default settings and 6 seconds with filter pushdown.
- **The link** was weaker before the first round (7 Gbit/s) than before the others (14.5 and 21). The totals hardly show it.
- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Without opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.1.2 | 519 |  | 77 | 24 |
| Q1 | iceblood 0.1.2, no data cache | 673 |  | 420 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,138 | 589 | 659 | 46 |
| Q1 | DuckDB 2.0.1, Parquet files | 1,144 | 593 | 325 | 24 |
| Q1 | Polars 2.2.0 | 1,862 | 1,643 | 1,109 | 24 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,045 | 1,477 | 1,489 | 46 |
| Q1 | DuckDB 2.0.1 | 2,866 | 1,834 | 826 | 24 |
| Q1 | ClickHouse 26.12.7.8 | 3,214 | 1,769 | 493 | 45 |
| Q2 | iceblood 0.1.2 | 576 |  | 78 | 69 |
| Q2 | iceblood 0.1.2, no data cache | 861 |  | 443 | 68 |
| Q2 | DataFusion 56.0.0, Parquet files | 1,496 | 965 | 981 | 135 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,319 | 812 | 387 | 69 |
| Q2 | Polars 2.2.0 | 2,030 | 1,813 | 1,258 | 69 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,973 | 1,510 | 1,344 | 89 |
| Q2 | DuckDB 2.0.1 | 2,416 | 1,661 | 751 | 69 |
| Q2 | ClickHouse 26.12.7.8 | 2,372 | 1,426 | 565 | 138 |
| Q3 | iceblood 0.1.2 | 793 |  | 70 | 162 |
| Q3 | iceblood 0.1.2, no data cache | 927 |  | 616 | 163 |
| Q3 | DataFusion 56.0.0, Parquet files | 1,100 | 625 | 765 | 173 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,379 | 954 | 233 | 162 |
| Q3 | Polars 2.2.0 | 1,706 | 1,487 | 684 | 173 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,856 | 1,358 | 1,271 | 162 |
| Q3 | DuckDB 2.0.1 | 2,511 | 1,744 | 593 | 163 |
| Q3 | ClickHouse 26.12.7.8 | 2,401 | 1,497 | 235 | 251 |
| Q4 | iceblood 0.1.2 | 1,188 |  | 152 | 553 |
| Q4 | iceblood 0.1.2, no data cache | 1,288 |  | 833 | 617 |
| Q4 | DataFusion 56.0.0, Parquet files | 5,100 | 4,347 | 4,433 | 1,247 |
| Q4 | DuckDB 2.0.1, Parquet files | 2,300 | 1,657 | 902 | 603 |
| Q4 | Polars 2.2.0 | 3,301 | 3,086 | 2,413 | 627 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,889 | 7,125 | 6,928 | 1,084 |
| Q4 | DuckDB 2.0.1 | 4,225 | 3,008 | 1,748 | 603 |
| Q4 | ClickHouse 26.12.7.8 | 8,789 | 7,171 | 4,048 | 875 |
| Q5 | iceblood 0.1.2 | 1,330 |  | 127 | 404 |
| Q5 | iceblood 0.1.2, no data cache | 1,408 |  | 781 | 407 |
| Q5 | DataFusion 56.0.0, Parquet files | 2,530 | 1,015 | 650 | 410 |
| Q5 | DuckDB 2.0.1, Parquet files | 2,798 | 1,493 | 886 | 405 |
| Q5 | Polars 2.2.0 | 2,714 | 2,495 | 1,572 | 412 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,573 | 1,175 | 1,059 | 302 |
| Q5 | DuckDB 2.0.1 | 6,678 | 4,084 | 2,108 | 405 |
| Q5 | ClickHouse 26.12.7.8 | 5,993 | 2,745 | 1,142 | 717 |
| Q6 | iceblood 0.1.2 | 645 |  | 73 | 101 |
| Q6 | iceblood 0.1.2, no data cache | 1,119 |  | 874 | 99 |
| Q6 | DataFusion 56.0.0, Parquet files | 1,715 | 944 | 872 | 111 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,916 | 1,256 | 523 | 99 |
| Q6 | Polars 2.2.0 | 2,034 | 1,817 | 518 | 110 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,498 | 1,658 | 1,686 | 99 |
| Q6 | DuckDB 2.0.1 | 3,950 | 2,582 | 1,184 | 99 |
| Q6 | ClickHouse 26.12.7.8 | 3,845 | 2,278 | 514 | 165 |
| Q7 | iceblood 0.1.2 | 950 |  | 75 | 300 |
| Q7 | iceblood 0.1.2, no data cache | 1,127 |  | 741 | 299 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,775 | 1,014 | 793 | 368 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,770 | 1,079 | 413 | 301 |
| Q7 | Polars 2.2.0 | 2,204 | 1,983 | 991 | 367 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,512 | 1,783 | 1,740 | 303 |
| Q7 | DuckDB 2.0.1 | 3,718 | 2,462 | 1,016 | 301 |
| Q7 | ClickHouse 26.12.7.8 | 3,861 | 2,209 | 442 | 494 |
| Q8 | iceblood 0.1.2 | 845 |  | 74 | 105 |
| Q8 | iceblood 0.1.2, no data cache | 918 |  | 684 | 103 |
| Q8 | DataFusion 56.0.0, Parquet files | 1,621 | 889 | 775 | 103 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,841 | 1,184 | 434 | 103 |
| Q8 | Polars 2.2.0 | 1,617 | 1,399 | 577 | 103 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,460 | 1,741 | 1,789 | 103 |
| Q8 | DuckDB 2.0.1 | 3,878 | 2,607 | 1,065 | 103 |
| Q8 | ClickHouse 26.12.7.8 | 3,793 | 2,199 | 433 | 211 |
| Q9 | iceblood 0.1.2 | 592 |  | 65 | 141 |
| Q9 | iceblood 0.1.2, no data cache | 608 |  | 361 | 140 |
| Q9 | DataFusion 56.0.0, Parquet files | 1,303 | 976 | 862 | 956 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,980 | 1,659 | 1,281 | 141 |
| Q9 | Polars 2.2.0 | 2,471 | 2,253 | 1,751 | 741 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,417 | 1,048 | 733 | 954 |
| Q9 | DuckDB 2.0.1 | 2,983 | 2,343 | 1,560 | 141 |
| Q9 | ClickHouse 26.12.7.8 | 3,639 | 2,974 | 1,417 | 270 |
| Q10 | iceblood 0.1.2 | 763 |  | 71 | 55 |
| Q10 | iceblood 0.1.2, no data cache | 1,228 |  | 856 | 53 |
| Q10 | DataFusion 56.0.0, Parquet files | 1,890 | 834 | 762 | 54 |
| Q10 | DuckDB 2.0.1, Parquet files | 2,496 | 1,601 | 640 | 52 |
| Q10 | Polars 2.2.0 | 2,027 | 1,813 | 1,022 | 55 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,644 | 1,632 | 1,650 | 45 |
| Q10 | DuckDB 2.0.1 | 5,377 | 3,583 | 1,530 | 52 |
| Q10 | ClickHouse 26.12.7.8 | 5,586 | 3,237 | 657 | 312 |
| Q11 | iceblood 0.1.2 | 834 |  | 108 | 205 |
| Q11 | iceblood 0.1.2, no data cache | 1,092 |  | 623 | 203 |
| Q11 | DataFusion 56.0.0, Parquet files | 3,201 | 2,552 | 2,652 | 432 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,735 | 1,140 | 797 | 206 |
| Q11 | Polars 2.2.0 | 2,320 | 2,105 | 1,624 | 219 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,056 | 4,368 | 4,280 | 430 |
| Q11 | DuckDB 2.0.1 | 3,361 | 2,387 | 1,322 | 206 |
| Q11 | ClickHouse 26.12.7.8 | 5,614 | 4,224 | 1,873 | 478 |
| Q12 | iceblood 0.1.2 | 569 |  | 70 | 46 |
| Q12 | iceblood 0.1.2, no data cache | 718 |  | 555 | 45 |
| Q12 | DataFusion 56.0.0, Parquet files | 953 | 492 | 415 | 46 |
| Q12 | DuckDB 2.0.1, Parquet files | 974 | 582 | 223 | 46 |
| Q12 | Polars 2.2.0 | 1,606 | 1,387 | 661 | 46 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,224 | 694 | 646 | 46 |
| Q12 | DuckDB 2.0.1 | 2,317 | 1,522 | 613 | 46 |
| Q12 | ClickHouse 26.12.7.8 | 2,577 | 1,528 | 227 | 82 |
| Q13 | iceblood 0.1.2 | 1,012 |  | 79 | 393 |
| Q13 | iceblood 0.1.2, no data cache | 1,186 |  | 782 | 392 |
| Q13 | DataFusion 56.0.0, Parquet files | 2,062 | 1,214 | 1,116 | 409 |
| Q13 | DuckDB 2.0.1, Parquet files | 2,023 | 1,226 | 527 | 392 |
| Q13 | Polars 2.2.0 | 2,060 | 1,841 | 769 | 409 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,832 | 3,005 | 2,980 | 389 |
| Q13 | DuckDB 2.0.1 | 4,315 | 2,790 | 1,247 | 392 |
| Q13 | ClickHouse 26.12.7.8 | 4,824 | 2,985 | 544 | 720 |
| Q14 | iceblood 0.1.2 | 1,343 |  | 218 | 279 |
| Q14 | iceblood 0.1.2, no data cache | 2,460 |  | 2,028 | 555 |
| Q14 | DataFusion 56.0.0, Parquet files | 3,166 | 2,143 | 2,199 | 882 |
| Q14 | DuckDB 2.0.1, Parquet files | 3,361 | 2,567 | 1,921 | 279 |
| Q14 | Polars 2.2.0 | 4,789 | 4,556 | 3,897 | 609 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,794 | 3,899 | 3,771 | 768 |
| Q14 | DuckDB 2.0.1 | 5,566 | 4,003 | 2,696 | 279 |
| Q14 | ClickHouse 26.12.7.8 | 15,234 | 13,296 | 12,558 | 641 |
| Q15 | iceblood 0.1.2 | 593 |  | 76 | 48 |
| Q15 | iceblood 0.1.2, no data cache | 730 |  | 452 | 46 |
| Q15 | DataFusion 56.0.0, Parquet files | 1,305 | 674 | 664 | 46 |
| Q15 | DuckDB 2.0.1, Parquet files | 1,464 | 889 | 313 | 46 |
| Q15 | Polars 2.2.0 | 1,539 | 1,315 | 446 | 46 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,712 | 1,011 | 964 | 15 |
| Q15 | DuckDB 2.0.1 | 2,973 | 1,985 | 810 | 46 |
| Q15 | ClickHouse 26.12.7.8 | 3,123 | 1,811 | 329 | 117 |
| Q16 | iceblood 0.1.2 | 625 |  | 72 | 99 |
| Q16 | iceblood 0.1.2, no data cache | 997 |  | 585 | 81 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,500 | 789 | 697 | 98 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,781 | 1,113 | 408 | 70 |
| Q16 | Polars 2.2.0 | 2,150 | 1,928 | 1,102 | 147 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,121 | 1,408 | 1,372 | 75 |
| Q16 | DuckDB 2.0.1 | 3,701 | 2,504 | 1,014 | 71 |
| Q16 | ClickHouse 26.12.7.8 | 3,879 | 2,129 | 466 | 302 |
| Q17 | iceblood 0.1.2 | 1,166 |  | 73 | 217 |
| Q17 | iceblood 0.1.2, no data cache | 1,367 |  | 896 | 208 |
| Q17 | DataFusion 56.0.0, Parquet files | 2,197 | 1,351 | 1,219 | 246 |
| Q17 | DuckDB 2.0.1, Parquet files | 3,058 | 2,304 | 612 | 161 |
| Q17 | Polars 2.2.0 | 2,565 | 2,346 | 1,880 | 246 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,676 | 2,767 | 2,687 | 182 |
| Q17 | DuckDB 2.0.1 | 5,106 | 3,548 | 1,320 | 161 |
| Q17 | ClickHouse 26.12.7.8 | 4,969 | 3,085 | 637 | 449 |
| Q18 | iceblood 0.1.2 | 1,062 |  | 78 | 197 |
| Q18 | iceblood 0.1.2, no data cache | 1,279 |  | 890 | 183 |
| Q18 | DataFusion 56.0.0, Parquet files | 1,699 | 832 | 832 | 203 |
| Q18 | DuckDB 2.0.1, Parquet files | 2,175 | 1,394 | 588 | 199 |
| Q18 | Polars 2.2.0 | 2,250 | 2,033 | 1,398 | 203 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,104 | 1,273 | 1,318 | 132 |
| Q18 | DuckDB 2.0.1 | 4,764 | 3,284 | 1,300 | 199 |
| Q18 | ClickHouse 26.12.7.8 | 4,898 | 2,904 | 596 | 350 |
| Q19 | iceblood 0.1.2 | 928 |  | 74 | 190 |
| Q19 | iceblood 0.1.2, no data cache | 1,062 |  | 795 | 186 |
| Q19 | DataFusion 56.0.0, Parquet files | 1,675 | 778 | 866 | 203 |
| Q19 | DuckDB 2.0.1, Parquet files | 2,000 | 1,215 | 455 | 186 |
| Q19 | Polars 2.2.0 | 1,827 | 1,609 | 758 | 203 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,813 | 1,922 | 1,864 | 186 |
| Q19 | DuckDB 2.0.1 | 4,282 | 2,800 | 1,228 | 187 |
| Q19 | ClickHouse 26.12.7.8 | 4,383 | 2,505 | 457 | 323 |
| Q20 | iceblood 0.1.2 | 691 |  | 71 | 83 |
| Q20 | iceblood 0.1.2, no data cache | 708 |  | 542 | 75 |
| Q20 | DataFusion 56.0.0, Parquet files | 1,051 | 500 | 608 | 83 |
| Q20 | DuckDB 2.0.1, Parquet files | 1,176 | 753 | 221 | 82 |
| Q20 | Polars 2.2.0 | 1,744 | 1,528 | 663 | 83 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 949 | 481 | 477 | 10 |
| Q20 | DuckDB 2.0.1 | 2,296 | 1,507 | 594 | 83 |
| Q20 | ClickHouse 26.12.7.8 | 2,290 | 1,297 | 238 | 51 |
| Q21 | iceblood 0.1.2 | 617 |  | 77 | 45 |
| Q21 | iceblood 0.1.2, no data cache | 620 |  | 416 | 45 |
| Q21 | DataFusion 56.0.0, Parquet files | 2,173 | 1,490 | 1,264 | 45 |
| Q21 | DuckDB 2.0.1, Parquet files | 1,169 | 665 | 268 | 45 |
| Q21 | Polars 2.2.0 | 1,513 | 1,296 | 643 | 45 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,328 | 1,676 | 1,634 | 22 |
| Q21 | DuckDB 2.0.1 | 2,804 | 1,735 | 770 | 45 |
| Q21 | ClickHouse 26.12.7.8 | 2,823 | 1,494 | 299 | 58 |
| Q22 | iceblood 0.1.2 | 619 |  | 77 | 100 |
| Q22 | iceblood 0.1.2, no data cache | 682 |  | 459 | 94 |
| Q22 | DataFusion 56.0.0, Parquet files | 3,468 | 2,965 | 3,036 | 95 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,240 | 839 | 458 | 95 |
| Q22 | Polars 2.2.0 | 2,092 | 1,876 | 1,196 | 95 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,048 | 4,553 | 4,247 | 81 |
| Q22 | DuckDB 2.0.1 | 2,366 | 1,615 | 862 | 95 |
| Q22 | ClickHouse 26.12.7.8 | 2,509 | 1,479 | 457 | 109 |
| Q23 | iceblood 0.1.2 | 1,307 |  | 171 | 315 |
| Q23 | iceblood 0.1.2, no data cache | 2,270 |  | 1,688 | 420 |
| Q23 | DataFusion 56.0.0, Parquet files | 2,867 | 1,970 | 1,905 | 727 |
| Q23 | DuckDB 2.0.1, Parquet files | 3,243 | 2,450 | 1,310 | 315 |
| Q23 | Polars 2.2.0 | 3,481 | 3,266 | 2,447 | 437 |
| Q23 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,807 | 2,848 | 2,774 | 625 |
| Q23 | DuckDB 2.0.1 | 5,637 | 4,108 | 2,322 | 315 |
| Q23 | ClickHouse 26.12.7.8 | 7,217 | 5,266 | 2,086 | 748 |
| Q24 | iceblood 0.1.2 | 1,093 |  | 85 | 201 |
| Q24 | iceblood 0.1.2, no data cache | 1,197 |  | 785 | 199 |
| Q24 | DataFusion 56.0.0, Parquet files | 3,136 | 2,205 | 2,097 | 421 |
| Q24 | DuckDB 2.0.1, Parquet files | 2,214 | 1,320 | 527 | 199 |
| Q24 | Polars 2.2.0 | 1,826 | 1,606 | 728 | 212 |
| Q24 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,755 | 3,880 | 4,058 | 398 |
| Q24 | DuckDB 2.0.1 | 4,525 | 3,047 | 1,331 | 199 |
| Q24 | ClickHouse 26.12.7.8 | 4,972 | 3,129 | 949 | 376 |
| Q25 | iceblood 0.1.2 | 1,566 |  | 95 | 314 |
| Q25 | iceblood 0.1.2, no data cache | 2,232 |  | 1,797 | 532 |
| Q25 | DataFusion 56.0.0, Parquet files | 2,364 | 1,440 | 1,383 | 341 |
| Q25 | DuckDB 2.0.1, Parquet files | 2,808 | 2,056 | 609 | 200 |
| Q25 | Polars 2.2.0 | 2,910 | 2,695 | 1,880 | 342 |
| Q25 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,863 | 3,022 | 2,757 | 180 |
| Q25 | DuckDB 2.0.1 | 5,100 | 3,580 | 1,373 | 200 |
| Q25 | ClickHouse 26.12.7.8 | 5,603 | 3,546 | 617 | 540 |
| Q26 | iceblood 0.1.2 | 882 |  | 94 | 154 |
| Q26 | iceblood 0.1.2, no data cache | 1,216 |  | 738 | 154 |
| Q26 | DataFusion 56.0.0, Parquet files | 1,497 | 752 | 727 | 160 |
| Q26 | DuckDB 2.0.1, Parquet files | 1,770 | 1,115 | 395 | 154 |
| Q26 | Polars 2.2.0 | 1,786 | 1,569 | 764 | 160 |
| Q26 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,343 | 1,596 | 1,708 | 137 |
| Q26 | DuckDB 2.0.1 | 3,747 | 2,406 | 957 | 154 |
| Q26 | ClickHouse 26.12.7.8 | 3,793 | 2,161 | 404 | 288 |
| Q27 | iceblood 0.1.2 | 759 |  | 72 | 276 |
| Q27 | iceblood 0.1.2, no data cache | 1,095 |  | 657 | 272 |
| Q27 | DataFusion 56.0.0, Parquet files | 1,920 | 1,198 | 1,175 | 988 |
| Q27 | DuckDB 2.0.1, Parquet files | 1,852 | 1,214 | 442 | 272 |
| Q27 | Polars 2.2.0 | 1,984 | 1,768 | 999 | 331 |
| Q27 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,762 | 2,059 | 1,899 | 818 |
| Q27 | DuckDB 2.0.1 | 3,673 | 2,383 | 1,025 | 273 |
| Q27 | ClickHouse 26.12.7.8 | 4,623 | 3,055 | 1,311 | 1,316 |
| Q28 | iceblood 0.1.2 | 510 |  | 86 | 166 |
| Q28 | iceblood 0.1.2, no data cache | 575 |  | 410 | 165 |
| Q28 | DataFusion 56.0.0, Parquet files | 1,143 | 911 | 729 | 983 |
| Q28 | DuckDB 2.0.1, Parquet files | 1,170 | 1,022 | 657 | 166 |
| Q28 | Polars 2.2.0 | 3,040 | 2,826 | 1,922 | 993 |
| Q28 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,084 | 870 | 817 | 983 |
| Q28 | DuckDB 2.0.1 | 1,630 | 1,343 | 791 | 166 |
| Q28 | ClickHouse 26.12.7.8 | 1,795 | 1,454 | 680 | 249 |
| Q29 | iceblood 0.1.2 | 1,386 |  | 98 | 225 |
| Q29 | iceblood 0.1.2, no data cache | 2,461 |  | 2,011 | 427 |
| Q29 | DataFusion 56.0.0, Parquet files | 2,153 | 1,246 | 1,261 | 246 |
| Q29 | DuckDB 2.0.1, Parquet files | 2,664 | 1,832 | 632 | 223 |
| Q29 | Polars 2.2.0 | 3,068 | 2,852 | 1,931 | 246 |
| Q29 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,062 | 3,222 | 2,914 | 193 |
| Q29 | DuckDB 2.0.1 | 5,179 | 3,534 | 1,399 | 219 |
| Q29 | ClickHouse 26.12.7.8 | 5,081 | 3,110 | 621 | 449 |
| Q30 | iceblood 0.1.2 | 530 |  | 88 | 26 |
| Q30 | iceblood 0.1.2, no data cache | 732 |  | 510 | 25 |
| Q30 | DataFusion 56.0.0, Parquet files | 1,385 | 806 | 640 | 32 |
| Q30 | DuckDB 2.0.1, Parquet files | 1,326 | 755 | 474 | 23 |
| Q30 | Polars 2.2.0 | 1,652 | 1,434 | 836 | 24 |
| Q30 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,628 | 1,052 | 1,044 | 32 |
| Q30 | DuckDB 2.0.1 | 2,935 | 1,904 | 959 | 23 |
| Q30 | ClickHouse 26.12.7.8 | 3,390 | 2,086 | 660 | 38 |
| Q31 | iceblood 0.1.2 | 714 |  | 87 | 138 |
| Q31 | iceblood 0.1.2, no data cache | 869 |  | 583 | 135 |
| Q31 | DataFusion 56.0.0, Parquet files | 3,410 | 2,757 | 2,605 | 401 |
| Q31 | DuckDB 2.0.1, Parquet files | 1,533 | 1,015 | 586 | 136 |
| Q31 | Polars 2.2.0 | 2,371 | 2,155 | 1,439 | 137 |
| Q31 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,990 | 6,317 | 6,528 | 400 |
| Q31 | DuckDB 2.0.1 | 3,453 | 2,429 | 1,020 | 136 |
| Q31 | ClickHouse 26.12.7.8 | 4,647 | 3,245 | 1,337 | 380 |
| Q32 | iceblood 0.1.2 | 655 |  | 82 | 79 |
| Q32 | iceblood 0.1.2, no data cache | 772 |  | 456 | 78 |
| Q32 | DataFusion 56.0.0, Parquet files | 1,341 | 836 | 863 | 156 |
| Q32 | DuckDB 2.0.1, Parquet files | 1,408 | 991 | 335 | 82 |
| Q32 | Polars 2.2.0 | 2,342 | 2,127 | 1,668 | 158 |
| Q32 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,468 | 1,007 | 1,030 | 26 |
| Q32 | DuckDB 2.0.1 | 2,630 | 1,844 | 746 | 82 |
| Q32 | ClickHouse 26.12.7.8 | 2,745 | 1,793 | 363 | 148 |
| Q33 | iceblood 0.1.2 | 941 |  | 90 | 302 |
| Q33 | iceblood 0.1.2, no data cache | 1,178 |  | 801 | 258 |
| Q33 | DataFusion 56.0.0, Parquet files | 1,548 | 652 | 660 | 283 |
| Q33 | DuckDB 2.0.1, Parquet files | 2,553 | 1,650 | 973 | 259 |
| Q33 | Polars 2.2.0 | 2,707 | 2,481 | 1,606 | 281 |
| Q33 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,808 | 1,755 | 1,524 | 232 |
| Q33 | DuckDB 2.0.1 | 4,836 | 3,323 | 1,813 | 259 |
| Q33 | ClickHouse 26.12.7.8 | 4,743 | 2,821 | 1,060 | 627 |
| Q34 | iceblood 0.1.2 | 539 |  | 71 | 52 |
| Q34 | iceblood 0.1.2, no data cache | 674 |  | 424 | 50 |
| Q34 | DataFusion 56.0.0, Parquet files | 1,328 | 542 | 533 | 90 |
| Q34 | DuckDB 2.0.1, Parquet files | 1,650 | 963 | 367 | 53 |
| Q34 | Polars 2.2.0 | 1,673 | 1,455 | 746 | 90 |
| Q34 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,758 | 1,975 | 2,019 | 51 |
| Q34 | DuckDB 2.0.1 | 3,549 | 2,283 | 1,039 | 53 |
| Q34 | ClickHouse 26.12.7.8 | 3,391 | 1,808 | 374 | 241 |
| Q35 | iceblood 0.1.2 | 826 |  | 86 | 55 |
| Q35 | iceblood 0.1.2, no data cache | 1,180 |  | 842 | 52 |
| Q35 | DataFusion 56.0.0, Parquet files | 2,021 | 984 | 871 | 54 |
| Q35 | DuckDB 2.0.1, Parquet files | 2,132 | 1,204 | 691 | 52 |
| Q35 | Polars 2.2.0 | 2,117 | 1,895 | 1,215 | 55 |
| Q35 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,355 | 2,199 | 2,195 | 51 |
| Q35 | DuckDB 2.0.1 | 4,952 | 3,162 | 1,569 | 52 |
| Q35 | ClickHouse 26.12.7.8 | 5,657 | 3,491 | 697 | 312 |
| Q36 | iceblood 0.1.2 | 869 |  | 81 | 252 |
| Q36 | iceblood 0.1.2, no data cache | 1,010 |  | 549 | 250 |
| Q36 | DataFusion 56.0.0, Parquet files | 1,662 | 1,009 | 860 | 783 |
| Q36 | DuckDB 2.0.1, Parquet files | 1,722 | 1,202 | 389 | 252 |
| Q36 | Polars 2.2.0 | 1,862 | 1,645 | 740 | 263 |
| Q36 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,319 | 1,718 | 1,684 | 747 |
| Q36 | DuckDB 2.0.1 | 3,115 | 2,113 | 848 | 252 |
| Q37 | iceblood 0.1.2 | 837 |  | 74 | 81 |
| Q37 | iceblood 0.1.2, no data cache | 1,015 |  | 592 | 80 |
| Q37 | DataFusion 56.0.0, Parquet files | 1,850 | 1,162 | 1,027 | 81 |
| Q37 | DuckDB 2.0.1, Parquet files | 1,613 | 1,061 | 265 | 82 |
| Q37 | Polars 2.2.0 | 1,840 | 1,618 | 935 | 81 |
| Q37 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,268 | 1,531 | 1,537 | 56 |
| Q37 | DuckDB 2.0.1 | 3,306 | 2,136 | 794 | 82 |
| Q37 | ClickHouse 26.12.7.8 | 3,073 | 1,771 | 294 | 116 |
| Q38 | iceblood 0.1.2 | 555 |  | 73 | 48 |
| Q38 | iceblood 0.1.2, no data cache | 839 |  | 405 | 46 |
| Q38 | DataFusion 56.0.0, Parquet files | 1,813 | 1,025 | 1,163 | 53 |
| Q38 | DuckDB 2.0.1, Parquet files | 1,971 | 1,308 | 694 | 48 |
| Q38 | Polars 2.2.0 | 1,817 | 1,602 | 899 | 48 |
| Q38 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,614 | 1,845 | 1,744 | 52 |
| Q38 | DuckDB 2.0.1 | 3,481 | 2,270 | 1,337 | 48 |
| Q38 | ClickHouse 26.12.7.8 | 4,107 | 2,453 | 763 | 262 |
| Q39 | iceblood 0.1.2 | 599 |  | 73 | 48 |
| Q39 | iceblood 0.1.2, no data cache | 625 |  | 440 | 47 |
| Q39 | DataFusion 56.0.0, Parquet files | 2,728 | 2,084 | 1,818 | 87 |
| Q39 | DuckDB 2.0.1, Parquet files | 1,311 | 791 | 337 | 47 |
| Q39 | Polars 2.2.0 | 1,677 | 1,461 | 905 | 47 |
| Q39 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,169 | 4,554 | 4,482 | 54 |
| Q39 | DuckDB 2.0.1 | 2,758 | 1,759 | 853 | 47 |
| Q39 | ClickHouse 26.12.7.8 | 2,973 | 1,709 | 597 | 54 |
| Q40 | iceblood 0.1.2 | 729 |  | 88 | 85 |
| Q40 | iceblood 0.1.2, no data cache | 855 |  | 559 | 86 |
| Q40 | DataFusion 56.0.0, Parquet files | 1,401 | 647 | 595 | 103 |
| Q40 | DuckDB 2.0.1, Parquet files | 1,737 | 1,073 | 346 | 87 |
| Q40 | Polars 2.2.0 | 1,879 | 1,664 | 675 | 103 |
| Q40 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,475 | 745 | 695 | 22 |
| Q40 | DuckDB 2.0.1 | 3,650 | 2,346 | 1,008 | 87 |
| Q40 | ClickHouse 26.12.7.8 | 3,884 | 2,230 | 376 | 86 |
| Q41 | iceblood 0.1.2 | 334 |  | 64 | 1 |
| Q41 | iceblood 0.1.2, no data cache | 421 |  | 163 | 1 |
| Q41 | DataFusion 56.0.0, Parquet files | 454 | 253 | 300 | 2 |
| Q41 | DuckDB 2.0.1, Parquet files | 527 | 360 | 133 | 1 |
| Q41 | Polars 2.2.0 | 1,483 | 1,268 | 933 | 2 |
| Q41 | DataFusion 56.0.0, Parquet files, filter pushdown | 669 | 466 | 452 | 2 |
| Q41 | DuckDB 2.0.1 | 1,019 | 693 | 283 | 1 |
| Q41 | ClickHouse 26.12.7.8 | 810 | 435 | 151 | 3 |
| Q42 | iceblood 0.1.2 | 879 |  | 80 | 167 |
| Q42 | iceblood 0.1.2, no data cache | 896 |  | 550 | 164 |
| Q42 | DataFusion 56.0.0, Parquet files | 1,221 | 705 | 729 | 172 |
| Q42 | DuckDB 2.0.1, Parquet files | 1,392 | 918 | 224 | 162 |
| Q42 | Polars 2.2.0 | 1,761 | 1,541 | 709 | 172 |
| Q42 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,898 | 1,431 | 1,358 | 161 |
| Q42 | DuckDB 2.0.1 | 2,573 | 1,821 | 587 | 162 |
| Q42 | ClickHouse 26.12.7.8 | 2,543 | 1,474 | 249 | 251 |
| Q43 | iceblood 0.1.2 | 605 |  | 75 | 70 |
| Q43 | iceblood 0.1.2, no data cache | 619 |  | 424 | 69 |
| Q43 | DataFusion 56.0.0, Parquet files | 1,066 | 596 | 534 | 70 |
| Q43 | DuckDB 2.0.1, Parquet files | 1,255 | 754 | 233 | 71 |
| Q43 | Polars 2.2.0 | 1,606 | 1,370 | 495 | 70 |
| Q43 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,825 | 1,319 | 1,246 | 70 |
| Q43 | DuckDB 2.0.1 | 2,374 | 1,587 | 634 | 71 |
| Q43 | ClickHouse 26.12.7.8 | 2,465 | 1,484 | 251 | 203 |
| Q44 | iceblood 0.1.2 | 868 |  | 73 | 178 |
| Q44 | iceblood 0.1.2, no data cache | 1,030 |  | 726 | 265 |
| Q44 | DataFusion 56.0.0, Parquet files | 1,627 | 1,291 | 1,358 | 426 |
| Q44 | DuckDB 2.0.1, Parquet files | 1,419 | 1,150 | 507 | 177 |
| Q44 | Polars 2.2.0 | 2,084 | 1,870 | 1,172 | 269 |
| Q44 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,159 | 1,813 | 1,797 | 424 |
| Q44 | DuckDB 2.0.1 | 2,139 | 1,621 | 774 | 177 |
| Q44 | ClickHouse 26.12.7.8 | 2,791 | 2,167 | 491 | 310 |
| Q45 | iceblood 0.1.2 | 532 |  | 86 | 44 |
| Q45 | iceblood 0.1.2, no data cache | 1,006 |  | 611 | 44 |
| Q45 | DataFusion 56.0.0, Parquet files | 1,394 | 691 | 679 | 43 |
| Q45 | DuckDB 2.0.1, Parquet files | 1,593 | 913 | 448 | 42 |
| Q45 | Polars 2.2.0 | 1,480 | 1,264 | 474 | 43 |
| Q45 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,001 | 1,255 | 1,256 | 43 |
| Q45 | DuckDB 2.0.1 | 3,605 | 2,358 | 1,129 | 42 |
| Q45 | ClickHouse 26.12.7.8 | 3,745 | 2,084 | 429 | 80 |
| Q46 | iceblood 0.1.2 | 809 |  | 76 | 188 |
| Q46 | iceblood 0.1.2, no data cache | 1,072 |  | 623 | 185 |
| Q46 | DataFusion 56.0.0, Parquet files | 1,707 | 832 | 822 | 208 |
| Q46 | DuckDB 2.0.1, Parquet files | 2,193 | 1,423 | 578 | 186 |
| Q46 | Polars 2.2.0 | 1,891 | 1,663 | 822 | 208 |
| Q46 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,220 | 2,339 | 2,276 | 185 |
| Q46 | DuckDB 2.0.1 | 4,722 | 3,183 | 1,345 | 186 |
| Q46 | ClickHouse 26.12.7.8 | 4,304 | 2,468 | 539 | 428 |
| Q47 | iceblood 0.1.2 | 824 |  | 86 | 140 |
| Q47 | iceblood 0.1.2, no data cache | 814 |  | 496 | 138 |
| Q47 | DataFusion 56.0.0, Parquet files | 2,832 | 2,166 | 2,429 | 448 |
| Q47 | DuckDB 2.0.1, Parquet files | 1,601 | 1,049 | 433 | 140 |
| Q47 | Polars 2.2.0 | 1,922 | 1,704 | 1,066 | 151 |
| Q47 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,148 | 4,463 | 4,510 | 412 |
| Q47 | DuckDB 2.0.1 | 3,095 | 2,083 | 959 | 140 |
| Q48 | iceblood 0.1.2 | 758 |  | 71 | 218 |
| Q48 | iceblood 0.1.2, no data cache | 1,042 |  | 685 | 217 |
| Q48 | DataFusion 56.0.0, Parquet files | 1,883 | 1,130 | 948 | 231 |
| Q48 | DuckDB 2.0.1, Parquet files | 1,754 | 1,057 | 445 | 217 |
| Q48 | Polars 2.2.0 | 2,085 | 1,858 | 737 | 231 |
| Q48 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,365 | 2,546 | 2,591 | 216 |
| Q48 | DuckDB 2.0.1 | 3,810 | 2,465 | 1,090 | 217 |
| Q48 | ClickHouse 26.12.7.8 | 4,113 | 2,449 | 526 | 525 |
| Q49 | iceblood 0.1.2 | 1,093 |  | 78 | 479 |
| Q49 | iceblood 0.1.2, no data cache | 1,090 |  | 685 | 451 |
| Q49 | DataFusion 56.0.0, Parquet files | 2,387 | 1,007 | 1,197 | 558 |
| Q49 | DuckDB 2.0.1, Parquet files | 2,745 | 1,499 | 677 | 530 |
| Q49 | Polars 2.2.0 | 2,656 | 2,437 | 1,185 | 557 |
| Q49 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,289 | 1,988 | 1,995 | 373 |
| Q49 | DuckDB 2.0.1 | 5,535 | 3,147 | 1,577 | 531 |
| Q50 | iceblood 0.1.2 | 634 |  | 74 | 131 |
| Q50 | iceblood 0.1.2, no data cache | 1,022 |  | 670 | 130 |
| Q50 | DataFusion 56.0.0, Parquet files | 1,687 | 1,023 | 1,230 | 153 |
| Q50 | DuckDB 2.0.1, Parquet files | 1,605 | 1,083 | 405 | 132 |
| Q50 | Polars 2.2.0 | 1,815 | 1,601 | 891 | 153 |
| Q50 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,463 | 1,847 | 1,614 | 130 |
| Q50 | DuckDB 2.0.1 | 3,401 | 2,412 | 924 | 132 |
| Q50 | ClickHouse 26.12.7.8 | 3,049 | 1,783 | 393 | 270 |
| Q51 | iceblood 0.1.2 | 663 |  | 80 | 168 |
| Q51 | iceblood 0.1.2, no data cache | 882 |  | 466 | 167 |
| Q51 | DataFusion 56.0.0, Parquet files | 1,894 | 1,247 | 1,306 | 179 |
| Q51 | DuckDB 2.0.1, Parquet files | 1,857 | 1,342 | 711 | 169 |
| Q51 | Polars 2.2.0 | 2,115 | 1,897 | 1,144 | 179 |
| Q51 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,333 | 1,720 | 1,643 | 168 |
| Q51 | DuckDB 2.0.1 | 3,178 | 2,114 | 1,067 | 169 |
| Q51 | ClickHouse 26.12.7.8 | 3,529 | 2,122 | 602 | 290 |
| Q52 | iceblood 0.1.2 | 729 |  | 78 | 162 |
| Q52 | iceblood 0.1.2, no data cache | 938 |  | 625 | 160 |
| Q52 | DataFusion 56.0.0, Parquet files | 1,205 | 640 | 764 | 173 |
| Q52 | DuckDB 2.0.1, Parquet files | 1,274 | 855 | 228 | 162 |
| Q52 | Polars 2.2.0 | 1,651 | 1,429 | 661 | 172 |
| Q52 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,956 | 1,417 | 1,406 | 161 |
| Q52 | DuckDB 2.0.1 | 2,507 | 1,765 | 616 | 162 |
| Q52 | ClickHouse 26.12.7.8 | 2,485 | 1,543 | 235 | 251 |
| Q53 | iceblood 0.1.2 | 760 |  | 74 | 140 |
| Q53 | iceblood 0.1.2, no data cache | 898 |  | 503 | 139 |
| Q53 | DataFusion 56.0.0, Parquet files | 1,163 | 560 | 500 | 151 |
| Q53 | DuckDB 2.0.1, Parquet files | 1,543 | 974 | 296 | 141 |
| Q53 | Polars 2.2.0 | 1,688 | 1,474 | 757 | 151 |
| Q53 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,901 | 1,310 | 1,360 | 140 |
| Q53 | DuckDB 2.0.1 | 3,107 | 2,068 | 810 | 141 |
| Q53 | ClickHouse 26.12.7.8 | 3,081 | 1,830 | 316 | 294 |
| Q54 | iceblood 0.1.2 | 967 |  | 77 | 139 |
| Q54 | iceblood 0.1.2, no data cache | 1,213 |  | 935 | 113 |
| Q54 | DataFusion 56.0.0, Parquet files | 2,725 | 1,480 | 1,265 | 183 |
| Q54 | DuckDB 2.0.1, Parquet files | 2,804 | 1,718 | 736 | 182 |
| Q54 | Polars 2.2.0 | 2,152 | 1,938 | 1,382 | 183 |
| Q54 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,445 | 2,269 | 2,206 | 145 |
| Q54 | DuckDB 2.0.1 | 5,817 | 3,799 | 1,779 | 183 |
| Q54 | ClickHouse 26.12.7.8 | 5,861 | 3,350 | 826 | 433 |
| Q55 | iceblood 0.1.2 | 850 |  | 72 | 167 |
| Q55 | iceblood 0.1.2, no data cache | 948 |  | 542 | 160 |
| Q55 | DataFusion 56.0.0, Parquet files | 1,337 | 827 | 628 | 172 |
| Q55 | DuckDB 2.0.1, Parquet files | 1,309 | 858 | 234 | 162 |
| Q55 | Polars 2.2.0 | 1,657 | 1,438 | 743 | 172 |
| Q55 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,922 | 1,418 | 1,319 | 161 |
| Q55 | DuckDB 2.0.1 | 2,702 | 1,775 | 601 | 162 |
| Q55 | ClickHouse 26.12.7.8 | 2,489 | 1,505 | 250 | 251 |
| Q56 | iceblood 0.1.2 | 1,029 |  | 103 | 313 |
| Q56 | iceblood 0.1.2, no data cache | 1,422 |  | 789 | 308 |
| Q56 | DataFusion 56.0.0, Parquet files | 1,785 | 919 | 717 | 335 |
| Q56 | DuckDB 2.0.1, Parquet files | 2,494 | 1,654 | 1,032 | 312 |
| Q56 | Polars 2.2.0 | 2,626 | 2,411 | 1,835 | 333 |
| Q56 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,585 | 1,694 | 1,547 | 242 |
| Q56 | DuckDB 2.0.1 | 4,962 | 3,336 | 1,755 | 312 |
| Q56 | ClickHouse 26.12.7.8 | 4,775 | 2,951 | 1,056 | 621 |
| Q57 | iceblood 0.1.2 | 668 |  | 78 | 67 |
| Q57 | iceblood 0.1.2, no data cache | 743 |  | 475 | 66 |
| Q57 | DataFusion 56.0.0, Parquet files | 1,946 | 1,328 | 1,369 | 198 |
| Q57 | DuckDB 2.0.1, Parquet files | 1,437 | 916 | 334 | 67 |
| Q57 | Polars 2.2.0 | 1,791 | 1,573 | 904 | 67 |
| Q57 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,445 | 2,845 | 2,810 | 124 |
| Q57 | DuckDB 2.0.1 | 2,887 | 1,864 | 844 | 68 |
| Q58 | iceblood 0.1.2 | 872 |  | 80 | 281 |
| Q58 | iceblood 0.1.2, no data cache | 1,102 |  | 672 | 279 |
| Q58 | DataFusion 56.0.0, Parquet files | 2,059 | 1,338 | 1,207 | 293 |
| Q58 | DuckDB 2.0.1, Parquet files | 2,597 | 1,943 | 990 | 281 |
| Q58 | Polars 2.2.0 | 2,483 | 2,265 | 1,650 | 292 |
| Q58 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,709 | 1,873 | 1,962 | 210 |
| Q58 | DuckDB 2.0.1 | 4,361 | 3,073 | 1,650 | 281 |
| Q58 | ClickHouse 26.12.7.8 | 4,943 | 3,429 | 1,170 | 428 |
| Q59 | iceblood 0.1.2 | 599 |  | 72 | 70 |
| Q59 | iceblood 0.1.2, no data cache | 819 |  | 471 | 69 |
| Q59 | DataFusion 56.0.0, Parquet files | 1,885 | 1,407 | 1,377 | 138 |
| Q59 | DuckDB 2.0.1, Parquet files | 1,307 | 839 | 531 | 71 |
| Q59 | Polars 2.2.0 | 1,986 | 1,763 | 1,117 | 71 |
| Q59 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,861 | 2,386 | 2,310 | 138 |
| Q59 | DuckDB 2.0.1 | 2,528 | 1,763 | 845 | 71 |
| Q59 | ClickHouse 26.12.7.8 | 2,819 | 1,808 | 653 | 204 |
| Q60 | iceblood 0.1.2 | 957 |  | 78 | 305 |
| Q60 | iceblood 0.1.2, no data cache | 1,235 |  | 812 | 296 |
| Q60 | DataFusion 56.0.0, Parquet files | 1,912 | 875 | 754 | 321 |
| Q60 | DuckDB 2.0.1, Parquet files | 2,556 | 1,755 | 1,024 | 297 |
| Q60 | Polars 2.2.0 | 2,569 | 2,348 | 1,724 | 319 |
| Q60 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,653 | 1,744 | 1,580 | 233 |
| Q60 | DuckDB 2.0.1 | 4,865 | 3,302 | 1,777 | 297 |
| Q60 | ClickHouse 26.12.7.8 | 5,102 | 3,156 | 1,124 | 627 |
| Q61 | iceblood 0.1.2 | 901 |  | 78 | 221 |
| Q61 | iceblood 0.1.2, no data cache | 1,640 |  | 1,288 | 399 |
| Q61 | DataFusion 56.0.0, Parquet files | 2,022 | 1,031 | 972 | 433 |
| Q61 | DuckDB 2.0.1, Parquet files | 3,021 | 1,996 | 969 | 219 |
| Q61 | Polars 2.2.0 | 1,887 | 1,669 | 619 | 235 |
| Q61 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,336 | 2,301 | 2,254 | 399 |
| Q61 | DuckDB 2.0.1 | 5,493 | 3,695 | 1,886 | 219 |
| Q61 | ClickHouse 26.12.7.8 | 5,788 | 3,502 | 1,029 | 354 |
| Q62 | iceblood 0.1.2 | 728 |  | 79 | 26 |
| Q62 | iceblood 0.1.2, no data cache | 544 |  | 284 | 25 |
| Q62 | DataFusion 56.0.0, Parquet files | 1,291 | 564 | 516 | 28 |
| Q62 | DuckDB 2.0.1, Parquet files | 1,270 | 619 | 360 | 26 |
| Q62 | Polars 2.2.0 | 1,370 | 1,153 | 453 | 28 |
| Q62 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,637 | 871 | 796 | 25 |
| Q62 | DuckDB 2.0.1 | 3,305 | 1,948 | 1,013 | 26 |
| Q62 | ClickHouse 26.12.7.8 | 3,334 | 1,670 | 375 | 50 |
| Q63 | iceblood 0.1.2 | 831 |  | 90 | 140 |
| Q63 | iceblood 0.1.2, no data cache | 916 |  | 511 | 139 |
| Q63 | DataFusion 56.0.0, Parquet files | 1,219 | 628 | 524 | 151 |
| Q63 | DuckDB 2.0.1, Parquet files | 1,535 | 942 | 299 | 140 |
| Q63 | Polars 2.2.0 | 1,762 | 1,548 | 690 | 152 |
| Q63 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,831 | 1,189 | 1,220 | 140 |
| Q63 | DuckDB 2.0.1 | 3,210 | 2,164 | 832 | 141 |
| Q63 | ClickHouse 26.12.7.8 | 3,177 | 1,905 | 320 | 294 |
| Q64 | iceblood 0.1.2 | 1,237 |  | 131 | 446 |
| Q64 | iceblood 0.1.2, no data cache | 2,310 |  | 1,772 | 448 |
| Q64 | DataFusion 56.0.0, Parquet files | 6,016 | 4,180 | 4,749 | 1,003 |
| Q64 | DuckDB 2.0.1, Parquet files | 4,690 | 2,900 | 1,483 | 445 |
| Q64 | Polars 2.2.0 | 3,063 | 2,849 | 2,249 | 506 |
| Q64 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,365 | 9,365 | 9,077 | 895 |
| Q64 | DuckDB 2.0.1 | 9,399 | 6,073 | 3,204 | 445 |
| Q64 | ClickHouse 26.12.7.8 | 11,952 | 7,822 | 2,965 | 647 |
| Q65 | iceblood 0.1.2 | 688 |  | 84 | 143 |
| Q65 | iceblood 0.1.2, no data cache | 977 |  | 594 | 141 |
| Q65 | DataFusion 56.0.0, Parquet files | 1,797 | 1,194 | 1,064 | 303 |
| Q65 | DuckDB 2.0.1, Parquet files | 1,549 | 1,019 | 568 | 144 |
| Q65 | Polars 2.2.0 | 1,652 | 1,434 | 653 | 155 |
| Q65 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,793 | 2,163 | 2,247 | 279 |
| Q65 | DuckDB 2.0.1 | 3,310 | 2,304 | 1,114 | 144 |
| Q65 | ClickHouse 26.12.7.8 | 3,289 | 1,981 | 579 | 294 |
| Q66 | iceblood 0.1.2 | 793 |  | 81 | 171 |
| Q66 | iceblood 0.1.2, no data cache | 908 |  | 528 | 161 |
| Q66 | DataFusion 56.0.0, Parquet files | 1,710 | 737 | 672 | 178 |
| Q66 | DuckDB 2.0.1, Parquet files | 2,010 | 1,216 | 683 | 172 |
| Q66 | Polars 2.2.0 | 2,124 | 1,907 | 1,049 | 177 |
| Q66 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,324 | 1,448 | 1,368 | 153 |
| Q66 | DuckDB 2.0.1 | 4,597 | 2,922 | 1,441 | 172 |
| Q67 | iceblood 0.1.2 | 821 |  | 112 | 166 |
| Q67 | iceblood 0.1.2, no data cache | 910 |  | 528 | 167 |
| Q67 | DataFusion 56.0.0, Parquet files | 2,698 | 2,048 | 2,154 | 184 |
| Q67 | DuckDB 2.0.1, Parquet files | 2,086 | 1,540 | 987 | 167 |
| Q67 | Polars 2.2.0 | 2,145 | 1,930 | 1,257 | 184 |
| Q67 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,865 | 3,194 | 3,036 | 166 |
| Q67 | DuckDB 2.0.1 | 3,721 | 2,716 | 1,504 | 167 |
| Q67 | ClickHouse 26.12.7.8 | 7,091 | 5,808 | 4,267 | 430 |
| Q68 | iceblood 0.1.2 | 796 |  | 84 | 298 |
| Q68 | iceblood 0.1.2, no data cache | 1,269 |  | 837 | 297 |
| Q68 | DataFusion 56.0.0, Parquet files | 1,850 | 922 | 893 | 319 |
| Q68 | DuckDB 2.0.1, Parquet files | 2,190 | 1,380 | 554 | 296 |
| Q68 | Polars 2.2.0 | 2,080 | 1,862 | 901 | 318 |
| Q68 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,381 | 2,446 | 2,410 | 296 |
| Q68 | DuckDB 2.0.1 | 4,482 | 2,974 | 1,311 | 297 |
| Q68 | ClickHouse 26.12.7.8 | 4,757 | 2,665 | 550 | 595 |
| Q69 | iceblood 0.1.2 | 674 |  | 81 | 55 |
| Q69 | iceblood 0.1.2, no data cache | 1,309 |  | 770 | 52 |
| Q69 | DataFusion 56.0.0, Parquet files | 1,998 | 911 | 844 | 54 |
| Q69 | DuckDB 2.0.1, Parquet files | 2,368 | 1,432 | 668 | 52 |
| Q69 | Polars 2.2.0 | 2,183 | 1,962 | 961 | 54 |
| Q69 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,010 | 1,732 | 1,797 | 44 |
| Q69 | DuckDB 2.0.1 | 5,349 | 3,565 | 1,565 | 52 |
| Q69 | ClickHouse 26.12.7.8 | 5,478 | 3,280 | 670 | 312 |
| Q70 | iceblood 0.1.2 | 668 |  | 77 | 100 |
| Q70 | iceblood 0.1.2, no data cache | 1,084 |  | 738 | 195 |
| Q70 | DataFusion 56.0.0, Parquet files | 1,689 | 1,154 | 1,116 | 197 |
| Q70 | DuckDB 2.0.1, Parquet files | 1,496 | 1,049 | 487 | 100 |
| Q70 | Polars 2.2.0 | 2,000 | 1,776 | 873 | 199 |
| Q70 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,485 | 2,017 | 2,113 | 196 |
| Q70 | DuckDB 2.0.1 | 2,622 | 1,847 | 886 | 101 |
| Q70 | ClickHouse 26.12.7.8 | 2,622 | 1,682 | 482 | 202 |
| Q71 | iceblood 0.1.2 | 844 |  | 84 | 302 |
| Q71 | iceblood 0.1.2, no data cache | 1,064 |  | 584 | 293 |
| Q71 | DataFusion 56.0.0, Parquet files | 1,603 | 678 | 618 | 309 |
| Q71 | DuckDB 2.0.1, Parquet files | 2,384 | 1,592 | 555 | 302 |
| Q71 | Polars 2.2.0 | 2,696 | 2,476 | 1,579 | 308 |
| Q71 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,517 | 1,612 | 1,586 | 234 |
| Q71 | DuckDB 2.0.1 | 4,226 | 2,691 | 1,323 | 302 |
| Q71 | ClickHouse 26.12.7.8 | 4,173 | 2,269 | 725 | 458 |
| Q72 | iceblood 0.1.2 | 1,133 |  | 133 | 210 |
| Q72 | iceblood 0.1.2, no data cache | 1,765 |  | 1,225 | 204 |
| Q72 | DataFusion 56.0.0, Parquet files | 162,169 | 160,889 | 165,179 | 385 |
| Q72 | DuckDB 2.0.1, Parquet files | 3,162 | 1,880 | 881 | 211 |
| Q72 | Polars 2.2.0 | 2,469 | 2,248 | 1,276 | 230 |
| Q72 | DataFusion 56.0.0, Parquet files, filter pushdown | 6,097 | 4,816 | 4,476 | 382 |
| Q72 | DuckDB 2.0.1 | 6,982 | 4,694 | 2,067 | 211 |
| Q72 | ClickHouse 26.12.7.8 | 11,245 | 8,456 | 4,072 | 292 |
| Q73 | iceblood 0.1.2 | 571 |  | 76 | 52 |
| Q73 | iceblood 0.1.2, no data cache | 763 |  | 429 | 50 |
| Q73 | DataFusion 56.0.0, Parquet files | 1,334 | 611 | 559 | 90 |
| Q73 | DuckDB 2.0.1, Parquet files | 1,559 | 911 | 354 | 53 |
| Q73 | Polars 2.2.0 | 2,041 | 1,819 | 771 | 90 |
| Q73 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,602 | 1,901 | 1,914 | 51 |
| Q73 | DuckDB 2.0.1 | 3,573 | 2,296 | 1,001 | 53 |
| Q73 | ClickHouse 26.12.7.8 | 3,505 | 1,894 | 375 | 241 |
| Q74 | iceblood 0.1.2 | 838 |  | 87 | 138 |
| Q74 | iceblood 0.1.2, no data cache | 877 |  | 623 | 136 |
| Q74 | DataFusion 56.0.0, Parquet files | 2,787 | 2,182 | 1,938 | 276 |
| Q74 | DuckDB 2.0.1, Parquet files | 1,643 | 1,103 | 584 | 138 |
| Q74 | Polars 2.2.0 | 2,194 | 1,978 | 1,347 | 141 |
| Q74 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,587 | 3,944 | 3,730 | 275 |
| Q74 | DuckDB 2.0.1 | 3,304 | 2,275 | 1,137 | 138 |
| Q74 | ClickHouse 26.12.7.8 | 4,750 | 3,525 | 1,734 | 362 |
| Q75 | iceblood 0.1.2 | 986 |  | 101 | 381 |
| Q75 | iceblood 0.1.2, no data cache | 1,223 |  | 743 | 372 |
| Q75 | DataFusion 56.0.0, Parquet files | 3,023 | 1,707 | 1,831 | 814 |
| Q75 | DuckDB 2.0.1, Parquet files | 3,486 | 2,434 | 1,054 | 380 |
| Q75 | Polars 2.2.0 | 3,264 | 3,047 | 2,425 | 411 |
| Q75 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,336 | 3,206 | 2,980 | 706 |
| Q75 | DuckDB 2.0.1 | 6,142 | 4,070 | 2,060 | 381 |
| Q76 | iceblood 0.1.2 | 982 |  | 79 | 300 |
| Q76 | iceblood 0.1.2, no data cache | 876 |  | 437 | 297 |
| Q76 | DataFusion 56.0.0, Parquet files | 1,603 | 663 | 585 | 313 |
| Q76 | DuckDB 2.0.1, Parquet files | 2,127 | 1,355 | 638 | 301 |
| Q76 | Polars 2.2.0 | 1,605 | 1,366 | 491 | 311 |
| Q76 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,136 | 1,267 | 1,105 | 301 |
| Q76 | DuckDB 2.0.1 | 4,101 | 2,654 | 1,277 | 301 |
| Q76 | ClickHouse 26.12.7.8 | 4,073 | 2,197 | 634 | 595 |
| Q77 | iceblood 0.1.2 | 869 |  | 126 | 365 |
| Q77 | iceblood 0.1.2, no data cache | 964 |  | 437 | 362 |
| Q77 | DataFusion 56.0.0, Parquet files | 2,373 | 938 | 952 | 366 |
| Q77 | DuckDB 2.0.1, Parquet files | 3,533 | 2,264 | 1,070 | 365 |
| Q77 | Polars 2.2.0 | 3,341 | 3,121 | 2,249 | 368 |
| Q77 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,029 | 1,723 | 1,660 | 277 |
| Q77 | DuckDB 2.0.1 | 6,415 | 4,112 | 2,277 | 366 |
| Q77 | ClickHouse 26.12.7.8 | 6,419 | 3,616 | 1,111 | 632 |
| Q78 | iceblood 0.1.2 | 1,246 |  | 127 | 435 |
| Q78 | iceblood 0.1.2, no data cache | 1,901 |  | 1,454 | 604 |
| Q78 | DataFusion 56.0.0, Parquet files | 3,215 | 1,951 | 1,730 | 463 |
| Q78 | DuckDB 2.0.1, Parquet files | 2,953 | 1,963 | 939 | 435 |
| Q78 | Polars 2.2.0 | 2,814 | 2,586 | 1,601 | 462 |
| Q78 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,567 | 2,492 | 2,563 | 423 |
| Q78 | DuckDB 2.0.1 | 5,082 | 3,363 | 1,745 | 435 |
| Q78 | ClickHouse 26.12.7.8 | 6,338 | 4,072 | 943 | 793 |
| Q79 | iceblood 0.1.2 | 792 |  | 72 | 183 |
| Q79 | iceblood 0.1.2, no data cache | 984 |  | 552 | 181 |
| Q79 | DataFusion 56.0.0, Parquet files | 1,559 | 744 | 637 | 205 |
| Q79 | DuckDB 2.0.1, Parquet files | 1,702 | 1,054 | 428 | 184 |
| Q79 | Polars 2.2.0 | 1,876 | 1,658 | 801 | 205 |
| Q79 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,651 | 1,887 | 1,967 | 188 |
| Q79 | DuckDB 2.0.1 | 3,729 | 2,516 | 1,069 | 184 |
| Q79 | ClickHouse 26.12.7.8 | 3,759 | 2,246 | 408 | 420 |
| Q80 | iceblood 0.1.2 | 1,177 |  | 131 | 584 |
| Q80 | iceblood 0.1.2, no data cache | 1,370 |  | 726 | 535 |
| Q80 | DataFusion 56.0.0, Parquet files | 2,796 | 1,158 | 1,217 | 623 |
| Q80 | DuckDB 2.0.1, Parquet files | 3,858 | 2,265 | 1,268 | 584 |
| Q80 | Polars 2.2.0 | 3,317 | 3,103 | 2,111 | 624 |
| Q80 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,864 | 2,122 | 2,016 | 445 |
| Q80 | DuckDB 2.0.1 | 8,309 | 5,254 | 2,849 | 584 |
| Q80 | ClickHouse 26.12.7.8 | 8,584 | 4,526 | 1,297 | 927 |
| Q81 | iceblood 0.1.2 | 419 |  | 83 | 24 |
| Q81 | iceblood 0.1.2, no data cache | 888 |  | 531 | 27 |
| Q81 | DataFusion 56.0.0, Parquet files | 1,398 | 723 | 685 | 40 |
| Q81 | DuckDB 2.0.1, Parquet files | 1,413 | 878 | 465 | 23 |
| Q81 | Polars 2.2.0 | 1,847 | 1,628 | 1,024 | 25 |
| Q81 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,227 | 1,626 | 1,524 | 33 |
| Q81 | DuckDB 2.0.1 | 3,015 | 1,978 | 907 | 23 |
| Q81 | ClickHouse 26.12.7.8 | 3,403 | 2,110 | 631 | 39 |
| Q82 | iceblood 0.1.2 | 991 |  | 79 | 120 |
| Q82 | iceblood 0.1.2, no data cache | 970 |  | 619 | 119 |
| Q82 | DataFusion 56.0.0, Parquet files | 1,999 | 1,278 | 1,325 | 120 |
| Q82 | DuckDB 2.0.1, Parquet files | 1,710 | 1,175 | 286 | 122 |
| Q82 | Polars 2.2.0 | 1,920 | 1,704 | 968 | 120 |
| Q82 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,733 | 2,095 | 2,056 | 102 |
| Q82 | DuckDB 2.0.1 | 3,226 | 2,189 | 799 | 122 |
| Q82 | ClickHouse 26.12.7.8 | 3,003 | 1,696 | 306 | 179 |
| Q83 | iceblood 0.1.2 | 515 |  | 79 | 26 |
| Q83 | iceblood 0.1.2, no data cache | 851 |  | 441 | 26 |
| Q83 | DataFusion 56.0.0, Parquet files | 1,607 | 836 | 754 | 28 |
| Q83 | DuckDB 2.0.1, Parquet files | 2,084 | 1,324 | 926 | 25 |
| Q83 | Polars 2.2.0 | 1,718 | 1,503 | 896 | 27 |
| Q83 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,255 | 1,543 | 1,650 | 28 |
| Q83 | DuckDB 2.0.1 | 4,004 | 2,767 | 1,640 | 25 |
| Q83 | ClickHouse 26.12.7.8 | 4,287 | 2,786 | 988 | 54 |
| Q84 | iceblood 0.1.2 | 429 |  | 79 | 22 |
| Q84 | iceblood 0.1.2, no data cache | 773 |  | 467 | 21 |
| Q84 | DataFusion 56.0.0, Parquet files | 1,523 | 656 | 605 | 19 |
| Q84 | DuckDB 2.0.1, Parquet files | 1,574 | 768 | 420 | 19 |
| Q84 | Polars 2.2.0 | 1,743 | 1,528 | 557 | 20 |
| Q84 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,830 | 1,019 | 1,033 | 20 |
| Q84 | DuckDB 2.0.1 | 4,236 | 2,704 | 1,198 | 19 |
| Q84 | ClickHouse 26.12.7.8 | 4,045 | 2,146 | 423 | 28 |
| Q85 | iceblood 0.1.2 | 825 |  | 77 | 91 |
| Q85 | iceblood 0.1.2, no data cache | 1,278 |  | 805 | 92 |
| Q85 | DataFusion 56.0.0, Parquet files | 2,286 | 1,169 | 1,256 | 92 |
| Q85 | DuckDB 2.0.1, Parquet files | 2,220 | 1,298 | 601 | 89 |
| Q85 | Polars 2.2.0 | 1,576 | 1,360 | 608 | 90 |
| Q85 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,057 | 2,069 | 2,050 | 91 |
| Q85 | DuckDB 2.0.1 | 5,107 | 3,157 | 1,492 | 89 |
| Q85 | ClickHouse 26.12.7.8 | 5,568 | 3,128 | 675 | 204 |
| Q86 | iceblood 0.1.2 | 560 |  | 75 | 42 |
| Q86 | iceblood 0.1.2, no data cache | 641 |  | 357 | 42 |
| Q86 | DataFusion 56.0.0, Parquet files | 906 | 401 | 368 | 42 |
| Q86 | DuckDB 2.0.1, Parquet files | 1,071 | 630 | 223 | 42 |
| Q86 | Polars 2.2.0 | 1,423 | 1,207 | 355 | 42 |
| Q86 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,133 | 662 | 497 | 42 |
| Q86 | DuckDB 2.0.1 | 2,268 | 1,496 | 596 | 42 |
| Q86 | ClickHouse 26.12.7.8 | 2,478 | 1,471 | 231 | 80 |
| Q87 | iceblood 0.1.2 | 662 |  | 89 | 48 |
| Q87 | iceblood 0.1.2, no data cache | 815 |  | 410 | 46 |
| Q87 | DataFusion 56.0.0, Parquet files | 1,816 | 994 | 1,083 | 53 |
| Q87 | DuckDB 2.0.1, Parquet files | 1,912 | 1,279 | 706 | 48 |
| Q87 | Polars 2.2.0 | 1,910 | 1,693 | 820 | 48 |
| Q87 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,646 | 1,758 | 1,901 | 52 |
| Q87 | DuckDB 2.0.1 | 3,676 | 2,348 | 1,451 | 48 |
| Q87 | ClickHouse 26.12.7.8 | 4,257 | 2,598 | 775 | 262 |
| Q88 | iceblood 0.1.2 | 483 |  | 84 | 27 |
| Q88 | iceblood 0.1.2, no data cache | 562 |  | 274 | 25 |
| Q88 | DataFusion 56.0.0, Parquet files | 1,408 | 823 | 599 | 318 |
| Q88 | DuckDB 2.0.1, Parquet files | 3,218 | 2,682 | 2,187 | 27 |
| Q88 | Polars 2.2.0 | 3,838 | 3,609 | 2,605 | 167 |
| Q88 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,115 | 1,550 | 1,432 | 194 |
| Q88 | DuckDB 2.0.1 | 5,070 | 3,961 | 2,938 | 27 |
| Q88 | ClickHouse 26.12.7.8 | 4,713 | 3,456 | 2,306 | 186 |
| Q89 | iceblood 0.1.2 | 827 |  | 77 | 140 |
| Q89 | iceblood 0.1.2, no data cache | 835 |  | 533 | 138 |
| Q89 | DataFusion 56.0.0, Parquet files | 1,310 | 693 | 600 | 151 |
| Q89 | DuckDB 2.0.1, Parquet files | 1,455 | 909 | 302 | 140 |
| Q89 | Polars 2.2.0 | 1,716 | 1,501 | 708 | 151 |
| Q89 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,091 | 1,488 | 1,251 | 140 |
| Q89 | DuckDB 2.0.1 | 3,290 | 2,086 | 798 | 141 |
| Q89 | ClickHouse 26.12.7.8 | 2,987 | 1,723 | 337 | 294 |
| Q90 | iceblood 0.1.2 | 422 |  | 80 | 13 |
| Q90 | iceblood 0.1.2, no data cache | 533 |  | 236 | 12 |
| Q90 | DataFusion 56.0.0, Parquet files | 993 | 395 | 328 | 31 |
| Q90 | DuckDB 2.0.1, Parquet files | 1,575 | 829 | 502 | 12 |
| Q90 | Polars 2.2.0 | 1,628 | 1,411 | 1,022 | 16 |
| Q90 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,342 | 748 | 719 | 24 |
| Q90 | DuckDB 2.0.1 | 3,049 | 2,005 | 1,004 | 13 |
| Q90 | ClickHouse 26.12.7.8 | 2,962 | 1,645 | 541 | 37 |
| Q91 | iceblood 0.1.2 | 481 |  | 75 | 23 |
| Q91 | iceblood 0.1.2, no data cache | 817 |  | 469 | 15 |
| Q91 | DataFusion 56.0.0, Parquet files | 1,915 | 912 | 905 | 14 |
| Q91 | DuckDB 2.0.1, Parquet files | 1,815 | 815 | 471 | 12 |
| Q91 | Polars 2.2.0 | 1,493 | 1,276 | 522 | 17 |
| Q91 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,325 | 1,359 | 1,443 | 14 |
| Q91 | DuckDB 2.0.1 | 4,560 | 2,815 | 1,341 | 13 |
| Q91 | ClickHouse 26.12.7.8 | 4,684 | 2,424 | 521 | 33 |
| Q92 | iceblood 0.1.2 | 674 |  | 73 | 43 |
| Q92 | iceblood 0.1.2, no data cache | 696 |  | 337 | 42 |
| Q92 | DataFusion 56.0.0, Parquet files | 1,215 | 685 | 708 | 83 |
| Q92 | DuckDB 2.0.1, Parquet files | 1,398 | 1,001 | 328 | 47 |
| Q92 | Polars 2.2.0 | 2,369 | 2,140 | 1,543 | 84 |
| Q92 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,655 | 1,168 | 1,111 | 83 |
| Q92 | DuckDB 2.0.1 | 2,799 | 1,949 | 722 | 47 |
| Q92 | ClickHouse 26.12.7.8 | 2,565 | 1,563 | 356 | 82 |
| Q93 | iceblood 0.1.2 | 727 |  | 73 | 193 |
| Q93 | iceblood 0.1.2, no data cache | 969 |  | 527 | 191 |
| Q93 | DataFusion 56.0.0, Parquet files | 1,302 | 831 | 826 | 192 |
| Q93 | DuckDB 2.0.1, Parquet files | 1,503 | 1,075 | 263 | 193 |
| Q93 | Polars 2.2.0 | 1,821 | 1,603 | 936 | 192 |
| Q93 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,498 | 968 | 808 | 192 |
| Q93 | DuckDB 2.0.1 | 2,773 | 2,028 | 662 | 193 |
| Q93 | ClickHouse 26.12.7.8 | 2,595 | 1,586 | 277 | 429 |
| Q94 | iceblood 0.1.2 | 651 |  | 76 | 72 |
| Q94 | iceblood 0.1.2, no data cache | 941 |  | 662 | 76 |
| Q94 | DataFusion 56.0.0, Parquet files | 1,466 | 745 | 691 | 96 |
| Q94 | DuckDB 2.0.1, Parquet files | 1,748 | 1,095 | 416 | 70 |
| Q94 | Polars 2.2.0 | 2,025 | 1,811 | 1,084 | 97 |
| Q94 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,814 | 1,051 | 1,088 | 80 |
| Q94 | DuckDB 2.0.1 | 3,644 | 2,403 | 1,023 | 70 |
| Q94 | ClickHouse 26.12.7.8 | 4,205 | 2,439 | 461 | 150 |
| Q95 | iceblood 0.1.2 | 689 |  | 76 | 72 |
| Q95 | iceblood 0.1.2, no data cache | 1,168 |  | 881 | 89 |
| Q95 | DataFusion 56.0.0, Parquet files | 1,546 | 729 | 836 | 115 |
| Q95 | DuckDB 2.0.1, Parquet files | 2,020 | 1,297 | 748 | 70 |
| Q95 | Polars 2.2.0 | 2,040 | 1,821 | 1,054 | 96 |
| Q95 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,061 | 1,259 | 1,225 | 88 |
| Q95 | DuckDB 2.0.1 | 3,825 | 2,548 | 1,349 | 70 |
| Q95 | ClickHouse 26.12.7.8 | 4,740 | 3,138 | 1,063 | 148 |
| Q96 | iceblood 0.1.2 | 483 |  | 78 | 27 |
| Q96 | iceblood 0.1.2, no data cache | 766 |  | 289 | 25 |
| Q96 | DataFusion 56.0.0, Parquet files | 1,079 | 451 | 427 | 42 |
| Q96 | DuckDB 2.0.1, Parquet files | 1,253 | 721 | 285 | 27 |
| Q96 | Polars 2.2.0 | 1,492 | 1,276 | 573 | 49 |
| Q96 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,966 | 1,359 | 1,324 | 26 |
| Q96 | DuckDB 2.0.1 | 2,826 | 1,746 | 773 | 27 |
| Q96 | ClickHouse 26.12.7.8 | 2,754 | 1,499 | 282 | 186 |
| Q97 | iceblood 0.1.2 | 749 |  | 78 | 142 |
| Q97 | iceblood 0.1.2, no data cache | 750 |  | 450 | 140 |
| Q97 | DataFusion 56.0.0, Parquet files | 1,422 | 865 | 777 | 153 |
| Q97 | DuckDB 2.0.1, Parquet files | 1,487 | 1,083 | 370 | 142 |
| Q97 | Polars 2.2.0 | 1,892 | 1,677 | 879 | 153 |
| Q97 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,010 | 1,311 | 1,205 | 137 |
| Q97 | DuckDB 2.0.1 | 2,555 | 1,734 | 739 | 143 |
| Q97 | ClickHouse 26.12.7.8 | 2,658 | 1,693 | 404 | 260 |
| Q98 | iceblood 0.1.2 | 764 |  | 71 | 165 |
| Q98 | iceblood 0.1.2, no data cache | 929 |  | 649 | 164 |
| Q98 | DataFusion 56.0.0, Parquet files | 1,329 | 845 | 719 | 176 |
| Q98 | DuckDB 2.0.1, Parquet files | 1,472 | 1,062 | 271 | 165 |
| Q98 | Polars 2.2.0 | 1,756 | 1,538 | 759 | 176 |
| Q98 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,586 | 1,017 | 1,159 | 165 |
| Q98 | DuckDB 2.0.1 | 2,494 | 1,721 | 629 | 166 |
| Q98 | ClickHouse 26.12.7.8 | 2,472 | 1,552 | 241 | 251 |
| Q99 | iceblood 0.1.2 | 527 |  | 74 | 37 |
| Q99 | iceblood 0.1.2, no data cache | 570 |  | 229 | 32 |
| Q99 | DataFusion 56.0.0, Parquet files | 1,457 | 763 | 532 | 45 |
| Q99 | DuckDB 2.0.1, Parquet files | 1,326 | 656 | 345 | 33 |
| Q99 | Polars 2.2.0 | 1,371 | 1,139 | 476 | 49 |
| Q99 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,929 | 1,193 | 1,120 | 37 |
| Q99 | DuckDB 2.0.1 | 3,307 | 2,077 | 1,000 | 33 |
| Q99 | ClickHouse 26.12.7.8 | 3,269 | 1,661 | 416 | 120 |

## Answers

Every answer was compared with DuckDB on native tables. Some averages and ratios have fewer digits, because the decimal division of DataFusion, ClickHouse and Polars keeps fewer. In two queries that shows in another way: in Q49 a rank is 340 instead of 342, because ratios with fewer digits tie (Polars, DataFusion), and in Q78 a ratio of 0.975 is rounded up instead of down. DuckDB gives the same values when its ratios are cut to 8 decimals.
