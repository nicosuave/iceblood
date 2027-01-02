# Current limitations

- **Maturity**: Blood is pre-alpha, and its TLS implementation, which iceblood uses, has not been audited.
- **Cloud services**: AWS S3 Tables has been tested live, read-only. Google Cloud Storage and Azure with credentials have only been tested against emulators and mock servers. See [Object stores](storage.md#object-stores).
- **SQL**: No subqueries inside lambdas, or `SAVEPOINT`, and no geometric computations such as distance or area. See [Unsupported SQL features](sql.md#unsupported-sql-features).
- **DuckDB compatibility**: DuckDB's own SQL test suite does not pass in full yet. See [Differences from DuckDB](sql.md#differences-from-duckdb).
- **Access control**: Rights are set in the `--auth-config` file, which is read at startup. There are no `CREATE ROLE` or `GRANT` statements, row filters, or column masks.
- **Memory**: Non-equi joins, `list()` without `GROUP BY`, and window partitions for some frames have to fit in memory. See [Memory](performance.md#memory).
- **File formats**: Parquet pages with LZO compression are not supported; encrypted Parquet files (`AES-GCM-V1`) are supported in DuckLake catalogs, not in standalone `read_parquet` or Iceberg tables. ORC files do not support LZO/Brotli compression, union columns, or encryption.
- **Platforms**: The notebook window is released for macOS and Windows. On Linux it has to be [built from source](notebook.md#build-from-source). The WebAssembly build is read-only and single-threaded.
