# Benchmarks

Every report states the build, data size and machine it was measured on, how each engine was configured, and where iceblood is slower. All iceblood times start from
SQL text and go through its planner.

## Reports

| Report | Workload | Machine | iceblood |
|---|---|---|---|
| [Methodology](methodology.md) | Engine versions, settings and commands of every report, and what favors which engine | All | All |
| [TPC-H SF100 on local Parquet](local-parquet.md) | 22 queries, 600M lineitem rows, 24 GB of Parquet; Quixote, Polars, Lakeserve, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | Warm 6bc7bb15, first runs 0ea162d1, 2026-12-27 |
| [TPC-H SF10 on local Parquet](tpch-sf10-local.md) | 22 queries, 60M lineitem rows; Pivot, Quixote, Lakeserve, Polars, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | 0.4.0, 2026-12-29 |
| [ClickBench on local Parquet](clickbench.md) | 43 queries, 100M rows; Pivot, ClickHouse, Quixote, Lakeserve, DuckDB, DataFusion, blood_sql | Apple M5 Pro, 18 threads, 64 GB | Warm 0.4.0, 2026-12-29; first runs 0ea162d1, 2026-12-27 |
| [ZeroDuck on local Parquet](zeroduck.md) | 13 ClickBench queries, 100M rows; ZeroDuck, DuckDB | Linux VM on an Apple M5 Pro, 18 CPUs, 40 GB | 6bc7bb15, 2026-12-27 |
| [TPC-H SF10 on Iceberg in R2](tpch-sf10.md) | 22 queries on Iceberg tables in Cloudflare R2; DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 32 GB per engine | 0.1.2, 2026-12-25 |
| [TPC-DS SF10 on Iceberg in R2](tpcds-sf10.md) | 99 queries on Iceberg tables in Cloudflare R2; DuckDB, ClickHouse, Polars, DataFusion | 64-core ARM, 16 cores and 32 GB per engine | 0.1.2, 2026-12-25 |
| [Quixote on local Parquet](quixote.md) | TPC-H and TPC-DS, SF1 and SF10; Quixote, DuckDB | 4 x86 cores, 16 GB | d0fc1b74, 2026-12-24 |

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
