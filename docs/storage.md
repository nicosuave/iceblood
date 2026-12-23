# Storage and catalogs

How iceblood finds a table, how it signs in to the store that holds it, and what to check when it can't.

## Iceberg REST catalogs

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret   # or ICEBERG_CATALOG_TOKEN
iceblood "select count(*) from sales.lineitem"
iceblood tables
```

`ICEBERG_CATALOG_SCOPE` and `ICEBERG_CATALOG_OAUTH2_SERVER_URI` adjust how the credential is traded
for a token. For AWS, set `ICEBERG_CATALOG_AWS_SERVICE` to `glue` or `s3tables` instead, and
`ICEBERG_CATALOG_AWS_REGION` if it differs from `AWS_REGION`. Storage credentials that the catalog
hands out, for S3, Google or Azure, are used for that table's objects only and renewed before they run out.

A catalog that hands out none but offers remote signing signs each storage request instead, which costs a
round trip to it. Both ways were run against Lakekeeper, with and without OAuth, and 32 queries gave the same
answers as DuckDB.

## How a name becomes a table

With `ICEBERG_CATALOG_URI` set, names are looked up in that [catalog](#iceberg-rest-catalogs), as `namespace.table`.

Without a catalog, or with `--warehouse`, a table is a directory under the one that `--warehouse` names (the current
directory by default): `orders`, or
`sales.orders` for `sales/orders`. In quotes a name can also be a path or a URL, of a table's directory or of
[Parquet files](parquet.md) that end in `.parquet`.

The directory's `metadata/version-hint.text` tells the table's version. Without one, the newest metadata
file in it counts, which in a store takes a listing.

## Stores

Tables can be in any of these stores. All but web servers can be written to:

| Store | URLs | Credentials, the first that is there |
|---|---|---|
| S3 and compatible stores | `s3://bucket/key` | the ones that AWS's own tools would find, see [below](#credentials-for-aws) |
| Google Cloud Storage | `gs://bucket/key` | `CLOUDSDK_AUTH_ACCESS_TOKEN`; a service account's or gcloud user's file, named by `GOOGLE_APPLICATION_CREDENTIALS` or where gcloud keeps it; the machine's service account at Google |
| Azure Blob Storage and Data Lake Storage Gen2 | `abfss://container@account.dfs.core.windows.net/key`, `az://container/key` | `AZURE_STORAGE_CONNECTION_STRING`; `AZURE_STORAGE_ACCOUNT` with `AZURE_STORAGE_SAS_TOKEN` or `AZURE_STORAGE_KEY`; `AZURE_STORAGE_TOKEN`; `AZURE_TENANT_ID` and `AZURE_CLIENT_ID` with `AZURE_CLIENT_SECRET` or `AZURE_FEDERATED_TOKEN_FILE`; the machine's managed identity at Azure |
| Any web server that serves ranges | `https://host/path` | none. Redirects are followed |

Without credentials, public buckets and containers still work. `AWS_ENDPOINT_URL` selects R2 or another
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
| `there is no table at ...` | The directory has no `metadata` directory. Check `--warehouse`, and that `ICEBERG_CATALOG_URI` is set if the table is in a catalog. Files that no table knows need a path ending in `.parquet` or `read_parquet` |
| `no files match ...` | The pattern matched nothing |
| `status 403, and no AWS credentials were found: ...` | The rest of the message says each place that was looked in |
| `status 403` | Credentials were found and refused, or don't cover this object. The first source that is there is used, so an old `AWS_ACCESS_KEY_ID` in the environment hides a good profile |
| `status 400` | Often a session token missing or run out, or a region that doesn't match the endpoint |
| `can't connect` | The address: `AWS_ENDPOINT_URL`, `ICEBERG_CATALOG_URI`, a proxy or a firewall |

Certificates that your system doesn't trust, as of a self-hosted store, go in `AWS_CA_BUNDLE`.

Only public objects on Google Cloud Storage have been read from a real cloud service. Everything else has run against
emulators and stand-ins, so a failure on a real service may well be a bug here.
