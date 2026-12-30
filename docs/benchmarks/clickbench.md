# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.1, 2026-12-29, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)).

## Results

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.1** | **2.14&nbsp;s** | | |
| **iceblood 0.4.1, no data cache** | **3.89&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.79&nbsp;s | 1.28x (slower&nbsp;on&nbsp;13) | 0.75x (slower&nbsp;on&nbsp;30) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.57&nbsp;s | 1.98x (slower&nbsp;on&nbsp;3) | 1.16x (slower&nbsp;on&nbsp;13) |
| ClickHouse 26.12.11.7, server | 5.09&nbsp;s | 3.24x (slower&nbsp;on&nbsp;1) | 1.89x (slower&nbsp;on&nbsp;4) |
| ClickHouse 26.12.11.7, `clickhouse-local` | 5.38&nbsp;s | 3.94x (slower&nbsp;on&nbsp;0) | 2.31x (slower&nbsp;on&nbsp;2) |
| Quixote 0.6.0, SQL | 6.31&nbsp;s | 3.37x (slower&nbsp;on&nbsp;0) | 1.97x (slower&nbsp;on&nbsp;0) |
| Quixote 0.6.0, SQL, PyPI package | 6.54&nbsp;s | 3.44x (slower&nbsp;on&nbsp;0) | 2.01x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 7.19&nbsp;s | 4.96x (slower&nbsp;on&nbsp;0) | 2.90x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 7.23&nbsp;s | 4.98x (slower&nbsp;on&nbsp;0) | 2.91x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 9.10&nbsp;s | 4.69x (slower&nbsp;on&nbsp;0) | 2.75x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.66&nbsp;s | 4.80x (slower&nbsp;on&nbsp;0) | 2.81x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 9.73&nbsp;s | 4.82x (slower&nbsp;on&nbsp;0) | 2.82x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 10.74&nbsp;s | 5.45x (slower&nbsp;on&nbsp;0) | 3.19x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.86&nbsp;s | 6.05x (slower&nbsp;on&nbsp;0) | 3.54x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.77&nbsp;s | 5.12x (slower&nbsp;on&nbsp;0) | 2.99x (slower&nbsp;on&nbsp;0) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Against Pivot**, iceblood is 1.28x as fast with the data caches and 1.16x as fast without decompressed pages in either, and its total is 23% and 15% lower. With the caches it is slower on 13 queries, by less than 3 ms each.

- **Short queries** raise the geometric mean against ClickHouse. On the 24 queries for which its server takes at least 30 ms, iceblood's speedup is 2.49x, and 1.34x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 28 queries for which it takes at least 30 ms, it is 2.87x and 1.54x.

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| ClickHouse, server | Q35 by less than 5 ms | Q32 (246 ms vs. 237 ms), Q35 (45 ms vs. 38 ms), Q5, Q4 by less than 5 ms |
| ClickHouse, `clickhouse-local` | none | Q32 (246 ms vs. 241 ms), Q35 by less than 5 ms |
| Quixote, SQL | none | none |
| Quixote, SQL, PyPI package | none | none |
| blood_sql | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | none | none |
| DataFusion, filter pushdown and reordering | none | none |
| DataFusion | none | none |
| Pivot | 13 by less than 5 ms | 30, see the per-query times |
| Pivot, no decompressed pages | Q41, Q40, Q0 by less than 5 ms | Q34 (426 ms vs. 380 ms), Q33 (422 ms vs. 389 ms), Q14 (85 ms vs. 77 ms), Q12 (72 ms vs. 66 ms), 9 by less than 5 ms |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |

## Method

- **Session**: all rows except iceblood's and ClickHouse's are from one session on 2026-12-29 UTC: three rounds, the second in reverse order of the first and the third started a third of the way in. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **iceblood 0.4.1** was measured later the same day in three rounds of its own, 21:32 to 22:07 UTC, with Pivot beside it as a check: by the geometric mean, Pivot's times were 0.4% lower than in the first session, and 1.5% lower without decompressed pages. The table shows Pivot's times from the first session.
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

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 2.14&nbsp;s | 2.14&nbsp;s | 2.13&nbsp;s |
| iceblood, no data cache | 3.89&nbsp;s | 3.90&nbsp;s | 3.88&nbsp;s |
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

Totals differ by at most 1.5% between rounds.

## First run

Each query in a new process, with the files in the operating system's page cache. In every engine the time includes opening the table:

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.1, no data cache** | **4.37&nbsp;s** | | |
| **iceblood 0.4.1** | **4.38&nbsp;s** | | |
| ClickHouse 26.12.11.7, `clickhouse-local` | 6.03&nbsp;s | 1.83x (slower&nbsp;on&nbsp;2) | 1.85x (slower&nbsp;on&nbsp;2) |
| Quixote 0.6.0, SQL | 6.65&nbsp;s | 1.50x (slower&nbsp;on&nbsp;2) | 1.51x (slower&nbsp;on&nbsp;2) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 7.50&nbsp;s | 2.58x (slower&nbsp;on&nbsp;0) | 2.60x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 8.42&nbsp;s | 2.68x (slower&nbsp;on&nbsp;0) | 2.71x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 8.49&nbsp;s | 2.70x (slower&nbsp;on&nbsp;0) | 2.72x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 9.92&nbsp;s | 2.57x (slower&nbsp;on&nbsp;0) | 2.59x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.96&nbsp;s | 2.58x (slower&nbsp;on&nbsp;0) | 2.60x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 10.34&nbsp;s | 2.84x (slower&nbsp;on&nbsp;0) | 2.87x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 10.90&nbsp;s | 2.33x (slower&nbsp;on&nbsp;0) | 2.34x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.94&nbsp;s | 2.38x (slower&nbsp;on&nbsp;0) | 2.39x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build | 10.98&nbsp;s | 2.88x (slower&nbsp;on&nbsp;0) | 2.90x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.88&nbsp;s | 2.78x (slower&nbsp;on&nbsp;0) | 2.80x (slower&nbsp;on&nbsp;0) |

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| ClickHouse, `clickhouse-local` | Q32 (325 ms vs. 253 ms), Q35 by less than 5 ms | Q32 (322 ms vs. 253 ms), Q35 by less than 5 ms |
| Quixote, SQL | Q6, Q42 by less than 5 ms | Q6, Q42 by less than 5 ms |
| blood_sql | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | none | none |
| DataFusion, filter pushdown and reordering | none | none |
| DataFusion | none | none |
| Pivot | none | none |
| Pivot, no decompressed pages | none | none |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |

- **Runs**: three per query and round, each in a new process; a query's time is the median of the three rounds' medians. The engines, their settings, the cooldown and the answer checks are those of the warm runs. The ClickHouse server isn't measured here.
- **iceblood 0.4.1** was measured apart from the others on the same day, 22:06 to 23:30 UTC, with Pivot beside it as a check: without decompressed pages, Pivot's times were 0.9% higher than in the first session, by the geometric mean.
- **Pivot with decompressed pages** varies: 9.6 s, 10.6 s, 11.4 s and 12.4 s in its four rounds, and 12.5 s to 12.8 s beside iceblood 0.4.1, for a reason we do not know. The table shows the median of the first four. No other total differs by more than 2.7% between rounds.

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Query | iceblood | iceblood, no data cache | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 6.7 | 6.4 | 29.0 | 6.7 | 26.2 | 13.6 | 14.7 | 16.8 | 16.8 | 17.8 | 32.7 | 32.5 | 27.4 | 27.6 |
| Q1 | 9.8 | 9.8 | 28.0 | 14.9 | 37.2 | 19.7 | 20.9 | 24.1 | 24.0 | 24.8 | 49.5 | 46.7 | 36.1 | 36.1 |
| Q2 | 14.6 | 14.2 | 34.0 | 21.1 | 98.0 | 37.2 | 38.3 | 35.0 | 34.8 | 35.4 | 56.6 | 54.9 | 47.1 | 46.9 |
| Q3 | 18.8 | 18.7 | 36.0 | 37.8 | 66.0 | 37.3 | 38.5 | 36.2 | 36.1 | 37.6 | 59.9 | 58.5 | 52.3 | 52.9 |
| Q4 | 39.6 | 39.1 | 47.0 | 81.5 | 143 | 117 | 118 | 189 | 186 | 190 | 122 | 118 | 128 | 128 |
| Q5 | 87.6 | 87.1 | 91.0 | 173 | 245 | 173 | 173 | 182 | 181 | 182 | 169 | 164 | 179 | 180 |
| Q6 | 7.4 | 7.2 | 25.0 | 5.3 | 26.2 | 22.4 | 23.4 | 16.6 | 16.9 | 17.6 | 43.4 | 41.6 | 27.6 | 27.5 |
| Q7 | 10.7 | 10.4 | 29.0 | 15.1 | 37.5 | 19.8 | 21.3 | 25.5 | 25.5 | 25.2 | 50.1 | 49.7 | 36.7 | 37.2 |
| Q8 | 82.2 | 82.9 | 127 | 119 | 195 | 155 | 164 | 224 | 221 | 225 | 164 | 161 | 216 | 218 |
| Q9 | 105 | 104 | 167 | 161 | 341 | 225 | 232 | 276 | 274 | 278 | 237 | 221 | 266 | 269 |
| Q10 | 29.4 | 29.1 | 46.0 | 63.7 | 74.1 | 57.0 | 58.6 | 70.8 | 71.2 | 56.0 | 81.5 | 81.4 | 96.4 | 97.0 |
| Q11 | 33.5 | 32.6 | 52.0 | 67.5 | 78.5 | 66.5 | 67.8 | 76.9 | 76.4 | 61.7 | 88.6 | 86.2 | 102 | 101 |
| Q12 | 81.5 | 81.6 | 107 | 139 | 241 | 177 | 179 | 206 | 193 | 197 | 128 | 122 | 185 | 186 |
| Q13 | 112 | 112 | 131 | 271 | 357 | 283 | 286 | 275 | 268 | 263 | 225 | 221 | 265 | 272 |
| Q14 | 96.3 | 95.3 | 136 | 161 | 232 | 193 | 192 | 192 | 190 | 183 | 138 | 135 | 191 | 194 |
| Q15 | 47.6 | 46.9 | 54.0 | 133 | 191 | 148 | 150 | 209 | 207 | 209 | 109 | 108 | 148 | 148 |
| Q16 | 155 | 154 | 203 | 302 | 474 | 357 | 356 | 396 | 393 | 391 | 214 | 211 | 300 | 301 |
| Q17 | 18.7 | 18.9 | 32.0 | 34.0 | 63.5 | 292 | 289 | 393 | 387 | 386 | 209 | 201 | 65.5 | 65.2 |
| Q18 | 266 | 269 | 294 | 514 | 827 | 603 | 601 | 763 | 756 | 768 | 659 | 560 | 494 | 497 |
| Q19 | 10.7 | 10.7 | 28.0 | 25.4 | 47.8 | 16.9 | 18.2 | 32.9 | 32.6 | 32.2 | 51.6 | 51.7 | 47.0 | 47.3 |
| Q20 | 196 | 196 | 330 | 229 | 320 | 415 | 416 | 326 | 325 | 329 | 357 | 271 | 294 | 297 |
| Q21 | 222 | 222 | 373 | 268 | 320 | 387 | 394 | 346 | 349 | 331 | 420 | 305 | 298 | 303 |
| Q22 | 267 | 264 | 500 | 322 | 369 | 599 | 595 | 437 | 482 | 585 | 2,283 | 499 | 481 | 480 |
| Q23 | 35.6 | 35.8 | 86.0 | 41.2 | 98.0 | 168 | 169 | 87.9 | 76.3 | 1,899 | 89.8 | 84.4 | 174 | 176 |
| Q24 | 14.4 | 15.2 | 38.0 | 19.6 | 54.0 | 46.5 | 47.1 | 39.0 | 39.1 | 40.2 | 54.5 | 52.5 | 58.1 | 57.8 |
| Q25 | 40.6 | 39.9 | 107 | 64.3 | 95.6 | 99.3 | 99.9 | 77.0 | 77.0 | 78.8 | 85.9 | 81.5 | 82.8 | 82.4 |
| Q26 | 15.1 | 14.7 | 37.0 | 19.6 | 53.4 | 49.0 | 49.2 | 41.9 | 41.5 | 40.7 | 54.7 | 53.1 | 64.8 | 63.8 |
| Q27 | 221 | 221 | 307 | 240 | 367 | 354 | 353 | 320 | 325 | 299 | 374 | 285 | 276 | 277 |
| Q28 | 524 | 523 | 639 | 710 | 1,121 | 2,798 | 2,762 | 1,233 | 1,236 | 1,265 | 645 | 606 | 694 | 694 |
| Q29 | 18.5 | 17.7 | 36.0 | 20.1 | 69.7 | 33.3 | 34.7 | 35.8 | 35.8 | 37.9 | 56.1 | 55.2 | 51.9 | 52.6 |
| Q30 | 91.3 | 90.0 | 133 | 134 | 218 | 201 | 206 | 178 | 178 | 182 | 151 | 146 | 177 | 178 |
| Q31 | 121 | 122 | 150 | 159 | 220 | 243 | 245 | 179 | 178 | 187 | 235 | 212 | 207 | 212 |
| Q32 | 325 | 322 | 253 | 391 | 726 | 591 | 600 | 655 | 654 | 650 | 755 | 688 | 596 | 598 |
| Q33 | 453 | 459 | 513 | 721 | 1,040 | 780 | 793 | 945 | 916 | 933 | 1,256 | 494 | 792 | 806 |
| Q34 | 457 | 460 | 517 | 724 | 1,053 | 803 | 813 | 914 | 913 | 926 | 826 | 492 | 798 | 809 |
| Q35 | 53.8 | 53.9 | 51.0 | 112 | 162 | 130 | 130 | 196 | 195 | 197 | 109 | 110 | 126 | 126 |
| Q36 | 13.8 | 13.2 | 44.0 | 25.8 | 39.8 | 37.1 | 37.6 | 58.9 | 59.6 | 62.1 | 50.5 | 51.2 | 56.5 | 56.5 |
| Q37 | 10.0 | 9.7 | 35.0 | 12.5 | 33.4 | 23.9 | 24.2 | 35.3 | 35.2 | 34.5 | 44.6 | 44.5 | 45.0 | 45.0 |
| Q38 | 10.6 | 10.6 | 39.0 | 12.8 | 33.9 | 24.3 | 24.3 | 41.3 | 41.5 | 44.3 | 47.2 | 47.9 | 47.2 | 47.5 |
| Q39 | 22.7 | 22.6 | 55.0 | 44.6 | 54.4 | 62.7 | 63.1 | 96.9 | 96.9 | 104 | 61.2 | 60.9 | 81.2 | 80.7 |
| Q40 | 10.4 | 10.2 | 32.0 | 10.7 | 30.9 | 14.8 | 15.8 | 25.2 | 25.8 | 24.9 | 42.7 | 46.2 | 37.4 | 37.4 |
| Q41 | 9.6 | 9.6 | 31.0 | 9.9 | 30.3 | 14.7 | 15.7 | 24.8 | 25.4 | 25.2 | 43.5 | 46.5 | 37.0 | 37.0 |
| Q42 | 9.7 | 9.4 | 29.0 | 9.0 | 30.0 | 15.3 | 16.0 | 24.2 | 24.6 | 24.7 | 46.0 | 47.4 | 37.6 | 37.5 |

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 0.4.1 (b17272ae) | `--without join-cache`, otherwise defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.2 (5ea1eb68), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.11.7, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | 0.6.0, from source (61c1107c) and from PyPI (`quixote-engine`) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults, 18 target partitions. Filter pushdown: `pushdown_filters` and a metadata cache of 4 GB, a row of Quixote's suite. Filter pushdown and reordering: `pushdown_filters` and `reorder_filters`, as in DataFusion's own ClickBench runs (`clickbench_pushdown`) |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

Medians of the three rounds' medians, ms:

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.3 | 0.3 | 11.9 | 22.0 | 2.2 | 2.2 | 2.2 | 1.0 | 10.2 | 0.5 | 0.5 | 0.5 | 0.2 | 0.2 | 5.4 | 5.4 |
| Q1 | 2.6 | 2.8 | 9.9 | 22.0 | 10.0 | 10.0 | 11.8 | 13.2 | 15.2 | 7.4 | 7.5 | 7.3 | 3.7 | 5.2 | 13.2 | 13.0 |
| Q2 | 4.6 | 7.7 | 17.7 | 27.0 | 16.1 | 16.3 | 72.1 | 30.3 | 32.9 | 18.8 | 18.7 | 18.7 | 6.6 | 11.1 | 24.6 | 24.3 |
| Q3 | 5.5 | 11.4 | 21.3 | 28.0 | 31.1 | 31.4 | 41.0 | 30.9 | 33.1 | 20.0 | 19.9 | 20.0 | 6.5 | 12.0 | 26.5 | 26.1 |
| Q4 | 24.5 | 30.7 | 29.4 | 37.0 | 70.9 | 68.7 | 116 | 108 | 109 | 167 | 169 | 167 | 64.9 | 69.5 | 82.1 | 81.8 |
| Q5 | 55.8 | 79.5 | 77.0 | 80.0 | 154 | 157 | 209 | 157 | 159 | 163 | 162 | 162 | 84.2 | 105 | 142 | 141 |
| Q6 | 0.3 | 0.3 | 7.7 | 20.0 | 1.0 | 0.9 | 2.3 | 15.1 | 17.1 | 0.5 | 0.5 | 0.5 | 3.5 | 0.9 | 5.4 | 5.5 |
| Q7 | 3.5 | 3.7 | 10.1 | 21.0 | 10.3 | 10.1 | 12.6 | 12.8 | 14.9 | 9.5 | 9.6 | 8.2 | 4.2 | 5.3 | 14.5 | 14.3 |
| Q8 | 62.0 | 72.0 | 107 | 110 | 109 | 107 | 166 | 145 | 147 | 212 | 212 | 211 | 83.5 | 85.1 | 186 | 185 |
| Q9 | 81.6 | 94.1 | 131 | 149 | 150 | 148 | 305 | 209 | 210 | 263 | 264 | 263 | 125 | 138 | 236 | 233 |
| Q10 | 14.9 | 21.6 | 31.9 | 38.0 | 58.7 | 59.5 | 47.7 | 47.5 | 48.9 | 54.6 | 54.7 | 38.8 | 20.5 | 29.6 | 69.2 | 69.3 |
| Q11 | 17.4 | 25.1 | 38.4 | 44.0 | 61.7 | 59.7 | 53.9 | 56.0 | 57.9 | 59.5 | 59.9 | 45.7 | 25.8 | 33.2 | 74.6 | 73.9 |
| Q12 | 41.2 | 71.6 | 90.5 | 96.0 | 124 | 127 | 210 | 159 | 162 | 168 | 170 | 159 | 47.2 | 66.1 | 139 | 140 |
| Q13 | 72.8 | 100 | 111 | 117 | 243 | 245 | 324 | 264 | 267 | 260 | 259 | 244 | 124 | 152 | 218 | 218 |
| Q14 | 52.5 | 84.7 | 114 | 119 | 143 | 148 | 199 | 174 | 178 | 173 | 173 | 163 | 52.3 | 77.2 | 158 | 159 |
| Q15 | 31.3 | 38.2 | 39.2 | 44.0 | 116 | 114 | 161 | 137 | 137 | 197 | 192 | 190 | 48.8 | 53.2 | 105 | 105 |
| Q16 | 97.0 | 141 | 180 | 184 | 279 | 282 | 421 | 325 | 329 | 379 | 373 | 381 | 113 | 143 | 249 | 248 |
| Q17 | 7.1 | 11.4 | 14.6 | 24.0 | 28.2 | 28.3 | 37.3 | 261 | 262 | 377 | 375 | 380 | 108 | 138 | 37.1 | 37.0 |
| Q18 | 183 | 251 | 265 | 267 | 483 | 486 | 756 | 553 | 557 | 760 | 769 | 785 | 291 | 348 | 439 | 440 |
| Q19 | 2.1 | 4.1 | 9.7 | 20.0 | 19.1 | 19.3 | 23.4 | 10.9 | 13.1 | 17.4 | 17.3 | 16.1 | 1.5 | 2.9 | 21.0 | 21.1 |
| Q20 | 38.9 | 187 | 304 | 313 | 230 | 255 | 293 | 416 | 422 | 333 | 334 | 333 | 52.6 | 207 | 280 | 281 |
| Q21 | 48.4 | 214 | 347 | 356 | 267 | 298 | 296 | 391 | 403 | 343 | 351 | 334 | 57.5 | 238 | 287 | 286 |
| Q22 | 58.9 | 257 | 473 | 484 | 328 | 359 | 346 | 598 | 618 | 440 | 489 | 602 | 112 | 424 | 462 | 457 |
| Q23 | 10.3 | 26.4 | 66.1 | 74.0 | 35.7 | 37.5 | 61.7 | 154 | 159 | 72.5 | 59.4 | 2,001 | 13.0 | 33.5 | 150 | 145 |
| Q24 | 2.8 | 7.3 | 21.9 | 30.0 | 14.5 | 15.0 | 29.0 | 41.8 | 45.1 | 22.8 | 23.8 | 23.7 | 2.7 | 8.7 | 30.0 | 30.1 |
| Q25 | 11.0 | 35.0 | 92.1 | 95.0 | 60.2 | 64.2 | 72.4 | 94.8 | 94.2 | 62.8 | 64.0 | 63.9 | 12.5 | 36.6 | 58.9 | 59.6 |
| Q26 | 3.1 | 7.9 | 22.5 | 30.0 | 14.1 | 15.2 | 29.1 | 41.8 | 44.2 | 24.5 | 24.9 | 23.7 | 3.1 | 9.0 | 36.9 | 35.8 |
| Q27 | 57.2 | 212 | 288 | 296 | 244 | 269 | 358 | 355 | 365 | 327 | 318 | 314 | 56.8 | 222 | 267 | 269 |
| Q28 | 372 | 513 | 566 | 582 | 738 | 763 | 1,107 | 3,078 | 3,036 | 1,331 | 1,353 | 1,395 | 404 | 580 | 703 | 714 |
| Q29 | 5.5 | 8.7 | 20.6 | 28.0 | 15.4 | 15.5 | 46.0 | 26.1 | 28.3 | 21.7 | 21.6 | 21.9 | 4.9 | 8.9 | 31.7 | 31.5 |
| Q30 | 46.6 | 83.1 | 119 | 126 | 128 | 132 | 187 | 204 | 210 | 170 | 172 | 180 | 49.0 | 88.3 | 154 | 157 |
| Q31 | 56.4 | 99.4 | 132 | 143 | 149 | 155 | 194 | 239 | 247 | 170 | 171 | 179 | 70.3 | 109 | 163 | 165 |
| Q32 | 225 | 246 | 237 | 241 | 337 | 337 | 646 | 554 | 558 | 690 | 691 | 682 | 228 | 269 | 555 | 515 |
| Q33 | 186 | 422 | 475 | 471 | 718 | 742 | 1,019 | 761 | 764 | 984 | 975 | 973 | 221 | 389 | 755 | 753 |
| Q34 | 186 | 426 | 478 | 492 | 736 | 767 | 1,034 | 793 | 806 | 965 | 985 | 988 | 216 | 380 | 768 | 771 |
| Q35 | 40.6 | 45.0 | 37.9 | 44.0 | 103 | 103 | 133 | 128 | 134 | 188 | 184 | 183 | 49.7 | 56.0 | 97.0 | 99.6 |
| Q36 | 5.4 | 7.2 | 20.0 | 21.0 | 18.5 | 19.2 | 15.5 | 33.4 | 34.7 | 45.5 | 46.7 | 50.0 | 4.6 | 6.6 | 33.2 | 33.6 |
| Q37 | 3.2 | 3.9 | 11.1 | 12.0 | 7.9 | 8.0 | 9.0 | 18.5 | 20.5 | 20.0 | 20.1 | 18.9 | 2.7 | 3.5 | 23.4 | 23.1 |
| Q38 | 2.5 | 4.9 | 15.2 | 17.0 | 8.1 | 8.6 | 9.3 | 19.5 | 20.9 | 25.8 | 27.0 | 28.4 | 2.0 | 4.1 | 25.4 | 25.3 |
| Q39 | 10.6 | 16.3 | 27.2 | 35.0 | 35.3 | 35.9 | 29.1 | 58.5 | 59.5 | 84.6 | 86.3 | 93.6 | 8.4 | 12.4 | 59.3 | 59.0 |
| Q40 | 2.3 | 3.9 | 8.6 | 10.0 | 6.3 | 6.3 | 6.4 | 8.9 | 11.0 | 9.8 | 9.6 | 8.9 | 1.5 | 1.7 | 14.9 | 14.9 |
| Q41 | 2.3 | 3.5 | 8.0 | 9.0 | 5.4 | 5.2 | 6.0 | 8.8 | 10.6 | 9.2 | 9.6 | 8.3 | 1.3 | 1.7 | 14.4 | 14.8 |
| Q42 | 1.8 | 3.6 | 6.2 | 7.0 | 4.4 | 4.5 | 5.4 | 9.4 | 11.4 | 8.5 | 8.7 | 8.1 | 2.6 | 2.7 | 15.0 | 15.1 |
