# <img src="assets/icon-128.png" alt="" width="44" align="top"> iceblood

A fast, Iceberg-native analytical SQL engine, written in pure [Blood](https://blood-lang.org).

iceblood queries Apache Iceberg tables where they are, in S3, R2, GCS or Azure, with DuckDB's SQL dialect. On TPC-DS over the same Iceberg tables in R2, it is 4.3x faster than DuckDB cold and 14.3x warm at SF10, and 1.6x and 4.5x at SF100. In the [benchmarks below](#benchmarks) it has the lowest total time on local Parquet and the lowest mean cold time in R2.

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
- **Multi-catalog sessions**: DuckDB-style `ATTACH`, `CREATE SECRET`, and `USE` statements via `~/.iceblood/init.sql`, or environment variables for REST catalogs, PostgreSQL, AWS Glue, and S3 Tables.
- **Full DML and DDL**: `INSERT`, `UPDATE`, `DELETE`, `MERGE` (with `RETURNING`), [transactions](docs/tables.md#transactions), tables, views, schemas, and `ALTER TABLE`.
- **[Table maintenance](#table-maintenance)**: Compaction (`binpack`, sort, Hilbert, Z-order), delete file rewrites, snapshot expiration, orphan file cleanup, rollback, and a report of what each table needs, with the procedures of Iceberg's Spark extension.
- **Multi-cloud and standalone files**: S3 (and S3-compatible stores like R2), Google Cloud Storage, Azure Blob/ADLS Gen2, HTTP/HTTPS servers, direct `read_parquet` / `read_csv` / `read_json` queries without a catalog, and `COPY TO` for Parquet, CSV, and JSON.
- **Built-in search**: Full-text search with BM25 ranking, stemming, prefix/fuzzy terms, and optional Puffin inverted indexes; exact and IVF-indexed approximate vector nearest-neighbor search; and hybrid ranking with `fuse`.
- **Out-of-core execution**: Automatic spill-to-disk for aggregations, joins, and sorts that exceed the memory limit.
- **Single binary + server + ADBC**: Run queries in an [interactive shell](docs/shell.md) or from the command line (`iceblood`), serve Arrow IPC streams over HTTP (`iceblood serve`), or connect from Python, Go, Rust, and R via the [ADBC driver](pkg/adbc/README.md).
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

Total time of the 22 queries, warm, on an Apple M5 Pro laptop with 18 threads and 64 GB (600M lineitem rows, 24.3 GB of Parquet; iceblood 0.4.1, 2026-12-29; lower is better):

Versions: iceblood 0.4.1, Pivot 0.1.2, Quixote 0.6.0, Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.1** | **4.32&nbsp;s** | | |
| **iceblood 0.4.1, no data cache** | **11.09&nbsp;s** | | |
| Quixote 0.6.0, hand-written plans | 15.27&nbsp;s | 4.07x | 1.40x |
| Quixote 0.6.0, SQL | 17.91&nbsp;s | 4.79x | 1.64x |
| Pivot 0.1.2, our macOS build | 21.18&nbsp;s | 3.73x | 1.28x |
| blood_sql 0.1.0 (adf9c346) | 21.73&nbsp;s | 5.48x | 1.88x |
| Polars 2.2.0, hand-written plans | 23.35&nbsp;s | 5.88x | 2.02x |
| Pivot 0.1.2, our macOS build, no decompressed pages | 24.56&nbsp;s | 5.98x | 2.05x |
| DuckDB 2.0.1, metadata cache | 25.47&nbsp;s | 6.71x | 2.30x |
| DuckDB 2.0.1 | 28.00&nbsp;s | 7.22x | 2.48x |
| DataFusion 56.0.0, filter pushdown | 37.51&nbsp;s | 9.32x | 3.20x |
| Lakeserve 0.2.1, no data cache | 37.59&nbsp;s | 9.17x | 3.15x |
| Lakeserve 0.2.1 | 38.74&nbsp;s | 9.33x | 3.20x |
| DataFusion 56.0.0 | 54.67&nbsp;s | 11.15x | 3.83x |

Speedup: geometric mean over the queries. [Per-query times and setup](docs/benchmarks/local-parquet.md) · [TPC-H SF10](docs/benchmarks/tpch-sf10-local.md)

### Local Parquet: ClickBench

Total time of the 43 queries over 100M rows, warm, on the same laptop (10.9 GB of Parquet; iceblood 0.4.1, 2026-12-29; lower is better):

Versions: iceblood 0.4.1, Pivot 0.1.2, ClickHouse 26.12.11.7, Quixote 0.6.0, Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 0.4.1** | **2.14&nbsp;s** | | |
| **iceblood 0.4.1, no data cache** | **3.89&nbsp;s** | | |
| Pivot 0.1.2, our macOS build | 2.79&nbsp;s | 1.28x | 0.75x |
| Pivot 0.1.2, our macOS build, no decompressed pages | 4.57&nbsp;s | 1.98x | 1.16x |
| ClickHouse 26.12.11.7, server | 5.09&nbsp;s | 3.24x | 1.89x |
| ClickHouse 26.12.11.7, `clickhouse-local` | 5.38&nbsp;s | 3.94x | 2.31x |
| Quixote 0.6.0, SQL | 6.31&nbsp;s | 3.37x | 1.97x |
| Lakeserve 0.2.1, no data cache | 7.19&nbsp;s | 4.96x | 2.90x |
| Lakeserve 0.2.1 | 7.23&nbsp;s | 4.98x | 2.91x |
| blood_sql 0.1.0 (adf9c346) | 9.10&nbsp;s | 4.69x | 2.75x |
| DataFusion 56.0.0, filter pushdown | 9.66&nbsp;s | 4.80x | 2.81x |
| DuckDB 2.0.1, metadata cache | 10.74&nbsp;s | 5.45x | 3.19x |
| DuckDB 2.0.1 | 10.86&nbsp;s | 6.05x | 3.54x |
| DataFusion 56.0.0 | 11.77&nbsp;s | 5.12x | 2.99x |

Speedup: geometric mean over the queries. [Per-query times and setup](docs/benchmarks/clickbench.md) · [TPC-H SF10](docs/benchmarks/tpch-sf10-local.md)

### Iceberg in R2: TPC-H SF10

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 32 GB for every engine that has a memory limit (iceblood 0.4.1, 2026-12-29; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **692&nbsp;ms** | **87&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **724&nbsp;ms** | **449&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,090&nbsp;ms | 413&nbsp;ms |
| Pivot 0.1.2 | 1,175&nbsp;ms | 40&nbsp;ms |
| Lakeserve 0.2.1 | 1,205&nbsp;ms | 170&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,428&nbsp;ms | 1,397&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,831&nbsp;ms | 1,257&nbsp;ms |
| DuckDB 2.0.1 | 2,057&nbsp;ms | 837&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,440&nbsp;ms | 2,374&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.58x | 4.77x | 1.51x | 0.92x |
| Pivot 0.1.2 | 1.70x | 0.46x | 1.62x | 0.09x |
| Lakeserve 0.2.1 | 1.74x | 1.96x | 1.66x | 0.38x |
| DataFusion 56.0.0, Parquet files | 2.06x | 16.12x | 1.97x | 3.11x |
| Polars 2.2.0, hand-written plans | 2.64x | 14.51x | 2.53x | 2.80x |
| DuckDB 2.0.1 | 2.97x | 9.66x | 2.84x | 1.86x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.52x | 27.40x | 3.37x | 5.29x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpch-sf10.md)

### Iceberg in R2: TPC-DS SF10

Geometric mean time per query on the same machine, over the 58 of 99 queries that every engine runs (iceblood 0.4.1, 2026-12-29; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **580&nbsp;ms** | **82&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **563&nbsp;ms** | **366&nbsp;ms** |
| Lakeserve 0.2.1 | 1,060&nbsp;ms | 109&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,061&nbsp;ms | 508&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,084&nbsp;ms | 1,055&nbsp;ms |
| Pivot 0.1.2 | 1,382&nbsp;ms | 51&nbsp;ms |
| Polars 2.2.0 | 1,741&nbsp;ms | 979&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,058&nbsp;ms | 2,022&nbsp;ms |
| DuckDB 2.0.1 | 2,487&nbsp;ms | 1,173&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Lakeserve 0.2.1 | 1.83x | 1.33x | 1.88x | 0.30x |
| DuckDB 2.0.1, Parquet files | 1.83x | 6.18x | 1.89x | 1.39x |
| DataFusion 56.0.0, Parquet files | 1.87x | 12.83x | 1.93x | 2.88x |
| Pivot 0.1.2 | 2.38x | 0.62x | 2.46x | 0.14x |
| Polars 2.2.0 | 3.00x | 11.90x | 3.10x | 2.67x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 3.54x | 24.59x | 3.66x | 5.53x |
| DuckDB 2.0.1 | 4.28x | 14.26x | 4.42x | 3.21x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpcds-sf10.md)

### Iceberg in R2: TPC-H SF100

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 16 of 64 ARM cores, with 64 GB for every engine that has a memory limit (iceblood 0.4.1, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **1,988&nbsp;ms** | **284&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **2,050&nbsp;ms** | **1,763&nbsp;ms** |
| Pivot 0.1.2 | 2,414&nbsp;ms | 355&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 2,825&nbsp;ms | 1,587&nbsp;ms |
| DuckDB 2.0.1 | 2,973&nbsp;ms | 1,232&nbsp;ms |
| Polars 2.2.0, hand-written plans | 3,181&nbsp;ms | 2,859&nbsp;ms |
| Lakeserve 0.2.1 | 3,577&nbsp;ms | 1,208&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 7,005&nbsp;ms | 7,059&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 12,449&nbsp;ms | 12,426&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| Pivot 0.1.2 | 1.21x | 1.25x | 1.18x | 0.20x |
| DuckDB 2.0.1, Parquet files | 1.42x | 5.60x | 1.38x | 0.90x |
| DuckDB 2.0.1 | 1.50x | 4.34x | 1.45x | 0.70x |
| Polars 2.2.0, hand-written plans | 1.60x | 10.08x | 1.55x | 1.62x |
| Lakeserve 0.2.1 | 1.80x | 4.26x | 1.74x | 0.68x |
| DataFusion 56.0.0, Parquet files | 3.52x | 24.89x | 3.42x | 4.00x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6.26x | 43.81x | 6.07x | 7.05x |

Cold times leave out opening the tables. [Per-query times and setup](docs/benchmarks/tpch-sf100.md)

### Iceberg in R2: TPC-DS SF100

Geometric mean time per query on the same machine, over the 58 of 99 queries that every engine runs (iceblood 0.4.1, 2026-12-30; cold: first query of a new process; lower is better):

Versions: iceblood 0.4.1, DuckDB 2.0.1, Pivot 0.1.2, Lakeserve 0.2.1, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.4.1** | **1,145&nbsp;ms** | **94&nbsp;ms** |
| **iceblood 0.4.1, no data cache** | **1,157&nbsp;ms** | **790&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,667&nbsp;ms | 884&nbsp;ms |
| DuckDB 2.0.1 | 1,837&nbsp;ms | 425&nbsp;ms |
| Pivot 0.1.2 | 1,884&nbsp;ms | 282&nbsp;ms |
| Lakeserve 0.2.1 | 2,106&nbsp;ms | 453&nbsp;ms |
| Polars 2.2.0 | 2,135&nbsp;ms | 1,838&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 3,076&nbsp;ms | 3,048&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 6,109&nbsp;ms | 6,040&nbsp;ms |

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.46x | 9.41x | 1.44x | 1.12x |
| DuckDB 2.0.1 | 1.60x | 4.52x | 1.59x | 0.54x |
| Pivot 0.1.2 | 1.65x | 3.00x | 1.63x | 0.36x |
| Lakeserve 0.2.1 | 1.84x | 4.82x | 1.82x | 0.57x |
| Polars 2.2.0 | 1.86x | 19.57x | 1.85x | 2.33x |
| DataFusion 56.0.0, Parquet files | 2.69x | 32.46x | 2.66x | 3.86x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 5.33x | 64.32x | 5.28x | 7.65x |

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
