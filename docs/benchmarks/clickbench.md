# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.2, 2026-12-30, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files, rewritten with Zstandard by the suite and not ClickHouse's originals); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine, Lakeserve's Q28 by the rule of its SQL dialect ([below](#method)).

## Results

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **1.97&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **3.72&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.72&nbsp;s | 1.33x (slower&nbsp;on&nbsp;10) | 0.75x (slower&nbsp;on&nbsp;28) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.49&nbsp;s | 2.13x (slower&nbsp;on&nbsp;3) | 1.21x (slower&nbsp;on&nbsp;14) |
| ClickHouse 26.12.13.5, server | 5.12&nbsp;s | 3.56x (slower&nbsp;on&nbsp;0) | 2.02x (slower&nbsp;on&nbsp;2) |
| ClickHouse 26.12.13.5, `clickhouse-local` | 5.40&nbsp;s | 4.32x (slower&nbsp;on&nbsp;0) | 2.45x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL, PyPI package | 6.20&nbsp;s | 3.59x (slower&nbsp;on&nbsp;0) | 2.04x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL | 6.23&nbsp;s | 3.59x (slower&nbsp;on&nbsp;0) | 2.04x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 7.22&nbsp;s | 5.46x (slower&nbsp;on&nbsp;0) | 3.10x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 7.24&nbsp;s | 5.47x (slower&nbsp;on&nbsp;0) | 3.11x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 9.08&nbsp;s | 5.15x (slower&nbsp;on&nbsp;0) | 2.92x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.70&nbsp;s | 5.29x (slower&nbsp;on&nbsp;0) | 3.00x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 9.76&nbsp;s | 5.29x (slower&nbsp;on&nbsp;0) | 3.00x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 10.72&nbsp;s | 5.98x (slower&nbsp;on&nbsp;0) | 3.39x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.91&nbsp;s | 6.65x (slower&nbsp;on&nbsp;0) | 3.78x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.72&nbsp;s | 5.59x (slower&nbsp;on&nbsp;0) | 3.17x (slower&nbsp;on&nbsp;0) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Against Pivot**, iceblood is 1.33x as fast with the data caches and 1.21x as fast without decompressed pages in either, and its total is 27% and 17% lower. With the caches it is slower on 10 queries, by less than 3 ms each. Without them it is slower on 14, by up to 43 ms (Q34).
- **Short queries** raise the geometric mean against ClickHouse. On the 24 queries for which its server takes at least 30 ms, iceblood's speedup is 2.81x, and 1.46x without the data cache. `clickhouse-local` takes about 20 ms for the shortest ones; on the 29 queries for which it takes at least 30 ms, it is 3.27x and 1.69x.

Queries on which iceblood is slower, by the time it loses:

| Engine | iceblood | iceblood, no data cache |
|---|---|---|
| ClickHouse, server | none | Q5, Q4 by less than 5 ms |
| ClickHouse, `clickhouse-local` | none | none |
| Quixote, SQL | none | none |
| Quixote, SQL, PyPI package | none | none |
| blood_sql | none | none |
| DuckDB, metadata cache | none | none |
| DuckDB | none | none |
| DataFusion, filter pushdown | none | none |
| DataFusion, filter pushdown and reordering | none | none |
| DataFusion | none | none |
| Pivot | 10 by less than 5 ms | 28, see the per-query times |
| Pivot, no decompressed pages | Q41, Q40, Q0 by less than 5 ms | Q34 (419 ms vs. 376 ms), Q33 (411 ms vs. 385 ms), Q12 (77 ms vs. 65 ms), Q14 (83 ms vs. 77 ms), 10 by less than 5 ms |
| Lakeserve | none | none |
| Lakeserve, no data cache | none | none |

## Method

- **Sessions**: all rows are from 2026-12-30 and 2026-12-31 UTC, three rounds each, the second in reverse order of the first and the third started a third of the way in. iceblood and Pivot took turns (10:29 to 12:48), then Lakeserve, DuckDB, DataFusion and blood_sql (17:45 to 19:11). Quixote's 0.7.2 and ClickHouse's 26.12.13.5 came out the next day and were measured then (07:58 to 08:34 and 11:08 to 11:27). Pivot, which ran again beside Quixote as a check, was 0.2% slower than the day before by the geometric mean, and 1.4% without decompressed pages; the table shows its times from 2026-12-30. On that day we had meant to keep the rows of 2026-12-29 for the engines without a new version, but Pivot's times, the check for that, were 4.9% lower than the day before by the geometric mean (2.1% without decompressed pages), over the 3% we allow. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. A query's time is the median of the three rounds' medians. blood_sql runs each query in a process of its own; the other engines run all queries in one process.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. Pivot keeps them too, in a pool of up to 80% of the memory. The other engines read the files again from the OS page cache, Lakeserve apart, whose cache of decompressed pages makes no difference here. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the unmodified source of its 0.1.2 (5ea1eb68), without the profile-guided optimization of their releases, so it may be slower than an official build; it reads files with ordinary calls instead of io_uring. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Quixote**: built from source (0b897f46) with `-O2`, and the package its authors publish on PyPI. Their times are within 1% of each other; the [summary](README.md) shows the first. It has no hand-written plans for ClickBench.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Q28** calls Pivot's own `REGEXP_JIT_REPLACE`, as in its authors' ClickBench entry. In Lakeserve a dot in a pattern doesn't match a carriage return, as in Spark and Java, so 5 of the 100 million rows fall into other groups; its answer is checked against DuckDB's under that rule.
- **ClickHouse**: `clickhouse-local` runs each query in a process of its own, and its times are in whole milliseconds, which matters for the shortest queries. The server isn't a row of Quixote's suite; we run it with the suite's harness and SQL, the settings of `clickhouse-local`, otherwise its defaults, and a fresh state folder in each round. One server process runs all 43 queries, and its times are its own, from `system.query_log`.
- **Plans**: every engine starts from SQL text.
- **blood_sql** runs with `SET blood_sql.map_files = false`; by default it maps the files, which is slower on macOS.

### Spread between rounds

Total of the per-query medians in each round, warm:

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 1.97&nbsp;s | 1.98&nbsp;s | 1.98&nbsp;s |
| iceblood, no data cache | 3.73&nbsp;s | 3.73&nbsp;s | 3.72&nbsp;s |
| ClickHouse, server | 5.13&nbsp;s | 5.12&nbsp;s | 5.11&nbsp;s |
| ClickHouse, `clickhouse-local` | 5.40&nbsp;s | 5.43&nbsp;s | 5.39&nbsp;s |
| Quixote, SQL | 6.21&nbsp;s | 6.24&nbsp;s | 6.25&nbsp;s |
| Quixote, SQL, PyPI package | 6.18&nbsp;s | 6.24&nbsp;s | 6.18&nbsp;s |
| blood_sql | 8.92&nbsp;s | 9.10&nbsp;s | 9.12&nbsp;s |
| DuckDB, metadata cache | 10.74&nbsp;s | 10.80&nbsp;s | 10.71&nbsp;s |
| DuckDB | 10.89&nbsp;s | 10.92&nbsp;s | 10.98&nbsp;s |
| DataFusion, filter pushdown | 9.52&nbsp;s | 9.73&nbsp;s | 9.72&nbsp;s |
| DataFusion, filter pushdown and reordering | 9.66&nbsp;s | 9.82&nbsp;s | 9.78&nbsp;s |
| DataFusion | 11.70&nbsp;s | 11.82&nbsp;s | 11.65&nbsp;s |
| Pivot | 2.83&nbsp;s | 2.72&nbsp;s | 2.75&nbsp;s |
| Pivot, no decompressed pages | 4.49&nbsp;s | 4.52&nbsp;s | 4.49&nbsp;s |
| Lakeserve | 7.28&nbsp;s | 7.23&nbsp;s | 7.16&nbsp;s |
| Lakeserve, no data cache | 7.38&nbsp;s | 7.25&nbsp;s | 7.15&nbsp;s |

Totals differ by at most 3.9% between rounds.

## First run

Each query in a new process, with the files in the operating system's page cache. In every engine the time includes opening the table:

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2, no data cache** | **4.04&nbsp;s** | | |
| **iceblood 0.4.2** | **4.06&nbsp;s** | | |
| ClickHouse 26.12.13.5, `clickhouse-local` | 5.96&nbsp;s | 2.10x (slower&nbsp;on&nbsp;0) | 2.12x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL | 6.58&nbsp;s | 1.71x (slower&nbsp;on&nbsp;0) | 1.73x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 7.50&nbsp;s | 2.98x (slower&nbsp;on&nbsp;0) | 3.02x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 8.42&nbsp;s | 3.11x (slower&nbsp;on&nbsp;0) | 3.14x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 8.49&nbsp;s | 3.12x (slower&nbsp;on&nbsp;0) | 3.16x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 9.92&nbsp;s | 2.98x (slower&nbsp;on&nbsp;0) | 3.01x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 9.96&nbsp;s | 2.99x (slower&nbsp;on&nbsp;0) | 3.03x (slower&nbsp;on&nbsp;0) |
| blood_sql 0.1.0 (adf9c346) | 10.34&nbsp;s | 3.29x (slower&nbsp;on&nbsp;0) | 3.33x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 10.90&nbsp;s | 2.69x (slower&nbsp;on&nbsp;0) | 2.72x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 10.94&nbsp;s | 2.75x (slower&nbsp;on&nbsp;0) | 2.78x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build | 10.98&nbsp;s | 3.33x (slower&nbsp;on&nbsp;0) | 3.37x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 11.88&nbsp;s | 3.22x (slower&nbsp;on&nbsp;0) | 3.26x (slower&nbsp;on&nbsp;0) |

iceblood is faster than every other engine on all 43 queries, with and without its data cache.

- **Runs**: three per query and round, each in a new process; a query's time is the median of the three rounds' medians. The engines, their settings, the cooldown and the answer checks are those of the warm runs. The ClickHouse server isn't measured here.
- **Sessions**: iceblood 0.4.2 was measured on 2026-12-30, 12:49 to 14:27 UTC, and on 2026-12-31 Quixote 0.7.2 from 08:35 to 09:12 UTC and ClickHouse 26.12.13.5 from 11:28 to 11:41 UTC, in three rounds each. The other rows are from 2026-12-29, with the same procedure. Pivot ran again beside iceblood and beside Quixote as a check: without decompressed pages, its times were the same as on 2026-12-29 both times, to 0.1% by the geometric mean. The table shows its times from 2026-12-29.
- **Pivot with decompressed pages** varies: 9.6 s, 10.6 s, 11.4 s and 12.4 s in its four rounds, and 12.4 s to 12.5 s on 2026-12-30, for a reason we do not know. The table shows the median of the first four. No other total differs by more than 2.7% between rounds.

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Query | iceblood | iceblood, no data cache | ClickHouse, clickhouse-local | Quixote, SQL | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 4.0 | 3.9 | 28.0 | 5.3 | 26.2 | 13.6 | 14.7 | 16.8 | 16.8 | 17.8 | 32.7 | 32.5 | 27.4 | 27.6 |
| Q1 | 6.8 | 6.2 | 28.0 | 14.9 | 37.2 | 19.7 | 20.9 | 24.1 | 24.0 | 24.8 | 49.5 | 46.7 | 36.1 | 36.1 |
| Q2 | 11.6 | 11.0 | 34.0 | 21.1 | 98.0 | 37.2 | 38.3 | 35.0 | 34.8 | 35.4 | 56.6 | 54.9 | 47.1 | 46.9 |
| Q3 | 15.9 | 16.0 | 36.0 | 37.9 | 66.0 | 37.3 | 38.5 | 36.2 | 36.1 | 37.6 | 59.9 | 58.5 | 52.3 | 52.9 |
| Q4 | 36.3 | 36.3 | 47.0 | 80.7 | 143 | 117 | 118 | 189 | 186 | 190 | 122 | 118 | 128 | 128 |
| Q5 | 86.1 | 85.5 | 91.0 | 173 | 245 | 173 | 173 | 182 | 181 | 182 | 169 | 164 | 179 | 180 |
| Q6 | 5.2 | 5.1 | 24.0 | 5.4 | 26.2 | 22.4 | 23.4 | 16.6 | 16.9 | 17.6 | 43.4 | 41.6 | 27.6 | 27.5 |
| Q7 | 7.0 | 6.6 | 29.0 | 15.1 | 37.5 | 19.8 | 21.3 | 25.5 | 25.5 | 25.2 | 50.1 | 49.7 | 36.7 | 37.2 |
| Q8 | 72.7 | 71.8 | 123 | 119 | 195 | 155 | 164 | 224 | 221 | 225 | 164 | 161 | 216 | 218 |
| Q9 | 100 | 99.5 | 163 | 159 | 341 | 225 | 232 | 276 | 274 | 278 | 237 | 221 | 266 | 269 |
| Q10 | 23.5 | 23.0 | 46.0 | 63.2 | 74.1 | 57.0 | 58.6 | 70.8 | 71.2 | 56.0 | 81.5 | 81.4 | 96.4 | 97.0 |
| Q11 | 27.2 | 26.4 | 52.0 | 67.5 | 78.5 | 66.5 | 67.8 | 76.9 | 76.4 | 61.7 | 88.6 | 86.2 | 102 | 101 |
| Q12 | 90.2 | 89.1 | 108 | 136 | 241 | 177 | 179 | 206 | 193 | 197 | 128 | 122 | 185 | 186 |
| Q13 | 107 | 107 | 129 | 270 | 357 | 283 | 286 | 275 | 268 | 263 | 225 | 221 | 265 | 272 |
| Q14 | 92.2 | 91.9 | 130 | 157 | 232 | 193 | 192 | 192 | 190 | 183 | 138 | 135 | 191 | 194 |
| Q15 | 33.9 | 33.8 | 54.0 | 130 | 191 | 148 | 150 | 209 | 207 | 209 | 109 | 108 | 148 | 148 |
| Q16 | 151 | 152 | 204 | 291 | 474 | 357 | 356 | 396 | 393 | 391 | 214 | 211 | 300 | 301 |
| Q17 | 15.7 | 15.4 | 32.0 | 33.8 | 63.5 | 292 | 289 | 393 | 387 | 386 | 209 | 201 | 65.5 | 65.2 |
| Q18 | 257 | 256 | 294 | 511 | 827 | 603 | 601 | 763 | 756 | 768 | 659 | 560 | 494 | 497 |
| Q19 | 8.1 | 7.9 | 27.0 | 25.6 | 47.8 | 16.9 | 18.2 | 32.9 | 32.6 | 32.2 | 51.6 | 51.7 | 47.0 | 47.3 |
| Q20 | 192 | 190 | 326 | 229 | 320 | 415 | 416 | 326 | 325 | 329 | 357 | 271 | 294 | 297 |
| Q21 | 219 | 219 | 367 | 266 | 320 | 387 | 394 | 346 | 349 | 331 | 420 | 305 | 298 | 303 |
| Q22 | 266 | 267 | 491 | 321 | 369 | 599 | 595 | 437 | 482 | 585 | 2,283 | 499 | 481 | 480 |
| Q23 | 34.7 | 34.3 | 84.0 | 40.9 | 98.0 | 168 | 169 | 87.9 | 76.3 | 1,899 | 89.8 | 84.4 | 174 | 176 |
| Q24 | 13.2 | 13.4 | 37.0 | 19.7 | 54.0 | 46.5 | 47.1 | 39.0 | 39.1 | 40.2 | 54.5 | 52.5 | 58.1 | 57.8 |
| Q25 | 36.3 | 35.9 | 104 | 63.8 | 95.6 | 99.3 | 99.9 | 77.0 | 77.0 | 78.8 | 85.9 | 81.5 | 82.8 | 82.4 |
| Q26 | 13.6 | 13.7 | 37.0 | 19.3 | 53.4 | 49.0 | 49.2 | 41.9 | 41.5 | 40.7 | 54.7 | 53.1 | 64.8 | 63.8 |
| Q27 | 218 | 214 | 315 | 240 | 367 | 354 | 353 | 320 | 325 | 299 | 374 | 285 | 276 | 277 |
| Q28 | 517 | 517 | 641 | 707 | 1,121 | 2,798 | 2,762 | 1,233 | 1,236 | 1,265 | 645 | 606 | 694 | 694 |
| Q29 | 14.8 | 15.7 | 34.0 | 20.0 | 69.7 | 33.3 | 34.7 | 35.8 | 35.8 | 37.9 | 56.1 | 55.2 | 51.9 | 52.6 |
| Q30 | 86.5 | 84.8 | 131 | 131 | 218 | 201 | 206 | 178 | 178 | 182 | 151 | 146 | 177 | 178 |
| Q31 | 94.3 | 93.6 | 147 | 156 | 220 | 243 | 245 | 179 | 178 | 187 | 235 | 212 | 207 | 212 |
| Q32 | 203 | 201 | 252 | 388 | 726 | 591 | 600 | 655 | 654 | 650 | 755 | 688 | 596 | 598 |
| Q33 | 444 | 440 | 496 | 716 | 1,040 | 780 | 793 | 945 | 916 | 933 | 1,256 | 494 | 792 | 806 |
| Q34 | 444 | 442 | 505 | 716 | 1,053 | 803 | 813 | 914 | 913 | 926 | 826 | 492 | 798 | 809 |
| Q35 | 34.4 | 33.7 | 51.0 | 106 | 162 | 130 | 130 | 196 | 195 | 197 | 109 | 110 | 126 | 126 |
| Q36 | 12.0 | 12.0 | 44.0 | 25.8 | 39.8 | 37.1 | 37.6 | 58.9 | 59.6 | 62.1 | 50.5 | 51.2 | 56.5 | 56.5 |
| Q37 | 8.8 | 8.6 | 34.0 | 12.7 | 33.4 | 23.9 | 24.2 | 35.3 | 35.2 | 34.5 | 44.6 | 44.5 | 45.0 | 45.0 |
| Q38 | 9.3 | 9.3 | 39.0 | 12.8 | 33.9 | 24.3 | 24.3 | 41.3 | 41.5 | 44.3 | 47.2 | 47.9 | 47.2 | 47.5 |
| Q39 | 21.7 | 21.8 | 55.0 | 43.4 | 54.4 | 62.7 | 63.1 | 96.9 | 96.9 | 104 | 61.2 | 60.9 | 81.2 | 80.7 |
| Q40 | 9.2 | 9.0 | 32.0 | 10.8 | 30.9 | 14.8 | 15.8 | 25.2 | 25.8 | 24.9 | 42.7 | 46.2 | 37.4 | 37.4 |
| Q41 | 8.3 | 8.4 | 31.0 | 9.8 | 30.3 | 14.7 | 15.7 | 24.8 | 25.4 | 25.2 | 43.5 | 46.5 | 37.0 | 37.0 |
| Q42 | 8.5 | 8.3 | 29.0 | 9.4 | 30.0 | 15.3 | 16.0 | 24.2 | 24.6 | 24.7 | 46.0 | 47.4 | 37.6 | 37.5 |

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 0.4.2 (669ff66e) | `--without join-cache`, otherwise defaults; `--cache-memory 0` without the data cache |
| Pivot | 0.1.2 (5ea1eb68), built from source for macOS | 18 workers, otherwise defaults; `PIVOT_DECOMPRESSED_CACHE=false` without decompressed pages |
| ClickHouse | 26.12.13.5, server and `clickhouse-local` | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | 0.7.2, from source (0b897f46) and from PyPI (`quixote-engine`) | SQL over opened scans; one runtime, no memory limit |
| Lakeserve | 0.2.1 | Parallelism 18, reuse and condition cache off; `parquet.decompressed_pages.enabled=false` without the data cache |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| DataFusion | 56.0.0 | Defaults, 18 target partitions. Filter pushdown: `pushdown_filters` and a metadata cache of 4 GB, a row of Quixote's suite. Filter pushdown and reordering: `pushdown_filters` and `reorder_filters`, as in DataFusion's own ClickBench runs (`clickbench_pushdown`) |
| blood_sql | 0.1.0, adf9c346 | `BLOOD_THREADS=18`, `SET blood_sql.map_files = false`; a process per query |

## Per-query latency

Medians of the three rounds' medians, ms:

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse, server | ClickHouse, clickhouse-local | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 0.3 | 0.3 | 11.8 | 22.0 | 0.9 | 0.9 | 2.2 | 1.1 | 10.3 | 0.5 | 0.5 | 0.5 | 0.2 | 0.2 | 5.4 | 5.3 |
| Q1 | 2.1 | 2.3 | 10.0 | 21.0 | 9.9 | 9.8 | 12.1 | 12.8 | 15.4 | 7.5 | 7.4 | 7.3 | 3.6 | 5.0 | 13.1 | 13.2 |
| Q2 | 3.8 | 7.0 | 17.2 | 26.0 | 16.0 | 16.0 | 72.1 | 31.1 | 33.0 | 18.8 | 18.7 | 18.7 | 6.6 | 11.0 | 25.2 | 24.3 |
| Q3 | 5.2 | 11.2 | 21.0 | 28.0 | 31.5 | 30.9 | 41.0 | 30.9 | 33.0 | 20.1 | 20.1 | 19.7 | 6.4 | 12.5 | 26.4 | 26.4 |
| Q4 | 23.8 | 30.0 | 29.7 | 37.0 | 69.4 | 68.8 | 115 | 107 | 110 | 170 | 168 | 168 | 62.8 | 67.4 | 82.9 | 83.8 |
| Q5 | 53.1 | 76.8 | 74.7 | 79.0 | 153 | 153 | 210 | 156 | 158 | 159 | 160 | 160 | 82.7 | 104 | 141 | 141 |
| Q6 | 0.3 | 0.3 | 7.7 | 20.0 | 0.9 | 1.0 | 2.3 | 14.9 | 18.0 | 0.5 | 0.5 | 0.5 | 1.0 | 0.9 | 5.4 | 5.4 |
| Q7 | 2.1 | 2.3 | 10.1 | 21.0 | 10.1 | 10.4 | 12.9 | 13.0 | 15.1 | 9.5 | 9.5 | 8.2 | 4.2 | 5.3 | 14.5 | 14.5 |
| Q8 | 54.8 | 65.0 | 107 | 110 | 107 | 105 | 165 | 144 | 146 | 209 | 210 | 206 | 74.8 | 84.1 | 183 | 185 |
| Q9 | 78.7 | 91.9 | 131 | 148 | 148 | 145 | 300 | 209 | 211 | 262 | 262 | 261 | 118 | 131 | 237 | 239 |
| Q10 | 11.5 | 18.2 | 32.7 | 38.0 | 55.9 | 55.3 | 47.2 | 46.9 | 49.3 | 57.0 | 55.3 | 38.0 | 19.6 | 26.1 | 68.9 | 70.8 |
| Q11 | 13.6 | 21.2 | 38.5 | 43.0 | 60.4 | 63.4 | 52.8 | 56.4 | 58.7 | 59.9 | 60.9 | 45.9 | 25.5 | 33.2 | 75.2 | 75.4 |
| Q12 | 40.8 | 76.6 | 89.4 | 95.0 | 121 | 121 | 212 | 160 | 159 | 165 | 172 | 158 | 43.5 | 65.3 | 139 | 137 |
| Q13 | 67.8 | 95.6 | 112 | 119 | 237 | 240 | 328 | 265 | 267 | 259 | 254 | 244 | 123 | 148 | 216 | 218 |
| Q14 | 47.6 | 83.2 | 112 | 116 | 140 | 139 | 197 | 175 | 177 | 172 | 172 | 159 | 51.2 | 77.0 | 159 | 160 |
| Q15 | 21.4 | 27.3 | 38.9 | 44.0 | 112 | 111 | 161 | 134 | 136 | 195 | 196 | 198 | 47.5 | 54.5 | 104 | 104 |
| Q16 | 96.1 | 142 | 178 | 182 | 270 | 268 | 419 | 327 | 330 | 379 | 379 | 372 | 111 | 141 | 248 | 252 |
| Q17 | 6.7 | 10.9 | 14.4 | 26.0 | 29.1 | 30.5 | 37.2 | 261 | 262 | 379 | 380 | 375 | 108 | 137 | 36.8 | 36.9 |
| Q18 | 178 | 247 | 265 | 271 | 479 | 479 | 759 | 550 | 557 | 758 | 777 | 760 | 285 | 332 | 436 | 440 |
| Q19 | 1.9 | 4.0 | 9.8 | 21.0 | 19.3 | 19.5 | 23.2 | 11.0 | 13.2 | 17.6 | 17.5 | 16.6 | 1.6 | 2.5 | 21.1 | 21.1 |
| Q20 | 38.8 | 187 | 301 | 311 | 230 | 227 | 291 | 418 | 421 | 335 | 336 | 332 | 52.0 | 205 | 278 | 279 |
| Q21 | 47.7 | 214 | 346 | 364 | 267 | 265 | 298 | 394 | 399 | 355 | 349 | 334 | 56.8 | 239 | 287 | 287 |
| Q22 | 58.8 | 260 | 475 | 489 | 323 | 321 | 346 | 608 | 620 | 446 | 497 | 604 | 110 | 422 | 465 | 465 |
| Q23 | 10.4 | 26.1 | 68.3 | 76.0 | 35.6 | 36.9 | 61.5 | 154 | 158 | 73.3 | 60.2 | 1,995 | 13.3 | 32.3 | 146 | 150 |
| Q24 | 2.8 | 7.5 | 21.2 | 29.0 | 14.1 | 14.9 | 28.1 | 42.3 | 44.3 | 22.9 | 23.1 | 23.5 | 2.9 | 8.3 | 30.0 | 30.5 |
| Q25 | 7.8 | 31.3 | 91.9 | 97.0 | 59.1 | 59.2 | 71.7 | 95.4 | 95.2 | 63.2 | 64.5 | 64.0 | 12.5 | 36.4 | 60.4 | 60.0 |
| Q26 | 3.0 | 8.2 | 22.8 | 31.0 | 14.4 | 15.5 | 28.2 | 41.2 | 44.4 | 24.0 | 24.7 | 23.8 | 3.1 | 8.8 | 37.2 | 37.6 |
| Q27 | 55.8 | 211 | 294 | 295 | 245 | 240 | 351 | 355 | 364 | 339 | 334 | 310 | 55.4 | 220 | 268 | 268 |
| Q28 | 367 | 507 | 573 | 586 | 738 | 733 | 1,114 | 3,059 | 3,093 | 1,339 | 1,356 | 1,387 | 400 | 572 | 709 | 708 |
| Q29 | 5.4 | 8.1 | 20.1 | 28.0 | 15.0 | 15.1 | 45.8 | 26.5 | 28.8 | 21.7 | 22.2 | 21.5 | 5.1 | 8.9 | 31.0 | 30.2 |
| Q30 | 45.3 | 80.1 | 120 | 124 | 122 | 123 | 184 | 204 | 210 | 170 | 174 | 177 | 48.4 | 86.8 | 153 | 156 |
| Q31 | 43.1 | 89.0 | 133 | 142 | 153 | 147 | 192 | 241 | 247 | 170 | 171 | 179 | 57.7 | 109 | 163 | 166 |
| Q32 | 162 | 180 | 238 | 245 | 341 | 335 | 647 | 548 | 560 | 690 | 687 | 683 | 226 | 257 | 555 | 521 |
| Q33 | 183 | 411 | 481 | 482 | 692 | 691 | 1,005 | 754 | 768 | 972 | 971 | 1,000 | 217 | 385 | 758 | 751 |
| Q34 | 181 | 419 | 485 | 483 | 722 | 717 | 1,035 | 787 | 797 | 980 | 983 | 979 | 213 | 376 | 768 | 773 |
| Q35 | 24.0 | 28.1 | 38.5 | 43.0 | 100 | 100 | 134 | 130 | 133 | 189 | 186 | 178 | 48.9 | 55.0 | 99.7 | 101 |
| Q36 | 5.7 | 7.6 | 20.3 | 21.0 | 18.6 | 18.4 | 15.9 | 33.1 | 34.2 | 45.0 | 45.0 | 49.9 | 4.4 | 6.4 | 35.3 | 34.5 |
| Q37 | 3.3 | 4.0 | 11.3 | 12.0 | 7.7 | 7.9 | 9.2 | 18.6 | 20.8 | 21.1 | 20.2 | 19.2 | 2.6 | 3.4 | 23.8 | 23.6 |
| Q38 | 2.5 | 5.0 | 15.9 | 16.0 | 7.8 | 7.7 | 9.5 | 18.9 | 20.6 | 26.4 | 25.9 | 29.0 | 1.9 | 4.2 | 25.6 | 25.2 |
| Q39 | 11.1 | 15.8 | 27.9 | 37.0 | 35.7 | 35.6 | 29.7 | 59.8 | 62.0 | 85.0 | 86.2 | 92.8 | 8.9 | 11.7 | 59.9 | 59.2 |
| Q40 | 2.4 | 3.9 | 8.6 | 10.0 | 6.3 | 6.2 | 6.4 | 9.2 | 11.0 | 10.1 | 9.9 | 9.0 | 1.5 | 1.7 | 14.9 | 14.8 |
| Q41 | 2.3 | 3.5 | 7.9 | 9.0 | 5.5 | 5.4 | 6.2 | 8.8 | 10.6 | 9.5 | 9.6 | 9.0 | 1.4 | 1.5 | 14.7 | 14.7 |
| Q42 | 1.8 | 3.7 | 6.3 | 7.0 | 4.9 | 4.9 | 5.6 | 9.3 | 11.6 | 8.3 | 8.5 | 7.9 | 1.9 | 2.4 | 15.8 | 15.1 |
