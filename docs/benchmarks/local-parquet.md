# TPC-H SF100 and ClickBench on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 1ffc6b3f, 2026-12-24, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood added. All engines read the same local Parquet files; no Iceberg metadata or object storage is involved.

> [!NOTE]
> These are the results of one round; every time is the median of three warm runs in it. Two more rounds are to follow.

## TPC-H SF100

600 million lineitem rows, 23 GB of Parquet. All 22 results are correct in every engine.

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache | Peak memory |
|---|---:|---:|---:|---:|
| **iceblood** | **11.2 s** | | | 26.8 GB |
| **iceblood, no data cache** | **17.2 s** | | | 7.8 GB |
| Quixote, hand-written plans | 18.9 s | 1.69x (slower on 2) | 1.10x (slower on 6) | 2.1-3.0 GB |
| Quixote, SQL | 22.4 s | 1.93x (slower on 1) | 1.26x (slower on 3) | 2.1-3.0 GB |
| Polars, hand-written plans | 28.8 s | 2.41x | 1.57x (slower on 1) | 14.1 GB |
| DuckDB 2.0.1 | 31.4 s | 2.68x | 1.75x | 7.5-7.9 GB |
| DuckDB 2.0.1, metadata cache | 31.7 s | 2.73x | 1.78x | 7.5-7.9 GB |

- **Slower than Quixote with the data cache**: Q13 (791 ms vs. 726 ms for the hand-written plan) and Q18 (866 ms vs. 597 ms hand-written, 773 ms SQL).
- **Slower than Quixote without it**: Q8, Q11, Q13, Q18, Q20 and Q21 against the hand-written plans; Q1, Q12 and Q18 against its SQL. Polars is faster on Q11.

## ClickBench

43 queries over 100 million rows.

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood** | **5.3 s** | | |
| ClickHouse 26.12.2 | 6.0 s | 1.29x (slower on 13) | 0.97x (slower on 21) |
| **iceblood, no data cache** | **7.3 s** | | |
| Quixote, SQL | 9.4 s | 1.49x (slower on 10) | 1.12x (slower on 18) |
| DuckDB 2.0.1 | 11.4 s | 1.95x (slower on 1) | 1.46x (slower on 2) |

- **Slower than ClickHouse without the data cache**, by total and by geometric mean. The largest gaps are aggregations over many distinct values: Q28, Q33, Q34, Q5, Q13 and Q32.
- **Slower than ClickHouse with it**: Q4, Q5, Q12 to Q16, Q18, Q28, Q30, Q32, Q35 and Q39.

## Reading the results

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`). The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. iceblood, DuckDB, ClickHouse and Quixote's SQL rows start from SQL text and go through their planners.
- **DuckDB, metadata cache** has `parquet_metadata_cache` enabled.
- **First runs** are not included. In an earlier run at SF10 on this laptop, iceblood 2bb1fd09 was slower than Quixote on the first run (0.77x to 0.85x), see [Quixote on local Parquet](quixote.md).

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 1ffc6b3f | Defaults; `--cache-memory 0` without the data cache |
| Quixote | main, aed2abd (0.5.1) | SQL over opened scans; one runtime, no memory limit |
| DuckDB | 2.0.1 | Defaults; the metadata cache rows set `parquet_metadata_cache = true` |
| ClickHouse | `clickhouse-local` 26.12.2.9 | 18 threads, query condition cache off, other caches at their defaults |

ClickHouse runs each query in a process of its own, with one untimed run before the three timed ones. The other engines run all queries in one process.

## Per-query latency

### TPC-H SF100, ms

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | Polars, hand-written plans | DuckDB, metadata cache | DuckDB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 674 | 884 | 1,110 | 829 | 3,367 | 1,316 | 1,264 |
| Q2 | 75 | 185 | 191 | 201 | 208 | 324 | 258 |
| Q3 | 469 | 790 | 985 | 804 | 1,479 | 1,567 | 1,307 |
| Q4 | 356 | 460 | 513 | 481 | 785 | 825 | 791 |
| Q5 | 703 | 1,040 | 1,241 | 1,380 | 1,291 | 1,892 | 1,695 |
| Q6 | 253 | 427 | 586 | 605 | 764 | 533 | 662 |
| Q7 | 443 | 983 | 1,293 | 1,387 | 1,710 | 1,816 | 1,440 |
| Q8 | 674 | 1,302 | 1,226 | 1,309 | 2,039 | 2,311 | 1,892 |
| Q9 | 1,120 | 1,722 | 2,044 | 2,300 | 2,812 | 3,512 | 3,264 |
| Q10 | 514 | 884 | 1,021 | 1,481 | 1,355 | 1,383 | 1,410 |
| Q11 | 117 | 179 | 144 | 200 | 165 | 332 | 250 |
| Q12 | 429 | 569 | 674 | 564 | 749 | 844 | 838 |
| Q13 | 791 | 939 | 726 | 1,432 | 1,599 | 2,598 | 2,528 |
| Q14 | 493 | 713 | 919 | 1,009 | 872 | 915 | 1,033 |
| Q15 | 399 | 680 | 920 | 987 | 1,207 | 1,205 | 1,197 |
| Q16 | 121 | 141 | 158 | 183 | 228 | 277 | 285 |
| Q17 | 406 | 632 | 967 | 1,517 | 1,124 | 1,751 | 1,948 |
| Q18 | 866 | 993 | 597 | 773 | 2,102 | 2,283 | 2,562 |
| Q19 | 344 | 690 | 907 | 1,040 | 896 | 970 | 1,090 |
| Q20 | 546 | 784 | 774 | 1,152 | 1,352 | 1,469 | 1,641 |
| Q21 | 1,261 | 1,995 | 1,691 | 2,615 | 2,466 | 3,257 | 3,726 |
| Q22 | 165 | 180 | 208 | 185 | 243 | 283 | 296 |

### ClickBench, ms

| Query | iceblood | iceblood, no data cache | ClickHouse | Quixote, SQL | DuckDB |
|---|---:|---:|---:|---:|---:|
| Q0 | 7.0 | 6.8 | 22.0 | 2.0 | 9.6 |
| Q1 | 13.9 | 13.1 | 22.0 | 10.0 | 14.9 |
| Q2 | 20.6 | 22.7 | 27.0 | 16.2 | 33.4 |
| Q3 | 23.4 | 27.9 | 30.0 | 32.3 | 35.9 |
| Q4 | 74.6 | 80.9 | 38.0 | 81.6 | 121 |
| Q5 | 193 | 217 | 87.0 | 254 | 180 |
| Q6 | 16.9 | 17.0 | 21.0 | 14.3 | 18.7 |
| Q7 | 14.2 | 14.3 | 22.0 | 12.8 | 15.3 |
| Q8 | 101 | 113 | 115 | 147 | 166 |
| Q9 | 134 | 148 | 155 | 210 | 237 |
| Q10 | 33.5 | 40.0 | 41.0 | 88.6 | 54.0 |
| Q11 | 37.8 | 43.8 | 46.0 | 91.5 | 62.5 |
| Q12 | 109 | 142 | 104 | 178 | 185 |
| Q13 | 213 | 254 | 130 | 365 | 301 |
| Q14 | 160 | 193 | 130 | 228 | 200 |
| Q15 | 68.9 | 76.7 | 49.0 | 187 | 152 |
| Q16 | 217 | 256 | 202 | 484 | 371 |
| Q17 | 10.4 | 12.0 | 24.0 | 45.4 | 298 |
| Q18 | 333 | 420 | 300 | 795 | 613 |
| Q19 | 8.1 | 10.3 | 20.0 | 28.7 | 13.5 |
| Q20 | 140 | 328 | 364 | 360 | 487 |
| Q21 | 135 | 359 | 417 | 398 | 450 |
| Q22 | 209 | 509 | 570 | 469 | 679 |
| Q23 | 54.5 | 109 | 84.0 | 49.9 | 178 |
| Q24 | 9.2 | 21.4 | 33.0 | 19.8 | 47.6 |
| Q25 | 65.0 | 101 | 110 | 78.5 | 108 |
| Q26 | 9.2 | 21.5 | 34.0 | 19.1 | 43.6 |
| Q27 | 153 | 360 | 342 | 349 | 384 |
| Q28 | 829 | 934 | 652 | 1,066 | 3,103 |
| Q29 | 23.5 | 27.1 | 31.0 | 19.0 | 32.0 |
| Q30 | 143 | 184 | 139 | 164 | 220 |
| Q31 | 135 | 176 | 156 | 183 | 254 |
| Q32 | 410 | 370 | 248 | 522 | 555 |
| Q33 | 503 | 702 | 503 | 1,084 | 742 |
| Q34 | 489 | 711 | 513 | 1,070 | 783 |
| Q35 | 84.4 | 91.8 | 45.0 | 163 | 129 |
| Q36 | 19.1 | 31.8 | 23.0 | 21.4 | 33.1 |
| Q37 | 11.9 | 13.0 | 12.0 | 11.8 | 20.0 |
| Q38 | 8.0 | 18.6 | 18.0 | 12.8 | 20.7 |
| Q39 | 47.5 | 69.6 | 41.0 | 42.8 | 59.3 |
| Q40 | 5.9 | 5.9 | 10.0 | 7.6 | 10.3 |
| Q41 | 5.0 | 5.5 | 9.0 | 7.0 | 10.3 |
| Q42 | 6.0 | 6.1 | 7.0 | 5.7 | 10.9 |
