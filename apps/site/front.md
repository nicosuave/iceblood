# iceblood

iceblood queries Iceberg tables where they are, in S3, R2, GCS or Azure, and plain Parquet, CSV and JSON files beside them. SQL parser, optimizer, vectorized execution, Parquet, ORC and Avro readers, the Iceberg implementation, the HTTP client and TLS are written in Blood and link into one binary, without C, C++ or Rust dependencies. The SQL dialect is DuckDB's. It installs from Homebrew, PyPI and npm, or as a [single binary, .deb or .rpm](../../docs/getting-started.md#install).

## Benchmarks

Each chart names the data size, the machine and the build. The other engines are DuckDB, ClickHouse, Quixote, Polars, DataFusion, blood_sql, Pivot and Lakeserve, all on the same files.

### Local Parquet: TPC-H SF100

<!-- results of README.md -->

iceblood keeps decompressed pages in memory between queries, which takes more memory: 21 GiB at the peak, 4 GiB without. The row without this data cache is the like-for-like comparison; there Quixote's hand-written plans are faster on Q21, Q13 and Q16, and blood_sql on Q20 and Q14. iceblood, DuckDB, DataFusion, blood_sql and Quixote's SQL row start from SQL text.

[Method, spread between rounds, per-query times](../../docs/benchmarks/local-parquet.md)

### Local Parquet: ClickBench

<!-- results of README.md -->

Pivot is faster than iceblood on 25 of 43 queries. Both keep decompressed pages in memory between queries; without them in either engine, iceblood is 1.04x faster. Pivot's authors release it for Linux only, so we built it for macOS. A ClickHouse server is faster on 6 queries, and on 11 when iceblood runs without its data cache. DataFusion is faster on 4 of the shortest and Quixote on one.

[Method, spread between rounds, per-query times](../../docs/benchmarks/clickbench.md) · [TPC-H SF10 with the same engines](../../docs/benchmarks/tpch-sf10-local.md) · [ZeroDuck, on Linux](../../docs/benchmarks/zeroduck.md)

### Iceberg in R2: TPC-H SF10

<!-- results of README.md -->

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query. It is the fastest on 21 of 22 queries, DataFusion on Q13. Without the data cache, iceblood downloads the data again on warm runs, as Polars and DataFusion always do, and is faster than both. DuckDB on the Parquet files and ClickHouse keep their caches, and are then faster than iceblood on 21 and 20 of 22 queries. Rows marked Parquet files read the tables' files without Iceberg metadata; Polars' plans are written by hand. Quixote and blood_sql only read local files in the versions tested.

[Link, settings, per-query times](../../docs/benchmarks/tpch-sf10.md)

### Iceberg in R2: TPC-DS SF10

<!-- results of README.md -->

Cold times leave out opening the tables. iceblood's still include it, because it opens them inside the query. Cold, it is the fastest on 68 of 99 queries and DataFusion on 31; warm, it is the fastest on all 99. Without its data cache, iceblood downloads the data again on every warm run, while DuckDB and ClickHouse keep theirs in memory: DuckDB on the Parquet files is then faster on 73 queries and ClickHouse on 54 of 93. The times cover the 93 queries that ClickHouse runs too.

[Link, settings, per-query times](../../docs/benchmarks/tpcds-sf10.md)

## Every query

Time of the other engine divided by iceblood's, for each query, on a logarithmic scale. Bars below 1x are queries that iceblood loses.

### ClickBench

<!-- by query: docs/benchmarks/clickbench.md -->

### TPC-H SF100, local

<!-- by query: docs/benchmarks/local-parquet.md -->

### TPC-H SF10, Iceberg in R2

<!-- by query: docs/benchmarks/tpch-sf10.md -->

### TPC-DS SF10, Iceberg in R2

<!-- by query: docs/benchmarks/tpcds-sf10.md -->

## Notebook app

[Download for macOS](https://github.com/nicosuave/iceblood/releases/download/v0.3.0/iceblood-notebook-0.3.0-macos-arm64.zip) [Download for Windows](https://github.com/nicosuave/iceblood/releases/download/v0.3.0/iceblood-notebook-0.3.0-windows-x86_64.zip)

SQL and Markdown cells, charts, pivot tables and inputs in a native window, saved as a plain `.sql` file. The app contains the engine and attaches the catalogs of `~/.iceblood/init.sql`.

With Homebrew: `brew install --cask nicosuave/tap/iceblood-notebook`

The macOS app is notarized by Apple and requires Apple Silicon and macOS 15. The Windows build requires x86-64 with AVX2. [Install and use](../../docs/notebook.md)

<!-- picture of the notebook -->

## One query from SQL to pages

TPC-H Q3 at SF10, on the Iceberg tables in R2, in a new process with nothing cached. `customer` has 1.5 million rows, `orders` 15 million and `lineitem` 60 million. The query reads 434 MB of them.

```sql
SELECT l_orderkey, sum(l_extendedprice * (1 - l_discount)) AS revenue, o_orderdate, o_shippriority
FROM customer, orders, lineitem
WHERE c_mktsegment = 'BUILDING' AND c_custkey = o_custkey AND l_orderkey = o_orderkey
  AND o_orderdate < DATE '1995-03-15' AND l_shipdate > DATE '1995-03-15'
GROUP BY l_orderkey, o_orderdate, o_shippriority
ORDER BY revenue DESC, o_orderdate
LIMIT 10;
```

### Where the 1.2 seconds go

Median of 7 runs, iceblood 0.1.2, 2026-12-25, 16 of 64 ARM cores, 62 ms to the first byte. The numbers are from [`EXPLAIN ANALYZE`](../../docs/performance.md#reading-explain-analyze). [Machine and link](../../docs/benchmarks/methodology.md#iceberg-on-r2)

<!-- chart: timeline of Time -->

| Stage | Time | Files | Rows read | Rows left | Fetched | Filtered by |
|---|---:|---:|---:|---:|---:|---|
| Open and plan | 291 ms | | | | | |
| Scan `customer` | 92 ms | 1 | 1,500,000 | 300,276 | 2.9 MB | `c_mktsegment` |
| Scan `orders` | 380 ms | 3 | 15,000,000 | 1,461,923 | 86.0 MB | `o_orderdate`, customer keys |
| Scan `lineitem`, join, group | 468 ms | 11 | 59,986,052 | 302,114 | 345.5 MB | `l_shipdate`, order keys |

### What the plan does

- **Waiting, not computing**: opening takes a few round trips of 62 ms each, one after the other. In every scan, the workers wait for the network for longer than they decode.
- **Smallest input first**: `customer` runs alone. Its 300,276 keys become an exact filter of the `orders` scan, so `customer` drops out of the join.
- **Keys move down**: 1,461,923 order keys filter `lineitem` inside its scan. Of 60 million rows, 302,114 pass them and `l_shipdate`.
- **One pipeline**: scan, join, aggregation and top 10 of the last stage run on each worker without materializing the join.
- **Estimates are corrected**: `orders` was expected to return 7.3 million rows. The joins that remain are ordered with the actual number.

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
- **Operators that can't spill**: non-equi joins, `list()` without `GROUP BY`, and some window functions over whole partitions.
- **Writes**: always merge-on-read. No copy-on-write, no equality deletes.
- **First runs**: from local files, iceblood was slower than Quixote on the first run of TPC-H SF10 when last measured, with an older build. At SF100 it is [faster on 20 of 22 queries](../../docs/benchmarks/local-parquet.md#first-runs).

[All limitations](../../README.md#current-limitations)
