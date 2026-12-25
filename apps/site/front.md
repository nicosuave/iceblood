# iceblood

iceblood queries Iceberg tables where they are, in S3, R2, GCS or Azure, and plain Parquet, CSV and JSON files beside them. SQL parser, optimizer, vectorized execution, Parquet, ORC and Avro readers, the Iceberg implementation, the HTTP client and TLS are written in Blood and link into one binary, without C, C++ or Rust dependencies. The SQL dialect is DuckDB's. It installs from Homebrew, PyPI and npm, or as a [single binary, .deb or .rpm](../../docs/getting-started.md#install).

## Benchmarks

Each chart names the data size, the machine and the build. The other engines are DuckDB, ClickHouse, Quixote, Polars and blood_sql, all on the same files.

### Local Parquet: TPC-H SF100

<!-- results of README.md -->

iceblood keeps decompressed pages in memory between queries, which takes more memory: 21 GiB at the peak, 4 GiB without. The row without this data cache is the like-for-like comparison; there Quixote's hand-written plans are faster on Q21, Q13 and Q16. iceblood, DuckDB, blood_sql and Quixote's SQL row start from SQL text.

[Method, spread between rounds, per-query times](../../docs/benchmarks/local-parquet.md)

### Local Parquet: ClickBench

<!-- results of README.md -->

Without its data cache, iceblood is slower than ClickHouse on 16 of 43 queries, mostly aggregations with many groups, and slower than Quixote on 13. With it, on 5 and 6. On the 28 queries for which ClickHouse takes at least 30 ms, the speedup is 1.63x, and 1.08x without the cache.

[Method, spread between rounds, per-query times](../../docs/benchmarks/clickbench.md)

### Iceberg on object storage: TPC-H and TPC-DS SF10

<!-- results of README.md -->

All engines read the same Iceberg tables over HTTPS from a simulated S3 store with 20 ms to the first byte, on 3 cores, with the store on the fourth. iceblood was tuned against this simulator; DuckDB and ClickHouse only got more threads. TPC-DS covers the 93 queries that all three run.

DuckDB is closer, and faster on some queries, when it [scans the Parquet files directly](../../docs/benchmarks/conditions.md).

## Every query

Time of the other engine divided by iceblood's, for each query, on a logarithmic scale. Bars below 1x are queries that iceblood loses.

### ClickBench

<!-- by query: docs/benchmarks/clickbench.md -->

### TPC-H SF100, local

<!-- by query: docs/benchmarks/local-parquet.md -->

### TPC-H SF10, Iceberg

<!-- by query: docs/benchmarks/tpch-sf10.md -->

### TPC-DS SF10, Iceberg

<!-- by query: docs/benchmarks/tpcds-sf10.md -->

## Notebook app

[Download for macOS](https://github.com/nicosuave/iceblood/releases/download/v0.1.2/iceblood-notebook-0.1.2-macos-arm64.zip) [Download for Windows](https://github.com/nicosuave/iceblood/releases/download/v0.1.2/iceblood-notebook-0.1.2-windows-x86_64.zip)

SQL and Markdown cells, charts, pivot tables and inputs in a native window, saved as a plain `.sql` file. The app contains the engine and attaches the catalogs of `~/.iceblood/init.sql`.

With Homebrew: `brew install --cask nicosuave/tap/iceblood-notebook`

The macOS app is notarized by Apple and requires Apple Silicon and macOS 15. The Windows build requires x86-64 with AVX2. [Install and use](../../docs/notebook.md)

<!-- picture of the notebook -->

## One query from SQL to pages

TPC-H Q3 at SF10, on Iceberg tables partitioned by month, in a new process with nothing cached. `customer` has 1.5 million rows, `orders` 15 million and `lineitem` 60 million, 2 GB of Parquet in all. The query reads 176 MB of it.

```sql
SELECT l_orderkey, sum(l_extendedprice * (1 - l_discount)) AS revenue, o_orderdate, o_shippriority
FROM customer, orders, lineitem
WHERE c_mktsegment = 'BUILDING' AND c_custkey = o_custkey AND l_orderkey = o_orderkey
  AND o_orderdate < DATE '1995-03-15' AND l_shipdate > DATE '1995-03-15'
GROUP BY l_orderkey, o_orderdate, o_shippriority
ORDER BY revenue DESC, o_orderdate
LIMIT 10;
```

### Where the 500 ms go

<!-- chart: timeline of Time -->

| Stage | Time | Files | Rows read | Rows left | Fetched | Filtered by |
|---|---:|---:|---:|---:|---:|---|
| Open and plan | 45 ms | | | | | |
| Scan `customer` | 45 ms | 1 of 1 | 1,500,000 | 300,276 | 4.8 MB | `c_mktsegment` |
| Scan `orders` | 118 ms | 39 of 80 | 7,395,374 | 1,461,923 | 49.4 MB | `o_orderdate`, customer keys |
| Scan `lineitem`, join, group | 291 ms | 46 of 84 | 32,709,142 | 302,114 | 121.7 MB | `l_shipdate`, order keys |

### What the plan does

- **Files first**: the month partitions in the manifests rule out 41 of 80 `orders` files and 38 of 84 `lineitem` files before any of them is opened.
- **Smallest input first**: `customer` runs alone. Its 300,276 keys become an exact filter of the `orders` scan, so `customer` drops out of the join.
- **Keys move down**: 1,461,923 order keys filter `lineitem` inside its scan. 32 million rows pass `l_shipdate`, 302,114 pass both.
- **One pipeline**: scan, join, aggregation and top 10 of the last stage run on each worker without materializing the join.
- **Estimates are corrected**: `orders` was expected to return 7.3 million rows. The joins that remain are ordered with the actual number.

### The profile

This is what `EXPLAIN ANALYZE` prints, without its lines on memory and worker waits. Median of 7 runs, iceblood 4360345, 2026-12-25, 4 x86 cores shared with the simulated store, plain HTTP, 20 ms to the first byte, 100 MB/s for each connection, 1.5 GB/s in total. [How to read it](../../docs/performance.md#reading-explain-analyze)

```text
10 rows in 500.32 ms, of which planning 45.35 ms, 175.77 MB in 328 requests
before the first step: open tables 44.27 ms, bind 0.60 ms, optimize 0.44 ms, read statistics 0.93 ms
network: 460 requests, 176.15 MB, first byte 20.63 ms median, 66.31 ms slowest

1. read metadata for statistics: 0 rows in 1.02 ms

2. scan customer: 300,276 rows in 45.00 ms, 4.77 MB in 129 requests
   read 1,500,000 rows of 1 of 1 files, 2 of 2 row groups, 14 pages with 2.06 MB
   step                                                                         expected            rows   all workers       elapsed
   scan customer                                                                 150,000         300,276      22.96 ms
   into a table                                                                                  300,276       0.96 ms
   merge                                                                                                                     0.46 ms

3. scan orders: 1,461,923 rows in 117.97 ms, 49.35 MB in 75 requests
   read 7,395,374 rows of 39 of 80 files, 39 of 39 row groups, 216 pages with 56.22 MB; 8,798 bytes were in memory
   step                                                                         expected            rows   all workers       elapsed
   scan orders                                                                 7,289,141       1,461,923     265.17 ms
   into a table                                                                                1,461,923      34.55 ms
   merge                                                                                                                     3.84 ms

4. scan lineitem: 10 rows in 290.86 ms, 121.65 MB in 124 requests
   read 32,709,142 rows of 46 of 84 files, 46 of 46 row groups, 296 pages with 115.13 MB; 285 bytes were in memory
   step                                                                         expected            rows   all workers       elapsed
   build join indexes                                                                                                       49.18 ms
   scan lineitem                                                              32,334,266         302,114     656.62 ms
   inner join with 1461923 rows on l_orderkey = o_orderkey                       788,020         302,114      12.88 ms
   into groups by l_orderkey, o_orderdate, o_shippriority, aggregates: 1       1,571,260              10      27.48 ms
   merge                                                                                                                     2.58 ms

5. read a table: 10 rows in 0.11 ms
   step                                                                         expected            rows   all workers       elapsed
   read a table of 10 rows                                                                            10       0.03 ms
   compute l_orderkey, sum, o_orderdate, o_shippriority                                               10       0.00 ms
   into the first 10 rows by revenue, o_orderdate                                                     10       0.00 ms
   merge                                                                                                                     0.02 ms
```

## How it works

A cold query over object storage is bound by round trips and bytes before it is bound by CPU. [Architecture](../../docs/architecture.md) has the details.

### Iceberg metadata

Opening a table takes up to four dependent reads: catalog, manifest list, manifests, footers. iceblood loads all tables of a statement at once and lets the event loop that receives a manifest list request its manifests directly, without a return to the planner. Manifests are decoded in parallel, by field ID, for the columns the query uses.

A repeated query starts on the cached snapshot while a conditional `loadTable` is in flight. Its result is released once the catalog confirms the snapshot, and discarded if the table has changed.

| Read | What iceblood does |
|---|---|
| Catalog | Opens connections to the bucket from the first 4 KiB of the response |
| Manifest list | Skips manifests by partition summary |
| Manifests | Prunes files and their delete files by partition, bounds and null counts |
| Footers | Sizes the first read from the manifest, so that one request usually has footer and page index. 64 files ahead |

### Planning during execution

Statistics from manifests decide only what runs first. An input runs early if it is expected to return at most 100,000 rows or a tenth of the largest input. After each stage the remaining joins are ordered again, with actual sizes, by dynamic programming over up to 13 inputs, bushy trees included.

```mermaid
flowchart LR
    Est["Estimate inputs"] --> Pick{"Small input left?"}
    Pick -->|yes| Run["Run it"]
    Run --> Keys["Its keys filter<br/>the other scans"]
    Keys --> Est
    Pick -->|no| Order["Order joins,<br/>run the pipeline"]
```

### Runtime filters

A finished input filters every scan that hasn't started. The form of the filter depends on the keys. All of them apply to manifests and files first, then to row groups, pages and rows.

| Filter | Keys | Exact |
|---|---|---|
| Min and max | Any orderable key, inequality joins too | No |
| Ranges | Clustered keys with large gaps | No |
| Bitmap | Integers in a range that fits 16 MiB | Yes |
| Sorted list | Up to 65,536 keys, or 1,024 strings | Yes |
| Bloom filter | Up to 4,194,304 keys that fit neither | No |

### Late materialization

For each row group the scheduler chooses between one round of requests and two: filter columns first, then only the payload pages that hold a surviving row. Two rounds pay off if the bytes they skip take longer to transfer than a round trip, by the latency and bandwidth measured so far.

Position deletes and v3 deletion vectors clear bits in the same row bitmap, so a page whose rows are all deleted is never requested.

```mermaid
flowchart LR
    F["Footer"] --> I["Page indexes"]
    I --> A["Filter columns"]
    A -->|rows left| B["Payload pages"]
    A -->|one round| D["Decode"]
    B --> D
```

### Object store requests

Each worker that issues requests has its own event loop, connections and TLS sessions, so bytes are decrypted on the core that decodes them. There is no I/O thread and no lock per read.

The number of requests in flight follows the measured throughput: it starts at 32, rises while throughput rises with it, and is probed again every 3 to 60 s.

| Mechanism | Limit |
|---|---|
| Request size | At most 8 MiB, from latency and bandwidth |
| Connections | 256 for each process |
| Small reads | Up to 64 KiB, never queue behind column data |
| Hedged requests | About 5% of requests, when the first byte is late |
| Split ranges | Over idle connections, in pieces of 512 KiB or more |

### Vectorized execution

Workers pull row groups, or page-aligned parts of them, and run the whole pipeline on batches of up to 4,096 values. Partitioning happens only when worker states merge and when an operator spills. Expressions are interpreted over vectors; there is no JIT.

Strings are IDs into a dictionary, so grouping, joining and comparing for equality work on integers. A predicate on a dictionary-encoded column is evaluated once for each entry.

| Join keys | Index |
|---|---|
| Small range | Direct array |
| Sparse range | Bitmap with rank counts |
| Anything else | Open-addressing hash table, keys packed into one word where possible |
| Inequality, `ASOF` | Sorted within each equality key, binary search |

### Memory limit and spilling

Operators count what they hold, and a governor samples the memory of the process every 10 ms. Near `--memory` it shrinks the caches first and then makes operators spill. Spilled partitions stay in memory in encoded form while there is room.

| Operator | Over its budget |
|---|---|
| Aggregation | Partial groups go to 64 hash partitions |
| Hash join | Hybrid: partitions that fit stay in memory, others split up to 4 levels |
| Sort | Runs clustered by the first key, merged by key range |
| Scan | Admits fewer row groups |

### Commits

`UPDATE`, `DELETE` and `MERGE` are merge-on-read: position delete files in v2 tables, deletion vectors in v3. A commit that loses to another writer is validated by the rules of Iceberg's `RowDelta`. Without a conflict only manifests are written again. If the response to a commit is lost, its outcome is read from the table's metadata, and files are removed only if it certainly failed.

```mermaid
sequenceDiagram
    participant W as Workers
    participant S as Object store
    participant C as Catalog
    W->>S: Data files, deletes
    W->>S: Manifests
    W->>C: Commit on base snapshot
    alt Another writer was first
        C-->>W: Conflict
        W->>S: New manifest list
        W->>C: Commit again
    end
    C-->>W: Committed
```

## SQL

DuckDB's dialect and all 571 of its [functions](../../docs/functions-list.md), on Iceberg tables. [Queries](../../docs/queries.md) goes through `SELECT` by example, the [SQL reference](../../docs/sql.md) lists the differences.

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

### ADBC

A native driver for Python, Go, Rust, R and C, with parameters, transactions, cancellation and parallel result streams. [Driver](../../docs/server.md#adbc-driver)

### Python

`pip install iceblood`: results as Arrow, pandas, Polars or tuples, with the engine in a process of its own. [Python](../../docs/python.md)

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
- **First runs**: TPC-H SF10 from local files is slower than Quixote on the first run.

[All limitations](../../README.md#current-limitations)
