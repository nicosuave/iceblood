# TPC-H SF10 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 6bc7bb15, 2026-12-27, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (22 queries, 60 million lineitem rows); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine. [TPC-H SF100](local-parquet.md) has ten times the data.

## Results

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 6bc7bb15** | **0.60 s** | | |
| **iceblood 6bc7bb15, no data cache** | **1.22 s** | | |
| Pivot 0.1.1, our macOS build | 0.86 s | 1.17x (slower on 12) | 0.59x (slower on 15) |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 1.51 s | 2.41x (slower on 0) | 1.21x (slower on 2) |
| blood_sql 0.1.0 (adf9c346) | 1.64 s | 2.63x (slower on 0) | 1.32x (slower on 4) |
| Quixote 0.5.1 (aed2abd9), SQL | 1.74 s | 2.80x (slower on 0) | 1.41x (slower on 0) |
| Polars 2.2.0, hand-written plans | 2.06 s | 3.18x (slower on 0) | 1.60x (slower on 1) |
| Pivot 0.1.1, our macOS build, no decompressed pages | 2.06 s | 3.18x (slower on 0) | 1.60x (slower on 0) |
| DuckDB 2.0.1, metadata cache | 2.33 s | 3.70x (slower on 0) | 1.86x (slower on 0) |
| Lakeserve 0.2.1 | 2.39 s | 3.80x (slower on 0) | 1.91x (slower on 0) |
| Lakeserve 0.2.1, no data cache | 2.39 s | 3.80x (slower on 0) | 1.91x (slower on 0) |
| DuckDB 2.0.1 | 2.49 s | 3.96x (slower on 0) | 1.99x (slower on 0) |
| DataFusion 56.0.0, filter pushdown | 3.15 s | 4.69x (slower on 0) | 2.36x (slower on 0) |
| DataFusion 56.0.0 | 3.36 s | 4.78x (slower on 0) | 2.40x (slower on 0) |
| Lakeserve 0.2.1, keeps join tables | 1.97 s | 2.88x (slower on 2) | 1.45x (slower on 2) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 22 queries on which iceblood is slower.
- **Pivot is faster than iceblood on 12 of 22 queries**: Q5 (32 ms vs. 22 ms), Q12, Q7, Q3, Q8, Q20, Q6, Q14, Q15, Q19, Q2 and Q11. iceblood gains more on the others, such as Q9 (53 ms vs. 130 ms), Q21 (53 ms vs. 108 ms), Q18, Q13 and Q1.
- **Without decompressed pages in either engine**, iceblood is faster than Pivot on all 22 queries, by 1.60x in the geometric mean.
- **With the data cache**, iceblood is faster than the remaining engines on all 22 queries, except that Lakeserve with kept join tables wins Q12 and Q14.
- **Without it**, iceblood is slower than blood_sql on Q22 (21 ms vs. 17 ms), Q5, Q7 and Q8, than Quixote's hand-written plans on Q13 and Q22, by about 4 ms each, and than Polars on Q22, by less than 1 ms.
- **Lakeserve, keeps join tables**, is the last row because it isn't comparable: it keeps the hash tables of joins between runs, so a repeated query skips building them. Its authors publish their results with this setting, but with its condition cache on, which is off here.

## Method

As for [ClickBench](clickbench.md#method): three rounds with a rotated engine order and a cooled laptop, each query once untimed and three times timed per round, medians of the nine timed runs.

- **Sessions**: iceblood, Pivot and DuckDB ran on 2026-12-27, the other engines on the 26th and 27th beside an earlier iceblood build, 0ea162d1, and DuckDB. DuckDB's totals agree within 0.3%; that of 0ea162d1 was 0.58 s, and 1.20 s without the data cache.
- **Data cache**: iceblood and Pivot keep decompressed pages in memory between queries. So does Lakeserve, but it makes no difference here. The other engines read the files again from the OS page cache.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the source of its 0.1.1, unchanged; there it reads files with ordinary calls instead of io_uring. It runs with `_RJEM_MALLOC_CONF=background_thread:false`, because the background thread of its allocator doesn't start on macOS. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text.
- **First runs** are not included.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 0.60 s | 0.60 s | 0.60 s |
| iceblood, no data cache | 1.22 s | 1.22 s | 1.22 s |
| Quixote, hand-written plans | 1.50 s | 1.51 s | 1.51 s |
| Quixote, SQL | 1.74 s | 1.75 s | 1.74 s |
| blood_sql | 1.64 s | 1.64 s | 1.64 s |
| Polars, hand-written plans | 2.08 s | 2.06 s | 2.06 s |
| DuckDB, metadata cache | 2.33 s | 2.32 s | 2.33 s |
| DuckDB | 2.49 s | 2.50 s | 2.49 s |
| DataFusion, filter pushdown | 3.15 s | 3.15 s | 3.14 s |
| DataFusion | 3.36 s | 3.37 s | 3.37 s |
| Pivot | 0.87 s | 0.90 s | 0.90 s |
| Pivot, no decompressed pages | 2.43 s | 2.02 s | 2.04 s |
| Lakeserve | 2.39 s | 2.39 s | 2.40 s |
| Lakeserve, no data cache | 2.40 s | 2.39 s | 2.40 s |
| Lakeserve, keeps join tables | 1.97 s | 1.97 s | 1.97 s |

Pivot without decompressed pages took 20% longer in the first round than in the second. The other totals differ by at most 3.3%.

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood 6bc7bb15, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 50.3 | 67.2 | 80.5 | 80.2 | 104 | 206 | 102 | 110 | 162 | 171 | 94.9 | 144 | 128 | 129 | 128 |
| Q2 | 9.9 | 20.9 | 22.5 | 31.0 | 29.0 | 27.1 | 35.5 | 36.3 | 41.4 | 40.8 | 8.6 | 27.0 | 37.5 | 37.6 | 37.9 |
| Q3 | 33.4 | 62.4 | 69.6 | 71.0 | 64.2 | 97.2 | 109 | 117 | 118 | 110 | 26.1 | 77.5 | 98.2 | 97.7 | 97.2 |
| Q4 | 23.7 | 29.9 | 40.6 | 36.8 | 44.3 | 53.2 | 60.3 | 68.4 | 69.9 | 56.6 | 26.8 | 45.3 | 57.2 | 57.2 | 57.1 |
| Q5 | 32.2 | 78.4 | 90.1 | 97.8 | 75.0 | 119 | 119 | 127 | 141 | 186 | 22.4 | 112 | 123 | 123 | 124 |
| Q6 | 17.4 | 32.6 | 42.2 | 42.5 | 36.0 | 53.5 | 54.2 | 60.7 | 79.7 | 46.9 | 11.7 | 39.9 | 52.5 | 52.3 | 53.1 |
| Q7 | 34.7 | 83.1 | 93.9 | 98.8 | 81.4 | 119 | 120 | 129 | 168 | 240 | 25.8 | 105 | 128 | 128 | 128 |
| Q8 | 33.6 | 100 | 111 | 116 | 98.8 | 144 | 150 | 158 | 178 | 160 | 26.9 | 144 | 146 | 146 | 146 |
| Q9 | 52.6 | 121 | 142 | 156 | 135 | 179 | 239 | 247 | 374 | 252 | 130 | 231 | 242 | 242 | 274 |
| Q10 | 34.6 | 70.5 | 89.2 | 113 | 110 | 101 | 123 | 132 | 167 | 178 | 35.1 | 98.3 | 150 | 149 | 138 |
| Q11 | 6.4 | 12.6 | 13.6 | 22.7 | 15.8 | 14.4 | 24.6 | 25.5 | 28.6 | 26.9 | 5.9 | 13.1 | 28.3 | 28.1 | 27.8 |
| Q12 | 28.5 | 36.5 | 55.3 | 55.0 | 45.6 | 61.4 | 62.0 | 69.3 | 95.4 | 69.1 | 19.5 | 38.7 | 64.6 | 65.6 | 19.9 |
| Q13 | 35.1 | 69.7 | 65.3 | 85.8 | 90.4 | 100 | 180 | 182 | 160 | 135 | 84.0 | 140 | 111 | 111 | 111 |
| Q14 | 19.9 | 54.9 | 75.5 | 69.5 | 57.7 | 81.1 | 93.2 | 98.6 | 79.9 | 75.9 | 16.8 | 72.1 | 85.0 | 85.4 | 14.3 |
| Q15 | 21.7 | 58.1 | 79.1 | 84.3 | 110 | 86.7 | 87.4 | 94.4 | 182 | 154 | 19.3 | 76.4 | 170 | 171 | 166 |
| Q16 | 13.0 | 18.0 | 22.7 | 24.0 | 36.9 | 24.6 | 32.3 | 33.0 | 39.1 | 39.0 | 39.9 | 48.5 | 35.3 | 35.0 | 31.5 |
| Q17 | 17.8 | 51.1 | 71.7 | 106 | 75.5 | 76.7 | 120 | 134 | 116 | 294 | 18.2 | 101 | 121 | 121 | 54.1 |
| Q18 | 29.4 | 42.3 | 46.4 | 79.9 | 112 | 146 | 146 | 164 | 184 | 357 | 80.4 | 120 | 126 | 127 | 48.9 |
| Q19 | 20.1 | 54.9 | 67.3 | 68.6 | 67.2 | 85.7 | 97.0 | 103 | 140 | 138 | 18.8 | 80.3 | 95.4 | 94.9 | 95.1 |
| Q20 | 25.0 | 66.9 | 77.3 | 82.1 | 67.5 | 98.4 | 101 | 110 | 103 | 133 | 18.7 | 85.5 | 105 | 104 | 101 |
| Q21 | 52.6 | 66.5 | 134 | 198 | 167 | 163 | 234 | 259 | 484 | 464 | 108 | 225 | 253 | 254 | 90.6 |
| Q22 | 11.0 | 21.2 | 17.0 | 23.5 | 16.6 | 21.1 | 34.2 | 35.2 | 35.6 | 34.0 | 26.7 | 39.8 | 31.6 | 31.6 | 24.9 |
