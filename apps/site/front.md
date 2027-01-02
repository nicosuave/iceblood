# iceblood

iceblood queries Iceberg tables where they are, in S3, R2, GCS or Azure, and plain Parquet, CSV and JSON files beside them. SQL parser, optimizer, vectorized execution, Parquet, ORC and Avro readers, the Iceberg implementation, the HTTP client and TLS are written in Blood and link into one binary, without C, C++ or Rust dependencies. The SQL dialect is DuckDB's. It installs from Homebrew, PyPI and npm, or as a [single binary, .deb or .rpm](../../docs/getting-started.md#install).

## Benchmarks

As of December 31, 2026, iceblood is the fastest Iceberg engine in [ClickBench](https://benchmark.clickhouse.com/#storage=+iceberg&category=-joke), ClickHouse's public benchmark: first on all nine machines by its combined score.

The TPC workloads below are derived from TPC-H and TPC-DS, so not comparable to published TPC results.

### Local Parquet: TPC-H SF100

<!-- results of README.md -->

[Method, spread between rounds, per-query times](../../docs/benchmarks/local-parquet.md) · [TPC-H SF10](../../docs/benchmarks/tpch-sf10-local.md)

### Local Parquet: ClickBench

<!-- results of README.md -->

[Method, spread between rounds, per-query times](../../docs/benchmarks/clickbench.md)

### Iceberg in R2: TPC-H SF10

<!-- results of README.md -->

[Link, settings, per-query times](../../docs/benchmarks/tpch-sf10.md)

### Iceberg in R2: TPC-DS SF10

<!-- results of README.md -->

[Link, settings, per-query times](../../docs/benchmarks/tpcds-sf10.md)

### Iceberg in R2: TPC-H SF100

<!-- results of README.md -->

[Link, settings, per-query times](../../docs/benchmarks/tpch-sf100.md)

### Iceberg in R2: TPC-DS SF100

<!-- results of README.md -->

[Link, settings, per-query times](../../docs/benchmarks/tpcds-sf100.md)

## Every query

Time of the other engine divided by iceblood's, for each query, on a logarithmic scale.

### ClickBench

<!-- by query: docs/benchmarks/clickbench.md -->

### TPC-H SF100, local

<!-- by query: docs/benchmarks/local-parquet.md -->

### TPC-H SF10, Iceberg in R2

<!-- by query: docs/benchmarks/tpch-sf10.md without Parquet files -->

### TPC-DS SF10, Iceberg in R2

<!-- by query: docs/benchmarks/tpcds-sf10.md without Parquet files -->

## Notebook app

[Download for macOS](https://github.com/nicosuave/iceblood/releases/download/v0.5.1/iceblood-notebook-0.5.1-macos-arm64.zip) [Download for Windows](https://github.com/nicosuave/iceblood/releases/download/v0.5.1/iceblood-notebook-0.5.1-windows-x86_64.zip)

SQL and Markdown cells, charts, pivot tables and inputs in a native window, saved as a plain `.sql` file. The app contains the engine and attaches the catalogs of `~/.iceblood/init.sql`.

With Homebrew: `brew install --cask nicosuave/tap/iceblood-notebook`

The macOS app is notarized by Apple and requires Apple Silicon and macOS 15. The Windows build requires x86-64 with AVX2. [Install and use](../../docs/notebook.md)

<!-- picture of the notebook -->

## How it works

A cold query over object storage is bound by round trips and bytes before it is bound by CPU. [Read the architecture](../../docs/architecture.md)

### Fewer round trips

All tables of a statement open at once. Manifests, footers and page indexes are requested as soon as their location is known.

### Fewer bytes

Filters, join keys and deletes rule out files, row groups and pages before their data is requested.

### Plans that adapt

After each stage, the remaining joins are ordered again with the actual row counts, and its keys filter the next scans.

## SQL

DuckDB's dialect and 573 of its [functions](../../docs/functions-list.md), on Iceberg tables. [Queries](../../docs/queries.md) goes through `SELECT` by example, the [SQL reference](../../docs/sql.md) lists the differences.

### Attach a catalog

```sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET 'secret');
ATTACH 'sales' AS prod (
    TYPE iceberg,
    URI 'https://catalog.example.com/api/catalog'
);
USE prod.shop;
```

### Join with a running server

```sql
ATTACH 'https://sql.example.com' AS far (TYPE iceblood, TOKEN getenv('TOKEN'));

SELECT c.name, sum(o.total)
FROM customers c
JOIN far.shop.orders o ON o.customer = c.id
WHERE o.day >= DATE '2026-12-01'
GROUP BY c.name;
```

### Apply a change feed

```sql
MERGE INTO orders o
USING (
    SELECT * FROM changes
    QUALIFY row_number() OVER (PARTITION BY id ORDER BY seq DESC) = 1
) c ON o.id = c.id
WHEN MATCHED AND c.op = 'D' THEN DELETE
WHEN MATCHED THEN UPDATE SET total = c.total
WHEN NOT MATCHED AND c.op <> 'D' THEN
    INSERT (id, total) VALUES (c.id, c.total);
```

### Join on the latest earlier row

```sql
SELECT o.id, o.region, o.day, r.rate
FROM orders o
ASOF LEFT JOIN rates r
  ON o.region = r.region AND o.day >= r.since;
```

### Read history

```sql
SELECT * FROM orders VERSION AS OF 5781947118336215154;

SELECT * FROM table_changes(
    'orders',
    start_timestamp => TIMESTAMP '2026-12-01',
    net_changes => true
);
```

### Search text and vectors

```sql
CREATE INDEX ON notes USING text (body);

SELECT id, bm25(body, 'disk failure') AS score
FROM notes ORDER BY score DESC, id LIMIT 10;

SELECT id FROM notes
ORDER BY embedding <=> [1, 0, 0] LIMIT 2;
```

### Query files without a catalog

```sql
SELECT * FROM 's3://bucket/logs/*.parquet' LIMIT 10;

COPY (FROM 'orders.csv') TO 'orders.parquet';
```

### Build models with dbt

`dbt-iceblood` runs dbt projects without a database beside them. A run merges the new rows in one commit; partitions and sort order are model configs. [dbt adapter](../../docs/dbt.md)

<!-- not run: a dbt model -->
```sql
{{ config(
    materialized='incremental',
    unique_key='order_id',
    partitioned_by='month(placed_at)'
) }}
SELECT * FROM {{ ref('stg_orders') }}
{% if is_incremental() %}
WHERE placed_at > (
    SELECT max(placed_at) FROM {{ this }}
)
{% endif %}
```

### Compact and clean up tables

Compaction, delete file rewrites, snapshot expiration, orphan file removal, rollback and import are `CALL` procedures, named as in Iceberg's Spark extension. They run in the same binary, without a Spark cluster, and only when called. [Table maintenance](../../docs/maintenance.md)

```sql
-- what the table needs, most urgent first
CALL system.maintenance_report('shop.orders');

CALL system.rewrite_data_files(
    table => 'shop.orders',
    sort_order => 'hilbert(region, id)'
);
CALL system.expire_snapshots(
    table => 'shop.orders',
    retain_last => 10
);
```

## Server access

`iceblood serve` offers the same tables over HTTP, PostgreSQL's protocol and Arrow Flight SQL, and decides for each caller which of them to show. [Server](../../docs/server.md)

### PostgreSQL clients

`iceblood serve --pg-listen` answers PostgreSQL's wire protocol: psql, psycopg, asyncpg and SQLAlchemy query Iceberg tables with parameters, transactions, cancellation and `COPY` in both directions, over TLS and SCRAM. The SQL stays iceblood's. [PostgreSQL clients](../../docs/postgresql.md)

```sh
psql -h sql.example.com -U ana iceblood \
  -c "SELECT count(*) FROM sales.orders"
```

### Authentication and access control

Callers sign in with OIDC tokens, API keys or passwords. Scopes say who may read and write, and rules give users, groups and OIDC roles rights on tables. They hold over HTTP, PostgreSQL's protocol, Flight SQL and MCP. [Authentication](../../docs/authentication.md)

```json
"access": [
  {"group": "analysts",
   "tables": ["prod.sales.*"],
   "rights": ["select"]},
  {"group": "loaders",
   "tables": ["prod.sales.*"],
   "rights": ["select", "insert", "change"]}
]
```

### Arrow Flight SQL

`iceblood serve --flight-listen` answers Flight SQL over gRPC, for its ADBC driver and `pyarrow.flight`. [Flight SQL](../../docs/flight.md)

## Interfaces

### Shell and command line

One binary with DuckDB-style dot commands and output formats, or a query as an argument. [Command line](../../docs/cli.md), [shell](../../docs/shell.md)

### Server

`iceblood serve` runs each query in an engine process of its own and streams Arrow over HTTP. On Linux the engines share fetched blocks in `/dev/shm`. [Server](../../docs/server.md)

### MCP

`iceblood mcp` offers tables and notebooks as tools to AI models, and `iceblood serve` does the same at `/mcp`. [MCP server](../../docs/mcp.md)

### ADBC

A native driver for Python, Go, Rust, R and C, with parameters, transactions, cancellation and parallel result streams. [Driver](../../docs/server.md#adbc-driver)

### Python

`pip install iceblood`: results as Arrow, pandas, Polars or tuples, with the engine in a process of its own. [Python](../../docs/python.md)

### dbt

`pip install dbt-iceblood`: dbt models as Iceberg tables and views, with the engine in the package. Incremental models, snapshots, seeds and contracts. [dbt](../../docs/dbt.md)

### Node.js

`npm install iceblood`: rows as objects, async iteration or Arrow, with TypeScript types and the engine in a process of its own. [Node.js](../../docs/node.md)

### WebAssembly

`npm install iceblood-wasm`: the same parser, planner and scanner in the browser, against REST catalogs, object stores and local files. Read-only, single-threaded. [WebAssembly](../../docs/webassembly.md)

### Notebook

`iceblood notebook FILE` opens the same window as the [app](#notebook-app), with the command line's options. [Notebook](../../docs/notebook.md)

### Profiles and traces

`EXPLAIN ANALYZE`, a profile for each statement, and OpenTelemetry spans over OTLP. [Tracing](../../docs/tracing.md)

## Tested against DuckDB

Every code change runs a fixed set of thousands of random queries on iceblood and DuckDB and compares the results. All answers to TPC-H and TPC-DS at SF10 are the same as DuckDB's.

Iceberg tables are exchanged with other engines: Spark, Trino and PyIceberg read what iceblood writes, and iceblood reads tables written by them and by Flink. [Test scripts](../../tests/README.md)

## Limits

- **Pre-alpha**: Blood itself is pre-alpha, and its TLS implementation has not been audited.
- **DuckDB compatibility**: DuckDB's own SQL test suite doesn't pass in full yet. [Known differences](../../docs/sql.md#differences-from-duckdb)
- **Single node**: a query runs in one process. There is no distributed execution.
- **Cloud services**: AWS S3 Tables has been tested live, read-only. GCS and Azure have only been tested against emulators.
- **Access control**: rights are set in a file that the server reads at startup. No `GRANT`, row filters or column masks.
- **Operators that can't spill**: non-equi joins, `list()` without `GROUP BY`, and some window functions over whole partitions.
- **Writes**: always merge-on-read. No copy-on-write, no equality deletes.

[All limitations](../../README.md#current-limitations)
