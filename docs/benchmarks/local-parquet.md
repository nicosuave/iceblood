# TPC-H SF100 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.1, 2026-12-29, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (22 queries, 600 million lineitem rows, 24.3 GB); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine.

## Results

Versions: iceblood 0.4.1, Pivot 0.1.2, Quixote 0.6.0, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.1** | **4.32&nbsp;s** | | |
| **iceblood 0.4.1, no data cache** | **11.09&nbsp;s** | | |
| Quixote 0.6.0, hand-written plans | 15.27&nbsp;s | 4.07x (slower&nbsp;on&nbsp;0) | 1.40x (slower&nbsp;on&nbsp;0) |
| Quixote 0.6.0, SQL | 17.91&nbsp;s | 4.79x (slower&nbsp;on&nbsp;0) | 1.64x (slower&nbsp;on&nbsp;0) |
| Quixote 0.6.0, SQL, PyPI package | 20.01&nbsp;s | 5.30x (slower&nbsp;on&nbsp;0) | 1.82x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build | 21.18&nbsp;s | 3.73x (slower&nbsp;on&nbsp;0) | 1.28x (slower&nbsp;on&nbsp;9) |
| blood_sql 0.1.0 (adf9c346) | 21.73&nbsp;s | 5.48x (slower&nbsp;on&nbsp;0) | 1.88x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 23.35&nbsp;s | 5.88x (slower&nbsp;on&nbsp;0) | 2.02x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 24.56&nbsp;s | 5.98x (slower&nbsp;on&nbsp;0) | 2.05x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 25.47&nbsp;s | 6.71x (slower&nbsp;on&nbsp;0) | 2.30x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 28.00&nbsp;s | 7.22x (slower&nbsp;on&nbsp;0) | 2.48x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 37.51&nbsp;s | 9.32x (slower&nbsp;on&nbsp;0) | 3.20x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 37.59&nbsp;s | 9.17x (slower&nbsp;on&nbsp;0) | 3.15x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 38.74&nbsp;s | 9.33x (slower&nbsp;on&nbsp;0) | 3.20x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 43.82&nbsp;s | 10.38x (slower&nbsp;on&nbsp;0) | 3.57x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 54.67&nbsp;s | 11.15x (slower&nbsp;on&nbsp;0) | 3.83x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 34.70&nbsp;s | 8.08x (slower&nbsp;on&nbsp;0) | 2.78x (slower&nbsp;on&nbsp;1) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 22 queries on which iceblood is slower.
- **With the data cache**, iceblood is faster than every other engine on all 22 queries.
- **Without it**, iceblood is faster than every engine that reads the files again on all 22 queries, and than Pivot without decompressed pages. Pivot with them is faster on 9.
- **Lakeserve, keeps join tables**, is the last row because it isn't comparable: it keeps the hash tables of joins between runs, so a repeated query skips building them. Its authors publish their results with this setting, but with its condition cache on, which is off here.

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| Quixote, hand-written plans | none | none |
| Quixote, SQL | none | none |
| Quixote, SQL, PyPI package | none | none |
| blood_sql | none | none |
| Polars, hand-written plans | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | none | none |
| DataFusion, filter pushdown and reordering | none | none |
| DataFusion | none | none |
| Pivot | none | Q7 (710 ms vs. 299 ms), Q20 (632 ms vs. 239 ms), Q17 (519 ms vs. 181 ms), Q19 (547 ms vs. 238 ms), Q5 (707 ms vs. 524 ms), Q6 (260 ms vs. 105 ms), Q3 (534 ms vs. 397 ms), Q15 (527 ms vs. 471 ms), Q2 (92 ms vs. 45 ms) |
| Pivot, no decompressed pages | none | none |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |
| Lakeserve, keeps join tables | none | Q12 (310 ms vs. 291 ms) |

## Method

As for [ClickBench](clickbench.md#method): all rows except iceblood's from one session, three rounds with a different engine order in each and a cooled laptop, and a fourth for the rows whose totals differed by more than 5%, each query once untimed and three times timed per round. A query's time is the median of the rounds' medians.

- **iceblood 0.4.1** was measured later in rounds of its own, 23:33 UTC to 00:26 UTC on 2026-12-30, with Pivot beside it as a check: by the geometric mean, Pivot's times were 2.5% higher than in the first session, and 0.3% lower without decompressed pages. The table shows Pivot's times from the first session.
- **Data cache**: iceblood and Pivot keep decompressed pages in memory between queries. So does Lakeserve, but it makes no difference here. The other engines read the files again from the OS page cache.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: our macOS build of its 0.1.2, without profile-guided optimization, because its authors release it for Linux only. See [ClickBench](clickbench.md#method).
- **Quixote**: its SQL row is built from source; the second one is the package its authors publish on PyPI.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 0.4.1, Pivot 0.1.2, Quixote 0.6.0, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 | Round 4 |
|---|---:|---:|---:|---:|
| iceblood | 4.49&nbsp;s | 4.26&nbsp;s | 4.24&nbsp;s | 4.36&nbsp;s |
| iceblood, no data cache | 11.08&nbsp;s | 11.03&nbsp;s | 11.24&nbsp;s | |
| Quixote, hand-written plans | 15.47&nbsp;s | 15.15&nbsp;s | 15.27&nbsp;s | |
| Quixote, SQL | 17.77&nbsp;s | 18.05&nbsp;s | 17.95&nbsp;s | |
| Quixote, SQL, PyPI package | 19.99&nbsp;s | 20.00&nbsp;s | 19.99&nbsp;s | |
| blood_sql | 21.83&nbsp;s | 21.71&nbsp;s | 21.73&nbsp;s | |
| Polars, hand-written plans | 23.80&nbsp;s | 23.29&nbsp;s | 23.29&nbsp;s | |
| DuckDB, metadata cache | 25.75&nbsp;s | 25.64&nbsp;s | 25.40&nbsp;s | |
| DuckDB | 29.02&nbsp;s | 27.31&nbsp;s | 28.01&nbsp;s | 28.02&nbsp;s |
| DataFusion, filter pushdown | 36.12&nbsp;s | 36.17&nbsp;s | 39.81&nbsp;s | 38.54&nbsp;s |
| DataFusion, filter pushdown and reordering | 45.88&nbsp;s | 45.71&nbsp;s | 42.14&nbsp;s | 41.24&nbsp;s |
| DataFusion | 57.52&nbsp;s | 51.74&nbsp;s | 51.74&nbsp;s | 57.86&nbsp;s |
| Pivot | 21.84&nbsp;s | 20.88&nbsp;s | 22.60&nbsp;s | 20.30&nbsp;s |
| Pivot, no decompressed pages | 24.63&nbsp;s | 23.74&nbsp;s | 24.72&nbsp;s | |
| Lakeserve | 37.90&nbsp;s | 38.64&nbsp;s | 39.29&nbsp;s | |
| Lakeserve, no data cache | 37.11&nbsp;s | 34.37&nbsp;s | 38.08&nbsp;s | 39.43&nbsp;s |
| Lakeserve, keeps join tables | 33.31&nbsp;s | 33.40&nbsp;s | 35.43&nbsp;s | 35.61&nbsp;s |

Eight rows differed by more than 5% and got a fourth round: iceblood with its data cache, Pivot, DuckDB, the three of DataFusion, and Lakeserve without its data cache and with kept join tables. They still vary by 6% to 15%, for a reason we do not know: every run started at 45 to 46 °C, and no thermal throttling was logged. The other rows' totals differ by at most 4.1% between rounds.

## Per-query latency

Medians of the rounds' medians, ms:

Versions: iceblood 0.4.1, Pivot 0.1.2, Quixote 0.6.0, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 438 | 621 | 742 | 744 | 787 | 1,030 | 2,069 | 1,012 | 1,094 | 1,596 | 1,642 | 1,693 | 960 | 1,223 | 1,510 | 1,506 | 1,508 |
| Q2 | 27 | 92 | 136 | 191 | 216 | 201 | 145 | 214 | 224 | 365 | 371 | 423 | 45 | 162 | 233 | 231 | 233 |
| Q3 | 200 | 534 | 694 | 691 | 754 | 939 | 1,096 | 1,053 | 1,141 | 1,232 | 1,497 | 1,323 | 397 | 819 | 1,309 | 1,306 | 1,309 |
| Q4 | 106 | 216 | 367 | 348 | 359 | 751 | 578 | 594 | 681 | 776 | 885 | 652 | 353 | 511 | 876 | 876 | 868 |
| Q5 | 193 | 707 | 855 | 911 | 1,038 | 1,206 | 1,296 | 1,322 | 1,411 | 1,523 | 1,582 | 2,227 | 524 | 1,194 | 1,603 | 1,590 | 1,585 |
| Q6 | 65 | 260 | 437 | 442 | 485 | 395 | 542 | 565 | 643 | 797 | 903 | 548 | 105 | 389 | 892 | 887 | 892 |
| Q7 | 206 | 710 | 955 | 971 | 1,096 | 915 | 1,275 | 1,307 | 1,347 | 1,521 | 1,852 | 3,536 | 299 | 1,039 | 1,998 | 1,986 | 1,978 |
| Q8 | 352 | 928 | 1,242 | 1,245 | 1,447 | 1,086 | 1,594 | 1,678 | 1,804 | 1,739 | 2,384 | 1,707 | 1,184 | 1,239 | 2,039 | 2,013 | 2,001 |
| Q9 | 734 | 1,315 | 1,516 | 1,602 | 1,837 | 1,976 | 2,326 | 2,620 | 2,741 | 3,939 | 5,338 | 3,799 | 3,830 | 2,389 | 2,939 | 2,944 | 2,881 |
| Q10 | 260 | 622 | 854 | 1,144 | 1,227 | 1,367 | 1,066 | 1,377 | 1,418 | 1,885 | 1,920 | 1,996 | 1,671 | 1,067 | 1,970 | 1,952 | 1,802 |
| Q11 | 23 | 85 | 118 | 225 | 254 | 167 | 128 | 229 | 247 | 324 | 327 | 490 | 129 | 212 | 248 | 267 | 245 |
| Q12 | 152 | 310 | 585 | 592 | 599 | 704 | 599 | 656 | 756 | 1,172 | 1,158 | 805 | 895 | 432 | 1,204 | 1,115 | 291 |
| Q13 | 428 | 685 | 739 | 1,096 | 1,165 | 1,119 | 1,285 | 2,040 | 2,068 | 2,263 | 2,178 | 1,893 | 1,964 | 1,739 | 1,623 | 1,630 | 1,805 |
| Q14 | 88 | 510 | 739 | 812 | 880 | 655 | 972 | 1,030 | 1,118 | 902 | 959 | 970 | 1,070 | 832 | 1,348 | 1,365 | 1,394 |
| Q15 | 103 | 527 | 741 | 717 | 857 | 1,278 | 963 | 982 | 1,033 | 2,010 | 2,330 | 2,009 | 471 | 752 | 2,958 | 2,947 | 2,854 |
| Q16 | 79 | 121 | 134 | 154 | 153 | 201 | 195 | 228 | 246 | 336 | 363 | 277 | 318 | 287 | 256 | 256 | 249 |
| Q17 | 75 | 519 | 788 | 1,183 | 1,325 | 1,100 | 916 | 1,395 | 1,733 | 1,721 | 1,992 | 4,734 | 181 | 1,083 | 2,230 | 2,034 | 951 |
| Q18 | 147 | 321 | 491 | 841 | 912 | 1,354 | 1,854 | 1,823 | 2,250 | 3,480 | 3,717 | 9,493 | 1,479 | 2,090 | 2,520 | 2,443 | 2,230 |
| Q19 | 96 | 547 | 743 | 790 | 911 | 805 | 1,119 | 1,126 | 1,112 | 1,794 | 2,217 | 2,232 | 238 | 981 | 1,867 | 1,762 | 2,002 |
| Q20 | 113 | 632 | 841 | 900 | 1,002 | 832 | 1,195 | 1,217 | 1,221 | 1,391 | 1,536 | 2,753 | 239 | 1,150 | 2,432 | 2,231 | 1,612 |
| Q21 | 377 | 696 | 1,375 | 2,117 | 2,469 | 3,497 | 1,937 | 2,630 | 3,404 | 6,330 | 8,274 | 10,768 | 4,574 | 4,604 | 6,437 | 6,003 | 5,809 |
| Q22 | 60 | 134 | 175 | 196 | 240 | 158 | 198 | 373 | 304 | 410 | 401 | 339 | 257 | 365 | 250 | 249 | 202 |
