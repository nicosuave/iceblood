# Getting started

This page takes you from nothing to queries through an Iceberg REST catalog, which is how Iceberg tables are usually
kept, and then on Parquet files. iceblood is early work, so try it on data you can afford to lose.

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

## Connect to a catalog

Give iceblood your Iceberg REST catalog's address, the warehouse in it and a way to sign in:

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret    # or ICEBERG_CATALOG_TOKEN
```

`ICEBERG_CATALOG_WAREHOUSE` is the name that the catalog knows a warehouse by. A catalog with only one may not need
it. For AWS Glue and S3 Tables the settings differ a little, see [catalogs](storage.md#iceberg-rest-catalogs).

The catalog usually hands out keys for each table's files, or signs the requests for them. If yours does neither, set
your store's own variables too, such as `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_REGION`
([storage](storage.md#stores)).

## Query

A table is `namespace.name`:

```sh
./iceblood tables                                  # namespaces
./iceblood tables shop                             # tables in one
./iceblood "select * from shop.orders limit 10"
./iceblood --namespace shop "select count(*) from orders"
```

## Make a table

With the right to write to the catalog:

```sh
./iceblood "create schema demo"
./iceblood "create table demo.orders (id bigint not null, placed_at timestamp, region varchar, total decimal(12,2))
            partitioned by (month(placed_at))"
./iceblood "insert into demo.orders values
              (1, '2026-01-05 10:00:00', 'eu', 40.00), (2, '2026-02-03 11:00:00', 'us', 12.50),
              (3, '2026-02-09 09:30:00', 'eu', 99.00)"
./iceblood "select region, count(*), sum(total) from demo.orders where placed_at >= '2026-02-01' group by region order by region"
```

```
region,count,sum
eu,1,99.00
us,1,12.50
time_us=57589
```

The last line is the time the query took, in microseconds. It goes to standard error, so redirecting the output keeps
only the CSV. Longer SQL can live in a file: `./iceblood --file query.sql`. One run takes one statement.

## Parquet files

Files that no table knows need no catalog. A path, URL or pattern that ends in `.parquet` is a table:

```sh
./iceblood "select * from 's3://bucket/logs/*.parquet' limit 10"
./iceblood "copy demo.orders to 'orders.parquet'"
./iceblood "select region, sum(total) from 'orders.parquet' group by region"
```

Set your store's variables for these. See [Parquet files](parquet.md).

## Without a catalog

iceblood can also keep Iceberg tables in plain folders, with no catalog server. That is handy for trying it out, since
there is nothing to set up. Leave `ICEBERG_CATALOG_URI` unset, and a table's name is its folder: `demo.orders` is
`demo/orders` under the current one. The statements above work as they are.

`--warehouse` names another folder to look in, on disk or in a store:

```sh
./iceblood --warehouse s3://bucket/tables "select count(*) from demo.orders"   # reads s3://bucket/tables/demo/orders
```

It has nothing to do with `ICEBERG_CATALOG_WAREHOUSE`, and if you give it, the catalog isn't asked. Tables that a
catalog manages can't be changed this way.

## Where to go next

- [SQL](sql.md): what works, and where it differs from DuckDB
- [Writing and maintaining tables](tables.md)
- [Server](server.md): query over HTTP, or from Python through ADBC
- [Performance](performance.md): why a query is slow (`EXPLAIN ANALYZE`), and what to change
