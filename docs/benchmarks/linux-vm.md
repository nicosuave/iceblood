# Pivot and ZeroDuck on local Parquet

First-run and warm latency in a Linux ARM64 VM (18 CPUs, 40 GB) on an Apple M5 Pro laptop with 64 GB, iceblood 0.2.0, 2026-12-26. [Pivot](https://github.com/pivotlake/pivot) and [ZeroDuck](https://github.com/kamikaz1k/zeroduck) are released for Linux only, so they can't join the [ClickBench](clickbench.md) and [TPC-H](local-parquet.md) reports from macOS; here iceblood and DuckDB run in the same VM. The times aren't comparable with those reports. All engines read the same local Parquet files.

## Pivot on ClickBench

43 queries over 100 million rows, 18 threads and 22 GiB of memory per engine. **Warm, Pivot is faster than iceblood**: on 33 of 43 queries, by 1.5x in the geometric mean.

Versions: iceblood 0.2.0, Pivot 0.1.1, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: bars of First run, Warm -->

| Engine | First run | Warm | Speedup, first run | Speedup, warm |
|---|---:|---:|---:|---:|
| **iceblood 0.2.0** | **5.59 s** | **3.84 s** | | |
| **iceblood 0.2.0, no data cache** | **5.60 s** | **5.17 s** | | |
| Pivot 0.1.1 | 5.45 s | 3.02 s | 0.86x (slower on 32) | 0.66x (slower on 33) |
| Pivot 0.1.1, no decompressed pages | 5.45 s | 4.90 s | 0.86x (slower on 29) | 1.03x (slower on 19) |
| DuckDB 2.0.1 | 13.95 s | 11.80 s | 2.35x (slower on 0) | 2.70x (slower on 0) |

- **First run** and **Warm** are sums of the query times. **Speedup** is iceblood's: the geometric mean over the queries of the engine's time divided by that of iceblood with its data cache; below 1x iceblood is slower. In parentheses: the number of queries on which iceblood is slower.
- **Warm, iceblood is furthest behind** on Q28 (592 ms vs. 429 ms), Q34 (359 ms vs. 228 ms), Q33 (342 ms vs. 220 ms), Q22 (221 ms vs. 115 ms), Q21 (153 ms vs. 59 ms) and Q27 (150 ms vs. 70 ms): groupings by URL and searches in text.
- **Warm, iceblood is ahead** on Q17 (10 ms vs. 109 ms), Q18 (240 ms vs. 330 ms), Q4 (40 ms vs. 71 ms), Q13, Q5, Q9 and Q15, and by 1 ms or less on Q0, Q6 and Q32.
- **Without decompressed pages in either engine**, iceblood is 1.28x slower in the geometric mean and slower on 33 queries. The totals are 5.17 s and 4.90 s.
- **First runs**: the totals are 3% apart. Pivot is faster on 32 queries; iceblood gains most on Q17, Q18 and Q22.

## Pivot on TPC-H SF10

22 queries, 60 million lineitem rows, 18 threads and 22 GiB of memory per engine.

Versions: iceblood 0.2.0, Pivot 0.1.1, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: bars of First run, Warm -->

| Engine | First run | Warm | Speedup, first run | Speedup, warm |
|---|---:|---:|---:|---:|
| **iceblood 0.2.0** | **1.90 s** | **0.87 s** | | |
| **iceblood 0.2.0, no data cache** | **1.89 s** | **1.77 s** | | |
| Pivot 0.1.1 | 2.06 s | 0.89 s | 1.01x (slower on 13) | 0.82x (slower on 15) |
| Pivot 0.1.1, no decompressed pages | 2.19 s | 2.00 s | 1.07x (slower on 13) | 2.09x (slower on 0) |
| DuckDB 2.0.1 | 3.06 s | 2.68 s | 1.58x (slower on 0) | 2.92x (slower on 0) |

- **Warm, Pivot is faster on 15 of 22 queries**, by the most on Q7 (53 ms vs. 26 ms), Q3 (53 ms vs. 28 ms) and Q5 (47 ms vs. 25 ms). iceblood is faster on Q9 (85 ms vs. 138 ms), Q21, Q13, Q1, Q18, Q16 and Q22. The first five of these are long, so the totals are 2% apart.
- **Without decompressed pages in either engine**, iceblood is 1.04x faster in the geometric mean and slower on 13 queries.
- **First runs** are level.

## ZeroDuck on ClickBench

ZeroDuck is a 74 kB executable written by hand. It runs 13 of the 43 ClickBench queries at this size and none of TPC-H's; the tables cover those 13. It always uses 8 threads, so iceblood and DuckDB ran with 18 and with 8. **Its times include starting its process**, once per query; those of the others don't.

Versions: iceblood 0.2.0, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: bars of First run, Warm by Threads -->

| Engine | Threads | First run | Warm | Speedup, first run | Speedup, warm |
|---|---|---:|---:|---:|---:|
| **iceblood 0.2.0** | 18 threads | **1.01 s** | **0.64 s** | | |
| **iceblood 0.2.0, no data cache** | 18 threads | **1.01 s** | **0.95 s** | | |
| ZeroDuck 5f97ac9 (uses 8) | 18 threads | 2.32 s | 2.28 s | 1.58x (slower on 2) | 2.60x (slower on 2) |
| DuckDB 2.0.1 | 18 threads | 2.04 s | 1.73 s | 2.06x (slower on 0) | 2.03x (slower on 0) |
| **iceblood 0.2.0** | 8 threads | **1.59 s** | **0.90 s** | | |
| **iceblood 0.2.0, no data cache** | 8 threads | **1.58 s** | **1.53 s** | | |
| ZeroDuck 5f97ac9 | 8 threads | 2.23 s | 2.19 s | 1.19x (slower on 3) | 2.04x (slower on 2) |
| DuckDB 2.0.1 | 8 threads | 3.12 s | 2.87 s | 2.11x (slower on 0) | 2.27x (slower on 0) |

- **ZeroDuck is faster than iceblood** on Q1 and Q7, which take it 3 ms, and with 8 threads also on the first run of Q10.
- **ZeroDuck keeps nothing** between queries, so iceblood without its data cache is the like-for-like comparison: warm, it is 2.17x faster with 18 threads and 1.50x with 8.
- **The queries ZeroDuck runs**: Q0, Q1, Q4, Q5, Q7, Q8, Q10, Q12, Q13, Q14, Q20, Q36 and Q37. It rejects the rest, and stops on Q33 because its hash table has a fixed size.

## Method

- **Rounds**: three, each query of each engine in a process of its own: the first run, then three more. **First run** is the median of the three first runs, **warm** the median of the rounds' fastest later runs. The files are in the VM's page cache.
- **Memory**: 22 GiB per engine, so that ClickBench's files stay in the page cache of the 40 GB VM. Pivot allocates its whole limit when it starts, so its peak of 22.3 GiB says little about what a query needs. iceblood's peak on ClickBench is 12.5 GiB, 7.4 GiB without the data cache, and DuckDB's 9.0 GiB. ZeroDuck has no memory setting.
- **What stays in memory**: iceblood keeps data read from files, decompressed pages included. Pivot keeps compressed and decompressed pages and query plans, no results. `PIVOT_DECOMPRESSED_CACHE=false`, a variable that its documentation doesn't mention, turns the decompressed pages off; the compressed ones stay in its memory.
- **Clock**: iceblood reports its own time. Pivot is a server; its time is that of `psql` over one connection, round trip included, as in its authors' ClickBench entry. Starting it and declaring its tables isn't timed. DuckDB is called from Python and keeps footers (`parquet_metadata_cache`).
- **Q28** on ClickBench calls Pivot's own `REGEXP_JIT_REPLACE`, as in its authors' entry.
- **Results** were compared with DuckDB's. ClickBench's Q24 can't be checked that way: it orders by a time that several rows share, so the engines may return different rows. In the third round ties weren't resolved for Q32 and Q38 to Q41; those queries passed in the first two. All other results were correct.

### Spread between rounds

Total of the query times in each round, first run and warm:

| Engine | Workload | Round 1 | Round 2 | Round 3 |
|---|---|---:|---:|---:|
| iceblood | ClickBench | 5.56 s, 3.85 s | 5.64 s, 3.91 s | 5.58 s, 3.83 s |
| iceblood, no data cache | ClickBench | 5.69 s, 5.23 s | 5.65 s, 5.25 s | 5.43 s, 5.10 s |
| Pivot | ClickBench | 5.88 s, 3.05 s | 5.60 s, 3.04 s | 5.39 s, 3.00 s |
| Pivot, no decompressed pages | ClickBench | 5.44 s, 4.88 s | 5.59 s, 4.98 s | 5.65 s, 4.89 s |
| DuckDB | ClickBench | 13.65 s, 11.78 s | 14.11 s, 12.03 s | 14.53 s, 11.72 s |
| iceblood | TPC-H | 1.84 s, 0.82 s | 1.90 s, 0.85 s | 2.09 s, 0.98 s |
| iceblood, no data cache | TPC-H | 1.82 s, 1.65 s | 1.86 s, 1.77 s | 2.11 s, 1.96 s |
| Pivot | TPC-H | 1.98 s, 0.85 s | 2.06 s, 0.89 s | 2.21 s, 0.96 s |
| Pivot, no decompressed pages | TPC-H | 2.10 s, 1.88 s | 2.25 s, 2.01 s | 2.31 s, 2.16 s |
| DuckDB | TPC-H | 2.91 s, 2.50 s | 3.06 s, 2.69 s | 3.44 s, 2.98 s |

On TPC-H every engine slowed from round to round, by 10% to 20% in all. The engines take turns within a round, so this affects all of them.

## Per-query latency

First run and warm, ms.

### Pivot on ClickBench

Versions: iceblood 0.2.0, Pivot 0.1.1, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | Pivot | warm | Pivot, no decompressed pages | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 5.6 | 0.6 | 4.3 | 0.5 | 5.2 | 0.8 | 5.8 | 1.5 | 21 | 0.9 |
| Q1 | 14.0 | 10.6 | 14.6 | 10.8 | 12.1 | 4.8 | 7.5 | 4.2 | 28 | 13.6 |
| Q2 | 26 | 10.4 | 22 | 14.7 | 15.7 | 7.6 | 17.0 | 12.0 | 47 | 30 |
| Q3 | 26 | 13.4 | 23 | 21 | 21 | 7.4 | 19.8 | 12.8 | 59 | 36 |
| Q4 | 56 | 40 | 53 | 46 | 80 | 71 | 80 | 76 | 163 | 130 |
| Q5 | 99 | 70 | 102 | 93 | 115 | 81 | 112 | 108 | 218 | 179 |
| Q6 | 5.4 | 1.3 | 6.4 | 1.4 | 4.8 | 1.4 | 5.5 | 0.4 | 30 | 18.2 |
| Q7 | 22 | 11.1 | 15.4 | 9.3 | 16.3 | 4.9 | 8.4 | 6.0 | 25 | 13.7 |
| Q8 | 108 | 93 | 102 | 101 | 105 | 86 | 111 | 97 | 254 | 178 |
| Q9 | 138 | 130 | 136 | 138 | 166 | 139 | 167 | 160 | 273 | 253 |
| Q10 | 37 | 32 | 39 | 32 | 42 | 24 | 38 | 29 | 91 | 51 |
| Q11 | 48 | 37 | 46 | 41 | 47 | 31 | 43 | 40 | 89 | 59 |
| Q12 | 111 | 79 | 108 | 104 | 80 | 48 | 89 | 75 | 225 | 183 |
| Q13 | 145 | 109 | 149 | 141 | 176 | 135 | 177 | 169 | 354 | 306 |
| Q14 | 135 | 104 | 135 | 134 | 96 | 57 | 103 | 85 | 235 | 210 |
| Q15 | 63 | 52 | 68 | 63 | 73 | 58 | 70 | 65 | 189 | 163 |
| Q16 | 194 | 148 | 190 | 184 | 170 | 126 | 171 | 166 | 489 | 457 |
| Q17 | 25 | 10.3 | 26 | 11.5 | 148 | 109 | 193 | 155 | 400 | 296 |
| Q18 | 318 | 240 | 308 | 277 | 446 | 330 | 403 | 374 | 828 | 623 |
| Q19 | 17.1 | 8.9 | 14.6 | 10.9 | 9.7 | 1.9 | 12.4 | 2.9 | 28 | 12.7 |
| Q20 | 281 | 122 | 270 | 257 | 230 | 54 | 225 | 214 | 488 | 451 |
| Q21 | 292 | 153 | 292 | 288 | 276 | 59 | 266 | 259 | 466 | 432 |
| Q22 | 375 | 221 | 381 | 342 | 495 | 115 | 468 | 471 | 756 | 671 |
| Q23 | 53 | 24 | 47 | 41 | 48 | 12.9 | 43 | 34 | 212 | 162 |
| Q24 | 18.5 | 9.8 | 17.6 | 14.9 | 12.2 | 2.9 | 12.3 | 8.6 | 68 | 48 |
| Q25 | 47 | 20 | 50 | 47 | 42 | 13.8 | 43 | 40 | 120 | 103 |
| Q26 | 18.0 | 7.2 | 19.0 | 15.1 | 13.0 | 3.4 | 14.9 | 9.9 | 80 | 46 |
| Q27 | 286 | 150 | 306 | 290 | 268 | 70 | 266 | 247 | 442 | 405 |
| Q28 | 777 | 592 | 793 | 775 | 595 | 429 | 637 | 616 | 3,282 | 3,235 |
| Q29 | 27 | 13.6 | 26 | 19.1 | 15.5 | 6.2 | 17.7 | 9.9 | 45 | 30 |
| Q30 | 134 | 114 | 137 | 134 | 103 | 59 | 102 | 97 | 254 | 216 |
| Q31 | 152 | 108 | 163 | 133 | 136 | 71 | 146 | 104 | 302 | 235 |
| Q32 | 358 | 260 | 352 | 266 | 400 | 261 | 428 | 284 | 766 | 597 |
| Q33 | 470 | 342 | 493 | 446 | 425 | 220 | 411 | 364 | 919 | 790 |
| Q34 | 495 | 359 | 483 | 484 | 429 | 228 | 400 | 397 | 1,286 | 866 |
| Q35 | 67 | 62 | 71 | 68 | 71 | 61 | 70 | 66 | 164 | 143 |
| Q36 | 29 | 15.6 | 25 | 21 | 10.8 | 4.1 | 12.5 | 7.4 | 49 | 33 |
| Q37 | 18.4 | 11.1 | 15.6 | 13.0 | 9.1 | 2.9 | 8.0 | 4.6 | 35 | 18.3 |
| Q38 | 16.1 | 6.0 | 17.3 | 15.5 | 8.8 | 2.1 | 9.5 | 4.6 | 29 | 17.0 |
| Q39 | 48 | 33 | 49 | 44 | 18.4 | 9.9 | 19.2 | 13.9 | 69 | 59 |
| Q40 | 11.8 | 4.5 | 9.1 | 5.0 | 6.2 | 2.2 | 6.2 | 2.6 | 25 | 8.6 |
| Q41 | 9.3 | 5.1 | 10.1 | 7.6 | 8.2 | 2.9 | 8.4 | 2.9 | 22 | 9.9 |
| Q42 | 10.6 | 5.8 | 11.8 | 6.4 | 6.0 | 3.5 | 5.8 | 3.5 | 20 | 8.7 |

### Pivot on TPC-H SF10

Versions: iceblood 0.2.0, Pivot 0.1.1, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | Pivot | warm | Pivot, no decompressed pages | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 96 | 66 | 94 | 90 | 138 | 102 | 135 | 134 | 128 | 118 |
| Q2 | 44 | 18.0 | 43 | 37 | 30 | 6.8 | 35 | 23 | 66 | 40 |
| Q3 | 94 | 53 | 101 | 93 | 83 | 28 | 81 | 77 | 147 | 127 |
| Q4 | 52 | 31 | 51 | 46 | 52 | 25 | 50 | 43 | 85 | 71 |
| Q5 | 131 | 47 | 111 | 113 | 111 | 25 | 104 | 98 | 141 | 131 |
| Q6 | 49 | 22 | 46 | 40 | 43 | 11.8 | 44 | 38 | 74 | 61 |
| Q7 | 120 | 53 | 123 | 114 | 113 | 26 | 109 | 103 | 156 | 135 |
| Q8 | 149 | 47 | 155 | 144 | 141 | 30 | 144 | 131 | 181 | 168 |
| Q9 | 179 | 85 | 178 | 179 | 262 | 138 | 258 | 242 | 305 | 283 |
| Q10 | 117 | 53 | 119 | 113 | 104 | 37 | 112 | 98 | 162 | 146 |
| Q11 | 25 | 11.0 | 26 | 19.0 | 16.8 | 6.4 | 21 | 12.9 | 49 | 30 |
| Q12 | 66 | 38 | 60 | 57 | 48 | 20 | 48 | 41 | 78 | 68 |
| Q13 | 99 | 53 | 97 | 97 | 151 | 95 | 157 | 140 | 239 | 218 |
| Q14 | 75 | 24 | 80 | 86 | 77 | 17.0 | 77 | 69 | 117 | 103 |
| Q15 | 79 | 27 | 76 | 75 | 76 | 18.7 | 74 | 71 | 117 | 96 |
| Q16 | 36 | 23 | 37 | 32 | 47 | 38 | 49 | 45 | 66 | 38 |
| Q17 | 69 | 23 | 73 | 67 | 75 | 18.1 | 102 | 93 | 148 | 134 |
| Q18 | 75 | 41 | 78 | 70 | 118 | 76 | 132 | 120 | 200 | 173 |
| Q19 | 82 | 32 | 86 | 75 | 84 | 21 | 83 | 77 | 124 | 112 |
| Q20 | 102 | 41 | 103 | 91 | 97 | 19.9 | 95 | 80 | 131 | 114 |
| Q21 | 115 | 63 | 108 | 101 | 158 | 105 | 244 | 231 | 295 | 277 |
| Q22 | 48 | 17.9 | 42 | 36 | 38 | 25 | 40 | 37 | 57 | 42 |

### ZeroDuck on ClickBench, 18 threads for the others

Versions: iceblood 0.2.0, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | ZeroDuck | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 4.9 | 0.6 | 5.1 | 0.5 | 76 | 74 | 16.7 | 0.8 |
| Q1 | 17.3 | 10.4 | 14.1 | 6.4 | 3.1 | 2.9 | 25 | 11.6 |
| Q4 | 49 | 41 | 49 | 44 | 135 | 137 | 142 | 127 |
| Q5 | 100 | 70 | 96 | 93 | 216 | 209 | 201 | 175 |
| Q7 | 15.2 | 11.0 | 19.6 | 10.6 | 3.0 | 2.8 | 29 | 14.0 |
| Q8 | 111 | 88 | 102 | 100 | 176 | 171 | 196 | 170 |
| Q10 | 38 | 33 | 37 | 34 | 48 | 48 | 75 | 49 |
| Q12 | 108 | 78 | 107 | 100 | 227 | 224 | 206 | 175 |
| Q13 | 141 | 112 | 146 | 139 | 302 | 300 | 347 | 297 |
| Q14 | 129 | 99 | 123 | 127 | 285 | 282 | 241 | 198 |
| Q20 | 260 | 71 | 268 | 258 | 789 | 772 | 482 | 468 |
| Q36 | 24 | 15.6 | 26 | 20 | 37 | 36 | 50 | 29 |
| Q37 | 15.7 | 11.3 | 16.2 | 13.1 | 19.7 | 19.5 | 30 | 17.3 |

### ZeroDuck on ClickBench, 8 threads for all

Versions: iceblood 0.2.0, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | ZeroDuck | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 5.1 | 0.5 | 4.2 | 0.5 | 74 | 73 | 19.3 | 0.7 |
| Q1 | 16.2 | 9.1 | 15.1 | 9.4 | 3.1 | 2.9 | 29 | 13.7 |
| Q4 | 67 | 53 | 69 | 65 | 134 | 131 | 203 | 189 |
| Q5 | 161 | 102 | 155 | 151 | 204 | 203 | 332 | 303 |
| Q7 | 17.5 | 12.0 | 16.3 | 13.8 | 2.9 | 2.7 | 30 | 14.5 |
| Q8 | 156 | 132 | 156 | 154 | 170 | 165 | 284 | 268 |
| Q10 | 56 | 40 | 54 | 51 | 46 | 45 | 93 | 75 |
| Q12 | 173 | 116 | 171 | 163 | 222 | 218 | 331 | 309 |
| Q13 | 221 | 153 | 220 | 216 | 293 | 291 | 513 | 487 |
| Q14 | 205 | 149 | 213 | 204 | 287 | 273 | 364 | 341 |
| Q20 | 477 | 110 | 473 | 469 | 736 | 732 | 849 | 825 |
| Q36 | 20 | 15.8 | 21 | 21 | 37 | 36 | 47 | 29 |
| Q37 | 13.2 | 10.8 | 13.5 | 12.9 | 18.3 | 17.7 | 30 | 17.0 |
