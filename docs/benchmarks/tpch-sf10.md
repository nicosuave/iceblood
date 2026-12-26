# TPC-H SF10 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-25. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 32 GB. The link gave 25 to 28 Gbit/s over 64 connections, with a median of 61 to 67 ms to the first byte.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Cold without opening, Warm -->

| Engine | Cold | Cold without opening | Warm |
|---|---:|---:|---:|
| **iceblood 0.1.2** | **953 ms** | **953 ms** (included) | **78 ms** |
| **iceblood 0.1.2, no data cache** | **1,014 ms** | **1,014 ms** (included) | **661 ms** |
| DuckDB 2.0.1, Parquet files | 1,568 ms | 1,151 ms | 391 ms |
| Polars 2.2.0, hand-written plans | 1,828 ms | 1,796 ms | 1,203 ms |
| DataFusion 56.0.0, Parquet files | 1,906 ms | 1,369 ms | 1,317 ms |
| DuckDB 2.0.1 | 2,780 ms | 2,023 ms | 764 ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,831 ms | 2,269 ms | 2,228 ms |
| ClickHouse 26.12.7.8 | 2,905 ms | 1,944 ms | 399 ms |

| iceblood's speedup over | Cold | Cold without opening | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.65x | 1.21x | 4.99x | 1.55x | 0.59x |
| Polars 2.2.0, hand-written plans | 1.92x | 1.88x | 15.33x | 1.80x | 1.82x |
| DataFusion 56.0.0, Parquet files | 2.00x | 1.44x | 16.77x | 1.88x | 1.99x |
| DuckDB 2.0.1 | 2.92x | 2.12x | 9.74x | 2.74x | 1.16x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.97x | 2.38x | 28.39x | 2.79x | 3.37x |
| ClickHouse 26.12.7.8 | 3.05x | 2.04x | 5.08x | 2.87x | 0.60x |

- **Cold** is the first query of a new process, with opening its tables: `CREATE VIEW` or `CREATE TABLE`, which already reads metadata in DuckDB, ClickHouse and DataFusion. iceblood opens its tables inside the query, so its time always includes it.
- **Without opening**, which favors the other engines, iceblood is 1.21x faster than DuckDB on the Parquet files, 1.44x than DataFusion, 1.88x than Polars, 2.04x than ClickHouse and 2.12x than DuckDB on Iceberg. It is slower than DataFusion on Q13 (935 ms vs. 760 ms).
- **Cold, iceblood is the fastest on all 22 queries**, with and without its data cache.
- **Warm, the data cache decides.** iceblood keeps decompressed pages, and is the fastest on all 22 queries. DuckDB and ClickHouse cache file contents as stored.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run. That is the fair comparison with these two when warm: 1.82x and 1.99x faster, on all 22 queries. DuckDB and ClickHouse keep their caches, and are then faster than iceblood: DuckDB on the Parquet files on 21 queries, ClickHouse on 20, DuckDB on Iceberg on 9.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

## What the rows read

- **iceblood, DuckDB, ClickHouse and Polars** read the Iceberg tables. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. It reads slightly less and is slower here.
- **Quixote and blood_sql** are missing because the versions tested only read local files. See [TPC-H SF100 on local Parquet](local-parquet.md) for both.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.1.2 | 21.9 s | 22.0 s | 21.8 s | 1.7 s | 8.4 GB |
| iceblood 0.1.2, no data cache | 23.5 s | 22.9 s | 22.5 s | 15.2 s | 8.4 GB |
| DuckDB 2.0.1, Parquet files | 36.3 s | 37.4 s | 36.3 s | 9.5 s | 8.5 GB |
| Polars 2.2.0, hand-written plans | 41.3 s | 41.5 s | 41.1 s | 27.5 s | 9.3 GB |
| DataFusion 56.0.0, Parquet files | 45.7 s | 44.9 s | 45.7 s | 32.1 s | 10.4 GB |
| DuckDB 2.0.1 | 66.0 s | 65.1 s | 66.3 s | 18.7 s | 8.5 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 69.2 s | 67.4 s | 67.1 s | 54.8 s | 10.0 GB |
| ClickHouse 26.12.7.8 | 70.9 s | 69.9 s | 68.5 s | 9.5 s | 12.9 GB |

Received data is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs:

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | Without opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.1.2 | 659 |  | 73 | 418 |
| Q1 | iceblood 0.1.2, no data cache | 683 |  | 498 | 416 |
| Q1 | DuckDB 2.0.1, Parquet files | 937 | 784 | 242 | 419 |
| Q1 | Polars 2.2.0, hand-written plans | 1,556 | 1,523 | 958 | 418 |
| Q1 | DataFusion 56.0.0, Parquet files | 1,358 | 1,139 | 1,136 | 418 |
| Q1 | DuckDB 2.0.1 | 1,363 | 1,092 | 363 | 420 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,963 | 1,662 | 1,601 | 418 |
| Q1 | ClickHouse 26.12.7.8 | 1,300 | 958 | 286 | 493 |
| Q2 | iceblood 0.1.2 | 700 |  | 76 | 53 |
| Q2 | iceblood 0.1.2, no data cache | 876 |  | 636 | 53 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,744 | 1,118 | 598 | 52 |
| Q2 | Polars 2.2.0, hand-written plans | 1,539 | 1,507 | 994 | 55 |
| Q2 | DataFusion 56.0.0, Parquet files | 1,540 | 832 | 950 | 97 |
| Q2 | DuckDB 2.0.1 | 3,820 | 2,635 | 1,212 | 52 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,255 | 1,543 | 1,516 | 94 |
| Q2 | ClickHouse 26.12.7.8 | 4,250 | 2,598 | 628 | 83 |
| Q3 | iceblood 0.1.2 | 1,174 |  | 85 | 443 |
| Q3 | iceblood 0.1.2, no data cache | 1,230 |  | 794 | 441 |
| Q3 | DuckDB 2.0.1, Parquet files | 1,737 | 1,316 | 375 | 444 |
| Q3 | Polars 2.2.0, hand-written plans | 2,147 | 2,115 | 1,486 | 482 |
| Q3 | DataFusion 56.0.0, Parquet files | 1,925 | 1,400 | 1,368 | 482 |
| Q3 | DuckDB 2.0.1 | 3,151 | 2,430 | 737 | 444 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,171 | 2,607 | 2,596 | 442 |
| Q3 | ClickHouse 26.12.7.8 | 3,068 | 2,140 | 374 | 763 |
| Q4 | iceblood 0.1.2 | 924 |  | 73 | 247 |
| Q4 | iceblood 0.1.2, no data cache | 976 |  | 620 | 245 |
| Q4 | DuckDB 2.0.1, Parquet files | 1,243 | 966 | 237 | 248 |
| Q4 | Polars 2.2.0, hand-written plans | 1,503 | 1,472 | 868 | 247 |
| Q4 | DataFusion 56.0.0, Parquet files | 1,403 | 1,018 | 903 | 246 |
| Q4 | DuckDB 2.0.1 | 1,964 | 1,461 | 486 | 248 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,046 | 1,665 | 1,660 | 246 |
| Q4 | ClickHouse 26.12.7.8 | 2,411 | 1,777 | 198 | 436 |
| Q5 | iceblood 0.1.2 | 1,361 |  | 83 | 503 |
| Q5 | iceblood 0.1.2, no data cache | 1,411 |  | 927 | 496 |
| Q5 | DuckDB 2.0.1, Parquet files | 2,224 | 1,454 | 541 | 500 |
| Q5 | Polars 2.2.0, hand-written plans | 2,085 | 2,054 | 1,473 | 553 |
| Q5 | DataFusion 56.0.0, Parquet files | 2,416 | 1,510 | 1,565 | 552 |
| Q5 | DuckDB 2.0.1 | 4,768 | 3,268 | 1,310 | 500 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,143 | 2,286 | 2,555 | 552 |
| Q5 | ClickHouse 26.12.7.8 | 4,767 | 2,891 | 539 | 930 |
| Q6 | iceblood 0.1.2 | 721 |  | 69 | 378 |
| Q6 | iceblood 0.1.2, no data cache | 709 |  | 373 | 377 |
| Q6 | DuckDB 2.0.1, Parquet files | 862 | 725 | 138 | 380 |
| Q6 | Polars 2.2.0, hand-written plans | 1,521 | 1,490 | 847 | 418 |
| Q6 | DataFusion 56.0.0, Parquet files | 1,058 | 842 | 856 | 418 |
| Q6 | DuckDB 2.0.1 | 1,301 | 1,029 | 266 | 380 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,609 | 2,351 | 1,996 | 379 |
| Q6 | ClickHouse 26.12.7.8 | 1,351 | 1,015 | 148 | 493 |
| Q7 | iceblood 0.1.2 | 1,314 |  | 78 | 571 |
| Q7 | iceblood 0.1.2, no data cache | 1,282 |  | 843 | 567 |
| Q7 | DuckDB 2.0.1, Parquet files | 2,161 | 1,513 | 547 | 568 |
| Q7 | Polars 2.2.0, hand-written plans | 2,164 | 2,131 | 1,319 | 661 |
| Q7 | DataFusion 56.0.0, Parquet files | 2,319 | 1,578 | 1,589 | 660 |
| Q7 | DuckDB 2.0.1 | 4,242 | 2,945 | 1,166 | 568 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,001 | 3,266 | 3,430 | 566 |
| Q7 | ClickHouse 26.12.7.8 | 4,347 | 2,753 | 591 | 975 |
| Q8 | iceblood 0.1.2 | 1,398 |  | 102 | 712 |
| Q8 | iceblood 0.1.2, no data cache | 1,531 |  | 1,108 | 708 |
| Q8 | DuckDB 2.0.1, Parquet files | 2,616 | 1,736 | 710 | 711 |
| Q8 | Polars 2.2.0, hand-written plans | 2,396 | 2,365 | 2,038 | 764 |
| Q8 | DataFusion 56.0.0, Parquet files | 3,045 | 2,090 | 1,972 | 764 |
| Q8 | DuckDB 2.0.1 | 5,505 | 3,697 | 1,577 | 711 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,356 | 3,360 | 3,530 | 710 |
| Q8 | ClickHouse 26.12.7.8 | 5,587 | 3,416 | 707 | 939 |
| Q9 | iceblood 0.1.2 | 1,580 |  | 87 | 765 |
| Q9 | iceblood 0.1.2, no data cache | 1,564 |  | 1,065 | 760 |
| Q9 | DuckDB 2.0.1, Parquet files | 2,375 | 1,621 | 784 | 760 |
| Q9 | Polars 2.2.0, hand-written plans | 2,575 | 2,543 | 1,919 | 770 |
| Q9 | DataFusion 56.0.0, Parquet files | 2,746 | 1,888 | 1,754 | 770 |
| Q9 | DuckDB 2.0.1 | 4,752 | 3,320 | 1,523 | 760 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,936 | 4,071 | 3,886 | 761 |
| Q9 | ClickHouse 26.12.7.8 | 5,159 | 3,345 | 697 | 919 |
| Q10 | iceblood 0.1.2 | 1,221 |  | 88 | 411 |
| Q10 | iceblood 0.1.2, no data cache | 1,244 |  | 868 | 385 |
| Q10 | DuckDB 2.0.1, Parquet files | 2,336 | 1,833 | 694 | 440 |
| Q10 | Polars 2.2.0, hand-written plans | 2,118 | 2,086 | 1,692 | 463 |
| Q10 | DataFusion 56.0.0, Parquet files | 2,610 | 2,010 | 2,178 | 464 |
| Q10 | DuckDB 2.0.1 | 3,902 | 2,882 | 1,173 | 441 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,981 | 3,320 | 3,361 | 440 |
| Q10 | ClickHouse 26.12.7.8 | 4,117 | 2,763 | 536 | 721 |
| Q11 | iceblood 0.1.2 | 617 |  | 69 | 60 |
| Q11 | iceblood 0.1.2, no data cache | 652 |  | 409 | 57 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,246 | 822 | 401 | 55 |
| Q11 | Polars 2.2.0, hand-written plans | 1,475 | 1,441 | 985 | 55 |
| Q11 | DataFusion 56.0.0, Parquet files | 1,134 | 655 | 565 | 107 |
| Q11 | DuckDB 2.0.1 | 2,479 | 1,714 | 835 | 55 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,540 | 1,031 | 975 | 108 |
| Q11 | ClickHouse 26.12.7.8 | 2,477 | 1,501 | 417 | 69 |
| Q12 | iceblood 0.1.2 | 969 |  | 68 | 337 |
| Q12 | iceblood 0.1.2, no data cache | 1,007 |  | 576 | 336 |
| Q12 | DuckDB 2.0.1, Parquet files | 1,315 | 1,027 | 244 | 339 |
| Q12 | Polars 2.2.0, hand-written plans | 1,743 | 1,712 | 1,240 | 352 |
| Q12 | DataFusion 56.0.0, Parquet files | 1,724 | 1,387 | 1,321 | 352 |
| Q12 | DuckDB 2.0.1 | 2,252 | 1,669 | 504 | 339 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,102 | 2,739 | 2,918 | 337 |
| Q12 | ClickHouse 26.12.7.8 | 2,342 | 1,679 | 331 | 548 |
| Q13 | iceblood 0.1.2 | 935 |  | 81 | 270 |
| Q13 | iceblood 0.1.2, no data cache | 821 |  | 584 | 273 |
| Q13 | DuckDB 2.0.1, Parquet files | 1,305 | 968 | 464 | 271 |
| Q13 | Polars 2.2.0, hand-written plans | 1,593 | 1,561 | 1,011 | 258 |
| Q13 | DataFusion 56.0.0, Parquet files | 1,114 | 760 | 756 | 270 |
| Q13 | DuckDB 2.0.1 | 2,193 | 1,695 | 717 | 271 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,510 | 1,170 | 1,071 | 270 |
| Q13 | ClickHouse 26.12.7.8 | 1,976 | 1,340 | 322 | 296 |
| Q14 | iceblood 0.1.2 | 857 |  | 89 | 546 |
| Q14 | iceblood 0.1.2, no data cache | 988 |  | 569 | 546 |
| Q14 | DuckDB 2.0.1, Parquet files | 1,282 | 1,007 | 286 | 546 |
| Q14 | Polars 2.2.0, hand-written plans | 1,639 | 1,608 | 952 | 584 |
| Q14 | DataFusion 56.0.0, Parquet files | 1,471 | 1,094 | 1,114 | 584 |
| Q14 | DuckDB 2.0.1 | 2,149 | 1,614 | 550 | 547 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,207 | 1,839 | 1,665 | 544 |
| Q14 | ClickHouse 26.12.7.8 | 2,124 | 1,358 | 246 | 870 |
| Q15 | iceblood 0.1.2 | 873 |  | 73 | 484 |
| Q15 | iceblood 0.1.2, no data cache | 899 |  | 507 | 484 |
| Q15 | DuckDB 2.0.1, Parquet files | 1,186 | 907 | 220 | 484 |
| Q15 | Polars 2.2.0, hand-written plans | 1,673 | 1,642 | 967 | 577 |
| Q15 | DataFusion 56.0.0, Parquet files | 2,823 | 2,464 | 2,163 | 1,147 |
| Q15 | DuckDB 2.0.1 | 2,003 | 1,509 | 483 | 484 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,529 | 3,175 | 2,898 | 1,066 |
| Q15 | ClickHouse 26.12.7.8 | 2,242 | 1,604 | 387 | 666 |
| Q16 | iceblood 0.1.2 | 524 |  | 70 | 33 |
| Q16 | iceblood 0.1.2, no data cache | 722 |  | 476 | 31 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,391 | 859 | 280 | 29 |
| Q16 | Polars 2.2.0, hand-written plans | 1,465 | 1,434 | 1,021 | 29 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,183 | 590 | 575 | 30 |
| Q16 | DuckDB 2.0.1 | 2,622 | 1,596 | 671 | 29 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,506 | 896 | 908 | 30 |
| Q16 | ClickHouse 26.12.7.8 | 3,045 | 1,681 | 275 | 50 |
| Q17 | iceblood 0.1.2 | 963 |  | 65 | 473 |
| Q17 | iceblood 0.1.2, no data cache | 916 |  | 590 | 472 |
| Q17 | DuckDB 2.0.1, Parquet files | 1,448 | 1,189 | 365 | 475 |
| Q17 | Polars 2.2.0, hand-written plans | 1,819 | 1,787 | 1,156 | 474 |
| Q17 | DataFusion 56.0.0, Parquet files | 2,615 | 2,242 | 2,083 | 727 |
| Q17 | DuckDB 2.0.1 | 2,329 | 1,758 | 633 | 475 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,339 | 2,965 | 2,839 | 726 |
| Q17 | ClickHouse 26.12.7.8 | 2,708 | 2,081 | 424 | 726 |
| Q18 | iceblood 0.1.2 | 1,032 |  | 92 | 201 |
| Q18 | iceblood 0.1.2, no data cache | 1,201 |  | 1,023 | 216 |
| Q18 | DuckDB 2.0.1, Parquet files | 1,604 | 1,201 | 502 | 218 |
| Q18 | Polars 2.2.0, hand-written plans | 1,845 | 1,813 | 1,122 | 220 |
| Q18 | DataFusion 56.0.0, Parquet files | 2,473 | 1,957 | 1,978 | 285 |
| Q18 | DuckDB 2.0.1 | 2,895 | 2,139 | 896 | 218 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,356 | 2,864 | 2,493 | 282 |
| Q18 | ClickHouse 26.12.7.8 | 3,043 | 2,125 | 464 | 393 |
| Q19 | iceblood 0.1.2 | 991 |  | 72 | 539 |
| Q19 | iceblood 0.1.2, no data cache | 1,039 |  | 593 | 537 |
| Q19 | DuckDB 2.0.1, Parquet files | 1,545 | 1,270 | 291 | 541 |
| Q19 | Polars 2.2.0, hand-written plans | 1,658 | 1,624 | 916 | 541 |
| Q19 | DataFusion 56.0.0, Parquet files | 2,536 | 2,118 | 1,939 | 541 |
| Q19 | DuckDB 2.0.1 | 2,373 | 1,872 | 543 | 541 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,300 | 3,899 | 3,718 | 539 |
| Q19 | ClickHouse 26.12.7.8 | 2,143 | 1,553 | 340 | 873 |
| Q20 | iceblood 0.1.2 | 1,300 |  | 78 | 556 |
| Q20 | iceblood 0.1.2, no data cache | 1,469 |  | 974 | 552 |
| Q20 | DuckDB 2.0.1, Parquet files | 2,259 | 1,589 | 490 | 555 |
| Q20 | Polars 2.2.0, hand-written plans | 2,441 | 2,410 | 1,737 | 562 |
| Q20 | DataFusion 56.0.0, Parquet files | 2,265 | 1,494 | 1,312 | 562 |
| Q20 | DuckDB 2.0.1 | 4,267 | 2,947 | 1,065 | 555 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,832 | 3,015 | 2,992 | 553 |
| Q20 | ClickHouse 26.12.7.8 | 4,568 | 2,951 | 484 | 731 |
| Q21 | iceblood 0.1.2 | 1,007 |  | 96 | 372 |
| Q21 | iceblood 0.1.2, no data cache | 1,042 |  | 638 | 367 |
| Q21 | DuckDB 2.0.1, Parquet files | 2,195 | 1,584 | 675 | 370 |
| Q21 | Polars 2.2.0, hand-written plans | 2,586 | 2,554 | 1,846 | 720 |
| Q21 | DataFusion 56.0.0, Parquet files | 3,730 | 3,083 | 3,317 | 882 |
| Q21 | DuckDB 2.0.1 | 3,465 | 2,480 | 1,341 | 369 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,336 | 4,697 | 5,166 | 882 |
| Q21 | ClickHouse 26.12.7.8 | 4,236 | 2,783 | 815 | 804 |
| Q22 | iceblood 0.1.2 | 708 |  | 70 | 71 |
| Q22 | iceblood 0.1.2, no data cache | 814 |  | 571 | 90 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,165 | 826 | 379 | 70 |
| Q22 | Polars 2.2.0, hand-written plans | 1,448 | 1,417 | 993 | 71 |
| Q22 | DataFusion 56.0.0, Parquet files | 1,341 | 986 | 731 | 87 |
| Q22 | DuckDB 2.0.1 | 2,075 | 1,561 | 634 | 70 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 1,307 | 938 | 988 | 87 |
| Q22 | ClickHouse 26.12.7.8 | 2,004 | 1,333 | 329 | 111 |

## Answers

Every answer was compared with DuckDB on native tables. All rows are the same. Some averages and ratios have fewer digits: DataFusion's on Q1 and Q8, ClickHouse's on Q8 (0.0394 instead of 0.03949), because their decimal division keeps fewer.
