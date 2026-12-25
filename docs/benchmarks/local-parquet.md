# TPC-H SF100 on local Parquet

Warm latency on an Apple M5 Pro laptop (18 threads, 64 GB), iceblood 1ffc6b3f, 2026-12-24, run in [Quixote](https://quixote.sh)'s own benchmark suite with iceblood added. All engines read the same local Parquet files (600 million lineitem rows, 23 GB); no Iceberg metadata or object storage is involved. All results are correct in every engine.

## Results

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache | Peak memory |
|---|---:|---:|---:|---:|
| **iceblood** | **11.7 s** | | | 26.6 GB |
| Quixote, hand-written plans | 15.9 s | 1.36x | 0.93x | 2.0 GB |
| **iceblood, no data cache** | **17.0 s** | | | 7.8 GB |
| Quixote, SQL | 18.3 s | 1.56x | 1.08x | 3.4 GB |
| Polars, hand-written plans | 23.1 s | 1.85x | 1.27x | 14.4 GB |
| DuckDB 2.0.1, metadata cache | 25.7 s | 2.16x | 1.49x | 8.8 GB |
| DuckDB 2.0.1 | 27.8 s | 2.31x | 1.59x | 7.5 GB |

- **Total** is the sum of the query times. **Speedup** is the geometric mean over the queries of the engine's time divided by iceblood's; below 1x iceblood is slower.
- **Without the data cache, iceblood is slower than Quixote's hand-written plans**: by total, by geometric mean, and on 13 of 22 queries. Q21 (0.59 s) and Q18 (0.49 s) cost the most.
- **With it**, iceblood is slower than the hand-written plans on Q18 (0.88 s vs. 0.50 s) and slightly slower than Quixote's SQL on Q4.
- **Memory**: iceblood has the highest peak with its data cache. Without it, the peak is still about four times that of Quixote's hand-written plans.

## Method

- **Rounds**: three. Before every engine the laptop cools down, and each round runs the engines in a different order, because an engine that starts on a cool laptop is otherwise favored.
- **Spread**: the speedup over Quixote's hand-written plans was 1.35x, 1.36x and 1.36x in the three rounds.
- **Data cache**: by default iceblood keeps data read from files in memory, decompressed pages included, up to a quarter of the machine's memory (`--cache-memory`). The other engines read the files again from the OS page cache. The rows without the data cache (`--cache-memory 0`) are the like-for-like comparison.
- **Hand-written plans**: Quixote and Polars run query plans written by hand for TPC-H, which skips SQL parsing and optimization. iceblood, DuckDB and Quixote's SQL row start from SQL text and go through their planners.
- **First runs** are not included. In an earlier run at SF10 on this laptop, iceblood 2bb1fd09 was slower than Quixote on the first run (0.77x to 0.85x), see [Quixote on local Parquet](quixote.md).

## Setup

| Engine | Version | Configuration |
|---|---|---|
| iceblood | 1ffc6b3f | Defaults; `--cache-memory 0` without the data cache |
| Quixote | main, aed2abd (0.5.1) | SQL over opened scans; one runtime, no memory limit |
| DuckDB | 2.0.1 | Defaults; the metadata cache row sets `parquet_metadata_cache = true` |

Each engine runs all queries in one process.
