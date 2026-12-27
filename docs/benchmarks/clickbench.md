# ClickBench on local Parquet

Warm and first-run latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 86904820 warm and 0ea162d1 on first runs, 2026-12-27, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)). [ZeroDuck](zeroduck.md), which runs on Linux only, has its own report.

## Warm runs

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 86904820** | **2.64&nbsp;s** | | |
| **iceblood 86904820, no data cache** | **4.37&nbsp;s** | | |
| Pivot 0.1.1, our macOS build | 3.00&nbsp;s | 1.08x (slower&nbsp;on&nbsp;21) | 0.72x (slower&nbsp;on&nbsp;29) |
| Pivot 0.1.1, our macOS build, no decompressed pages | 5.00&nbsp;s | 1.85x (slower&nbsp;on&nbsp;4) | 1.24x (slower&nbsp;on&nbsp;11) |
| ClickHouse 26.12.2.9, server | 5.07&nbsp;s | 2.24x (slower&nbsp;on&nbsp;1) | 1.50x (slower&nbsp;on&nbsp;8) |
| ClickHouse 26.12.2.9, `clickhouse-local` | 5.40&nbsp;s | 2.76x (slower&nbsp;on&nbsp;1) | 1.85x (slower&nbsp;on&nbsp;4) |
| Quixote 0.5.1 (aed2abd9), SQL | 6.95&nbsp;s | 2.59x (slower&nbsp;on&nbsp;0) | 1.74x (slower&nbsp;on&nbsp;1) |
| Lakeserve 0.2.1 | 7.08&nbsp;s | 3.39x (slower&nbsp;on&nbsp;0) | 2.27x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 7.12&nbsp;s | 3.40x (slower&nbsp;on&nbsp;0) | 2.28x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 8.92&nbsp;s | 3.21x (slower&nbsp;on&nbsp;0) | 2.15x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.49&nbsp;s | 3.25x (slower&nbsp;on&nbsp;2) | 2.18x (slower&nbsp;on&nbsp;2) |
| DuckDB 2.0.1, metadata cache | 10.72&nbsp;s | 3.74x (slower&nbsp;on&nbsp;0) | 2.51x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.84&nbsp;s | 4.17x (slower&nbsp;on&nbsp;0) | 2.80x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.51&nbsp;s | 3.46x (slower&nbsp;on&nbsp;2) | 2.32x (slower&nbsp;on&nbsp;2) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Pivot and iceblood are about level per query.** iceblood's total is 12% lower, it is faster on 22 of 43 queries, and the geometric mean of 1.08x is within [what Pivot's short queries vary by](#spread-between-rounds). iceblood gains most on Q17 (10 ms vs. 115 ms), Q18 (205 ms vs. 295 ms), Q13, Q9, Q4 and Q22, and loses most on Q28 (528 ms vs. 429 ms), Q14 (80 ms vs. 60 ms), Q30, Q39 and Q12.
- **Without decompressed pages in either engine**, iceblood is 1.24x faster than Pivot in the geometric mean and slower on 11 queries, by the most on Q34 (471 ms vs. 399 ms) and Q33 (466 ms vs. 411 ms). The totals are 4.37 s and 5.00 s.
- **With the data cache**, iceblood is slower than the ClickHouse server and `clickhouse-local` on Q35 (43 ms vs. 38 ms and 42 ms), and than DataFusion on Q0 and Q6, by less than 1 ms. It is faster than Quixote, Lakeserve, DuckDB and blood_sql on all 43.
- **Without it, slower than the ClickHouse server on 8 queries**: Q28 (636 ms vs. 566 ms), Q35, Q13, Q32, Q5, Q15, Q4 and Q12, and than `clickhouse-local` on Q28, Q35, Q32 and Q5.
- **Without it, slower on a few short queries** than DataFusion (Q0 and Q6) and Quixote (Q42), by less than 1 ms.
- **Short queries** raise the geometric mean. On the 24 queries for which the ClickHouse server takes at least 30 ms, iceblood's speedup is 1.99x, and 1.19x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 30 queries for which it takes at least 30 ms, it is 2.33x and 1.42x.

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
- **The ClickHouse server** was measured warm only.

## Method

- **Rounds**: three, with a rotated engine order. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. Query times are medians of the nine timed runs. `clickhouse-local` and blood_sql run each query in a process of its own; the other engines, the ClickHouse server included, run all queries in one process.
- **Sessions**: the warm rows are not from one session. iceblood 86904820 and Pivot took turns on 2026-12-27. DuckDB and the other engines were not run again beside them: their rows are from the 26th and 27th, the ClickHouse server's from the 25th. An earlier iceblood build, 6bc7bb15, ran both beside 86904820 and in a session with DuckDB, with totals of 3.10 s and 3.11 s; DuckDB took 10.80 s in that session and 10.84 s in the one reported.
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
- **First runs**: three rounds with three first runs of each query; the tables show the median of the nine. iceblood ran on 2026-12-27, the other engines on the 26th and 27th, with DuckDB as the control in both sessions: its totals agree within 0.1%. Totals differ by 4.0% between rounds for DuckDB and at most 1.2% for the others.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 2.69&nbsp;s | 2.63&nbsp;s | 2.62&nbsp;s |
| iceblood, no data cache | 4.38&nbsp;s | 4.37&nbsp;s | 4.37&nbsp;s |
| ClickHouse, server | 5.07&nbsp;s | 5.08&nbsp;s | 5.08&nbsp;s |
| ClickHouse, `clickhouse-local` | 5.37&nbsp;s | 5.40&nbsp;s | 5.39&nbsp;s |
| Quixote, SQL | 6.94&nbsp;s | 6.95&nbsp;s | 6.95&nbsp;s |
| blood_sql | 8.94&nbsp;s | 8.89&nbsp;s | 8.94&nbsp;s |
| DuckDB, metadata cache | 10.65&nbsp;s | 10.78&nbsp;s | 10.74&nbsp;s |
| DuckDB | 10.77&nbsp;s | 10.87&nbsp;s | 10.89&nbsp;s |
| DataFusion, filter pushdown | 9.47&nbsp;s | 9.48&nbsp;s | 9.57&nbsp;s |
| DataFusion | 11.48&nbsp;s | 11.52&nbsp;s | 11.57&nbsp;s |
| Pivot | 3.02&nbsp;s | 3.04&nbsp;s | 3.03&nbsp;s |
| Pivot, no decompressed pages | 5.05&nbsp;s | 5.01&nbsp;s | 5.04&nbsp;s |
| Lakeserve | 7.10&nbsp;s | 7.06&nbsp;s | 7.09&nbsp;s |
| Lakeserve, no data cache | 7.14&nbsp;s | 7.11&nbsp;s | 7.13&nbsp;s |

Totals differ by at most 2.4% between rounds.

**Pivot's shortest queries vary from run to run**: Q6, Q7 and Q38 to Q42 take it between about 2 and 10 ms or more, so the speedup against it varies too. We measured it in two sessions and report the one with the lower total, 3.00 s against 3.07 s:

| Pivot's times | Total | Speedup |
|---|---:|---:|
| Session beside iceblood 86904820, reported | 3.00&nbsp;s | 1.08x (slower&nbsp;on&nbsp;21) |
| Session of the night before | 3.07&nbsp;s | 1.08x (slower&nbsp;on&nbsp;18) |
| The better of the two for each query | 2.96&nbsp;s | 0.98x (slower&nbsp;on&nbsp;23) |

These are medians of nine runs, as everywhere on this page. The median of the three rounds' medians, which moves more with such queries, gives 1.16x for the first session and 1.10x for the second.

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | main, 86904820 (warm), 0ea162d1 (first runs) | Defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.1 (9262fd69), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.2.9, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults; the filter pushdown row sets `pushdown_filters` and `reorder_filters` |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

### Warm

Medians of nine runs, ms:

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.7 | 0.7 | 12.1 | 21.0 | 1.9 | 2.1 | 0.9 | 9.6 | 0.5 | 0.5 | 0.2 | 0.2 | 5.2 | 5.2 |
| Q1 | 4.9 | 4.5 | 9.4 | 21.0 | 10.1 | 11.1 | 12.1 | 14.6 | 6.9 | 6.7 | 3.9 | 4.8 | 12.0 | 12.1 |
| Q2 | 6.6 | 8.6 | 17.6 | 24.0 | 16.6 | 71.3 | 29.1 | 32.2 | 18.0 | 18.2 | 8.3 | 13.1 | 23.4 | 23.4 |
| Q3 | 7.3 | 12.0 | 20.9 | 30.0 | 32.5 | 39.9 | 29.9 | 32.1 | 19.3 | 19.2 | 8.1 | 13.7 | 25.0 | 24.9 |
| Q4 | 25.4 | 31.0 | 29.3 | 36.0 | 77.9 | 112 | 106 | 110 | 165 | 164 | 67.5 | 70.5 | 80.3 | 81.5 |
| Q5 | 57.8 | 81.0 | 75.0 | 80.0 | 194 | 205 | 154 | 156 | 156 | 158 | 86.7 | 119 | 139 | 139 |
| Q6 | 1.4 | 1.5 | 7.6 | 20.0 | 11.0 | 2.2 | 14.6 | 16.8 | 0.5 | 0.5 | 0.6 | 8.1 | 5.2 | 5.1 |
| Q7 | 5.0 | 5.1 | 10.1 | 21.0 | 10.3 | 11.7 | 12.3 | 14.6 | 8.8 | 7.6 | 4.7 | 15.5 | 13.2 | 13.2 |
| Q8 | 63.0 | 72.4 | 105 | 111 | 111 | 162 | 143 | 144 | 203 | 201 | 88.0 | 98.6 | 181 | 179 |
| Q9 | 87.9 | 101 | 131 | 148 | 148 | 300 | 206 | 211 | 257 | 257 | 139 | 158 | 232 | 232 |
| Q10 | 19.2 | 24.4 | 31.5 | 38.0 | 63.1 | 45.9 | 45.8 | 47.7 | 51.9 | 36.4 | 27.3 | 30.3 | 67.5 | 67.8 |
| Q11 | 22.3 | 28.5 | 37.1 | 43.0 | 67.9 | 51.9 | 54.2 | 56.6 | 57.5 | 43.3 | 30.7 | 43.6 | 72.5 | 72.8 |
| Q12 | 63.9 | 90.5 | 89.2 | 94.0 | 132 | 206 | 160 | 163 | 161 | 153 | 56.2 | 73.7 | 137 | 135 |
| Q13 | 87.6 | 118 | 111 | 120 | 257 | 318 | 267 | 265 | 253 | 237 | 140 | 163 | 213 | 213 |
| Q14 | 80.0 | 107 | 115 | 117 | 158 | 194 | 171 | 177 | 168 | 159 | 60.3 | 86.0 | 156 | 156 |
| Q15 | 35.0 | 40.4 | 38.7 | 44.0 | 132 | 157 | 133 | 136 | 188 | 192 | 55.3 | 58.5 | 102 | 102 |
| Q16 | 116 | 145 | 179 | 182 | 322 | 411 | 325 | 325 | 368 | 366 | 120 | 153 | 245 | 246 |
| Q17 | 10.0 | 13.8 | 14.1 | 25.0 | 30.4 | 35.4 | 256 | 261 | 370 | 371 | 115 | 149 | 34.0 | 35.8 |
| Q18 | 205 | 257 | 265 | 270 | 545 | 743 | 549 | 550 | 747 | 748 | 295 | 353 | 429 | 434 |
| Q19 | 5.3 | 5.3 | 9.8 | 20.0 | 19.8 | 22.2 | 10.2 | 12.5 | 16.0 | 15.1 | 7.7 | 7.3 | 20.1 | 20.3 |
| Q20 | 52.6 | 213 | 300 | 314 | 233 | 288 | 416 | 418 | 326 | 326 | 56.5 | 240 | 280 | 279 |
| Q21 | 59.5 | 245 | 344 | 361 | 276 | 290 | 390 | 399 | 337 | 326 | 59.3 | 276 | 285 | 287 |
| Q22 | 78.6 | 286 | 471 | 485 | 335 | 339 | 610 | 618 | 480 | 590 | 113 | 471 | 456 | 460 |
| Q23 | 13.4 | 31.5 | 65.2 | 74.0 | 37.0 | 59.8 | 154 | 157 | 52.7 | 1,971 | 12.3 | 35.7 | 143 | 143 |
| Q24 | 4.6 | 10.0 | 21.2 | 30.0 | 14.4 | 27.5 | 41.6 | 44.0 | 21.2 | 22.0 | 3.1 | 10.1 | 29.2 | 29.1 |
| Q25 | 14.1 | 38.7 | 90.7 | 95.0 | 59.5 | 70.0 | 95.9 | 99.3 | 61.3 | 61.6 | 13.9 | 42.9 | 57.8 | 58.1 |
| Q26 | 4.5 | 10.0 | 21.3 | 31.0 | 14.6 | 27.0 | 42.8 | 44.8 | 22.5 | 22.6 | 3.3 | 10.3 | 35.6 | 35.0 |
| Q27 | 71.1 | 233 | 289 | 295 | 244 | 344 | 374 | 374 | 322 | 305 | 65.3 | 257 | 263 | 260 |
| Q28 | 528 | 636 | 566 | 592 | 944 | 1,108 | 3,101 | 3,105 | 1,369 | 1,376 | 429 | 615 | 693 | 695 |
| Q29 | 9.4 | 11.2 | 19.5 | 30.0 | 15.7 | 43.4 | 24.8 | 28.5 | 20.3 | 21.2 | 7.6 | 14.8 | 30.4 | 30.5 |
| Q30 | 78.5 | 110 | 120 | 128 | 134 | 178 | 192 | 196 | 163 | 177 | 60.9 | 105 | 156 | 153 |
| Q31 | 79.1 | 115 | 132 | 145 | 163 | 186 | 231 | 233 | 163 | 176 | 75.2 | 123 | 163 | 164 |
| Q32 | 229 | 242 | 235 | 241 | 441 | 642 | 535 | 538 | 673 | 680 | 237 | 262 | 532 | 557 |
| Q33 | 213 | 466 | 474 | 467 | 735 | 992 | 760 | 770 | 936 | 958 | 228 | 411 | 733 | 736 |
| Q34 | 211 | 471 | 481 | 489 | 760 | 1,012 | 793 | 788 | 943 | 968 | 219 | 399 | 757 | 752 |
| Q35 | 43.1 | 46.0 | 38.2 | 42.0 | 122 | 130 | 129 | 131 | 182 | 176 | 54.5 | 60.3 | 95.0 | 95.5 |
| Q36 | 7.9 | 10.9 | 19.6 | 21.0 | 15.2 | 15.4 | 32.4 | 34.5 | 45.7 | 44.9 | 4.7 | 8.8 | 33.2 | 32.7 |
| Q37 | 5.5 | 6.3 | 10.8 | 12.0 | 7.9 | 9.4 | 18.1 | 20.0 | 20.3 | 18.4 | 3.4 | 4.7 | 22.6 | 22.4 |
| Q38 | 4.2 | 7.1 | 15.3 | 16.0 | 8.0 | 9.7 | 19.4 | 20.4 | 25.8 | 28.5 | 2.8 | 5.0 | 25.5 | 25.8 |
| Q39 | 21.5 | 23.9 | 27.2 | 37.0 | 31.9 | 29.1 | 58.4 | 60.1 | 88.5 | 88.2 | 9.6 | 15.4 | 58.1 | 57.9 |
| Q40 | 4.0 | 5.0 | 8.2 | 10.0 | 5.8 | 6.3 | 8.4 | 10.1 | 9.7 | 8.2 | 11.1 | 10.4 | 14.5 | 14.3 |
| Q41 | 3.5 | 4.4 | 7.8 | 9.0 | 5.0 | 6.1 | 8.2 | 10.2 | 9.3 | 8.3 | 2.7 | 4.8 | 14.6 | 14.3 |
| Q42 | 3.1 | 4.0 | 6.0 | 7.0 | 4.0 | 5.6 | 9.2 | 11.1 | 8.2 | 7.5 | 10.0 | 4.3 | 15.4 | 15.5 |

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
