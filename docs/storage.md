# Storage and catalogs

A catalog maps table names to metadata files and commits writes atomically. Use one if other engines write to the tables. A REST catalog can also issue short-lived storage credentials for each table, so that clients don't hold storage keys; an [SQL catalog](#iceberg-sql-catalogs-postgresql) needs only a PostgreSQL database. Without a catalog, [`--folder`](#table-name-resolution-and---folder-mode) reads and writes tables directly in a directory or bucket.

## Iceberg REST catalogs

### Configuring catalogs with `init.sql` and `ATTACH`

iceblood uses DuckDB-compatible `CREATE SECRET`, `ATTACH`, `DETACH`, and `USE` statements to manage one or more Iceberg REST catalogs.

Put your catalog definitions in `~/.iceblood/init.sql` (executed automatically by both the CLI and `iceblood serve`):

```sql
CREATE SECRET (
    TYPE iceberg,
    CLIENT_ID 'your-client-id',
    CLIENT_SECRET 'your-client-secret'
);

ATTACH 'sales' AS prod (
    TYPE iceberg,
    URI 'https://catalog.example.com/api/catalog',
    DEFAULT_SCHEMA 'shop'
);

ATTACH 'sandbox' AS dev (
    TYPE iceberg,
    URI 'https://dev-catalog.example.com/api/catalog',
    TOKEN getenv('DEV_CATALOG_TOKEN')
);

USE prod.shop;
```

- **Override or skip `init.sql`**: Pass `--init PATH` (or set `ICEBLOOD_INIT=PATH`) to load a different file, or `--no-init` to skip startup files. Only `ATTACH`, `DETACH`, `USE`, `CREATE SECRET`, [session state](sql.md#session-state) (`SET`, `CREATE MACRO`, `PREPARE`), and `DROP SECRET` statements are permitted in `init.sql`.
- **Inline session setup**: In the CLI (not the HTTP server), you can also run `ATTACH`, `CREATE SECRET`, and `USE` inline in a semicolon-separated statement list.
- **Expressions**: The values in `ATTACH`, `CREATE SECRET`, and `SET` can be expressions over literals and [variables](sql.md#session-state), as in `ATTACH getvariable('warehouse') || '_dev' AS dev (...)`. They are computed without running a query, so subqueries and `random()` fail.
- **Lazy connections**: Attached catalogs are not contacted until a query references them.
- **Keep keys out of the file**: Use `getenv('VAR')` for client secrets, tokens, and storage keys. If a key has to be in `init.sql`, restrict its file permissions to your user. Errors, plans, and logs never show the values in a secret.
- **Inspecting catalogs**: Run `SHOW DATABASES` to list attached catalogs and `SHOW SCHEMAS [FROM catalog]` to list namespaces.

#### `ATTACH` and `CREATE SECRET` options

Secrets for a REST catalog use `TYPE iceberg`, those for an [SQL catalog](#iceberg-sql-catalogs-postgresql) `TYPE postgres`; for `TYPE s3`, `r2`, `gcs`, `azure`, and `http`, see [Storage secrets](#storage-secrets). Named secrets can be referenced via `SECRET 'name'`; if a single or unnamed `TYPE iceberg` secret exists and `ATTACH` specifies no inline auth options, it is applied automatically.

| Option | Description |
|---|---|
| `TYPE` | `'iceberg'`, `'iceblood'` for a [server](#attached-iceblood-servers), `'adbc'` for [another database](adbc.md), or [another table format](#other-table-formats). Those have options of their own |
| `URI` (`ENDPOINT`) | Catalog base URL up to (not including) `/v1` (`https://` is prepended if omitted; `ENDPOINT` is supported for pre-DuckDB 2.0 compatibility) |
| `CLIENT_ID`, `CLIENT_SECRET` | OAuth2 client credentials |
| `TOKEN` | Static bearer token (supports `getenv('VAR')`) |
| `OAUTH2_SERVER_URI` | Custom OAuth2 token endpoint |
| `OAUTH2_SCOPE` | OAuth2 scope (default: `'catalog'`) |
| `OAUTH2_GRANT_TYPE` | Only `'client_credentials'` is supported |
| `AUTHORIZATION_TYPE` | `'oauth2'`, `'sigv4'`, or `'none'` |
| `ENDPOINT_TYPE` | `'glue'` (AWS Glue Iceberg REST endpoint) or `'s3_tables'` (AWS S3 Tables; pass the table bucket ARN as the `ATTACH` path). Cannot be combined with `URI` |
| `DEFAULT_REGION`, `SIGV4_REGION` | AWS region for SigV4 signing (falls back to `AWS_REGION` / `AWS_DEFAULT_REGION` for Glue) |
| `SIGV4_SERVICE` | Override SigV4 service name (`glue` or `s3tables`) |
| `ACCESS_DELEGATION_MODE` | `'vended_credentials'` (default) or `'none'` |
| `DEFAULT_SCHEMA` | Default namespace when this catalog is active |
| `EXTRA_HTTP_HEADERS` | Additional headers as `MAP {'Header': 'Value'}` or `{'Header': 'Value'}` |
| `STAGE_CREATE_TABLES` | `true` or `false` — whether to stage table creation |
| `PURGE_REQUESTED` | `true` or `false` — whether `DROP TABLE` requests file purge |
| `READ_ONLY` | Refuse every statement that would change the catalog |
| `ALLOW_LOCAL_FILES` | `true` or `false` (default) — whether the catalog's tables may reference local files. Always allowed for a catalog on a loopback address |
| `SECRET` | Name of a `CREATE SECRET` entry to inherit settings from. For Glue and S3 Tables this can be a `TYPE s3` secret, whose keys then sign the requests |

With `READ_ONLY`, queries still work, as do maintenance procedures that only read and those called with `dry_run => true`. Any other statement that targets a table, view, or namespace of the catalog is refused before it reads or writes anything. Statements outside the catalog are refused as well if they target files of its tables: `COPY ... TO`, `register_table`, `write.*.path` properties, `expire_snapshots`, `remove_orphan_files` and a purging `DROP TABLE`. `READ_ONLY` is a client-side guard, not access control; enforce read-only access with credentials.

> [!NOTE]
> Before `register_table`, `expire_snapshots`, `remove_orphan_files` or a purging `DROP TABLE` in another catalog, every table of each `READ_ONLY` catalog is loaded to compare locations, at most once a minute per session. If that fails, the statement does too; `DETACH` the catalog to skip the check. `COPY ... TO` and path properties do this only if a parent directory of the target contains Iceberg metadata in `metadata/`. Tables of a remote catalog are never assumed to be on local disk without `ALLOW_LOCAL_FILES`.

#### DuckDB Iceberg documentation compatibility

Statements from DuckDB's Iceberg catalog guides generally run unchanged, with three notes:
- `INSTALL` and `LOAD` for DuckDB's Iceberg and storage extensions are accepted as no-ops (all functionality is built in).
- Secrets last for the session, so `CREATE PERSISTENT SECRET` is refused; `init.sql` recreates them each time. A few storage settings are missing (see [Storage secrets](#storage-secrets)).
- DuckDB-internal settings (such as `SUPPORT_NESTED_NAMESPACES` or `MAX_TABLE_STALENESS`) are ignored; unsupported settings fail with an error that gives their position.

### Catalog examples

Each example goes into `init.sql`. The path of `ATTACH` is the catalog's warehouse, whose meaning differs between catalogs:

| Catalog | `ATTACH` path | Sign-in | Tested with iceblood |
|---|---|---|---|
| [Apache Polaris](#apache-polaris-and-snowflake) | Catalog name | OAuth2 | Reads and writes against 1.7.0 |
| [Snowflake Horizon](#apache-polaris-and-snowflake) | Database name, in uppercase | Programmatic access token | No |
| [Lakekeeper](#lakekeeper) | Warehouse name | OAuth2, or none | Reads and writes |
| [AWS Glue](#aws-glue-and-s3-tables) | AWS account ID | AWS credentials | No |
| [Amazon S3 Tables](#aws-glue-and-s3-tables) | Table bucket ARN | AWS credentials | Reads against the live service |
| [Cloudflare R2 Data Catalog](#cloudflare-r2-data-catalog) | Warehouse name shown by Cloudflare | API token | No |
| [Databricks Unity Catalog](#databricks-unity-catalog) | Unity catalog name | OAuth2 or personal access token | No |
| [Google BigLake](#google-biglake) | `gs://bucket` | Google access token | No |

#### Apache Polaris and Snowflake

Polaris grants a session no privileges unless the scope names a principal role:

```sql
CREATE SECRET polaris (
    TYPE iceberg,
    CLIENT_ID getenv('POLARIS_CLIENT_ID'),
    CLIENT_SECRET getenv('POLARIS_CLIENT_SECRET'),
    OAUTH2_SCOPE 'PRINCIPAL_ROLE:ALL'
);
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://polaris.example.com/api/catalog', SECRET 'polaris');
```

Snowflake's Horizon Catalog serves Snowflake-managed Iceberg tables with the same API. The secret is a programmatic access token, without a client ID, and the scope names a Snowflake role:

```sql
CREATE SECRET snowflake (TYPE iceberg, CLIENT_SECRET getenv('SNOWFLAKE_PAT'), OAUTH2_SCOPE 'session:role:DATA_ENGINEER');
ATTACH 'SALES' AS snow (TYPE iceberg, URI 'https://myorg-account.snowflakecomputing.com/polaris/api/catalog', SECRET 'snowflake');
```

Names created without quotes are uppercase there and match in any case: `FROM snow.sales.orders` reads `SALES.ORDERS`. Horizon answers 403 to every request for views, so its namespaces list tables only.

#### Lakekeeper

Lakekeeper doesn't issue tokens itself, so `OAUTH2_SERVER_URI` is the token endpoint of its identity provider:

```sql
CREATE SECRET lakekeeper (
    TYPE iceberg,
    CLIENT_ID getenv('LAKEKEEPER_CLIENT_ID'),
    CLIENT_SECRET getenv('LAKEKEEPER_CLIENT_SECRET'),
    OAUTH2_SERVER_URI 'https://auth.example.com/realms/iceberg/protocol/openid-connect/token',
    OAUTH2_SCOPE 'lakekeeper'
);
ATTACH 'lake' AS lk (TYPE iceberg, URI 'https://lakekeeper.example.com/catalog', SECRET 'lakekeeper');
```

Without authentication, omit the secret: `ATTACH 'lake' AS lk (TYPE iceberg, URI 'http://localhost:8181/catalog', AUTHORIZATION_TYPE 'none')`.

#### AWS Glue and S3 Tables

Requests are signed with the [AWS credential chain](#aws-credentials), or with the keys of a `TYPE s3` secret:

```sql
ATTACH '123456789012' AS glue_cat (TYPE iceberg, ENDPOINT_TYPE 'glue', DEFAULT_REGION 'us-east-1');
ATTACH 'arn:aws:s3tables:us-east-1:123456789012:bucket/analytics' AS s3t (TYPE iceberg, ENDPOINT_TYPE 's3_tables');
```

Reads from S3 Tables need `s3tables:GetTableMetadataLocation` and `s3tables:GetTableData`. Whether a table has changed since an earlier query is asked with [`GetTableMetadataLocation`](https://docs.aws.amazon.com/AmazonS3/latest/API/API_s3Buckets_GetTableMetadataLocation.html), and only the ends of a new metadata file are read, which is faster than loading the table again. If that call is refused, the session goes on with loads from the catalog.

#### Cloudflare R2 Data Catalog

Cloudflare shows the warehouse name and the catalog URI in the bucket's settings, once its data catalog is enabled. The API token needs permissions for both R2 storage and the data catalog; "Admin Read only" covers both for reading:

```sql
CREATE SECRET r2_catalog (TYPE iceberg, TOKEN getenv('R2_TOKEN'));
ATTACH 'warehouse-name' AS r2_cat (TYPE iceberg, URI 'https://catalog-uri.example.com', SECRET 'r2_catalog');
```

#### Databricks Unity Catalog

External data access must be enabled on the metastore, and the service principal needs `EXTERNAL USE SCHEMA` on the schema. Delta tables are read-only and must have Iceberg reads enabled:

```sql
CREATE SECRET databricks (
    TYPE iceberg,
    CLIENT_ID getenv('DATABRICKS_CLIENT_ID'),
    CLIENT_SECRET getenv('DATABRICKS_CLIENT_SECRET'),
    OAUTH2_SERVER_URI 'https://my-workspace.cloud.databricks.com/oidc/v1/token',
    OAUTH2_SCOPE 'all-apis'
);
ATTACH 'main' AS unity (
    TYPE iceberg,
    URI 'https://my-workspace.cloud.databricks.com/api/2.1/unity-catalog/iceberg-rest',
    SECRET 'databricks'
);
```

For a personal access token, use `CREATE SECRET databricks (TYPE iceberg, TOKEN getenv('DATABRICKS_TOKEN'))`.

#### Google BigLake

The token of `gcloud auth print-access-token` expires after about an hour and isn't renewed by iceblood:

```sql
CREATE SECRET biglake (TYPE iceberg, TOKEN getenv('GOOGLE_TOKEN'));
ATTACH 'gs://my-bucket' AS biglake_cat (
    TYPE iceberg,
    URI 'https://biglake.googleapis.com/iceberg/v1/restcatalog',
    EXTRA_HTTP_HEADERS MAP {'x-goog-user-project': 'my-project'},
    SECRET 'biglake'
);
```

### Checking a connection

`ATTACH` doesn't contact the catalog. These statements test one step each:

```sh
iceblood "SHOW DATABASES"                               # init.sql was read; contacts nobody
iceblood "SHOW SCHEMAS FROM prod"                       # sign-in, warehouse, and namespaces
iceblood "SHOW TABLES FROM prod.shop"                   # tables of a namespace
iceblood "SELECT * FROM prod.shop.orders LIMIT 1"       # storage credentials
```

| Failure | Cause |
|---|---|
| `.../v1/oauth/tokens: status 401` | Client ID, secret, or `OAUTH2_SCOPE` |
| `.../v1/config?...: status 400` or `404` | Unknown warehouse: the path of `ATTACH` |
| `.../v1/config: can't connect` | Host or port of `URI`, or a proxy |
| Schemas are listed, but the query fails with `status 403` from the object store | The catalog doesn't vend credentials: create a [storage secret](#storage-secrets) |

### Configuring a catalog with environment variables

For single-catalog workflows or CI scripts, you can configure a catalog using environment variables instead of `init.sql`:

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret   # or ICEBERG_CATALOG_TOKEN
iceblood "SELECT count(*) FROM sales.lineitem"
iceblood tables
```

| Environment variable | Description |
|---|---|
| `ICEBERG_CATALOG_URI` | Catalog REST endpoint URL, or a [PostgreSQL address](#iceberg-sql-catalogs-postgresql) (attaches a catalog named `iceberg` and sets it active) |
| `ICEBERG_CATALOG_WAREHOUSE` | Warehouse identifier passed to the catalog. For PostgreSQL, where new tables go |
| `ICEBERG_CATALOG_NAME` | For PostgreSQL, the `catalog_name` in its tables (default: `iceberg`) |
| `ICEBERG_CATALOG_TOKEN` | Bearer token |
| `ICEBERG_CATALOG_CREDENTIAL` | OAuth2 credentials (`client_id:client_secret`) |
| `ICEBERG_CATALOG_OAUTH2_SERVER_URI` | Custom OAuth2 token endpoint |
| `ICEBERG_CATALOG_SCOPE` | OAuth2 scope (default: `catalog`) |
| `ICEBERG_CATALOG_AWS_SERVICE` | Set to `glue` or `s3tables` for SigV4-authenticated AWS catalogs |
| `ICEBERG_CATALOG_AWS_REGION` | Override `AWS_REGION` for catalog SigV4 signing |

### Credential vending and remote signing

- **Vended credentials**: Temporary S3, GCS, or Azure credentials returned by the catalog are scoped to that table's objects and automatically refreshed before expiration.
- **Remote signing**: If a catalog does not vend storage credentials but supports remote signing, iceblood signs storage requests through the catalog (at the cost of an extra round trip per request).
- **Several catalogs**: Vended credentials and endpoints apply only to tables of the catalog that issued them, even if the credential's prefix covers a whole bucket. If two attached catalogs place a table at the same location with different endpoints or signers, reads fail; detach one, or create a secret whose `SCOPE` is longer than the table's location. Caches are keyed by catalog.
- **Explicit paths**: `COPY ... TO`, direct file scans, and `--folder` use user-configured credentials. If none match, reads of files under an attached catalog's table fall back to its vended credentials; writes never do.
- **User credentials with a catalog endpoint**: If a catalog returns an endpoint (`s3.endpoint`) without credentials, requests to it are signed with your S3 keys. SigV4 doesn't transmit the secret key, but it does expose the signature and session token, so the endpoint must be `https://` or loopback, or be set explicitly in `AWS_ENDPOINT_URL` or a secret's `ENDPOINT`. Google and Azure credentials are bearer tokens or reusable signatures and are never sent to an endpoint supplied only by a catalog.
- **Signer and refresh hosts**: A catalog may delegate request signing, credential refresh, or its API to another host, which then receives the catalog token. For an `https://` catalog, that host must use `https://` too, loopback included.
- **Compatibility testing**: Tested against **Apache Polaris** and **Lakekeeper** (with and without OAuth, vended credentials, and remote signing), with results verified against DuckDB.

## Iceberg SQL catalogs (PostgreSQL)

An Iceberg SQL catalog is two tables in a database, `iceberg_tables` and `iceberg_namespace_properties`, with a row for each table that holds the location of its current metadata file. iceblood connects to PostgreSQL directly and uses the schema of PyIceberg's `SqlCatalog` and Iceberg Java's `JdbcCatalog` (Spark, Flink, Trino), so all of them can read and write the same tables, without a catalog service.

```sql
CREATE SECRET lake_db (
    TYPE postgres,
    HOST 'db.example.com',
    DATABASE 'catalog',
    USER 'lake',
    PASSWORD getenv('LAKE_DB_PASSWORD'),
    SSLMODE 'verify-full'
);

ATTACH 's3://bucket/warehouse' AS lake (TYPE iceberg, SECRET lake_db, CATALOG_NAME 'prod');
CREATE TABLE lake.shop.orders AS SELECT 1 AS id;
```

The `ATTACH` path is where new tables and views go: `<path>/<namespace>/<table>-<uuid>`, or `<location>/<table>-<uuid>` if the namespace has the property `location`. It is a URL or an absolute path, and can be `''` for a catalog that gets no new tables. The UUID gives every table a directory of its own, also after another one of its name was renamed or dropped; `WITH (location = '...')` names one without it. The catalog can't vend storage credentials: use [storage secrets](#storage-secrets) or the environment.

| Option | Description |
|---|---|
| `URI` | `postgresql://user:password@host:port/database?sslmode=...`. The forms of other clients work too: `postgres://`, `postgresql+psycopg2://`, and `jdbc:postgresql://` with `user` and `password` as parameters. Special characters in a password are percent-encoded |
| `CATALOG_NAME` | Value of the column `catalog_name`: the first argument of `SqlCatalog(...)`, or the name in `spark.sql.catalog.<name>` (default: the name after `AS`) |
| `SECRET` | A secret of `TYPE postgres`. Without this option, the unnamed or only such secret is used if it doesn't contradict the host, port, database, and user of `URI` |
| `DEFAULT_SCHEMA`, `READ_ONLY`, `ALLOW_LOCAL_FILES` | As for [REST catalogs](#attach-and-create-secret-options) |

`CREATE SECRET (TYPE postgres, ...)` takes `HOST`, `HOSTADDR`, `PORT`, `DATABASE`, `USER`, `PASSWORD`, `SSLMODE`, `SSLROOTCERT`, `CONNECT_TIMEOUT`, and `OPTIONS` (such as `'-c search_path=iceberg'`). What neither `URI` nor the secret says comes from `PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, `PGSSLMODE`, and `PGSSLROOTCERT`. [Environment variables](#configuring-a-catalog-with-environment-variables) work as well: a PostgreSQL address in `ICEBERG_CATALOG_URI`, and `ICEBERG_CATALOG_NAME` for `CATALOG_NAME` (default: `iceberg`).

- **Connection**: SCRAM-SHA-256, MD5, and cleartext password logins, over TLS 1.3. `SSLMODE` defaults to `prefer`, as in libpq, which doesn't verify the server: use `verify-full` outside a trusted network. A session keeps up to 4 idle connections for a minute, and only connects once a query needs the catalog. Statements are simple queries in single transactions, so PgBouncer's transaction mode should work, but is untested.
- **Commits**: iceblood writes the new metadata file, then runs `UPDATE iceberg_tables SET metadata_location = <new> ... WHERE ... AND metadata_location = <old>`. If another writer was first, no row matches, and the commit is validated against the new state and tried again, with the [conflict rules](tables.md#concurrent-writers) of every other catalog. If the connection breaks during a commit, iceblood looks up whether it was made.
- **`DROP`, `RENAME`, `CREATE SCHEMA`, and `DROP SCHEMA`** each run in a transaction with a `COMMIT` of its own, one round trip more than the change alone. If the answer to `COMMIT` is lost, iceblood asks the server with `txid_status` (PostgreSQL 10 or later) whether that transaction was committed, for up to 6 seconds, and makes the change again only if it was rolled back. What other clients do with the name in the meantime doesn't matter. Without an answer, the statement fails with "may or may not have been changed".
- **Transactions over several tables** are one database transaction: all rows of `iceberg_tables` change at once, or none. Other clients never see one of the tables without the other in a single `SELECT` from `iceberg_tables`. PyIceberg and Spark look up each table with a query of its own, so a job of theirs that loads two tables during the `COMMIT` can get one from before and one from after it. iceblood looks up all tables of a query at once.
- **Schema**: Both versions of the tables work. The older one, which `JdbcCatalog` creates unless `jdbc.schema-version` is `V1`, lacks the column `iceberg_type`, without which there are no views; `ALTER TABLE iceberg_tables ADD COLUMN iceberg_type VARCHAR(5)` adds it. If the tables don't exist, the first statement that creates something creates them; queries see an empty catalog.
- **Dropped tables**: `DROP TABLE` removes the row and leaves the files, so `PURGE_REQUESTED true` is refused.
- **Rights**: Reading needs `SELECT` on both tables. Everything that commits needs `INSERT`, `UPDATE`, and `DELETE` too. The database doesn't know about rights to single tables, and storage permissions apply separately.

> [!NOTE]
> Tested with PostgreSQL 16, PyIceberg 0.12.0, and Spark 4.1.4 with Iceberg 1.12.0, writing to the same tables in turn and at the same time ([tests/sql-catalog](../tests/sql-catalog)). Unix sockets, client certificates, and TLS 1.2 aren't supported. SQL catalogs in SQLite or MySQL aren't either.

## Other table formats

`ATTACH` also takes tables in formats that a [table source](table-sources.md) reads, without an Iceberg REST catalog service. `TYPE` is the format's name in its table function: `TYPE listing` for `read_listing` and `TYPE ducklake` for `read_ducklake`. For `listing`, the path is one table or a directory of tables, local or in any [object store](#object-stores):

```sql
ATTACH 's3://bucket/orders.json' AS orders (TYPE listing);
SELECT count(*) FROM orders;

ATTACH 's3://bucket/tables' AS lake (TYPE listing);
SELECT * FROM lake.sales.orders;      -- s3://bucket/tables/sales/orders.json
SELECT * FROM lake.items;             -- s3://bucket/tables/items.json
```

- **Names**: Directories are schemas and can be nested. Tables right in the attached directory are in schema `main`: `lake.items` and `lake.main.items` are the same table. An attached name takes precedence over a namespace of the current Iceberg catalog with the same name.
- **Statements**: `USE`, `SHOW TABLES`, `SHOW SCHEMAS`, `SHOW DATABASES`, `DESCRIBE`, `SUMMARIZE`, `information_schema`, `duckdb_*()` functions, and joins with Iceberg tables work. `ATTACH` contacts nobody, and directories are listed only by statements that list schemas or tables.
- **Time travel**: [`AT (VERSION => ...)`](tables.md#time-travel-and-branching) and the other forms work if the format supports them.
- **Transactions**: A transaction reads each attached table at the version it first opened.
- **Read-only**: Non-DuckLake attached formats (such as `listing`) are read-only; Iceberg snapshots, metadata tables, and maintenance procedures apply only to Iceberg catalogs.

| Option | Description |
|---|---|
| `TYPE` | Name of the format |
| `DEFAULT_SCHEMA` | Schema of names without one (default: `main`) |
| `READ_ONLY` / `READ_WRITE` | Access mode (`ducklake` defaults to `READ_WRITE`; other formats are always read-only) |
| Others | Passed to the format, which refuses those it doesn't know |

Storage credentials come from the environment or the [storage secret](#storage-secrets) whose `SCOPE` matches the path; `SECRET` isn't accepted.

### DuckLake

[DuckLake](https://ducklake.select) 1.0 and 1.1 catalogs in SQLite, PostgreSQL, and MySQL can be read and written; catalogs stored in DuckDB database files are read-only:

```sql
ATTACH 'ducklake:sqlite:/data/catalog.sqlite' AS lake (DATA_PATH '/data/files/');
ATTACH 'ducklake:sqlite:/data/encrypted.sqlite' AS enc (DATA_PATH '/data/enc/', ENCRYPTED true);
ATTACH 'ducklake:/data/catalog.ducklake' AS local_lake;
ATTACH 's3://bucket/catalog.sqlite' AS shared (TYPE ducklake, DATA_PATH 's3://bucket/data/', READ_ONLY);
ATTACH 'ducklake:postgres:host=db.example.com dbname=lake user=writer sslmode=verify-full' AS pg;
ATTACH 'ducklake:mysql:host=db.example.com db=lake user=writer ssl_mode=verify_identity' AS my;

CREATE SCHEMA lake.sales;
CREATE TABLE lake.sales.orders (id BIGINT NOT NULL, amount DOUBLE);
INSERT INTO lake.sales.orders VALUES (1, 10.5), (2, 20.0);
DELETE FROM lake.sales.orders WHERE id = 1;

SELECT * FROM lake.sales.orders AT (VERSION => 3);
SELECT * FROM read_ducklake('/data/catalog.sqlite', table => 'sales.orders', timestamp => '2025-06-01 00:00:00+00');
```

- **Consistency**: A read sees one state of the catalog: one repeatable-read transaction in PostgreSQL or MySQL, one copy of the file and its write-ahead log in SQLite or DuckDB. DuckDB can write to the catalog meanwhile. No lock is taken on reads. A path that is a symbolic link means its target, and the journal and write-ahead log beside that, as in SQLite and DuckDB. On Windows links aren't followed.
- **Concurrent writers**: Each statement commits one snapshot. In an SQLite file, a writer takes SQLite's own locks, waits up to 30 seconds for those of other connections, and changes the file in place under a rollback journal, so that a crash leaves the previous state, which the next reader or writer restores. The journal has the permissions of the catalog. If it or the write-ahead log can't be opened, reads and writes fail, as in SQLite, and so do reads of a DuckDB file with such a log. A file in WAL mode can only be written while no other connection has it open. If another writer changed the columns of the table since a statement read it, or for `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE` and `INSERT OVERWRITE` any of its rows, the statement runs again. Inserts beside each other all commit, and so do schema changes: one that loses the next snapshot to another writer starts again from the new catalog, for up to 30 seconds. After that the statement fails with `40001`, and nothing is changed. If the answer to the commit is lost, it fails with `08007`, and the files that it wrote stay, as the catalog may name them.
- **Writes**: SQLite (local file, initialized automatically as DuckLake 1.1 if absent, without a `-journal` or `-wal` that an older file of that name left behind), PostgreSQL, and MySQL catalogs support `CREATE`/`DROP SCHEMA`, `CREATE`/`DROP`/`ALTER TABLE` (including CTAS, `CREATE OR REPLACE`, `ADD`/`DROP`/`RENAME COLUMN`, `SET`/`DROP DEFAULT`, `SET`/`DROP NOT NULL`, `SET DATA TYPE`, `RENAME TO`, comments), `CREATE`/`ALTER`/`DROP`/`COMMENT ON VIEW`, `INSERT` (including `INSERT OVERWRITE` and `RETURNING`), `UPDATE`, `DELETE`, `MERGE`, and `TRUNCATE`. Deletes emit merged position-delete Parquet files (or expire whole data files and inlined rows). When `ENCRYPTED true` is set on the catalog (or on `ATTACH`), newly written data and delete Parquet files use AES-GCM-V1 (`PARE`). Attach with `READ_ONLY` to reject mutations.
- **Transactions**: `INSERT`, `INSERT OVERWRITE`, `UPDATE`, `DELETE`, `MERGE`, and `TRUNCATE` of several tables between `BEGIN` and `COMMIT` become one snapshot, as with DuckDB's extension. DDL is refused. The transaction reads the snapshot that was the newest when it first used the catalog, plus its own changes, and `COMMIT` is the only moment that locks a file or uses a transaction of the server. Inserts go on top of what others committed meanwhile. If the transaction also ran an `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, or `INSERT OVERWRITE` on a table it changed, `COMMIT` fails with `40001` once another writer added rows to that table or deleted from the same data files, and for any change if the columns are no longer the same. Nothing is committed then, and the transaction has to be run again. If the transaction first uses a table after DuckDB has joined newer rows or deletes with its files (`ducklake_merge_adjacent_files`, `ducklake_flush_inlined_data`), that counts as the other writer's change. Once DuckDB has merged or rewritten a file from which the transaction deleted rows, its next read of that table fails with `40001` already. `read_ducklake` with the path of the catalog is a connection of its own: it reads what is committed, without the changes of the open transaction. The transaction can't change a second catalog, Iceberg tables, or an attached server too, except for temporary tables. See [Transactions](tables.md#transactions).
- **Layout of written files**: Rows written to a partitioned table go into files that belong to no partition. Every engine reads them in full or skips them by their column statistics, and DuckDB's compaction doesn't divide them. `UPDATE` and `MERGE` give changed rows a new `rowid`, so DuckDB's `ducklake_table_changes` shows an update as a `delete` and an `insert`.
- **Deletes that a transaction went by**: `COMMIT` also fails with `40001` once another writer deleted any row of a table that a statement of the transaction had to go by: a `MERGE` with `WHEN NOT MATCHED`, or an `INSERT`, `UPDATE`, or `DELETE` whose query reads the table that it changes. Outside of a transaction such a statement runs again. An `INSERT` that doesn't read its table goes beside any deletes, which DuckDB's extension refuses.
- **Defaults**: Constants, and in DuckLake 1.1 expressions such as `now()`, which are worked out for each row. `ADD COLUMN` takes constants only, and lists, maps, and structs have no defaults, as in DuckDB's extension.
- **Rows**: Data files (including AES-GCM encrypted Parquet files), rows and deletes that are inlined in the catalog, delete files (including encrypted Parquet delete files), deletion vectors, files merged from several snapshots, and files that were added with `ducklake_add_data_files`.
- **Pruning**: By column statistics, and by partitions of `identity`, `bucket`, and `year`. `month`, `day`, and `hour` repeat every year, so files are only skipped by their statistics.
- **Options**: `DATA_PATH` in place of the catalog's own, `META_SCHEMA` for the PostgreSQL schema or MySQL database that holds the catalog, `ENCRYPTED` to enable AES-GCM-V1 Parquet encryption on new catalogs, `READ_ONLY` / `READ_WRITE`, and `VERSION` or `TIMESTAMP` for the snapshot of every table.
- **Data files**: Those of a local catalog can be anywhere. A catalog that comes from an object store can only name local files if `DATA_PATH` is local.
- **DuckDB**: `ducklake:duckdb:/path/catalog.ducklake`, or bare `ducklake:/path/catalog.ducklake` / `read_ducklake('/path/catalog.ducklake', ...)` (auto-detected by the `DUCK` header magic). Verifies block and header checksums and replays `.wal` / `.wal.checkpoint` logs without taking a lock. Read-only; encrypted DuckDB database files aren't supported.
- **PostgreSQL**: A connection string or a `postgres://` URL with [libpq's names](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-PARAMKEYWORDS). `PGPASSWORD` and the other variables fill in what it leaves out. TLS is 1.3 only. `sslmode` is `prefer` unless set, as in libpq, which checks no certificate: use `verify-full` outside of a trusted network, with `sslrootcert` for a private authority. Messages and `duckdb_databases()` never show the password.
- **MySQL and MariaDB**: `ducklake:mysql:host=... port=... user=... password=... db=...` or `mysql://user:pass@host:port/db` (MariaDB uses the `mysql:` prefix too). `MYSQL_HOST`, `MYSQL_TCP_PORT`, `MYSQL_USER`, `MYSQL_PWD`, `MYSQL_DATABASE`, `MYSQL_SSL_MODE`, and `MYSQL_SSL_CA` fill in omitted parameters. Supports `caching_sha2_password` (fast auth and TLS full auth) and `mysql_native_password`, over TLS 1.3 (`ssl_mode` defaults to `prefer`; use `verify_identity` with `ssl_ca` outside of a trusted network). Messages and `duckdb_databases()` never show the password.
- **Values that DuckLake rounds**: `HUGEINT` and `UHUGEINT` columns are doubles in DuckLake's files, `TIMETZ` is in UTC, and `INTERVAL` in milliseconds. A value that is still in the catalog and would change on the way to a file is refused, until `ducklake_flush_inlined_data` has moved it.
- **Views**: Views written in DuckDB SQL work, including explicit column aliases, comments, nested views, `SHOW TABLES`, `duckdb_views()`, `COPY FROM DATABASE`, and `AT (VERSION => ...)` / `AT (TIMESTAMP => ...)`.
- **Not supported**: Writes to DuckDB-backed or remote-object-store SQLite catalogs, branches, and tags.

## Attached iceblood servers

Another `iceblood` process (CLI, shell, Python, Node.js, or another `iceblood serve`) can attach a running [`iceblood serve`](server.md) as a catalog with `TYPE iceblood`:

```sql
CREATE SECRET prod_server (
    TYPE iceblood,
    TOKEN getenv('ICEBLOOD_PROD_TOKEN'),
    CA_FILE '/etc/iceblood/ca.pem',
    SCOPE 'https://analytics.example.com'
);

ATTACH 'https://analytics.example.com' AS prod (
    TYPE iceblood,
    SECRET prod_server,
    DEFAULT_SCHEMA 'shop'
);

SELECT region, sum(total) FROM prod.orders GROUP BY region;
```

| Option | Description |
|---|---|
| `TYPE` | `'iceblood'` (required) |
| `SECRET` | Name of a `CREATE SECRET (... TYPE iceblood ...)` entry. Cannot be combined with `TOKEN`. If omitted, the matching `TYPE iceblood` secret with the longest `SCOPE` prefix applies; secrets without a `SCOPE` never match implicitly |
| `TOKEN` | Static bearer token (supports `getenv('VAR')`). Refused over plain `http://` to non-loopback hosts unless `ALLOW_HTTP true` is set |
| `CA_FILE` | Path to a PEM CA bundle for server certificate verification (overrides `CA_FILE` from the secret) |
| `DEFAULT_SCHEMA` | Schema prepended to unqualified table names (`prod.orders` or `USE prod; ... orders`) when not already qualified |
| `READ_ONLY` | `true` or `false` (default `false`) — refuse statements that write to the attached server before contacting it |
| `ALLOW_HTTP` | `true` or `false` (default `false`) — allow sending a bearer token over plain `http://` to a non-loopback host |

- **Credentials and security**: Userinfo in the URL (`user:pass@host`) is refused; use `TOKEN` or `SECRET`. Tokens are redacted from errors, `EXPLAIN`, logs, and `duckdb_secrets()`. `CA_FILE` and the server URL are subject to `enable_external_access` and path lockdown. Not supported in WebAssembly.
- **Lazy connections**: `ATTACH` contacts nobody. The first query or introspection call connects, verifies `/v1/server`, and reuses pooled connections across statements until `DETACH` or session end.
- **Pass-through and rewriting**: Whole-statement queries and writes whose tables all belong to one attached server (with no local temporary tables, local views, local macros, session variables, or non-default result-affecting session settings) are rewritten at the token level to strip the catalog prefix and insert any active `DEFAULT_SCHEMA` or `USE` schema, preserving comments, literals, and bound parameters (`?`, `$1`, sent out-of-band as Arrow IPC). When a statement goes over whole, `now()`, `random()`, and other volatile functions, as well as server settings such as the time zone, are evaluated on the remote server rather than locally. Server error positions are mapped back to the original SQL text. `EXPLAIN` shows `Remote Query (name)` with the SQL that will be sent.
- **Mixed queries and fragment pushdown**: Queries that combine an attached server with local tables, Parquet/CSV/JSON files, another attached server, local views or macros, temporary tables, session variables, or non-default session settings (`TimeZone`, `default_null_order`, `integer_division`) run in the local planner. Their fragments follow the local session's settings, not those of the server's init file, except that a server with `ieee_floating_point_ops = false` still refuses to divide a `DOUBLE` by zero. Remote tables and views are opened via `/v1/schema` (using `Iceblood-Estimated-Rows` for initial cardinality estimates; server views stay opaque tables and are not expanded locally). After optimization, each maximal single-server translatable subplan becomes a `REMOTE <server>: <SQL>` fragment (pushing filters, projections, joins, groupings, `grouped_early`, Top-N/`LIMIT`, and single-fragment `WITH ... AS MATERIALIZED` CTEs, while keeping refused predicates, wire-opaque operations, and `CREATE SECURE VIEW` boundaries local). When a probe-side fragment joins a build side whose keys are known beforehand, the executor pushes `IN (...)` for up to 10,000 distinct non-NULL keys or `BETWEEN min AND max` above that (short-circuiting empty or NULL-only build sides locally with zero network transfer). Fragments stream in parallel across up to 8 HTTP/Arrow IPC streams directly into local pipelines, `COPY TO`, and local CTAS/`INSERT`/`UPDATE`/`DELETE`/`MERGE` without buffering full results. `EXPLAIN` prints `REMOTE <server>: <SQL>` with the row estimate; `EXPLAIN ANALYZE` adds rows received, bytes received, time to first row, and whether join keys were sent.
- **Consistency**: A statement that goes over whole reads one state of the server. In a mixed query each fragment reads the newest commit at the time it starts, so two fragments of one query can see different commits; inside `BEGIN`, all fragments of a server read in one transaction there. A server's view that calls a volatile function such as `random()` is evaluated once per fragment.
- **Writes and transactions**: Single-server writes (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CREATE`, `ALTER`, `DROP`, `TRUNCATE`, `REFRESH MATERIALIZED VIEW`) whose tables and expressions all belong to one attached server pass through as whole statements. When `INSERT` (including `ON CONFLICT`, `RETURNING`, `INSERT OVERWRITE`, `BY NAME`, and `WITH`), `CREATE TABLE ... AS SELECT`, `COPY ... FROM`, or `MERGE` writes to one attached server while reading local tables, another server, local files (`read_parquet`, `read_csv`, `read_json`), local macros, session variables, sequences, or non-default session settings, the source runs locally (using the target table's column types for `COPY ... FROM` and `read_csv`) and streams Arrow IPC parts (8 MB target, 16 MB ceiling, plain to loopback or zstd/LZ4 off-loopback, with `iceblood:type` metadata) through `POST /v1/upload/NAME/N`, then sends the rewritten statement referencing `iceblood_upload('NAME')` inside the same server transaction. Servers must advertise `"uploads"` in `/v1/server` (started with `--allow-writes`). `UPDATE ... FROM`, `DELETE ... USING`, local tables/macros/variables/subqueries or non-default session settings inside the server-side portion (`ON CONFLICT`, `RETURNING`, `MERGE` `ON`/`WHEN`), `DEFAULT` inside locally evaluated `VALUES`, and writes to two databases are refused before contacting the server. `EXPLAIN` renders `Remote Query (name)` with the rewritten SQL and the local source plan below it without contacting the server; `EXPLAIN ANALYZE` runs the upload. Local writes and `COPY ... TO` may read from attached servers. Snapshot functions, `AT`, and `CALL system.*` maintenance on server tables remain unsupported in mixed queries. Local access rules and `READ_ONLY` are checked before contacting any server. `BEGIN` stays local; the first statement touching an attached server (or the first uploaded part) calls `POST /v1/transaction` (servers without `--allow-writes` fail instead of silently autocommitting), and all fragments for one server inside a transaction serialize on its single remote transaction. Staged upload files inside `BEGIN` are dropped via `DELETE /v1/upload/NAME` as soon as the statement succeeds. At most one database may be written per transaction (reading a server while writing locally is allowed), and if the answer to a commit, or to a write outside `BEGIN`, is lost, the statement fails with SQLSTATE `08007`, since the change may have been made.
- **Introspection and cancellation**: `SHOW TABLES`, `SHOW SCHEMAS`, `DESCRIBE`, `information_schema`, `duckdb_tables()`, and shell tab completion query `/v1/namespaces`, `/v1/tables`, and `/v1/schema`. An unreachable server does not break `information_schema` or `SHOW ALL TABLES` for other catalogs. Cancelling a local statement (satisfied `LIMIT`, Ctrl-C, or `--query-timeout`) cancels unfinished remote fragments via `DELETE /v1/query/<id>`, and results larger than `--memory` spill to local temporary files.

## Attached databases

`ATTACH ... (TYPE adbc)` adds the tables of PostgreSQL, SQLite, DuckDB and other databases with an ADBC driver as a read-only catalog. See [Attached databases (ADBC)](adbc.md).

## Table name resolution and `--folder` mode

Catalog sources apply in the following precedence order (later overrides earlier):

1. `~/.iceblood/init.sql` (or `--init` / `ICEBLOOD_INIT`, unless `--no-init` is passed). The first attached catalog becomes active unless `USE` selects another.
2. `ICEBERG_CATALOG_URI` (if set): attaches catalog `iceberg` and makes it active.
3. `--folder PATH_OR_URL`: switches unqualified table lookups to a directory-backed warehouse (local filesystem or object-store prefix) with no catalog.
4. `--namespace NAME`: overrides the active namespace when querying through a catalog.

Name resolution rules:
- **With an attached catalog**: `catalog.namespace.table`, `namespace.table` (in the active catalog), or `table` (in the active catalog and namespace).
- **With `--folder`**: `orders` maps to `<folder>/orders`, and `sales.orders` maps to `<folder>/sales/orders`. Table versions are read from `metadata/version-hint.text`; if absent, iceblood lists the `metadata/` directory to find the latest metadata file. The hint may be behind, because a writer replaces it after making the version and can die in between, so iceblood also asks for the next version, `v<N+1>.metadata.json`, in parallel with the hinted one. In an object store it also lists `metadata/` and `data/` to prefetch manifests and footers. `LIST` permission is optional and only improves latency.
- **Quoted paths and URLs**: Double-quoted or single-quoted paths/URLs can reference a directory-backed Iceberg table directly, or standalone [Parquet](parquet.md), [CSV](csv.md), [JSON](json.md), [Excel](xlsx.md), and [XML](xml.md) files. Direct remote Iceberg metadata URLs with a UUID v4 or v7 name (`<digits>-<uuid>.metadata.json`, optionally `.gz`) reuse cached metadata without revalidation for 5 minutes under matching credentials; `SET validate_external_file_cache = 'NO_VALIDATION'` extends this to non-UUID metadata URLs and single remote files without an age limit (catalog, `--folder`, glob, and local reads always revalidate; see [Caching](performance.md#remote-metadata-and-file-cache-validation)).
- **Replacing local files**: Local data files are read or memory-mapped. Replace them atomically (write a new file, then rename). A scan reads one version of each file: if one named in a query is replaced between planning and opening it, the query is planned again, up to 5 times. It fails if rows were already sent, in a transaction, and if the statement writes. Truncating or overwriting a mapped file in place can terminate the process with `SIGBUS`, including a server engine.
- **Decoding limits**: Declared sizes are validated against the file size before allocation; files that exceed a limit are rejected as damaged or too large. Decompressed size is limited to 16 MB + 200x the compressed size for manifests (1 GB at most) and ORC footers, and 256 MB + 200x for compressed JSON and CSV. Parquet limits are listed under [Reader limits](parquet.md#reader-limits). These limits don't bound total query memory; for untrusted files, also set a process limit (container or `ulimit -v`).
- **Damaged files**: The CRC-32 of deletion vectors is verified, that of Parquet pages [on request](parquet.md#verifying-files). Row counts, offsets, and lengths have to agree. A query that reads a damaged part fails. Unless [`verify_files`](parquet.md#verifying-files) is on, these pass unnoticed: page checksums that differ, text that isn't UTF-8, and decimals beyond their precision in pages without a dictionary. Decimals of more than 18 digits and those of ORC and Avro files are never checked, and a changed value in a page without a checksum can't be detected.
- **No catalog and no `--folder`**: Bare table names fail with `no catalog is attached`; standalone Parquet/JSON paths and catalog-less queries (such as `SELECT 1`) still work.

## Copying a database (`COPY FROM DATABASE`)

```sql
ATTACH 'main' AS prod (TYPE iceberg, URI 'https://catalog.example.com', SECRET 'prod_catalog');
COPY FROM DATABASE staging TO prod;           -- tables, rows and views
COPY FROM DATABASE staging TO prod (SCHEMA);  -- without rows
COPY FROM DATABASE staging TO prod (DATA);    -- only rows, into tables that exist
```

Each is an Iceberg catalog, the directory of `--folder` (called `iceberg`), a database in memory (`ATTACH ':memory:' AS scratch`), or, as the source, [other table formats](#other-table-formats). Rows are read and written again, one `INSERT` per table.

- **Copied**: schemas, tables with `NOT NULL`, defaults, generated columns, `PRIMARY KEY`, `UNIQUE`, and `CHECK`, partitioning, sort order, format version, comments, views, and sequences at their current position.
- **Not copied**: other table properties, snapshots, branches, tags, search indexes, and temporary tables. Temporary sequences, types, and macros belong to the session, so both databases have them already.
- **Conflicts**: if any table or view is in the target already, nothing is copied. With `DATA`, the same goes for a table that isn't there.
- **Atomicity**: Each statement commits by itself, and none of it can be part of a transaction. An error leaves what was copied before it.

## Object stores

Tables and standalone files can reside in any of the following stores. All except plain HTTP/HTTPS web servers support writes:

| Store | URL schemes | Credential resolution (first match wins) |
|---|---|---|
| **Amazon S3 & S3-compatible** (R2, MinIO, etc.) | `s3://bucket/key` | Standard AWS credential chain (see [AWS credentials](#aws-credentials)) |
| **Google Cloud Storage** | `gs://bucket/key` | `CLOUDSDK_AUTH_ACCESS_TOKEN`; service account or `gcloud` user JSON key (`GOOGLE_APPLICATION_CREDENTIALS` or default `gcloud` path); GCE metadata server |
| **Azure Blob Storage & ADLS Gen2** | `abfss://container@account.dfs.core.windows.net/key`, `az://container/key` | `AZURE_STORAGE_CONNECTION_STRING`; `AZURE_STORAGE_ACCOUNT` + `AZURE_STORAGE_SAS_TOKEN` or `AZURE_STORAGE_KEY`; `AZURE_STORAGE_TOKEN`; `AZURE_TENANT_ID` + `AZURE_CLIENT_ID` + (`AZURE_CLIENT_SECRET` or `AZURE_FEDERATED_TOKEN_FILE`); Azure Managed Identity |
| **HTTP / HTTPS** | `https://host/path`, `http://host/path` | Anonymous (requires range-request support, with the `Content-Range` that RFC 9110 demands of each `206`; redirects are followed) |

Additional storage settings:
- **Public buckets**: Anonymous access works when no credentials are configured.
- **Custom endpoints & emulators**: Use `AWS_ENDPOINT_URL` (R2 or S3-compatible stores), `STORAGE_EMULATOR_HOST` (GCS), and `AZURE_STORAGE_ENDPOINT` (Azure).
- **Custom CA certificates**: Set `AWS_CA_BUNDLE` to trust a custom PEM CA bundle (applies to all stores). A bundle without certificates is an error.
- **Directories by name**: `read_csv('abfss://…/dir')` and an external table's `location` read the files in a directory, also in OneLake and accounts with a hierarchical namespace, where directories are objects. Reading an empty object therefore takes one or two more list requests.
- **Files replaced during a scan**: The statement fails (`it was changed while it was read`) if a file's ETag, length or, without an ETag, `Last-Modified` changes while it is read. The same happens where several servers behind one address tag the same file differently, unless the ETags are weak and the servers agree on `Last-Modified`. Without any of these headers a file replaced by one of the same length isn't noticed.
- **Link-local addresses**: `169.254.0.0/16`, `fe80::/10`, and `fd00:ec2::/32` (cloud instance metadata) are refused as table, file, and catalog endpoints, before and after DNS resolution, unless set in `AWS_ENDPOINT_URL` or a secret's `ENDPOINT`.
- **Token refresh**: Expiring credentials are refreshed automatically during long scans.
- **Testing status**: GCS and Azure were tested against `fake-gcs-server` (reads only, as it lacks XML API uploads), Azurite, and a local signature/token-expiry mock server ([tests/cloud-stores](../tests/cloud-stores)), not live GCS/Azure accounts. Google Workload Identity Federation (`external_account` credential files) is not supported.

A [storage secret](#storage-secrets) takes precedence over everything in this table.

### Storage secrets

Use a secret when a catalog doesn't vend credentials, or for tables and files without a catalog. Prefer the machine's or profile's own credentials (`PROVIDER credential_chain`), then `getenv()`, over keys written into the file:

```sql
CREATE SECRET (TYPE s3, PROVIDER credential_chain, PROFILE 'analytics');

CREATE SECRET minio (
    TYPE s3,
    KEY_ID getenv('MINIO_KEY'),
    SECRET getenv('MINIO_SECRET'),
    ENDPOINT 'minio.example.com:9000',
    URL_STYLE 'path',
    SCOPE 's3://lake/'
);

CREATE SECRET r2 (
    TYPE r2,
    KEY_ID getenv('R2_KEY'),
    SECRET getenv('R2_SECRET'),
    ACCOUNT_ID 'your-account-id',
    SCOPE 's3://bucket/'
);

CREATE SECRET (TYPE azure, CONNECTION_STRING getenv('AZURE_CONNECTION'));
```

| `TYPE` | Default scope | Settings |
|---|---|---|
| `s3` | `s3://` | `KEY_ID`, `SECRET`, `SESSION_TOKEN`, `REGION`, `ENDPOINT`, `URL_STYLE` (`'vhost'` or `'path'`), `USE_SSL`; or `PROVIDER credential_chain` with an optional `PROFILE` |
| `r2` | `r2://` | As for `s3`, with `ACCOUNT_ID` instead of `ENDPOINT` |
| `gcs` | `gs://` | `KEY_ID` and `SECRET` (an HMAC key) or `BEARER_TOKEN`, `USER_PROJECT`, `ENDPOINT`; or `PROVIDER credential_chain` |
| `azure` | `abfss://`, `az://` | `CONNECTION_STRING`; or `ACCOUNT_NAME`, `ENDPOINT`, and a `PROVIDER`: `credential_chain`, `managed_identity` (`CLIENT_ID`), `service_principal` (`TENANT_ID`, `CLIENT_ID`, `CLIENT_SECRET`), or `access_token` (`ACCESS_TOKEN`) |
| `http` | none | `BEARER_TOKEN`, `EXTRA_HTTP_HEADERS` (`MAP {'X-Key': '...'}`), for files read over `https://` and `http://` |

- **Web servers**: A `TYPE http` secret with a token or headers needs a `SCOPE`, such as `'https://huggingface.co/'`; `'https://'` means every server. DuckDB sends them to every server if there is no `SCOPE`. A request that is redirected out of the `SCOPE` goes on without them.
- **Precedence**: Credentials vended by a catalog come first, unless a secret has a longer `SCOPE`, then the secret with the longest matching `SCOPE` (of two with the same one, the one whose name comes first), then environment variables and profiles.
- **Several scopes**: `SCOPE` also takes a list, such as `['s3://lake/', 's3://raw/']`.
- **Lifetime**: Every secret ends with the session, whether made `IN memory` or `IN connection`. `CREATE PERSISTENT SECRET` isn't supported; put the statement into `init.sql`.
- **Which secret applies**: `FROM duckdb_secrets()` lists the session's secrets with their `SCOPE`s, and `FROM which_secret('s3://bucket/t.parquet', 's3')` names the one with the longest `SCOPE` for a URL. Keys, tokens, and key IDs in `secret_string` are shown as `redacted`. Neither works while `enable_external_access` is false.
- **R2 tables**: Most tables on R2 refer to their files as `s3://`, so set `SCOPE` to the bucket's `s3://` URL. Other engines can't read a table created under an `r2://` URL.
- **Not supported**: `ASSUME_ROLE_ARN` (use a profile), `CHAIN` (other than `'config'` with a `PROFILE`), `VERIFY_SSL false`, `HTTP_PROXY`, `KMS_KEY_ID`, `SSE_C_KEY`, `REQUESTER_PAYS`, and Azure certificates, proxies, and `OBJECT_ID`. They fail with an error.
- **Testing status**: Checked against local mock servers that verify signatures and tokens ([keys_in_secrets.py](../tests/cloud-stores/keys_in_secrets.py), [web_tokens.py](../tests/cloud-stores/web_tokens.py)), not live services.

### AWS credentials

iceblood follows the standard AWS CLI / boto3 credential resolution order. Resolution stops at the first configured provider—if that provider fails, the query fails rather than silently falling back to another identity.

1. Environment variables: `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and optional `AWS_SESSION_TOKEN`
2. Profile `role_arn` with `source_profile` or `credential_source` (including chained role assumption)
3. Web identity (e.g., Amazon EKS): `AWS_WEB_IDENTITY_TOKEN_FILE` + `AWS_ROLE_ARN` (or profile equivalents)
4. AWS SSO profile cached token from `aws sso login` (refreshed automatically while refreshable)
5. Static keys in `~/.aws/credentials`
6. Profile `credential_process`
7. Static keys in `~/.aws/config`
8. Container credentials (ECS task role, EKS Pod Identity)
9. EC2 Instance Metadata Service (IMDSv2 only)

Configuration variables:
- **Profile & files**: `AWS_PROFILE`, `AWS_CONFIG_FILE`, `AWS_SHARED_CREDENTIALS_FILE`
- **Region**: Resolved from `AWS_REGION`, `AWS_DEFAULT_REGION`, profile config, or EC2 IMDS (cross-region buckets are automatically redirected).
- **Endpoints**: `AWS_ENDPOINT_URL`, `AWS_ENDPOINT_URL_S3`, profile `endpoint_url`, or `[services]` sections.
- **Applies to AWS catalogs**: The same chain signs requests to AWS Glue and S3 Tables.
- **MFA & `aws login`**: Profiles requiring MFA prompts or `aws login` should use a profile configured with `credential_process = aws configure export-credentials --profile NAME`.

This credential chain is verified against boto3 across 1,000+ configuration combinations using local mock servers for S3, STS, SSO, ECS, and IMDS in [tests/cloud-stores](../tests/cloud-stores), though most of its providers have not been tested against live AWS endpoints.

## Troubleshooting

| Error message | Likely cause and fix |
|---|---|
| `no catalog is attached` | No catalog is configured in `~/.iceblood/init.sql` or `ICEBERG_CATALOG_URI`, and `--folder` was not passed. Attach a catalog or pass `--folder`. |
| `there is no table at ...` | Target directory has no `metadata/` folder. Verify `--folder` or catalog setup. For standalone files, use a `.parquet`/`.json` path or `read_parquet` / `read_json`. |
| `no files match ...` | Glob pattern matched zero files. Pass `allow_empty = true` if empty matches should return zero rows. |
| `status 403, and no AWS credentials were found: ...` | No credentials were found; the message lists each checked location in order. |
| `two catalogs have a table at ...` | See [several catalogs](#credential-vending-and-remote-signing). |
| `the catalog names ... for this table, and your own keys go only to ...` | The catalog's endpoint is non-loopback `http://`. If you trust it, set it in `AWS_ENDPOINT_URL` or a secret's `ENDPOINT`. |
| `status 403` | Credentials were rejected or lack permissions for the bucket/prefix. Check for stale `AWS_ACCESS_KEY_ID` env vars shadowing a valid profile. Without `s3:ListBucket`, S3 also answers 403 for objects that don't exist: tables and views of a `--folder` can be read that way, but one that is missing gives this error instead of "not found". |
| `iceberg_tables has no tables of a catalog called ...` | Several SQL catalogs can share the tables. Pass one of the names in the message as `CATALOG_NAME`. |
| `status 400` | Usually a missing/expired session token or a region mismatch with the endpoint. |
| `can't connect` | Check `AWS_ENDPOINT_URL`, `ICEBERG_CATALOG_URI`, proxy settings, or firewall rules. For self-signed/internal CAs, set `AWS_CA_BUNDLE`. |

> [!NOTE]
> Aside from AWS S3 Tables (read-only) and public Google Cloud Storage objects, cloud backends have primarily been verified against emulators and simulators. Failures against live cloud services may indicate a bug in iceblood.
