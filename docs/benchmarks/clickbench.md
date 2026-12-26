# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood c9bea8d4, 2026-12-25, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine.

## Results

Versions: iceblood c9bea8d4, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood c9bea8d4** | **3.50 s** | | |
| **iceblood c9bea8d4, no data cache** | **4.99 s** | | |
| ClickHouse 26.12.2.9, server | 5.07 s | 1.58x (slower on 7) | 1.15x (slower on 19) |
| ClickHouse 26.12.2.9, `clickhouse-local` | 5.37 s | 1.93x (slower on 5) | 1.41x (slower on 16) |
| Quixote 0.5.1 (aed2abd9), SQL | 6.95 s | 1.83x (slower on 6) | 1.33x (slower on 13) |
| blood_sql 0.1.0 (adf9c346) | 8.90 s | 2.26x (slower on 3) | 1.65x (slower on 5) |
| DataFusion 56.0.0, filter pushdown | 9.53 s | 2.31x (slower on 4) | 1.68x (slower on 5) |
| DuckDB 2.0.1, metadata cache | 10.67 s | 2.64x (slower on 0) | 1.92x (slower on 0) |
| DuckDB 2.0.1 | 10.76 s | 2.94x (slower on 0) | 2.14x (slower on 0) |
| DataFusion 56.0.0 | 11.47 s | 2.44x (slower on 4) | 1.78x (slower on 6) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **With the data cache**, iceblood is slower than the ClickHouse server on Q28 (619 ms vs. 566 ms), Q35, Q5, Q15, Q4, Q39 and Q32, than `clickhouse-local` on the first five of them, and than Quixote on Q37, Q29, Q39, Q36, Q2 and Q42, there by less than 3 ms. It is slower than DataFusion on Q0, Q1, Q6 and Q7, by 2 ms or less, and than blood_sql on Q39, Q37 and Q36, by less than 4 ms.
- **Without it, about level with the ClickHouse server**: the total is 2% lower, and iceblood is slower on 19 queries, mostly aggregations with many groups: Q33, Q34, Q28, Q5, Q13, Q32, Q35, Q18, Q39, Q12, Q14, Q15, Q4, Q30, Q31, Q37, Q36, Q2 and Q19, by the most on Q33 (546 ms vs. 474 ms) and Q34 (552 ms vs. 481 ms). It is slower than `clickhouse-local` on the same ones without Q31, Q2 and Q19.
- **Without it, slower than Quixote on 13 queries**: Q39, Q25, Q23, Q38, Q36, Q37, Q26, Q2, Q24, Q42, Q29, Q41 and Q40, on seven of them by 2 ms or less, by the most on Q39 (46 ms vs. 32 ms) and Q25 (72 ms vs. 61 ms).
- **Without it, slower than DataFusion on 6 queries**: Q25 (72 ms vs. 61 ms), and Q0, Q1, Q3, Q6 and Q7 by about 1 ms or less. With filter pushdown on the same without Q7.
- **Without it, slower than blood_sql on 5 queries**: Q39 (46 ms vs. 29 ms), Q36, Q38, Q37 and Q25.
- **Short queries** raise the geometric mean. On the 24 queries for which the ClickHouse server takes at least 30 ms, iceblood's speedup is 1.49x, and 1.00x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 28 queries for which it takes at least 30 ms, it is 1.63x and 1.08x.

## Method

- **Rounds**: three, with a rotated engine order. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. Query times are medians of the nine timed runs. `clickhouse-local` and blood_sql run each query in a process of its own; the other engines, the ClickHouse server included, run all queries in one process.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it: 23.6 GiB at the peak, 8.2 GiB without. The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Plans**: every engine starts from SQL text. Quixote has no hand-written plans for ClickBench.
- **Resolution**: The times of `clickhouse-local` are in whole milliseconds, which matters for the shortest queries.
- **File reload**: before every engine in every round, the Parquet files are dropped from memory and read again in order, as for [TPC-H SF100](local-parquet.md). See [Methodology](methodology.md#local-parquet-laptop).
- **ClickHouse server**: a local server with an empty state folder and default settings, one process for all queries of a round. It has the statements and settings of `clickhouse-local`, and its times come from `system.query_log`. It isn't a row of the suite; we ran it with the suite's harness and answer checks, in a later session with iceblood without its data cache and `clickhouse-local` as controls: 0.9% lower than in the first, and the same.
- **blood_sql** runs with `SET blood_sql.map_files = false`, in a later session with iceblood as control (the same total as in the first). With its defaults, which map the files, it takes 9.53 s.
- **DataFusion** ran in a second session on the same day, with iceblood and DuckDB as controls: their totals were 1.7% and 0.5% higher than in the first. The tables show the first. Both rows use the settings of DataFusion's own ClickBench runs (`clickbench_partitioned` and `clickbench_pushdown` in its `bench.sh`).
- **First runs** are not included.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood c9bea8d4, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 3.49 s | 3.55 s | 3.53 s |
| iceblood, no data cache | 4.97 s | 5.06 s | 5.00 s |
| ClickHouse, server | 5.07 s | 5.08 s | 5.08 s |
| ClickHouse, `clickhouse-local` | 5.36 s | 5.37 s | 5.38 s |
| Quixote, SQL | 6.95 s | 6.94 s | 6.95 s |
| blood_sql | 8.90 s | 8.87 s | 8.93 s |
| DuckDB, metadata cache | 10.62 s | 10.74 s | 10.66 s |
| DuckDB | 10.71 s | 10.76 s | 10.78 s |
| DataFusion, filter pushdown | 9.47 s | 9.70 s | 9.54 s |
| DataFusion | 11.52 s | 11.58 s | 11.46 s |

Totals differ by at most 2.5% between rounds. Single queries can differ more: the largest gaps are DataFusion's on Q0 (35%, well below 1 ms) and iceblood's on Q37 (33%, about 3 ms).

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | main, c9bea8d4 | Defaults; `--cache-memory 0` without the data cache |
| ClickHouse | 26.12.2.9, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults; the filter pushdown row sets `pushdown_filters` and `reorder_filters` |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood c9bea8d4, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.6 | 0.6 | 12.1 | 21.0 | 1.9 | 2.1 | 0.9 | 9.4 | 0.5 | 0.5 |
| Q1 | 8.7 | 7.8 | 9.4 | 21.0 | 10.0 | 11.2 | 12.3 | 14.6 | 6.9 | 6.7 |
| Q2 | 16.6 | 17.8 | 17.6 | 25.0 | 16.1 | 71.4 | 30.1 | 32.6 | 18.0 | 18.0 |
| Q3 | 15.3 | 19.4 | 20.9 | 29.0 | 32.3 | 40.1 | 30.4 | 31.9 | 19.3 | 19.4 |
| Q4 | 39.2 | 45.0 | 29.3 | 36.0 | 79.2 | 112 | 107 | 108 | 163 | 167 |
| Q5 | 92.1 | 114 | 75.0 | 78.0 | 196 | 208 | 155 | 156 | 157 | 157 |
| Q6 | 0.9 | 1.0 | 7.6 | 20.0 | 11.0 | 2.2 | 15.2 | 17.6 | 0.5 | 0.5 |
| Q7 | 9.2 | 8.3 | 10.1 | 21.0 | 10.4 | 11.9 | 12.5 | 14.9 | 8.7 | 7.6 |
| Q8 | 67.9 | 77.6 | 105 | 110 | 110 | 161 | 144 | 145 | 209 | 205 |
| Q9 | 92.1 | 105 | 131 | 148 | 149 | 297 | 208 | 210 | 255 | 259 |
| Q10 | 23.7 | 29.9 | 31.5 | 37.0 | 64.7 | 45.7 | 45.8 | 47.6 | 52.5 | 36.8 |
| Q11 | 28.3 | 33.3 | 37.1 | 43.0 | 66.9 | 51.5 | 55.1 | 56.7 | 58.0 | 42.7 |
| Q12 | 82.9 | 108 | 89.2 | 93.0 | 133 | 207 | 157 | 159 | 167 | 156 |
| Q13 | 107 | 140 | 111 | 118 | 256 | 320 | 262 | 263 | 251 | 238 |
| Q14 | 107 | 133 | 115 | 118 | 157 | 194 | 172 | 174 | 171 | 157 |
| Q15 | 48.9 | 55.6 | 38.7 | 44.0 | 133 | 158 | 132 | 135 | 192 | 188 |
| Q16 | 141 | 173 | 179 | 181 | 321 | 414 | 323 | 323 | 368 | 371 |
| Q17 | 10.9 | 12.8 | 14.1 | 24.0 | 28.8 | 35.6 | 257 | 257 | 372 | 372 |
| Q18 | 241 | 289 | 265 | 269 | 539 | 743 | 547 | 553 | 747 | 758 |
| Q19 | 8.2 | 9.8 | 9.8 | 21.0 | 20.2 | 22.1 | 10.1 | 12.5 | 15.8 | 15.4 |
| Q20 | 60.6 | 225 | 300 | 315 | 232 | 287 | 418 | 421 | 323 | 322 |
| Q21 | 69.8 | 249 | 344 | 355 | 275 | 290 | 390 | 393 | 337 | 323 |
| Q22 | 103 | 296 | 471 | 485 | 328 | 336 | 598 | 607 | 482 | 588 |
| Q23 | 20.9 | 46.3 | 65.2 | 74.0 | 36.3 | 60.2 | 154 | 155 | 51.9 | 1,965 |
| Q24 | 8.0 | 16.4 | 21.2 | 30.0 | 14.9 | 27.2 | 42.1 | 44.0 | 21.6 | 22.0 |
| Q25 | 45.2 | 71.5 | 90.7 | 97.0 | 60.6 | 69.5 | 95.9 | 98.4 | 60.9 | 61.0 |
| Q26 | 8.1 | 16.7 | 21.3 | 30.0 | 14.7 | 27.2 | 42.5 | 44.4 | 22.9 | 22.4 |
| Q27 | 76.0 | 238 | 289 | 298 | 247 | 344 | 374 | 377 | 321 | 301 |
| Q28 | 619 | 631 | 566 | 586 | 944 | 1,104 | 3,075 | 3,056 | 1,360 | 1,356 |
| Q29 | 16.2 | 16.6 | 19.5 | 27.0 | 15.4 | 43.9 | 24.6 | 27.6 | 20.2 | 21.2 |
| Q30 | 106 | 135 | 120 | 126 | 137 | 178 | 191 | 194 | 164 | 175 |
| Q31 | 104 | 135 | 132 | 146 | 162 | 187 | 228 | 236 | 169 | 177 |
| Q32 | 236 | 262 | 235 | 241 | 449 | 635 | 530 | 537 | 696 | 673 |
| Q33 | 376 | 546 | 474 | 464 | 739 | 984 | 756 | 758 | 934 | 952 |
| Q34 | 375 | 552 | 481 | 486 | 762 | 1,005 | 789 | 792 | 950 | 959 |
| Q35 | 59.9 | 62.6 | 38.2 | 42.0 | 122 | 130 | 129 | 131 | 183 | 175 |
| Q36 | 15.9 | 21.1 | 19.6 | 21.0 | 15.1 | 15.3 | 32.9 | 34.3 | 45.4 | 45.9 |
| Q37 | 10.4 | 12.5 | 10.8 | 12.0 | 8.0 | 9.1 | 17.7 | 20.5 | 20.1 | 18.7 |
| Q38 | 6.2 | 14.7 | 15.3 | 17.0 | 8.3 | 9.7 | 18.8 | 21.1 | 25.5 | 28.3 |
| Q39 | 32.8 | 46.4 | 27.2 | 36.0 | 32.0 | 29.3 | 59.7 | 61.3 | 83.9 | 88.3 |
| Q40 | 5.4 | 5.6 | 8.2 | 9.0 | 5.6 | 6.3 | 8.2 | 10.4 | 10.1 | 8.0 |
| Q41 | 4.7 | 5.0 | 7.8 | 9.0 | 4.8 | 6.2 | 8.3 | 10.4 | 9.6 | 8.3 |
| Q42 | 4.4 | 5.3 | 6.0 | 7.0 | 3.9 | 5.6 | 9.5 | 11.3 | 8.3 | 7.8 |
