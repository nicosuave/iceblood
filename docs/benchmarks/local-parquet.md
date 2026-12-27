# TPC-H SF100 on local Parquet

Warm and first-run latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 6bc7bb15 warm and 0ea162d1 on first runs, 2026-12-27, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (600 million lineitem rows, 24.3 GB); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine. [Pivot](https://github.com/pivotlake/pivot) was measured at [SF10](tpch-sf10-local.md) only.

## Warm runs

Versions: iceblood 6bc7bb15, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 6bc7bb15** | **7.85&nbsp;s** | | |
| **iceblood 6bc7bb15, no data cache** | **11.97&nbsp;s** | | |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 15.89&nbsp;s | 1.98x (slower&nbsp;on&nbsp;0) | 1.33x (slower&nbsp;on&nbsp;0) |
| Quixote 0.5.1 (aed2abd9), SQL | 18.25&nbsp;s | 2.28x (slower&nbsp;on&nbsp;0) | 1.53x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 21.56&nbsp;s | 2.57x (slower&nbsp;on&nbsp;0) | 1.72x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 23.39&nbsp;s | 2.73x (slower&nbsp;on&nbsp;0) | 1.83x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 25.64&nbsp;s | 3.14x (slower&nbsp;on&nbsp;0) | 2.11x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 27.88&nbsp;s | 3.41x (slower&nbsp;on&nbsp;0) | 2.29x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 34.22&nbsp;s | 4.02x (slower&nbsp;on&nbsp;0) | 2.70x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 34.95&nbsp;s | 4.08x (slower&nbsp;on&nbsp;0) | 2.74x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 39.64&nbsp;s | 4.52x (slower&nbsp;on&nbsp;0) | 3.04x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 49.73&nbsp;s | 4.94x (slower&nbsp;on&nbsp;0) | 3.32x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 32.88&nbsp;s | 3.68x (slower&nbsp;on&nbsp;1) | 2.47x (slower&nbsp;on&nbsp;1) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 22 queries on which iceblood is slower.
- **iceblood is faster than every other engine on all 22 queries**, with its data cache and without. Only the last row beats it, on Q12. Without the cache, the closest are Q20 (697 ms vs. 724 ms) against blood_sql, Q16 (131 ms vs. 144 ms) against Quixote's hand-written plans, and Q22 (163 ms vs. 180 ms) against Polars'.
- **Lakeserve, keeps join tables**, is the last row because it isn't comparable: it keeps the hash tables of joins between runs, so a repeated query skips building them. It is faster on Q12 (298 ms vs. 273 ms). Its authors publish their results with this setting, but with its condition cache on, which is off here.

## First runs

Each query runs in a new process, or on a new server for Lakeserve, with the files in the OS page cache. The times include registering the tables, not starting the process. iceblood is main at 0ea162d1, a build shortly before that of the warm runs.

Versions: iceblood 0ea162d1, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0ea162d1** | **13.86&nbsp;s** | | |
| **iceblood 0ea162d1, no data cache** | **13.74&nbsp;s** | | |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 15.52&nbsp;s | 1.10x (slower&nbsp;on&nbsp;2) | 1.11x (slower&nbsp;on&nbsp;2) |
| Quixote 0.5.1 (aed2abd9), SQL | 18.25&nbsp;s | 1.31x (slower&nbsp;on&nbsp;1) | 1.32x (slower&nbsp;on&nbsp;1) |
| Polars 2.2.0, hand-written plans | 22.99&nbsp;s | 1.54x (slower&nbsp;on&nbsp;0) | 1.55x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 23.76&nbsp;s | 1.62x (slower&nbsp;on&nbsp;1) | 1.63x (slower&nbsp;on&nbsp;1) |
| DuckDB 2.0.1, metadata cache | 27.65&nbsp;s | 1.95x (slower&nbsp;on&nbsp;0) | 1.97x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 29.67&nbsp;s | 2.09x (slower&nbsp;on&nbsp;0) | 2.11x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 32.53&nbsp;s | 2.25x (slower&nbsp;on&nbsp;0) | 2.26x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 32.54&nbsp;s | 2.24x (slower&nbsp;on&nbsp;0) | 2.26x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 39.04&nbsp;s | 2.61x (slower&nbsp;on&nbsp;0) | 2.63x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 48.01&nbsp;s | 2.82x (slower&nbsp;on&nbsp;0) | 2.84x (slower&nbsp;on&nbsp;0) |

- **iceblood is slower than Quixote's hand-written plans** on Q22 (183 ms vs. 167 ms) and Q4 (400 ms vs. 394 ms), than Quixote's SQL on Q4 (400 ms vs. 372 ms), and than blood_sql on Q22, by 2 ms. It is faster than the other engines on all 22 queries.
- **The data cache** doesn't help a first run: the total is 1% lower without it.
- **Lakeserve** is a server, asked over a local connection. Its reuse of results and its condition cache are off; see [Methodology](methodology.md#local-parquet-laptop).

## Method

- **Rounds**: three, with the engine order forward, reversed and rotated. Before every engine the laptop cools down to about 45 °C, because an engine that starts on a cool laptop is otherwise favored.
- **File reload**: before every engine in every round, the Parquet files are dropped from memory and read again in order. Where macOS keeps their pages otherwise changes scan times; see [Methodology](methodology.md#local-parquet-laptop).
- **Runs**: each engine runs all queries in one process per round, blood_sql each query in its own; each query once untimed and then three times timed. Query times are medians of the nine timed runs.
- **Files**: written by DuckDB 2.0.1 with ZSTD, 65,536 rows per row group, and no page index.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. Lakeserve keeps decompressed pages too, which makes no difference here. The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text and go through their planners.
- **blood_sql**: its author runs it on Linux ARM64 only; the macOS build leaves out two glibc calls (`mallopt`) that macOS lacks. It runs with `map_files = false`. With its defaults it maps the files, which is much slower on macOS: 41.5 s in total in an earlier session.
- **Lakeserve** ran in the hours before the other engines, with DuckDB as the control: its totals agree within 0.5%.
- **DataFusion**: its own benchmarks have no filter pushdown row for TPC-H; it is our addition.
- **First runs**: three rounds with three first runs of each query; the tables show the median of the nine. iceblood ran on 2026-12-27, the other engines on the 26th and 27th, with DuckDB as the control in both sessions: its totals agree within 0.4%. Totals differ by 3.8% between rounds for DataFusion and at most 1.3% for the others. In an earlier run at SF10 on this laptop, iceblood 2bb1fd09 was slower than Quixote on the first run (0.77x to 0.82x with opened scans), see [Quixote on local Parquet](quixote.md).

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 6bc7bb15, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 8.01&nbsp;s | 7.79&nbsp;s | 7.80&nbsp;s |
| iceblood, no data cache | 11.94&nbsp;s | 11.96&nbsp;s | 12.07&nbsp;s |
| Quixote, hand-written plans | 15.94&nbsp;s | 15.70&nbsp;s | 16.14&nbsp;s |
| Quixote, SQL | 18.20&nbsp;s | 18.24&nbsp;s | 18.33&nbsp;s |
| blood_sql | 21.42&nbsp;s | 21.84&nbsp;s | 21.47&nbsp;s |
| Polars, hand-written plans | 23.65&nbsp;s | 23.11&nbsp;s | 23.43&nbsp;s |
| DuckDB, metadata cache | 25.87&nbsp;s | 25.59&nbsp;s | 25.63&nbsp;s |
| DuckDB | 28.24&nbsp;s | 27.84&nbsp;s | 27.70&nbsp;s |
| DataFusion, filter pushdown | 39.37&nbsp;s | 39.74&nbsp;s | 39.51&nbsp;s |
| DataFusion | 49.47&nbsp;s | 49.47&nbsp;s | 50.72&nbsp;s |
| Lakeserve | 35.27&nbsp;s | 34.75&nbsp;s | 34.78&nbsp;s |
| Lakeserve, no data cache | 34.86&nbsp;s | 34.64&nbsp;s | 34.44&nbsp;s |
| Lakeserve, keeps join tables | 32.69&nbsp;s | 32.92&nbsp;s | 32.99&nbsp;s |

Totals differ by at most 2.9% between rounds. Single queries can differ more: the largest gaps are 44% on Q22 (Lakeserve without its data cache) and 30% on Q22 (DuckDB).

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | main, 6bc7bb15 | Defaults; `--cache-memory 0` without the data cache |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache; `lakeserve.reuse.rows=false` instead of no reuse in the row that keeps join tables |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| Polars | 2.2.0 | Hand-written plans |
| DataFusion | 56.0.0 | Defaults; the filter pushdown row sets `pushdown_filters` and `reorder_filters` |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

macOS 27.2.1.

## Per-query latency

### Warm

Medians of nine runs, ms:

Versions: iceblood 6bc7bb15, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 548 | 653 | 787 | 788 | 1,036 | 2,062 | 1,019 | 1,095 | 1,617 | 1,689 | 1,504 | 1,499 | 1,505 |
| Q2 | 46 | 98 | 138 | 202 | 200 | 145 | 213 | 222 | 358 | 418 | 227 | 226 | 225 |
| Q3 | 342 | 595 | 702 | 698 | 946 | 1,102 | 1,051 | 1,149 | 1,456 | 1,313 | 1,301 | 1,296 | 1,295 |
| Q4 | 210 | 255 | 376 | 350 | 754 | 583 | 593 | 684 | 857 | 640 | 854 | 849 | 839 |
| Q5 | 490 | 742 | 875 | 946 | 1,211 | 1,320 | 1,327 | 1,431 | 1,561 | 2,205 | 1,599 | 1,583 | 1,561 |
| Q6 | 176 | 310 | 452 | 448 | 399 | 557 | 567 | 654 | 870 | 544 | 906 | 888 | 890 |
| Q7 | 355 | 787 | 973 | 1,001 | 929 | 1,303 | 1,317 | 1,372 | 1,826 | 3,525 | 2,017 | 2,006 | 1,983 |
| Q8 | 519 | 1,000 | 1,265 | 1,247 | 1,092 | 1,646 | 1,698 | 1,854 | 2,368 | 1,699 | 2,041 | 2,029 | 2,002 |
| Q9 | 866 | 1,346 | 1,563 | 1,677 | 1,999 | 2,401 | 2,659 | 2,819 | 5,310 | 3,808 | 3,056 | 3,013 | 2,980 |
| Q10 | 408 | 665 | 867 | 1,153 | 1,384 | 1,076 | 1,399 | 1,457 | 1,863 | 1,924 | 1,896 | 1,894 | 1,742 |
| Q11 | 85 | 90 | 122 | 229 | 168 | 131 | 230 | 256 | 313 | 484 | 264 | 263 | 259 |
| Q12 | 298 | 364 | 587 | 596 | 711 | 609 | 664 | 778 | 1,087 | 775 | 1,055 | 1,053 | 273 |
| Q13 | 621 | 686 | 818 | 1,104 | 1,132 | 1,312 | 2,052 | 2,123 | 2,215 | 2,011 | 1,477 | 1,474 | 1,694 |
| Q14 | 376 | 572 | 873 | 804 | 659 | 997 | 1,036 | 1,151 | 929 | 1,024 | 1,195 | 1,186 | 1,237 |
| Q15 | 351 | 593 | 774 | 723 | 1,283 | 977 | 991 | 1,021 | 2,042 | 1,945 | 2,376 | 2,367 | 2,685 |
| Q16 | 126 | 131 | 144 | 159 | 196 | 195 | 244 | 243 | 317 | 269 | 269 | 268 | 276 |
| Q17 | 298 | 548 | 811 | 1,197 | 1,116 | 859 | 1,389 | 1,618 | 1,724 | 4,236 | 2,019 | 2,003 | 1,068 |
| Q18 | 295 | 365 | 500 | 857 | 1,382 | 1,706 | 1,839 | 2,050 | 3,031 | 8,495 | 2,159 | 1,905 | 2,176 |
| Q19 | 249 | 586 | 766 | 801 | 795 | 993 | 1,187 | 1,216 | 1,758 | 1,476 | 1,510 | 1,515 | 1,467 |
| Q20 | 473 | 697 | 862 | 890 | 724 | 1,085 | 1,282 | 1,214 | 1,451 | 2,128 | 1,908 | 1,832 | 1,767 |
| Q21 | 556 | 727 | 1,458 | 2,177 | 3,261 | 2,154 | 2,571 | 3,098 | 6,300 | 8,782 | 5,064 | 4,824 | 4,755 |
| Q22 | 157 | 163 | 182 | 199 | 187 | 180 | 316 | 371 | 386 | 347 | 253 | 249 | 204 |

### First runs

Medians of nine first runs, ms:

Versions: iceblood 0ea162d1, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 784 | 772 | 828 | 853 | 1,271 | 2,339 | 1,232 | 1,315 | 1,927 | 2,050 | 1,630 | 1,617 |
| Q2 | 128 | 128 | 150 | 217 | 232 | 157 | 245 | 254 | 390 | 435 | 257 | 256 |
| Q3 | 712 | 703 | 726 | 756 | 1,140 | 1,170 | 1,249 | 1,358 | 1,652 | 1,463 | 1,398 | 1,400 |
| Q4 | 400 | 397 | 394 | 372 | 864 | 606 | 714 | 816 | 969 | 736 | 905 | 907 |
| Q5 | 901 | 896 | 904 | 1,010 | 1,345 | 1,280 | 1,483 | 1,593 | 1,714 | 2,340 | 1,624 | 1,623 |
| Q6 | 395 | 392 | 452 | 452 | 493 | 560 | 655 | 743 | 990 | 641 | 893 | 887 |
| Q7 | 945 | 938 | 971 | 1,040 | 1,070 | 1,265 | 1,440 | 1,544 | 1,889 | 3,655 | 2,003 | 1,988 |
| Q8 | 1,162 | 1,149 | 1,227 | 1,252 | 1,276 | 1,573 | 1,848 | 1,969 | 2,392 | 1,781 | 1,984 | 1,997 |
| Q9 | 1,508 | 1,495 | 1,562 | 1,656 | 2,370 | 2,288 | 2,779 | 2,878 | 5,304 | 3,952 | 2,997 | 2,993 |
| Q10 | 768 | 776 | 862 | 1,131 | 1,458 | 1,080 | 1,508 | 1,618 | 1,930 | 1,985 | 1,889 | 1,935 |
| Q11 | 110 | 109 | 115 | 211 | 172 | 127 | 247 | 245 | 307 | 501 | 238 | 230 |
| Q12 | 453 | 458 | 566 | 591 | 763 | 583 | 794 | 862 | 1,150 | 821 | 1,010 | 1,006 |
| Q13 | 707 | 702 | 781 | 1,064 | 1,167 | 1,273 | 2,111 | 2,053 | 2,111 | 1,846 | 1,425 | 1,424 |
| Q14 | 640 | 621 | 792 | 771 | 760 | 935 | 1,140 | 1,204 | 1,050 | 904 | 1,117 | 1,122 |
| Q15 | 644 | 638 | 690 | 727 | 1,382 | 927 | 998 | 1,113 | 2,043 | 1,795 | 2,309 | 2,313 |
| Q16 | 155 | 155 | 156 | 173 | 213 | 203 | 252 | 261 | 305 | 286 | 270 | 265 |
| Q17 | 603 | 601 | 786 | 1,172 | 1,132 | 870 | 1,451 | 1,650 | 1,539 | 4,217 | 1,923 | 1,932 |
| Q18 | 453 | 446 | 469 | 825 | 1,544 | 1,663 | 1,978 | 2,192 | 2,871 | 6,771 | 1,858 | 1,865 |
| Q19 | 644 | 638 | 714 | 771 | 907 | 933 | 1,151 | 1,249 | 1,580 | 1,478 | 1,515 | 1,526 |
| Q20 | 766 | 751 | 818 | 877 | 777 | 1,012 | 1,245 | 1,344 | 1,255 | 1,499 | 1,448 | 1,452 |
| Q21 | 796 | 788 | 1,387 | 2,132 | 3,246 | 1,957 | 2,768 | 3,043 | 5,270 | 8,515 | 3,563 | 3,538 |
| Q22 | 183 | 183 | 167 | 200 | 181 | 185 | 363 | 369 | 401 | 334 | 268 | 268 |
