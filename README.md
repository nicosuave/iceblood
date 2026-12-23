# iceblood

A query engine for Apache Iceberg tables on object storage, written in [Blood](https://blood-lang.org)
and nothing else.

> [!WARNING]
> Early work. Blood itself is pre-alpha, and its TLS, which this uses, has not been audited.

## Build

Needs Blood 0.0.19.

```sh
blood build iceblood.main -o iceblood
blood test pkg/sql pkg/exec pkg/engine pkg/parquet pkg/iceberg pkg/scan pkg/objstore pkg/catalog pkg/tls pkg/arrow pkg/lz4 pkg/results pkg/server pkg/client pkg/adbc pkg/s3sim pkg/lake pkg/bench
```

## Use

`iceblood` runs SQL and prints CSV. A table is a directory under the warehouse:

```sh
iceblood --warehouse s3://bucket/warehouse "select l_shipmode, count(*) from lineitem group by 1"
iceblood --warehouse s3://bucket/warehouse --stats --file query.sql
iceblood --warehouse s3://bucket/warehouse --explain --file query.sql
```

The directory's `metadata/version-hint.text` tells the table's version. Without one, the newest metadata
file in it counts, which on S3 takes a listing. If a catalog keeps the table, go through the catalog.

What a query reads of data files stays in memory, up to a quarter of the machine's (`--cache-memory MB`), so
`--repeat` runs and later queries on a server don't download it again. `--cold` turns that off between runs.

`--memory 2000` keeps a query near 2,000 MB by moving what it gathers to temporary files, in `/tmp` or
the directory that `--temp` names. By default the limit is 80% of the machine's memory less the cache. The
scan's buffers, the cache and the answer come on top, so allow about 100 MB more for wide text columns.
Joins without an equality and windows without `PARTITION BY` still need their input in memory.

The dialect follows DuckDB: joins of every kind, correlated subqueries, CTEs, windows, grouping sets and
set operations. All TPC-H and TPC-DS queries run.

`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` and `AWS_REGION` work as usual.
`AWS_ENDPOINT_URL` selects R2 or another S3-compatible store, and `AWS_CA_BUNDLE` another set of
certificates.

### Server

`iceblood serve` answers SQL over HTTP with Apache Arrow streams, which any Arrow library reads:

```sh
iceblood serve --listen 127.0.0.1:8123 --warehouse s3://bucket/warehouse
curl -s --data 'select count(*) from lineitem' http://127.0.0.1:8123/v1/query > result.arrows
```

A client can read a large result as several streams at once, compressed with LZ4 or Zstandard.
Values
for `?` or `$1` in a query travel beside it as Arrow, never as part of its text.
[docs/protocol.md](docs/protocol.md) describes it all. To listen where other machines can connect, set
`ICEBLOOD_TOKEN`, which clients then send as a bearer token, and give `--cert` and `--key` for HTTPS.
A result is held in memory until it is read.

Queries run in engine processes, which the server starts from its own program as it needs them, at most
two for each query that may run at once (`--queries`) and two more. A query that crashes takes its engine
with it, and the unread results of any others that shared it, but not the server, which starts a new one.

`--memory` and `--temp` work as for `iceblood`, for each query that runs, and the default is shared
by the queries that may run at once. Only the user who runs the server
can read the files. They go away with the query, and if an engine crashes or the server is killed, with
that.

Each engine keeps its own share of `--cache-memory`.

### Iceberg REST catalogs

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret   # or ICEBERG_CATALOG_TOKEN
iceblood "select count(*) from sales.lineitem"
iceblood tables
```

`ICEBERG_CATALOG_SCOPE` and `ICEBERG_CATALOG_OAUTH2_SERVER_URI` adjust how the credential is traded
for a token. For AWS, set `ICEBERG_CATALOG_AWS_SERVICE` to `glue` or `s3tables` instead, and
`ICEBERG_CATALOG_AWS_REGION` if it differs from `AWS_REGION`. Storage credentials that the catalog
hands out are used for that table's objects only. A scan that outlives them fails; the next query gets
new ones.

A catalog that hands out none but offers remote signing signs each storage request instead, which costs a
round trip to it. Both ways were run against Lakekeeper, with and without OAuth, and 32 queries gave the same
answers as DuckDB.

### From Python and other clients

Any [ADBC](https://arrow.apache.org/adbc/) client can query an iceblood server and get Arrow data, through
the driver in [pkg/adbc](pkg/adbc/README.md):

```sh
blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so
```

## Layout

| Package | What it does |
|---|---|
| `pkg/sql` | Lexer, parser and syntax tree |
| `pkg/engine` | Binder, optimizer, and the driver that plans joins as it runs them |
| `pkg/exec` | Expressions, joins, aggregation, sort, windows and set operations |
| `pkg/server` | The HTTP server: connections, queries under way, cancelling |
| `pkg/results` | A result's rows as Arrow record batches |
| `pkg/arrow`, `pkg/lz4` | Arrow and LZ4 from Blood 0.0.19, with a writer of batches straight from columns |
| `pkg/parquet` | Decodes Parquet: footers, page indexes, Bloom filters, every value encoding |
| `pkg/iceberg` | Table metadata, manifests, partition transforms, deletion vectors. No I/O |
| `pkg/catalog` | Iceberg REST catalogs |
| `pkg/objstore` | HTTP and S3: one non-blocking network loop per worker, request merging, retries, signing |
| `pkg/scan` | Plans and runs a scan: pruning, deletes, prefetching, late reads, batches of 4096 rows |
| `pkg/tls`, `pkg/bitmap` | TLS and Roaring bitmaps from Blood 0.0.19, with faster bulk reads in TLS |
| `pkg/client` | Client of an iceblood server: parallel result streams over HTTP |
| `pkg/adbc` | The ADBC driver, a shared library with a C interface |
| `apps/iceblood` | `iceblood`, the command line, and `iceblood serve` |

## Following the research

[docs/research.md](docs/research.md) lists every technique we took from ClickHouse, StarRocks and DuckDB, the safeguards each
needs, and whether it is built, differs on purpose, or is missing. Read its row before building one, and update it in the
same pull request.

## Geometries

Columns of the types geometry and geography hold well-known binary. They print as text (`POINT (1 2)`), become text and
bytes and come from them by a cast, and can be compared, sorted, grouped and joined on as bytes, as in DuckDB. There are
`st_astext`, `st_aswkb`, `st_asgeojson`, `st_geomfromtext`, `st_geomfromwkb`, `st_geomfromgeojson`, `st_point`, `st_x` to
`st_m`, `st_xmin` to `st_mmax`, `st_geometrytype`, `st_crs`, `st_setcrs`, `vertex_extract` and `&&`
(`st_intersects_extent`). In Arrow they are GeoArrow's `geoarrow.wkb` with the column's reference system.

Geometric computation, such as distances and areas, isn't there.

## Not supported yet

In SQL: anything but queries, and `ORDER BY` or `LIMIT` inside a recursive CTE.

Of lists, maps and structs: a slice with a step, `UNNEST` of a struct, `UNNEST` of a list from more than one query further
out, aggregates that make a list, and lambdas. They can be written (`[1, 2]`, `{'a': 1}`, `map {'k': 1}`), read, compared,
sorted, grouped, joined on, unnested, sliced (`l[2:]`), put together (`||`, `list_append`) and taken apart (`l[1]`, `m['k']`,
`s.a`, `len`, `list_contains`, `map_keys`, `map_values`).

In tables: columns of the type variant. A query that names one, or `*` over a table with one, fails and says so. Also ORC and Avro data files, Iceberg v1 tables without manifest lists, and storage other than S3.

## Benchmarks

[apps/bench](apps/bench/README.md) runs TPC-H and TPC-DS from SQL on iceblood, DuckDB and ClickHouse over the same Iceberg
tables, and checks every answer. `apps/s3sim` is the simulated S3 store that it reads from.
