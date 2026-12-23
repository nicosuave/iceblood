# Storage and catalogs

How iceblood finds a table, how it signs in to the store that holds it, and what to check when it can't.

## Iceberg REST catalogs

Catalogs are attached with SQL, in the syntax of DuckDB's Iceberg extension. Put the statements into
`~/.iceblood/init.sql`, which runs before every command and when `iceblood serve` starts:

```sql
-- ~/.iceblood/init.sql
CREATE SECRET (TYPE iceberg, CLIENT_ID 'id', CLIENT_SECRET getenv('CATALOG_SECRET'));
ATTACH 'sales' AS prod (TYPE iceberg, URI 'https://catalog.example.com/api/catalog');
USE prod.shop;
```

Each `ATTACH` gives a catalog a name, and a query can read from and write to several:

```sql
insert into dev.shop.orders select * from prod.shop.orders where placed_at >= '2026-12-01';
```

- `USE catalog` or `USE catalog.namespace` chooses where other names are looked up. Without it, that is the first catalog attached.
- `DETACH`, `DROP SECRET`, `SHOW DATABASES` and `SHOW SCHEMAS FROM catalog` do what they say.
- Attaching contacts nobody. The first query that needs a catalog signs in, so one that is down is in nobody's way.
- `getenv('NAME')` takes a value from a variable. Use it for every key and token, so that none is in the file. If one has to be,
  see to it that only you can read the file. No error, plan or log repeats what a secret holds.
- `--init PATH` or `ICEBLOOD_INIT` names another file, and `--no-init` runs none. Only statements like these can be in it.
- The statements also work in a query's text: `iceblood "attach ...; select ..."`. A server takes them only from its file,
  and **its clients can read every catalog in there**.

### Settings

| In `ATTACH` or `CREATE SECRET` | |
|---|---|
| `URI` | The catalog's address, up to but not including `/v1`. DuckDB called it `ENDPOINT` before 2.0, which works too |
| `CLIENT_ID`, `CLIENT_SECRET`, `OAUTH2_SERVER_URI`, `OAUTH2_SCOPE` | Trades them for tokens (OAuth client credentials), at the catalog's own address by default. The scope is `catalog` unless you say another |
| `TOKEN` | A bearer token |
| `AUTHORIZATION_TYPE` | `oauth2`, `none`, or `sigv4` to sign requests with your [AWS credentials](#credentials-for-aws), with `SIGV4_SERVICE` and `SIGV4_REGION` |
| `ENDPOINT_TYPE` | `glue` or `s3_tables`, instead of a `URI` |
| `SECRET` | Which secret to use. Without it, that is the only one, or the one without a name |
| `DEFAULT_SCHEMA` | The namespace that `USE catalog` chooses, `default` by default |
| `ACCESS_DELEGATION_MODE` | `none` uses your own credentials for storage instead of keys from the catalog |
| `READ_ONLY` | Refuses every statement that would change something in the catalog |
| `EXTRA_HTTP_HEADERS` | `MAP {'name': 'value'}`, sent with each request |
| `STAGE_CREATE_TABLES`, `PURGE_REQUESTED` | `false` for a catalog that can't make a table together with its first rows, and `true` to have the files of a dropped table removed |

What DuckDB's documentation tells you to run for a catalog works here unchanged, apart from this:

- `LOAD` and `INSTALL` of its extensions for Iceberg and storage do nothing, since all of it is built in.
- Secrets last as long as the session. `PERSISTENT` ones are refused, since init.sql makes them each time.
- [Secrets for storage](#keys-in-a-secret) lack a few settings, which are listed there.
- Some settings only steer how DuckDB works and are ignored. Any other one is an error that says where it is.

With `READ_ONLY`, queries work, and so do the procedures that only read and those with `dry_run => true`. Everything else that
names a table, view or namespace of the catalog as its target is refused before it reads or writes anything. It is a guard
against slips: to keep somebody out, give them credentials that can't write.

### For each catalog

```sql
-- Apache Polaris
CREATE SECRET polaris (TYPE iceberg, CLIENT_ID '...', CLIENT_SECRET '...', OAUTH2_SCOPE 'PRINCIPAL_ROLE:ALL');
ATTACH 'catalog_name' AS polaris (TYPE iceberg, URI 'https://host/api/catalog', SECRET polaris);
-- Lakekeeper
CREATE SECRET lakekeeper (TYPE iceberg, CLIENT_ID '...', CLIENT_SECRET '...', OAUTH2_SCOPE 'lakekeeper', OAUTH2_SERVER_URI 'https://idp/token');
ATTACH 'warehouse' AS lakekeeper (TYPE iceberg, URI 'https://host/catalog', SECRET lakekeeper);
-- AWS Glue and S3 Tables, with your AWS credentials
ATTACH '123456789012' AS glue (TYPE iceberg, ENDPOINT_TYPE glue, DEFAULT_REGION 'us-east-1');
ATTACH 'arn:aws:s3tables:us-east-1:123456789012:bucket/name' AS tables (TYPE iceberg, ENDPOINT_TYPE s3_tables);
-- Cloudflare R2 Data Catalog, with the address and warehouse that the bucket's settings show
ATTACH 'account_bucket' AS r2 (TYPE iceberg, URI 'https://catalog.cloudflarestorage.com/account/bucket', TOKEN '...');
```

**Tested:** Apache Polaris 1.7.0 and Lakekeeper, both real servers over a stand-in for S3: reading, writing, views,
branches, maintenance and writers that race ([tests/polaris](../tests/polaris), [tests/lakekeeper](../tests/lakekeeper)).
**Not tested:** Glue, S3 Tables, R2, BigLake, Unity, Nessie and Gravitino. Those settings follow the services' documentation.

### Variables

A catalog can also come from variables, for a container or a script: `ICEBERG_CATALOG_URI`, `_WAREHOUSE`, `_CREDENTIAL`
(`id:secret`) or `_TOKEN`, `_SCOPE`, `_OAUTH2_SERVER_URI`, `_AWS_SERVICE` (`glue` or `s3tables`) and `_AWS_REGION`. It is
called `iceberg` and is the current one, whatever `init.sql` says.

### Keys for storage

Keys that the catalog hands out, for S3, Google or Azure, are used for that table's objects only and renewed before they
run out. A catalog that hands out none but offers remote signing signs each storage request instead, which costs a
round trip to it. If yours does neither, your own [credentials](#stores) are used.

### Keys in a secret

`CREATE SECRET` also takes keys for the [stores](#stores) themselves, for tables without a catalog, or whose catalog hands
out no keys. Best is no key at all, but the credentials that the machine or your profile has. Next best is `getenv()`:

```sql
CREATE SECRET (TYPE s3, PROVIDER credential_chain, PROFILE 'analytics');
CREATE SECRET minio (TYPE s3, KEY_ID getenv('MINIO_KEY'), SECRET getenv('MINIO_SECRET'), ENDPOINT 'minio.example.com:9000', URL_STYLE path, SCOPE 's3://lake/');
CREATE SECRET (TYPE r2, KEY_ID getenv('R2_KEY'), SECRET getenv('R2_SECRET'), ACCOUNT_ID '...', SCOPE 's3://bucket/');
CREATE SECRET (TYPE gcs, KEY_ID getenv('GCS_KEY'), SECRET getenv('GCS_SECRET'));
CREATE SECRET (TYPE azure, CONNECTION_STRING getenv('AZURE_CONNECTION'));
```

| `TYPE` | For | Settings |
|---|---|---|
| `s3` | `s3://` | `KEY_ID`, `SECRET`, `SESSION_TOKEN`, `REGION`, `ENDPOINT`, `URL_STYLE` (`vhost` or `path`), `USE_SSL`. With `PROVIDER credential_chain`: the [usual places](#credentials-for-aws), or only the `PROFILE` named |
| `r2` | `r2://` | the same, and `ACCOUNT_ID` in place of an `ENDPOINT` |
| `gcs` | `gs://` | `KEY_ID` and `SECRET` of an HMAC key, or a `BEARER_TOKEN`; `USER_PROJECT`; `ENDPOINT`. `PROVIDER credential_chain` for the usual places |
| `azure` | `abfss://`, `az://` | `CONNECTION_STRING`; or `ACCOUNT_NAME`, `ENDPOINT` and a `PROVIDER`: `credential_chain`, `managed_identity` (`CLIENT_ID`), `service_principal` (`TENANT_ID`, `CLIENT_ID`, `CLIENT_SECRET`) or `access_token` (`ACCESS_TOKEN`) |

- `SCOPE` narrows a secret to URLs that start with it, and the longest scope that fits counts. A secret comes before the
  variables, and keys that a catalog hands out for a table before every secret.
- Tables on R2 usually call their files `s3://`, so give their bucket as the `SCOPE`. `r2://` works for files and new tables,
  but other engines can't read a table that has it in its metadata.
- A secret of `TYPE s3` for all of AWS, or one named by `SECRET` in `ATTACH`, also signs the requests to Glue and S3 Tables.
- Not supported: `CHAIN`, except `config` with a `PROFILE`, assuming a role by `ASSUME_ROLE_ARN` (use a profile), `VERIFY_SSL`,
  `KMS_KEY_ID`, `SSE_C_KEY`, `REQUESTER_PAYS`, and for Azure certificates, proxies and `OBJECT_ID`. They are errors.

[tests/cloud-stores/keys_in_secrets.py](../tests/cloud-stores/keys_in_secrets.py) checks all of this against stand-ins, and
that no key is ever printed. None of it has run against the real services.

## How a name becomes a table

- `orders` is in the current catalog and namespace, `shop.orders` in the current catalog, and `prod.shop.orders` in `prod`.
- Namespaces can have levels: `a.b.orders`. If `a` is also the name of a catalog, the catalog is meant.
- In quotes a name can also be a path or a URL, of a table's directory or of [Parquet files](parquet.md) that end in `.parquet`.
- With `--folder PLACE`, `orders` and `shop.orders` are directories in that place, on disk or in a store, and no catalog
  is involved. Attached catalogs are still there as `prod.shop.orders`.

In a folder, the directory's `metadata/version-hint.text` tells the table's version. Without one, the newest metadata
file in it counts, which in a store takes a listing.

## Stores

Tables can be in any of these stores. All but web servers can be written to:

| Store | URLs | Credentials, the first that is there |
|---|---|---|
| S3 and compatible stores | `s3://bucket/key`, and `r2://bucket/key` with a [secret](#keys-in-a-secret) | the ones that AWS's own tools would find, see [below](#credentials-for-aws) |
| Google Cloud Storage | `gs://bucket/key` | `CLOUDSDK_AUTH_ACCESS_TOKEN`; a service account's or gcloud user's file, named by `GOOGLE_APPLICATION_CREDENTIALS` or where gcloud keeps it; the machine's service account at Google |
| Azure Blob Storage and Data Lake Storage Gen2 | `abfss://container@account.dfs.core.windows.net/key`, `az://container/key` | `AZURE_STORAGE_CONNECTION_STRING`; `AZURE_STORAGE_ACCOUNT` with `AZURE_STORAGE_SAS_TOKEN` or `AZURE_STORAGE_KEY`; `AZURE_STORAGE_TOKEN`; `AZURE_TENANT_ID` and `AZURE_CLIENT_ID` with `AZURE_CLIENT_SECRET` or `AZURE_FEDERATED_TOKEN_FILE`; the machine's managed identity at Azure |
| Any web server that serves ranges | `https://host/path` | none. Redirects are followed |

A [secret](#keys-in-a-secret) comes before all of these. Without credentials, public buckets and containers still work. `AWS_ENDPOINT_URL` selects R2 or another
S3-compatible store, `STORAGE_EMULATOR_HOST` and `AZURE_STORAGE_ENDPOINT` select an emulator, and
`AWS_CA_BUNDLE` another set of certificates, for every store. Tokens that run out are renewed during a scan.

Google and Azure were run against the emulators fake-gcs-server (reads only, since it lacks the XML API's uploads) and Azurite, and against a stand-in that checks
signatures, tokens and their ends, all in [tests/cloud-stores](../tests/cloud-stores). They have yet to run against the real services. Google's workload
identity federation (`external_account` files) isn't supported.

### Credentials for AWS

They are looked for where the AWS CLI and boto3 look, in the same order. The first that is there is used, and if it
fails, so does the query: nothing further down is tried, so a query never runs as somebody else.

1. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN`
2. The profile's `role_arn` with `source_profile` or `credential_source`, also when that profile assumes a role itself
3. A web identity, as on EKS: `AWS_WEB_IDENTITY_TOKEN_FILE` and `AWS_ROLE_ARN`, or the same in the profile
4. The profile's SSO account and role, with the token that `aws sso login` left behind, which is refreshed as long as it can be
5. Keys in `~/.aws/credentials`
6. The profile's `credential_process`
7. Keys in `~/.aws/config`
8. A container's credentials, as on ECS and with EKS Pod Identity
9. The role of the EC2 machine, by IMDSv2 only

`AWS_PROFILE` chooses the profile, `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` the files. The region comes from
`AWS_REGION`, `AWS_DEFAULT_REGION`, the profile or the EC2 machine, in this order, and a bucket elsewhere is still found.
Addresses can be set as for AWS's tools, with `AWS_ENDPOINT_URL_S3`, `endpoint_url` or a `services` section. All of it
goes for the catalogs of Glue and S3 Tables too. Credentials that end are renewed during a query, and an error
says where they were looked for.

Profiles that ask for an MFA code, and those of `aws login`, need `credential_process = aws configure
export-credentials --profile NAME` in a profile of their own.

[tests/cloud-stores](../tests/cloud-stores) compares this with boto3 for over 1,000 mixtures of settings, against a
stand-in for S3, STS, SSO, containers and EC2 that checks signatures and the ends of keys. It has yet to run against AWS itself.

## When it doesn't work

| Message | What to check |
|---|---|
| `there is no table at ...` | The directory has no `metadata` directory. Check `--folder`. Files that no table knows need a path ending in `.parquet` or `read_parquet` |
| `no catalog is attached` | There is no `~/.iceblood/init.sql` with an `ATTACH`. For tables in a folder give `--folder` |
| `no files match ...` | The pattern matched nothing |
| `status 403, and no AWS credentials were found: ...` | The rest of the message says each place that was looked in |
| `status 403` | Credentials were found and refused, or don't cover this object. The first source that is there is used, so an old `AWS_ACCESS_KEY_ID` in the environment hides a good profile |
| `status 400` | Often a session token missing or run out, or a region that doesn't match the endpoint |
| `can't connect` | The address: the catalog's `URI`, `AWS_ENDPOINT_URL`, a proxy or a firewall |

Certificates that your system doesn't trust, as of a self-hosted store, go in `AWS_CA_BUNDLE`.

Only public objects on Google Cloud Storage have been read from a real cloud service. Everything else has run against
emulators and stand-ins, so a failure on a real service may well be a bug here.
