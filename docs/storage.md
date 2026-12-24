# Storage and catalogs

This page explains how iceblood connects to Iceberg REST catalogs, resolves table names, authenticates with cloud object stores, and troubleshoots common connection errors.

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
- **Lazy connections**: Attached catalogs are not contacted until a query references them.
- **Keep keys out of the file**: Use `getenv('VAR')` for client secrets, tokens, and storage keys. If a key has to be in `init.sql`, restrict its file permissions to your user. Errors, plans, and logs never show the values in a secret.
- **Inspecting catalogs**: Run `SHOW DATABASES` to list attached catalogs and `SHOW SCHEMAS [FROM catalog]` to list namespaces.

#### `ATTACH` and `CREATE SECRET` options

Secrets for a catalog use `TYPE iceberg`; for `TYPE s3`, `r2`, `gcs`, and `azure`, see [Storage secrets](#storage-secrets). Named secrets can be referenced via `SECRET 'name'`; if a single or unnamed `TYPE iceberg` secret exists and `ATTACH` specifies no inline auth options, it is applied automatically.

| Option | Description |
|---|---|
| `TYPE` | Must be `'iceberg'` |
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
| `ALLOW_LOCAL_FILES` | `true` or `false` (default) — whether the catalog's tables may be files on this machine. Always allowed for a catalog on `localhost` |
| `SECRET` | Name of a `CREATE SECRET` entry to inherit settings from. For Glue and S3 Tables this can be a `TYPE s3` secret, whose keys then sign the requests |

With `READ_ONLY`, queries still work, as do maintenance procedures that only read and those called with `dry_run => true`. Any other statement that targets a table, view, or namespace of the catalog is refused before it reads or writes anything. Within a session, registering a table loaded from a `READ_ONLY` catalog in another catalog, or removing its files through one, is refused as well. `READ_ONLY` is a client-side guard, not access control; enforce read-only access with credentials.

#### DuckDB Iceberg documentation compatibility

Statements from DuckDB's Iceberg catalog guides generally run unchanged, with three notes:
- `INSTALL` and `LOAD` for DuckDB's Iceberg and storage extensions are accepted as no-ops (all functionality is built in).
- Secrets last for the session, so `CREATE PERSISTENT SECRET` is refused; `init.sql` recreates them each time. A few storage settings are missing (see [Storage secrets](#storage-secrets)).
- DuckDB-internal settings (such as `SUPPORT_NESTED_NAMESPACES` or `MAX_TABLE_STALENESS`) are ignored; unsupported settings fail with an error that gives their position.

Example for AWS Glue and S3 Tables:

```sql
ATTACH '123456789012' AS glue_cat (
    TYPE iceberg,
    ENDPOINT_TYPE 'glue',
    DEFAULT_REGION 'us-east-1'
);

ATTACH 'arn:aws:s3tables:us-east-1:123456789012:bucket/analytics' AS s3t (
    TYPE iceberg,
    ENDPOINT_TYPE 's3_tables'
);
```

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
| `ICEBERG_CATALOG_URI` | Catalog REST endpoint URL (attaches a catalog named `iceberg` and sets it active) |
| `ICEBERG_CATALOG_WAREHOUSE` | Warehouse identifier passed to the catalog |
| `ICEBERG_CATALOG_TOKEN` | Bearer token |
| `ICEBERG_CATALOG_CREDENTIAL` | OAuth2 credentials (`client_id:client_secret`) |
| `ICEBERG_CATALOG_OAUTH2_SERVER_URI` | Custom OAuth2 token endpoint |
| `ICEBERG_CATALOG_SCOPE` | OAuth2 scope (default: `catalog`) |
| `ICEBERG_CATALOG_AWS_SERVICE` | Set to `glue` or `s3tables` for SigV4-authenticated AWS catalogs |
| `ICEBERG_CATALOG_AWS_REGION` | Override `AWS_REGION` for catalog SigV4 signing |

### Credential vending and remote signing

- **Vended credentials**: Temporary S3, GCS, or Azure credentials returned by the catalog are scoped to that table's objects and automatically refreshed before expiration.
- **Remote signing**: If a catalog does not vend storage credentials but supports remote signing, iceblood signs storage requests through the catalog (at the cost of an extra round trip per request).
- **Several catalogs**: A catalog's keys and endpoint count for its own tables only, even if it returns keys for a whole bucket that another catalog has tables in. If two attached catalogs place a table at the same location and name different servers or signers for it, reading it fails. Attach one of them, or create a secret whose `SCOPE` is longer than the table's location. Cached data is kept apart by catalog too.
- **Paths that you type**: `COPY ... TO`, files read by path or pattern, and `--folder` use your own settings, not a catalog's. If you have none for that store, a file in an attached catalog's table can still be read with the catalog's keys, but never written.
- **Your own keys and a catalog's endpoint**: If a catalog names an endpoint (`s3.endpoint`) but no keys, your S3 keys sign requests to it. The secret key never leaves, but the server sees the signature and session token, so this needs an `https://` or loopback endpoint. For any other, set the same address in `AWS_ENDPOINT_URL` or a secret's `ENDPOINT`. Google and Azure tokens, keys and signatures would be the server's to use, so they are never sent to an endpoint that only the catalog named.
- **Other hosts**: A catalog may name another host for signing requests, refreshing keys, or its own API, and iceblood sends its token there. If the catalog is at `https://`, that host has to be too, loopback included.
- **Compatibility testing**: Tested against **Apache Polaris** and **Lakekeeper** (with and without OAuth, vended credentials, and remote signing), with results verified against DuckDB.

## Table name resolution and `--folder` mode

Catalog sources apply in the following precedence order (later overrides earlier):

1. `~/.iceblood/init.sql` (or `--init` / `ICEBLOOD_INIT`, unless `--no-init` is passed). The first attached catalog becomes active unless `USE` selects another.
2. `ICEBERG_CATALOG_URI` (if set): attaches catalog `iceberg` and makes it active.
3. `--folder PATH_OR_URL`: switches unqualified table lookups to a directory-backed warehouse (local filesystem or object-store prefix) with no catalog.
4. `--namespace NAME`: overrides the active namespace when querying through a catalog.

Name resolution rules:
- **With an attached catalog**: `catalog.namespace.table`, `namespace.table` (in the active catalog), or `table` (in the active catalog and namespace).
- **With `--folder`**: `orders` maps to `<folder>/orders`, and `sales.orders` maps to `<folder>/sales/orders`. Table versions are read from `metadata/version-hint.text`; if absent, iceblood lists the `metadata/` directory to find the latest metadata file. In an object store it also lists `metadata/` and `data/` to prefetch manifests and footers. `LIST` permission is optional and only improves latency.
- **Quoted paths and URLs**: Double-quoted or single-quoted paths/URLs can reference a directory-backed Iceberg table directly, or standalone [Parquet](parquet.md) and [JSON](json.md) files.
- **Replacing local files**: Local data files are mapped into memory while they are read. Replace one by writing a new file and renaming it over the old one. Cutting a file short or writing over it in place while a query reads it can end the process (`SIGBUS`), which also stops a server.
- **Damaged or hostile files**: What a file says about itself is held against its size before memory is set aside, and a file that claims far more than its bytes can hold is refused as damaged or too large. Real files don't come near these limits: a manifest or an ORC footer may unpack to 16 MB plus 200 times its size (a manifest to 1 GB at most), a packed JSON or CSV file to 256 MB plus 200 times its size, and a row group may have 67,108,864 rows. A query can still ask for more memory than there is, so give a server that reads files from others a limit of its own (a container or `ulimit -v`).
- **No catalog and no `--folder`**: Bare table names fail with `no catalog is attached`; standalone Parquet/JSON paths and catalog-less queries (such as `SELECT 1`) still work.

## Object stores

Tables and standalone files can reside in any of the following stores. All except plain HTTP/HTTPS web servers support writes:

| Store | URL schemes | Credential resolution (first match wins) |
|---|---|---|
| **Amazon S3 & S3-compatible** (R2, MinIO, etc.) | `s3://bucket/key` | Standard AWS credential chain (see [AWS credentials](#aws-credentials)) |
| **Google Cloud Storage** | `gs://bucket/key` | `CLOUDSDK_AUTH_ACCESS_TOKEN`; service account or `gcloud` user JSON key (`GOOGLE_APPLICATION_CREDENTIALS` or default `gcloud` path); GCE metadata server |
| **Azure Blob Storage & ADLS Gen2** | `abfss://container@account.dfs.core.windows.net/key`, `az://container/key` | `AZURE_STORAGE_CONNECTION_STRING`; `AZURE_STORAGE_ACCOUNT` + `AZURE_STORAGE_SAS_TOKEN` or `AZURE_STORAGE_KEY`; `AZURE_STORAGE_TOKEN`; `AZURE_TENANT_ID` + `AZURE_CLIENT_ID` + (`AZURE_CLIENT_SECRET` or `AZURE_FEDERATED_TOKEN_FILE`); Azure Managed Identity |
| **HTTP / HTTPS** | `https://host/path`, `http://host/path` | Anonymous (requires range-request support; redirects are followed) |

Additional storage settings:
- **Public buckets**: Anonymous access works when no credentials are configured.
- **Custom endpoints & emulators**: Use `AWS_ENDPOINT_URL` (R2 or S3-compatible stores), `STORAGE_EMULATOR_HOST` (GCS), and `AZURE_STORAGE_ENDPOINT` (Azure).
- **Custom CA certificates**: Set `AWS_CA_BUNDLE` to trust a custom PEM CA bundle (applies to all stores). A file without a certificate is an error.
- **Link-local addresses**: Tables, files and catalogs are not read at `169.254.0.0/16`, `fe80::/10` or `fd00:ec2::/32`, where clouds give machines their credentials, unless `AWS_ENDPOINT_URL` or a secret's `ENDPOINT` names a store there.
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

- **Precedence**: Credentials vended by a catalog come first, unless a secret has a longer `SCOPE`, then the secret with the longest matching `SCOPE`, then environment variables and profiles.
- **R2 tables**: Most tables on R2 refer to their files as `s3://`, so set `SCOPE` to the bucket's `s3://` URL. Other engines can't read a table created under an `r2://` URL.
- **Not supported**: `ASSUME_ROLE_ARN` (use a profile), `CHAIN` (other than `'config'` with a `PROFILE`), `VERIFY_SSL`, `KMS_KEY_ID`, `SSE_C_KEY`, `REQUESTER_PAYS`, and Azure certificates, proxies, and `OBJECT_ID`. They fail with an error.
- **Testing status**: Checked against local mock servers that verify signatures ([keys_in_secrets.py](../tests/cloud-stores/keys_in_secrets.py)), not live services.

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

This credential chain is verified against boto3 across 1,000+ configuration combinations using local mock servers for S3, STS, SSO, ECS, and IMDS in [tests/cloud-stores](../tests/cloud-stores), though it has not yet been tested against live AWS endpoints.

## Troubleshooting

| Error message | Likely cause and fix |
|---|---|
| `no catalog is attached` | No catalog is configured in `~/.iceblood/init.sql` or `ICEBERG_CATALOG_URI`, and `--folder` was not passed. Attach a catalog or pass `--folder`. |
| `there is no table at ...` | Target directory has no `metadata/` folder. Verify `--folder` or catalog setup. For standalone files, use a `.parquet`/`.json` path or `read_parquet` / `read_json`. |
| `no files match ...` | Glob pattern matched zero files. Pass `allow_empty = true` if empty matches should return zero rows. |
| `status 403, and no AWS credentials were found: ...` | No credentials were found; the message lists each checked location in order. |
| `two catalogs have a table at ...` | See [several catalogs](#credential-vending-and-remote-signing). |
| `the catalog names ... for this table, and your own keys go only to ...` | The catalog's endpoint is plain `http://` on another machine. If you trust it, set it as `AWS_ENDPOINT_URL` or a secret's `ENDPOINT`. |
| `status 403` | Credentials were rejected or lack permissions for the bucket/prefix. Check for stale `AWS_ACCESS_KEY_ID` env vars shadowing a valid profile. |
| `status 400` | Usually a missing/expired session token or a region mismatch with the endpoint. |
| `can't connect` | Check `AWS_ENDPOINT_URL`, `ICEBERG_CATALOG_URI`, proxy settings, or firewall rules. For self-signed/internal CAs, set `AWS_CA_BUNDLE`. |

> [!NOTE]
> Aside from public Google Cloud Storage objects, cloud backends have primarily been verified against emulators and simulators. Failures against live cloud services may indicate a bug in iceblood.
