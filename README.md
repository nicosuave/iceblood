# <img src="assets/icon-128.png" alt="" width="44" align="top"> iceblood

A fast, Iceberg-native analytical SQL engine, written in pure [Blood](https://blood-lang.org).

iceblood queries Apache Iceberg tables where they are, in S3, R2, GCS or Azure, with DuckDB's SQL dialect. As of December 31, 2026, it is the fastest Iceberg engine in [ClickBench](https://benchmark.clickhouse.com/#storage=+iceberg&category=-joke), first on all nine machines by its combined score, and has the lowest total time on local Parquet and the lowest mean time over Iceberg tables in R2, cold and warm, in [our benchmarks](docs/benchmarks/README.md).

The whole stack is Blood: SQL parser, optimizer, vectorized execution, Parquet, ORC and Avro readers, Iceberg, object storage clients and TLS, in one binary with zero C, C++ or Rust dependencies.

## Quick start

```sh
brew install nicosuave/tap/iceblood
pip install iceblood
npm install iceblood
```

Homebrew covers macOS on Apple Silicon and Linux; `pip` and `npm` install the [Python](docs/python.md) and [Node.js](docs/node.md) packages with the engine inside. Archives, `.deb` and `.rpm` packages, and Windows builds are on the [releases page](https://github.com/nicosuave/iceblood/releases/latest); [Install](docs/getting-started.md#install) has the system requirements.

Query files directly:

```sh
iceblood "SELECT * FROM 's3://bucket/logs/*.parquet' LIMIT 10"
```

Or attach an Iceberg REST catalog in `~/.iceblood/init.sql`, which every start runs:

```sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET 'secret');
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

```sh
iceblood                                     # interactive SQL shell
iceblood "SELECT count(*) FROM orders"       # queries prod.shop.orders
iceblood serve                               # HTTP server (Arrow IPC)
```

[Getting started](docs/getting-started.md) continues from here. [Storage and catalogs](docs/storage.md) covers AWS Glue, S3 Tables, other catalogs, and cloud credentials.

## Features

- **SQL**: DuckDB's dialect with 573 of its [functions](docs/functions-list.md), `INSERT`, `UPDATE`, `DELETE`, `MERGE`, and [transactions](docs/tables.md#transactions). See the [SQL reference](docs/sql.md).
- **Iceberg v2 and v3**: Deletion vectors, schema and partition evolution, time travel, branches, and changelogs. See [Tables](docs/tables.md).
- **Table maintenance**: Compaction, snapshot expiration, orphan file cleanup, and rollback with the procedures of Iceberg's Spark extension, without a Spark cluster. See [Table maintenance](docs/maintenance.md).
- **Files and databases**: [Parquet](docs/parquet.md), [CSV](docs/csv.md), [JSON](docs/json.md), [Excel](docs/xlsx.md), and [XML](docs/xml.md) without a catalog; PostgreSQL, SQLite, DuckDB, and others [attached through ADBC](docs/adbc.md).
- **Search**: [Full-text and vector search](docs/search.md) with BM25, inverted and IVF indexes, and hybrid ranking.
- **Server**: [HTTP and ADBC](docs/server.md), [PostgreSQL's protocol](docs/postgresql.md), and [Arrow Flight SQL](docs/flight.md), with [OIDC, API keys, and rights per table](docs/authentication.md).
- **Interfaces**: [Shell](docs/shell.md), [notebook](docs/notebook.md), [Python](docs/python.md), [Node.js](docs/node.md), [dbt](docs/dbt.md), [MCP server](docs/mcp.md), and [WebAssembly](docs/webassembly.md).

Blood is pre-alpha, and its TLS implementation has not been audited. See [Current limitations](docs/limitations.md).

## Documentation

- [Documentation index](docs/README.md)
- [Benchmarks](docs/benchmarks/README.md): TPC-H, TPC-DS, and ClickBench against DuckDB, ClickHouse, and others
- [Performance and tuning](docs/performance.md)
- [Architecture](docs/architecture.md)
- [Build from source](docs/getting-started.md#build-from-source) and [Writing Blood](docs/writing-blood.md), for contributors

## License

iceblood is released under the [MIT License](LICENSE). Vendored and adapted code keeps its own license, listed in [Third-party notices](THIRD_PARTY_NOTICES.md).
