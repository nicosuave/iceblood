# Benchmarks

Every report states the build, data size and machine it was measured on, how each engine was configured, and where iceblood is slower. All iceblood times start from
SQL text and go through its planner.

## Reports

| Report | Workload | Machine | iceblood |
|---|---|---|---|
| [Methodology](methodology.md) | Engine versions, settings and commands of every report, and what favors which engine | All | All |
| [TPC-H SF100 on local Parquet](local-parquet.md) | 22 queries, 600M lineitem rows, 24 GB of Parquet; Quixote, Polars, DuckDB, blood_sql | Apple M5 Pro, 18 threads, 64 GB | c9bea8d4, 2026-12-25 |
| [ClickBench on local Parquet](clickbench.md) | 43 queries, 100M rows; ClickHouse, Quixote, DuckDB, blood_sql | Apple M5 Pro, 18 threads, 64 GB | c9bea8d4, 2026-12-25 |
| [TPC-H SF10](tpch-sf10.md) | 22 queries on Iceberg tables in simulated S3; DuckDB, ClickHouse | 4 x86 cores, 16 GB | 9163e068, 2026-12-24 |
| [TPC-DS SF10](tpcds-sf10.md) | 99 queries on Iceberg tables in simulated S3; DuckDB, ClickHouse | 4 x86 cores, 16 GB | 9163e068, 2026-12-24 |
| [Quixote on local Parquet](quixote.md) | TPC-H and TPC-DS, SF1 and SF10; Quixote, DuckDB | 4 x86 cores, 16 GB | d0fc1b74, 2026-12-24 |

<!-- the site ends here -->

## Measurements on simulated S3

For the engine's development, on `s3sim`, which gives repeatable latency and throughput. The site doesn't show them. The [benchmark harness](../../apps/bench/README.md) describes the metrics and the simulator's limits; setups and commands are in the [methodology](simulated.md) of these reports.

| Report | Workload | Machine | iceblood |
|---|---|---|---|
| [File layouts](tpch-sf10-layouts.md) | TPC-H SF10 with Snappy, dictionary fallback and skewed keys; DuckDB, ClickHouse | 4 x86 cores, 16 GB | ed2da3db, 2026-12-24 |
| [Concurrent streams](tpch-sf10-streams.md) | TPC-H SF10 with 1, 4 and 8 streams; DuckDB, ClickHouse | 4 x86 cores | ed2da3db, 2026-12-24 |
| [DuckDB scan configurations](conditions.md) | TPC-H SF10, TPC-DS SF1 and SF10, with DuckDB on Iceberg and on Parquet, with and without its metadata caches | 4 x86 cores | 0a1d2951 and baaf653e, 2026-12-24 |
| [Event query shapes](events.md) | 12 product analytics cases on synthetic Iceberg tables; DuckDB | 4 x86 cores | a0833b5f, 2026-12-24 |
| [DuckDB 2.1 alpha](duckdb-2.1.md) | TPC-H SF10, TPC-DS SF1 and SF10 against an alpha of DuckDB 2.1 | 4 x86 cores | 8aa44f54, 2026-12-24 |

## Adding a report

Add the page to this directory and a row to the first table above; what is measured on simulated S3 goes in the second one and in `internal` of `apps/site/page.blood`. The [site](../../apps/site/README.md) renders the first, and draws a chart from the table that follows one of these comments:

| Comment | Chart |
|---|---|
| `chart: bars of Cold, Warm` | A bar for each row's `Engine`, a panel for each named column |
| `chart: bars of Cold, Warm by Layout` | The same, a panel for each value of `Layout` as well |
| `chart: queries of Cold ms, Warm ms` | The engines' ratio for each query. The first column is the query, the engine is in a column `Engine` |
| `chart: queries` | The same for tables with a column for each engine, each optionally followed by a column `warm` |
| `chart: timeline of Time` | A bar for each row, starting where the last one ended |

A paragraph above the comment that starts with `Versions:` names each engine's version and links to the methodology. It becomes the chart's caption wherever the site shows it.

A comment is written as `<!-- chart: queries -->`. A chart that names a missing column fails the build.
