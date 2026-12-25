# TPC-H SF100 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 1ffc6b3f, 2026-12-24, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood added. All engines read the same local Parquet files (600 million lineitem rows, 24.3 GB); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine.

## Results

Versions: iceblood 1ffc6b3f, Quixote 0.5.1 (main, aed2abd9), Polars 2.2.0, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache | Data cache | Peak memory |
|---|---:|---:|---:|---|---:|
| **iceblood 1ffc6b3f** | **11.7 s** | | | 25% of RAM | 26.6 GB |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 15.9 s | 1.36x | 0.93x | | 2.0 GB |
| **iceblood 1ffc6b3f, no data cache** | **17.0 s** | | | off | 7.8 GB |
| Quixote 0.5.1 (aed2abd9), SQL | 18.3 s | 1.56x | 1.08x | | 3.4 GB |
| Polars 2.2.0, hand-written plans | 23.1 s | 1.85x | 1.27x | | 14.4 GB |
| DuckDB 2.0.1, metadata cache | 25.7 s | 2.16x | 1.49x | | 8.8 GB |
| DuckDB 2.0.1 | 27.8 s | 2.31x | 1.59x | | 7.5 GB |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.
- **Without the data cache, iceblood is slower than Quixote's hand-written plans**: by total, by geometric mean, and on 13 of 22 queries (Q1 to Q5, Q9 to Q11, Q13, Q16, Q18, Q21, Q22). Q21 (0.59 s) and Q18 (0.49 s) cost the most. Quixote's SQL is faster on Q1, Q3, Q4, Q5, Q8 and Q18, and Polars on Q2, Q11 and Q22.
- **With it**, iceblood is slower than the hand-written plans on Q18 (0.88 s vs. 0.50 s), and slower than Quixote's SQL on Q4 and Q18.

## Method

- **Rounds**: three, with the engine order forward, reversed and rotated. Before every engine the laptop cools down to about 45 °C, because an engine that starts on a cool laptop is otherwise favored.
- **Runs**: each engine runs all queries in one process per round, each query once untimed and then three times timed. Query times are medians of the nine timed runs.
- **Files**: written by DuckDB 2.0.1 with ZSTD, 65,536 rows per row group, and no page index.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`). The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison. Peak memory is the highest of all engines with the data cache, and about four times that of Quixote's hand-written plans without it.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. iceblood, DuckDB and Quixote's SQL row start from SQL text and go through their planners.
- **First runs** are not included. In an earlier run at SF10 on this laptop, iceblood 2bb1fd09 was slower than Quixote on the first run (0.77x to 0.82x with opened scans), see [Quixote on local Parquet](quixote.md).

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 1ffc6b3f, Quixote 0.5.1 (main, aed2abd9), Polars 2.2.0, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 11.78 s | 11.64 s | 11.76 s |
| iceblood, no data cache | 16.90 s | 16.94 s | 17.33 s |
| Quixote, hand-written plans | 15.98 s | 15.78 s | 16.01 s |
| Quixote, SQL | 18.46 s | 18.25 s | 18.29 s |
| Polars, hand-written plans | 23.03 s | 23.09 s | 23.10 s |
| DuckDB, metadata cache | 25.71 s | 25.72 s | 26.05 s |
| DuckDB | 27.56 s | 27.92 s | 28.08 s |

Totals differ by at most 2.6% between rounds. Single queries can differ more: the largest gaps are DuckDB's on Q22 (22%) and Q21 (20%).

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 1ffc6b3f | Defaults; `--cache-memory 0` without the data cache |
| Quixote | main, aed2abd9 (reports 0.5.1) | SQL over opened scans; one runtime, no memory limit |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |
| Polars | 2.2.0 | Hand-written plans |

macOS 27.2.1.

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood 1ffc6b3f, Quixote 0.5.1 (main, aed2abd9), Polars 2.2.0, DuckDB 2.0.1 · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | Polars, hand-written plans | DuckDB, metadata cache | DuckDB |
|---|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 716 | 827 | 800 | 802 | 2,071 | 1,030 | 1,098 |
| Q2 | 78 | 174 | 139 | 194 | 143 | 217 | 223 |
| Q3 | 489 | 756 | 705 | 696 | 1,099 | 1,056 | 1,159 |
| Q4 | 368 | 457 | 382 | 353 | 575 | 595 | 681 |
| Q5 | 686 | 986 | 879 | 957 | 1,301 | 1,326 | 1,429 |
| Q6 | 287 | 431 | 452 | 443 | 543 | 569 | 648 |
| Q7 | 486 | 931 | 986 | 1,013 | 1,275 | 1,320 | 1,361 |
| Q8 | 731 | 1,253 | 1,275 | 1,252 | 1,587 | 1,706 | 1,823 |
| Q9 | 1,130 | 1,670 | 1,561 | 1,689 | 2,333 | 2,666 | 2,800 |
| Q10 | 564 | 894 | 871 | 1,146 | 1,057 | 1,392 | 1,434 |
| Q11 | 120 | 176 | 123 | 230 | 130 | 229 | 252 |
| Q12 | 458 | 582 | 583 | 589 | 598 | 659 | 765 |
| Q13 | 804 | 909 | 824 | 1,101 | 1,281 | 2,057 | 2,096 |
| Q14 | 533 | 723 | 864 | 806 | 966 | 1,030 | 1,133 |
| Q15 | 412 | 700 | 773 | 729 | 955 | 980 | 1,006 |
| Q16 | 127 | 144 | 142 | 162 | 191 | 243 | 241 |
| Q17 | 431 | 656 | 801 | 1,194 | 867 | 1,388 | 1,585 |
| Q18 | 884 | 991 | 500 | 851 | 1,698 | 1,866 | 2,197 |
| Q19 | 362 | 709 | 765 | 803 | 995 | 1,201 | 1,121 |
| Q20 | 571 | 814 | 868 | 903 | 1,093 | 1,288 | 1,226 |
| Q21 | 1,318 | 2,050 | 1,464 | 2,197 | 2,122 | 2,590 | 3,255 |
| Q22 | 169 | 183 | 181 | 200 | 181 | 321 | 306 |
