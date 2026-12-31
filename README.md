# <img src="assets/icon-128.png" alt="" width="44" align="top"> iceblood

A fast, Iceberg-native analytical SQL engine, written in pure [Blood](https://blood-lang.org).

iceblood queries Apache Iceberg tables where they are, in S3, R2, GCS or Azure, with DuckDB's SQL dialect. As of December 31, 2026, it is the fastest Iceberg engine in [ClickBench](https://benchmark.clickhouse.com/#storage=+iceberg&category=-joke), first on all nine machines by its combined score, and has the lowest total time on local Parquet and the lowest mean time over Iceberg tables in R2, cold and warm, in the [benchmarks below](#benchmarks).

The whole stack is Blood: SQL parser, optimizer, vectorized execution, Parquet, ORC and Avro readers, Iceberg, object storage clients and TLS, in one binary with zero C, C++ or Rust dependencies.

## Quick start

```sh
brew install nicosuave/tap/iceblood
pip install iceblood
npm install iceblood
```

Homebrew covers macOS on Apple Silicon and Linux. The [Python](docs/python.md) and [Node.js](docs/node.md) packages contain the engine; `pip` also installs the `iceblood` command, and `npx iceblood` runs it.

[Releases](https://github.com/nicosuave/iceblood/releases/latest) have `.deb` and `.rpm` packages and `.tar.gz` archives for Linux (x86-64, ARM64; glibc 2.34+), an archive for macOS 15+ (Apple Silicon), and a `.zip` for Windows (x86-64). x86-64 requires AVX2. See [Install](docs/getting-started.md#install) or [build from source](#build-from-source).

### Connect to an Iceberg REST catalog

Configure one or more catalogs in `~/.iceblood/init.sql` (loaded automatically on startup):

```sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET 'secret');
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

Then run queries or start the HTTP server:

```sh
iceblood                                     # interactive SQL shell
iceblood tables                              # list namespaces in the current catalog
iceblood tables shop                         # list tables in a namespace
iceblood "SELECT count(*) FROM orders"       # queries prod.shop.orders
iceblood serve                               # serve attached catalogs over HTTP (Arrow IPC)
```

You can also configure a single catalog with environment variables (`ICEBERG_CATALOG_URI`, `ICEBERG_CATALOG_WAREHOUSE`, `ICEBERG_CATALOG_CREDENTIAL` or `ICEBERG_CATALOG_TOKEN`). See [Storage and catalogs](docs/storage.md) for AWS Glue, S3 Tables, and cloud credentials.

### Query standalone Parquet, CSV, and JSON files

Parquet, CSV, and JSON paths, URLs, and globs work without any catalog:

```sh
iceblood "SELECT * FROM 's3://bucket/logs/*.parquet' LIMIT 10"
iceblood "SELECT * FROM 's3://bucket/events/*.ndjson.gz' LIMIT 10"
iceblood "COPY (FROM 'orders.csv') TO 'orders.parquet'"
```

See [Getting started](docs/getting-started.md) for a walkthrough covering catalogs, standalone files, and local/object-store table folders (`--folder`).

## Features

- **DuckDB-compatible SQL**: Joins (including `ASOF`), correlated subqueries, recursive CTEs, window functions, `GROUPING SETS`, `PIVOT`, `MATCH_RECOGNIZE`, `SUMMARIZE`, lambdas, macros, `VARIANT`, geometry/geography types, and 573 [DuckDB 2.0.1 functions](docs/functions-list.md). Runs all TPC-H and TPC-DS queries.
- **Object-storage-first execution**: Manifest pruning, Parquet statistics/page-index/dictionary/Bloom-filter skipping, adaptive join ordering, runtime filter pushdown, late materialization, and multi-tier caching (in-memory, shared memory, and optional disk cache).
- **Iceberg v2 and v3 native**: Position and equality deletes, deletion vectors, schema and partition evolution, time travel, branches/tags, metadata tables, changelogs, REST catalogs with vended credentials or remote signing, and [SQL catalogs in PostgreSQL](docs/storage.md#iceberg-sql-catalogs-postgresql) shared with PyIceberg and Spark.
- **Multi-catalog sessions**: DuckDB-style `ATTACH`, `CREATE SECRET`, and `USE` statements via `~/.iceblood/init.sql`, or environment variables for REST catalogs, PostgreSQL, AWS Glue, and S3 Tables. `ATTACH 'https://host' AS srv (TYPE iceblood)` adds a [running `iceblood serve`](docs/storage.md#attached-iceblood-servers): it executes the statements over its tables, and its part of those that join them with others.
- **Full DML and DDL**: `INSERT`, `UPDATE`, `DELETE`, `MERGE` (with `RETURNING`), [transactions](docs/tables.md#transactions), tables, views, schemas, and `ALTER TABLE`.
- **[Table maintenance](#table-maintenance)**: Compaction (`binpack`, sort, Hilbert, Z-order), delete file rewrites, snapshot expiration, orphan file cleanup, rollback, and a report of what each table needs, with the procedures of Iceberg's Spark extension.
- **Multi-cloud and standalone files**: S3 (and S3-compatible stores like R2), Google Cloud Storage, Azure Blob/ADLS Gen2, HTTP/HTTPS servers, direct `read_parquet` / `read_csv` / `read_json` queries without a catalog, and `COPY TO` for Parquet, CSV, and JSON.
- **Built-in search**: Full-text search with BM25 ranking, stemming, prefix/fuzzy terms, and optional Puffin inverted indexes; exact and IVF-indexed approximate vector nearest-neighbor search; and hybrid ranking with `fuse`.
- **Out-of-core execution**: Automatic spill-to-disk for aggregations, joins, and sorts that exceed the memory limit.
- **Single binary + server + ADBC**: Run queries in an [interactive shell](docs/shell.md) or from the command line (`iceblood`), serve Arrow IPC streams over HTTP (`iceblood serve`), or embed the engine or connect to a server from Python, Go, Rust, and R via the [ADBC driver](pkg/adbc/README.md).
- **[PostgreSQL protocol](#postgresql-clients)**: `psql`, psycopg, asyncpg, and SQLAlchemy connect to `iceblood serve` as to a PostgreSQL server, with parameters, transactions, cancellation, `COPY` in both directions, TLS, and SCRAM.
- **Arrow Flight SQL**: gRPC endpoint for Flight SQL's ADBC driver and `pyarrow.flight` (`--flight-listen`, see [Arrow Flight SQL](docs/flight.md)).
- **[Authentication and access control](#authentication-and-access-control)**: OIDC identity providers, API keys, and users with passwords; read and write scopes; and per-table rights by user, group, or OIDC role, enforced over HTTP, PostgreSQL, Flight SQL, and MCP.
- **Notebook**: SQL and Markdown cells, charts, pivot tables, and inputs in a native window, saved as a plain `.sql` file (`iceblood notebook`, see [Notebook](docs/notebook.md)).
- **MCP server**: Tables and notebooks as tools for AI models, with tasks for long queries and skills (`iceblood mcp`, or `/mcp` of `iceblood serve`, see [MCP server](docs/mcp.md)).
- **Profiling and tracing**: `EXPLAIN ANALYZE`, per-statement profiles (`--profile`), and [OpenTelemetry traces](docs/tracing.md) over OTLP.
- **Python package**: `iceblood.sql(...)` with Arrow, pandas, and Polars results, the engine included (`pip install iceblood`, see [Python](docs/python.md)).
- **dbt adapter**: Tables, views, incremental models, snapshots, and seeds in Iceberg catalogs, with partitioning and sort orders as model configs. Installs with `pip install dbt-iceblood`, see [dbt](docs/dbt.md).
- **Node.js package**: `await query(...)` with objects, async iteration, and Arrow results, TypeScript types and the engine included (`npm install iceblood`, see [Node.js](docs/node.md)).
- **WebAssembly**: The same engine in the browser, reading Iceberg REST catalogs, object stores, and local files without a server, as the `iceblood-wasm` npm package with the API of the Node.js one (see [WebAssembly](docs/webassembly.md)).
- **Tested against DuckDB**: Every code change runs a fixed set of thousands of random queries on both engines and compares the results. All answers to TPC-H and TPC-DS at SF10 are the same. Spark, Trino, and PyIceberg read the Iceberg tables that iceblood writes, and iceblood reads theirs and Flink's (see [tests](tests/README.md)).

## Benchmarks

### Local Parquet: TPC-H SF100

Total time of the 22 queries, warm, on an Apple M5 Pro laptop with 18 threads and 64 GB (600M lineitem rows, 24.3 GB of Parquet; iceblood 0.4.2, 2026-12-30; lower is better):

Versions: iceblood 0.4.2, Pivot 0.1.2, Quixote 0.7.1, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **4.27&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **11.00&nbsp;s** | | |
| Quixote 0.7.1, hand-written plans | 15.04&nbsp;s | 4.07x | 1.39x |
| Quixote 0.7.1, SQL | 17.71&nbsp;s | 4.79x | 1.63x |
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

Speedup: geometric mean over the queries. [Per-query times and setup](docs/benchmarks/local-parquet.md) · [TPC-H SF10](docs/benchmarks/tpch-sf10-local.md)

### Local Parquet: ClickBench

Total time of the 43 queries over 100M rows, warm, on the same laptop (10.9 GB of Parquet; iceblood 0.4.2, 2026-12-30; lower is better):

Versions: iceblood 0.4.2, Pivot 0.1.2, ClickHouse 26.12.12.6, Quixote 0.7.1, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.2** | **1.97&nbsp;s** | | |
| **iceblood 0.4.2, no data cache** | **3.72&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.72&nbsp;s | 1.33x | 0.75x |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.49&nbsp;s | 2.13x | 1.21x |
| ClickHouse 26.12.12.6, server | 5.10&nbsp;s | 3.57x | 2.03x |
| ClickHouse 26.12.12.6, `clickhouse-local` | 5.40&nbsp;s | 4.36x | 2.47x |
| Quixote 0.7.1, SQL | 6.28&nbsp;s | 3.63x | 2.06x |
| Lakeserve 0.2.1, no data cache | 7.22&nbsp;s | 5.46x | 3.10x |
| Lakeserve 0.2.1 | 7.24&nbsp;s | 5.47x | 3.11x |
| blood_sql 0.1.0 (adf9c346) | 9.08&nbsp;s | 5.15x | 2.92x |
| DataFusion 56.0.0, filter pushdown | 9.70&nbsp;s | 5.29x | 3.00x |
| DuckDB 2.0.1, metadata cache | 10.72&nbsp;s | 5.98x | 3.39x |
| DuckDB 2.0.1 | 10.91&nbsp;s | 6.65x | 3.78x |
| DataFusion 56.0.0 | 11.72&nbsp;s | 5.59x | 3.17x |

Speedup: geometric mean over the queries. [Per-query times and setup](docs/benchmarks/clickbench.md) · [TPC-H SF10](docs/benchmarks/tpch-sf10-local.md)

### Iceberg in R2: TPC-H SF10

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 32 GB for every engine that has a memory limit (iceblood 0.4.2, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **810&nbsp;ms** | **27&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **776&nbsp;ms** | **447&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,077&nbsp;ms | 413&nbsp;ms |
| Pivot 0.1.2 | 1,196&nbsp;ms | 40&nbsp;ms |
| Lakeserve 0.2.1 | 1,211&nbsp;ms | 168&nbsp;ms |
| DuckDB 2.0.1 | 1,376&nbsp;ms | 172&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,396&nbsp;ms | 1,090&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,420&nbsp;ms | 1,425&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,244&nbsp;ms | 485&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,393&nbsp;ms | 2,413&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.33x | 15.21x | 1.39x | 0.92x |
| Pivot 0.1.2 | 1.48x | 1.46x | 1.54x | 0.09x |
| Lakeserve 0.2.1 | 1.50x | 6.18x | 1.56x | 0.38x |
| DuckDB 2.0.1 | 1.70x | 6.34x | 1.77x | 0.39x |
| Polars 2.2.0, hand-written plans | 1.72x | 40.11x | 1.80x | 2.44x |
| DataFusion 56.0.0, Parquet files | 1.75x | 52.45x | 1.83x | 3.19x |
| ClickHouse 26.12.12.6 | 2.77x | 17.86x | 2.89x | 1.08x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.96x | 88.80x | 3.08x | 5.40x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpch-sf10.md)

### Iceberg in R2: TPC-DS SF10

Geometric mean time per query on the same machine, over the 57 of 99 queries that every engine runs (iceblood 0.4.2, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **668&nbsp;ms** | **23&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **678&nbsp;ms** | **349&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,078&nbsp;ms | 520&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,132&nbsp;ms | 1,138&nbsp;ms |
| Lakeserve 0.2.1 | 1,135&nbsp;ms | 105&nbsp;ms |
| Polars 2.2.0 | 1,403&nbsp;ms | 1,006&nbsp;ms |
| Pivot 0.1.2 | 1,448&nbsp;ms | 50&nbsp;ms |
| DuckDB 2.0.1 | 1,457&nbsp;ms | 101&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,164&nbsp;ms | 2,138&nbsp;ms |
| ClickHouse 26.12.12.6 | 2,736&nbsp;ms | 695&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.61x | 22.27x | 1.59x | 1.49x |
| DataFusion 56.0.0, Parquet files | 1.69x | 48.78x | 1.67x | 3.26x |
| Lakeserve 0.2.1 | 1.70x | 4.48x | 1.68x | 0.30x |
| Polars 2.2.0 | 2.10x | 43.11x | 2.07x | 2.88x |
| Pivot 0.1.2 | 2.17x | 2.16x | 2.14x | 0.14x |
| DuckDB 2.0.1 | 2.18x | 4.32x | 2.15x | 0.29x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.24x | 91.64x | 3.19x | 6.13x |
| ClickHouse 26.12.12.6 | 4.09x | 29.79x | 4.04x | 1.99x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpcds-sf10.md)

### Iceberg in R2: TPC-H SF100

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 64 GB for every engine that has a memory limit (iceblood 0.4.2, 2026-12-30 to 2026-12-31; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **2,060&nbsp;ms** | **279&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **2,022&nbsp;ms** | **1,728&nbsp;ms** |
| Pivot 0.1.2 | 2,533&nbsp;ms | 352&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,754&nbsp;ms | 1,594&nbsp;ms |
| DuckDB 2.0.1 | 2,944&nbsp;ms | 1,219&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,255&nbsp;ms | 2,903&nbsp;ms |
| Lakeserve 0.2.1 | 3,581&nbsp;ms | 1,195&nbsp;ms |
| ClickHouse 26.12.12.6 | 4,860&nbsp;ms | 1,727&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 7,843&nbsp;ms | 7,907&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 13,812&nbsp;ms | 13,759&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.23x | 1.26x | 1.25x | 0.20x |
| DuckDB 2.0.1, Parquet files | 1.34x | 5.71x | 1.36x | 0.92x |
| DuckDB 2.0.1 | 1.43x | 4.37x | 1.46x | 0.71x |
| Polars 2.2.0, hand-written plans | 1.58x | 10.40x | 1.61x | 1.68x |
| Lakeserve 0.2.1 | 1.74x | 4.28x | 1.77x | 0.69x |
| ClickHouse 26.12.12.6 | 2.36x | 6.19x | 2.40x | 1.00x |
| DataFusion 56.0.0, Parquet files | 3.81x | 28.32x | 3.88x | 4.58x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6.71x | 49.29x | 6.83x | 7.96x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpch-sf100.md)

### Iceberg in R2: TPC-DS SF100

Geometric mean time per query on the same machine, over the 57 of 99 queries that every engine runs (iceblood 0.4.2, 2026-12-30 to 2026-12-31; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.2, DuckDB 2.0.1, ClickHouse 26.12.12.6, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.2** | **1,156&nbsp;ms** | **90&nbsp;ms** |
| **iceblood 0.4.2, no data cache** | **1,189&nbsp;ms** | **789&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,662&nbsp;ms | 898&nbsp;ms |
| DuckDB 2.0.1 | 1,888&nbsp;ms | 411&nbsp;ms |
| Pivot 0.1.2 | 1,975&nbsp;ms | 273&nbsp;ms |
| Lakeserve 0.2.1 | 2,153&nbsp;ms | 437&nbsp;ms |
| Polars 2.2.0 | 2,212&nbsp;ms | 1,831&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,185&nbsp;ms | 3,195&nbsp;ms |
| ClickHouse 26.12.12.6 | 3,938&nbsp;ms | 1,062&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,605&nbsp;ms | 6,608&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.44x | 9.95x | 1.40x | 1.14x |
| DuckDB 2.0.1 | 1.63x | 4.55x | 1.59x | 0.52x |
| Pivot 0.1.2 | 1.71x | 3.03x | 1.66x | 0.35x |
| Lakeserve 0.2.1 | 1.86x | 4.84x | 1.81x | 0.55x |
| Polars 2.2.0 | 1.91x | 20.28x | 1.86x | 2.32x |
| DataFusion 56.0.0, Parquet files | 2.75x | 35.40x | 2.68x | 4.05x |
| ClickHouse 26.12.12.6 | 3.41x | 11.77x | 3.31x | 1.35x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.71x | 73.20x | 5.56x | 8.37x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpcds-sf100.md) · [All reports](docs/benchmarks/README.md)

## Table maintenance

iceblood compacts and cleans up Iceberg tables itself, without a Spark cluster. The procedures follow Iceberg's Spark extension in names, arguments, and defaults (`maintenance_report` and `convert_equality_deletes` are additions), and can run while other sessions write:

```sql
CALL system.maintenance_report('shop.orders');                               -- what the table needs, most urgent first
CALL system.rewrite_data_files(table => 'shop.orders',                       -- compact, apply deletes, and cluster
    sort_order => 'hilbert(region, id)');
CALL system.expire_snapshots(table => 'shop.orders', retain_last => 10);     -- drop old snapshots and their files
CALL system.rewrite_manifests('shop.orders');                                -- merge small manifests
CALL system.remove_orphan_files(table => 'shop.orders', dry_run => true);    -- list files that no snapshot refers to
```

| Task | Procedures |
|---|---|
| Compaction | `rewrite_data_files` (`binpack`, sort, Hilbert, Z-order; by partition, filter, or branch), `rewrite_manifests` |
| Delete files | `rewrite_position_delete_files`, `convert_equality_deletes` |
| Storage cleanup | `expire_snapshots`, `remove_orphan_files` |
| Rollback and branches | `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot`, `cherrypick_snapshot`, `publish_changes`, `fast_forward` |
| Statistics | `compute_table_stats`, `compute_partition_stats` |
| Import, move, repair | `add_files`, `register_table`, `rewrite_table_path`, `repair_table` |

Nothing runs in the background: schedule the calls with cron or an orchestrator. See [Table maintenance](docs/maintenance.md) for a schedule, all options, and safety guards.

## PostgreSQL clients

`iceblood serve --pg-listen` answers PostgreSQL's wire protocol (3.0 and 3.2) beside HTTP, with the same tables, limits, and admission queue. The SQL dialect stays iceblood's:

```sh
ICEBLOOD_TOKEN=secret iceblood serve --allow-writes --pg-listen 127.0.0.1:5432

export PGPASSWORD=secret
psql -h 127.0.0.1 -U me iceblood -c "SELECT count(*) FROM shop.orders"
psql -h 127.0.0.1 -U me iceblood -c "\copy shop.orders FROM 'orders.csv' WITH (FORMAT csv, HEADER)"
```

The port is closed by default. Tested with psql, psycopg 2 and 3, asyncpg, and SQLAlchemy on psycopg 2, psycopg 3 and asyncpg. See [PostgreSQL clients](docs/postgresql.md) for types, settings, and differences from PostgreSQL.

## Authentication and access control

`iceblood serve --auth-config auth.json` identifies callers, and grants each one scopes for the server and rights on tables:

```json
{
  "users": {
    "ana": {"salt": "…", "iterations": 10000, "stored_key": "…", "server_key": "…", "groups": ["analysts"], "scopes": ["query:execute"]}
  },
  "api_keys": {
    "sha256:…": {"subject": "loader", "groups": ["loaders"], "scopes": ["query:execute", "query:mutate"]}
  },
  "access": [
    {"group": "analysts", "tables": ["prod.sales.*"], "rights": ["select"]},
    {"group": "loaders", "tables": ["prod.sales.*"], "rights": ["select", "insert", "change"]}
  ]
}
```

| Layer | Options |
|---|---|
| Sign-in | OIDC tokens, API keys, users with SCRAM-SHA-256 passwords, temporary passwords, browser login (`iceblood login`) |
| Scopes | `query:execute`, `query:mutate`, `transaction:manage` |
| Table rights | `select`, `insert`, `change`, `own`, by user, group, OIDC role, tenant, or provider. With `access`, everything else is denied |

A table on which the caller holds no right is left out of listings and answers like one that doesn't exist. See [Authentication and access control](docs/authentication.md).

## Current limitations

- **Maturity**: Blood is pre-alpha, and its TLS implementation, which iceblood uses, has not been audited.
- **Cloud services**: AWS S3 Tables has been tested live, read-only. Google Cloud Storage and Azure with credentials have only been tested against emulators and mock servers. See [Object stores](docs/storage.md#object-stores).
- **SQL**: No subqueries inside lambdas, or `SAVEPOINT`, and no geometric computations such as distance or area. See [Unsupported SQL features](docs/sql.md#unsupported-sql-features).
- **DuckDB compatibility**: DuckDB's own SQL test suite does not pass in full yet. See [Differences from DuckDB](docs/sql.md#differences-from-duckdb).
- **Access control**: Rights are set in the `--auth-config` file, which is read at startup. There are no `CREATE ROLE` or `GRANT` statements, row filters, or column masks.
- **Memory**: Non-equi joins, `list()` without `GROUP BY`, and window partitions for some frames have to fit in memory. See [Memory](docs/performance.md#memory).
- **File formats**: Parquet pages with LZO compression and encrypted Parquet files are not supported. ORC files do not support LZO/Brotli compression, union columns, or encryption.
- **Platforms**: The notebook window is released for macOS and Windows. On Linux it has to be [built from source](docs/notebook.md#build-from-source). The WebAssembly build is read-only and single-threaded.

## Documentation

Browse the [full index](docs/README.md) or jump directly to a topic:

- [Getting started](docs/getting-started.md) — build, catalog setup, first queries, and `--folder` mode
- [Command line](docs/cli.md) — commands, options, exit codes, and environment variables
- [Interactive shell](docs/shell.md) — line editing, dot commands, and output formats
- [Notebook](docs/notebook.md) — SQL and Markdown cells in a native window
- [Queries](docs/queries.md) — the clauses of `SELECT` by example
- [SQL reference](docs/sql.md) & [Differences from DuckDB](docs/functions.md) — syntax, types, `VARIANT`, geometry, and functions that behave differently
- [Function index](docs/functions-list.md) — signatures, `NULL` and error behavior, and tested examples of every function
- [Storage and catalogs](docs/storage.md) — `init.sql`, `ATTACH`, an example for each catalog, connection checks, S3/GCS/Azure auth
- [Parquet](docs/parquet.md), [CSV](docs/csv.md) & [JSON files](docs/json.md) — `read_parquet`, `read_csv`, `read_json`, globs, Hive partitioning, and `COPY TO`
- [Tables](docs/tables.md) — DDL, loading, DML, transactions, views, time travel, changelogs, and metadata tables
- [Table maintenance](docs/maintenance.md) — compaction, snapshot expiration, orphan files, and rollback
- [Full-text and vector search](docs/search.md) — token/phrase search, BM25, vector distances, and Puffin indexes
- [Python](docs/python.md) — `import iceblood`: Arrow, pandas, and Polars results
- [dbt](docs/dbt.md) — the `dbt-iceblood` adapter: profiles, table settings, and incremental strategies
- [Node.js](docs/node.md) — `import { query } from 'iceblood'`: objects, streams, and Arrow
- [Server and ADBC](docs/server.md) — `iceblood serve`, Python and JavaScript clients, ADBC, deployment, and sizing
- [PostgreSQL clients](docs/postgresql.md) — `--pg-listen`: psql, drivers, and `COPY` over PostgreSQL's wire protocol
- [Arrow Flight SQL](docs/flight.md) — `--flight-listen`: Flight SQL and ADBC drivers, and `pyarrow.flight`
- [Authentication and access control](docs/authentication.md) — users, API keys, OIDC, scopes, and rights per table
- [WebAssembly](docs/webassembly.md) — `import { connect } from 'iceblood-wasm'`: the engine in a browser, CORS, and limits
- [Performance and tuning](docs/performance.md) — pruning, `EXPLAIN ANALYZE`, CLI flags, caching, and memory limits
- [Tracing](docs/tracing.md) — OpenTelemetry spans, trace context, and privacy
- [Architecture](docs/architecture.md) — engine design from planning to commits, with source links and the package map

## Development

### Build from source

Install [Blood](https://blood-lang.org) 0.0.24 (Linux requires Clang 16+), then build:

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/v0.0.24/tools/install/install.sh
sh install.sh --version 0.0.24
export PATH="$HOME/.blood/bin:$PATH"

git clone https://github.com/nicosuave/iceblood && cd iceblood
blood pkg fetch
pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
```

### Tests

Run the full unit test suite:

```sh
blood test $(ls -d pkg/*/)
```

See [Architecture](docs/architecture.md) for package boundaries and integration tests, and [Writing Blood](docs/writing-blood.md) before modifying Blood code.

## License

iceblood is released under the [MIT License](LICENSE). Vendored and adapted code keeps its own license, listed in [Third-party notices](THIRD_PARTY_NOTICES.md).
