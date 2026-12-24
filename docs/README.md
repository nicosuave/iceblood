# Documentation

Start with [Getting started](getting-started.md) to build iceblood and run your first queries.

## User guides and reference

| Page | Description |
|---|---|
| [Getting started](getting-started.md) | Build instructions, catalog setup (`init.sql` and env vars), standalone Parquet, and `--folder` mode |
| [Interactive shell](shell.md) | Line editing, dot commands, output formats, scripts from standard input, and history |
| [Notebook](notebook.md) | `iceblood notebook`: SQL and Markdown cells in a native window, file format, and shortcuts |
| [Queries](queries.md) | The clauses of `SELECT` by example: joins, aggregation, windows, CTEs, `PIVOT`, sampling, and time zones |
| [SQL reference](sql.md) | Supported statements, session state, data types, nested types, `VARIANT`, geometry/geography, and DuckDB differences |
| [Functions](functions.md) | Intentional differences from DuckDB and guide to adding functions |
| [Function list](functions-list.md) | Generated catalog of supported DuckDB 2.0.1 functions (569/569) |
| [Storage and catalogs](storage.md) | `ATTACH`, `CREATE SECRET`, `init.sql`, REST catalogs, AWS Glue/S3 Tables, cloud credentials, and troubleshooting |
| [Parquet files](parquet.md) | Querying standalone Parquet files (`read_parquet`, globs, Hive partitioning) and writing with `COPY` |
| [JSON files](json.md) | Querying JSON and NDJSON files (`read_json`, `read_ndjson`), schema inference, and options |
| [CSV files](csv.md) | Querying CSV files (`read_csv`, `sniff_csv`), dialect and type detection, and writing CSV and JSON with `COPY` |
| [Tables](tables.md) | How writes work, DDL, loading, `UPDATE`/`DELETE`/`MERGE`, transactions, schema evolution, views, time travel, changelogs, and metadata tables |
| [Table maintenance](maintenance.md) | Compaction, delete files, snapshot expiration, orphan files, rollback, importing tables, and a schedule |
| [Full-text and vector search](search.md) | Token/phrase search, BM25 ranking, vector similarity, and Puffin inverted/IVF indexes |
| [Server and ADBC](server.md) | `iceblood serve`, Arrow IPC over HTTP, TLS/bearer auth, and the ADBC driver |
| [WebAssembly](webassembly.md) | Building and embedding the engine in web pages, CORS, browser support, and benchmarks against DuckDB-Wasm |
| [Performance and tuning](performance.md) | Scan pruning, `EXPLAIN ANALYZE`, `--profile`, `--stats`, CLI flags, caching, and memory/spilling |
| [Tracing](tracing.md) | OpenTelemetry traces over OTLP: spans, trace context, privacy, and configuration |

## Internals and reference

| Page | Description |
|---|---|
| [Architecture](architecture.md) | Engine design with source links: metadata, adaptive planning, scan scheduling, execution, memory, commits, the server, and the package map |
| [Writing Blood](writing-blood.md) | Blood idioms, compiler pitfalls, and testing conventions for contributors |
| [Verification](verification.md) | Property, differential, and model tests: checked code, references, and seeded bugs |
| [HTTP protocol](protocol.md) | Wire format specification for `iceblood serve` |
| [Benchmarks](benchmarks/tpch-sf10.md) | TPC-H, TPC-DS, layout, and concurrent stream benchmark reports |
| [Research](research.md) | Engine optimization tracker and technique notes |
| [Original design](design.md) | Initial design document written before implementation |
