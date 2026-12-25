# <img src="assets/icon-128.png" alt="" width="44" align="top"> iceblood

An analytical SQL query engine for Apache Iceberg tables on object storage, written in pure [Blood](https://blood-lang.org).

The SQL parser, planner, execution engine, Parquet/ORC/Avro readers, Iceberg implementation, object storage clients, and TLS stack are all written in Blood with zero C, C++, or Rust dependencies.

## Benchmarks

### Local Parquet: TPC-H SF100

Total time of the 22 queries, warm, on an Apple M5 Pro laptop with 18 threads and 64 GB (600M lineitem rows, 24.3 GB of Parquet; iceblood c9bea8d4, 2026-12-25; lower is better):

Versions: iceblood c9bea8d4, Quixote 0.5.1 (main, aed2abd9), Polars 2.2.0, DuckDB 2.0.1, blood_sql 0.1.0 (522be255) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood c9bea8d4** | **9.7 s** | | |
| **iceblood c9bea8d4, no data cache** | **14.3 s** | | |
| Quixote 0.5.1 (aed2abd9), hand-written plans | 15.8 s | 1.63x | 1.13x |
| Quixote 0.5.1 (aed2abd9), SQL | 18.5 s | 1.90x | 1.32x |
| Polars 2.2.0, hand-written plans | 23.2 s | 2.25x | 1.56x |
| DuckDB 2.0.1, metadata cache | 25.6 s | 2.60x | 1.81x |
| DuckDB 2.0.1 | 27.9 s | 2.83x | 1.97x |
| blood_sql 0.1.0 (522be255) | 28.9 s | 2.84x | 1.97x |

- **Without the data cache**, iceblood is slower than Quixote's hand-written plans on Q21, Q13 and Q16, by the most on Q21 (1,636 ms vs. 1,455 ms), and faster than every other engine on all 22 queries. With the cache on, it is the fastest on all 22.
- **Data cache**: iceblood keeps decompressed data in memory between queries by default, which uses more memory; the other engines read the files again from the OS page cache. The rows without it are the like-for-like comparison.
- **Hand-written plans** skip SQL parsing and optimization. iceblood, DuckDB, blood_sql and Quixote's SQL row start from SQL text.
- **Method**: three rounds, a cooled laptop and freshly reloaded files before every engine, and a different engine order in each round; totals differ by at most 3.0% between rounds. Speedups are geometric means over the queries. See [per-query times and setup](docs/benchmarks/local-parquet.md).

### Local Parquet: ClickBench

Total time of the 43 queries over 100M rows, warm, on the same laptop and build (iceblood c9bea8d4, 2026-12-25; lower is better):

Versions: iceblood c9bea8d4, ClickHouse 26.12.2.9, Quixote 0.5.1 (main, aed2abd9), DuckDB 2.0.1, blood_sql 0.1.0 (522be255) · [Methodology](docs/benchmarks/methodology.md#local-parquet-laptop)

<!-- chart: bars of Total -->

| Engine | Total | iceblood's speedup | iceblood's speedup, no data cache |
|---|---:|---:|---:|
| **iceblood c9bea8d4** | **3.50 s** | | |
| **iceblood c9bea8d4, no data cache** | **4.99 s** | | |
| ClickHouse 26.12.2.9 | 5.37 s | 1.93x | 1.41x |
| Quixote 0.5.1 (aed2abd9), SQL | 6.95 s | 1.83x | 1.33x |
| DuckDB 2.0.1, metadata cache | 10.67 s | 2.64x | 1.92x |
| DuckDB 2.0.1 | 10.76 s | 2.94x | 2.14x |
| blood_sql 0.1.0 (522be255) | 11.10 s | 3.30x | 2.41x |

- **Without the data cache**, iceblood is slower than ClickHouse on 16 of 43 queries, mostly aggregations with many groups, and slower than Quixote on 13, seven of them by 2 ms or less.
- **With the data cache**, it is slower than ClickHouse on 5 queries and slower than Quixote on 6.
- **Short queries** raise the speedup over ClickHouse, which takes about 20 ms for the shortest ones: on the 28 queries for which it takes at least 30 ms, the speedup is 1.63x, and 1.08x without the data cache.
- **Method**: as above, except that ClickHouse runs each query in a process of its own, as in Quixote's suite. The files are the suite's Zstandard version, not ClickHouse's originals; totals differ by at most 1.7% between rounds. Quixote has no hand-written plans for ClickBench. See [per-query times and setup](docs/benchmarks/clickbench.md).

### Iceberg on object storage: TPC-H and TPC-DS SF10

Geometric mean time per query on 4 x86 cores (iceblood 9163e068, 2026-12-24; lower is better):

Versions: iceblood 9163e068, DuckDB 2.0.1, ClickHouse 26.12.4.14 · [Methodology](docs/benchmarks/methodology.md#iceberg-on-simulated-s3)

<!-- chart: bars of TPC-H cold, TPC-H warm, TPC-DS cold, TPC-DS warm -->

| Engine | TPC-H cold | TPC-H warm | TPC-DS cold | TPC-DS warm |
|---|---:|---:|---:|---:|
| **iceblood 9163e068** | **961 ms** | **232 ms** | **446 ms** | **134 ms** |
| DuckDB 2.0.1 | 1,626 ms (iceblood 1.7x faster) | 1,099 ms (iceblood 4.7x faster) | 1,317 ms (iceblood 3.0x faster) | 825 ms (iceblood 6.2x faster) |
| ClickHouse 26.12.4.14 | 2,920 ms (iceblood 3.0x faster) | 1,139 ms (iceblood 4.9x faster) | 2,070 ms (iceblood 4.6x faster) | 803 ms (iceblood 6.0x faster) |

- Faster on all 22 [TPC-H queries](docs/benchmarks/tpch-sf10.md) and all 99 [TPC-DS queries](docs/benchmarks/tpcds-sf10.md). ClickHouse rejects 6 of the 99, so the TPC-DS times cover the 93 queries that every engine runs. On all 99, iceblood is 2.9x (cold) and 6.1x (warm) faster than DuckDB.
- **Setup**: every engine reads the same Iceberg tables over HTTPS from a **simulated** S3 store on the same machine, with 3 cores for the engine and 1 for the store. All iceblood results were verified against DuckDB.
- **Warm** runs repeat a query in the same process. iceblood's data cache also keeps decompressed Parquet pages; DuckDB and ClickHouse, as configured, cache file contents as stored.
- **Caveat**: iceblood was tuned against this simulator, and DuckDB and ClickHouse were not tuned for it beyond more threads. DuckDB is closer when it scans the Parquet files directly, and faster on 54 of 99 TPC-DS queries at SF1 with its metadata caches populated. See [Benchmark details](#benchmark-details).

## Features

- **DuckDB-compatible SQL**: Joins (including `ASOF`), correlated subqueries, recursive CTEs, window functions, `GROUPING SETS`, `PIVOT`, `MATCH_RECOGNIZE`, `SUMMARIZE`, lambdas, macros, `VARIANT`, geometry/geography types, and all 571 [DuckDB 2.0.1 functions](docs/functions-list.md). Runs all TPC-H and TPC-DS queries.
- **Object-storage-first execution**: Manifest pruning, Parquet statistics/page-index/dictionary/Bloom-filter skipping, adaptive join ordering, runtime filter pushdown, late materialization, and multi-tier caching (in-memory, shared memory, and optional disk cache).
- **Iceberg v2 and v3 native**: Position and equality deletes, deletion vectors, schema and partition evolution, time travel, branches/tags, metadata tables, changelogs, and REST catalogs with vended credentials or remote signing.
- **Multi-catalog sessions**: DuckDB-style `ATTACH`, `CREATE SECRET`, and `USE` statements via `~/.iceblood/init.sql`, or environment variables for REST catalogs, AWS Glue, and S3 Tables.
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

Install [Blood](https://blood-lang.org) 0.0.19 (Linux requires Clang 16+), then build:

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
sh install.sh --version 0.0.19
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

- **Direct Parquet scans** (iceblood 0a1d2951 at SF10 and baaf653e at SF1, DuckDB 2.0.1): with DuckDB on `read_parquet` (no Iceberg metadata resolution) and iceblood on Iceberg, cold speedup is 1.22x on TPC-H SF10, 1.58x on TPC-DS SF10 and 1.62x on TPC-DS SF1. With DuckDB's metadata caches populated before the query, it is 1.14x, 1.31x and 0.98x: DuckDB is faster on 54 of 99 queries at SF1. With both engines on the Parquet files, SF1 is 1.15x (slower on 29). With process startup excluded and warm metadata in both engines, iceblood on Iceberg is at 1.65x (slower on 4). See [DuckDB scan configurations](docs/benchmarks/conditions.md).
- **Event queries** (iceblood a0833b5f, DuckDB 2.0.1): on [12 product analytics cases](docs/benchmarks/events.md) over synthetic Iceberg tables, cold speedup over DuckDB is 1.25x to 9.5x at 1-2 ms TTFB and 1.07x to 5.09x at 40 ms, except for correlated subqueries with three outer rows at 1-2 ms (0.95x).
- **Local Parquet** (iceblood d0fc1b74): against [Quixote 0.5.1](docs/benchmarks/quixote.md) at SF10 on 4 x86 cores, first-run speedup is 1.14x on TPC-H (slower on 6 of 22) and 2.92x on TPC-DS (slower on 3 of 94). Warm, it is 2.43x and 4.58x; most of the TPC-H lead comes from iceblood's data cache: without it, 1.13x. In Quixote's own suite on an Apple M5 Pro (18 threads), iceblood 2bb1fd09 is slower on the first run of TPC-H SF10 (0.82x vs. Quixote 0.5.1, 0.77x vs. its main branch at aed2abd9) and slower warm without its data cache. At SF100 on that laptop, see [warm runs of a newer build](docs/benchmarks/local-parquet.md).
- **File layouts and concurrency** (iceblood ed2da3db, DuckDB 2.0.1): on [Snappy, dictionary-fallback and skewed layouts](docs/benchmarks/tpch-sf10-layouts.md) of TPC-H SF10 no query is slower: 1.6x to 1.8x cold and 2.3x to 4.7x warm vs. DuckDB. With [1 to 8 concurrent streams](docs/benchmarks/tpch-sf10-streams.md), throughput is 1.4x to 2.3x DuckDB's.
- **Methodology**: [versions, machines, settings and commands](docs/benchmarks/methodology.md) of every benchmark, and what favors iceblood; the [benchmark harness](apps/bench/README.md) describes metrics and the limitations of the simulator.

## Current limitations

- **Maturity**: Blood is pre-alpha, and its TLS implementation, which iceblood uses, has not been audited.
- **Cloud services**: AWS S3 Tables has been tested live, read-only. Google Cloud Storage and Azure with credentials have only been tested against emulators and mock servers. See [Object stores](docs/storage.md#object-stores).
- **SQL**: No subqueries inside lambdas, `SAVEPOINT`, `BIGNUM`, or language-specific collations, and no geometric computations such as distance or area. See [Unsupported SQL features](docs/sql.md#unsupported-sql-features).
- **DuckDB compatibility**: DuckDB's own SQL test suite does not pass in full yet. See [Differences from DuckDB](docs/sql.md#differences-from-duckdb).
- **Memory**: Non-equi joins, `list()` without `GROUP BY`, and window partitions for some frames have to fit in memory. See [Memory](docs/performance.md#memory).
- **File formats**: Parquet pages with Brotli, LZO, or legacy `LZ4` compression and encrypted Parquet files are not supported. ORC files do not support LZO/Brotli compression, union columns, or encryption.
- **Platforms**: The notebook window runs on macOS and Windows; Blood cannot build it on Linux. The WebAssembly build is read-only and single-threaded.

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
