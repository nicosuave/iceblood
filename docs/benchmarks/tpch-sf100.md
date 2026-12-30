# TPC-H SF100 on Iceberg in R2

The 22 queries over Iceberg tables in Cloudflare R2, read over HTTPS, 2026-12-30. The machine has 64 ARM cores; each engine was pinned to the same 16 and, where it has a memory limit, got 64 GB. The link gave 4.4 to 17.7 Gbit/s over 256 connections. The median time to the first byte was 339 to 367 ms in round 1 and 62 to 116 ms in rounds 2 and 3; the engines take turns within each query, so a slow spell reaches all of them.

## Results

Geometric mean time per query (lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **1,988&nbsp;ms** | **284&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **2,050&nbsp;ms** | **1,763&nbsp;ms** |
| Pivot 0.1.2 | 2,414&nbsp;ms | 355&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,825&nbsp;ms | 1,587&nbsp;ms |
| DuckDB 2.0.1 | 2,973&nbsp;ms | 1,232&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,181&nbsp;ms | 2,859&nbsp;ms |
| Lakeserve 0.2.1 | 3,577&nbsp;ms | 1,208&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 7,005&nbsp;ms | 7,059&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 12,449&nbsp;ms | 12,426&nbsp;ms |

Cold times leave out opening the tables.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.21x | 1.25x | 1.18x | 0.20x |
| DuckDB 2.0.1, Parquet files | 1.42x | 5.60x | 1.38x | 0.90x |
| DuckDB 2.0.1 | 1.50x | 4.34x | 1.45x | 0.70x |
| Polars 2.2.0, hand-written plans | 1.60x | 10.08x | 1.55x | 1.62x |
| Lakeserve 0.2.1 | 1.80x | 4.26x | 1.74x | 0.68x |
| DataFusion 56.0.0, Parquet files | 3.52x | 24.89x | 3.42x | 4.00x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6.26x | 43.81x | 6.07x | 7.05x |

- **Cold** is the first query of a new process, without opening the tables (attaching the catalog, `CREATE VIEW` or `CREATE TABLE`). The table below and [the per-query results](tpch-sf100.md#per-query-results) include it.
- **Cold, iceblood is the fastest on 21 of the 22 queries.** Faster than it: Pivot on Q20 (3,257 ms vs. 3,300 ms). Without its data cache, iceblood is slower than Pivot on 6 of 22, DuckDB on the Parquet files on 2 of 22, DuckDB on Iceberg on 1 of 22, Polars on 1 of 22.
- **Warm, iceblood has the lowest mean time**; Pivot's is 1.25x as long. Pivot is faster on 8 of the 22 queries: Q2 (54 ms vs. 56 ms), Q3 (438 ms vs. 505 ms), Q5 (508 ms vs. 639 ms), Q7 (344 ms vs. 822 ms), Q8 (297 ms vs. 1,075 ms), Q9 (1,193 ms vs. 1,430 ms), Q10 (449 ms vs. 467 ms), Q20 (231 ms vs. 390 ms). iceblood asks the catalog in every query whether the table has changed. The catalog is on the same machine, so that takes a few milliseconds at most; with one further away, a round trip is added. Pivot asked once, before the warm runs, and refreshes its tables in the background, every 30 seconds by default.
- **Without the data cache**, iceblood downloads the data again, as Polars and DataFusion do on every run: it is 1.62x and 4.00x faster than these two. The others keep data between runs, and are then faster than iceblood: Pivot on 22 of 22, Lakeserve on 22 of 22, DuckDB on Iceberg on 19 of 22, DuckDB on the Parquet files on 14 of 22.
- **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.

### Opening included

Geometric mean of the cold times with opening the tables. Through the catalog, opening takes iceblood and DuckDB a few milliseconds, and the first query reads most of the metadata; the rows on Parquet files read the files' footers while opening:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Cold, opening included |
|---|---:|
| **iceblood 0.4.1** | **1,992&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **2,054&nbsp;ms** |
| Pivot 0.1.2 | 2,664&nbsp;ms |
| DuckDB 2.0.1 | 2,977&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,195&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 3,367&nbsp;ms |
| Lakeserve 0.2.1 | 3,885&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 7,946&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 13,371&nbsp;ms |

## What the rows read

- **iceblood, DuckDB, Polars, Lakeserve and Pivot** read the Iceberg tables through the same REST catalog, which runs on the machine, outside the engines' cores. At SF10 all but Pivot read them by path, so the warm times of the two scales don't show how an engine scales. **DuckDB, Parquet files** and both **DataFusion** rows read the tables' Parquet files directly, without Iceberg metadata. The tables have one snapshot and no deletes, so the rows are the same.
- **Hand-written plans**: Polars runs plans written by hand for TPC-H, which skips SQL parsing and optimization. All others start from SQL text.
- **Filter pushdown**: DataFusion with `pushdown_filters` and `reorder_filters`, which are off by default. Cold it is 1.8x slower here by the geometric mean.
- **ClickHouse** is missing. A newer release came out after it was measured ([details](methodology.md#iceberg-on-r2)).
- **Quixote, blood_sql and ZeroDuck** are missing. Quixote 0.7.0 takes `s3://` and `https://` addresses for local paths, blood_sql reads local files only, and ZeroDuck supports neither Iceberg nor object stores.

## Spread between rounds

Total of the cold times in each round, total of the warm medians, and data received for the cold runs of all 22 queries:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

| Engine | Round 1 | Round 2 | Round 3 | Warm, total | Received, cold |
|---|---:|---:|---:|---:|---:|
| iceblood 0.4.1 | 49.4&nbsp;s | 49.3&nbsp;s | 49.3&nbsp;s | 9.6&nbsp;s | 91.3 GB |
| iceblood 0.4.1, no data cache | 53.9&nbsp;s | 52.8&nbsp;s | 51.4&nbsp;s | 45.3&nbsp;s | 92.4 GB |
| Pivot 0.1.2 | 58.3&nbsp;s | 57.5&nbsp;s | 60.1&nbsp;s | 10.8&nbsp;s | 91.2 GB |
| DuckDB 2.0.1, Parquet files | 74.0&nbsp;s | 74.6&nbsp;s | 77.4&nbsp;s | 40.9&nbsp;s | 91.7 GB |
| DuckDB 2.0.1 | 79.3&nbsp;s | 79.0&nbsp;s | 69.7&nbsp;s | 34.0&nbsp;s | 91.7 GB |
| Polars 2.2.0, hand-written plans | 82.4&nbsp;s | 78.3&nbsp;s | 77.6&nbsp;s | 70.5&nbsp;s | 99.2 GB |
| Lakeserve 0.2.1 | 89.7&nbsp;s | 84.3&nbsp;s | 87.2&nbsp;s | 31.8&nbsp;s | 143.6 GB |
| DataFusion 56.0.0, Parquet files | 201.4&nbsp;s | 174.8&nbsp;s | 188.4&nbsp;s | 182.3&nbsp;s | 113.8 GB |
| DataFusion 56.0.0, Parquet files, filter pushdown | 335.1&nbsp;s | 319.4&nbsp;s | 349.9&nbsp;s | 327.9&nbsp;s | 109.0 GB |

- **Received data** is counted at the network interface, so it includes TLS and HTTP headers. For engines that download the data again when warm, it is the average of a process's runs.

## Per-query results

Medians of 3 cold runs, and of all warm runs. *With opening* adds the time for opening the tables:

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: queries of Cold ms, Warm ms -->

| Query | Engine | Cold ms | With opening ms | Warm ms | Received MB |
|---|---|---:|---:|---:|---:|
| Q1 | iceblood 0.4.1 | 1,812 | 1,814 | 673 | 4,300 |
| Q1 | iceblood 0.4.1, no data cache | 1,978 | 1,981 | 2,131 | 4,302 |
| Q1 | Pivot 0.1.2 | 2,755 | 2,826 | 1,439 | 4,283 |
| Q1 | DuckDB 2.0.1, Parquet files | 2,380 | 2,622 | 1,686 | 4,308 |
| Q1 | DuckDB 2.0.1 | 2,427 | 2,429 | 1,613 | 4,308 |
| Q1 | Polars 2.2.0, hand-written plans | 4,725 | 4,738 | 4,750 | 4,302 |
| Q1 | Lakeserve 0.2.1 | 3,361 | 3,479 | 1,972 | 5,513 |
| Q1 | DataFusion 56.0.0, Parquet files | 8,218 | 8,736 | 8,054 | 4,303 |
| Q1 | DataFusion 56.0.0, Parquet files, filter pushdown | 11,156 | 11,658 | 11,035 | 4,304 |
| Q2 | iceblood 0.4.1 | 1,136 | 1,140 | 56 | 434 |
| Q2 | iceblood 0.4.1, no data cache | 906 | 910 | 726 | 430 |
| Q2 | Pivot 0.1.2 | 1,516 | 1,922 | 54 | 427 |
| Q2 | DuckDB 2.0.1, Parquet files | 1,940 | 2,786 | 946 | 433 |
| Q2 | DuckDB 2.0.1 | 1,896 | 1,902 | 322 | 433 |
| Q2 | Polars 2.2.0, hand-written plans | 1,442 | 1,455 | 1,210 | 447 |
| Q2 | Lakeserve 0.2.1 | 2,234 | 2,755 | 446 | 841 |
| Q2 | DataFusion 56.0.0, Parquet files | 3,127 | 3,961 | 3,404 | 759 |
| Q2 | DataFusion 56.0.0, Parquet files, filter pushdown | 5,042 | 5,835 | 4,758 | 745 |
| Q3 | iceblood 0.4.1 | 2,233 | 2,236 | 505 | 4,559 |
| Q3 | iceblood 0.4.1, no data cache | 2,513 | 2,516 | 2,226 | 4,552 |
| Q3 | Pivot 0.1.2 | 2,569 | 2,779 | 438 | 4,536 |
| Q3 | DuckDB 2.0.1, Parquet files | 2,845 | 3,514 | 1,896 | 4,568 |
| Q3 | DuckDB 2.0.1 | 3,278 | 3,282 | 1,544 | 4,569 |
| Q3 | Polars 2.2.0, hand-written plans | 4,173 | 4,186 | 3,733 | 4,966 |
| Q3 | Lakeserve 0.2.1 | 4,102 | 4,446 | 1,665 | 8,284 |
| Q3 | DataFusion 56.0.0, Parquet files | 7,914 | 9,137 | 7,734 | 4,968 |
| Q3 | DataFusion 56.0.0, Parquet files, filter pushdown | 15,875 | 16,889 | 15,943 | 4,559 |
| Q4 | iceblood 0.4.1 | 1,602 | 1,604 | 316 | 2,543 |
| Q4 | iceblood 0.4.1, no data cache | 1,846 | 1,848 | 1,458 | 2,523 |
| Q4 | Pivot 0.1.2 | 1,802 | 1,970 | 378 | 2,517 |
| Q4 | DuckDB 2.0.1, Parquet files | 2,034 | 2,402 | 1,077 | 2,548 |
| Q4 | DuckDB 2.0.1 | 2,203 | 2,206 | 947 | 2,548 |
| Q4 | Polars 2.2.0, hand-written plans | 2,758 | 2,771 | 2,295 | 2,541 |
| Q4 | Lakeserve 0.2.1 | 2,858 | 3,085 | 880 | 5,299 |
| Q4 | DataFusion 56.0.0, Parquet files | 5,385 | 6,012 | 5,658 | 2,541 |
| Q4 | DataFusion 56.0.0, Parquet files, filter pushdown | 10,179 | 10,858 | 10,014 | 2,541 |
| Q5 | iceblood 0.4.1 | 2,887 | 2,892 | 639 | 5,692 |
| Q5 | iceblood 0.4.1, no data cache | 3,048 | 3,053 | 2,464 | 5,677 |
| Q5 | Pivot 0.1.2 | 3,596 | 4,133 | 508 | 5,667 |
| Q5 | DuckDB 2.0.1, Parquet files | 3,511 | 4,333 | 2,238 | 5,699 |
| Q5 | DuckDB 2.0.1 | 4,140 | 4,147 | 1,805 | 5,700 |
| Q5 | Polars 2.2.0, hand-written plans | 4,033 | 4,046 | 4,445 | 6,253 |
| Q5 | Lakeserve 0.2.1 | 4,814 | 5,488 | 2,130 | 9,452 |
| Q5 | DataFusion 56.0.0, Parquet files | 9,093 | 10,758 | 8,954 | 6,256 |
| Q5 | DataFusion 56.0.0, Parquet files, filter pushdown | 14,630 | 15,839 | 14,889 | 6,256 |
| Q6 | iceblood 0.4.1 | 1,510 | 1,512 | 80 | 3,905 |
| Q6 | iceblood 0.4.1, no data cache | 1,569 | 1,571 | 1,952 | 3,890 |
| Q6 | Pivot 0.1.2 | 1,524 | 1,634 | 148 | 3,876 |
| Q6 | DuckDB 2.0.1, Parquet files | 1,649 | 1,878 | 747 | 3,901 |
| Q6 | DuckDB 2.0.1 | 2,122 | 2,124 | 661 | 3,901 |
| Q6 | Polars 2.2.0, hand-written plans | 2,452 | 2,464 | 2,368 | 4,303 |
| Q6 | Lakeserve 0.2.1 | 2,384 | 2,489 | 813 | 5,521 |
| Q6 | DataFusion 56.0.0, Parquet files | 5,794 | 6,350 | 5,704 | 4,304 |
| Q6 | DataFusion 56.0.0, Parquet files, filter pushdown | 14,174 | 14,643 | 13,479 | 3,896 |
| Q7 | iceblood 0.4.1 | 2,995 | 2,999 | 822 | 6,407 |
| Q7 | iceblood 0.4.1, no data cache | 2,957 | 2,961 | 2,857 | 6,384 |
| Q7 | Pivot 0.1.2 | 3,428 | 3,786 | 344 | 6,374 |
| Q7 | DuckDB 2.0.1, Parquet files | 3,952 | 4,659 | 2,093 | 6,408 |
| Q7 | DuckDB 2.0.1 | 4,289 | 4,295 | 1,698 | 6,407 |
| Q7 | Polars 2.2.0, hand-written plans | 4,992 | 5,004 | 3,941 | 6,961 |
| Q7 | Lakeserve 0.2.1 | 5,268 | 5,616 | 2,185 | 10,107 |
| Q7 | DataFusion 56.0.0, Parquet files | 8,907 | 9,968 | 9,321 | 7,371 |
| Q7 | DataFusion 56.0.0, Parquet files, filter pushdown | 20,032 | 21,157 | 20,116 | 6,397 |
| Q8 | iceblood 0.4.1 | 3,680 | 3,685 | 1,075 | 8,539 |
| Q8 | iceblood 0.4.1, no data cache | 4,428 | 4,433 | 4,723 | 9,389 |
| Q8 | Pivot 0.1.2 | 4,714 | 5,217 | 297 | 8,026 |
| Q8 | DuckDB 2.0.1, Parquet files | 4,186 | 5,305 | 2,738 | 8,058 |
| Q8 | DuckDB 2.0.1 | 4,802 | 4,810 | 2,105 | 8,058 |
| Q8 | Polars 2.2.0, hand-written plans | 4,938 | 4,950 | 5,013 | 8,056 |
| Q8 | Lakeserve 0.2.1 | 6,287 | 6,805 | 2,335 | 10,629 |
| Q8 | DataFusion 56.0.0, Parquet files | 10,260 | 11,584 | 10,175 | 8,619 |
| Q8 | DataFusion 56.0.0, Parquet files, filter pushdown | 19,367 | 20,723 | 19,476 | 8,054 |
| Q9 | iceblood 0.4.1 | 4,795 | 4,800 | 1,430 | 8,537 |
| Q9 | iceblood 0.4.1, no data cache | 6,615 | 6,620 | 3,832 | 8,866 |
| Q9 | Pivot 0.1.2 | 5,320 | 5,734 | 1,193 | 8,424 |
| Q9 | DuckDB 2.0.1, Parquet files | 6,837 | 7,721 | 3,923 | 8,457 |
| Q9 | DuckDB 2.0.1 | 5,597 | 5,604 | 3,474 | 8,457 |
| Q9 | Polars 2.2.0, hand-written plans | 6,235 | 6,247 | 5,565 | 8,547 |
| Q9 | Lakeserve 0.2.1 | 6,898 | 7,355 | 3,387 | 10,718 |
| Q9 | DataFusion 56.0.0, Parquet files | 11,024 | 12,755 | 11,261 | 8,549 |
| Q9 | DataFusion 56.0.0, Parquet files, filter pushdown | 24,719 | 26,160 | 25,104 | 8,455 |
| Q10 | iceblood 0.4.1 | 2,562 | 2,566 | 467 | 3,886 |
| Q10 | iceblood 0.4.1, no data cache | 2,559 | 2,562 | 2,449 | 3,868 |
| Q10 | Pivot 0.1.2 | 3,371 | 3,642 | 449 | 4,501 |
| Q10 | DuckDB 2.0.1, Parquet files | 4,323 | 5,200 | 2,202 | 4,532 |
| Q10 | DuckDB 2.0.1 | 4,910 | 4,915 | 1,894 | 4,533 |
| Q10 | Polars 2.2.0, hand-written plans | 4,508 | 4,521 | 3,853 | 4,775 |
| Q10 | Lakeserve 0.2.1 | 4,815 | 5,248 | 2,095 | 8,036 |
| Q10 | DataFusion 56.0.0, Parquet files | 10,968 | 12,081 | 10,912 | 4,781 |
| Q10 | DataFusion 56.0.0, Parquet files, filter pushdown | 18,791 | 19,724 | 18,748 | 4,540 |
| Q11 | iceblood 0.4.1 | 828 | 831 | 46 | 465 |
| Q11 | iceblood 0.4.1, no data cache | 729 | 732 | 462 | 462 |
| Q11 | Pivot 0.1.2 | 1,275 | 1,556 | 127 | 461 |
| Q11 | DuckDB 2.0.1, Parquet files | 1,322 | 1,754 | 659 | 465 |
| Q11 | DuckDB 2.0.1 | 1,234 | 1,238 | 224 | 465 |
| Q11 | Polars 2.2.0, hand-written plans | 1,392 | 1,404 | 1,039 | 464 |
| Q11 | Lakeserve 0.2.1 | 1,263 | 1,521 | 279 | 630 |
| Q11 | DataFusion 56.0.0, Parquet files | 2,622 | 3,266 | 2,589 | 900 |
| Q11 | DataFusion 56.0.0, Parquet files, filter pushdown | 4,121 | 4,691 | 4,555 | 958 |
| Q12 | iceblood 0.4.1 | 1,793 | 1,796 | 217 | 3,608 |
| Q12 | iceblood 0.4.1, no data cache | 2,104 | 2,106 | 1,468 | 3,598 |
| Q12 | Pivot 0.1.2 | 1,879 | 2,094 | 287 | 3,456 |
| Q12 | DuckDB 2.0.1, Parquet files | 1,992 | 2,389 | 1,031 | 3,487 |
| Q12 | DuckDB 2.0.1 | 2,241 | 2,244 | 895 | 3,487 |
| Q12 | Polars 2.2.0, hand-written plans | 2,922 | 2,934 | 2,446 | 3,634 |
| Q12 | Lakeserve 0.2.1 | 2,792 | 3,059 | 815 | 6,267 |
| Q12 | DataFusion 56.0.0, Parquet files | 9,371 | 10,128 | 9,097 | 3,635 |
| Q12 | DataFusion 56.0.0, Parquet files, filter pushdown | 19,571 | 20,327 | 19,396 | 3,478 |
| Q13 | iceblood 0.4.1 | 1,851 | 1,853 | 502 | 2,666 |
| Q13 | iceblood 0.4.1, no data cache | 1,723 | 1,725 | 2,149 | 2,666 |
| Q13 | Pivot 0.1.2 | 2,520 | 2,679 | 1,109 | 2,786 |
| Q13 | DuckDB 2.0.1, Parquet files | 3,769 | 4,070 | 2,980 | 2,795 |
| Q13 | DuckDB 2.0.1 | 3,945 | 3,948 | 2,846 | 2,795 |
| Q13 | Polars 2.2.0, hand-written plans | 2,935 | 2,947 | 2,791 | 2,664 |
| Q13 | Lakeserve 0.2.1 | 3,171 | 3,362 | 1,906 | 3,204 |
| Q13 | DataFusion 56.0.0, Parquet files | 4,037 | 4,573 | 4,181 | 2,794 |
| Q13 | DataFusion 56.0.0, Parquet files, filter pushdown | 7,650 | 8,172 | 7,756 | 2,794 |
| Q14 | iceblood 0.4.1 | 2,279 | 2,281 | 150 | 6,134 |
| Q14 | iceblood 0.4.1, no data cache | 2,570 | 2,573 | 2,030 | 6,134 |
| Q14 | Pivot 0.1.2 | 2,336 | 2,501 | 228 | 5,770 |
| Q14 | DuckDB 2.0.1, Parquet files | 2,818 | 3,262 | 1,370 | 5,794 |
| Q14 | DuckDB 2.0.1 | 3,212 | 3,215 | 1,198 | 5,794 |
| Q14 | Polars 2.2.0, hand-written plans | 3,275 | 3,287 | 2,751 | 6,196 |
| Q14 | Lakeserve 0.2.1 | 3,353 | 3,537 | 1,382 | 8,781 |
| Q14 | DataFusion 56.0.0, Parquet files | 6,394 | 7,164 | 6,089 | 6,198 |
| Q14 | DataFusion 56.0.0, Parquet files, filter pushdown | 9,154 | 9,991 | 9,156 | 5,788 |
| Q15 | iceblood 0.4.1 | 2,021 | 2,024 | 135 | 5,537 |
| Q15 | iceblood 0.4.1, no data cache | 2,061 | 2,063 | 1,682 | 5,508 |
| Q15 | Pivot 0.1.2 | 2,054 | 2,194 | 159 | 5,506 |
| Q15 | DuckDB 2.0.1, Parquet files | 2,781 | 3,073 | 1,299 | 5,530 |
| Q15 | DuckDB 2.0.1 | 2,222 | 2,225 | 1,166 | 5,531 |
| Q15 | Polars 2.2.0, hand-written plans | 3,029 | 3,041 | 3,478 | 6,089 |
| Q15 | Lakeserve 0.2.1 | 5,352 | 5,533 | 761 | 7,719 |
| Q15 | DataFusion 56.0.0, Parquet files | 12,298 | 12,912 | 12,287 | 12,931 |
| Q15 | DataFusion 56.0.0, Parquet files, filter pushdown | 20,901 | 21,838 | 21,194 | 11,548 |
| Q16 | iceblood 0.4.1 | 831 | 834 | 101 | 202 |
| Q16 | iceblood 0.4.1, no data cache | 880 | 883 | 497 | 190 |
| Q16 | Pivot 0.1.2 | 1,230 | 1,507 | 235 | 197 |
| Q16 | DuckDB 2.0.1, Parquet files | 1,172 | 1,691 | 632 | 202 |
| Q16 | DuckDB 2.0.1 | 1,448 | 1,453 | 442 | 202 |
| Q16 | Polars 2.2.0, hand-written plans | 1,159 | 1,172 | 1,042 | 202 |
| Q16 | Lakeserve 0.2.1 | 1,550 | 1,853 | 436 | 456 |
| Q16 | DataFusion 56.0.0, Parquet files | 1,425 | 2,085 | 1,489 | 204 |
| Q16 | DataFusion 56.0.0, Parquet files, filter pushdown | 2,578 | 3,282 | 2,472 | 203 |
| Q17 | iceblood 0.4.1 | 2,080 | 2,083 | 157 | 5,044 |
| Q17 | iceblood 0.4.1, no data cache | 1,967 | 1,970 | 1,702 | 5,039 |
| Q17 | Pivot 0.1.2 | 2,177 | 2,319 | 271 | 5,033 |
| Q17 | DuckDB 2.0.1, Parquet files | 3,050 | 3,502 | 1,879 | 5,060 |
| Q17 | DuckDB 2.0.1 | 3,823 | 3,826 | 1,642 | 5,059 |
| Q17 | Polars 2.2.0, hand-written plans | 3,117 | 3,130 | 2,831 | 5,052 |
| Q17 | Lakeserve 0.2.1 | 3,370 | 3,549 | 1,249 | 7,910 |
| Q17 | DataFusion 56.0.0, Parquet files | 12,150 | 12,776 | 12,127 | 7,847 |
| Q17 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,308 | 18,108 | 17,043 | 7,846 |
| Q18 | iceblood 0.4.1 | 1,969 | 1,972 | 559 | 1,631 |
| Q18 | iceblood 0.4.1, no data cache | 1,998 | 2,002 | 1,654 | 1,612 |
| Q18 | Pivot 0.1.2 | 2,704 | 2,907 | 899 | 2,227 |
| Q18 | DuckDB 2.0.1, Parquet files | 4,245 | 4,658 | 2,884 | 2,257 |
| Q18 | DuckDB 2.0.1 | 3,459 | 3,463 | 2,181 | 2,257 |
| Q18 | Polars 2.2.0, hand-written plans | 3,641 | 3,654 | 3,543 | 2,275 |
| Q18 | Lakeserve 0.2.1 | 4,347 | 4,591 | 1,442 | 5,169 |
| Q18 | DataFusion 56.0.0, Parquet files | 12,298 | 13,062 | 12,529 | 2,944 |
| Q18 | DataFusion 56.0.0, Parquet files, filter pushdown | 16,145 | 16,964 | 15,993 | 2,918 |
| Q19 | iceblood 0.4.1 | 2,090 | 2,093 | 171 | 5,743 |
| Q19 | iceblood 0.4.1, no data cache | 2,170 | 2,173 | 1,680 | 5,694 |
| Q19 | Pivot 0.1.2 | 2,587 | 2,747 | 257 | 5,713 |
| Q19 | DuckDB 2.0.1, Parquet files | 3,183 | 3,704 | 1,427 | 5,738 |
| Q19 | DuckDB 2.0.1 | 3,398 | 3,401 | 1,281 | 5,738 |
| Q19 | Polars 2.2.0, hand-written plans | 3,490 | 3,502 | 2,485 | 5,748 |
| Q19 | Lakeserve 0.2.1 | 4,272 | 4,449 | 1,427 | 9,529 |
| Q19 | DataFusion 56.0.0, Parquet files | 11,768 | 12,402 | 11,955 | 5,751 |
| Q19 | DataFusion 56.0.0, Parquet files, filter pushdown | 22,160 | 22,922 | 22,400 | 5,731 |
| Q20 | iceblood 0.4.1 | 3,300 | 3,304 | 390 | 6,431 |
| Q20 | iceblood 0.4.1, no data cache | 3,061 | 3,065 | 4,061 | 6,417 |
| Q20 | Pivot 0.1.2 | 3,257 | 3,631 | 231 | 6,318 |
| Q20 | DuckDB 2.0.1, Parquet files | 3,400 | 4,103 | 1,685 | 6,348 |
| Q20 | DuckDB 2.0.1 | 3,646 | 3,652 | 1,370 | 6,347 |
| Q20 | Polars 2.2.0, hand-written plans | 3,859 | 3,871 | 3,615 | 6,433 |
| Q20 | Lakeserve 0.2.1 | 5,502 | 5,908 | 1,509 | 9,180 |
| Q20 | DataFusion 56.0.0, Parquet files | 7,591 | 8,768 | 7,543 | 6,435 |
| Q20 | DataFusion 56.0.0, Parquet files, filter pushdown | 17,283 | 18,285 | 17,223 | 6,341 |
| Q21 | iceblood 0.4.1 | 2,560 | 2,563 | 991 | 4,342 |
| Q21 | iceblood 0.4.1, no data cache | 2,760 | 2,763 | 2,267 | 4,488 |
| Q21 | Pivot 0.1.2 | 3,595 | 3,867 | 1,406 | 4,327 |
| Q21 | DuckDB 2.0.1, Parquet files | 5,817 | 6,427 | 4,888 | 4,358 |
| Q21 | DuckDB 2.0.1 | 5,539 | 5,544 | 4,220 | 4,358 |
| Q21 | Polars 2.2.0, hand-written plans | 6,664 | 6,677 | 6,021 | 8,530 |
| Q21 | Lakeserve 0.2.1 | 6,692 | 6,993 | 2,178 | 9,204 |
| Q21 | DataFusion 56.0.0, Parquet files | 19,240 | 20,265 | 18,964 | 10,767 |
| Q21 | DataFusion 56.0.0, Parquet files, filter pushdown | 33,862 | 34,693 | 33,865 | 10,767 |
| Q22 | iceblood 0.4.1 | 1,115 | 1,118 | 85 | 744 |
| Q22 | iceblood 0.4.1, no data cache | 925 | 928 | 797 | 738 |
| Q22 | Pivot 0.1.2 | 1,354 | 1,484 | 337 | 728 |
| Q22 | DuckDB 2.0.1, Parquet files | 1,484 | 1,735 | 661 | 736 |
| Q22 | DuckDB 2.0.1 | 1,517 | 1,520 | 496 | 736 |
| Q22 | Polars 2.2.0, hand-written plans | 1,518 | 1,531 | 1,288 | 734 |
| Q22 | Lakeserve 0.2.1 | 1,886 | 2,054 | 468 | 1,155 |
| Q22 | DataFusion 56.0.0, Parquet files | 2,184 | 2,563 | 2,309 | 905 |
| Q22 | DataFusion 56.0.0, Parquet files, filter pushdown | 3,307 | 3,653 | 3,273 | 905 |
