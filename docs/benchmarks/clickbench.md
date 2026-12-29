# ClickBench on local Parquet

Warm and first-run latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.0 warm (2026-12-29) and 0ea162d1 on first runs (2026-12-27), run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)). [ZeroDuck](zeroduck.md), which runs on Linux only, has its own report.

## Warm runs

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.10.4, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.0** | **2.43&nbsp;s** | | |
| **iceblood 0.4.0, no data cache** | **4.11&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.79&nbsp;s | 1.00x (slower&nbsp;on&nbsp;20) | 0.64x (slower&nbsp;on&nbsp;31) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.57&nbsp;s | 1.55x (slower&nbsp;on&nbsp;9) | 1.00x (slower&nbsp;on&nbsp;19) |
| ClickHouse 26.12.10.4, `clickhouse-local` | 5.44&nbsp;s | 3.10x (slower&nbsp;on&nbsp;0) | 2.01x (slower&nbsp;on&nbsp;1) |
| Quixote 0.6.0, SQL | 6.31&nbsp;s | 2.63x (slower&nbsp;on&nbsp;1) | 1.70x (slower&nbsp;on&nbsp;1) |
| Quixote 0.6.0, SQL, PyPI package | 6.54&nbsp;s | 2.69x (slower&nbsp;on&nbsp;1) | 1.74x (slower&nbsp;on&nbsp;1) |
| Lakeserve 0.2.1, no data cache | 7.19&nbsp;s | 3.87x (slower&nbsp;on&nbsp;0) | 2.51x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 7.23&nbsp;s | 3.88x (slower&nbsp;on&nbsp;0) | 2.52x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 9.10&nbsp;s | 3.67x (slower&nbsp;on&nbsp;0) | 2.37x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.66&nbsp;s | 3.75x (slower&nbsp;on&nbsp;2) | 2.43x (slower&nbsp;on&nbsp;2) |
| DataFusion 56.0.0, filter pushdown and reordering | 9.73&nbsp;s | 3.76x (slower&nbsp;on&nbsp;2) | 2.44x (slower&nbsp;on&nbsp;2) |
| DuckDB 2.0.1, metadata cache | 10.74&nbsp;s | 4.25x (slower&nbsp;on&nbsp;0) | 2.75x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.86&nbsp;s | 4.72x (slower&nbsp;on&nbsp;0) | 3.06x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.77&nbsp;s | 4.00x (slower&nbsp;on&nbsp;2) | 2.59x (slower&nbsp;on&nbsp;2) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Against Pivot**, the two are level on the geometric mean, 1.00x both with the data caches and without decompressed pages in either. iceblood's total is 13% and 10% lower.
- **Short queries** raise the geometric mean against `clickhouse-local`, which takes about 20 ms for the shortest ones. On the 28 queries for which it takes at least 30 ms, iceblood's speedup is 2.50x, and 1.44x without the data cache.

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| ClickHouse, `clickhouse-local` | none | Q35 by less than 5 ms |
| Quixote, SQL | Q6 by less than 5 ms | Q6 by less than 5 ms |
| Quixote, SQL, PyPI package | Q6 by less than 5 ms | Q6 by less than 5 ms |
| blood_sql | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | Q6, Q0 by less than 5 ms | Q6, Q0 by less than 5 ms |
| DataFusion, filter pushdown and reordering | Q6, Q0 by less than 5 ms | Q6, Q0 by less than 5 ms |
| DataFusion | Q6, Q0 by less than 5 ms | Q6, Q0 by less than 5 ms |
| Pivot | Q28 (430 ms vs. 404 ms), Q14 (77 ms vs. 52 ms), Q12 (61 ms vs. 47 ms), Q30 (59 ms vs. 49 ms), Q39 (16 ms vs. 8 ms), 15 by less than 5 ms | 31, see the per-query times |
| Pivot, no decompressed pages | 9 by less than 5 ms | Q34 (467 ms vs. 380 ms), Q33 (455 ms vs. 389 ms), Q14 (101 ms vs. 77 ms), Q12 (84 ms vs. 66 ms), Q39 (20 ms vs. 12 ms), 14 by less than 5 ms |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |

## First runs

Each query runs in a new process, or on a new server for Lakeserve, with the files in the OS page cache. The times include registering the tables, not starting the process. iceblood is main at 0ea162d1, an earlier build than the one above.

Versions: iceblood 0ea162d1, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0ea162d1** | **4.87&nbsp;s** | | |
| **iceblood 0ea162d1, no data cache** | **4.87&nbsp;s** | | |
| ClickHouse 26.12.2.9, `clickhouse-local` | 6.00&nbsp;s | 1.66x (slower&nbsp;on&nbsp;5) | 1.67x (slower&nbsp;on&nbsp;4) |
| Quixote 0.5.1 (aed2abd9), SQL | 7.18&nbsp;s | 1.39x (slower&nbsp;on&nbsp;8) | 1.39x (slower&nbsp;on&nbsp;8) |
| Lakeserve 0.2.1 | 8.37&nbsp;s | 2.42x (slower&nbsp;on&nbsp;0) | 2.43x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 8.38&nbsp;s | 2.42x (slower&nbsp;on&nbsp;0) | 2.42x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.90&nbsp;s | 2.31x (slower&nbsp;on&nbsp;0) | 2.32x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 10.18&nbsp;s | 2.49x (slower&nbsp;on&nbsp;0) | 2.50x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 10.77&nbsp;s | 2.08x (slower&nbsp;on&nbsp;0) | 2.09x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.81&nbsp;s | 2.12x (slower&nbsp;on&nbsp;0) | 2.13x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.76&nbsp;s | 2.49x (slower&nbsp;on&nbsp;0) | 2.49x (slower&nbsp;on&nbsp;0) |

- **iceblood is slower than Quixote on 8 queries**, Q37, Q38, Q0, Q42, Q41, Q27, Q40 and Q39, by about 3 ms or less, and than `clickhouse-local` on 5: Q32 (319 ms vs. 252 ms), Q28 (649 ms vs. 637 ms), Q13, Q35 and Q33. It is faster than the other engines on all 43.
- **The data cache** makes no difference to a first run.
- **Pivot** isn't in this table. We have only measured first runs of our own macOS build. Three queries take it about 2 s there with its cache of decompressed pages and 0.5 s without, and its Linux release doesn't behave like that, so the numbers wouldn't be fair to it.

## Method

- **Session**: all warm rows are from one session on 2026-12-29 UTC: three rounds, the second in reverse order of the first and the third started a third of the way in. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. A query's time is the median of the three rounds' medians. `clickhouse-local` and blood_sql run each query in a process of its own; the other engines run all queries in one process.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. Pivot keeps them too, in a pool of up to 80% of the memory. The other engines read the files again from the OS page cache, Lakeserve apart, whose cache of decompressed pages makes no difference here. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the unmodified source of its 0.1.2 (5ea1eb68), without the profile-guided optimization of their releases, so it may be slower than an official build; it reads files with ordinary calls instead of io_uring. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Quixote**: built from source (61c1107c) with `-O2`, and the package its authors publish on PyPI. The README shows the faster one. It has no hand-written plans for ClickBench.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Q28** calls Pivot's own `REGEXP_JIT_REPLACE`, as in its authors' ClickBench entry. In Lakeserve a dot in a pattern doesn't match a carriage return, as in Spark and Java, so 5 of the 100 million rows fall into other groups; its answer is checked against DuckDB's under that rule.
- **Plans**: every engine starts from SQL text.
- **Resolution**: the times of `clickhouse-local` are in whole milliseconds, which matters for the shortest queries.
- **blood_sql** runs with `SET blood_sql.map_files = false`; by default it maps the files, which is slower on macOS.
- **First runs**: three rounds with three first runs of each query; the tables show the median of the nine. They were measured on 2026-12-26 and 27 with the versions named above their table; the settings are the same, except that Quixote was built from its main branch (aed2abd9).

### Spread between rounds

Total of the per-query medians in each round, warm:

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.10.4, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 2.43&nbsp;s | 2.43&nbsp;s | 2.44&nbsp;s |
| iceblood, no data cache | 4.15&nbsp;s | 4.14&nbsp;s | 4.06&nbsp;s |
| ClickHouse, `clickhouse-local` | 5.45&nbsp;s | 5.49&nbsp;s | 5.38&nbsp;s |
| Quixote, SQL | 6.32&nbsp;s | 6.32&nbsp;s | 6.29&nbsp;s |
| Quixote, SQL, PyPI package | 6.52&nbsp;s | 6.55&nbsp;s | 6.57&nbsp;s |
| blood_sql | 9.11&nbsp;s | 9.11&nbsp;s | 9.09&nbsp;s |
| DuckDB, metadata cache | 10.84&nbsp;s | 10.68&nbsp;s | 10.75&nbsp;s |
| DuckDB | 10.86&nbsp;s | 10.87&nbsp;s | 10.91&nbsp;s |
| DataFusion, filter pushdown | 9.65&nbsp;s | 9.72&nbsp;s | 9.62&nbsp;s |
| DataFusion, filter pushdown and reordering | 9.70&nbsp;s | 9.78&nbsp;s | 9.75&nbsp;s |
| DataFusion | 11.76&nbsp;s | 11.82&nbsp;s | 11.72&nbsp;s |
| Pivot | 2.81&nbsp;s | 2.80&nbsp;s | 2.82&nbsp;s |
| Pivot, no decompressed pages | 4.56&nbsp;s | 4.60&nbsp;s | 4.59&nbsp;s |
| Lakeserve | 7.20&nbsp;s | 7.25&nbsp;s | 7.25&nbsp;s |
| Lakeserve, no data cache | 7.22&nbsp;s | 7.20&nbsp;s | 7.20&nbsp;s |

Totals differ by at most 2.0% between rounds.

## Setup

Warm runs:

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 0.4.0 (fed70725) | `--without join-cache`, otherwise defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.2 (5ea1eb68), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.10.4, `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | 0.6.0, from source (61c1107c) and from PyPI (`quixote-engine`) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults, 18 target partitions. Filter pushdown: `pushdown_filters` and a metadata cache of 4 GB, a row of Quixote's suite. Filter pushdown and reordering: `pushdown_filters` and `reorder_filters`, as in DataFusion's own ClickBench runs (`clickbench_pushdown`) |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

### Warm

Medians of the three rounds' medians, ms:

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.10.4, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, clickhouse-local | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.7 | 0.6 | 22.0 | 2.2 | 2.2 | 2.2 | 1.0 | 10.2 | 0.5 | 0.5 | 0.5 | 0.2 | 0.2 | 5.4 | 5.4 |
| Q1 | 3.4 | 2.9 | 21.0 | 10.0 | 10.0 | 11.8 | 13.2 | 15.2 | 7.4 | 7.5 | 7.3 | 3.7 | 5.2 | 13.2 | 13.0 |
| Q2 | 6.8 | 8.3 | 26.0 | 16.1 | 16.3 | 72.1 | 30.3 | 32.9 | 18.8 | 18.7 | 18.7 | 6.6 | 11.1 | 24.6 | 24.3 |
| Q3 | 6.4 | 11.7 | 29.0 | 31.1 | 31.4 | 41.0 | 30.9 | 33.1 | 20.0 | 19.9 | 20.0 | 6.5 | 12.0 | 26.5 | 26.1 |
| Q4 | 25.0 | 31.0 | 37.0 | 70.9 | 68.7 | 116 | 108 | 109 | 167 | 169 | 167 | 64.9 | 69.5 | 82.1 | 81.8 |
| Q5 | 58.9 | 80.4 | 81.0 | 154 | 157 | 209 | 157 | 159 | 163 | 162 | 162 | 84.2 | 105 | 142 | 141 |
| Q6 | 1.4 | 1.4 | 20.0 | 1.0 | 0.9 | 2.3 | 15.1 | 17.1 | 0.5 | 0.5 | 0.5 | 3.5 | 0.9 | 5.4 | 5.5 |
| Q7 | 4.1 | 3.7 | 22.0 | 10.3 | 10.1 | 12.6 | 12.8 | 14.9 | 9.5 | 9.6 | 8.2 | 4.2 | 5.3 | 14.5 | 14.3 |
| Q8 | 62.6 | 72.6 | 112 | 109 | 107 | 166 | 145 | 147 | 212 | 212 | 211 | 83.5 | 85.1 | 186 | 185 |
| Q9 | 87.4 | 101 | 151 | 150 | 148 | 305 | 209 | 210 | 263 | 264 | 263 | 125 | 138 | 236 | 233 |
| Q10 | 15.8 | 22.5 | 37.0 | 58.7 | 59.5 | 47.7 | 47.5 | 48.9 | 54.6 | 54.7 | 38.8 | 20.5 | 29.6 | 69.2 | 69.3 |
| Q11 | 19.2 | 25.9 | 45.0 | 61.7 | 59.7 | 53.9 | 56.0 | 57.9 | 59.5 | 59.9 | 45.7 | 25.8 | 33.2 | 74.6 | 73.9 |
| Q12 | 61.2 | 84.4 | 94.0 | 124 | 127 | 210 | 159 | 162 | 168 | 170 | 159 | 47.2 | 66.1 | 139 | 140 |
| Q13 | 82.6 | 114 | 119 | 243 | 245 | 324 | 264 | 267 | 260 | 259 | 244 | 124 | 152 | 218 | 218 |
| Q14 | 76.8 | 101 | 119 | 143 | 148 | 199 | 174 | 178 | 173 | 173 | 163 | 52.3 | 77.2 | 158 | 159 |
| Q15 | 34.1 | 40.1 | 44.0 | 116 | 114 | 161 | 137 | 137 | 197 | 192 | 190 | 48.8 | 53.2 | 105 | 105 |
| Q16 | 116 | 145 | 185 | 279 | 282 | 421 | 325 | 329 | 379 | 373 | 381 | 113 | 143 | 249 | 248 |
| Q17 | 8.8 | 13.3 | 25.0 | 28.2 | 28.3 | 37.3 | 261 | 262 | 377 | 375 | 380 | 108 | 138 | 37.1 | 37.0 |
| Q18 | 203 | 256 | 271 | 483 | 486 | 756 | 553 | 557 | 760 | 769 | 785 | 291 | 348 | 439 | 440 |
| Q19 | 3.5 | 5.2 | 20.0 | 19.1 | 19.3 | 23.4 | 10.9 | 13.1 | 17.4 | 17.3 | 16.1 | 1.5 | 2.9 | 21.0 | 21.1 |
| Q20 | 42.5 | 192 | 315 | 230 | 255 | 293 | 416 | 422 | 333 | 334 | 333 | 52.6 | 207 | 280 | 281 |
| Q21 | 51.7 | 221 | 360 | 267 | 298 | 296 | 391 | 403 | 343 | 351 | 334 | 57.5 | 238 | 287 | 286 |
| Q22 | 68.8 | 266 | 489 | 328 | 359 | 346 | 598 | 618 | 440 | 489 | 602 | 112 | 424 | 462 | 457 |
| Q23 | 12.4 | 31.7 | 76.0 | 35.7 | 37.5 | 61.7 | 154 | 159 | 72.5 | 59.4 | 2,001 | 13.0 | 33.5 | 150 | 145 |
| Q24 | 4.2 | 9.8 | 31.0 | 14.5 | 15.0 | 29.0 | 41.8 | 45.1 | 22.8 | 23.8 | 23.7 | 2.7 | 8.7 | 30.0 | 30.1 |
| Q25 | 12.8 | 36.3 | 97.0 | 60.2 | 64.2 | 72.4 | 94.8 | 94.2 | 62.8 | 64.0 | 63.9 | 12.5 | 36.6 | 58.9 | 59.6 |
| Q26 | 4.3 | 10.2 | 30.0 | 14.1 | 15.2 | 29.1 | 41.8 | 44.2 | 24.5 | 24.9 | 23.7 | 3.1 | 9.0 | 36.9 | 35.8 |
| Q27 | 59.8 | 218 | 303 | 244 | 269 | 358 | 355 | 365 | 327 | 318 | 314 | 56.8 | 222 | 267 | 269 |
| Q28 | 430 | 542 | 589 | 738 | 763 | 1,107 | 3,078 | 3,036 | 1,331 | 1,353 | 1,395 | 404 | 580 | 703 | 714 |
| Q29 | 8.4 | 10.3 | 28.0 | 15.4 | 15.5 | 46.0 | 26.1 | 28.3 | 21.7 | 21.6 | 21.9 | 4.9 | 8.9 | 31.7 | 31.5 |
| Q30 | 58.8 | 92.1 | 126 | 128 | 132 | 187 | 204 | 210 | 170 | 172 | 180 | 49.0 | 88.3 | 154 | 157 |
| Q31 | 58.1 | 99.9 | 144 | 149 | 155 | 194 | 239 | 247 | 170 | 171 | 179 | 70.3 | 109 | 163 | 165 |
| Q32 | 221 | 244 | 246 | 337 | 337 | 646 | 554 | 558 | 690 | 691 | 682 | 228 | 269 | 555 | 515 |
| Q33 | 217 | 455 | 485 | 718 | 742 | 1,019 | 761 | 764 | 984 | 975 | 973 | 221 | 389 | 755 | 753 |
| Q34 | 215 | 467 | 484 | 736 | 767 | 1,034 | 793 | 806 | 965 | 985 | 988 | 216 | 380 | 768 | 771 |
| Q35 | 41.6 | 45.5 | 43.0 | 103 | 103 | 133 | 128 | 134 | 188 | 184 | 183 | 49.7 | 56.0 | 97.0 | 99.6 |
| Q36 | 8.1 | 9.3 | 21.0 | 18.5 | 19.2 | 15.5 | 33.4 | 34.7 | 45.5 | 46.7 | 50.0 | 4.6 | 6.6 | 33.2 | 33.6 |
| Q37 | 4.7 | 5.3 | 12.0 | 7.9 | 8.0 | 9.0 | 18.5 | 20.5 | 20.0 | 20.1 | 18.9 | 2.7 | 3.5 | 23.4 | 23.1 |
| Q38 | 3.6 | 6.1 | 17.0 | 8.1 | 8.6 | 9.3 | 19.5 | 20.9 | 25.8 | 27.0 | 28.4 | 2.0 | 4.1 | 25.4 | 25.3 |
| Q39 | 16.1 | 20.4 | 38.0 | 35.3 | 35.9 | 29.1 | 58.5 | 59.5 | 84.6 | 86.3 | 93.6 | 8.4 | 12.4 | 59.3 | 59.0 |
| Q40 | 3.4 | 4.6 | 10.0 | 6.3 | 6.3 | 6.4 | 8.9 | 11.0 | 9.8 | 9.6 | 8.9 | 1.5 | 1.7 | 14.9 | 14.9 |
| Q41 | 3.3 | 4.2 | 9.0 | 5.4 | 5.2 | 6.0 | 8.8 | 10.6 | 9.2 | 9.6 | 8.3 | 1.3 | 1.7 | 14.4 | 14.8 |
| Q42 | 2.9 | 3.8 | 7.0 | 4.4 | 4.5 | 5.4 | 9.4 | 11.4 | 8.5 | 8.7 | 8.1 | 2.6 | 2.7 | 15.0 | 15.1 |

### First runs

Medians of nine first runs, ms:

Versions: iceblood 0ea162d1, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 6.4 | 6.4 | 30.0 | 5.1 | 24.3 | 12.8 | 14.6 | 16.2 | 17.0 | 27.3 | 27.2 |
| Q1 | 11.7 | 11.3 | 28.0 | 13.8 | 34.5 | 19.2 | 20.0 | 23.0 | 23.5 | 36.1 | 35.9 |
| Q2 | 17.4 | 16.9 | 35.0 | 20.2 | 94.1 | 36.5 | 37.3 | 33.4 | 34.6 | 47.3 | 46.5 |
| Q3 | 18.9 | 18.5 | 37.0 | 37.5 | 63.0 | 36.9 | 37.6 | 35.3 | 36.4 | 52.1 | 51.7 |
| Q4 | 38.7 | 38.7 | 47.0 | 87.2 | 139 | 118 | 117 | 186 | 187 | 127 | 126 |
| Q5 | 90.7 | 90.4 | 93.0 | 206 | 239 | 172 | 171 | 181 | 180 | 178 | 179 |
| Q6 | 7.1 | 7.3 | 24.0 | 15.0 | 24.2 | 21.6 | 23.0 | 16.4 | 17.1 | 27.4 | 27.4 |
| Q7 | 12.4 | 12.0 | 29.0 | 14.3 | 34.9 | 19.4 | 20.2 | 24.6 | 24.3 | 36.7 | 36.7 |
| Q8 | 81.3 | 81.4 | 126 | 120 | 191 | 156 | 156 | 221 | 221 | 216 | 214 |
| Q9 | 110 | 111 | 167 | 158 | 343 | 225 | 229 | 274 | 277 | 262 | 264 |
| Q10 | 31.6 | 31.4 | 47.0 | 71.7 | 70.9 | 56.5 | 56.5 | 69.5 | 55.1 | 95.2 | 96.2 |
| Q11 | 35.8 | 35.6 | 53.0 | 79.1 | 76.7 | 65.6 | 66.5 | 75.3 | 61.0 | 100 | 100 |
| Q12 | 105 | 105 | 108 | 146 | 238 | 176 | 176 | 186 | 184 | 183 | 183 |
| Q13 | 136 | 136 | 131 | 284 | 358 | 285 | 286 | 274 | 261 | 265 | 265 |
| Q14 | 124 | 124 | 132 | 173 | 230 | 193 | 192 | 190 | 179 | 190 | 191 |
| Q15 | 50.1 | 49.1 | 55.0 | 144 | 187 | 148 | 151 | 206 | 210 | 146 | 146 |
| Q16 | 159 | 161 | 200 | 343 | 465 | 356 | 354 | 394 | 391 | 294 | 294 |
| Q17 | 18.9 | 18.2 | 34.0 | 33.8 | 59.3 | 287 | 288 | 386 | 388 | 63.4 | 62.4 |
| Q18 | 274 | 272 | 293 | 572 | 825 | 619 | 618 | 756 | 756 | 489 | 491 |
| Q19 | 12.4 | 12.2 | 27.0 | 25.2 | 45.4 | 16.5 | 17.5 | 32.0 | 32.4 | 46.6 | 46.5 |
| Q20 | 220 | 221 | 326 | 225 | 311 | 415 | 418 | 323 | 327 | 292 | 295 |
| Q21 | 248 | 252 | 369 | 269 | 317 | 390 | 394 | 346 | 329 | 299 | 300 |
| Q22 | 293 | 291 | 501 | 326 | 361 | 592 | 599 | 480 | 579 | 478 | 479 |
| Q23 | 38.0 | 37.9 | 84.0 | 40.6 | 94.8 | 168 | 168 | 74.4 | 1,877 | 177 | 176 |
| Q24 | 14.3 | 14.8 | 37.0 | 18.9 | 51.8 | 45.8 | 47.0 | 39.3 | 39.8 | 57.3 | 58.0 |
| Q25 | 44.0 | 44.4 | 105 | 62.1 | 94.0 | 98.4 | 100 | 75.8 | 77.2 | 81.6 | 81.4 |
| Q26 | 14.9 | 15.1 | 37.0 | 19.1 | 50.9 | 47.9 | 48.4 | 41.5 | 39.3 | 63.7 | 64.1 |
| Q27 | 238 | 239 | 307 | 237 | 366 | 353 | 356 | 323 | 298 | 273 | 273 |
| Q28 | 649 | 652 | 637 | 901 | 1,095 | 2,687 | 2,669 | 1,239 | 1,239 | 683 | 685 |
| Q29 | 18.9 | 19.7 | 36.0 | 19.1 | 66.9 | 32.6 | 33.4 | 34.5 | 36.2 | 51.9 | 51.9 |
| Q30 | 123 | 122 | 131 | 137 | 213 | 201 | 205 | 178 | 183 | 176 | 176 |
| Q31 | 140 | 140 | 150 | 171 | 218 | 241 | 243 | 181 | 186 | 206 | 205 |
| Q32 | 319 | 319 | 252 | 486 | 707 | 590 | 595 | 651 | 652 | 588 | 590 |
| Q33 | 505 | 501 | 503 | 748 | 1,054 | 774 | 781 | 923 | 925 | 792 | 796 |
| Q34 | 496 | 493 | 512 | 744 | 1,043 | 799 | 800 | 914 | 921 | 799 | 798 |
| Q35 | 53.8 | 54.6 | 52.0 | 121 | 158 | 127 | 129 | 193 | 196 | 125 | 125 |
| Q36 | 18.9 | 18.8 | 44.0 | 19.5 | 37.8 | 36.4 | 36.7 | 58.7 | 62.0 | 56.7 | 56.2 |
| Q37 | 14.8 | 14.9 | 34.0 | 11.7 | 31.5 | 22.8 | 23.7 | 35.0 | 34.2 | 44.8 | 44.7 |
| Q38 | 13.2 | 13.1 | 39.0 | 11.6 | 32.1 | 23.6 | 24.1 | 41.0 | 44.1 | 47.2 | 47.3 |
| Q39 | 36.9 | 36.2 | 55.0 | 36.7 | 52.8 | 62.5 | 62.1 | 97.3 | 103 | 80.6 | 80.1 |
| Q40 | 10.0 | 9.6 | 32.0 | 9.4 | 29.2 | 14.5 | 15.0 | 25.1 | 24.9 | 37.2 | 37.0 |
| Q41 | 9.4 | 9.2 | 31.0 | 8.6 | 28.3 | 14.2 | 15.0 | 24.8 | 24.9 | 36.6 | 36.6 |
| Q42 | 9.0 | 8.9 | 29.0 | 7.7 | 28.1 | 14.6 | 15.4 | 24.2 | 24.4 | 37.5 | 37.2 |
