# iceblood

A SQL query engine built for Apache Iceberg tables on object storage, written from scratch in [Blood](https://github.com/anomalyco/blood).

The SQL parser, planner, joins and aggregation, Parquet reader, Iceberg support, storage clients and TLS are all
Blood. No C, C++ or Rust libraries.

> [!WARNING]
> Early work. Blood is pre-alpha, its TLS has not been audited, and iceblood has only been run against
> simulated S3 and emulators of Google Cloud Storage and Azure, not the real services.

## What it does

- **Full SQL queries**, following DuckDB's dialect: joins, correlated subqueries, CTEs, windows, grouping
  sets and set operations. All TPC-H and TPC-DS queries run.
- **Reads as little as it can** from object storage: skips files, row groups and pages with Iceberg
  metadata, page indexes and Bloom filters, reads filtered columns first, and caches what it has read.
- **S3, R2, Google Cloud Storage and Azure**, and tables that a web server serves.
- **Iceberg native**: position and equality deletes, deletion vectors, schema and partition evolution, and
  REST catalogs with vended credentials or remote signing.
- **Writes and upkeep**: `CREATE TABLE`, `INSERT`, `UPDATE`, `DELETE` and `MERGE`, snapshot expiry, orphan
  file removal, rollback, tags and branches.
- **Plain Parquet files** too, by path, URL or pattern: `from 's3://bucket/2026/*.parquet'`. `COPY .. TO` writes them.
- **Search**: full-text search with optional indexes, and exact nearest-neighbour search over vectors.
- **Larger than memory**: spills to disk, apart from the cases [listed here](docs/usage.md#memory).
- **A CLI and a server**: one binary, `iceblood`. The server streams Apache Arrow over HTTP, and there is an
  ADBC driver for Python and other languages.

## Quick start

Linux on x86-64, macOS on Apple Silicon and Windows on x86-64 are built and tested on every change, and
[each run](https://github.com/nicosuave/iceblood/actions/workflows/ci.yml?query=branch%3Amain) keeps its builds for a week.

Install [Blood](https://github.com/anomalyco/blood) 0.0.19 (on Linux it needs Clang 16 or newer), then build:

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
sh install.sh --version 0.0.19
export PATH="$HOME/.blood/bin:$PATH"

git clone https://github.com/nicosuave/iceblood && cd iceblood
blood build iceblood.main --release -o iceblood
```

Set the usual variables of AWS, Google Cloud or Azure for [your store](docs/usage.md#storage). Then query tables
through an Iceberg REST catalog, with your own catalog's address and names:

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret
./iceblood tables
./iceblood "select count(*) from sales.lineitem"
```

Or point it straight at a directory of tables, local or in a store:

```sh
./iceblood --warehouse s3://bucket/warehouse "select l_shipmode, count(*) from lineitem group by 1"
```

Or run it as a server:

```sh
./iceblood serve --warehouse s3://bucket/warehouse

# in another terminal
curl -s --data 'select count(*) from lineitem' http://127.0.0.1:8123/v1/query > result.arrows
```

## Speed

TPC-H at scale factor 10 over HTTPS, from a **simulated** S3 store on one small machine (2026-12-23), all
answers checked against DuckDB:

| Compared with | Cold | Warm |
|---|---|---|
| DuckDB 2.0.1 | 1.4x faster | 1.9x faster |
| ClickHouse 26.12.4 | 2.6x faster | 2.0x faster |

iceblood is faster on all 22 queries, by as little as 9% on Q15 cold. [All numbers](docs/benchmarks/tpch-sf10.md).
It is developed against
this simulator, and the other engines were not tuned for it. [The benchmark harness](apps/bench/README.md)
describes what is measured and what it can't show.

## Not supported yet

In SQL: `CREATE TABLE AS`, `CREATE OR REPLACE`, `DROP`, most of `ALTER TABLE`, schemas, views, `SHOW`, `DESCRIBE`,
the `EXPLAIN` statement (use `--explain`), `RETURNING`, `TRY_CAST`, `PIVOT`, time travel, and reading CSV or JSON files.

Of lists, maps and structs: subqueries in a lambda, and aggregates that make a map. They can be written (`[1, 2]`,
`{'a': 1}`, `map {'k': 1}`), made by aggregates and windows (`list`, `max(x, 3)`), read, compared, sorted, grouped, joined
on, unnested (a struct into columns), sliced (`l[2:]`, `l[:-:-1]`), put together (`||`, `list_append`), taken apart (`l[1]`,
`m['k']`, `s.a`, `s.*`, `len`, `list_contains`, `map_keys`, `map_values`) gone through with lambdas (`list_transform`,
`list_filter`, `list_reduce`, `[x + 1 for x in l if x > 2]`), sorted, compared and cut (`list_sort`, `list_distinct`,
`list_intersect`, `list_has_any`, `list_select`, `list_resize`) and added up (`list_sum`, `list_aggregate(l, 'max')`).

[Functions](docs/functions.md) that DuckDB has and iceblood lacks include medians and quantiles, regular expressions,
JSON, `range` and most math.

In tables: writing columns of the types variant, geometry and geography. They are read.

In ORC data files: LZO and Brotli compression, union columns, and encryption.

## Documentation

- [Usage](docs/usage.md): tables and files, writes and upkeep, search, variants and geometries, storage and
  credentials, memory, catalogs and the server
- [ADBC driver](pkg/adbc/README.md): Python and other clients
- [Functions](docs/functions.md): which of DuckDB's are built, and how to add one
- [HTTP protocol](docs/protocol.md)
- [Research](docs/research.md): techniques taken from ClickHouse, StarRocks and DuckDB, and which are built.
  Read a technique's row before building it, and update it in the same pull request.
- [Benchmarks](apps/bench/README.md)
- [Check scripts](tests/README.md): random statements and whole suites compared with DuckDB and PyIceberg

## Development

```sh
blood test pkg/sql pkg/pqwrite pkg/ledger pkg/fts pkg/puffin pkg/vector pkg/exec pkg/engine pkg/parquet pkg/avro pkg/time pkg/orc pkg/iceberg pkg/variant pkg/bitmap pkg/scan pkg/objstore pkg/catalog pkg/pages pkg/tls pkg/tls/io pkg/arrow pkg/lz4 pkg/results pkg/server pkg/client pkg/adbc pkg/s3sim pkg/lake pkg/bench
```

| Package | What it does |
|---|---|
| `pkg/sql` | Lexer, parser and syntax tree |
| `pkg/engine` | Binder, optimizer, and the driver that plans joins as it runs them |
| `pkg/puffin` | Iceberg's container for statistics and indexes |
| `pkg/fts` | Full-text search: words and matching |
| `pkg/vector` | Vector search: distances |
| `pkg/exec` | Expressions, joins, aggregation, sort, windows and set operations |
| `pkg/server` | The HTTP server: connections, queries under way, cancelling |
| `pkg/results` | A result's rows as Arrow record batches |
| `pkg/arrow`, `pkg/lz4` | Arrow and LZ4 from Blood 0.0.19, with a writer of batches straight from columns |
| `pkg/parquet` | Decodes Parquet: footers, page indexes, Bloom filters, every value encoding |
| `pkg/avro` | Takes the rows of Avro data files apart into Parquet pages in memory, which the scan then reads |
| `pkg/orc` | Lays the stripes of ORC data files out as Parquet, with their statistics, and turns the parts that a query needs into Parquet pages in memory |
| `pkg/time` | Time zone rules, from Blood's repository. ORC needs them for the zone a file was written in |
| `pkg/iceberg` | Table metadata, manifests, partition transforms, deletion vectors. No I/O |
| `pkg/pqwrite` | Encodes Parquet: levels, dictionaries, page indexes, bounds. No I/O |
| `pkg/variant` | Reads and writes variants, as Parquet and Iceberg have them. No I/O |
| `pkg/ledger` | Changes tables: new metadata, snapshots and commits, in directories and through catalogs |
| `pkg/catalog` | Iceberg REST catalogs |
| `pkg/objstore` | HTTP, S3, Google Cloud Storage and Azure: one non-blocking network loop per worker, request merging, retries, signing |
| `pkg/scan` | Plans and runs a scan: pruning, deletes, prefetching, late reads, batches of 4096 rows |
| `pkg/pages` | Parquet pages that queries read again, kept decompressed |
| `pkg/tls`, `pkg/bitmap` | TLS and Roaring bitmaps from Blood 0.0.19, with faster bulk reads and RS256 signatures in TLS |
| `pkg/client` | Client of an iceblood server: parallel result streams over HTTP |
| `pkg/adbc` | The ADBC driver, a shared library with a C interface |
| `apps/iceblood` | `iceblood`, the command line, and `iceblood serve` |
| `apps/bench`, `pkg/bench`, `pkg/lake` | Benchmarks, and the Iceberg tables they are run on |
| `apps/s3sim`, `pkg/s3sim` | The simulated S3 store |
