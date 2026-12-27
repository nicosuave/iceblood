# ZeroDuck on local Parquet

First-run and warm latency on ClickBench in a Linux ARM64 VM (18 CPUs, 40 GB) on an Apple M5 Pro laptop with 64 GB, iceblood 6bc7bb15, 2026-12-27. [ZeroDuck](https://github.com/kamikaz1k/zeroduck) runs on Linux only, so it can't join the [ClickBench report](clickbench.md) from macOS; here iceblood and DuckDB run in the same VM. The times aren't comparable with that report. All engines read the same local Parquet files.

ZeroDuck is a 74 kB executable written by hand. It runs 13 of the 43 ClickBench queries over 100 million rows and none of TPC-H's; the tables cover those 13. It always uses 8 threads, so iceblood and DuckDB ran with 18 and with 8. **Its times include starting its process**, once per query; those of the others don't.

Versions: iceblood 6bc7bb15, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: bars of First run, Warm by Threads -->

| Engine | Threads | First run | Warm | Speedup, first run | Speedup, warm |
|---|---|---:|---:|---:|---:|
| **iceblood 6bc7bb15** | 18 threads | **0.99&nbsp;s** | **0.59&nbsp;s** | | |
| **iceblood 6bc7bb15, no data cache** | 18 threads | **0.98&nbsp;s** | **0.91&nbsp;s** | | |
| ZeroDuck 5f97ac9 (uses 8) | 18 threads | 2.30&nbsp;s | 2.27&nbsp;s | 1.63x (slower&nbsp;on&nbsp;2) | 2.97x (slower&nbsp;on&nbsp;2) |
| DuckDB 2.0.1 | 18 threads | 2.01&nbsp;s | 1.74&nbsp;s | 2.09x (slower&nbsp;on&nbsp;0) | 2.35x (slower&nbsp;on&nbsp;0) |
| **iceblood 6bc7bb15** | 8 threads | **1.56&nbsp;s** | **0.86&nbsp;s** | | |
| **iceblood 6bc7bb15, no data cache** | 8 threads | **1.55&nbsp;s** | **1.48&nbsp;s** | | |
| ZeroDuck 5f97ac9 | 8 threads | 2.23&nbsp;s | 2.19&nbsp;s | 1.21x (slower&nbsp;on&nbsp;3) | 2.15x (slower&nbsp;on&nbsp;2) |
| DuckDB 2.0.1 | 8 threads | 3.10&nbsp;s | 2.87&nbsp;s | 2.11x (slower&nbsp;on&nbsp;0) | 2.40x (slower&nbsp;on&nbsp;0) |

- **First run** and **Warm** are sums of the query times. **Speedup** is iceblood's: the geometric mean over the queries of the engine's time divided by that of iceblood with its data cache and the same thread setting. In parentheses: the number of queries on which iceblood is slower.
- **ZeroDuck is faster than iceblood** on Q1 and Q7, which take it 3 ms, and with 8 threads also on the first run of Q10 (58 ms vs. 45 ms).
- **ZeroDuck keeps nothing** between queries, so iceblood without its data cache is the like-for-like comparison: warm, it is 2.31x faster with 18 threads and 1.62x with 8, where it is slower on Q1, Q7 and Q10.
- **The queries ZeroDuck runs**: Q0, Q1, Q4, Q5, Q7, Q8, Q10, Q12, Q13, Q14, Q20, Q36 and Q37. It rejects the rest, and stops on Q33 because its hash table has a fixed size.

## Method

- **Rounds**: three, each query of each engine run four times in a row. iceblood and DuckDB keep one process for the four runs, ZeroDuck starts one for each. **First run** is the median of the three first runs, **warm** the median of the rounds' fastest later runs. The files are in the VM's page cache.
- **Memory**: 22 GiB for iceblood and DuckDB, so that the files stay in the page cache of the 40 GB VM. ZeroDuck has no memory setting.
- **Clock**: iceblood reports its own time. DuckDB is called from Python and keeps footers (`parquet_metadata_cache`). ZeroDuck's time is that of its whole process.
- **Results** were compared with DuckDB's; all were correct.

### Spread between rounds

Total of the query times in each round, first run and warm:

| Engine | Threads | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|---:|
| iceblood | 18 | 0.98 s, 0.59 s | 0.97 s, 0.60 s | 1.01 s, 0.60 s |
| iceblood, no data cache | 18 | 0.95 s, 0.86 s | 0.98 s, 0.91 s | 0.99 s, 0.94 s |
| ZeroDuck | 18 | 2.21 s, 2.15 s | 2.35 s, 2.27 s | 2.38 s, 2.31 s |
| DuckDB | 18 | 1.94 s, 1.61 s | 2.01 s, 1.74 s | 2.09 s, 1.77 s |
| iceblood | 8 | 1.50 s, 0.84 s | 1.58 s, 0.87 s | 1.57 s, 0.87 s |
| iceblood, no data cache | 8 | 1.48 s, 1.42 s | 1.56 s, 1.49 s | 1.57 s, 1.49 s |
| ZeroDuck | 8 | 2.12 s, 2.12 s | 2.30 s, 2.19 s | 2.26 s, 2.21 s |
| DuckDB | 8 | 2.97 s, 2.75 s | 3.12 s, 2.87 s | 3.14 s, 2.90 s |

## Per-query latency

First run and warm, ms.

### 18 threads for iceblood and DuckDB

Versions: iceblood 6bc7bb15, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | ZeroDuck | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 5.2 | 0.4 | 4.6 | 0.4 | 77 | 75 | 18.3 | 0.8 |
| Q1 | 15.0 | 8.8 | 12.7 | 6.0 | 3.1 | 2.9 | 25 | 11.3 |
| Q4 | 47 | 38 | 50 | 41 | 144 | 138 | 147 | 125 |
| Q5 | 94 | 69 | 102 | 92 | 212 | 208 | 212 | 179 |
| Q7 | 14.8 | 8.2 | 14.1 | 10.9 | 2.9 | 2.7 | 25 | 14.1 |
| Q8 | 102 | 90 | 101 | 99 | 177 | 171 | 200 | 171 |
| Q10 | 45 | 30 | 41 | 34 | 48 | 48 | 73 | 48 |
| Q12 | 103 | 74 | 99 | 98 | 226 | 220 | 208 | 182 |
| Q13 | 143 | 102 | 138 | 131 | 296 | 299 | 313 | 293 |
| Q14 | 125 | 92 | 122 | 123 | 283 | 283 | 229 | 199 |
| Q20 | 255 | 62 | 254 | 253 | 776 | 768 | 485 | 466 |
| Q36 | 22 | 11.6 | 22 | 16.2 | 39 | 38 | 41 | 30 |
| Q37 | 13.9 | 8.6 | 16.7 | 11.2 | 19.3 | 17.9 | 32 | 17.4 |

### 8 threads for all

Versions: iceblood 6bc7bb15, ZeroDuck 5f97ac9, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-linux-vm)

<!-- chart: queries -->

| Query | iceblood | warm | iceblood, no data cache | warm | ZeroDuck | warm | DuckDB | warm |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Q0 | 3.6 | 0.5 | 4.6 | 0.4 | 73 | 71 | 19.7 | 0.8 |
| Q1 | 17.4 | 12.5 | 14.7 | 8.0 | 3.1 | 2.8 | 27 | 13.9 |
| Q4 | 68 | 51 | 66 | 62 | 129 | 133 | 207 | 191 |
| Q5 | 157 | 100 | 159 | 151 | 205 | 201 | 329 | 306 |
| Q7 | 16.3 | 9.6 | 15.5 | 12.6 | 2.9 | 2.7 | 27 | 14.9 |
| Q8 | 155 | 132 | 153 | 152 | 173 | 166 | 281 | 264 |
| Q10 | 58 | 38 | 54 | 51 | 45 | 45 | 92 | 74 |
| Q12 | 166 | 111 | 162 | 158 | 223 | 216 | 331 | 308 |
| Q13 | 214 | 148 | 212 | 207 | 302 | 287 | 516 | 483 |
| Q14 | 197 | 138 | 199 | 192 | 275 | 274 | 357 | 339 |
| Q20 | 471 | 96 | 471 | 463 | 747 | 734 | 841 | 829 |
| Q36 | 22 | 14.0 | 22 | 17.5 | 38 | 35 | 42 | 28 |
| Q37 | 14.4 | 9.5 | 14.8 | 10.8 | 18.4 | 17.8 | 30 | 16.3 |
