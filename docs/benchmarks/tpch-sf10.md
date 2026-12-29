# TPC-H SF10 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-25. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 25 to 28 Gbit/s over 64 connections, with a median of 61 to 67 ms to the first byte.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.1.2** | **953&nbsp;ms** | **78&nbsp;ms** |
| **iceblood 0.1.2, no data cache** | **1,014&nbsp;ms** | **661&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,151&nbsp;ms | 391&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,369&nbsp;ms | 1,317&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,796&nbsp;ms | 1,203&nbsp;ms |
| ClickHouse 26.12.7.8 | 1,944&nbsp;ms | 399&nbsp;ms |
| DuckDB 2.0.1 | 2,023&nbsp;ms | 764&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,269&nbsp;ms | 2,228&nbsp;ms |

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.21x | 4.99x | 1.14x | 0.59x |
| DataFusion 56.0.0, Parquet files | 1.44x | 16.77x | 1.35x | 1.99x |
| Polars 2.2.0, hand-written plans | 1.88x | 15.33x | 1.77x | 1.82x |
| ClickHouse 26.12.7.8 | 2.04x | 5.08x | 1.92x | 0.60x |
| DuckDB 2.0.1 | 2.12x | 9.74x | 2.00x | 1.16x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.38x | 28.39x | 2.24x | 3.37x |

- **Cold** is the first query of a new process. Before it, the other engines open their tables with `CREATE VIEW` or `CREATE TABLE`, which already reads metadata in DuckDB, ClickHouse and DataFusion. That time isn't counted here; [the per-query results](tpch-sf10.md#per-query-results) list it.
- **Cold, iceblood is the fastest on 21 of the 22 queries.** DataFusion is faster on Q13 (760 ms vs. 935 ms). Without its data cache, iceblood is also slower than DataFusion on Q2 and Q16, and than DuckDB on the Parquet files on Q4 and Q18, by 10 ms or less.
- **With the other engines' opening counted**, iceblood is the fastest cold on all 22 queries, with and without its data cache.
- **Warm, the data cache decides.** iceblood keeps decompressed pages, and is the fastest on all 22 queries. DuckDB and ClickHouse cache file contents as stored.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run. That is the fair comparison with these two when warm: 1.82x and 1.99x faster, on all 22 queries. DuckDB and ClickHouse keep their caches, and are then faster than iceblood: DuckDB on the Parquet files on 21 queries, ClickHouse on 20, DuckDB on Iceberg on 9.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

## What the rows read

- **iceblood, DuckDB, ClickHouse and Polars** read the Iceberg tables. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It reads slightly less and is slower here.
- **Quixote and blood_sql** are missing because the versions tested only read local files. See [TPC-H SF10 on local Parquet](tpch-sf10-local.md) for both.

## Spread between rounds

Total of the cold times in each round, without the other engines' opening, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.1.2 | 21.9&nbsp;s | 22.0&nbsp;s | 21.8&nbsp;s | 1.7&nbsp;s | 8.4 GB |
| iceblood 0.1.2, no data cache | 23.5&nbsp;s | 22.9&nbsp;s | 22.5&nbsp;s | 15.2&nbsp;s | 8.4 GB |
| DuckDB 2.0.1, Parquet files | 26.4&nbsp;s | 27.3&nbsp;s | 26.5&nbsp;s | 9.5&nbsp;s | 8.5 GB |
| DataFusion 56.0.0, Parquet files | 33.6&nbsp;s | 32.8&nbsp;s | 33.9&nbsp;s | 32.1&nbsp;s | 10.4 GB |
| Polars 2.2.0, hand-written plans | 40.6&nbsp;s | 40.8&nbsp;s | 40.4&nbsp;s | 27.5&nbsp;s | 9.3 GB |
| ClickHouse 26.12.7.8 | 46.8&nbsp;s | 46.4&nbsp;s | 45.2&nbsp;s | 9.5&nbsp;s | 12.9 GB |
| DuckDB 2.0.1 | 47.4&nbsp;s | 46.8&nbsp;s | 47.7&nbsp;s | 18.7&nbsp;s | 8.5 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 57.4&nbsp;s | 55.1&nbsp;s | 55.0&nbsp;s | 54.8&nbsp;s | 10.0 GB |

Received data is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time in which the other engines open their tables:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.1.2 | 659 |  | 73 | 418 |
| Q1 | iceblood 0.1.2, no data cache | 683 |  | 498 | 416 |
| Q1 | DuckDB 2.0.1, Parquet files | 784 | 937 | 242 | 419 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,139 | 1,358 | 1,136 | 418 |
| Q1 | Polars 2.2.0, hand-written plans | 1,523 | 1,556 | 958 | 418 |
| Q1 | ClickHouse 26.12.7.8 | 958 | 1,300 | 286 | 493 |
| Q1 | DuckDB 2.0.1 | 1,092 | 1,363 | 363 | 420 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,662 | 1,963 | 1,601 | 418 |
| Q2 | iceblood 0.1.2 | 700 |  | 76 | 53 |
| Q2 | iceblood 0.1.2, no data cache | 876 |  | 636 | 53 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,118 | 1,744 | 598 | 52 |
| Q2 | DataFusion 56.0.0, Parquet files | 832 | 1,540 | 950 | 97 |
| Q2 | Polars 2.2.0, hand-written plans | 1,507 | 1,539 | 994 | 55 |
| Q2 | ClickHouse 26.12.7.8 | 2,598 | 4,250 | 628 | 83 |
| Q2 | DuckDB 2.0.1 | 2,635 | 3,820 | 1,212 | 52 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,543 | 2,255 | 1,516 | 94 |
| Q3 | iceblood 0.1.2 | 1,174 |  | 85 | 443 |
| Q3 | iceblood 0.1.2, no data cache | 1,230 |  | 794 | 441 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,316 | 1,737 | 375 | 444 |
| Q3 | DataFusion 56.0.0, Parquet files | 1,400 | 1,925 | 1,368 | 482 |
| Q3 | Polars 2.2.0, hand-written plans | 2,115 | 2,147 | 1,486 | 482 |
| Q3 | ClickHouse 26.12.7.8 | 2,140 | 3,068 | 374 | 763 |
| Q3 | DuckDB 2.0.1 | 2,430 | 3,151 | 737 | 444 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,607 | 3,171 | 2,596 | 442 |
| Q4 | iceblood 0.1.2 | 924 |  | 73 | 247 |
| Q4 | iceblood 0.1.2, no data cache | 976 |  | 620 | 245 |
| Q4 | DuckDB 2.0.1, Parquet files | 966 | 1,243 | 237 | 248 |
| Q4 | DataFusion 56.0.0, Parquet files | 1,018 | 1,403 | 903 | 246 |
| Q4 | Polars 2.2.0, hand-written plans | 1,472 | 1,503 | 868 | 247 |
| Q4 | ClickHouse 26.12.7.8 | 1,777 | 2,411 | 198 | 436 |
| Q4 | DuckDB 2.0.1 | 1,461 | 1,964 | 486 | 248 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,665 | 2,046 | 1,660 | 246 |
| Q5 | iceblood 0.1.2 | 1,361 |  | 83 | 503 |
| Q5 | iceblood 0.1.2, no data cache | 1,411 |  | 927 | 496 |
| Q5 | DuckDB 2.0.1, Parquet files | 1,454 | 2,224 | 541 | 500 |
| Q5 | DataFusion 56.0.0, Parquet files | 1,510 | 2,416 | 1,565 | 552 |
| Q5 | Polars 2.2.0, hand-written plans | 2,054 | 2,085 | 1,473 | 553 |
| Q5 | ClickHouse 26.12.7.8 | 2,891 | 4,767 | 539 | 930 |
| Q5 | DuckDB 2.0.1 | 3,268 | 4,768 | 1,310 | 500 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,286 | 3,143 | 2,555 | 552 |
| Q6 | iceblood 0.1.2 | 721 |  | 69 | 378 |
| Q6 | iceblood 0.1.2, no data cache | 709 |  | 373 | 377 |
| Q6 | DuckDB 2.0.1, Parquet files | 725 | 862 | 138 | 380 |
| Q6 | DataFusion 56.0.0, Parquet files | 842 | 1,058 | 856 | 418 |
| Q6 | Polars 2.2.0, hand-written plans | 1,490 | 1,521 | 847 | 418 |
| Q6 | ClickHouse 26.12.7.8 | 1,015 | 1,351 | 148 | 493 |
| Q6 | DuckDB 2.0.1 | 1,029 | 1,301 | 266 | 380 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,351 | 2,609 | 1,996 | 379 |
| Q7 | iceblood 0.1.2 | 1,314 |  | 78 | 571 |
| Q7 | iceblood 0.1.2, no data cache | 1,282 |  | 843 | 567 |
| Q7 | DuckDB 2.0.1, Parquet files | 1,513 | 2,161 | 547 | 568 |
| Q7 | DataFusion 56.0.0, Parquet files | 1,578 | 2,319 | 1,589 | 660 |
| Q7 | Polars 2.2.0, hand-written plans | 2,131 | 2,164 | 1,319 | 661 |
| Q7 | ClickHouse 26.12.7.8 | 2,753 | 4,347 | 591 | 975 |
| Q7 | DuckDB 2.0.1 | 2,945 | 4,242 | 1,166 | 568 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,266 | 4,001 | 3,430 | 566 |
| Q8 | iceblood 0.1.2 | 1,398 |  | 102 | 712 |
| Q8 | iceblood 0.1.2, no data cache | 1,531 |  | 1,108 | 708 |
| Q8 | DuckDB 2.0.1, Parquet files | 1,736 | 2,616 | 710 | 711 |
| Q8 | DataFusion 56.0.0, Parquet files | 2,090 | 3,045 | 1,972 | 764 |
| Q8 | Polars 2.2.0, hand-written plans | 2,365 | 2,396 | 2,038 | 764 |
| Q8 | ClickHouse 26.12.7.8 | 3,416 | 5,587 | 707 | 939 |
| Q8 | DuckDB 2.0.1 | 3,697 | 5,505 | 1,577 | 711 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,360 | 4,356 | 3,530 | 710 |
| Q9 | iceblood 0.1.2 | 1,580 |  | 87 | 765 |
| Q9 | iceblood 0.1.2, no data cache | 1,564 |  | 1,065 | 760 |
| Q9 | DuckDB 2.0.1, Parquet files | 1,621 | 2,375 | 784 | 760 |
| Q9 | DataFusion 56.0.0, Parquet files | 1,888 | 2,746 | 1,754 | 770 |
| Q9 | Polars 2.2.0, hand-written plans | 2,543 | 2,575 | 1,919 | 770 |
| Q9 | ClickHouse 26.12.7.8 | 3,345 | 5,159 | 697 | 919 |
| Q9 | DuckDB 2.0.1 | 3,320 | 4,752 | 1,523 | 760 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,071 | 4,936 | 3,886 | 761 |
| Q10 | iceblood 0.1.2 | 1,221 |  | 88 | 411 |
| Q10 | iceblood 0.1.2, no data cache | 1,244 |  | 868 | 385 |
| Q10 | DuckDB 2.0.1, Parquet files | 1,833 | 2,336 | 694 | 440 |
| Q10 | DataFusion 56.0.0, Parquet files | 2,010 | 2,610 | 2,178 | 464 |
| Q10 | Polars 2.2.0, hand-written plans | 2,086 | 2,118 | 1,692 | 463 |
| Q10 | ClickHouse 26.12.7.8 | 2,763 | 4,117 | 536 | 721 |
| Q10 | DuckDB 2.0.1 | 2,882 | 3,902 | 1,173 | 441 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,320 | 3,981 | 3,361 | 440 |
| Q11 | iceblood 0.1.2 | 617 |  | 69 | 60 |
| Q11 | iceblood 0.1.2, no data cache | 652 |  | 409 | 57 |
| Q11 | DuckDB 2.0.1, Parquet files | 822 | 1,246 | 401 | 55 |
| Q11 | DataFusion 56.0.0, Parquet files | 655 | 1,134 | 565 | 107 |
| Q11 | Polars 2.2.0, hand-written plans | 1,441 | 1,475 | 985 | 55 |
| Q11 | ClickHouse 26.12.7.8 | 1,501 | 2,477 | 417 | 69 |
| Q11 | DuckDB 2.0.1 | 1,714 | 2,479 | 835 | 55 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,031 | 1,540 | 975 | 108 |
| Q12 | iceblood 0.1.2 | 969 |  | 68 | 337 |
| Q12 | iceblood 0.1.2, no data cache | 1,007 |  | 576 | 336 |
| Q12 | DuckDB 2.0.1, Parquet files | 1,027 | 1,315 | 244 | 339 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,387 | 1,724 | 1,321 | 352 |
| Q12 | Polars 2.2.0, hand-written plans | 1,712 | 1,743 | 1,240 | 352 |
| Q12 | ClickHouse 26.12.7.8 | 1,679 | 2,342 | 331 | 548 |
| Q12 | DuckDB 2.0.1 | 1,669 | 2,252 | 504 | 339 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,739 | 3,102 | 2,918 | 337 |
| Q13 | iceblood 0.1.2 | 935 |  | 81 | 270 |
| Q13 | iceblood 0.1.2, no data cache | 821 |  | 584 | 273 |
| Q13 | DuckDB 2.0.1, Parquet files | 968 | 1,305 | 464 | 271 |
| Q13 | DataFusion 56.0.0, Parquet files | 760 | 1,114 | 756 | 270 |
| Q13 | Polars 2.2.0, hand-written plans | 1,561 | 1,593 | 1,011 | 258 |
| Q13 | ClickHouse 26.12.7.8 | 1,340 | 1,976 | 322 | 296 |
| Q13 | DuckDB 2.0.1 | 1,695 | 2,193 | 717 | 271 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,170 | 1,510 | 1,071 | 270 |
| Q14 | iceblood 0.1.2 | 857 |  | 89 | 546 |
| Q14 | iceblood 0.1.2, no data cache | 988 |  | 569 | 546 |
| Q14 | DuckDB 2.0.1, Parquet files | 1,007 | 1,282 | 286 | 546 |
| Q14 | DataFusion 56.0.0, Parquet files | 1,094 | 1,471 | 1,114 | 584 |
| Q14 | Polars 2.2.0, hand-written plans | 1,608 | 1,639 | 952 | 584 |
| Q14 | ClickHouse 26.12.7.8 | 1,358 | 2,124 | 246 | 870 |
| Q14 | DuckDB 2.0.1 | 1,614 | 2,149 | 550 | 547 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,839 | 2,207 | 1,665 | 544 |
| Q15 | iceblood 0.1.2 | 873 |  | 73 | 484 |
| Q15 | iceblood 0.1.2, no data cache | 899 |  | 507 | 484 |
| Q15 | DuckDB 2.0.1, Parquet files | 907 | 1,186 | 220 | 484 |
| Q15 | DataFusion 56.0.0, Parquet files | 2,464 | 2,823 | 2,163 | 1,147 |
| Q15 | Polars 2.2.0, hand-written plans | 1,642 | 1,673 | 967 | 577 |
| Q15 | ClickHouse 26.12.7.8 | 1,604 | 2,242 | 387 | 666 |
| Q15 | DuckDB 2.0.1 | 1,509 | 2,003 | 483 | 484 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,175 | 3,529 | 2,898 | 1,066 |
| Q16 | iceblood 0.1.2 | 524 |  | 70 | 33 |
| Q16 | iceblood 0.1.2, no data cache | 722 |  | 476 | 31 |
| Q16 | DuckDB 2.0.1, Parquet files | 859 | 1,391 | 280 | 29 |
| Q16 | DataFusion 56.0.0, Parquet files | 590 | 1,183 | 575 | 30 |
| Q16 | Polars 2.2.0, hand-written plans | 1,434 | 1,465 | 1,021 | 29 |
| Q16 | ClickHouse 26.12.7.8 | 1,681 | 3,045 | 275 | 50 |
| Q16 | DuckDB 2.0.1 | 1,596 | 2,622 | 671 | 29 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 896 | 1,506 | 908 | 30 |
| Q17 | iceblood 0.1.2 | 963 |  | 65 | 473 |
| Q17 | iceblood 0.1.2, no data cache | 916 |  | 590 | 472 |
| Q17 | DuckDB 2.0.1, Parquet files | 1,189 | 1,448 | 365 | 475 |
| Q17 | DataFusion 56.0.0, Parquet files | 2,242 | 2,615 | 2,083 | 727 |
| Q17 | Polars 2.2.0, hand-written plans | 1,787 | 1,819 | 1,156 | 474 |
| Q17 | ClickHouse 26.12.7.8 | 2,081 | 2,708 | 424 | 726 |
| Q17 | DuckDB 2.0.1 | 1,758 | 2,329 | 633 | 475 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,965 | 3,339 | 2,839 | 726 |
| Q18 | iceblood 0.1.2 | 1,032 |  | 92 | 201 |
| Q18 | iceblood 0.1.2, no data cache | 1,201 |  | 1,023 | 216 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,201 | 1,604 | 502 | 218 |
| Q18 | DataFusion 56.0.0, Parquet files | 1,957 | 2,473 | 1,978 | 285 |
| Q18 | Polars 2.2.0, hand-written plans | 1,813 | 1,845 | 1,122 | 220 |
| Q18 | ClickHouse 26.12.7.8 | 2,125 | 3,043 | 464 | 393 |
| Q18 | DuckDB 2.0.1 | 2,139 | 2,895 | 896 | 218 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,864 | 3,356 | 2,493 | 282 |
| Q19 | iceblood 0.1.2 | 991 |  | 72 | 539 |
| Q19 | iceblood 0.1.2, no data cache | 1,039 |  | 593 | 537 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,270 | 1,545 | 291 | 541 |
| Q19 | DataFusion 56.0.0, Parquet files | 2,118 | 2,536 | 1,939 | 541 |
| Q19 | Polars 2.2.0, hand-written plans | 1,624 | 1,658 | 916 | 541 |
| Q19 | ClickHouse 26.12.7.8 | 1,553 | 2,143 | 340 | 873 |
| Q19 | DuckDB 2.0.1 | 1,872 | 2,373 | 543 | 541 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,899 | 4,300 | 3,718 | 539 |
| Q20 | iceblood 0.1.2 | 1,300 |  | 78 | 556 |
| Q20 | iceblood 0.1.2, no data cache | 1,469 |  | 974 | 552 |
| Q20 | DuckDB 2.0.1, Parquet files | 1,589 | 2,259 | 490 | 555 |
| Q20 | DataFusion 56.0.0, Parquet files | 1,494 | 2,265 | 1,312 | 562 |
| Q20 | Polars 2.2.0, hand-written plans | 2,410 | 2,441 | 1,737 | 562 |
| Q20 | ClickHouse 26.12.7.8 | 2,951 | 4,568 | 484 | 731 |
| Q20 | DuckDB 2.0.1 | 2,947 | 4,267 | 1,065 | 555 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,015 | 3,832 | 2,992 | 553 |
| Q21 | iceblood 0.1.2 | 1,007 |  | 96 | 372 |
| Q21 | iceblood 0.1.2, no data cache | 1,042 |  | 638 | 367 |
| Q21 | DuckDB 2.0.1, Parquet files | 1,584 | 2,195 | 675 | 370 |
| Q21 | DataFusion 56.0.0, Parquet files | 3,083 | 3,730 | 3,317 | 882 |
| Q21 | Polars 2.2.0, hand-written plans | 2,554 | 2,586 | 1,846 | 720 |
| Q21 | ClickHouse 26.12.7.8 | 2,783 | 4,236 | 815 | 804 |
| Q21 | DuckDB 2.0.1 | 2,480 | 3,465 | 1,341 | 369 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,697 | 5,336 | 5,166 | 882 |
| Q22 | iceblood 0.1.2 | 708 |  | 70 | 71 |
| Q22 | iceblood 0.1.2, no data cache | 814 |  | 571 | 90 |
| Q22 | DuckDB 2.0.1, Parquet files | 826 | 1,165 | 379 | 70 |
| Q22 | DataFusion 56.0.0, Parquet files | 986 | 1,341 | 731 | 87 |
| Q22 | Polars 2.2.0, hand-written plans | 1,417 | 1,448 | 993 | 71 |
| Q22 | ClickHouse 26.12.7.8 | 1,333 | 2,004 | 329 | 111 |
| Q22 | DuckDB 2.0.1 | 1,561 | 2,075 | 634 | 70 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 938 | 1,307 | 988 | 87 |

## Answers

Every answer was compared with DuckDB on native tables. All rows are the same. Some averages and ratios have fewer digits: DataFusion's on Q1 and Q8, ClickHouse's on Q8 (0.0394 instead of 0.03949), because their decimal division keeps fewer.
