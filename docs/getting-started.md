# Getting started

This guide walks through installing iceblood, connecting to an Iceberg REST catalog, querying standalone Parquet files, and running against local or object-store table directories without a catalog.

> [!NOTE]
> iceblood is early-stage software. Test it on data you can afford to lose.

## Install

```sh
brew install nicosuave/tap/iceblood
pip install iceblood
npm install iceblood
```

Homebrew covers macOS 15+ on Apple Silicon and Linux. The [Python](python.md#installation) and [Node.js](node.md#installation) packages contain the engine; `pip` also installs the `iceblood` command, and `npx iceblood` runs it. Without a package manager, or with the system's:

| System | Command |
|---|---|
| macOS 15+ (Apple Silicon) | `curl -fsSL https://github.com/nicosuave/iceblood/releases/download/v0.5.0/iceblood-0.5.0-macos-arm64.tar.gz \| tar -xz iceblood` |
| Debian 12+, Ubuntu 22.04+ | `sudo apt install ./iceblood_*.deb` |
| Fedora, RHEL 9+ | `sudo dnf install ./iceblood-*.rpm` |
| Windows (x86-64) | unpack `iceblood-*-windows-x86_64.zip` |

The files are on the [releases page](https://github.com/nicosuave/iceblood/releases/latest), each with its SHA-256 sum in a `.sha256` file. The Linux builds are for x86-64 and ARM64 and need glibc 2.34 or later; x86-64 builds need a CPU with AVX2. On any such system, an archive works without a package manager:

```sh
curl -fsSL https://github.com/nicosuave/iceblood/releases/download/v0.5.0/iceblood-0.5.0-linux-x86_64.tar.gz | tar -xz iceblood
./iceblood "SELECT version()"
```

From 0.5.0 on, the archives and the `.deb` and `.rpm` packages also contain the [ADBC driver](server.md#adbc-driver).

The macOS binary is not notarized by Apple. macOS refuses to open a copy that a browser downloaded; Homebrew and `curl` downloads run.

The examples below run `./iceblood` from the current directory. With an installed package, drop the `./`.

## Build from source

Supported platforms: Linux (x86-64 and ARM64, Clang 16+ required), macOS (Apple Silicon), and Windows (x86-64). Requires [Blood](https://blood-lang.org) 0.0.25.

```sh
curl -fsSLO https://github.com/anomalyco/blood/raw/v0.0.25/tools/install/install.sh
sh install.sh --version 0.0.25
export PATH="$HOME/.blood/bin:$PATH"

git clone https://github.com/nicosuave/iceblood && cd iceblood
blood pkg fetch
pkg/version/stamp.sh blood build iceblood.main --release -o iceblood
```

`blood pkg fetch` downloads the packages in `package.lock`, which neither a clone nor a release's source archive contains. It needs the network once per Blood version; later builds work offline. When a new Blood version comes with the same packages, `blood pkg fetch --offline` accepts the cached ones without network or git.

This produces a single `iceblood` binary. Run `./iceblood --help` (and `./iceblood serve --help`) to list all options, or see [Command line](cli.md).

## Connect to an Iceberg REST catalog

Create `~/.iceblood/init.sql` to attach your catalog(s) automatically on every invocation:

```sql
CREATE SECRET (
    TYPE iceberg,
    CLIENT_ID 'your-client-id',
    CLIENT_SECRET 'your-client-secret'
);

ATTACH 'sales' AS prod (
    TYPE iceberg,
    URI 'https://catalog.example.com/api/catalog'
);

USE prod.shop;
```

- The string after `ATTACH` (`'sales'`) is the warehouse identifier expected by the catalog (pass `''` if the catalog has a single default warehouse).
- For bearer tokens, pass `TOKEN 'your-token'` or `TOKEN getenv('MY_TOKEN')` instead of client credentials.
- For AWS Glue and S3 Tables, or configuring a catalog via environment variables (`ICEBERG_CATALOG_URI`, etc.), see [Storage and catalogs](storage.md).
- Most REST catalogs vend temporary storage credentials or provide remote signing. If your catalog does neither, configure your cloud store credentials (for example, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_REGION`, or a [storage secret](storage.md#storage-secrets); see [Object stores](storage.md#object-stores)).
- Add `READ_ONLY` to `ATTACH` to refuse every statement that would change the catalog.

## Query tables

Tables can be referenced as `table` (in the current catalog and namespace), `namespace.table`, or `catalog.namespace.table`:

```sh
./iceblood                                               # interactive shell
./iceblood tables                                        # list namespaces in the current catalog
./iceblood tables shop                                   # list tables in the shop namespace
./iceblood "SELECT * FROM orders LIMIT 10"               # uses current namespace from USE
./iceblood --namespace shop "SELECT count(*) FROM orders"
./iceblood "SELECT * FROM prod.shop.orders LIMIT 10"
```

## Create and query a table

With write permissions on the catalog, run one or more semicolon-separated statements:

```sh
./iceblood "
  CREATE SCHEMA demo;
  CREATE TABLE demo.orders (
    id BIGINT NOT NULL,
    placed_at TIMESTAMP,
    region VARCHAR,
    total DECIMAL(12, 2)
  ) PARTITIONED BY (month(placed_at));

  INSERT INTO demo.orders VALUES
    (1, '2026-01-05 10:00:00', 'eu', 40.00),
    (2, '2026-02-03 11:00:00', 'us', 12.50),
    (3, '2026-02-09 09:30:00', 'eu', 99.00);
"

./iceblood "SELECT region, count(*), sum(total) FROM demo.orders WHERE placed_at >= '2026-02-01' GROUP BY region ORDER BY region"
```

Output:

```text
region,count_star(),sum(total)
eu,1,99.00
us,1,12.50
time_us=57589
```

Query results are written to `stdout` as CSV. The `time_us=...` timing line is written to `stderr`, so redirecting `stdout` produces clean CSV. Pass `--mode json` or another [output format](shell.md#output-formats) instead of CSV. For longer scripts, pass `--file query.sql`.

## Query standalone Parquet files

Paths, URLs, and glob patterns ending in `.parquet` require no catalog:

```sh
./iceblood "SELECT * FROM 's3://bucket/logs/*.parquet' LIMIT 10"
./iceblood "COPY demo.orders TO 'orders.parquet'"
./iceblood "SELECT region, sum(total) FROM 'orders.parquet' GROUP BY region"
```

Configure object-store credentials as needed for remote buckets. See [Parquet files](parquet.md) for `read_parquet`, Hive partitioning, and `COPY` options.

## Directory-backed tables (no catalog)

To test Iceberg tables without setting up a REST catalog server, pass `--folder` pointing to a local directory or object-store prefix:

```sh
./iceblood --folder ./warehouse "
  CREATE TABLE demo.orders (id BIGINT, total DECIMAL(12, 2));
  INSERT INTO demo.orders VALUES (1, 40.00), (2, 12.50);
  SELECT sum(total) FROM demo.orders;
"
```

In `--folder` mode, `demo.orders` maps to `<folder>/demo/orders` (for example, `s3://bucket/tables/demo/orders` with `--folder s3://bucket/tables`).

- Without an attached catalog or `--folder`, bare table names return an error (only standalone Parquet paths and catalog-less queries like `SELECT 1` work).
- `--folder` overrides catalog lookup for unqualified names. You cannot modify catalog-managed tables directly via `--folder`.

## Next steps

- [Command line](cli.md) — options, output, and exit codes
- [Interactive shell](shell.md) — line editing, dot commands, and output formats
- [Notebook](notebook.md) — SQL and Markdown cells in a native window
- [Queries](queries.md) — joins, windows, CTEs, and `PIVOT` by example
- [SQL reference](sql.md) — dialect details, types, and differences from DuckDB
- [Storage and catalogs](storage.md) — multi-catalog `init.sql`, Glue/S3 Tables, and S3/GCS/Azure auth
- [Tables](tables.md) — loading, `UPDATE`, `DELETE`, `MERGE`, time travel, and branches
- [Table maintenance](maintenance.md) — compaction and snapshot expiration
- [Python](python.md) — `import iceblood`, with Arrow, pandas, and Polars results
- [Node.js](node.md) — `import { query } from 'iceblood'`, with objects, streams, and Arrow
- [Server and ADBC](server.md) — HTTP Arrow server and Python/Go/Rust clients
- [PostgreSQL clients](postgresql.md) — psql and PostgreSQL drivers against `iceblood serve`
- [Authentication and access control](authentication.md) — users, API keys, OIDC, and rights on tables
- [Performance and tuning](performance.md) — `EXPLAIN ANALYZE`, pruning, caching, and memory limits
