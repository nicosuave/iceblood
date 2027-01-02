# TPC-H SF100 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.2, 2026-12-30, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (22 queries, 600 million lineitem rows, 24.3 GB); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine.

## Results

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **4.27&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **11.00&nbsp;s** | | |
| Quixote 0.7.2, hand-written plans | 15.06&nbsp;s | 4.07x (slower&nbsp;on&nbsp;0) | 1.39x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL, PyPI package | 17.19&nbsp;s | 4.65x (slower&nbsp;on&nbsp;0) | 1.59x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL | 17.61&nbsp;s | 4.76x (slower&nbsp;on&nbsp;0) | 1.63x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build | 21.59&nbsp;s | 4.04x (slower&nbsp;on&nbsp;0) | 1.38x (slower&nbsp;on&nbsp;9) |
| blood_sql 0.1.0 (adf9c346) | 21.67&nbsp;s | 5.55x (slower&nbsp;on&nbsp;0) | 1.89x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 23.15&nbsp;s | 5.90x (slower&nbsp;on&nbsp;0) | 2.01x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 23.66&nbsp;s | 5.98x (slower&nbsp;on&nbsp;0) | 2.04x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 26.27&nbsp;s | 6.97x (slower&nbsp;on&nbsp;0) | 2.38x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 28.55&nbsp;s | 7.46x (slower&nbsp;on&nbsp;0) | 2.55x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 33.77&nbsp;s | 8.71x (slower&nbsp;on&nbsp;0) | 2.97x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 34.37&nbsp;s | 8.81x (slower&nbsp;on&nbsp;0) | 3.01x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 37.01&nbsp;s | 9.37x (slower&nbsp;on&nbsp;0) | 3.19x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 42.97&nbsp;s | 10.52x (slower&nbsp;on&nbsp;0) | 3.59x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 54.12&nbsp;s | 11.41x (slower&nbsp;on&nbsp;0) | 3.89x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 33.41&nbsp;s | 8.00x (slower&nbsp;on&nbsp;0) | 2.73x (slower&nbsp;on&nbsp;1) |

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
| Pivot | none | Q7 (709 ms vs. 303 ms), Q19 (545 ms vs. 249 ms), Q20 (631 ms vs. 384 ms), Q5 (704 ms vs. 547 ms), Q6 (258 ms vs. 106 ms), Q17 (503 ms vs. 354 ms), Q3 (533 ms vs. 400 ms), Q15 (527 ms vs. 418 ms), Q2 (91 ms vs. 45 ms) |
| Pivot, no decompressed pages | none | none |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |
| Lakeserve, keeps join tables | none | Q12 (304 ms vs. 264 ms) |

## First run

Each query in a new process, with the files in the operating system's page cache. In every engine the time includes opening the tables:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2, no data cache** | **12.72&nbsp;s** | | |
| **iceblood 0.4.2** | **12.72&nbsp;s** | | |
| Quixote 0.7.2, hand-written plans | 14.83&nbsp;s | 1.17x (slower&nbsp;on&nbsp;1) | 1.17x (slower&nbsp;on&nbsp;1) |
| Quixote 0.7.2, SQL | 17.60&nbsp;s | 1.40x (slower&nbsp;on&nbsp;0) | 1.40x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 22.91&nbsp;s | 1.70x (slower&nbsp;on&nbsp;0) | 1.70x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 23.54&nbsp;s | 1.75x (slower&nbsp;on&nbsp;0) | 1.76x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 27.30&nbsp;s | 2.13x (slower&nbsp;on&nbsp;0) | 2.14x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 28.72&nbsp;s | 2.13x (slower&nbsp;on&nbsp;0) | 2.14x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 29.58&nbsp;s | 2.31x (slower&nbsp;on&nbsp;0) | 2.31x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 33.08&nbsp;s | 2.53x (slower&nbsp;on&nbsp;0) | 2.53x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 33.69&nbsp;s | 2.54x (slower&nbsp;on&nbsp;0) | 2.54x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 34.72&nbsp;s | 2.66x (slower&nbsp;on&nbsp;0) | 2.67x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build | 35.70&nbsp;s | 2.59x (slower&nbsp;on&nbsp;0) | 2.60x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 39.79&nbsp;s | 2.95x (slower&nbsp;on&nbsp;0) | 2.96x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 46.14&nbsp;s | 3.06x (slower&nbsp;on&nbsp;0) | 3.07x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 33.27&nbsp;s | 2.54x (slower&nbsp;on&nbsp;0) | 2.55x (slower&nbsp;on&nbsp;0) |

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| Quixote, hand-written plans | Q13 (749 ms vs. 698 ms) | Q13 (759 ms vs. 698 ms) |
| Quixote, SQL | none | none |
| blood_sql | none | none |
| Polars, hand-written plans | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | none | none |
| DataFusion, filter pushdown and reordering | none | none |
| DataFusion | none | none |
| Pivot | none | none |
| Pivot, no decompressed pages | none | none |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |
| Lakeserve, keeps join tables | none | none |

- **Runs**: three per query and round, each in a new process; a query's time is the median of the rounds' medians. The engines, their settings, the cooldown and the answer checks are those of the warm runs. Quixote's PyPI package isn't measured here.
- **Data cache**: it can't help a first run, and iceblood's two rows are within 1% of each other.
- **Sessions**: iceblood and Pivot took turns on 2026-12-30, 15:47 to 17:43 UTC, then the other engines from 23:06 to 02:41 UTC. Quixote 0.7.2 was measured on 2026-12-31, 10:00 to 11:05 UTC, with Pivot without decompressed pages beside it as the check: it was 3.0% faster than the day before by the geometric mean.

Total of the per-query medians in each round:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 | Round 4 |
|---|---:|---:|---:|---:|
| iceblood | 12.72&nbsp;s | 12.83&nbsp;s | 12.66&nbsp;s | |
| iceblood, no data cache | 12.58&nbsp;s | 12.83&nbsp;s | 12.67&nbsp;s | |
| Quixote, hand-written plans | 14.69&nbsp;s | 14.85&nbsp;s | 14.87&nbsp;s | |
| Quixote, SQL | 17.61&nbsp;s | 17.57&nbsp;s | 17.54&nbsp;s | |
| blood_sql | 22.91&nbsp;s | 25.14&nbsp;s | 23.84&nbsp;s | 23.34&nbsp;s |
| Polars, hand-written plans | 22.94&nbsp;s | 22.92&nbsp;s | 22.84&nbsp;s | |
| DuckDB, metadata cache | 27.31&nbsp;s | 26.53&nbsp;s | 27.72&nbsp;s | |
| DuckDB | 29.40&nbsp;s | 29.58&nbsp;s | 29.72&nbsp;s | |
| DataFusion, filter pushdown | 34.84&nbsp;s | 35.56&nbsp;s | 33.92&nbsp;s | |
| DataFusion, filter pushdown and reordering | 38.30&nbsp;s | 42.38&nbsp;s | 39.89&nbsp;s | 39.81&nbsp;s |
| DataFusion | 47.56&nbsp;s | 44.46&nbsp;s | 46.45&nbsp;s | 46.55&nbsp;s |
| Pivot | 35.81&nbsp;s | 37.34&nbsp;s | 35.97&nbsp;s | |
| Pivot, no decompressed pages | 28.86&nbsp;s | 29.09&nbsp;s | 28.62&nbsp;s | |
| Lakeserve | 32.60&nbsp;s | 34.43&nbsp;s | 33.04&nbsp;s | 33.25&nbsp;s |
| Lakeserve, no data cache | 32.01&nbsp;s | 34.59&nbsp;s | 36.57&nbsp;s | 32.86&nbsp;s |
| Lakeserve, keeps join tables | 33.41&nbsp;s | 33.73&nbsp;s | 32.94&nbsp;s | |

Five rows differed by more than 5% and got a fourth round: blood_sql, DataFusion with its defaults, DataFusion with pushdown and reordering, Lakeserve, and Lakeserve without its data cache. Over four rounds they vary by 6% to 14%, for a reason we do not know: every run started at 44 to 46 °C, and no thermal throttling was logged. The other rows' totals differ by at most 4.8% between rounds, iceblood's by 2.0%.

Medians of the rounds' medians, ms:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 741 | 746 | 766 | 785 | 1,231 | 2,313 | 1,230 | 1,301 | 1,829 | 1,945 | 2,009 | 1,637 | 1,681 | 1,631 | 1,635 | 1,641 |
| Q2 | 119 | 121 | 142 | 198 | 225 | 155 | 240 | 254 | 394 | 397 | 449 | 165 | 230 | 263 | 254 | 255 |
| Q3 | 645 | 668 | 714 | 729 | 1,093 | 1,164 | 1,217 | 1,315 | 1,343 | 1,671 | 1,411 | 1,719 | 1,159 | 1,399 | 1,410 | 1,409 |
| Q4 | 315 | 308 | 384 | 375 | 882 | 596 | 718 | 811 | 840 | 999 | 723 | 926 | 757 | 929 | 917 | 927 |
| Q5 | 847 | 837 | 883 | 967 | 1,315 | 1,284 | 1,498 | 1,604 | 1,620 | 1,745 | 2,299 | 2,235 | 1,482 | 1,660 | 1,655 | 1,659 |
| Q6 | 329 | 323 | 433 | 449 | 479 | 563 | 656 | 742 | 870 | 1,047 | 634 | 705 | 571 | 913 | 918 | 930 |
| Q7 | 858 | 856 | 947 | 980 | 1,047 | 1,265 | 1,431 | 1,523 | 1,620 | 1,933 | 3,592 | 2,372 | 1,286 | 2,014 | 2,008 | 2,038 |
| Q8 | 1,091 | 1,086 | 1,197 | 1,214 | 1,243 | 1,576 | 1,831 | 1,950 | 1,759 | 2,467 | 1,732 | 3,163 | 1,612 | 2,029 | 2,027 | 2,034 |
| Q9 | 1,441 | 1,439 | 1,511 | 1,607 | 2,328 | 2,280 | 2,767 | 2,864 | 3,915 | 5,347 | 3,816 | 4,111 | 4,570 | 3,014 | 3,034 | 3,017 |
| Q10 | 703 | 716 | 842 | 1,106 | 1,507 | 1,068 | 1,493 | 1,628 | 1,824 | 2,007 | 1,948 | 2,001 | 1,217 | 1,960 | 1,946 | 1,941 |
| Q11 | 100 | 100 | 110 | 210 | 152 | 128 | 244 | 245 | 295 | 305 | 473 | 173 | 230 | 237 | 235 | 244 |
| Q12 | 385 | 384 | 550 | 579 | 738 | 584 | 778 | 867 | 1,133 | 1,231 | 825 | 1,002 | 655 | 1,040 | 1,044 | 1,097 |
| Q13 | 749 | 759 | 698 | 1,017 | 1,149 | 1,282 | 2,084 | 2,051 | 2,084 | 2,131 | 1,833 | 1,926 | 1,779 | 1,423 | 1,419 | 1,429 |
| Q14 | 569 | 576 | 658 | 753 | 748 | 934 | 1,070 | 1,200 | 958 | 985 | 939 | 1,451 | 1,148 | 1,133 | 1,126 | 1,174 |
| Q15 | 578 | 566 | 655 | 693 | 1,356 | 933 | 988 | 1,120 | 1,990 | 2,103 | 1,737 | 1,503 | 870 | 2,338 | 2,336 | 2,348 |
| Q16 | 134 | 132 | 147 | 160 | 213 | 202 | 250 | 260 | 313 | 311 | 275 | 312 | 320 | 272 | 268 | 271 |
| Q17 | 556 | 535 | 771 | 1,129 | 1,147 | 870 | 1,432 | 1,644 | 1,519 | 1,615 | 4,163 | 1,291 | 1,161 | 1,969 | 1,964 | 1,974 |
| Q18 | 382 | 372 | 461 | 815 | 1,552 | 1,660 | 1,950 | 2,162 | 3,009 | 2,927 | 6,515 | 2,161 | 2,110 | 1,872 | 1,874 | 1,914 |
| Q19 | 602 | 589 | 689 | 742 | 831 | 932 | 1,126 | 1,254 | 1,593 | 1,684 | 1,510 | 1,427 | 1,172 | 1,522 | 1,524 | 1,530 |
| Q20 | 670 | 698 | 793 | 852 | 760 | 990 | 1,212 | 1,343 | 1,136 | 1,269 | 1,512 | 1,636 | 1,066 | 1,481 | 1,568 | 1,480 |
| Q21 | 753 | 754 | 1,319 | 2,042 | 3,371 | 1,946 | 2,736 | 3,075 | 4,281 | 5,270 | 7,419 | 3,426 | 3,269 | 3,708 | 4,262 | 3,691 |
| Q22 | 155 | 155 | 162 | 197 | 173 | 184 | 354 | 362 | 396 | 405 | 329 | 362 | 371 | 272 | 266 | 268 |

## Method

As for [ClickBench](clickbench.md#method): three rounds with a different engine order in each and a cooled laptop, and a fourth for the rows whose totals differed by more than 5%, each query once untimed and three times timed per round. A query's time is the median of the rounds' medians.

- **Sessions**: iceblood and Pivot took turns on 2026-12-30 (14:28 to 15:45 UTC), then the other engines (20:02 to 23:04). Quixote's 0.7.2 came out the next day and was measured then (09:13 to 09:59). Pivot without decompressed pages, which ran beside it as a check, was 2.9% faster than the day before by the geometric mean, within the 5% we allow here; the table shows its times from 2026-12-30. On that day we had meant to keep the rows of 2026-12-29 for the engines without a new version, but Pivot's times, the check for that, were 6.7% higher than the day before (1.2% lower without decompressed pages), over that limit.
- **Data cache**: iceblood and Pivot keep decompressed pages in memory between queries. So does Lakeserve, but it makes no difference here. The other engines read the files again from the OS page cache.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: our macOS build of its 0.1.2, without profile-guided optimization, because its authors release it for Linux only. See [ClickBench](clickbench.md#method).
- **Quixote**: its SQL row is built from source; the second one is the package its authors publish on PyPI, 2% faster here by the total. The [summary](README.md) shows the first.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 | Round 4 |
|---|---:|---:|---:|---:|
| iceblood | 4.30&nbsp;s | 4.22&nbsp;s | 4.31&nbsp;s | |
| iceblood, no data cache | 11.06&nbsp;s | 10.99&nbsp;s | 11.09&nbsp;s | |
| Quixote, hand-written plans | 15.29&nbsp;s | 15.00&nbsp;s | 15.04&nbsp;s | |
| Quixote, SQL | 17.37&nbsp;s | 17.62&nbsp;s | 17.72&nbsp;s | |
| Quixote, SQL, PyPI package | 17.17&nbsp;s | 17.18&nbsp;s | 17.25&nbsp;s | |
| blood_sql | 22.07&nbsp;s | 21.52&nbsp;s | 21.58&nbsp;s | |
| Polars, hand-written plans | 23.37&nbsp;s | 23.22&nbsp;s | 23.11&nbsp;s | |
| DuckDB, metadata cache | 26.64&nbsp;s | 26.13&nbsp;s | 26.00&nbsp;s | |
| DuckDB | 28.67&nbsp;s | 28.07&nbsp;s | 28.57&nbsp;s | |
| DataFusion, filter pushdown | 37.23&nbsp;s | 35.81&nbsp;s | 37.02&nbsp;s | |
| DataFusion, filter pushdown and reordering | 41.39&nbsp;s | 42.07&nbsp;s | 44.25&nbsp;s | 43.46&nbsp;s |
| DataFusion | 55.02&nbsp;s | 50.27&nbsp;s | 54.80&nbsp;s | 54.32&nbsp;s |
| Pivot | 19.89&nbsp;s | 21.38&nbsp;s | 23.61&nbsp;s | 22.76&nbsp;s |
| Pivot, no decompressed pages | 22.71&nbsp;s | 23.49&nbsp;s | 24.15&nbsp;s | 23.92&nbsp;s |
| Lakeserve | 34.31&nbsp;s | 34.30&nbsp;s | 35.83&nbsp;s | |
| Lakeserve, no data cache | 33.71&nbsp;s | 33.82&nbsp;s | 33.83&nbsp;s | |
| Lakeserve, keeps join tables | 33.37&nbsp;s | 32.84&nbsp;s | 33.88&nbsp;s | |

Four rows differed by more than 5% and got a fourth round: Pivot's two, DataFusion with its defaults, and DataFusion with pushdown and reordering. Over four rounds they vary by 6% to 19%, Pivot with decompressed pages most, for a reason we do not know: every run started at 45 to 46 °C, and no thermal throttling was logged. The other rows' totals differ by at most 4.5% between rounds, iceblood's by 2.1%.

## Per-query latency

Medians of the rounds' medians, ms:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 431 | 633 | 736 | 732 | 726 | 1,041 | 2,075 | 1,034 | 1,110 | 1,613 | 1,662 | 1,719 | 948 | 1,229 | 1,515 | 1,509 | 1,505 |
| Q2 | 27 | 91 | 133 | 186 | 182 | 202 | 145 | 218 | 227 | 368 | 371 | 430 | 45 | 161 | 235 | 234 | 233 |
| Q3 | 201 | 533 | 687 | 684 | 681 | 945 | 1,105 | 1,075 | 1,171 | 1,239 | 1,513 | 1,345 | 400 | 821 | 1,313 | 1,312 | 1,307 |
| Q4 | 102 | 216 | 366 | 347 | 343 | 754 | 575 | 603 | 693 | 787 | 894 | 665 | 375 | 504 | 877 | 879 | 864 |
| Q5 | 189 | 704 | 846 | 896 | 883 | 1,211 | 1,311 | 1,347 | 1,456 | 1,566 | 1,620 | 2,259 | 547 | 1,198 | 1,613 | 1,598 | 1,594 |
| Q6 | 64 | 258 | 433 | 436 | 437 | 402 | 551 | 575 | 660 | 824 | 921 | 558 | 106 | 390 | 891 | 894 | 901 |
| Q7 | 198 | 709 | 938 | 954 | 929 | 924 | 1,282 | 1,334 | 1,370 | 1,549 | 1,894 | 3,599 | 303 | 1,023 | 2,005 | 1,994 | 2,013 |
| Q8 | 364 | 922 | 1,217 | 1,212 | 1,173 | 1,102 | 1,594 | 1,717 | 1,856 | 1,789 | 2,443 | 1,733 | 1,150 | 1,216 | 2,042 | 2,017 | 2,020 |
| Q9 | 694 | 1,252 | 1,499 | 1,578 | 1,553 | 1,998 | 2,340 | 2,680 | 2,836 | 3,993 | 5,387 | 3,869 | 3,828 | 2,349 | 2,967 | 2,941 | 2,917 |
| Q10 | 249 | 605 | 846 | 1,126 | 1,108 | 1,375 | 1,066 | 1,404 | 1,469 | 1,890 | 2,088 | 1,994 | 1,691 | 1,050 | 1,980 | 1,975 | 1,820 |
| Q11 | 23 | 85 | 117 | 222 | 216 | 167 | 130 | 234 | 259 | 327 | 361 | 504 | 144 | 215 | 273 | 266 | 259 |
| Q12 | 151 | 304 | 581 | 592 | 569 | 701 | 600 | 665 | 796 | 1,169 | 1,274 | 880 | 969 | 448 | 1,050 | 1,057 | 264 |
| Q13 | 453 | 703 | 723 | 1,067 | 1,051 | 1,124 | 1,287 | 2,077 | 2,156 | 2,298 | 2,354 | 2,085 | 2,037 | 1,781 | 1,455 | 1,455 | 1,693 |
| Q14 | 83 | 511 | 722 | 786 | 758 | 657 | 968 | 1,035 | 1,162 | 921 | 946 | 1,088 | 936 | 819 | 1,167 | 1,174 | 1,246 |
| Q15 | 100 | 527 | 725 | 692 | 686 | 1,273 | 962 | 988 | 1,028 | 2,036 | 2,420 | 2,120 | 418 | 752 | 2,670 | 2,508 | 2,713 |
| Q16 | 76 | 116 | 132 | 149 | 144 | 202 | 195 | 235 | 246 | 328 | 363 | 278 | 416 | 280 | 265 | 259 | 250 |
| Q17 | 76 | 503 | 786 | 1,156 | 1,120 | 1,104 | 854 | 1,414 | 1,633 | 1,693 | 1,933 | 4,989 | 354 | 1,059 | 1,972 | 1,994 | 960 |
| Q18 | 147 | 327 | 485 | 853 | 826 | 1,366 | 1,704 | 1,902 | 2,252 | 3,169 | 3,462 | 9,551 | 1,460 | 2,195 | 1,846 | 1,852 | 2,126 |
| Q19 | 94 | 545 | 730 | 770 | 735 | 795 | 1,090 | 1,205 | 1,134 | 1,840 | 2,054 | 1,890 | 249 | 939 | 1,854 | 1,658 | 1,917 |
| Q20 | 114 | 631 | 825 | 874 | 845 | 728 | 1,155 | 1,315 | 1,244 | 1,134 | 1,275 | 2,507 | 384 | 1,021 | 1,497 | 1,496 | 1,450 |
| Q21 | 372 | 686 | 1,365 | 2,103 | 2,046 | 3,432 | 1,968 | 2,855 | 3,482 | 6,092 | 7,354 | 9,726 | 4,595 | 3,818 | 4,624 | 4,439 | 5,159 |
| Q22 | 60 | 137 | 172 | 191 | 181 | 167 | 189 | 360 | 309 | 391 | 385 | 331 | 238 | 397 | 258 | 263 | 200 |
