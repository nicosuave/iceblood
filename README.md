# iceblood

A query engine for Apache Iceberg tables on object storage, written in [Blood](https://blood-lang.org)
and nothing else.

> [!WARNING]
> Early work. Blood itself is pre-alpha, and its TLS, which this uses, has not been audited.

## Build

Needs Blood 0.0.19.

```sh
blood build iceblood.main -o iceblood
blood test pkg/parquet pkg/iceberg pkg/scan pkg/objstore pkg/catalog pkg/tls
```

## Use

```sh
iceblood q6 --stats s3://bucket/warehouse/lineitem          # a table's directory or metadata.json
iceblood q12 lineitem.parquet orders.parquet                # plain Parquet, local or remote
iceblood sum 'l_quantity,l_orderkey:1:1000' s3://bucket/warehouse/lineitem
```

`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN` and `AWS_REGION` work as usual.
`AWS_ENDPOINT_URL` selects R2 or another S3-compatible store, and `AWS_CA_BUNDLE` another set of
certificates.

### Iceberg REST catalogs

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret   # or ICEBERG_CATALOG_TOKEN
iceblood tables
iceblood q6 sales.lineitem
```

`ICEBERG_CATALOG_SCOPE` and `ICEBERG_CATALOG_OAUTH2_SERVER_URI` adjust how the credential is traded
for a token. For AWS, set `ICEBERG_CATALOG_AWS_SERVICE` to `glue` or `s3tables` instead, and
`ICEBERG_CATALOG_AWS_REGION` if it differs from `AWS_REGION`. Storage credentials that the catalog
hands out are used for that table's objects only. A scan that outlives them fails; the next query gets
new ones.

## Layout

| Package | What it does |
|---|---|
| `pkg/parquet` | Decodes Parquet: footers, page indexes, Bloom filters, every value encoding |
| `pkg/iceberg` | Table metadata, manifests, partition transforms, deletion vectors. No I/O |
| `pkg/catalog` | Iceberg REST catalogs |
| `pkg/objstore` | HTTP and S3: one non-blocking network loop per worker, request merging, retries, signing |
| `pkg/scan` | Plans and runs a scan: pruning, deletes, prefetching, late reads, batches of 4096 rows |
| `pkg/tls`, `pkg/bitmap` | TLS and Roaring bitmaps from Blood 0.0.19, with faster bulk reads in TLS |
| `pkg/tpch` | TPC-H queries written straight on the scan |
| `apps/iceblood` | The command line |

## Not supported yet

Nested columns, decimals over 18 digits, ORC and Avro data files, Iceberg v1 tables without manifest
lists, storage other than S3, and catalogs that only sign requests remotely.
