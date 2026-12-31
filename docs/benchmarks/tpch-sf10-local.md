# TPC-H SF10 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 0.4.2, 2026-12-30, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (22 queries, 60 million lineitem rows); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine.

## Results

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **0.38&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **1.09&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 0.77&nbsp;s | 1.78x (slower&nbsp;on&nbsp;0) | 0.62x (slower&nbsp;on&nbsp;16) |
| Quixote 0.7.2, hand-written plans | 1.45&nbsp;s | 3.84x (slower&nbsp;on&nbsp;0) | 1.34x (slower&nbsp;on&nbsp;1) |
| blood_sql 0.1.0 (adf9c346) | 1.63&nbsp;s | 4.35x (slower&nbsp;on&nbsp;0) | 1.51x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL, PyPI package | 1.65&nbsp;s | 4.39x (slower&nbsp;on&nbsp;0) | 1.53x (slower&nbsp;on&nbsp;0) |
| Quixote 0.7.2, SQL | 1.67&nbsp;s | 4.43x (slower&nbsp;on&nbsp;0) | 1.54x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.2, our macOS build, no decompressed pages | 1.77&nbsp;s | 4.62x (slower&nbsp;on&nbsp;0) | 1.61x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 2.09&nbsp;s | 5.34x (slower&nbsp;on&nbsp;0) | 1.86x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 2.33&nbsp;s | 6.15x (slower&nbsp;on&nbsp;0) | 2.14x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 2.46&nbsp;s | 6.47x (slower&nbsp;on&nbsp;0) | 2.25x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 2.46&nbsp;s | 6.49x (slower&nbsp;on&nbsp;0) | 2.26x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 2.51&nbsp;s | 6.59x (slower&nbsp;on&nbsp;0) | 2.30x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 3.14&nbsp;s | 7.91x (slower&nbsp;on&nbsp;0) | 2.76x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown and reordering | 3.25&nbsp;s | 8.06x (slower&nbsp;on&nbsp;0) | 2.81x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 3.41&nbsp;s | 8.09x (slower&nbsp;on&nbsp;0) | 2.82x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 2.02&nbsp;s | 4.89x (slower&nbsp;on&nbsp;0) | 1.70x (slower&nbsp;on&nbsp;2) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 22 queries on which iceblood is slower.
- **Against Pivot**, iceblood is faster on all 22 queries, on Q2 by only 0.4 ms.
- **Without decompressed pages in either engine**, iceblood is faster than Pivot on all 22 queries, by 1.61x in the geometric mean.
- **With the data cache**, iceblood is faster than the remaining engines on all 22 queries.
- **Without it**, iceblood is slower than Quixote's hand-written plans on Q13 (69 ms vs. 59 ms), and faster than Quixote's SQL, blood_sql, Polars, DuckDB and DataFusion on all 22.
- **Lakeserve, keeps join tables**, is the last row because it isn't comparable: it keeps the hash tables of joins between runs, so a repeated query skips building them. Its authors publish their results with this setting, but with its condition cache on, which is off here.

## Method

As for [ClickBench](clickbench.md#method): three rounds with a different engine order in each and a cooled laptop, each query once untimed and three times timed per round. A query's time is the median of the three rounds' medians.

- **Data cache**: iceblood and Pivot keep decompressed pages in memory between queries. So does Lakeserve, but it makes no difference here. The other engines read the files again from the OS page cache.
- **Join tables**: iceblood runs with `--without join-cache`. By default it keeps the hash tables of joins over Iceberg tables between queries, which Quixote's suite doesn't allow.
- **Pivot**: our macOS build of its 0.1.2, without profile-guided optimization, because its authors release it for Linux only. See [ClickBench](clickbench.md#method).
- **Quixote**: its SQL row is built from source; the second one is the package its authors publish on PyPI.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text.
- **Sessions**: iceblood 0.4.2 was measured on 2026-12-30, 11:22 to 12:08 UTC, and Quixote 0.7.2 on 2026-12-31, 07:36 to 07:58 UTC, in three rounds each. The other rows are from 2026-12-29, with the same procedure. Pivot ran again beside both as a check: by the geometric mean, its times were 0.4% higher than on 2026-12-29 beside iceblood and 0.8% higher beside Quixote, and 0.5% and 1.5% higher without decompressed pages. The table shows its times from 2026-12-29.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 0.38&nbsp;s | 0.38&nbsp;s | 0.38&nbsp;s |
| iceblood, no data cache | 1.09&nbsp;s | 1.09&nbsp;s | 1.09&nbsp;s |
| Quixote, hand-written plans | 1.45&nbsp;s | 1.47&nbsp;s | 1.46&nbsp;s |
| Quixote, SQL | 1.68&nbsp;s | 1.67&nbsp;s | 1.66&nbsp;s |
| Quixote, SQL, PyPI package | 1.64&nbsp;s | 1.65&nbsp;s | 1.65&nbsp;s |
| blood_sql | 1.64&nbsp;s | 1.64&nbsp;s | 1.64&nbsp;s |
| Polars, hand-written plans | 2.09&nbsp;s | 2.08&nbsp;s | 2.08&nbsp;s |
| DuckDB, metadata cache | 2.34&nbsp;s | 2.33&nbsp;s | 2.34&nbsp;s |
| DuckDB | 2.52&nbsp;s | 2.50&nbsp;s | 2.51&nbsp;s |
| DataFusion, filter pushdown | 3.15&nbsp;s | 3.14&nbsp;s | 3.14&nbsp;s |
| DataFusion, filter pushdown and reordering | 3.24&nbsp;s | 3.24&nbsp;s | 3.25&nbsp;s |
| DataFusion | 3.40&nbsp;s | 3.42&nbsp;s | 3.42&nbsp;s |
| Pivot | 0.78&nbsp;s | 0.77&nbsp;s | 0.77&nbsp;s |
| Pivot, no decompressed pages | 1.77&nbsp;s | 1.78&nbsp;s | 1.80&nbsp;s |
| Lakeserve | 2.46&nbsp;s | 2.46&nbsp;s | 2.46&nbsp;s |
| Lakeserve, no data cache | 2.46&nbsp;s | 2.46&nbsp;s | 2.47&nbsp;s |
| Lakeserve, keeps join tables | 2.04&nbsp;s | 2.02&nbsp;s | 2.02&nbsp;s |

Totals differ by at most 1.8% between rounds.

## Per-query latency

Medians of the three rounds' medians, ms:

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | Quixote, SQL, PyPI package | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion, filter pushdown and reordering | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 41.4 | 63.0 | 75.6 | 75.8 | 74.9 | 103 | 208 | 104 | 111 | 166 | 165 | 170 | 94.0 | 120 | 131 | 130 | 129 |
| Q2 | 6.7 | 18.5 | 21.9 | 28.7 | 28.5 | 28.9 | 28.0 | 35.5 | 36.2 | 42.3 | 42.6 | 41.6 | 7.1 | 22.0 | 38.3 | 38.4 | 38.6 |
| Q3 | 19.5 | 53.8 | 69.2 | 67.9 | 70.3 | 64.1 | 101 | 110 | 118 | 109 | 123 | 113 | 24.3 | 68.1 | 101 | 100 | 101 |
| Q4 | 12.8 | 25.2 | 39.2 | 35.4 | 36.2 | 45.1 | 54.3 | 60.8 | 69.9 | 72.1 | 73.4 | 58.4 | 24.2 | 39.8 | 60.4 | 60.6 | 60.6 |
| Q5 | 18.4 | 70.3 | 89.4 | 93.0 | 90.8 | 75.2 | 120 | 119 | 126 | 145 | 144 | 190 | 31.2 | 97.8 | 127 | 126 | 128 |
| Q6 | 7.0 | 26.5 | 45.2 | 41.7 | 44.3 | 35.6 | 57.6 | 54.2 | 60.9 | 80.8 | 85.5 | 49.1 | 10.9 | 35.2 | 55.5 | 54.8 | 54.9 |
| Q7 | 21.4 | 73.3 | 91.0 | 92.7 | 92.2 | 81.4 | 118 | 122 | 129 | 161 | 173 | 244 | 23.3 | 88.2 | 130 | 131 | 131 |
| Q8 | 20.3 | 90.2 | 111 | 113 | 111 | 99.0 | 148 | 150 | 159 | 177 | 182 | 163 | 22.7 | 113 | 149 | 152 | 150 |
| Q9 | 36.1 | 112 | 138 | 142 | 142 | 134 | 178 | 240 | 248 | 310 | 381 | 254 | 91.1 | 180 | 246 | 245 | 281 |
| Q10 | 22.3 | 63.8 | 87.3 | 114 | 110 | 110 | 105 | 124 | 132 | 173 | 171 | 177 | 31.5 | 86.9 | 155 | 155 | 140 |
| Q11 | 4.3 | 10.4 | 12.8 | 22.0 | 22.2 | 16.0 | 14.5 | 24.7 | 25.5 | 29.7 | 30.3 | 27.2 | 7.5 | 19.9 | 28.7 | 28.6 | 27.9 |
| Q12 | 15.2 | 28.9 | 54.4 | 54.6 | 53.4 | 45.6 | 59.7 | 62.3 | 69.9 | 105 | 102 | 73.1 | 18.1 | 35.9 | 67.4 | 71.4 | 20.6 |
| Q13 | 32.5 | 68.8 | 58.7 | 82.1 | 81.8 | 89.7 | 102 | 180 | 181 | 163 | 158 | 137 | 81.4 | 127 | 112 | 112 | 112 |
| Q14 | 8.7 | 48.1 | 65.9 | 67.4 | 66.6 | 57.8 | 83.0 | 92.1 | 99.7 | 84.1 | 83.9 | 79.8 | 14.9 | 62.5 | 88.3 | 88.5 | 14.2 |
| Q15 | 11.6 | 50.7 | 71.6 | 75.7 | 74.4 | 110 | 84.9 | 88.2 | 95.0 | 190 | 192 | 159 | 15.8 | 62.5 | 173 | 174 | 172 |
| Q16 | 10.4 | 15.3 | 19.4 | 19.7 | 20.0 | 36.6 | 24.8 | 33.0 | 33.6 | 41.0 | 39.5 | 38.9 | 32.5 | 37.9 | 35.7 | 36.0 | 32.0 |
| Q17 | 8.4 | 45.3 | 68.6 | 102 | 101 | 75.6 | 76.6 | 120 | 135 | 123 | 122 | 296 | 16.1 | 91.2 | 127 | 128 | 57.2 |
| Q18 | 17.4 | 35.1 | 45.7 | 81.8 | 78.9 | 111 | 148 | 147 | 166 | 202 | 189 | 353 | 75.3 | 110 | 129 | 131 | 51.1 |
| Q19 | 11.2 | 49.5 | 65.4 | 66.5 | 64.3 | 66.8 | 91.8 | 96.4 | 103 | 144 | 148 | 143 | 17.7 | 65.7 | 101 | 100 | 101 |
| Q20 | 13.2 | 59.5 | 76.6 | 82.9 | 80.1 | 68.2 | 101 | 102 | 110 | 110 | 110 | 138 | 17.1 | 71.6 | 108 | 108 | 104 |
| Q21 | 34.2 | 61.8 | 131 | 188 | 185 | 164 | 160 | 234 | 261 | 476 | 494 | 465 | 90.0 | 202 | 263 | 261 | 91.3 |
| Q22 | 7.6 | 15.3 | 16.7 | 22.3 | 21.3 | 16.7 | 21.8 | 34.5 | 35.4 | 38.2 | 37.9 | 37.1 | 23.3 | 34.9 | 31.8 | 32.0 | 25.4 |
