# ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 1ffc6b3f, 2026-12-24, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood added. All engines read the same local Parquet files (43 queries over 100 million rows, 10.9 GB in 100 files); no Iceberg metadata or object storage is involved. All 43 results are correct in every engine.

## Results

Versions: iceblood 1ffc6b3f, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 1ffc6b3f** | **5.23 s** | | |
| ClickHouse 26.12.2.9 | 5.43 s | 1.23x (slower on 15) | 0.96x (slower on 22) |
| **iceblood 1ffc6b3f, no data cache** | **6.95 s** | | |
| Quixote 0.5.1 (aed2abd9), SQL | 7.01 s | 1.15x (slower on 16) | 0.89x (slower on 26) |
| DuckDB 2.0.1, metadata cache | 10.69 s | 1.66x (slower on 5) | 1.28x (slower on 7) |
| DuckDB 2.0.1 | 10.86 s | 1.86x (slower on 1) | 1.44x (slower on 3) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 43 queries on which iceblood is slower.
- **Without the data cache, iceblood is slower than ClickHouse and Quixote** by geometric mean, although its total is just under Quixote's. Against ClickHouse, the aggregations Q28, Q34, Q33, Q5, Q18 and Q13 cost the most; against Quixote, the text searches Q22, Q23, Q27, Q20 and Q21.
- **With it, slower than ClickHouse** on Q4, Q5, Q12, Q13, Q14, Q15, Q16, Q18, Q28, Q30, Q32, Q33, Q34, Q35 and Q39.
- **With it, slower than Quixote** on Q0, Q1, Q2, Q5, Q6, Q7, Q14, Q23, Q25, Q29, Q30, Q36, Q37, Q39, Q41 and Q42.

## Method

- **Rounds**: three, with a rotated engine order. Before every engine the laptop cools down, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each query once untimed and then three times timed per round. Query times are medians of the nine timed runs. ClickHouse runs each query in a process of its own; the other engines run all queries in one process.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`), and uses more memory for it. The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Plans**: every engine starts from SQL text. Quixote has no hand-written plans for ClickBench.
- **Resolution**: ClickHouse's times are in whole milliseconds, which matters for the shortest queries.
- **File cache**: this series is older than [TPC-H SF100](local-parquet.md)'s and on another build. The files were in the OS page cache but not reloaded before each engine, and where macOS keeps their pages changes scan times, iceblood's most. The two series aren't comparable.
- **First runs** are not included.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 1ffc6b3f, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 5.27 s | 5.20 s | 5.23 s |
| iceblood, no data cache | 6.95 s | 6.91 s | 6.98 s |
| ClickHouse | 5.43 s | 5.42 s | 5.44 s |
| Quixote, SQL | 6.99 s | 7.04 s | 7.01 s |
| DuckDB, metadata cache | 10.74 s | 10.60 s | 10.69 s |
| DuckDB | 10.88 s | 10.83 s | 10.86 s |

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 1ffc6b3f | Defaults; `--cache-memory 0` without the data cache |
| ClickHouse | `clickhouse-local` 26.12.2.9 | 18 threads, query condition cache off, other caches at their defaults |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood 1ffc6b3f, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | ClickHouse | Quixote, SQL | DuckDB, metadata cache | DuckDB |
|---|---:|---:|---:|---:|---:|---:|
| Q0 | 6.4 | 6.5 | 21.0 | 1.8 | 0.9 | 9.9 |
| Q1 | 13.6 | 12.8 | 22.0 | 10.0 | 12.3 | 14.6 |
| Q2 | 20.6 | 21.6 | 27.0 | 16.1 | 29.8 | 32.3 |
| Q3 | 22.5 | 27.1 | 28.0 | 34.1 | 30.3 | 32.1 |
| Q4 | 72.2 | 78.3 | 37.0 | 77.5 | 106 | 109 |
| Q5 | 196 | 223 | 79.0 | 194 | 155 | 156 |
| Q6 | 16.4 | 16.7 | 20.0 | 10.9 | 14.3 | 17.0 |
| Q7 | 13.9 | 13.3 | 22.0 | 10.2 | 12.0 | 14.6 |
| Q8 | 103 | 110 | 111 | 112 | 143 | 144 |
| Q9 | 130 | 143 | 149 | 148 | 206 | 208 |
| Q10 | 33.2 | 38.4 | 37.0 | 64.0 | 45.5 | 47.5 |
| Q11 | 36.8 | 42.7 | 44.0 | 69.8 | 54.3 | 57.0 |
| Q12 | 112 | 137 | 95.0 | 133 | 158 | 159 |
| Q13 | 216 | 248 | 117 | 257 | 262 | 264 |
| Q14 | 163 | 190 | 118 | 159 | 171 | 173 |
| Q15 | 69.6 | 76.6 | 45.0 | 133 | 134 | 135 |
| Q16 | 219 | 259 | 185 | 321 | 323 | 325 |
| Q17 | 10.1 | 11.3 | 26.0 | 30.7 | 256 | 258 |
| Q18 | 365 | 405 | 273 | 568 | 548 | 552 |
| Q19 | 8.0 | 9.4 | 20.0 | 20.1 | 10.1 | 12.8 |
| Q20 | 146 | 297 | 313 | 229 | 421 | 423 |
| Q21 | 137 | 327 | 363 | 273 | 394 | 400 |
| Q22 | 213 | 468 | 490 | 329 | 607 | 623 |
| Q23 | 58.2 | 130 | 77.0 | 37.7 | 159 | 162 |
| Q24 | 9.0 | 19.9 | 30.0 | 14.4 | 41.3 | 44.1 |
| Q25 | 64.7 | 92.9 | 96.0 | 60.1 | 96.1 | 99.1 |
| Q26 | 9.0 | 19.8 | 31.0 | 14.6 | 42.3 | 45.2 |
| Q27 | 154 | 335 | 301 | 251 | 372 | 378 |
| Q28 | 814 | 845 | 588 | 958 | 3,077 | 3,100 |
| Q29 | 22.8 | 25.0 | 28.0 | 15.4 | 25.0 | 27.0 |
| Q30 | 142 | 171 | 127 | 137 | 192 | 195 |
| Q31 | 133 | 166 | 144 | 166 | 232 | 233 |
| Q32 | 337 | 362 | 245 | 445 | 536 | 543 |
| Q33 | 491 | 686 | 478 | 745 | 757 | 765 |
| Q34 | 490 | 701 | 483 | 762 | 788 | 801 |
| Q35 | 83.5 | 89.4 | 44.0 | 123 | 130 | 132 |
| Q36 | 19.5 | 29.8 | 21.0 | 15.1 | 32.1 | 34.8 |
| Q37 | 11.8 | 12.2 | 12.0 | 7.9 | 17.8 | 20.2 |
| Q38 | 7.3 | 18.1 | 17.0 | 8.0 | 18.7 | 20.8 |
| Q39 | 46.8 | 66.1 | 39.0 | 32.1 | 59.3 | 60.3 |
| Q40 | 5.5 | 5.4 | 10.0 | 5.7 | 8.6 | 10.5 |
| Q41 | 4.8 | 5.0 | 9.0 | 4.8 | 8.3 | 10.7 |
| Q42 | 5.4 | 5.6 | 7.0 | 4.1 | 9.0 | 11.5 |
