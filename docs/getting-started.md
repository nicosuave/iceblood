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

Before everything else iceblood runs `~/.iceblood/init.sql`, if it is there. Attach your Iceberg REST catalog in it, and
that is all there is to set up:

```sql
-- ~/.iceblood/init.sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET getenv('CATALOG_SECRET'));
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

`'sales'` is the warehouse, the name that the catalog knows a set of tables by. A catalog with only one may take `''`.
`prod` is what you call the catalog, and `USE` says where names without a namespace are looked up. A secret can also be
a `TOKEN`. For AWS Glue, S3 Tables and others see [catalogs](storage.md#iceberg-rest-catalogs).

No catalog is contacted until a query needs it.

The catalog usually hands out keys for each table's files, or signs the requests for them. If yours does neither, your
own credentials for the store are used: those that its command line tools find too, or a
[secret](storage.md#keys-in-a-secret) such as `CREATE SECRET (TYPE s3, KEY_ID getenv('KEY'), SECRET getenv('SECRET'))`.
Add `READ_ONLY` to `ATTACH` for a catalog that you only want to read.

## Query

```sh
./iceblood "show schemas"
./iceblood "show tables"
./iceblood "select * from orders limit 10"                  # prod.shop.orders
./iceblood "select count(*) from returns.items"             # another namespace: prod.returns.items
./iceblood "from dev.shop.orders"                           # another catalog, if you attached one as dev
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
only the CSV. Longer SQL can live in a file: `./iceblood --file query.sql`.
Statements have semicolons between them.

## Parquet files

Files that no table knows need no catalog. A path, URL or pattern that ends in `.parquet` is a table:

```sh
./iceblood "select * from 's3://bucket/logs/*.parquet' limit 10"
./iceblood "copy demo.orders to 'orders.parquet'"
./iceblood "select region, sum(total) from 'orders.parquet' group by region"
```

Set your store's variables for these. See [Parquet files](parquet.md).

## Without a catalog

iceblood can also keep Iceberg tables in plain folders, with no catalog server, which is handy for trying it out. Say
which folder, on disk or in a store, and a table's name is its folder in it:

```sh
./iceblood --folder . "create table demo.orders (id bigint)"                # makes ./demo/orders
./iceblood --folder s3://bucket/tables "select count(*) from demo.orders"   # reads s3://bucket/tables/demo/orders
```

Attached catalogs stay in reach as `catalog.namespace.table`, so this also copies tables into one. Tables that a catalog
manages can't be changed by their folder.

## Where to go next

- [SQL](sql.md): what works, and where it differs from DuckDB
- [Writing and maintaining tables](tables.md)
- [Server](server.md): query over HTTP, or from Python through ADBC
- [Performance](performance.md): why a query is slow (`EXPLAIN ANALYZE`), and what to change
