# Benchmarks

Every report states the build, data size and machine it was measured on, how each engine was configured, and where iceblood is slower. All iceblood times start from
SQL text and go through its planner. The TPC workloads are [derived from TPC-H and TPC-DS](methodology.md#rules-for-every-setup) and not comparable to published TPC results.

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

## Adding a report

Add the page to this directory and a row to the table above. Measurements on the S3 simulator (`apps/bench`) are for development and aren't published. The [site](../../apps/site/README.md) renders the reports, and draws a chart from the table that follows one of these comments:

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
