# iceblood

## Local Parquet: TPC-H SF100

<!-- results of README.md -->

By default iceblood keeps decompressed data in memory between queries, which takes more memory than the other engines use. Without this data cache, Quixote's hand-written plans are faster.

[Per-query times and setup](../../docs/benchmarks/local-parquet.md)

## Iceberg on object storage: TPC-H and TPC-DS SF10

<!-- results of README.md -->

The S3 store is simulated. iceblood was tuned against it; DuckDB and ClickHouse only got more threads. Warm runs use iceblood's data cache, and TPC-DS covers the 93 queries that all three run. DuckDB is closer, and faster on some queries, when it [scans the Parquet files directly](../../docs/benchmarks/conditions.md).

[TPC-H by query](../../docs/benchmarks/tpch-sf10.md), [TPC-DS by query](../../docs/benchmarks/tpcds-sf10.md)

## Features

- **[DuckDB-compatible SQL](../../docs/sql.md)** All TPC-H and TPC-DS queries, and DuckDB's functions
- **[Iceberg v2 and v3](../../docs/tables.md)** Deletes, schema and partition evolution, time travel, branches
- **[Catalogs](../../docs/storage.md)** Iceberg REST, AWS Glue and S3 Tables
- **[Writes and maintenance](../../docs/maintenance.md)** DML, `MERGE`, transactions, compaction
- **[Files without a catalog](../../docs/parquet.md)** Parquet, CSV and JSON on S3, GCS, Azure and HTTP
- **[Server, ADBC and WebAssembly](../../docs/server.md)** One binary, and the same engine in the browser

Blood is pre-alpha, and its TLS implementation has not been audited. See [current limitations](../../README.md#current-limitations).
