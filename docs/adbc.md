# Attached databases (ADBC)

`ATTACH ... (TYPE adbc)` makes the tables of another database available under a catalog name, read-only, through that database's [ADBC](https://arrow.apache.org/adbc/) driver. They can be queried and joined with Iceberg tables and local files.

> [!NOTE]
> Not in 0.5.1. Until the next release, [build iceblood from source](getting-started.md#build-from-source).

## Quick start

Install the driver with [dbc](https://docs.columnar.tech/dbc), which registers it under its name:

```sh
uv tool install dbc       # or: brew install columnar-tech/tap/dbc
dbc install postgresql
```

Attach the database and query it:

<!-- not run: needs PostgreSQL and its driver -->
```sql
ATTACH 'postgresql://ana@db.example.com/shop' AS pg (
    TYPE adbc,
    DRIVER 'postgresql',
    DEFAULT_SCHEMA 'public'
);

SHOW TABLES FROM pg;

SELECT c.name, sum(o.amount) AS total
FROM prod.sales.orders o              -- an Iceberg table
JOIN pg.customers c ON c.id = o.customer_id
GROUP BY c.name;
```

For a SQLite file:

<!-- not run: needs the driver for SQLite -->
```sql
ATTACH '/data/app.db' AS app (TYPE adbc, DRIVER 'sqlite');
SELECT * FROM app.users;
```

To keep a password out of the statement, put the connection in a secret:

<!-- not run: needs PostgreSQL and its driver -->
```sql
CREATE SECRET pg_prod (TYPE adbc, OPTIONS MAP {'uri': getenv('PG_URI')});
ATTACH '' AS pg (TYPE adbc, DRIVER 'postgresql', SECRET pg_prod, DEFAULT_SCHEMA 'public');
```

Both statements can go in [`init.sql`](storage.md#configuring-catalogs-with-initsql-and-attach). `iceblood serve` accepts them only there, not from its clients.

## Tested databases

| Database | Driver | Tested on |
|---|---|---|
| PostgreSQL 16 | `postgresql` | Linux x86-64 |
| SQLite | `sqlite` | Linux x86-64 |
| DuckDB 2.0 | `duckdb` (`ENTRYPOINT 'duckdb_adbc_init'` for a `libduckdb` given by path) | Linux x86-64 |
| `iceblood serve --flight-listen` | `flightsql` | Linux x86-64 |
| Snowflake, BigQuery, SQL Server, Databricks, MySQL, MariaDB, ClickHouse, Trino, Oracle, Redshift | | Not tested. Their SQL dialects are implemented |

No driver has been run on macOS or Windows yet. The tests are in [tests/adbc-attach](../tests/adbc-attach).

## Options

| Option | Description |
|---|---|
| `TYPE` | `'adbc'` (required) |
| `DRIVER` | Driver name (`'sqlite'`, `'postgresql'`, `'duckdb'`, `'flightsql'`, …) or path to the shared library (`.so`, `.dylib`, `.dll`) or TOML manifest. A bare name is looked up in the [manifest directories](#driver-lookup) |
| `ENTRYPOINT` | Optional C entry-point symbol when the library does not export `AdbcDriverInit` (for example `'duckdb_adbc_init'` for `libduckdb`) |
| `SECRET` | Name of a `CREATE SECRET (... TYPE adbc ...)` entry supplying `DRIVER`, `ENTRYPOINT`, and `OPTIONS` |
| `OPTIONS` | Driver-specific key/value map (`MAP { 'key': 'value', ... }`, values may use `getenv('VAR')`). Inline `OPTIONS` override keys from `SECRET`. A non-empty `ATTACH` target string sets the driver `uri` option unless `OPTIONS` already sets `uri` |
| `DEFAULT_SCHEMA` | Default schema for unqualified `catalog.table` lookups (defaults to the driver's default schema or single schema) |

### Driver lookup

For a bare name such as `'postgresql'`, `postgresql.toml` is searched in this order:

1. The directories in `ADBC_DRIVER_PATH`
2. `etc/adbc/drivers` in `VIRTUAL_ENV` and `CONDA_PREFIX`
3. The user's directory: `$XDG_CONFIG_HOME/adbc/drivers` or `~/.config/adbc/drivers` on Linux, `~/Library/Application Support/ADBC/Drivers` on macOS, `%LOCALAPPDATA%\ADBC\Drivers` on Windows
4. The system's directory: `/etc/adbc/drivers` on Linux, `/Library/Application Support/ADBC/Drivers` on macOS

Connection profiles (`profile://`) aren't supported. On macOS, binaries signed with Hardened Runtime require third-party `.dylib` ADBC drivers to be signed by Apple or the same team unless the host binary carries the `com.apple.security.cs.disable-library-validation` entitlement.

## Queries in the database's own SQL

`adbc_query(catalog, sql)` sends one statement as it is and returns its result as a table. Use it for functions, aggregates or joins that should run in the database:

<!-- not run: needs PostgreSQL and its driver -->
```sql
SELECT id, payload
FROM adbc_query('pg', 'SELECT id, raw_col::TEXT AS payload FROM events WHERE id < 100');
```

- **Read-only single statement**: After leading whitespace, comments, and opening parentheses, `sql` must begin with `SELECT`, `WITH`, `VALUES`, `TABLE`, `SHOW`, `DESCRIBE`, `DESC`, or `EXPLAIN`, and must be one statement. Words that write (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `INTO`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `GRANT`, `REVOKE`, `EXECUTE`) are refused outside quotes, as is `EXPLAIN ANALYZE`, which runs what it explains. Databases disagree about where some strings and comments end, so in SQL with backslashes, backquotes, `[`, `$`, `#`, or comments after the first word, these words and `;` are refused inside strings too.
- **What the database enforces**: PostgreSQL and DuckDB run every query of an attached database in a read-only transaction, and SQLite with `query_only`, so functions that write fail too. Other databases have only the check of the text, which a function with side effects passes: attach them with a user that can only read. SQLite's `PRAGMA table_info(...)` is available as `SELECT * FROM pragma_table_info('...')`.
- **Schema discovery and side effects**: For drivers that do not implement `StatementExecuteSchema` (such as SQLite), the child discovers the output schema by executing `sql` during `/v1/schema` and then runs it again to stream rows, sending `Iceblood-Column-Types` from the schema phase so both runs agree on column types. Functions with side effects in `sql` may therefore run twice.
- **Access control**: On `iceblood serve`, `adbc_query` requires admin permissions under `--auth-config` access rules and is refused for read-only server sessions without access rules.
- **No wrapping**: `sql` is forwarded verbatim with no added `WHERE`, `LIMIT`, or join-key predicates; outer projections and filters run locally in iceblood.

## Names and types

- **Schema and table naming**: Table catalogs use the driver's `GetObjects` hierarchy: flat databases (SQLite) expose `cat.table` (or `cat.main.table`); one-level schemas (PostgreSQL, DuckDB) expose `cat.schema.table` (or `cat.table` via `DEFAULT_SCHEMA`); two-level databases (Snowflake, BigQuery, Trino, Databricks) expose `cat.remote_catalog.schema.table` via `catalog.schema` namespace names. Table and schema lookups try an exact match first and fall back to a unique case-insensitive match. `SHOW SCHEMAS` lists schemas without enumerating tables, and `SHOW TABLES` lists tables without calling `GetTableSchema`.
- **Types and schema enforcement**: Column types come from `/v1/adbc/table` (`GetTableSchema`), never from an empty `SELECT`. Every query sends an `Iceblood-Column-Types` header naming a concrete SQL type for every projected column (for `adbc_query`, taken from `/v1/schema`). If a driver's query stream still returns a column whose Arrow type differs from the planned type, execution fails rather than reinterpreting bytes. Fixed-precision decimals (`DECIMAL(p, s)`, `p <= 38`) stay exact; unbounded or `p > 38` numerics widen to `DOUBLE` and carry `iceblood:converted` metadata (suppressing remote filter pushdown).
- **Special column metadata**:
  - `iceblood:read`: Columns that a driver returns as raw bytes (such as PostgreSQL `timetz`, `inet`, `xml`, `point`, `money`, `oid`, or `numeric[]`) or changes on the way to Arrow (DuckDB `BIT`, `BIGNUM`, `TIMETZ`, and `UHUGEINT`, also in lists) carry a validated SQL cast target; iceblood selects `CAST("col" AS <type>)` and pushes no predicates or join keys on that column. `adbc_query` and fields of structs get no such cast: write it in the query.
  - `iceblood:unsupported`: Columns the child cannot decode appear as `Null` in `DESCRIBE` so the rest of the table stays queryable; projecting such a column (including `SELECT *`) fails with the column and source type name and suggests casting it inside `adbc_query`.

## Execution and pushdown

`EXPLAIN` shows the SQL that is sent as `REMOTE pg: SELECT ...`.

- **What is sent to the driver**: Attached ADBC tables never forward iceblood SQL. Every scan generates a flat `SELECT cols FROM path [WHERE conds] [LIMIT n]` using plain column references (no casts, subqueries, `ORDER BY`, joins, or remote aggregates) formatted by a per-vendor dialect table. For databases without an entry in that table, identifiers go in double quotes and no predicates are pushed.
- **Conservative pushdown and local re-check**: Every predicate and dynamic join-key filter (`IN (...)` or `BETWEEN min AND max`) pushed to an ADBC table is also re-evaluated locally in iceblood. Predicates that could drop matching rows due to dialect semantics are omitted: `NaN`-sensitive float inequalities, SQLite dynamic-affinity text comparisons, SQLite case-insensitive ASCII `LIKE`, Oracle `DATE` with time components, and columns flagged `iceblood:converted` or `iceblood:read`.
- **Snapshots**: Every scan of an attached table is a query of its own, and sees what is committed when it starts, also inside `BEGIN`. Two attached tables in one statement, or one that is named twice, can therefore be of different commits. Where that matters, join them in one [`adbc_query`](#queries-in-the-databases-own-sql), which is a single statement for the database.
- **Process isolation**: Each ADBC attachment lazily spawns an `iceblood adbc-child` subprocess bound to `127.0.0.1:0`, passing driver options and a per-process bearer token over stdin JSON (never argv). Closing stdin on `DETACH` or session exit terminates the child. If a driver crashes the child, the in-flight query fails and the next query transparently respawns it.

## Security and limits

- **Read-only**: Writes and DDL against an attached ADBC database fail before the driver is contacted.
- **Access**: `ATTACH ... (TYPE adbc)` and `CREATE SECRET (... TYPE adbc)` are refused when `enable_external_access` is `false` (`--safe-mode`) and for `iceblood serve` clients. Explicit driver paths are checked against `allowed_directories` / `allowed_paths`.
- **Credentials**: Secrets, driver options, and URI passwords are redacted (`***`) from errors, logs, `EXPLAIN`, traces, `duckdb_secrets()`, and `SHOW DATABASES`.
