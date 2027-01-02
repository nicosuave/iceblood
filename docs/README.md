# Documentation

Start with [Getting started](getting-started.md) to install iceblood and run your first queries.

## Start

| Page | Description |
|---|---|
| [Getting started](getting-started.md) | Packages, build instructions, catalog setup (`init.sql` and env vars), standalone Parquet, and `--folder` mode |
| [Storage and catalogs](storage.md) | `init.sql`, `ATTACH`, SQL catalogs in PostgreSQL, examples for Polaris, Lakekeeper, Glue, S3 Tables, R2, Unity Catalog, and BigLake, connection checks, and cloud credentials |
| [Attached databases (ADBC)](adbc.md) | `ATTACH ... (TYPE adbc)`: PostgreSQL, SQLite, DuckDB and other databases as read-only catalogs, drivers, pushdown, and `adbc_query` |

## Interfaces

| Page | Description |
|---|---|
| [Command line](cli.md) | Commands, options, output, exit codes, and environment variables |
| [Interactive shell](shell.md) | Line editing, dot commands, output formats, scripts from standard input, and history |
| [Notebook](notebook.md) | `iceblood notebook`: SQL and Markdown cells in a native window, file format, and shortcuts |
| [Python](python.md) | The `iceblood` package: Arrow, pandas, and Polars results, parameters, transactions, and DB-API |
| [dbt](dbt.md) | The `dbt-iceblood` adapter: profiles, table settings, incremental strategies, and limitations |
| [Node.js](node.md) | The `iceblood` npm package: rows as objects, Arrow, streaming, parameters, transactions, and TypeScript types |
| [Server and ADBC](server.md) | `iceblood serve`: Python and JavaScript clients, the ADBC driver, systemd and container deployment, sizing, and security |
| [Authentication and access control](authentication.md) | Users, API keys, identity providers and browser logins for `iceblood serve`, scopes, and rights on tables by user, group or role |
| [Distributed queries](distributed.md) | Experimental: `--distributed` splits scans, joins and groupings across `iceblood serve` workers |
| [PostgreSQL clients](postgresql.md) | `iceblood serve --pg-listen`: psql, drivers and `COPY` over PostgreSQL's wire protocol |
| [Arrow Flight SQL](flight.md) | `iceblood serve --flight-listen`: Flight SQL and ADBC drivers, `pyarrow.flight`, supported calls and limits |
| [MCP server](mcp.md) | `iceblood mcp`: tables and notebooks as tools for AI models, tasks, skills, and security |
| [WebAssembly](webassembly.md) | The `iceblood-wasm` npm package: the engine in web pages, bundlers, CORS, and browser support |

## SQL

| Page | Description |
|---|---|
| [Queries](queries.md) | The clauses of `SELECT` by example: joins, aggregation, windows, CTEs, `PIVOT`, sampling, and time zones |
| [SQL reference](sql.md) | Supported statements, session state, data types, nested types, `VARIANT`, geometry/geography, and DuckDB differences |
| [Full-text and vector search](search.md) | Token/phrase search, BM25 ranking, vector similarity, and Puffin inverted/IVF indexes |

## Functions

| Page | Description |
|---|---|
| [Function index](functions-list.md) | Every function and alias, with a link to its signature and examples |
| [Text](functions/text.md) | Concatenation, case, slicing, search, similarity, and formatting |
| [Regular expressions](functions/regex.md) | RE2 matching, extraction, replacement, and splitting; `LIKE` with an escape character |
| [Blobs, encodings and hashes](functions/blob.md) | Base64, hexadecimal and URL encodings, MD5, SHA, XXH64, and `BIT` strings |
| [Numeric](functions/numeric.md) | Rounding, arithmetic, logarithms, trigonometry, floating-point tests, and random numbers |
| [Dates and times](functions/datetime.md) | Truncation, differences, extraction, construction, intervals, formatting, and parsing |
| [Aggregates](functions/aggregate.md) | Counts, sums, extremes, quantiles, sketches, statistics, and regression |
| [Window functions](functions/window.md) | Ranking, neighboring rows, and interpolation |
| [Lists](functions/list.md) | Construction, slicing, search, sorting, lambdas, aggregation over elements, and vector distances |
| [Structs, maps, unions and enums](functions/struct-map.md) | Construction, access, and conversion |
| [JSON and VARIANT](functions/json.md) | Extraction, inspection, construction, and modification |
| [Geometry](functions/geometry.md) | WKB, WKT, bounding boxes, spatial predicates, and coordinate systems |
| [Conditional and utility](functions/utility.md) | `NULL` handling, errors, types, UUIDs, and session state |
| [Differences from DuckDB](functions.md) | Functions that intentionally behave differently, missing functions, and `version()` |

## Tables and files

| Page | Description |
|---|---|
| [Tables](tables.md) | How writes work, DDL, loading, `UPDATE`/`DELETE`/`MERGE`, transactions, schema evolution, views, time travel, changelogs, and metadata tables |
| [Table maintenance](maintenance.md) | Compaction, delete files, snapshot expiration, orphan files, rollback, importing tables, and a schedule |
| [Parquet files](parquet.md) | Querying standalone Parquet files (`read_parquet`, globs, Hive partitioning) and writing with `COPY` |
| [CSV files](csv.md) | Querying CSV files (`read_csv`, `sniff_csv`), dialect and type detection, and writing CSV, JSON and Arrow with `COPY` |
| [JSON files](json.md) | Querying JSON and NDJSON files (`read_json`, `read_ndjson`), schema inference, and options |
| [Excel files](xlsx.md) | Querying Excel workbooks (`read_xlsx`), ranges, sheet selection, and options |
| [XML files](xml.md) | Querying XML files (`read_xml`, `read_xml_objects`), schema inference, and options |

## Operations

| Page | Description |
|---|---|
| [Performance and tuning](performance.md) | Diagnosing slow queries, table layout, predicates that prune, `EXPLAIN ANALYZE`, caching, and memory |
| [Tracing](tracing.md) | OpenTelemetry traces over OTLP: spans, trace context, privacy, and configuration |

## Reference

| Page | Description |
|---|---|
| [Architecture](architecture.md) | Engine design with source links: metadata, adaptive planning, scan scheduling, execution, memory, commits, the server, and the package map |
| [Current limitations](limitations.md) | Maturity, cloud services, SQL, access control, memory, file formats, and platforms |
| [HTTP protocol](protocol.md) | Wire format specification for `iceblood serve` |
| [Pipe protocol](pipe.md) | `iceblood pipe`: sessions over standard input and output, for language bindings |
| [Native extensions](extensions.md) | Loading trusted native shared-library extensions: scalar, aggregate, table functions, custom types, and external file-format row sources |
| [Writing a table source](table-sources.md) | Adding a table format: the contract for `ATTACH`, schema, file lists, statistics, and deletion vectors, with a reference implementation |
| [Benchmarks](benchmarks/README.md) | Results and reports: TPC-H and TPC-DS on Iceberg in R2, TPC-H and ClickBench on local Parquet |
| [Benchmark methodology](benchmarks/methodology.md) | Engine versions, machines, settings and commands of every benchmark, and what favors iceblood |

<!-- the site ends here -->

## Development

| Page | Description |
|---|---|
| [Writing Blood](writing-blood.md) | Blood idioms, compiler pitfalls, and testing conventions for contributors |
| [Verification](verification.md) | Property, differential, and model tests: checked code, references, and seeded bugs |
| [Research](research.md) | Engine optimization tracker and technique notes |
| [Original design](design.md) | Initial design document written before implementation |
