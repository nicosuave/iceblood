# Getting started

This page takes you from nothing to queries on a local table, on object storage and through an Iceberg REST catalog.
iceblood is early work, so try it on data you can afford to lose.

## Build

You need Linux on x86-64, macOS on Apple Silicon or Windows on x86-64, and [Blood](https://github.com/anomalyco/blood)
0.0.19 (on Linux it needs Clang 16 or newer).

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
sh install.sh --version 0.0.19
export PATH="$HOME/.blood/bin:$PATH"

git clone https://github.com/nicosuave/iceblood && cd iceblood
blood build iceblood.main --release -o iceblood
```

The result is one program. `./iceblood --help` lists its options.

## A first table

No data is needed. With no catalog set, a table is a directory under the current one, so `sales.orders` is
`sales/orders`:

```sh
./iceblood "create table sales.orders (id bigint not null, placed_at timestamp, region varchar default 'eu', total decimal(12,2))
            partitioned by (month(placed_at))"

./iceblood "insert into sales.orders (id, placed_at, total) values
              (1, '2026-01-05 10:00:00', 40.00), (2, '2026-02-03 11:00:00', 12.50), (3, '2026-02-09 09:30:00', 99.00)"

./iceblood "select region, count(*), sum(total) from sales.orders where placed_at >= '2026-02-01' group by region"
```

Results are CSV:

```
region,count,sum
eu,2,111.50
time_us=3052
```

The last line is the time the query took, in microseconds. It goes to standard error, so redirecting the output keeps
only the CSV. What is on disk is an ordinary Iceberg table, which other engines can read.

Longer SQL can live in a file: `./iceblood --file query.sql`. One run takes one statement.

## Parquet files you already have

A path or pattern that ends in `.parquet` is a table:

```sh
./iceblood "copy sales.orders to 'orders.parquet'"
./iceblood "select region, sum(total) from 'orders.parquet' group by region"
```

See [Parquet files](parquet.md).

## Object storage

Set the variables that your store's own tools use, then name a warehouse, a table or files by URL:

```sh
export AWS_ACCESS_KEY_ID=... AWS_SECRET_ACCESS_KEY=... AWS_REGION=us-east-1

./iceblood --warehouse s3://bucket/warehouse "create table sales.orders (id bigint, total decimal(12,2))"
./iceblood --warehouse s3://bucket/warehouse "insert into sales.orders values (1, 10), (2, 20)"
./iceblood --warehouse s3://bucket/warehouse "select count(*), sum(total) from sales.orders"
./iceblood "select * from 's3://bucket/logs/*.parquet'"
```

For R2 and other S3-compatible stores also set `AWS_ENDPOINT_URL`. Google Cloud Storage and Azure work the same way
with `gs://` and `abfss://` URLs. [Storage and catalogs](storage.md) says where credentials are looked for.

## An Iceberg REST catalog

Most existing tables are in a catalog. Give its address and names:

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret

./iceblood tables              # namespaces
./iceblood tables shop         # tables in one
./iceblood "select * from shop.items limit 10"
./iceblood --namespace shop "select count(*) from items"
```

## Where to go next

- [SQL](sql.md): what works, and where it differs from DuckDB
- [Writing and maintaining tables](tables.md)
- [Server](server.md): query over HTTP, or from Python through ADBC
- [Performance](performance.md): why a query is slow (`EXPLAIN ANALYZE`), and what to change
