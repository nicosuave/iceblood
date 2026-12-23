# Documentation

Start with [Getting started](getting-started.md).

| Page | What is in it |
|---|---|
| [Getting started](getting-started.md) | Build, and first queries through a catalog, on Parquet files and on plain folders |
| [SQL](sql.md) | Statements, types, variants and geometries, differences from DuckDB, what is missing |
| [Functions](functions.md) | How functions are built and how to add one |
| [The list of functions](functions-list.md) | Which of DuckDB's functions there are |
| [Storage and catalogs](storage.md) | S3, Google Cloud Storage, Azure, web servers, credentials, REST catalogs, errors |
| [Parquet files](parquet.md) | Querying and writing files without a table |
| [JSON files](json.md) | Querying JSON files: options, how columns and types are found |
| [Writing and maintaining tables](tables.md) | Inserts to merges, views, `ALTER`, branches, earlier states, changes between snapshots, compaction, expiry and rollback |
| [Search](search.md) | Full-text and vector search |
| [Server and clients](server.md) | `iceblood serve`, Arrow over HTTP, ADBC |
| [Performance](performance.md) | What a scan skips, `EXPLAIN ANALYZE`, caches and memory |
| [How it is built](architecture.md) | Packages and the path of a query, for contributors |
| [Writing Blood here](writing-blood.md) | Habits, traps and tests, for anyone changing the code |

Reference and records: [HTTP protocol](protocol.md), [benchmarks](benchmarks/tpch-sf10.md),
[research](research.md), [original design](design.md).
