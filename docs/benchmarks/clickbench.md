# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 6bc7bb15, 2026-12-27, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)). [ZeroDuck](zeroduck.md), which runs on Linux only, has its own report.

## Results

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 6bc7bb15** | **3.11 s** | | |
| **iceblood 6bc7bb15, no data cache** | **4.47 s** | | |
| Pivot 0.1.1, our macOS build | 3.07 s | 0.91x (slower on 25) | 0.65x (slower on 31) |
| ClickHouse 26.12.2.9, server | 5.07 s | 1.88x (slower on 6) | 1.36x (slower on 11) |
| Pivot 0.1.1, our macOS build, no decompressed pages | 5.11 s | 1.44x (slower on 11) | 1.04x (slower on 19) |
| ClickHouse 26.12.2.9, `clickhouse-local` | 5.40 s | 2.32x (slower on 2) | 1.67x (slower on 5) |
| Quixote 0.5.1 (aed2abd9), SQL | 6.95 s | 2.18x (slower on 1) | 1.57x (slower on 3) |
| Lakeserve 0.2.1 | 7.08 s | 2.85x (slower on 0) | 2.06x (slower on 0) |
| Lakeserve 0.2.1, no data cache | 7.12 s | 2.85x (slower on 0) | 2.06x (slower on 0) |
| blood_sql 0.1.0 (adf9c346) | 8.92 s | 2.70x (slower on 0) | 1.94x (slower on 2) |
| DataFusion 56.0.0, filter pushdown | 9.49 s | 2.73x (slower on 4) | 1.97x (slower on 4) |
| DuckDB 2.0.1, metadata cache | 10.72 s | 3.14x (slower on 0) | 2.26x (slower on 0) |
| DuckDB 2.0.1 | 10.80 s | 3.54x (slower on 0) | 2.55x (slower on 0) |
| DataFusion 56.0.0 | 11.51 s | 2.90x (slower on 4) | 2.09x (slower on 4) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Pivot is faster than iceblood**: on 25 of 43 queries, by 1.10x in the geometric mean, with a total 1% lower. It gains most on Q28 (639 ms vs. 438 ms), Q34 (336 ms vs. 221 ms), Q33 (329 ms vs. 225 ms), Q30, Q39 and Q31. iceblood gains most on Q17 (12 ms vs. 119 ms), Q18 (210 ms vs. 307 ms), Q9 (91 ms vs. 141 ms), Q13, Q22, Q4 and Q5.
- **Without decompressed pages in either engine**, iceblood is 1.04x faster than Pivot in the geometric mean and slower on 19 queries, by the most on Q34 (485 ms vs. 402 ms) and Q33 (473 ms vs. 399 ms). The totals are 4.47 s and 5.11 s.
- **With the data cache**, iceblood is slower than the ClickHouse server on Q28 (639 ms vs. 566 ms), Q35, Q15, Q4, Q1 and Q7, than `clickhouse-local` on Q28 and Q35, than Quixote on Q37, by less than 1 ms, and than DataFusion on Q0, Q1, Q6 and Q7, by less than 4 ms. It is faster than Lakeserve, DuckDB and blood_sql on all 43.
- **Without it, slower than the ClickHouse server on 11 queries**: Q28 (637 ms vs. 566 ms), Q32, Q35, Q13, Q5, Q34, Q15, Q4, Q39, Q17 and Q12, and than `clickhouse-local` on Q28, Q35, Q32, Q33 and Q5.
- **Without it, slower on a few short queries** than Quixote (Q37, Q38 and Q42), blood_sql (Q37 and Q39) and DataFusion (Q0, Q1, Q6 and Q7), by less than 3 ms.
- **Short queries** raise the geometric mean. On the 24 queries for which the ClickHouse server takes at least 30 ms, iceblood's speedup is 1.79x, and 1.16x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 30 queries for which it takes at least 30 ms, it is 2.04x and 1.36x.

## Method

- **Rounds**: three, with a rotated engine order. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. Query times are medians of the nine timed runs. `clickhouse-local` and blood_sql run each query in a process of its own; the other engines, the ClickHouse server included, run all queries in one process.
- **Sessions**: iceblood and Pivot ran on 2026-12-27, with DuckDB before and after them. The other engines ran on the 26th and 27th beside an earlier iceblood build, 0ea162d1, the ClickHouse server on the 25th. The totals of engines that ran in two of these sessions agree within 0.5%; that of 0ea162d1 was 3.13 s, and 4.51 s without the data cache.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. Pivot keeps them too, in a pool of up to 80% of the memory. The other engines read the files again from the OS page cache, Lakeserve apart, whose cache of decompressed pages makes no difference here. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the source of its 0.1.1, unchanged; there it reads files with ordinary calls instead of io_uring. It runs with `_RJEM_MALLOC_CONF=background_thread:false`, because the background thread of its allocator doesn't start on macOS. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Q28** calls Pivot's own `REGEXP_JIT_REPLACE`, as in its authors' ClickBench entry. In Lakeserve a dot in a pattern doesn't match a carriage return, as in Spark and Java, so 5 of the 100 million rows fall into other groups; its answer is checked against DuckDB's under that rule.
- **Plans**: every engine starts from SQL text. Quixote has no hand-written plans for ClickBench.
- **Resolution**: The times of `clickhouse-local` are in whole milliseconds, which matters for the shortest queries.
- **File reload**: before every engine in every round, the Parquet files are dropped from memory and read again in order, as for [TPC-H SF100](local-parquet.md). See [Methodology](methodology.md#local-parquet-laptop).
- **ClickHouse server**: a local server with an empty state folder and default settings, one process for all queries of a round. It has the statements and settings of `clickhouse-local`, and its times come from `system.query_log`. It isn't a row of the suite; we ran it with the suite's harness and answer checks.
- **blood_sql** runs with `SET blood_sql.map_files = false`. In an earlier session it took 9.53 s with its defaults, which map the files.
- **DataFusion**: both rows use the settings of its own ClickBench runs (`clickbench_partitioned` and `clickbench_pushdown` in its `bench.sh`).
- **First runs** are not included.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 3.09 s | 3.13 s | 3.11 s |
| iceblood, no data cache | 4.47 s | 4.47 s | 4.48 s |
| ClickHouse, server | 5.07 s | 5.08 s | 5.08 s |
| ClickHouse, `clickhouse-local` | 5.37 s | 5.40 s | 5.39 s |
| Quixote, SQL | 6.94 s | 6.95 s | 6.95 s |
| blood_sql | 8.94 s | 8.89 s | 8.94 s |
| DuckDB, metadata cache | 10.65 s | 10.78 s | 10.74 s |
| DuckDB | 10.81 s | 10.80 s | 10.81 s |
| DataFusion, filter pushdown | 9.47 s | 9.48 s | 9.57 s |
| DataFusion | 11.48 s | 11.52 s | 11.57 s |
| Pivot | 3.19 s | 3.11 s | 3.06 s |
| Pivot, no decompressed pages | 5.20 s | 5.13 s | 5.08 s |
| Lakeserve | 7.10 s | 7.06 s | 7.09 s |
| Lakeserve, no data cache | 7.14 s | 7.11 s | 7.13 s |

Totals differ by 4.2% between rounds for Pivot, 2.3% for Pivot without decompressed pages, and at most 1.2% for the other engines. Single queries can differ more: in one round Pivot took 22 ms for Q40 and 28 ms for Q39, in the other two about 2 ms and 10 ms.

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | main, 6bc7bb15 | Defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.1 (9262fd69), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.2.9, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults; the filter pushdown row sets `pushdown_filters` and `reorder_filters` |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.7 | 0.7 | 12.1 | 21.0 | 1.9 | 2.1 | 0.9 | 10.1 | 0.5 | 0.5 | 0.2 | 0.2 | 5.2 | 5.2 |
| Q1 | 10.1 | 8.7 | 9.4 | 21.0 | 10.1 | 11.1 | 12.1 | 15.2 | 6.9 | 6.7 | 3.9 | 4.9 | 12.0 | 12.1 |
| Q2 | 11.8 | 10.3 | 17.6 | 24.0 | 16.6 | 71.3 | 29.1 | 32.5 | 18.0 | 18.2 | 8.4 | 13.1 | 23.4 | 23.4 |
| Q3 | 12.3 | 14.0 | 20.9 | 30.0 | 32.5 | 39.9 | 29.9 | 32.6 | 19.3 | 19.2 | 8.1 | 13.8 | 25.0 | 24.9 |
| Q4 | 30.3 | 32.7 | 29.3 | 36.0 | 77.9 | 112 | 106 | 108 | 165 | 164 | 68.1 | 74.4 | 80.3 | 81.5 |
| Q5 | 64.0 | 82.5 | 75.0 | 80.0 | 194 | 205 | 154 | 156 | 156 | 158 | 94.8 | 119 | 139 | 139 |
| Q6 | 1.4 | 1.5 | 7.6 | 20.0 | 11.0 | 2.2 | 14.6 | 17.8 | 0.5 | 0.5 | 5.1 | 6.9 | 5.2 | 5.1 |
| Q7 | 10.1 | 9.2 | 10.1 | 21.0 | 10.3 | 11.7 | 12.3 | 15.7 | 8.8 | 7.6 | 7.5 | 4.8 | 13.2 | 13.2 |
| Q8 | 67.4 | 74.3 | 105 | 111 | 111 | 162 | 143 | 145 | 203 | 201 | 85.6 | 99.0 | 181 | 179 |
| Q9 | 91.4 | 103 | 131 | 148 | 148 | 300 | 206 | 210 | 257 | 257 | 141 | 157 | 232 | 232 |
| Q10 | 23.3 | 26.4 | 31.5 | 38.0 | 63.1 | 45.9 | 45.8 | 47.9 | 51.9 | 36.4 | 33.3 | 30.4 | 67.5 | 67.8 |
| Q11 | 26.3 | 30.6 | 37.1 | 43.0 | 67.9 | 51.9 | 54.2 | 57.3 | 57.5 | 43.3 | 32.6 | 41.6 | 72.5 | 72.8 |
| Q12 | 67.7 | 89.5 | 89.2 | 94.0 | 132 | 206 | 160 | 159 | 161 | 153 | 71.5 | 79.1 | 137 | 135 |
| Q13 | 90.9 | 120 | 111 | 120 | 257 | 318 | 267 | 263 | 253 | 237 | 135 | 166 | 213 | 213 |
| Q14 | 83.0 | 109 | 115 | 117 | 158 | 194 | 171 | 174 | 168 | 159 | 76.4 | 90.6 | 156 | 156 |
| Q15 | 40.3 | 42.7 | 38.7 | 44.0 | 132 | 157 | 133 | 135 | 188 | 192 | 58.9 | 62.4 | 102 | 102 |
| Q16 | 119 | 149 | 179 | 182 | 322 | 411 | 325 | 325 | 368 | 366 | 125 | 160 | 245 | 246 |
| Q17 | 12.1 | 15.2 | 14.1 | 25.0 | 30.4 | 35.4 | 256 | 258 | 370 | 371 | 119 | 152 | 34.0 | 35.8 |
| Q18 | 210 | 259 | 265 | 270 | 545 | 743 | 549 | 550 | 747 | 748 | 307 | 366 | 429 | 434 |
| Q19 | 8.1 | 9.8 | 9.8 | 20.0 | 19.8 | 22.2 | 10.2 | 13.4 | 16.0 | 15.1 | 5.6 | 6.5 | 20.1 | 20.3 |
| Q20 | 52.5 | 214 | 300 | 314 | 233 | 288 | 416 | 419 | 326 | 326 | 59.7 | 233 | 280 | 279 |
| Q21 | 60.2 | 245 | 344 | 361 | 276 | 290 | 390 | 399 | 337 | 326 | 65.8 | 279 | 285 | 287 |
| Q22 | 75.3 | 287 | 471 | 485 | 335 | 339 | 610 | 610 | 480 | 590 | 114 | 479 | 456 | 460 |
| Q23 | 13.8 | 31.9 | 65.2 | 74.0 | 37.0 | 59.8 | 154 | 157 | 52.7 | 1,971 | 12.8 | 37.7 | 143 | 143 |
| Q24 | 4.7 | 9.8 | 21.2 | 30.0 | 14.4 | 27.5 | 41.6 | 44.7 | 21.2 | 22.0 | 3.1 | 10.4 | 29.2 | 29.1 |
| Q25 | 19.1 | 40.0 | 90.7 | 95.0 | 59.5 | 70.0 | 95.9 | 98.7 | 61.3 | 61.6 | 13.8 | 42.9 | 57.8 | 58.1 |
| Q26 | 5.1 | 10.5 | 21.3 | 31.0 | 14.6 | 27.0 | 42.8 | 44.8 | 22.5 | 22.6 | 3.3 | 10.5 | 35.6 | 35.0 |
| Q27 | 70.6 | 234 | 289 | 295 | 244 | 344 | 374 | 374 | 322 | 305 | 63.6 | 260 | 263 | 260 |
| Q28 | 639 | 637 | 566 | 592 | 944 | 1,108 | 3,101 | 3,086 | 1,369 | 1,376 | 438 | 626 | 693 | 695 |
| Q29 | 14.6 | 12.7 | 19.5 | 30.0 | 15.7 | 43.4 | 24.8 | 27.5 | 20.3 | 21.2 | 7.6 | 11.5 | 30.4 | 30.5 |
| Q30 | 85.2 | 112 | 120 | 128 | 134 | 178 | 192 | 193 | 163 | 177 | 62.4 | 108 | 156 | 153 |
| Q31 | 90.6 | 118 | 132 | 145 | 163 | 186 | 231 | 233 | 163 | 176 | 80.2 | 126 | 163 | 164 |
| Q32 | 225 | 247 | 235 | 241 | 441 | 642 | 535 | 543 | 673 | 680 | 235 | 326 | 532 | 557 |
| Q33 | 329 | 473 | 474 | 467 | 735 | 992 | 760 | 757 | 936 | 958 | 225 | 399 | 733 | 736 |
| Q34 | 336 | 485 | 481 | 489 | 760 | 1,012 | 793 | 790 | 943 | 968 | 221 | 402 | 757 | 752 |
| Q35 | 48.4 | 48.8 | 38.2 | 42.0 | 122 | 130 | 129 | 133 | 182 | 176 | 53.4 | 65.4 | 95.0 | 95.5 |
| Q36 | 9.6 | 14.2 | 19.6 | 21.0 | 15.2 | 15.4 | 32.4 | 35.4 | 45.7 | 44.9 | 5.5 | 7.7 | 33.2 | 32.7 |
| Q37 | 8.5 | 10.6 | 10.8 | 12.0 | 7.9 | 9.4 | 18.1 | 20.9 | 20.3 | 18.4 | 2.8 | 4.6 | 22.6 | 22.4 |
| Q38 | 4.4 | 8.7 | 15.3 | 16.0 | 8.0 | 9.7 | 19.4 | 21.2 | 25.8 | 28.5 | 2.1 | 4.9 | 25.5 | 25.8 |
| Q39 | 22.2 | 29.5 | 27.2 | 37.0 | 31.9 | 29.1 | 58.4 | 61.3 | 88.5 | 88.2 | 10.6 | 15.4 | 58.1 | 57.9 |
| Q40 | 4.4 | 5.0 | 8.2 | 10.0 | 5.8 | 6.3 | 8.4 | 10.7 | 9.7 | 8.2 | 1.7 | 3.0 | 14.5 | 14.3 |
| Q41 | 3.9 | 4.4 | 7.8 | 9.0 | 5.0 | 6.1 | 8.2 | 10.9 | 9.3 | 8.3 | 2.5 | 2.9 | 14.6 | 14.3 |
| Q42 | 3.4 | 4.5 | 6.0 | 7.0 | 4.0 | 5.6 | 9.2 | 11.6 | 8.2 | 7.5 | 2.3 | 3.6 | 15.4 | 15.5 |
