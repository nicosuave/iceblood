# Benchmarks

Every report states the build, data size and machine it was measured on, how each engine was configured, and where iceblood is slower. All iceblood times start from
SQL text and go through its planner.

## Reports

| Report | Workload | Machine | iceblood |
|---|---|---|---|
| [Methodology](methodology.md) | Engine versions, settings and commands of every report, and what favors which engine | All | All |
| [TPC-H SF100 on local Parquet](local-parquet.md) | 22 queries, 600M lineitem rows, 24 GB of Parquet, warm and first run; Pivot, Quixote, Lakeserve, Polars, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | 0.4.2, 2026-12-30 |
| [TPC-H SF10 on local Parquet](tpch-sf10-local.md) | 22 queries, 60M lineitem rows; Pivot, Quixote, Lakeserve, Polars, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | 0.4.2, 2026-12-30 |
| [ClickBench on local Parquet](clickbench.md) | 43 queries, 100M rows, warm and first run; Pivot, ClickHouse, Quixote, Lakeserve, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | 0.4.2, 2026-12-30 |
| [TPC-H SF10 on Iceberg in R2](tpch-sf10.md) | 22 queries on Iceberg tables in Cloudflare R2; Pivot, Lakeserve, DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 32 GB per engine | 0.4.2, 2026-12-30 |
| [TPC-DS SF10 on Iceberg in R2](tpcds-sf10.md) | 99 queries on Iceberg tables in Cloudflare R2; Pivot, Lakeserve, DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 32 GB per engine | 0.4.2, 2026-12-30 |
| [TPC-H SF100 on Iceberg in R2](tpch-sf100.md) | 22 queries on Iceberg tables in Cloudflare R2; Pivot, Lakeserve, DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 64 GB per engine | 0.4.2, 2026-12-31 |
| [TPC-DS SF100 on Iceberg in R2](tpcds-sf100.md) | 99 queries on Iceberg tables in Cloudflare R2; Pivot, Lakeserve, DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 64 GB per engine | 0.4.2, 2026-12-31 |

<!-- the site ends here -->

## Results

### Local Parquet: TPC-H SF100

Total time of the 22 queries, warm, on an Apple M5 Pro laptop with 18 threads and 64 GB (600M lineitem rows, 24.3 GB of Parquet; iceblood 0.4.2, 2026-12-30; lower is better):

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.2, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **4.27&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **11.00&nbsp;s** | | |
| Quixote 0.7.2, hand-written plans | 15.06&nbsp;s | 4.07x | 1.39x |
| Quixote 0.7.2, SQL | 17.61&nbsp;s | 4.76x | 1.63x |
| Pivot 0.1.2, our macOS build | 21.59&nbsp;s | 4.04x | 1.38x |
| blood_sql 0.1.0 (adf9c346) | 21.67&nbsp;s | 5.55x | 1.89x |
| Polars 2.2.0, hand-written plans | 23.15&nbsp;s | 5.90x | 2.01x |
| Pivot 0.1.2, our macOS build, no decompressed pages | 23.66&nbsp;s | 5.98x | 2.04x |
| DuckDB 2.0.1, metadata cache | 26.27&nbsp;s | 6.97x | 2.38x |
| DuckDB 2.0.1 | 28.55&nbsp;s | 7.46x | 2.55x |
| Lakeserve 0.2.1, no data cache | 33.77&nbsp;s | 8.71x | 2.97x |
| Lakeserve 0.2.1 | 34.37&nbsp;s | 8.81x | 3.01x |
| DataFusion 56.0.0, filter pushdown | 37.01&nbsp;s | 9.37x | 3.19x |
| DataFusion 56.0.0 | 54.12&nbsp;s | 11.41x | 3.89x |

Speedup: geometric mean over the queries. [Per-query times and setup](local-parquet.md) · [TPC-H SF10](tpch-sf10-local.md)

### Local Parquet: ClickBench

Total time of the 43 queries over 100M rows, warm, on the same laptop (10.9 GB of Parquet; iceblood 0.4.2, 2026-12-30; lower is better):

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.13.5, Quixote 0.7.2, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **1.97&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **3.72&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.72&nbsp;s | 1.33x | 0.75x |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.49&nbsp;s | 2.13x | 1.21x |
| ClickHouse 26.12.13.5, server | 5.12&nbsp;s | 3.56x | 2.02x |
| ClickHouse 26.12.13.5, `clickhouse-local` | 5.40&nbsp;s | 4.32x | 2.45x |
| Quixote 0.7.2, SQL | 6.23&nbsp;s | 3.59x | 2.04x |
| Lakeserve 0.2.1, no data cache | 7.22&nbsp;s | 5.46x | 3.10x |
| Lakeserve 0.2.1 | 7.24&nbsp;s | 5.47x | 3.11x |
| blood_sql 0.1.0 (adf9c346) | 9.08&nbsp;s | 5.15x | 2.92x |
| DataFusion 56.0.0, filter pushdown | 9.70&nbsp;s | 5.29x | 3.00x |
| DuckDB 2.0.1, metadata cache | 10.72&nbsp;s | 5.98x | 3.39x |
| DuckDB 2.0.1 | 10.91&nbsp;s | 6.65x | 3.78x |
| DataFusion 56.0.0 | 11.72&nbsp;s | 5.59x | 3.17x |

Speedup: geometric mean over the queries. [Per-query times and setup](clickbench.md) · [TPC-H SF10](tpch-sf10-local.md)

### Iceberg in R2: TPC-H SF10

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 32 GB for every engine that has a memory limit (iceblood 0.4.2, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **810&nbsp;ms** | **27&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **776&nbsp;ms** | **447&nbsp;ms** |
| Pivot 0.1.2 | 1,196&nbsp;ms | 40&nbsp;ms |
| Lakeserve 0.2.1 | 1,211&nbsp;ms | 168&nbsp;ms |
| DuckDB 2.0.1 | 1,376&nbsp;ms | 172&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,396&nbsp;ms | 1,090&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,244&nbsp;ms | 485&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.48x | 1.46x | 1.54x | 0.09x |
| Lakeserve 0.2.1 | 1.50x | 6.18x | 1.56x | 0.38x |
| DuckDB 2.0.1 | 1.70x | 6.34x | 1.77x | 0.39x |
| Polars 2.2.0, hand-written plans | 1.72x | 40.11x | 1.80x | 2.44x |
| ClickHouse 26.12.12.6 | 2.77x | 17.86x | 2.89x | 1.08x |

Cold times leave out opening the tables. [Per-query times and setup](tpch-sf10.md)

### Iceberg in R2: TPC-DS SF10

Geometric mean time per query on the same machine, over the 57 of 99 queries that every engine in the report runs (iceblood 0.4.2, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **668&nbsp;ms** | **23&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **678&nbsp;ms** | **349&nbsp;ms** |
| Lakeserve 0.2.1 | 1,135&nbsp;ms | 105&nbsp;ms |
| Polars 2.2.0 | 1,403&nbsp;ms | 1,006&nbsp;ms |
| Pivot 0.1.2 | 1,448&nbsp;ms | 50&nbsp;ms |
| DuckDB 2.0.1 | 1,457&nbsp;ms | 101&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,736&nbsp;ms | 695&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Lakeserve 0.2.1 | 1.70x | 4.48x | 1.68x | 0.30x |
| Polars 2.2.0 | 2.10x | 43.11x | 2.07x | 2.88x |
| Pivot 0.1.2 | 2.17x | 2.16x | 2.14x | 0.14x |
| DuckDB 2.0.1 | 2.18x | 4.32x | 2.15x | 0.29x |
| ClickHouse 26.12.12.6 | 4.09x | 29.79x | 4.04x | 1.99x |

Cold times leave out opening the tables. [Per-query times and setup](tpcds-sf10.md)

### Iceberg in R2: TPC-H SF100

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 64 GB for every engine that has a memory limit (iceblood 0.4.2, 2026-12-30 to 2026-12-31; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **2,060&nbsp;ms** | **279&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **2,022&nbsp;ms** | **1,728&nbsp;ms** |
| Pivot 0.1.2 | 2,533&nbsp;ms | 352&nbsp;ms |
| DuckDB 2.0.1 | 2,944&nbsp;ms | 1,219&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,255&nbsp;ms | 2,903&nbsp;ms |
| Lakeserve 0.2.1 | 3,581&nbsp;ms | 1,195&nbsp;ms |
| ClickHouse 26.12.12.6 | 4,860&nbsp;ms | 1,727&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.23x | 1.26x | 1.25x | 0.20x |
| DuckDB 2.0.1 | 1.43x | 4.37x | 1.46x | 0.71x |
| Polars 2.2.0, hand-written plans | 1.58x | 10.40x | 1.61x | 1.68x |
| Lakeserve 0.2.1 | 1.74x | 4.28x | 1.77x | 0.69x |
| ClickHouse 26.12.12.6 | 2.36x | 6.19x | 2.40x | 1.00x |

Cold times leave out opening the tables. [Per-query times and setup](tpch-sf100.md)

### Iceberg in R2: TPC-DS SF100

Geometric mean time per query on the same machine, over the 57 of 99 queries that every engine in the report runs (iceblood 0.4.2, 2026-12-30 to 2026-12-31; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0 · [Methodology](methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **1,156&nbsp;ms** | **90&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **1,189&nbsp;ms** | **789&nbsp;ms** |
| DuckDB 2.0.1 | 1,888&nbsp;ms | 411&nbsp;ms |
| Pivot 0.1.2 | 1,975&nbsp;ms | 273&nbsp;ms |
| Lakeserve 0.2.1 | 2,153&nbsp;ms | 437&nbsp;ms |
| Polars 2.2.0 | 2,212&nbsp;ms | 1,831&nbsp;ms |
| ClickHouse 26.12.12.6 | 3,938&nbsp;ms | 1,062&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1 | 1.63x | 4.55x | 1.59x | 0.52x |
| Pivot 0.1.2 | 1.71x | 3.03x | 1.66x | 0.35x |
| Lakeserve 0.2.1 | 1.86x | 4.84x | 1.81x | 0.55x |
| Polars 2.2.0 | 1.91x | 20.28x | 1.86x | 2.32x |
| ClickHouse 26.12.12.6 | 3.41x | 11.77x | 3.31x | 1.35x |

Cold times leave out opening the tables. [Per-query times and setup](tpcds-sf100.md)

## Adding a report

Add the page to this directory, a row to the table of reports, and its main table to [Results](#results), where the site's front page takes its charts and conditions from. Measurements on the S3 simulator (`apps/bench`) are for development and aren't published. The [site](../../apps/site/README.md) renders the reports, and draws a chart from the table that follows one of these comments:

| Comment | Chart |
|---|---|
| `chart: bars of Cold, Warm` | A bar for each row's `Engine`, a panel for each named column |
| `chart: bars of Cold, Warm by Layout` | The same, a panel for each value of `Layout` as well |
| `chart: queries of Cold ms, Warm ms` | The engines' ratio for each query. The first column is the query, the engine is in a column `Engine` |
| `chart: queries` | The same for tables with a column for each engine, each optionally followed by a column `warm` |
| `chart: timeline of Time` | A bar for each row, starting where the last one ended |

A paragraph above the comment that starts with `Versions:` names each engine's version and links to the methodology. It becomes the chart's caption wherever the site shows it.

A comment is written as `<!-- chart: queries -->`. A chart that names a missing column fails the build.

In table cells, write `&nbsp;` between a number and its unit (`7.85&nbsp;s`) and keep headers short: GitHub otherwise wraps the unit onto a line of its own.
