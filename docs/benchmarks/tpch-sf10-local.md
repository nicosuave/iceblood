# TPC-H SF10 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 86904820, 2026-12-27, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood, [Pivot](https://github.com/pivotlake/pivot), [Lakeserve](https://github.com/contrastdata/lakeserve) and [blood_sql](https://github.com/pauldix/blood_sql) added. All engines read the same local Parquet files (22 queries, 60 million lineitem rows); no Iceberg metadata or object storage is involved. All 22 results are correct in every engine. [TPC-H SF100](local-parquet.md) has ten times the data.

## Results

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 86904820** | **0.48&nbsp;s** | | |
| **iceblood 86904820, no data cache** | **1.15&nbsp;s** | | |
| Pivot 0.1.1, our macOS build | 0.86&nbsp;s | 1.48x (slower&nbsp;on&nbsp;7) | 0.63x (slower&nbsp;on&nbsp;14) |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 1.51&nbsp;s | 3.06x (slower&nbsp;on&nbsp;0) | 1.29x (slower&nbsp;on&nbsp;1) |
| blood_sql 0.1.0 (adf9c346) | 1.64&nbsp;s | 3.34x (slower&nbsp;on&nbsp;0) | 1.41x (slower&nbsp;on&nbsp;0) |
| Quixote 0.5.1 (aed2abd9), SQL | 1.74&nbsp;s | 3.56x (slower&nbsp;on&nbsp;0) | 1.50x (slower&nbsp;on&nbsp;0) |
| Pivot 0.1.1, our macOS build, no decompressed pages | 2.02&nbsp;s | 3.98x (slower&nbsp;on&nbsp;0) | 1.68x (slower&nbsp;on&nbsp;0) |
| Polars 2.2.0, hand-written plans | 2.06&nbsp;s | 4.03x (slower&nbsp;on&nbsp;0) | 1.70x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1, metadata cache | 2.33&nbsp;s | 4.70x (slower&nbsp;on&nbsp;0) | 1.98x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1 | 2.39&nbsp;s | 4.83x (slower&nbsp;on&nbsp;0) | 2.04x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, no data cache | 2.39&nbsp;s | 4.83x (slower&nbsp;on&nbsp;0) | 2.04x (slower&nbsp;on&nbsp;0) |
| DuckDB 2.0.1 | 2.50&nbsp;s | 5.04x (slower&nbsp;on&nbsp;0) | 2.13x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0, filter pushdown | 3.15&nbsp;s | 5.96x (slower&nbsp;on&nbsp;0) | 2.51x (slower&nbsp;on&nbsp;0) |
| DataFusion 56.0.0 | 3.36&nbsp;s | 6.07x (slower&nbsp;on&nbsp;0) | 2.56x (slower&nbsp;on&nbsp;0) |
| Lakeserve 0.2.1, keeps join tables | 1.97&nbsp;s | 3.65x (slower&nbsp;on&nbsp;2) | 1.54x (slower&nbsp;on&nbsp;2) |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower. In parentheses: the number of the 22 queries on which iceblood is slower.
- **Against Pivot**, iceblood is faster on 15 of 22 queries, by the most on Q9 (40 ms vs. 129 ms), Q18, Q21, Q13 and Q1. It is slower on Q12 (25 ms vs. 20 ms), Q6, Q3, Q5, Q7, Q14 and Q11, by at most 5 ms.
- **Without decompressed pages in either engine**, iceblood is faster than Pivot on all 22 queries, by 1.68x in the geometric mean.
- **With the data cache**, iceblood is faster than the remaining engines on all 22 queries, except that Lakeserve with kept join tables wins Q12 and Q14.
- **Without it**, iceblood is slower than Quixote's hand-written plans on Q13 (68 ms vs. 65 ms), and faster than Quixote's SQL, blood_sql, Polars, DuckDB and DataFusion on all 22.
- **Lakeserve, keeps join tables**, is the last row because it isn't comparable: it keeps the hash tables of joins between runs, so a repeated query skips building them. Its authors publish their results with this setting, but with its condition cache on, which is off here.

## Method

As for [ClickBench](clickbench.md#method): three rounds with a rotated engine order and a cooled laptop, each query once untimed and three times timed per round, medians of the nine timed runs.

- **Sessions**: the rows are not from one session. iceblood 86904820 and Pivot took turns on 2026-12-27. DuckDB and the other engines were not run again beside them: their rows are from the 26th and 27th. An earlier iceblood build, 6bc7bb15, ran both beside 86904820 and in a session with DuckDB, with totals of 0.60 s in both; DuckDB took 2.49 s in that session and 2.50 s in the one reported. Pivot ran in both too, with 0.86 s each time.
- **Data cache**: iceblood and Pivot keep decompressed pages in memory between queries. So does Lakeserve, but it makes no difference here. The other engines read the files again from the OS page cache.
- **Pivot**: its authors release it for Linux only. We built this macOS version from the source of its 0.1.1, unchanged; there it reads files with ordinary calls instead of io_uring. It runs with `_RJEM_MALLOC_CONF=background_thread:false`, because the background thread of its allocator doesn't start on macOS. It is a server, and its times include a local round trip. By default it keeps compressed and decompressed pages and query plans, no results; the row without decompressed pages (`PIVOT_DECOMPRESSED_CACHE=false`) still keeps the compressed ones.
- **Lakeserve** is a server too, asked over a local connection. By default it keeps query results, the hash tables of joins, and which blocks of a file a filter matched nowhere. All three are off (`lakeserve.reuse.enabled=false`, `parquet.condition_cache_size_limit=0`), because Quixote's suite allows no engine to keep results or parts of them.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. The other rows start from SQL text.
- **First runs** are not included.

### Spread between rounds

Total of the per-query medians in each round:

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

| Engine | Round 1 | Round 2 | Round 3 |
|---|---:|---:|---:|
| iceblood | 0.47&nbsp;s | 0.48&nbsp;s | 0.48&nbsp;s |
| iceblood, no data cache | 1.14&nbsp;s | 1.16&nbsp;s | 1.16&nbsp;s |
| Quixote, hand-written plans | 1.50&nbsp;s | 1.51&nbsp;s | 1.51&nbsp;s |
| Quixote, SQL | 1.74&nbsp;s | 1.75&nbsp;s | 1.74&nbsp;s |
| blood_sql | 1.64&nbsp;s | 1.64&nbsp;s | 1.64&nbsp;s |
| Polars, hand-written plans | 2.08&nbsp;s | 2.06&nbsp;s | 2.06&nbsp;s |
| DuckDB, metadata cache | 2.33&nbsp;s | 2.32&nbsp;s | 2.33&nbsp;s |
| DuckDB | 2.50&nbsp;s | 2.51&nbsp;s | 2.50&nbsp;s |
| DataFusion, filter pushdown | 3.15&nbsp;s | 3.15&nbsp;s | 3.14&nbsp;s |
| DataFusion | 3.36&nbsp;s | 3.37&nbsp;s | 3.37&nbsp;s |
| Pivot | 0.84&nbsp;s | 0.87&nbsp;s | 0.87&nbsp;s |
| Pivot, no decompressed pages | 2.05&nbsp;s | 2.05&nbsp;s | 2.03&nbsp;s |
| Lakeserve | 2.39&nbsp;s | 2.39&nbsp;s | 2.40&nbsp;s |
| Lakeserve, no data cache | 2.40&nbsp;s | 2.39&nbsp;s | 2.40&nbsp;s |
| Lakeserve, keeps join tables | 1.97&nbsp;s | 1.97&nbsp;s | 1.97&nbsp;s |

Totals differ by at most 3.5% between rounds. With Pivot's times from the earlier session, iceblood's speedup against it is 1.49x instead of 1.48x, and with the better of the two for each query 1.46x.

## Per-query latency

Medians of nine runs, ms:

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: queries -->

| Query | iceblood | iceblood, no data cache | Quixote, hand-written plans | Quixote, SQL | blood_sql | Polars, hand-written plans | DuckDB, metadata cache | DuckDB | DataFusion, filter pushdown | DataFusion | Pivot | Pivot, no decompressed pages | Lakeserve | Lakeserve, no data cache | Lakeserve, keeps join tables |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q1 | 44.6 | 63.4 | 80.5 | 80.2 | 104 | 206 | 102 | 109 | 162 | 171 | 95.8 | 128 | 128 | 129 | 128 |
| Q2 | 8.2 | 19.9 | 22.5 | 31.0 | 29.0 | 27.1 | 35.5 | 36.1 | 41.4 | 40.8 | 9.0 | 24.8 | 37.5 | 37.6 | 37.9 |
| Q3 | 29.2 | 58.1 | 69.6 | 71.0 | 64.2 | 97.2 | 109 | 117 | 118 | 110 | 26.2 | 78.0 | 98.2 | 97.7 | 97.2 |
| Q4 | 16.0 | 25.6 | 40.6 | 36.8 | 44.3 | 53.2 | 60.3 | 68.4 | 69.9 | 56.6 | 26.0 | 45.0 | 57.2 | 57.2 | 57.1 |
| Q5 | 24.0 | 73.2 | 90.1 | 97.8 | 75.0 | 119 | 119 | 128 | 141 | 186 | 22.1 | 100 | 123 | 123 | 124 |
| Q6 | 14.8 | 33.5 | 42.2 | 42.5 | 36.0 | 53.5 | 54.2 | 60.9 | 79.7 | 46.9 | 11.7 | 39.9 | 52.5 | 52.3 | 53.1 |
| Q7 | 26.5 | 77.5 | 93.9 | 98.8 | 81.4 | 119 | 120 | 128 | 168 | 240 | 25.1 | 104 | 128 | 128 | 128 |
| Q8 | 25.4 | 94.7 | 111 | 116 | 98.8 | 144 | 150 | 157 | 178 | 160 | 26.7 | 132 | 146 | 146 | 146 |
| Q9 | 40.1 | 116 | 142 | 156 | 135 | 179 | 239 | 251 | 374 | 252 | 129 | 231 | 242 | 242 | 274 |
| Q10 | 29.0 | 69.5 | 89.2 | 113 | 110 | 101 | 123 | 132 | 167 | 178 | 40.2 | 98.0 | 150 | 149 | 138 |
| Q11 | 5.4 | 11.7 | 13.6 | 22.7 | 15.8 | 14.4 | 24.6 | 25.3 | 28.6 | 26.9 | 4.9 | 14.3 | 28.3 | 28.1 | 27.8 |
| Q12 | 24.6 | 36.6 | 55.3 | 55.0 | 45.6 | 61.4 | 62.0 | 69.4 | 95.4 | 69.1 | 19.6 | 39.6 | 64.6 | 65.6 | 19.9 |
| Q13 | 32.7 | 67.7 | 65.3 | 85.8 | 90.4 | 100 | 180 | 182 | 160 | 135 | 84.0 | 138 | 111 | 111 | 111 |
| Q14 | 16.8 | 54.7 | 75.5 | 69.5 | 57.7 | 81.1 | 93.2 | 98.4 | 79.9 | 75.9 | 15.9 | 75.5 | 85.0 | 85.4 | 14.3 |
| Q15 | 15.9 | 53.6 | 79.1 | 84.3 | 110 | 86.7 | 87.4 | 94.3 | 182 | 154 | 19.5 | 75.0 | 170 | 171 | 166 |
| Q16 | 12.2 | 17.5 | 22.7 | 24.0 | 36.9 | 24.6 | 32.3 | 33.9 | 39.1 | 39.0 | 38.6 | 46.9 | 35.3 | 35.0 | 31.5 |
| Q17 | 10.9 | 47.1 | 71.7 | 106 | 75.5 | 76.7 | 120 | 135 | 116 | 294 | 19.9 | 105 | 121 | 121 | 54.1 |
| Q18 | 19.7 | 36.4 | 46.4 | 79.9 | 112 | 146 | 146 | 165 | 184 | 357 | 80.0 | 123 | 126 | 127 | 48.9 |
| Q19 | 17.1 | 54.5 | 67.3 | 68.6 | 67.2 | 85.7 | 97.0 | 104 | 140 | 138 | 19.0 | 76.2 | 95.4 | 94.9 | 95.1 |
| Q20 | 16.8 | 62.1 | 77.3 | 82.1 | 67.5 | 98.4 | 101 | 109 | 103 | 133 | 19.0 | 86.5 | 105 | 104 | 101 |
| Q21 | 38.7 | 63.2 | 134 | 198 | 167 | 163 | 234 | 260 | 484 | 464 | 94.6 | 222 | 253 | 254 | 90.6 |
| Q22 | 8.4 | 16.0 | 17.0 | 23.5 | 16.6 | 21.1 | 34.2 | 35.4 | 35.6 | 34.0 | 28.9 | 38.9 | 31.6 | 31.6 | 24.9 |
