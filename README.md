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
- **Writes and upkeep**: `INSERT`, `UPDATE`, `DELETE` and `MERGE`, tables, schemas and views, `ALTER TABLE`,
  compaction, snapshot expiry, orphan file removal, rollback, tags and branches.
- **Plain Parquet files** too, by path, URL or pattern: `from 's3://bucket/2026/*.parquet'`. `COPY .. TO` writes them.
- **Search**: full-text search with BM25 ranking and optional indexes, and exact nearest-neighbour search over vectors.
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

Set the usual variables of AWS, Google Cloud or Azure for [your store](docs/storage.md#stores). Then query tables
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

In SQL: `SUMMARIZE`, `TRY_CAST`, `PIVOT`, time travel, and reading CSV or JSON files.

Of lists, maps and structs: subqueries in a lambda, and aggregates that make a map. They can be written (`[1, 2]`,
`{'a': 1}`, `(1, 'a')`, `map {'k': 1}`, `1::UNION(n INT, s TEXT)`), cast (`x::STRUCT(a INT, b TEXT)[]`), made by aggregates and windows (`list`, `max(x, 3)`), read, compared, sorted, grouped, joined
on, unnested (a struct into columns), sliced (`l[2:]`, `l[:-:-1]`), put together (`||`, `list_append`), taken apart (`l[1]`,
`m['k']`, `s.a`, `s.*`, `len`, `list_contains`, `map_keys`, `map_values`) gone through with lambdas (`list_transform`,
`list_filter`, `list_reduce`, `[x + 1 for x in l if x > 2]`), sorted, compared and cut (`list_sort`, `list_distinct`,
`list_intersect`, `list_has_any`, `list_select`, `list_resize`), put side by side and changed (`list_zip`,
`map_concat`, `struct_insert`, `struct_update`) and added up (`list_sum`, `list_aggregate(l, 'max')`).

[Functions](docs/functions.md) that DuckDB has and iceblood lacks include medians and quantiles, regular expressions,
JSON and `range`.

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
blood test pkg/sql pkg/pqwrite pkg/ledger pkg/fts pkg/puffin pkg/vector pkg/exec pkg/engine pkg/parquet pkg/avro pkg/time pkg/orc pkg/iceberg pkg/variant pkg/bitmap pkg/scan pkg/objstore pkg/catalog pkg/pages pkg/tls pkg/tls/io pkg/arrow pkg/lz4 pkg/results pkg/server pkg/client pkg/adbc pkg/s3sim pkg/lake pkg/bench
```

[How it is built](docs/architecture.md) follows a query through the packages.
