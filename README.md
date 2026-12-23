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
  any number of REST catalogs, with vended credentials or remote signing.
- **Writes and upkeep**: `INSERT`, `UPDATE`, `DELETE` and `MERGE`, tables, schemas and views, `ALTER TABLE`,
  compaction, snapshot expiry, orphan file removal, rollback, tags and branches.
- **Plain Parquet files** too, by path, URL or pattern: `from 's3://bucket/2026/*.parquet'`. `COPY .. TO` writes them.
- **Search**: full-text search with BM25 ranking and optional indexes, and nearest-neighbour search
  over vectors, exact or through an index.
- **Larger than memory**: spills to disk, apart from the cases [listed here](docs/performance.md#memory).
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

Attach your [Iceberg REST catalog](docs/storage.md#iceberg-rest-catalogs) once, in a file that iceblood runs before
everything else. The statements are DuckDB's:

```sql
-- ~/.iceblood/init.sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET getenv('CATALOG_SECRET'));
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

Then just query:

```sh
./iceblood "show tables"
./iceblood "select count(*) from orders"           # prod.shop.orders
./iceblood serve                                   # the same tables over HTTP
```

Attach as many catalogs as you like, and join across them as `catalog.namespace.table`.
For AWS Glue and S3 Tables, see [catalogs](docs/storage.md#iceberg-rest-catalogs). Parquet files need no catalog:

```sh
./iceblood "select * from 's3://bucket/logs/*.parquet' limit 10"
```

[Getting started](docs/getting-started.md) goes through both, and tables in plain folders.

## Speed

TPC-H and TPC-DS at scale factor 10 over HTTPS, from a **simulated** S3 store on one small machine (2026-12-23), all
answers checked against DuckDB. How many times faster iceblood is, by geometric mean:

| Compared with | TPC-H cold | TPC-H warm | TPC-DS cold | TPC-DS warm |
|---|---|---|---|---|
| DuckDB 2.0.1 | 1.4x | 1.9x | 2.1x | 2.8x |
| ClickHouse 26.12.4 | 2.6x | 2.0x | 3.3x | 2.7x |

- It is ahead on all 22 [TPC-H queries](docs/benchmarks/tpch-sf10.md) and on all 99 [TPC-DS queries](docs/benchmarks/tpcds-sf10.md)
  but one: ClickHouse is faster on Q51 warm. ClickHouse can't run five of the 99.
- On [harder files](docs/benchmarks/tpch-sf10-layouts.md) the picture is much the same. The exception is TPC-H Q9 where
  a few customers and parts have 40% of the rows: warm, both are faster than iceblood.
- With [several streams at once](docs/benchmarks/tpch-sf10-streams.md) it is ahead of both with four, and level with DuckDB
  with eight. In both cases it reads far more than they do, because its processes don't share a cache yet.
- It is developed against this simulator, and the other engines were not tuned for it.
  [The benchmark harness](apps/bench/README.md) describes what is measured and what it can't show.

## Not supported yet

In SQL: `SUMMARIZE`, `PIVOT`, time travel, and reading CSV or JSON files.

Of lists, maps and structs: subqueries in a lambda, and aggregates that make a map. They can be written (`[1, 2]`,
`{'a': 1}`, `(1, 'a')`, `map {'k': 1}`, `1::UNION(n INT, s TEXT)`), cast (`x::STRUCT(a INT, b TEXT)[]`), made by aggregates and windows (`list`, `max(x, 3)`), read, compared, sorted, grouped, joined
on, unnested (a struct into columns), sliced (`l[2:]`, `l[:-:-1]`), put together (`||`, `list_append`), taken apart (`l[1]`,
`m['k']`, `s.a`, `s.*`, `len`, `list_contains`, `map_keys`, `map_values`) gone through with lambdas (`list_transform`,
`list_filter`, `list_reduce`, `[x + 1 for x in l if x > 2]`), sorted, compared and cut (`list_sort`, `list_distinct`,
`list_intersect`, `list_has_any`, `list_select`, `list_resize`), put side by side and changed (`list_zip`,
`map_concat`, `struct_insert`, `struct_update`) and added up (`list_sum`, `list_aggregate(l, 'max')`).

[Functions](docs/functions.md) that DuckDB has and iceblood lacks: JSON, functions of maps and structs, UUIDs and more.

In ORC data files: LZO and Brotli compression, union columns, and encryption.

## Documentation

[All pages](docs/README.md). The ones to start with:

- [Getting started](docs/getting-started.md)
- [SQL](docs/sql.md) and [functions](docs/functions.md)
- [Storage and catalogs](docs/storage.md)
- [Writing and maintaining tables](docs/tables.md)
- [Search](docs/search.md)
- [Server and ADBC](docs/server.md)
- [Performance](docs/performance.md)
- [How it is built](docs/architecture.md)

## Development

```sh
blood test pkg/sql pkg/pqwrite pkg/ledger pkg/fts pkg/regex pkg/puffin pkg/vector pkg/exec pkg/engine pkg/parquet pkg/avro pkg/time pkg/orc pkg/iceberg pkg/variant pkg/bitmap pkg/scan pkg/objstore pkg/catalog pkg/pages pkg/tls pkg/tls/io pkg/arrow pkg/lz4 pkg/results pkg/server pkg/client pkg/adbc pkg/s3sim pkg/lake pkg/bench
```

[How it is built](docs/architecture.md) follows a query through the packages.
