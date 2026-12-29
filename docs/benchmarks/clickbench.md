# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.0, 2026-12-29, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)).

## Results

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.0** | **2.43&nbsp;s** | | |
| **iceblood 0.4.0, no data cache** | **4.11&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.79&nbsp;s | 1.00x (slower&nbsp;on&nbsp;20) | 0.64x (slower&nbsp;on&nbsp;31) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.57&nbsp;s | 1.55x (slower&nbsp;on&nbsp;9) | 1.00x (slower&nbsp;on&nbsp;19) |
| ClickHouse 26.12.11.7, server | 5.09&nbsp;s | 2.53x (slower&nbsp;on&nbsp;1) | 1.64x (slower&nbsp;on&nbsp;6) |
| ClickHouse 26.12.11.7, `clickhouse-local` | 5.38&nbsp;s | 3.08x (slower&nbsp;on&nbsp;0) | 1.99x (slower&nbsp;on&nbsp;3) |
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

- **Short queries** raise the geometric mean against ClickHouse. On the 24 queries for which its server takes at least 30 ms, iceblood's speedup is 2.20x, and 1.26x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 28 queries for which it takes at least 30 ms, it is 2.48x and 1.43x.

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| ClickHouse, server | Q35 by less than 5 ms | Q35 (45 ms vs. 38 ms), Q32 (244 ms vs. 237 ms), Q13, Q5, Q4, Q15 by less than 5 ms |
| ClickHouse, `clickhouse-local` | none | Q32, Q35, Q5 by less than 5 ms |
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

## Method

- **Session**: all rows except ClickHouse's are from one session on 2026-12-29 UTC: three rounds, the second in reverse order of the first and the third started a third of the way in. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. A query's time is the median of the three rounds' medians. blood_sql runs each query in a process of its own; the other engines run all queries in one process.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. Pivot keeps them too, in a pool of up to 80% of the memory. The other engines read the files again from the OS page cache, Lakeserve apart, whose cache of decompressed pages makes no difference here. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the unmodified source of its 0.1.2 (5ea1eb68), without the profile-guided optimization of their releases, so it may be slower than an official build; it reads files with ordinary calls instead of io_uring. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Quixote**: built from source (61c1107c) with `-O2`, and the package its authors publish on PyPI. The README shows the faster one. It has no hand-written plans for ClickBench.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Q28** calls Pivot's own `REGEXP_JIT_REPLACE`, as in its authors' ClickBench entry. In Lakeserve a dot in a pattern doesn't match a carriage return, as in Spark and Java, so 5 of the 100 million rows fall into other groups; its answer is checked against DuckDB's under that rule.
- **ClickHouse** was measured apart from the other rows, later the same day (15:41 to 16:01 UTC; the others 06:53 to 09:37), because 26.12.11.7 was released during their session; the cooldown, file reload and answer checks are the same. `clickhouse-local` runs each query in a process of its own, and its times are in whole milliseconds, which matters for the shortest queries. The server isn't a row of Quixote's suite; we run it with the suite's harness and SQL, the settings of `clickhouse-local`, otherwise its defaults, and a fresh state folder in each round. One server process runs all 43 queries, and its times are its own, from `system.query_log`.
- **Plans**: every engine starts from SQL text.
- **blood_sql** runs with `SET blood_sql.map_files = false`; by default it maps the files, which is slower on macOS.

### Spread between rounds

Total of the per-query medians in each round, warm:

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 2.43&nbsp;s | 2.43&nbsp;s | 2.44&nbsp;s |
| iceblood, no data cache | 4.15&nbsp;s | 4.14&nbsp;s | 4.06&nbsp;s |
| ClickHouse, server | 5.10&nbsp;s | 5.10&nbsp;s | 5.11&nbsp;s |
| ClickHouse, `clickhouse-local` | 5.37&nbsp;s | 5.40&nbsp;s | 5.39&nbsp;s |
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

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 0.4.0 (fed70725) | `--without join-cache`, otherwise defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.2 (5ea1eb68), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.11.7, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | 0.6.0, from source (61c1107c) and from PyPI (`quixote-engine`) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults, 18 target partitions. Filter pushdown: `pushdown_filters` and a metadata cache of 4 GB, a row of Quixote's suite. Filter pushdown and reordering: `pushdown_filters` and `reorder_filters`, as in DataFusion's own ClickBench runs (`clickbench_pushdown`) |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

Medians of the three rounds' medians, ms:

Versions: iceblood 0.4.0, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.7 | 0.6 | 11.9 | 22.0 | 2.2 | 2.2 | 2.2 | 1.0 | 10.2 | 0.5 | 0.5 | 0.5 | 0.2 | 0.2 | 5.4 | 5.4 |
| Q1 | 3.4 | 2.9 | 9.9 | 22.0 | 10.0 | 10.0 | 11.8 | 13.2 | 15.2 | 7.4 | 7.5 | 7.3 | 3.7 | 5.2 | 13.2 | 13.0 |
| Q2 | 6.8 | 8.3 | 17.7 | 27.0 | 16.1 | 16.3 | 72.1 | 30.3 | 32.9 | 18.8 | 18.7 | 18.7 | 6.6 | 11.1 | 24.6 | 24.3 |
| Q3 | 6.4 | 11.7 | 21.3 | 28.0 | 31.1 | 31.4 | 41.0 | 30.9 | 33.1 | 20.0 | 19.9 | 20.0 | 6.5 | 12.0 | 26.5 | 26.1 |
| Q4 | 25.0 | 31.0 | 29.4 | 37.0 | 70.9 | 68.7 | 116 | 108 | 109 | 167 | 169 | 167 | 64.9 | 69.5 | 82.1 | 81.8 |
| Q5 | 58.9 | 80.4 | 77.0 | 80.0 | 154 | 157 | 209 | 157 | 159 | 163 | 162 | 162 | 84.2 | 105 | 142 | 141 |
| Q6 | 1.4 | 1.4 | 7.7 | 20.0 | 1.0 | 0.9 | 2.3 | 15.1 | 17.1 | 0.5 | 0.5 | 0.5 | 3.5 | 0.9 | 5.4 | 5.5 |
| Q7 | 4.1 | 3.7 | 10.1 | 21.0 | 10.3 | 10.1 | 12.6 | 12.8 | 14.9 | 9.5 | 9.6 | 8.2 | 4.2 | 5.3 | 14.5 | 14.3 |
| Q8 | 62.6 | 72.6 | 107 | 110 | 109 | 107 | 166 | 145 | 147 | 212 | 212 | 211 | 83.5 | 85.1 | 186 | 185 |
| Q9 | 87.4 | 101 | 131 | 149 | 150 | 148 | 305 | 209 | 210 | 263 | 264 | 263 | 125 | 138 | 236 | 233 |
| Q10 | 15.8 | 22.5 | 31.9 | 38.0 | 58.7 | 59.5 | 47.7 | 47.5 | 48.9 | 54.6 | 54.7 | 38.8 | 20.5 | 29.6 | 69.2 | 69.3 |
| Q11 | 19.2 | 25.9 | 38.4 | 44.0 | 61.7 | 59.7 | 53.9 | 56.0 | 57.9 | 59.5 | 59.9 | 45.7 | 25.8 | 33.2 | 74.6 | 73.9 |
| Q12 | 61.2 | 84.4 | 90.5 | 96.0 | 124 | 127 | 210 | 159 | 162 | 168 | 170 | 159 | 47.2 | 66.1 | 139 | 140 |
| Q13 | 82.6 | 114 | 111 | 117 | 243 | 245 | 324 | 264 | 267 | 260 | 259 | 244 | 124 | 152 | 218 | 218 |
| Q14 | 76.8 | 101 | 114 | 119 | 143 | 148 | 199 | 174 | 178 | 173 | 173 | 163 | 52.3 | 77.2 | 158 | 159 |
| Q15 | 34.1 | 40.1 | 39.2 | 44.0 | 116 | 114 | 161 | 137 | 137 | 197 | 192 | 190 | 48.8 | 53.2 | 105 | 105 |
| Q16 | 116 | 145 | 180 | 184 | 279 | 282 | 421 | 325 | 329 | 379 | 373 | 381 | 113 | 143 | 249 | 248 |
| Q17 | 8.8 | 13.3 | 14.6 | 24.0 | 28.2 | 28.3 | 37.3 | 261 | 262 | 377 | 375 | 380 | 108 | 138 | 37.1 | 37.0 |
| Q18 | 203 | 256 | 265 | 267 | 483 | 486 | 756 | 553 | 557 | 760 | 769 | 785 | 291 | 348 | 439 | 440 |
| Q19 | 3.5 | 5.2 | 9.7 | 20.0 | 19.1 | 19.3 | 23.4 | 10.9 | 13.1 | 17.4 | 17.3 | 16.1 | 1.5 | 2.9 | 21.0 | 21.1 |
| Q20 | 42.5 | 192 | 304 | 313 | 230 | 255 | 293 | 416 | 422 | 333 | 334 | 333 | 52.6 | 207 | 280 | 281 |
| Q21 | 51.7 | 221 | 347 | 356 | 267 | 298 | 296 | 391 | 403 | 343 | 351 | 334 | 57.5 | 238 | 287 | 286 |
| Q22 | 68.8 | 266 | 473 | 484 | 328 | 359 | 346 | 598 | 618 | 440 | 489 | 602 | 112 | 424 | 462 | 457 |
| Q23 | 12.4 | 31.7 | 66.1 | 74.0 | 35.7 | 37.5 | 61.7 | 154 | 159 | 72.5 | 59.4 | 2,001 | 13.0 | 33.5 | 150 | 145 |
| Q24 | 4.2 | 9.8 | 21.9 | 30.0 | 14.5 | 15.0 | 29.0 | 41.8 | 45.1 | 22.8 | 23.8 | 23.7 | 2.7 | 8.7 | 30.0 | 30.1 |
| Q25 | 12.8 | 36.3 | 92.1 | 95.0 | 60.2 | 64.2 | 72.4 | 94.8 | 94.2 | 62.8 | 64.0 | 63.9 | 12.5 | 36.6 | 58.9 | 59.6 |
| Q26 | 4.3 | 10.2 | 22.5 | 30.0 | 14.1 | 15.2 | 29.1 | 41.8 | 44.2 | 24.5 | 24.9 | 23.7 | 3.1 | 9.0 | 36.9 | 35.8 |
| Q27 | 59.8 | 218 | 288 | 296 | 244 | 269 | 358 | 355 | 365 | 327 | 318 | 314 | 56.8 | 222 | 267 | 269 |
| Q28 | 430 | 542 | 566 | 582 | 738 | 763 | 1,107 | 3,078 | 3,036 | 1,331 | 1,353 | 1,395 | 404 | 580 | 703 | 714 |
| Q29 | 8.4 | 10.3 | 20.6 | 28.0 | 15.4 | 15.5 | 46.0 | 26.1 | 28.3 | 21.7 | 21.6 | 21.9 | 4.9 | 8.9 | 31.7 | 31.5 |
| Q30 | 58.8 | 92.1 | 119 | 126 | 128 | 132 | 187 | 204 | 210 | 170 | 172 | 180 | 49.0 | 88.3 | 154 | 157 |
| Q31 | 58.1 | 99.9 | 132 | 143 | 149 | 155 | 194 | 239 | 247 | 170 | 171 | 179 | 70.3 | 109 | 163 | 165 |
| Q32 | 221 | 244 | 237 | 241 | 337 | 337 | 646 | 554 | 558 | 690 | 691 | 682 | 228 | 269 | 555 | 515 |
| Q33 | 217 | 455 | 475 | 471 | 718 | 742 | 1,019 | 761 | 764 | 984 | 975 | 973 | 221 | 389 | 755 | 753 |
| Q34 | 215 | 467 | 478 | 492 | 736 | 767 | 1,034 | 793 | 806 | 965 | 985 | 988 | 216 | 380 | 768 | 771 |
| Q35 | 41.6 | 45.5 | 37.9 | 44.0 | 103 | 103 | 133 | 128 | 134 | 188 | 184 | 183 | 49.7 | 56.0 | 97.0 | 99.6 |
| Q36 | 8.1 | 9.3 | 20.0 | 21.0 | 18.5 | 19.2 | 15.5 | 33.4 | 34.7 | 45.5 | 46.7 | 50.0 | 4.6 | 6.6 | 33.2 | 33.6 |
| Q37 | 4.7 | 5.3 | 11.1 | 12.0 | 7.9 | 8.0 | 9.0 | 18.5 | 20.5 | 20.0 | 20.1 | 18.9 | 2.7 | 3.5 | 23.4 | 23.1 |
| Q38 | 3.6 | 6.1 | 15.2 | 17.0 | 8.1 | 8.6 | 9.3 | 19.5 | 20.9 | 25.8 | 27.0 | 28.4 | 2.0 | 4.1 | 25.4 | 25.3 |
| Q39 | 16.1 | 20.4 | 27.2 | 35.0 | 35.3 | 35.9 | 29.1 | 58.5 | 59.5 | 84.6 | 86.3 | 93.6 | 8.4 | 12.4 | 59.3 | 59.0 |
| Q40 | 3.4 | 4.6 | 8.6 | 10.0 | 6.3 | 6.3 | 6.4 | 8.9 | 11.0 | 9.8 | 9.6 | 8.9 | 1.5 | 1.7 | 14.9 | 14.9 |
| Q41 | 3.3 | 4.2 | 8.0 | 9.0 | 5.4 | 5.2 | 6.0 | 8.8 | 10.6 | 9.2 | 9.6 | 8.3 | 1.3 | 1.7 | 14.4 | 14.8 |
| Q42 | 2.9 | 3.8 | 6.2 | 7.0 | 4.4 | 4.5 | 5.4 | 9.4 | 11.4 | 8.5 | 8.7 | 8.1 | 2.6 | 2.7 | 15.0 | 15.1 |
