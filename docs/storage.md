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

- **Override or skip `init.sql`**: Pass `--init PATH` (or set `ICEBLOOD_INIT=PATH`) to load a different file, or `--no-init` to skip startup files. Only `ATTACH`, `DETACH`, `USE`, `CREATE SECRET`, and `DROP SECRET` statements are permitted in `init.sql`.
- **Inline session setup**: In the CLI (not the HTTP server), you can also run `ATTACH`, `CREATE SECRET`, and `USE` inline in a semicolon-separated statement list.
- **Lazy connections**: Attached catalogs are not contacted until a query references them.
- **Inspecting catalogs**: Run `SHOW DATABASES` to list attached catalogs and `SHOW SCHEMAS [FROM catalog]` to list namespaces.

#### `ATTACH` and `CREATE SECRET` options

Secrets must use `TYPE iceberg` (storage credentials come from the catalog or cloud provider credential chains). Named secrets can be referenced via `SECRET 'name'`; if a single unnamed/default secret exists and `ATTACH` specifies no inline auth options, it is applied automatically.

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
| `SECRET` | Name of a `CREATE SECRET` entry to inherit settings from |

#### DuckDB Iceberg documentation compatibility

Statements from DuckDB's Iceberg catalog guides generally run unchanged, with three notes:
- `INSTALL` and `LOAD` for DuckDB's Iceberg and storage extensions are accepted as no-ops (all functionality is built in).
- `CREATE SECRET (... TYPE s3 ...)` supports `PROVIDER credential_chain` (with optional `REGION`); static AWS keys should be configured via environment variables or AWS profiles (see [AWS credentials](#aws-credentials)).
- DuckDB-internal settings (such as `SUPPORT_NESTED_NAMESPACES` or `MAX_TABLE_STALENESS`) are ignored; unsupported settings (such as `READ_ONLY`) fail with an error naming the setting.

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
- **Compatibility testing**: Tested against **Apache Polaris** and **Lakekeeper** (with and without OAuth, vended credentials, and remote signing), with results verified against DuckDB.

## Table name resolution and `--folder` mode

Catalog sources apply in the following precedence order (later overrides earlier):

1. `~/.iceblood/init.sql` (or `--init` / `ICEBLOOD_INIT`, unless `--no-init` is passed). The first attached catalog becomes active unless `USE` selects another.
2. `ICEBERG_CATALOG_URI` (if set): attaches catalog `iceberg` and makes it active.
3. `--folder PATH_OR_URL`: switches unqualified table lookups to a directory-backed warehouse (local filesystem or object-store prefix) with no catalog.
4. `--namespace NAME`: overrides the active namespace when querying through a catalog.

Name resolution rules:
- **With an attached catalog**: `catalog.namespace.table`, `namespace.table` (in the active catalog), or `table` (in the active catalog and namespace).
- **With `--folder`**: `orders` maps to `<folder>/orders`, and `sales.orders` maps to `<folder>/sales/orders`. Table versions are read from `metadata/version-hint.text`; if absent, iceblood lists the `metadata/` directory to find the latest metadata file.
- **Quoted paths and URLs**: Double-quoted or single-quoted paths/URLs can reference a directory-backed Iceberg table directly, or standalone [Parquet](parquet.md) and [JSON](json.md) files.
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
- **Custom CA certificates**: Set `AWS_CA_BUNDLE` to trust a custom PEM CA bundle (applies to all stores).
- **Token refresh**: Expiring credentials are refreshed automatically during long scans.
- **Testing status**: GCS and Azure were tested against `fake-gcs-server` (reads only, as it lacks XML API uploads), Azurite, and a local signature/token-expiry mock server ([tests/cloud-stores](../tests/cloud-stores)), not live GCS/Azure accounts. Google Workload Identity Federation (`external_account` credential files) is not supported.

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
| `status 403` | Credentials were rejected or lack permissions for the bucket/prefix. Check for stale `AWS_ACCESS_KEY_ID` env vars shadowing a valid profile. |
| `status 400` | Usually a missing/expired session token or a region mismatch with the endpoint. |
| `can't connect` | Check `AWS_ENDPOINT_URL`, `ICEBERG_CATALOG_URI`, proxy settings, or firewall rules. For self-signed/internal CAs, set `AWS_CA_BUNDLE`. |

> [!NOTE]
> Aside from public Google Cloud Storage objects, cloud backends have primarily been verified against emulators and simulators. Failures against live cloud services may indicate a bug in iceblood.
