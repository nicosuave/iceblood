# <img src="assets/icon-128.png" alt="" width="44" align="top"> iceblood

An analytical SQL query engine for Apache Iceberg tables on object storage, written in pure [Blood](https://blood-lang.org).

The SQL parser, planner, execution engine, Parquet/ORC/Avro readers, Iceberg implementation, object storage clients, and TLS stack are all written in Blood with zero C, C++, or Rust dependencies.

## Benchmarks

### Local Parquet: TPC-H SF100

Total time of the 22 queries, warm, on an Apple M5 Pro laptop with 18 threads and 64 GB (600M lineitem rows, 24.3 GB of Parquet; iceblood 6bc7bb15, 2026-12-27; lower is better):

Versions: iceblood 6bc7bb15, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, Polars 2.2.0, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 6bc7bb15** | **7.85&nbsp;s** | | |
| **iceblood 6bc7bb15, no data cache** | **11.97&nbsp;s** | | |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 15.89&nbsp;s | 1.98x | 1.33x |
| Quixote 0.5.1 (aed2abd9), SQL | 18.25&nbsp;s | 2.28x | 1.53x |
| blood_sql 0.1.0 (adf9c346) | 21.56&nbsp;s | 2.57x | 1.72x |
| Polars 2.2.0, hand-written plans | 23.39&nbsp;s | 2.73x | 1.83x |
| DuckDB 2.0.1, metadata cache | 25.64&nbsp;s | 3.14x | 2.11x |
| DuckDB 2.0.1 | 27.88&nbsp;s | 3.41x | 2.29x |
| Lakeserve 0.2.1, no data cache | 34.22&nbsp;s | 4.02x | 2.70x |
| Lakeserve 0.2.1 | 34.95&nbsp;s | 4.08x | 2.74x |
| DataFusion 56.0.0, filter pushdown | 39.64&nbsp;s | 4.52x | 3.04x |
| DataFusion 56.0.0 | 49.73&nbsp;s | 4.94x | 3.32x |

- **iceblood is the fastest on all 22 queries**, with its data cache and without. On a [first run](docs/benchmarks/local-parquet.md#first-runs), its build 0ea162d1 is slower than Quixote on Q4 and Q22, and than blood_sql on Q22.
- **Data cache**: iceblood keeps decompressed data in memory between queries by default, which uses more memory; the other engines, except Lakeserve, read the files again from the OS page cache. The rows without it are the like-for-like comparison.
- **Hand-written plans** skip SQL parsing and optimization. The other rows start from SQL text.
- **Method**: three rounds, a cooled laptop and freshly reloaded files before every engine, and a different engine order in each round; totals differ by at most 2.9% between rounds. **Speedup** is the engine's time divided by iceblood's, as a geometric mean over the queries; below 1x iceblood is slower. Lakeserve runs without its reuse of results. See [per-query times and setup](docs/benchmarks/local-parquet.md).

### Local Parquet: ClickBench

Total time of the 43 queries over 100M rows, warm, on the same laptop (iceblood 86904820, 2026-12-27; lower is better):

Versions: iceblood 86904820, Pivot 0.1.1 (9262fd69), ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), Lakeserve 0.2.1, DuckDB 2.0.1, DataFusion 56.0.0, blood_sql 0.1.0 (adf9c346) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | Speedup | Speedup, no data cache |
|---|---:|---:|---:|
| **iceblood 86904820** | **2.64&nbsp;s** | | |
| **iceblood 86904820, no data cache** | **4.37&nbsp;s** | | |
| Pivot 0.1.1, our macOS build | 3.00&nbsp;s | 1.08x | 0.72x |
| Pivot 0.1.1, our macOS build, no decompressed pages | 5.00&nbsp;s | 1.85x | 1.24x |
| ClickHouse 26.12.2.9, server | 5.07&nbsp;s | 2.24x | 1.50x |
| ClickHouse 26.12.2.9, `clickhouse-local` | 5.40&nbsp;s | 2.76x | 1.85x |
| Quixote 0.5.1 (aed2abd9), SQL | 6.95&nbsp;s | 2.59x | 1.74x |
| Lakeserve 0.2.1 | 7.08&nbsp;s | 3.39x | 2.27x |
| Lakeserve 0.2.1, no data cache | 7.12&nbsp;s | 3.40x | 2.28x |
| blood_sql 0.1.0 (adf9c346) | 8.92&nbsp;s | 3.21x | 2.15x |
| DataFusion 56.0.0, filter pushdown | 9.49&nbsp;s | 3.25x | 2.18x |
| DuckDB 2.0.1, metadata cache | 10.72&nbsp;s | 3.74x | 2.51x |
| DuckDB 2.0.1 | 10.84&nbsp;s | 4.17x | 2.80x |
| DataFusion 56.0.0 | 11.51&nbsp;s | 3.46x | 2.32x |

- **Against Pivot**, iceblood's total is 12% lower, and per query the two are about level: iceblood is faster on 22 of 43. Without decompressed pages in either engine, it is 1.24x faster and slower on 11. Pivot's authors release it for Linux only; we built it for macOS.
- **Against a ClickHouse server**, iceblood is slower on one query, and without its data cache on 8, mostly aggregations with many groups. On the 24 queries for which the server takes at least 30 ms, the speedup is 1.99x, and 1.19x without the data cache.
- **Against the others**, it is slower than DataFusion on 2 of the shortest queries, and faster than Quixote, Lakeserve, DuckDB and blood_sql on all 43.
- **`clickhouse-local`** starts a process for each query, as in Quixote's suite, and takes about 20 ms for the shortest ones. The server runs all queries in one process, as iceblood does.
- **Method**: as above. The files are the suite's Zstandard version, not ClickHouse's originals; totals differ by at most 2.4% between rounds. iceblood and Pivot ran together on 2026-12-27, the other engines in earlier sessions from the 25th on. Quixote has no hand-written plans for ClickBench. Lakeserve runs without its reuse of results. See [per-query times and setup](docs/benchmarks/clickbench.md) and [TPC-H SF10 with the same engines](docs/benchmarks/tpch-sf10-local.md).

### Iceberg in R2: TPC-H SF10

Geometric mean time per query over Iceberg tables in Cloudflare R2, on 64-core ARM with 16 cores and 32 GB per engine (iceblood 0.1.2, 2026-12-25; lower is better):

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.1.2** | **953&nbsp;ms** | **78&nbsp;ms** |
| **iceblood 0.1.2, no data cache** | **1,014&nbsp;ms** | **661&nbsp;ms** |
| DuckDB 2.0.1, Parquet files | 1,151&nbsp;ms | 391&nbsp;ms |
| DataFusion 56.0.0, Parquet files | 1,369&nbsp;ms | 1,317&nbsp;ms |
| Polars 2.2.0, hand-written plans | 1,796&nbsp;ms | 1,203&nbsp;ms |
| ClickHouse 26.12.7.8 | 1,944&nbsp;ms | 399&nbsp;ms |
| DuckDB 2.0.1 | 2,023&nbsp;ms | 764&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2,269&nbsp;ms | 2,228&nbsp;ms |

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DuckDB 2.0.1, Parquet files | 1.21x | 4.99x | 1.14x | 0.59x |
| DataFusion 56.0.0, Parquet files | 1.44x | 16.77x | 1.35x | 1.99x |
| Polars 2.2.0, hand-written plans | 1.88x | 15.33x | 1.77x | 1.82x |
| ClickHouse 26.12.7.8 | 2.04x | 5.08x | 1.92x | 0.60x |
| DuckDB 2.0.1 | 2.12x | 9.74x | 2.00x | 1.16x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.38x | 28.39x | 2.24x | 3.37x |

- **Cold** is a new process. iceblood is the fastest on 21 of 22 queries; DataFusion is faster on Q13 (760 ms vs. 935 ms).
- **Warm**, iceblood's data cache keeps decompressed pages. Without it, iceblood downloads the data again, as Polars and DataFusion always do, and is faster than both on all 22 queries. DuckDB and ClickHouse keep their own caches and are then faster than iceblood: DuckDB on the Parquet files on 21 queries, ClickHouse on 20.
- **Parquet files** rows read the tables' files directly, without Iceberg metadata. **Hand-written plans** skip SQL parsing and optimization.
- **Memory**: Polars and DataFusion ran without a limit. **Quixote and blood_sql** are missing because the versions tested only read local files.
- **Link**: 25 to 28 Gbit/s over 64 connections, 61 to 67 ms to the first byte. See [per-query times and setup](docs/benchmarks/tpch-sf10.md).

### Iceberg in R2: TPC-DS SF10

Geometric mean time per query on the same machine and link, over the 93 queries that every engine runs (iceblood 0.1.2, 2026-12-25; lower is better):

Versions: iceblood 0.1.2, DuckDB 2.0.1, ClickHouse 26.12.7.8, Polars 2.2.0, DataFusion 56.0.0 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: bars of Cold, Warm -->

| Engine | Cold | Warm |
|---|---:|---:|
| **iceblood 0.1.2** | **752&nbsp;ms** | **83&nbsp;ms** |
| **iceblood 0.1.2, no data cache** | **976&nbsp;ms** | **604&nbsp;ms** |
| DataFusion 56.0.0, Parquet files | 1,014&nbsp;ms | 960&nbsp;ms |
| DuckDB 2.0.1, Parquet files | 1,162&nbsp;ms | 504&nbsp;ms |
| DataFusion 56.0.0, Parquet files, filter pushdown | 1,737&nbsp;ms | 1,681&nbsp;ms |
| Polars 2.2.0 | 1,814&nbsp;ms | 995&nbsp;ms |
| ClickHouse 26.12.7.8 | 2,383&nbsp;ms | 614&nbsp;ms |
| DuckDB 2.0.1 | 2,436&nbsp;ms | 1,114&nbsp;ms |

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query.

| iceblood's speedup over | Cold | Warm | Cold, no data cache | Warm, no data cache |
|---|---:|---:|---:|---:|
| DataFusion 56.0.0, Parquet files | 1.35x | 11.50x | 1.04x | 1.59x |
| DuckDB 2.0.1, Parquet files | 1.54x | 6.04x | 1.19x | 0.84x |
| DataFusion 56.0.0, Parquet files, filter pushdown | 2.31x | 20.13x | 1.78x | 2.78x |
| Polars 2.2.0 | 2.41x | 11.92x | 1.86x | 1.65x |
| ClickHouse 26.12.7.8 | 3.17x | 7.36x | 2.44x | 1.02x |
| DuckDB 2.0.1 | 3.24x | 13.34x | 2.50x | 1.84x |

- **Cold**, iceblood is the fastest on 68 of 99 queries, DataFusion on 31. Without the data cache, the two are about equally fast on average.
- **Warm**, iceblood is the fastest on all 99 with its data cache. Without it, iceblood downloads the data again on every run, as Polars and DataFusion do, and is faster than both on average. DuckDB and ClickHouse keep their caches in memory: DuckDB on the Parquet files is then faster on 73 of 99, ClickHouse on 54 of 93.
- **All 99**: iceblood takes 758 ms cold and 84 ms warm. ClickHouse fails 6 queries (Q36, Q47, Q49, Q57, Q66, Q75).
- **SQL**: every engine starts from SQL text here, Polars included. See [per-query times and setup](docs/benchmarks/tpcds-sf10.md).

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
- **Notebook**: SQL and Markdown cells, charts, pivot tables, and inputs in a native window, saved as a plain `.sql` file (`iceblood notebook`, see [Notebook](docs/notebook.md)).
- **MCP server**: Tables and notebooks as tools for AI models, with tasks for long queries and skills (`iceblood mcp`, or `/mcp` of `iceblood serve`, see [MCP server](docs/mcp.md)).
- **Profiling and tracing**: `EXPLAIN ANALYZE`, per-statement profiles (`--profile`), and [OpenTelemetry traces](docs/tracing.md) over OTLP.
- **Python package**: `iceblood.sql(...)` with Arrow, pandas, and Polars results, the engine included (`pip install iceblood`, see [Python](docs/python.md)).
- **dbt adapter**: Tables, views, incremental models, snapshots, and seeds in Iceberg catalogs, with partitioning and sort orders as model configs. Installs with `pip install dbt-iceblood`, see [dbt](docs/dbt.md).
- **Node.js package**: `await query(...)` with objects, async iteration, and Arrow results, TypeScript types and the engine included (`npm install iceblood`, see [Node.js](docs/node.md)).
- **WebAssembly**: The same engine in the browser, reading Iceberg REST catalogs, object stores, and local files without a server, as the `iceblood-wasm` npm package with the API of the Node.js one (see [WebAssembly](docs/webassembly.md)).
- **Tested against DuckDB**: Every code change runs a fixed set of thousands of random queries on both engines and compares the results. All answers to TPC-H and TPC-DS at SF10 are the same. Spark, Trino, and PyIceberg read the Iceberg tables that iceblood writes, and iceblood reads theirs and Flink's (see [tests](tests/README.md)).

## Quick start

```sh
brew install nicosuave/tap/iceblood
pip install iceblood
npm install iceblood
```

Homebrew covers macOS on Apple Silicon and Linux. The [Python](docs/python.md) and [Node.js](docs/node.md) packages contain the engine; `pip` also installs the `iceblood` command, and `npx iceblood` runs it.

[Releases](https://github.com/nicosuave/iceblood/releases/latest) have `.deb` and `.rpm` packages and `.tar.gz` archives for Linux (x86-64, ARM64; glibc 2.34+), an archive for macOS 15+ (Apple Silicon), and a `.zip` for Windows (x86-64). x86-64 requires AVX2. See [Install](docs/getting-started.md#install).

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

### Connect to an Iceberg REST catalog

Configure one or more catalogs in `~/.iceblood/init.sql` (loaded automatically on startup):

```sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET 'secret');
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

Then run queries or start the HTTP server:

```sh
./iceblood                                     # interactive SQL shell
./iceblood tables                              # list namespaces in the current catalog
./iceblood tables shop                         # list tables in a namespace
./iceblood "SELECT count(*) FROM orders"       # queries prod.shop.orders
./iceblood serve                               # serve attached catalogs over HTTP (Arrow IPC)
```

You can also configure a single catalog with environment variables (`ICEBERG_CATALOG_URI`, `ICEBERG_CATALOG_WAREHOUSE`, `ICEBERG_CATALOG_CREDENTIAL` or `ICEBERG_CATALOG_TOKEN`). See [Storage and catalogs](docs/storage.md) for AWS Glue, S3 Tables, and cloud credentials.

### Query standalone Parquet, CSV, and JSON files

Parquet, CSV, and JSON paths, URLs, and globs work without any catalog:

```sh
./iceblood "SELECT * FROM 's3://bucket/logs/*.parquet' LIMIT 10"
./iceblood "SELECT * FROM 's3://bucket/events/*.ndjson.gz' LIMIT 10"
./iceblood "COPY (FROM 'orders.csv') TO 'orders.parquet'"
```

See [Getting started](docs/getting-started.md) for a walkthrough covering catalogs, standalone files, and local/object-store table folders (`--folder`).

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

## Benchmark details

- **Local Parquet** (iceblood d0fc1b74): against [Quixote 0.5.1](docs/benchmarks/quixote.md) at SF10 on 4 x86 cores, first-run speedup is 1.14x on TPC-H (slower on 6 of 22) and 2.92x on TPC-DS (slower on 3 of 94). Warm, it is 2.43x and 4.58x; most of the TPC-H lead comes from iceblood's data cache: without it, 1.13x. In Quixote's own suite on an Apple M5 Pro (18 threads), iceblood 2bb1fd09 is slower on the first run of TPC-H SF10 (0.82x vs. Quixote 0.5.1, 0.77x vs. its main branch at aed2abd9) and slower warm without its data cache. At SF100 on that laptop, see [warm runs of a newer build](docs/benchmarks/local-parquet.md).
- **Methodology**: [versions, machines, settings and commands](docs/benchmarks/methodology.md) of every benchmark, and what favors which engine.

## Current limitations

- **Maturity**: Blood is pre-alpha, and its TLS implementation, which iceblood uses, has not been audited.
- **Cloud services**: AWS S3 Tables has been tested live, read-only. Google Cloud Storage and Azure with credentials have only been tested against emulators and mock servers. See [Object stores](docs/storage.md#object-stores).
- **SQL**: No subqueries inside lambdas, or `SAVEPOINT`, and no geometric computations such as distance or area. See [Unsupported SQL features](docs/sql.md#unsupported-sql-features).
- **DuckDB compatibility**: DuckDB's own SQL test suite does not pass in full yet. See [Differences from DuckDB](docs/sql.md#differences-from-duckdb).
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
- [WebAssembly](docs/webassembly.md) — `import { connect } from 'iceblood-wasm'`: the engine in a browser, CORS, and limits
- [Performance and tuning](docs/performance.md) — pruning, `EXPLAIN ANALYZE`, CLI flags, caching, and memory limits
- [Tracing](docs/tracing.md) — OpenTelemetry spans, trace context, and privacy
- [Architecture](docs/architecture.md) — engine design from planning to commits, with source links and the package map

## Development

Run the full unit test suite:

```sh
blood test $(ls -d pkg/*/)
```

See [Architecture](docs/architecture.md) for package boundaries and integration tests, and [Writing Blood](docs/writing-blood.md) before modifying Blood code.

## License

iceblood is released under the [MIT License](LICENSE). Vendored and adapted code keeps its own license, listed in [Third-party notices](THIRD_PARTY_NOTICES.md).
