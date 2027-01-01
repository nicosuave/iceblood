# SQL reference

iceblood implements a DuckDB-compatible SQL dialect. This page covers statements, session state, data types, row pattern matching, `VARIANT` and spatial types, differences from DuckDB, and unsupported features. See [Queries](queries.md) for the clauses of `SELECT`, the [function index](functions-list.md) for all built-in functions and [Differences from DuckDB](functions.md) for behavioral differences.

Multiple semicolon-separated statements can be passed in a single CLI invocation or `--file` script.

## Statements

| Category | Statements |
|---|---|
| [Queries](queries.md) | `SELECT`, `FROM`, `WITH`, `VALUES`, `TABLE`, `PIVOT`, `UNPIVOT` |
| Session & catalogs | `ATTACH`, `DETACH`, `USE`, `CREATE [OR REPLACE] SECRET`, `DROP SECRET` |
| [Session state](#session-state) | `SET`, `RESET`, `SET VARIABLE`, `CREATE [OR REPLACE] MACRO`, `DROP MACRO`, `CREATE [OR REPLACE] TYPE`, `DROP TYPE`, `CREATE [OR REPLACE] TEMP SEQUENCE`, `PREPARE`, `EXECUTE`, `EXECUTE IMMEDIATE`, `DO`, `DEALLOCATE`, `CREATE [OR REPLACE] TEMP TABLE`, `CREATE [OR REPLACE] TEMP [SECURE] VIEW` |
| DDL | `CREATE [OR REPLACE] TABLE [AS]`, `ALTER TABLE`, `DROP TABLE`, `TRUNCATE`, `CREATE [OR REPLACE] [SECURE] VIEW`, `ALTER VIEW`, `DROP VIEW`, [`CREATE [OR REPLACE] MATERIALIZED VIEW`, `REFRESH MATERIALIZED VIEW`, `ALTER MATERIALIZED VIEW`, `DROP MATERIALIZED VIEW`](tables.md#materialized-views), `CREATE [OR REPLACE] TRIGGER`, `DROP TRIGGER`, `CREATE [OR REPLACE] SEQUENCE`, `ALTER SEQUENCE .. OWNED BY`, `DROP SEQUENCE`, `COMMENT ON` (tables, columns, views, materialized views, sequences, types, and macros), `CREATE SCHEMA`, `DROP SCHEMA` |
| DML | `INSERT`, `INSERT OVERWRITE`, `UPDATE`, `DELETE`, `MERGE` (all supporting `WITH` CTEs and `RETURNING`) |
| [Transactions](tables.md#transactions) | `BEGIN [TRANSACTION] [READ ONLY]`, `COMMIT`, `ROLLBACK` |
| Introspection | `SHOW DATABASES`, `SHOW SCHEMAS`, `SHOW TABLES`, `SHOW ALL TABLES`, `SHOW CREATE [TABLE \| VIEW \| MATERIALIZED VIEW]`, `DESCRIBE`, `SUMMARIZE`, `EXPLAIN [ANALYZE]` (queries, DML, `CREATE TABLE AS`, and `COPY`), `PRAGMA table_info('t')`, `PRAGMA show_tables`, `PRAGMA database_list`, `PRAGMA version`, `PRAGMA enable_profiling`, `PRAGMA disable_profiling` |
| Catalog views | `information_schema.tables`, `.columns`, and `.schemata`; `pg_matviews`; `duckdb_tables()`, `duckdb_columns()`, `duckdb_views()`, `duckdb_schemas()`, `duckdb_databases()`, `duckdb_constraints()`, `duckdb_triggers()`, `duckdb_settings()`, `duckdb_variables()`, `duckdb_secrets()`, `duckdb_sequences()`, `duckdb_types()`, `duckdb_keywords()`, `pg_timezone_names()`, `duckdb_functions()`, `duckdb_extensions()`, `duckdb_logs()`, `duckdb_log_contexts()`, and `duckdb_logs_parsed()`; `current_schema()`, `current_database()` |
| Import / export | `COPY ... TO`, `COPY ... FROM`, [`COPY FROM DATABASE`](storage.md#copying-a-database-copy-from-database), [`EXPORT DATABASE`, `IMPORT DATABASE`](csv.md#exporting-a-database-export-database), [`iceblood_upload('NAME')`](protocol.md#uploads) (table function over Arrow IPC uploads staged in the current server transaction; usable in `SELECT`, `JOIN`, `INSERT`, `CREATE TABLE AS`, and `MERGE`, refused in views, materialized views, and stored macros), [`adbc_query(catalog, sql)`](#adbc-pass-through-queries-adbc_query) (read-only raw SQL against an attached `TYPE adbc` database) |
| [Time travel & CDC](tables.md#time-travel-and-branching) | `VERSION AS OF`, `TIMESTAMP AS OF`, `AT (...)`, `table_changes(...)`, metadata tables (`t.files`, `t.snapshots`, etc.) |
| [Maintenance](maintenance.md) | `CALL system.<procedure>(...)`. `CHECKPOINT`, `VACUUM`, and `ANALYZE` are accepted for scripts written for DuckDB and do nothing: every commit is durable, and the procedures compact files and collect statistics |
| Indexes for lookups and search | `CREATE INDEX`, `REINDEX`, `DROP INDEX`, `SHOW INDEXES FROM <table>` |

See [Tables](tables.md), [Table maintenance](maintenance.md), [Parquet files](parquet.md), [CSV files](csv.md), [JSON files](json.md), [Excel files](xlsx.md), [XML files](xml.md), [Storage and catalogs](storage.md), and [Full-text and vector search](search.md) for statement details.

## Session state

```sql
SET VARIABLE since = (SELECT max(day) FROM loads);
CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy');
CREATE SEQUENCE ids START 100;
INSERT INTO visits SELECT NEXTVAL('ids'), name FROM visitors;

CREATE MACRO margin(price, cost := 0) AS (price - cost) / price;
CREATE MACRO top_customers(n) AS TABLE SELECT customer, sum(total) AS total FROM orders GROUP BY ALL ORDER BY total DESC LIMIT n;
PREPARE recent AS SELECT * FROM orders WHERE day > getvariable('since') AND region = $region;

CREATE TEMP TABLE big AS SELECT * FROM orders WHERE total > 1000;
CREATE TEMP VIEW big_eu AS SELECT * FROM big WHERE region = 'eu';

SELECT margin(total, cost := 3) FROM top_customers(10);
EXECUTE recent(region := 'eu');
```

- **Lifetime**: Everything lasts until the session ends. Put statements into [`init.sql`](storage.md#configuring-catalogs-with-initsql-and-attach) to have them in every session. `SET VARIABLE` there takes a constant, not a query.
- **Server**: Clients can use the macros, variables, and prepared statements of the server's `init.sql`, but can't change them or create temporary tables and views. Sequences that are [stored](tables.md#sequences) work there. Temporary ones don't, since every request starts from the same session.
- **Macros**: Overloading by arity (`AS a, (a, b) AS a + b`), defaults, named arguments, and `AS TABLE` for use in `FROM`. Column references in arguments always resolve in the calling query. A macro with one aggregate can be called with `OVER (...)`. A scalar and a table macro may share a name: `DROP MACRO` drops the scalar one first, `DROP MACRO TABLE` the table one. `CREATE MACRO` rejects columns that are not parameters, but unlike DuckDB does not check tables, functions, and the subqueries in it. A scalar macro can also be passed by name or return a lambda in a lambda position (see [Nested types and lambdas](#nested-types-and-lambdas)); as with ordinary macro expansion, volatile and expensive arguments (such as `random()` or a subquery) are substituted into the expanded body rather than evaluated once before the call.
- **Schemas**: Macros, types, and sequences can be created in one (`CREATE MACRO s.f(x) AS ...`) and are then only found by that name or after `USE s`. `DROP SCHEMA s` drops them. The schema does not have to exist for macros, types, and temporary sequences.
- **Variables**: `$name` outside `PREPARE` reads the variable `name` and fails if it isn't set, where `getvariable('name')` gives `NULL`. `EXECUTE` takes named parameters without a value from the variables of the same names.
- **Temporary tables**: Support everything that Iceberg tables do, including `UPDATE`, `MERGE`, `ALTER TABLE`, and indexes. Their files are kept in `temp_directory`, uncompressed unless `write.parquet.compression-codec` is set, and removed when the session ends.
- **Temporary names**: `big`, `temp.big`, and `temp.main.big` are the same table. A temporary table or view hides a table of the same name in the current schema. No catalog is needed.
- **Databases in memory**: `ATTACH ':memory:' AS x` makes an empty database that lasts until `DETACH x` or the end of the session. `x.t`, `x.main.t`, and `x.s.t` name its tables, and `USE x` or `USE x.s` makes it current. Its tables are Iceberg tables in `temp_directory`, uncompressed like temporary tables, and support everything that tables in `--folder` do; `--folder` itself is the database `iceberg`. A name that a schema or table of the current database has can't be attached. A view reads the database that it is in, so `CREATE VIEW x.v` needs `USE x` or whole names in its query. DuckDB's `.db` files can't be attached.
- **Types**: `CREATE TYPE name AS` any type, or `AS ENUM (SELECT ...)` for the distinct values of a query. A name works in casts, columns, macro parameters, and other types. The columns of a table with a schema in its name look for a type in that schema first, then in the current one. It is resolved at statement execution, so dropping it does not affect dependent objects.
- **Sequences**: `NEXTVAL`, `CURRVAL`, and `SETVAL`, with `START`, `INCREMENT`, `MINVALUE`, `MAXVALUE`, and `CYCLE`. `CREATE SEQUENCE` [stores](tables.md#sequences) it beside the tables; `CREATE TEMP SEQUENCE`, and one in `init.sql` or without a catalog or folder, lasts for the session. Numbers follow the row order of an ordered subquery. A table scan has no guaranteed order. `ROLLBACK` does not return numbers.
- **Transactions**: `ROLLBACK` reverts changes to temporary tables, temporary views, macros, types, and temporary sequences, but not to variables. A transaction can change any number of temporary tables besides the tables that [its catalog allows](tables.md#transactions).
- **Temporary views** can use macros, variables, and temporary tables, whose values are read each time that the view is.
- **Views** can't use macros, types, sequences, variables, or temporary tables, since other sessions and engines read them.
- **Secure views** (`CREATE [OR REPLACE] [TEMP] SECURE VIEW`) act as a security barrier: outer predicates, expressions, and join keys are not pushed below the view's query, underlying column statistics do not cross the barrier, and `EXPLAIN` / `EXPLAIN ANALYZE` show a single `Secure View` node hiding the view's internal plan. Persistent secure views store `iceblood.secure = 'true'` in Iceberg view metadata properties.
- **ADBC secrets**: `CREATE SECRET name (TYPE adbc, DRIVER '...', [ENTRYPOINT '...'], OPTIONS MAP { 'key': getenv('ENV_VAR'), ... })` stores driver paths and key/value options for [`ATTACH ... (TYPE adbc)`](table-sources.md#attached-adbc-databases). `MAP { ... }` option values accept `getenv('VAR')`, empty maps, and trailing commas. Secret values never appear in `duckdb_secrets()`, errors, `EXPLAIN`, or logs, and `CREATE SECRET (TYPE adbc)` is refused when `enable_external_access` is `false` (`--safe-mode`) or from `iceblood serve` clients.

### ADBC pass-through queries (`adbc_query`)

`adbc_query(catalog, sql)` runs a single read-only SQL statement in the target database's own dialect against an attached `TYPE adbc` catalog and returns its result as a table:

```sql
SELECT id, payload
FROM adbc_query('pg', 'SELECT id, raw_col::TEXT AS payload FROM events WHERE id < 100');
```

- **Read-only single statement**: After leading whitespace, comments, and opening parentheses, `sql` must begin with `SELECT`, `WITH`, `VALUES`, `TABLE`, `SHOW`, `DESCRIBE`, `DESC`, or `EXPLAIN`, and must be one statement. Words that write (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `INTO`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `GRANT`, `REVOKE`, `EXECUTE`) are refused outside quotes, as is `EXPLAIN ANALYZE`, which runs what it explains. Databases disagree about where some strings and comments end, so in SQL with backslashes, backquotes, `[`, `$`, `#`, or comments after the first word, these words and `;` are refused inside strings too.
- **What the database enforces**: PostgreSQL and DuckDB run every query of an attached database in a read-only transaction, and SQLite with `query_only`, so functions that write fail too. Other databases have only the check of the text, which a function with side effects passes: attach them with a user that can only read. SQLite's `PRAGMA table_info(...)` is available as `SELECT * FROM pragma_table_info('...')`.
- **Schema discovery and side effects**: For drivers that do not implement `StatementExecuteSchema` (such as SQLite), the child discovers the output schema by executing `sql` during `/v1/schema` and then runs it again to stream rows, sending `Iceblood-Column-Types` from the schema phase so both runs agree on column types. Functions with side effects in `sql` may therefore run twice.
- **Access control**: On `iceblood serve`, `adbc_query` requires admin permissions under `--auth-config` access rules and is refused for read-only server sessions without access rules.
- **No wrapping**: `sql` is forwarded verbatim with no added `WHERE`, `LIMIT`, or join-key predicates; outer projections and filters run locally in iceblood.

| Option | Default | Description |
|---|---|---|
| `threads` | `--workers` | Threads for each query |
| `memory_limit` | `--memory` | Memory for each query before it spills to disk, such as `'4GB'` |
| `temp_directory` | `--temp` | Directory for spilled data and temporary tables |
| `max_temp_directory_size` | `16383.9 PiB` | Bytes that the spilled data of one query may take (`'10GB'`, `0B` for none, `-1` for no limit), beyond which the query fails. Temporary tables and databases in memory don't count. DuckDB's default is 90% of the free space |
| `default_order` | `ASC` | `ASC` or `DESC`, for `ORDER BY` keys that name no direction |
| `default_null_order` | `NULLS_LAST` | `NULLS_FIRST`, `NULLS_LAST`, `NULLS_FIRST_ON_ASC_LAST_ON_DESC`, or `NULLS_LAST_ON_ASC_FIRST_ON_DESC` |
| `immediate_transaction_mode` | `false` | With `true`, `BEGIN` fixes the snapshots of all tables in the current schema. Otherwise a transaction fixes each table's when it first reads it |
| `preserve_insertion_order` | `true` | Whether `INSERT ... SELECT`, `CREATE TABLE AS`, and `COPY` to Parquet, CSV, JSON or Arrow without `ORDER BY` [keep the order of their source](tables.md#order-of-rows). `false` writes rows in the order in which threads finish them. Also whether `LIMIT`, `OFFSET` and windows without `ORDER BY` go by [table order](queries.md#ordering-limits-and-samples): with `false` they take rows as the scan delivers them |
| `max_execution_time` | `0` | Milliseconds after which a statement is stopped with an error, including the time to plan it. `0` is no limit. A commit that has been sent is not stopped |
| `pivot_limit` | `100000` | A `PIVOT` has to make fewer columns than this |
| `default_collation` | | The [collation](queries.md#text-time-zones-and-collations) of text that has none of its own: `NOCASE`, `NOACCENT`, `NFC`, a language such as `de`, or several with dots between |
| `schema`, `search_path` | | The current schema, as with `USE`. `search_path` can list more schemas of the same catalog: a name without a schema that the first lacks is looked up in the next, and new tables go into the first. `RESET` goes back to `--folder` |
| `lambda_syntax` | `DEFAULT` | `ENABLE_SINGLE_ARROW` accepts lambdas written `x -> x + 1`; `DEFAULT` and `DISABLE_SINGLE_ARROW` reject them |
| `iceberg_partition_overwrite_mode` | `static` | `static` replaces the whole table on `INSERT OVERWRITE`; `dynamic` replaces only partitions of the current default spec that receive rows |
| `validate_external_file_cache` | `VALIDATE_ALL` | Controls revalidation of cached remote files and direct metadata URLs (`VALIDATE_ALL`, `VALIDATE_REMOTE`, or `NO_VALIDATION`). When unset or after `RESET`, remote UUID-named Iceberg metadata files (`<digits>-<uuid>.metadata.json`, with optional `.gz`) skip revalidation for 5 minutes under matching credentials; explicit `VALIDATE_ALL` or `VALIDATE_REMOTE` revalidates every assumption; `NO_VALIDATION` skips revalidation for direct remote metadata URLs and single-file reads with no age limit. Catalog, `--folder`, glob, and local reads always validate |
| `scalar_subquery_error_on_multiple_rows` | `true` | `false` takes the first row of a scalar subquery that returns several |
| `error_on_division_by_zero` | `true` | `false` makes `//`, `%`, `mod()`, and `INTERVAL / 0` return `NULL` for a zero divisor instead of raising an error |
| `ieee_floating_point_ops` | `true` | `false` treats `DOUBLE` and `FLOAT` divisions by zero like those of integers, and refuses arguments such as `sqrt(-1)` and `ln(0)` |
| `integer_division` | `false` | `true` makes `/` the same as `//` |
| `enable_geoparquet_conversion` | `true` | `false` reads geometries that only [GeoParquet metadata](parquet.md#write-behavior-and-memory-limits) names as `BLOB` |
| `verify_files` | `false` | `true` [verifies](parquet.md#verifying-files) page checksums, UTF-8 text and decimals of data files, as `--verify-files` does |
| `order_by_non_integer_literal` | `false` | `true` accepts constants such as `'a'` in `ORDER BY` and `DISTINCT ON`, where they have no effect |
| `TimeZone` | `UTC` | Any IANA zone, such as `'Europe/Berlin'`, or an offset such as `'GMT+3'` |
| `home_directory` | `$HOME` | What a leading `~` stands for in the paths of files, `COPY`, `EXPORT`/`IMPORT DATABASE`, `ATTACH` and `allowed_directories`. The place of an Iceberg table is written in full |
| `enable_external_access` | `true` | `false` blocks external file, URL, `COPY`, `EXPORT`/`IMPORT DATABASE`, and external `ATTACH` access (`ATTACH ':memory:'` stays allowed), except paths permitted by `allowed_directories` or `allowed_paths`. Every file that a table's metadata names is held to the same places. `temp_directory`, secrets and catalogs with an `ENDPOINT` or `OAUTH2_SERVER_URI` elsewhere, `register_table` in a catalog, and log and profile files, and the shell's `.read`, `.output` and `.once` of other files are refused, too. Tables of `--folder` and of catalogs attached before stay available. Monotonic: cannot be re-enabled or reset once `false` (`--safe-mode`) |
| `allowed_directories` | `[]` | Directory prefixes still permitted when `enable_external_access` is `false`, after canonicalization and symlink/traversal checks. Immutable once `enable_external_access` is `false` |
| `allowed_paths` | `[]` | Exact file paths still permitted when `enable_external_access` is `false`. Immutable once `enable_external_access` is `false` |
| `disabled_filesystems` | | Comma-separated disabled filesystems (`LocalFileSystem`, `HTTPFileSystem`, `S3FileSystem`, `GCSFileSystem`, `AzureFileSystem`, or aliases `local`, `http`, `https`, `s3`, `gcs`, `azure`). Internal temp and `:memory:` storage still work. Monotonic: disabled filesystems cannot be re-enabled |
| `lock_configuration` | `false` | `true` blocks further `SET`, `RESET`, `PRAGMA`, `CALL enable_logging`, and `CALL enable_profiling` changes except options in `allowed_configs`. Monotonic: cannot be disabled or reset once `true` |
| `allowed_configs` | `[]` | Option names still mutable after `lock_configuration` is `true` (case-insensitive). Immutable once `lock_configuration` is `true` |
| `enable_logging`, `logging_level`, `logging_mode`, `logging_sink`, `enabled_log_types`, `disabled_log_types` | `false`, `INFO`, `LEVEL_ONLY`, `memory`, none, none | [Logging](tracing.md#sql-logging) of statements, file reads and requests, as in DuckDB |
| `enable_profiling`, `profiling_output`, `profiling_mode`, `profiling_coverage`, `tracked_metrics` | none, none, `standard`, `SELECT`, `[*]` | [Profiles](tracing.md#sql-profiling) of queries in DuckDB's formats |

`SET GLOBAL` sets the value that `RESET` goes back to, and `RESET GLOBAL` removes it. `RESET` of `default_order`, `default_null_order`, `default_collation`, and `immediate_transaction_mode` goes back to the default instead, as in DuckDB. Both affect only this session. `threads`, `memory_limit`, `temp_directory`, `schema`, `search_path`, and the lockdown options have one value for both.

Options about DuckDB's progress bar, caches, extensions, file format, and choice of operators are accepted and have no effect. `current_setting('threads')` reads an option as text, `duckdb_settings()` lists all of them, and `SHOW` returns one for `timezone`, `memory_limit`, `search_path`, `temp_directory`, `default_null_order`, the six lockdown options, and the logging and profiling options. `SHOW` followed by any other name describes a table. All other options are errors.

## Dynamic SQL

Spark's `IDENTIFIER(expr)` and `EXECUTE IMMEDIATE` are supported; DuckDB lacks both.

<!-- not run: changes tables, which needs a catalog -->
```sql
SET VARIABLE tbl = 'sales.orders';
INSERT INTO IDENTIFIER(getvariable('tbl')) VALUES (1, 100);
MERGE INTO IDENTIFIER($tbl || '_stage') t USING IDENTIFIER($tbl) s ON t.id = s.id WHEN MATCHED THEN DELETE;

EXECUTE IMMEDIATE 'INSERT INTO sales.orders VALUES (?, ?)' USING 2, 200;
EXECUTE IMMEDIATE 'SELECT * FROM sales.orders WHERE id = $id' USING 2 AS id;
```

- **`IDENTIFIER(expr)`**: accepted where a statement names a target table, view, or schema (`INSERT INTO`, `UPDATE`, `DELETE FROM`, `MERGE INTO`, `TRUNCATE`, `CREATE TABLE`/`VIEW`/`SCHEMA`, `DROP TABLE`/`VIEW`/`SCHEMA`, `ALTER TABLE`/`VIEW`, `COMMENT ON TABLE`/`VIEW`). In `FROM`, `JOIN`, and `USING`, it is rewritten to `query_table(expr)`. `expr` must be a constant non-null, non-empty text expression (literals, variables, scalar functions, or `PREPARE` parameters filled at `EXECUTE`; no columns, subqueries, random functions, or bare protocol `?` parameters). The string is parsed strictly as a dotted identifier, each part optionally double-quoted; trailing tokens or SQL are errors. `identifier` stays usable as an ordinary table, column, or function name (`INSERT INTO identifier (a, b) ...` and `CREATE TABLE identifier (a INT)` keep their meaning unless the parenthesized expression is unambiguously non-name). Not allowed as a target in stored bodies (triggers).
- **`EXECUTE IMMEDIATE expr [USING value [AS name], ...]`**: evaluates `expr` (constant text as above) and runs the single statement it holds, binding constant `USING` values to `?`, `$1`, or (with `AS name`) `$name`. `INTO` is not supported. `BEGIN`, `COMMIT`, `ROLLBACK`, nested `EXECUTE IMMEDIATE`, and server-refused catalog statements (`ATTACH`, `USE`, `CREATE SECRET`) are refused inside. Prepared statements named `immediate` (`EXECUTE immediate`, `EXECUTE immediate(1)`) keep working. Servers treat `EXECUTE IMMEDIATE` as a mutating statement regardless of its inner text, so it requires a writable server and the `query:mutate` scope.

## DO blocks

PostgreSQL-style `DO [LANGUAGE plpgsql] $$ ... $$ [LANGUAGE plpgsql]` blocks provide procedural control flow over statements (any dollar-quoted or single-quoted body; only `plpgsql` is supported).

```sql
DO $$
DECLARE t TEXT;
BEGIN
    FOR t IN SELECT name FROM todo LOOP
        EXECUTE format('INSERT INTO %I VALUES (1)', t);
    END LOOP;
EXCEPTION WHEN OTHERS THEN
    RAISE NOTICE 'failed: %', SQLERRM;
END $$;
```

- **Supported**: nested `[<<label>>] [DECLARE ...] BEGIN ... [EXCEPTION WHEN OTHERS THEN ...] END [label]`; `DECLARE name [CONSTANT] type [NOT NULL] [:= | = | DEFAULT expr]` and `name RECORD`; `IF`/`ELSIF`/`ELSEIF`/`ELSE`/`END IF`; `LOOP`, `WHILE`, `FOR i IN [REVERSE] a..b [BY n]`, `FOR x[, y] IN query`, `FOR r IN query` (`r.col` for declared or undeclared `RECORD`), `FOR ... IN EXECUTE expr [USING ...]`; `EXIT`/`CONTINUE [label] [WHEN cond]`; `RETURN;`; `NULL;`; `x := expr` / `x = expr`; `SELECT ... INTO [STRICT] x[, y]`; `PERFORM ...`; `EXECUTE expr [INTO [STRICT] x] [USING ...]`; `RAISE [DEBUG|LOG|INFO|WARNING|NOTICE|EXCEPTION] 'msg %' [, args]` and bare `RAISE;` in a handler; `SQLERRM` in a handler; `GET DIAGNOSTICS n = ROW_COUNT`; `FOUND`; plus `quote_ident`, `quote_literal`, `quote_nullable` and PostgreSQL `format()` (`%s`, `%I`, `%L`, `%%`, `%n$s`) in PL expressions (SQL statements keep DuckDB's `format`). Inside a `DO` block, a bare name in `IDENTIFIER(...)` matching a visible block variable resolves to that variable in every `IDENTIFIER` position (including `FROM IDENTIFIER(tbl)` and `INSERT INTO IDENTIFIER(tbl)`); without a matching variable existing rules apply, and plain `query_table(name)` keeps DuckDB's meaning.
- **Refused**: plain `SELECT` without `INTO` (use `PERFORM`), unsupported PL/pgSQL constructs (cursors, `CASE` statement, `ASSERT`, `RETURN NEXT`/`QUERY`, `FOREACH`, `WHEN` conditions other than `OTHERS`), transactions (`BEGIN`/`COMMIT`/`ROLLBACK`), nested `DO`, `EXECUTE IMMEDIATE`, `ATTACH`/`DETACH`/`USE`/`CREATE SECRET`, and `DO` inside `PREPARE`, `EXPLAIN`, triggers, or `IMPORT DATABASE`.
- **Differences from PostgreSQL**:
  - Outside an explicit transaction, each statement inside a `DO` block commits on its own; work committed before an error stays.
  - Inside `BEGIN ... COMMIT`, a `DO` block participates in the transaction, and any `EXCEPTION` clause anywhere in the block is refused before execution (no savepoints).
  - In SQL statements inside a block, a table column wins over a variable of the same name (PostgreSQL reports ambiguity).
  - `WHEN OTHERS` does not catch cancellation, execution timeouts, or memory limits.
  - `RAISE NOTICE`/`INFO`/`WARNING`/`DEBUG`/`LOG` send `NoticeResponse` over PostgreSQL wire, print to stderr in the CLI/shell, and are dropped on HTTP/Flight/MCP. `RAISE EXCEPTION` returns SQLSTATE `P0001`.

## Names

Unquoted names are lowercase, and columns match in any case. A table or view that does not exist as written is looked up in its schema again without regard to case, so `orders` finds `ORDERS` in a catalog with uppercase names. An exact match takes precedence, and several inexact ones are an error. The database may come first, and `main` is the root of `--folder`: `iceberg.main.orders`, `main.orders`, and `orders` are the same table there, unless a schema is called `main`.

## Data types

Literals, casts, arithmetic, comparisons, and result types follow DuckDB 2.0.1. Iceberg and Parquet have fewer types, so some values are stored as another type or cannot be stored:

| Type | In queries | Iceberg column (`CREATE TABLE`, CTAS) | Parquet column (`COPY`) |
|---|---|---|---|
| `BOOLEAN`, `BIGINT`, `DOUBLE`, `FLOAT` | Yes | Same type | Same type |
| `INTEGER` | Yes | Same type | Same type |
| `TINYINT`, `SMALLINT`, `UTINYINT`, `USMALLINT` | Yes | `INTEGER`, declared | Same type |
| `UINTEGER` | Yes | `BIGINT`, declared | Same type |
| `UBIGINT` | Yes | `DECIMAL(20, 0)`, declared | Same type |
| `HUGEINT` | Yes | `DECIMAL(38, 0)`, declared | `DECIMAL(38, 0)` |
| `UHUGEINT` | Yes | `VARCHAR`, declared | `VARCHAR` |
| `DECIMAL(p, s)` (precision up to 38) | Yes | Same type | Same type |
| `VARCHAR`, `BLOB`, `UUID` | Yes | Same type | Same type |
| `JSON` | Yes | `VARCHAR`, declared | `VARCHAR` |
| `ENUM(...)` | Yes | `VARCHAR`, declared | `VARCHAR` |
| `BIT` | Yes | `VARCHAR`, declared | `VARCHAR` |
| `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMPTZ`, `TIMESTAMP_NS` | Yes | Same type | Same type |
| `TIMESTAMP_S`, `TIMESTAMP_MS` (`TIMESTAMP(0)`, `TIMESTAMP(3)`) | Yes | `TIMESTAMP`, declared | `TIMESTAMP` |
| `TIME_NS` | Yes | `VARCHAR`, declared | Same type |
| `TIMETZ` | Yes | `VARCHAR`, declared | Same type, at `+00` |
| `INTERVAL` | Yes | `VARCHAR`, declared | Error |
| Lists (`INT[]`), fixed-length lists (`FLOAT[3]`), structs (`STRUCT(a INT)`), maps (`MAP(VARCHAR, INT)`) | Yes | Same type, elements as above | Same type, elements as above |
| `UNION(...)` | Yes | Struct of `_member` (which one, from 0) and the members, declared | Struct of the same, as in DuckDB |
| `VARIANT`, `GEOMETRY`, `GEOGRAPHY` | Yes | Same type | Same type |
| `BIGNUM` (alias `VARINT`) | Yes | `VARCHAR`, declared | `VARCHAR` |

Notes:
- **Declared types**: The column is read as the type in the first column, which a table property keeps. See [Types that Iceberg lacks](tables.md#types-that-iceberg-lacks).
- **Literals**: Integer literals are `INTEGER`, `BIGINT`, `HUGEINT`, or `UHUGEINT`, whichever fits first, and adopt the type of the other operand when they fit. In arithmetic, a text literal takes the type of the number beside it: `x + '12'` stays a `SMALLINT` for a `SMALLINT` `x`, but is a `DOUBLE` if the literal has a fraction or doesn't fit.
- **JSON in comparisons**: `JSON` compared with a number, a truth value, or a date or time is cast to the other type (`DOUBLE` for a `DECIMAL`), so `'5'::JSON < 300` holds. A value that can't be cast raises an error. `GREATEST` and `LEAST` compare as `JSON`.
- **Overflow**: Results outside the range of their type raise an error.
- **Parquet integers**: Parquet files keep `TINYINT` through `UBIGINT` column types when read.
- **Time zone**: The session time zone is UTC unless `SET TimeZone = 'Europe/Berlin'` changes it. It determines how `TIMESTAMPTZ` values are displayed and read, their parts, casts to and from types without a zone, and the length of days in interval arithmetic. The rules of all zones (IANA database 2026f) are built in.

## Nested types and lambdas

```sql
SELECT [1, 2, 3][2:], {'a': 1}.a, MAP {'k': 1}['k'];
SELECT [x * 2 FOR x IN [1, 2, 3] IF x > 1], list_transform([1, 2], lambda x: x + 1);
SELECT unnest([1, 2]), '[1, 2]'::INT[], '{a: 1}'::STRUCT(a INT);
```

Lists, structs, and maps can be compared, sorted, grouped, joined on, and unnested. `GROUP BY`, `DISTINCT`, and an ungrouped `max` or `min` of a struct with up to 8 scalar fields run on its fields as separate columns; other nested keys are serialized per row. Subqueries inside lambda expressions are not supported.

As in DuckDB 2.0.1, the deprecated arrow syntax, `list_transform(l, x -> x + 1)` or `list_reduce(l, (a, b) -> a + b)`, needs `SET lambda_syntax = 'ENABLE_SINGLE_ARROW'`. In the lambda argument of a list function and in `COLUMNS(...)`, `->` always introduces a lambda; everywhere else, including inside the lambda body, it extracts from JSON: `list_transform(l, x -> (x -> 'a'))`.

As an extension over DuckDB 2.0.1, scalar macros can be used wherever a lambda is taken (`list_transform`, `list_filter`, `list_reduce`, their aliases, `COLUMNS`, and `invoke`):

- **Named macro**: passing a bare or qualified scalar macro name (`list_transform([1, 2], inc)`) stands for a lambda over its parameters without defaults (defaults are kept; overloaded macros pick the fitting overload with fewest parameters). Built-in function names (`upper`) and table macros are not accepted.
- **Macro returning a lambda**: `CREATE MACRO adder(n) AS (lambda x: x + n)` (with or without parentheses, or `x -> ...` when the caller's `lambda_syntax` allows arrows) expands hygienically in lambda positions (`list_transform([1, 2], adder(x))`) and fails elsewhere. `CASE` choosing among lambdas is not supported. Arguments are substituted into the expanded lambda body just as in ordinary macros (`adder(random())` evaluates `random()` per element; `adder((SELECT ...))` fails as a subquery in a lambda).

## Row pattern matching

`MATCH_RECOGNIZE` (SQL:2016) matches a regular expression over ordered rows. This query finds V-shaped price movements:

```sql
SELECT * FROM ticks MATCH_RECOGNIZE (
  PARTITION BY symbol ORDER BY ts
  MEASURES first(ts) AS start_ts, last(down.price) AS low, last(up.price) AS high, count(*) AS n
  ONE ROW PER MATCH
  AFTER MATCH SKIP PAST LAST ROW
  PATTERN (top down+ up+)
  DEFINE down AS price < PREV(price), up AS price > PREV(price)
);
```

| Clause | Supported syntax |
|---|---|
| `PATTERN` | Concatenation, `a \| b`, grouping, `*`, `+`, `?`, `{n}`, `{n,}`, `{,m}`, `{n,m}`, reluctant quantifiers (`*?`), anchors (`^`, `$`), `PERMUTE(a, b)`, exclusion (`{- a -}`) |
| `DEFINE`, `MEASURES` | `a.x`, `PREV`, `NEXT`, `FIRST`, `LAST`, `CLASSIFIER()`, `MATCH_NUMBER()`, `RUNNING`, aggregates |
| `MEASURES` only | `FINAL` and aggregates such as `median` and `list` |
| Output | `ONE ROW PER MATCH` (default), `ALL ROWS PER MATCH` with `SHOW EMPTY MATCHES` (default), `OMIT EMPTY MATCHES`, or `WITH UNMATCHED ROWS` |
| `AFTER MATCH SKIP` | `PAST LAST ROW` (default), `TO NEXT ROW`, `TO FIRST a`, `TO LAST a` |
| `SUBSET` | `u = (a, b)` |

Notes:
- Variables without a `DEFINE` condition match any row.
- `MEASURES` expressions require `AS`.
- Patterns are limited to 64 variables, and `PERMUTE` to 7 elements.
- Subqueries in `DEFINE` are not supported.

### Row patterns in window functions

A window with a `PATTERN` limits its frame to the match that begins at the current row:

```sql
SELECT ts, price, count(*) OVER w AS n, last_value(price) OVER w AS last_price, low OVER w
FROM ticks
WINDOW w AS (
  PARTITION BY symbol ORDER BY ts
  MEASURES last(down.price) AS low
  ROWS BETWEEN CURRENT ROW AND UNBOUNDED FOLLOWING
  AFTER MATCH SKIP PAST LAST ROW
  PATTERN (top down+ up+)
  DEFINE down AS price < PREV(price), up AS price > PREV(price)
);
```

| Topic | Behavior |
|---|---|
| Frame | `ROWS BETWEEN CURRENT ROW AND` `UNBOUNDED FOLLOWING`, `n FOLLOWING` or `CURRENT ROW`. A match has to fit in the frame |
| Rows without a match | Empty frame: `count` is 0, other aggregates, `first_value`, `last_value`, `nth_value` and measures are `NULL`. The same goes for rows skipped by an earlier match |
| Measures | `name OVER w` |
| Ranking functions, `lag`, `lead` | Ignore the frame and the pattern |
| `PREV`, `NEXT` | Reach any row of the partition, as in PostgreSQL's proposed patch. In Trino they stop at the frame |
| Unsupported | `SEEK`, `MATCH_NUMBER()`, `^`, `$`, `{- a -}`, and aggregates such as `median` and `list` |

A quantifier stops after an iteration that matches no rows, so `(a? | b)*` stops at the first `b`.

See the [`MATCH_RECOGNIZE` research](research/match-recognize.md) for the algorithm and benchmarks.

## Triggers

```sql
CREATE TRIGGER trg_audit
  AFTER UPDATE ON target
  REFERENCING OLD TABLE AS o NEW TABLE AS n
  FOR EACH STATEMENT
  INSERT INTO audit SELECT n.id, o.val, n.val FROM o JOIN n ON o.id = n.id;

CREATE TRIGGER trg_log
  AFTER INSERT ON items
  FOR EACH ROW
  INSERT INTO log VALUES (NEW.id);

DROP TRIGGER IF EXISTS trg_audit ON target;
SELECT trigger_name, table_name, action_timing, event_manipulation, for_each FROM duckdb_triggers();
```

- **Only iceblood fires triggers**: Iceberg has no triggers, so iceblood keeps them in table properties (`iceblood.trigger.<name>`). Spark, Trino, DuckDB, and every other engine that writes to the table ignore them, and so do iceblood versions without triggers. If other engines write to a table, don't rely on its triggers for audit logs or derived tables: use [`table_changes`](tables.md#time-travel-and-branching), which sees the commits of every engine. Compaction and other [maintenance](maintenance.md) don't fire triggers.
- **When they fire**: Once for each `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE` (as `DELETE`), and `COPY ... FROM`, also if no row changes. Several triggers for the same event fire in the order of their names. `BEFORE` triggers can't change or skip rows. `UPDATE OF a, b` fires if the statement sets one of the columns, whether or not the value changes, and follows `RENAME COLUMN`.
- **Transition tables**: `REFERENCING OLD TABLE [AS] <alias>` (`UPDATE`, `DELETE`) and `NEW TABLE [AS] <alias>` (`INSERT`, `UPDATE`) name the changed rows in `AFTER ... FOR EACH STATEMENT` triggers. The rows are kept in memory.
- **`FOR EACH ROW`**: For `AFTER INSERT` with `NEW.<column>` and `AFTER DELETE` with `OLD.<column>`. The body is an `INSERT` or `DELETE` and runs as one statement over all changed rows, so it makes one commit and fires the triggers of the table it writes to once, or not at all if no row changed. DuckDB fires those once per row if they have transition tables, and otherwise once, even if no row changed. A table can't have `FOR EACH ROW` and `FOR EACH STATEMENT` triggers for the same event.
- **Body**: One `INSERT`, `UPDATE`, `DELETE`, or `MERGE`, checked against its tables at `CREATE TRIGGER`. It can use temporary tables and tables in the same database, but no files and no other databases. It runs with the credentials of the session that changes the table, and unqualified names resolve in that session's current schema: qualify them if the table is written from several schemas.
- **Errors and transactions**: An error in a trigger undoes the whole statement, and `ROLLBACK` undoes trigger writes and trigger DDL. A trigger that writes to another table makes the statement change two tables, so it needs what [a transaction over several tables](tables.md#transactions) needs. With `--folder`, where nothing can change two tables at once, the tables are committed one after another: if a later one fails, because another writer changed it, say, the error (`08007`) names the tables that are changed already. Triggers can fire each other up to 32 levels deep.
- **Dropped tables**: `DROP TABLE` and `CREATE OR REPLACE TABLE` drop the table's triggers. Dropping or renaming a table that a body names is not refused, unlike in DuckDB: statements that fire the trigger then fail until it is dropped.
- **Upserts and `MERGE`**: `INSERT ... ON CONFLICT` and `INSERT OR REPLACE` fire `INSERT` triggers only, as in DuckDB. `DO UPDATE` and `OR REPLACE` are refused if the table has `UPDATE` or `DELETE` triggers, or ones that read the new rows. `MERGE INTO` a table with triggers is refused.
- **Not supported**: `INSTEAD OF`, `BEFORE ... FOR EACH ROW`, `UPDATE ... FOR EACH ROW`, `WHEN`, and temporary triggers.
- **Introspection**: `duckdb_triggers()` lists the triggers with the statement that created them.

## Differences from DuckDB

What a DuckDB user may notice. See [Functions](functions.md#intentional-differences-from-duckdb) for single functions.

### From Iceberg and Parquet

- **`CREATE TYPE`**: Lasts for the session. A column of an `ENUM` type keeps the names itself.
- **`HUGEINT` in files**: `COPY` writes `DECIMAL(38, 0)`, where DuckDB writes `DOUBLE` to Parquet. Values with more than 38 digits raise an error.
- **Errors in pruned rows**: Files, row groups, and rows that a filter, a top-N query, `MIN`, or `MAX` rules out are not evaluated, so an expression that would fail for them raises no error.
- **`MERGE`**: Raises an error if several source rows match one target row. DuckDB takes one of them.

### Different results

- **Time zone**: The default is UTC, where DuckDB takes the system's zone.
- **`COMMIT` after an error**: Fails and rolls the transaction back. DuckDB rolls back without an error.
- **`DECIMAL` of mixed scale**: `CASE`, `COALESCE`, and `UNION` keep every decimal place, and a value that then needs more than 38 digits raises an error. DuckDB lowers the scale and rounds.
- **`BIGNUM`**: `*`, `//`, `%`, `abs`, and `trunc` are exact and return `BIGNUM`. DuckDB computes them as `DOUBLE`.
- **`lag` and `lead` with `IGNORE NULLS` and their own `ORDER BY`**: The position and the offset count only rows with a value. DuckDB counts the position among all rows.
- **`SYSTEM` samples**: Draw single rows, where DuckDB draws blocks of 2,048.

### Accepted here, refused by DuckDB

- `VARCHAR` constants with a cast (`'2'::VARCHAR`) beside other types in comparisons, `CASE`, and `COALESCE`
- `DECIMAL` sums and products past 38 digits that fit in 128 bits, and products with a scale above 38, as `DOUBLE`
- Casts between `BIGNUM` and `DECIMAL`, `FLOAT`, `BOOLEAN`, and `BLOB`
- `TIMESTAMP_NS` compared with a `TIMESTAMP` outside of its range
- Named scalar macros (`list_transform(l, inc)`) and macros returning lambdas (`CREATE MACRO adder(n) AS (lambda x: x + n)`) in lambda positions

## Unsupported SQL features

Ordered by expected usage. `tests/syntax` covers every form in DuckDB's documentation.

- `FOREIGN KEY` and `REFERENCES`. [`PRIMARY KEY`, `UNIQUE`, and `CHECK`](tables.md#constraints) are enforced on iceblood's own writes
- `STORED` generated columns, and `ADD COLUMN` of a generated one. [Virtual ones](tables.md#generated-columns) work
- Fixed-length lists inside structs and maps, or more than three lists deep, as column types in `CREATE TABLE`
- In recursive CTEs with `USING KEY`: `ORDER BY` and `LIMIT`, and `FILTER`, `DISTINCT` or `ORDER BY` in the aggregates of the key list.
- `SAVEPOINT`
- Subqueries in the condition of an `ASOF` join
- Subqueries inside lambdas

### Query limits

A query that exceeds one of these fails with an error that names the limit.

| Limit | Value |
|---|---|
| Expressions after view expansion | 3,000,000 |
| Expressions from macros and variables, per statement | 1,000,000 |
| Expressions from lateral aliases, `COLUMNS`, and macros, per select list | 500,000 |
| Terms in an `AND` or `OR` chain | 10,000 (`IN` lists can be longer) |
| Other chained binary operators | 1,000 |
| Expression and subquery nesting | 200 levels; `CASE` and some other forms count as two |
| Plan depth, with CTEs and views inlined | About 500 operators other than projections |
| Chained CTEs that each aggregate, sort, or join | About 80 to 120 |
| Nested list and struct levels | 60 |
| String or list made by a function or aggregate | 512 MB |
| Width or precision in `format` and `printf` | 1,000,000 |
| `range` and `generate_series` | 50 million elements as a list, 200 billion rows in `FROM` |

## `VARIANT`

The `VARIANT` type stores arbitrary semi-structured values using the Parquet/Iceberg Variant binary encoding.

### Constructing and querying variants

- **Create**: cast any value (`{'a': 1}::VARIANT`) or parse JSON (`'{"a": 1}'::JSON::VARIANT`, `parse_json(...)`).
- **Extract**: access object fields (`v.a.b`, `v['a']` — case-sensitive) and 1-based array elements (`v[1]`). Missing fields or out-of-bounds indices evaluate to `NULL`.
- **Cast back**: cast extracted values to concrete SQL types (`v.a::BIGINT`, `v.l::VARCHAR[]`), or serialize to JSON (`v::JSON`, `to_json(v)`).
- **Types without a variant encoding**: `BIT`, `INTERVAL`, `TIMETZ`, `TIME_NS` and `UHUGEINT` past the range of `HUGEINT` are stored as text, and cast back from it. A number that is read from such a `BIT` is that of its digits: `'101'::BIT::VARIANT::BIGINT` is 101, where DuckDB gives 5. Numbers in a `VARIANT` can't become a `BIT`, since it doesn't keep how wide their type was.
- **Time zones**: a `TIMESTAMPTZ` in a variant casts to `TIMESTAMP`, `DATE`, `TIME` and `VARCHAR` by the session's `timezone`, as it does outside.
- **Functions**: `variant_extract`, `variant_extract_string`, `variant_exists`, `variant_contains`, `variant_keys`, `variant_array_length`, `variant_type`, `variant_typeof`.

### Comparison, ordering, and coercion

- Variants of different underlying types are never equal.
- Ordering groups values by type in this order: booleans, integers and decimals, doubles, strings, binary, UUIDs, timestamps, times, arrays, objects.
- `GROUP BY` and `DISTINCT` normalize equal values to their canonical shortest representation (for example, `1.50` becomes `1.5`).
- In binary arithmetic with a typed number, a variant is coerced to that number's type; `sum()` coerces variants to integers (matching DuckDB). Use explicit casts when specific types are required.

### Storage, shredding, and Arrow

- **Reading**: Supported in Parquet, ORC, and Avro, including inside structs, lists, and maps. Shredded variant columns are reconstructed across heterogeneous file schemas. Field-only projections (`v.a`, `v.b.c::DATE`, `v.l[1].x`) read only the relevant shredded sub-columns, and predicates on shredded fields prune files and row groups using column min/max bounds.
- **Writing & Spark interop**: Variant shredding is controlled by the table property `write.parquet.shred-variants = 'true'` (off by default in Iceberg). When creating a table with a `VARIANT` column, `CREATE TABLE` automatically sets `write.parquet.shred-variants = 'true'` (unless overridden) for fast field projections, and sets `read.parquet.vectorization.enabled = 'false'` so Spark (Iceberg 1.12's vectorized reader currently fails on files containing shredded variants) can still read the table. If Spark is the primary reader, set `write.parquet.shred-variants = 'false'` instead.
- **Shredding layout**: When enabled, top-level `VARIANT` columns are shredded per insert: any object field present in at least 10% of rows is promoted to a typed sub-column using its dominant type (up to 300 shredded columns), with min/max bounds written to Parquet and (when all values match the shredded type) Iceberg manifests. Mixed integer widths in a shredded field are widened to the largest integer type present. Variants nested inside lists or structs are written unshredded.
- **Arrow**: Exposed as the `arrow.parquet.variant` extension type (a struct of `metadata` and `value` binary fields).

## `GEOMETRY` and `GEOGRAPHY`

`GEOMETRY` and `GEOGRAPHY` columns store Well-Known Binary (WKB) geometries.

- **Formatting & casts**: Printed as Well-Known Text (`POINT (1 2)`), castable to and from WKT (`VARCHAR`) and WKB (`BLOB`), and comparable/sortable/groupable/joinable by WKB bytes (matching DuckDB).
- **DDL**: `GEOMETRY`, `GEOMETRY('EPSG:3857')`, `GEOGRAPHY`, and `GEOGRAPHY('OGC:CRS84', 'karney')` (specifying the CRS and edge interpolation algorithm). When omitted, the default CRS is Iceberg's default (longitude/latitude, `OGC:CRS84`).
- **Functions & operators**: `st_astext`, `st_aswkb`, `st_asgeojson`, `st_geomfromtext`, `st_geomfromwkb`, `st_geomfromgeojson`, `st_point`, `st_x`–`st_m`, `st_xmin`–`st_mmax`, `st_geometrytype`, `st_crs`, `st_setcrs`, `vertex_extract`, `st_makeenvelope`, bounding-box intersection `&&` (`st_intersects_extent`), and the planar predicates `st_intersects`, `st_contains`, `st_within` and `st_dwithin`.
- **Pruning**: Parquet footers and Iceberg manifests record bounding boxes for `GEOMETRY` columns (and for point-only `GEOGRAPHY` columns, since spherical edges can extend outside endpoint bounding boxes). `&&` and the planar predicates with a constant geometry (and distance), and comparisons of `st_x`, `st_y`, `st_xmin`, `st_xmax`, `st_ymin` and `st_ymax` with constants prune files and row groups by them, and row groups of GeoParquet files by their [covering columns](parquet.md). A comparison `st_x(g) > c` or `st_y(g) > c` prunes only beside an upper limit on the same coordinate, since `NaN` is above all numbers. A box over the antimeridian (`xmin > xmax`) prunes by `y` only.
- **Arrow**: Exposed as GeoArrow `geoarrow.wkb` with CRS metadata.
- **Limitation**: Geometric computations (such as distance, area or buffer), the other topological predicates, and predicates on `GEOGRAPHY` are not implemented.
