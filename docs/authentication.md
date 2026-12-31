# Authentication and access control

By default `iceblood serve` knows no users: whoever has `ICEBLOOD_TOKEN` may do everything that the server allows. `--auth-config FILE` (or `ICEBLOOD_AUTH_CONFIG`) lets several people and programs in, tells them apart, and decides whether each may read, write, or hold transactions, and [on which tables](#table-access).

| Way to sign in | For | Sent as |
|---|---|---|
| [Identity provider](#identity-providers) (OIDC) | People and services that already have tokens | `Authorization: Bearer <JWT>` |
| [API key](#api-keys) | Programs | `Authorization: Bearer <key>` |
| [User and password](#users-and-passwords) | Clients that know nothing else, those for [PostgreSQL](postgresql.md) and [Arrow Flight](flight.md) among them | `Authorization: Basic` |
| [Browser](#signing-in-with-a-browser) | People at a terminal | `iceblood login` |
| `ICEBLOOD_TOKEN` | The administrator: every scope | `Authorization: Bearer <token>` |

Without an `access` section, whoever has `query:execute` reads everything that the server's catalog credentials can. Add `access` to restrict tables and views by caller.

## Quick start

```sh
echo 'correct horse battery staple' | iceblood auth hash-password
```

```json
{"salt":"kq0hUzVxvYbq5kTnq9eH1A==","iterations":10000,"stored_key":"…","server_key":"…"}
```

Put that and an API key into `auth.json`:

```json
{
  "users": {
    "ana": {"salt": "…", "iterations": 10000, "stored_key": "…", "server_key": "…", "scopes": ["query:execute"]}
  },
  "api_keys": {
    "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08": {"subject": "loader", "scopes": ["query:execute", "query:mutate"]}
  }
}
```

```sh
iceblood serve --allow-writes --auth-config auth.json --listen 0.0.0.0:8123 --cert cert.pem --key key.pem
curl -u ana https://sql.example.com:8123/v1/auth/whoami
```

The server reads the file once, when it starts. An unknown key, a wrong type, an unknown scope or a name that appears twice stops it with an error.

## Scopes

| Scope | Allows |
|---|---|
| `query:execute` | Queries, and lists of tables |
| `query:mutate` | Statements that change something, and transactions. The server needs `--allow-writes` too |
| `transaction:manage` | [Transactions](protocol.md#transactions), also without `query:mutate` |

Without `query:mutate`, statements run on tables that can't be written, so `EXPLAIN ANALYZE DELETE` and `nextval` fail as well.

Users and API keys name their scopes. `rules` gives scopes to everyone who matches, whatever they signed in with. All conditions of a rule must hold, and a caller gets the scopes of all rules that match:

```json
"rules": [
  {"provider": "oidc:corp", "group": "analysts", "scopes": ["query:execute"]},
  {"provider": "oidc:corp", "group": "role:engineer", "scopes": ["query:execute", "query:mutate"]},
  {"tenant": "acme", "scopes": ["query:execute"]}
]
```

`provider` is `oidc:NAME`, `api-key` or `local` (users with passwords). `subject`, `tenant` and `group` compare exactly.

At `/mcp`, `query:execute` allows the tools that read, and `query:mutate` those that write.

## Identity providers

```json
"oidc": [{
  "name": "corp",
  "issuer": "https://idp.example.com",
  "audiences": ["https://sql.example.com"],
  "groups_claim": "groups",
  "roles_claim": "roles",
  "required_claims": {"email_verified": true}
}]
```

A token is accepted if its `iss` is exactly `issuer`, one of its `aud` is in `audiences`, and a current key of the provider signed it. It counts until its `exp`. `scope` in a token means nothing here: scopes come from `rules`.

| Key | Default | Meaning |
|---|---|---|
| `name`, `issuer`, `audiences` | required | |
| `algorithms` | `RS256`, `ES256` | Also `RS384`, `RS512`, `PS256`, `PS384`, `PS512`, `ES384` |
| `subject_claims` | `["sub"]` | The first of these that the token has names the caller. Microsoft Entra: `["oid", "sub"]` |
| `groups_claim`, `roles_claim` | none | Claims with a list. The role `x` becomes the group `role:x`; a group with such a name is ignored |
| `tenant_claim`, `email_claim` | `tenant_id`, `email` | |
| `required_claims` | none | Claims that must have exactly this value |
| `access_token_type`, `token_use` | any | The `typ` that the token's header must have (`at+jwt`), and the claim `token_use` (Amazon Cognito) |
| `discovery_url`, `jwks_uri`, `jwks` | from `issuer` | Where the keys are, or the keys themselves |
| `allow_http` | `false` | Allows `http://` beyond this machine, for tests |

[`--oauth-issuer`](mcp.md#oauth) keeps working beside this file; its tokens count only at `/mcp`.

## API keys

The key of each entry is the API key itself, with at least 16 characters and no dots, or `sha256:` and its SHA-256 in hexadecimal, which keeps it out of the file:

```sh
key=ib_$(openssl rand -hex 24); echo $key; printf %s $key | sha256sum
```

An entry takes `subject`, `scopes`, `tenant_id`, `groups` and `admin`.

## Users and passwords

`iceblood auth hash-password` reads a password from standard input and prints what the file needs. It can't be turned back into the password. An entry takes `scopes`, `tenant_id`, `email`, `groups` and `admin` too.

After 5 wrong passwords for a user from one address, further tries wait: a second at first, 15 minutes at most (30 seconds from private addresses). They get status 429.

Checking a password takes a few milliseconds of CPU by design. The server remembers for a minute that one was right. Clients that send many requests do better with a token:

```sh
curl -u ana -X POST https://sql.example.com:8123/auth/token
```

### Temporary passwords

For a client that takes only a user and a password, someone who signed in another way can get a pair for a few minutes. It has the caller's identity and scopes, and ends with the credential that asked for it:

```json
"temporary_passwords": {"ttl_seconds": 300, "max_credentials": 1024, "max_per_caller": 4}
```

```sh
curl -X POST -H "Authorization: Bearer $JWT" https://sql.example.com:8123/auth/temporary-password
```

## Short-lived tokens

With `capability`, `POST /auth/token` answers any of the credentials above with a token of the server's own. It lasts `ttl_seconds` (60, at most 300) and never longer than the credential, keeps the caller's scopes, and can't be exchanged again. Other servers with the public key accept it without knowing the provider.

```json
"capability": {
  "issuer": "https://sql.example.com/tokens",
  "audience": "iceblood",
  "ttl_seconds": 60,
  "signing_jwk": {"kty": "EC", "crv": "P-256", "kid": "2026-12", "x": "…", "y": "…", "d": "…"}
}
```

`iceblood auth gen-key --kid 2026-12` prints `signing_jwk`, and `verify_jwks` for servers that only accept such tokens. To change the key, list the old public key in `verify_jwks` until its tokens have ended.

## Signing in with a browser

```sh
iceblood login --endpoint https://sql.example.com --output session.json
```

opens the provider's page and writes the token to a new file with mode `0600`. On a machine without a browser, `--no-open` prints the address and asks for the code that the page shows at the end.

The server needs `capability`, the provider in `oidc`, and a client registered there with the redirect URI below. Add its `client_id` to the provider's `audiences`, because ID tokens are issued to the client:

```json
"browser_sso": {
  "profile": "corp",
  "client_id": "iceblood",
  "authorization_endpoint": "https://idp.example.com/authorize",
  "token_endpoint": "https://idp.example.com/token",
  "redirect_uri": "https://sql.example.com/auth/browser/callback"
}
```

`client_secret` and `scopes` (`openid`, `profile`, `email`) are optional.

## Table access

An optional `access` list in `--auth-config` restricts which tables and views each caller may read or change. Without `access`, nothing changes. When `access` is present (including `[]`), access defaults to deny; rules only allow.

```json
"access": [
  {"group": "analysts", "tables": ["iceberg.sales.*"], "rights": ["select"]},
  {"provider": "oidc:corp", "group": "role:etl", "tables": ["iceberg.sales.events"], "rights": ["select", "insert", "change"]},
  {"subject": "schema-owner", "tables": ["iceberg.staging.*"], "rights": ["select", "insert", "change", "own"]}
]
```

Groups take the place of roles: put a user or an API key into `groups`, or take them from the identity provider with `groups_claim` and `roles_claim`, and give the rights to the group. For example, analysts who read one schema, and a loader that also writes to it:

```json
{
  "users": {
    "ana": {"salt": "…", "iterations": 10000, "stored_key": "…", "server_key": "…", "groups": ["analysts"], "scopes": ["query:execute"]},
    "etl": {"salt": "…", "iterations": 10000, "stored_key": "…", "server_key": "…", "groups": ["loaders"], "scopes": ["query:execute", "query:mutate"]}
  },
  "access": [
    {"group": "analysts", "tables": ["iceberg.sales.*"], "rights": ["select"]},
    {"group": "loaders", "tables": ["iceberg.sales.*"], "rights": ["select", "insert", "change"]}
  ]
}
```

| Statement | `ana` | `etl` |
|---|---|---|
| `SELECT * FROM sales.orders` | Rows | Rows |
| `INSERT INTO sales.orders ..` | Refused: no `query:mutate` | Inserts |
| `DROP TABLE sales.orders` | Refused: no `query:mutate` | Refused: no `own` right |
| `SELECT * FROM hr.salaries` | `there is no table hr.salaries` | `there is no table hr.salaries` |

A caller needs both the scope and the right. There are no `CREATE ROLE`, `GRANT` or `REVOKE` statements: change the file and restart the server.

Each rule matches callers with the same fields as `rules` (`provider`, `subject`, `tenant`, `group`, where OIDC roles are `role:NAME`), a list of `tables` patterns, and a list of `rights`:

| Right | Allows |
|---|---|
| `select` | Reading rows, views, materialized views, time travel (`AT`), `table_changes`, metadata tables, `DESCRIBE`, `SUMMARIZE`, `EXPLAIN`, `SHOW CREATE`, `SHOW INDEXES` |
| `insert` | `INSERT INTO` |
| `change` | `UPDATE`, `DELETE`, `MERGE` (`UPDATE`/`DELETE` clauses), `TRUNCATE`, `INSERT OVERWRITE`, `REFRESH MATERIALIZED VIEW` |
| `own` | `CREATE`, `ALTER`, `DROP`, `RENAME`, `COMMENT`, `REFRESH MATERIALIZED VIEW`, indexes, triggers, branch/tag/sort-order DDL, stored sequences |

`change` operations and `MERGE` also require `select` on the target table. `MERGE` requires `insert` and `change` for the clauses it uses, plus `select` on its source. `INSERT ... SELECT`, `CREATE TABLE AS`, and `CREATE MATERIALIZED VIEW` require `select` on every table they read. `REFRESH MATERIALIZED VIEW` requires `select` and either `change` or `own` on the materialized view, plus `select` on every source relation it reads; internal storage-table writes check the materialized view's own name, while direct reads or writes to `<name>__storage` check the storage table's name. `nextval` requires `insert` or `change` on the sequence and `setval` requires `change`, with patterns matching sequences as they do tables. Views and materialized views run with invoker rights: reading either (including from a fresh materialized view's storage table) requires `select` on the view and on every table it reads. If the caller lacks a right on one of them, the error names only the view. The `sql` of a view in `duckdb_views()` and `pg_views`, of a materialized view in `pg_matviews`, `SHOW CREATE`, and of a trigger in `duckdb_triggers()`, is NULL (or refused for `SHOW CREATE`) unless the caller has a right on every relation in it. `CREATE SCHEMA` and `DROP SCHEMA` require `own` via a wildcard covering that schema (`catalog.schema.*`). `IDENTIFIER(...)` and `EXECUTE IMMEDIATE` resolve their target and inner statement before access checks, and `EXECUTE IMMEDIATE` and `DO` blocks always require the `query:mutate` scope regardless of what is inside (with every inner statement and query expression checked against the caller's access rules).

Table patterns match fully resolved `catalog.namespace.table` names ASCII case-insensitively after filling in the current catalog, schema, and `search_path`. `*` matches a single name part, or the rest of the name when it is the final part (`iceberg.sales.*` covers nested schemas under `sales`; `*` covers all tables). Unknown keys, partial wildcards, short patterns without `*`, deny rules, row filters and column masks are rejected at startup.

`ICEBLOOD_TOKEN` and callers with `"admin": true` (on a user, API key, or matched `rules` entry) bypass `access`. When `access` is configured, files, URLs, `read_parquet`/`read_csv`/`read_json`/`read_xml`/`glob`, `COPY` to or from a path, `EXPORT`/`IMPORT`/`COPY FROM DATABASE`, `ATTACH`/`DETACH`, `CREATE SECRET`/`DROP SECRET`, `duckdb_secrets()`, `SET`/`RESET`/`PRAGMA` options reaching storage, extensions, logging or profiling, `CALL`, log tables (`duckdb_logs*`), and HTTP profiling (`Iceblood-Profile`, `/v1/query/<id>/profile`) are admin-only.

Listings (`SHOW TABLES`, `SHOW ALL TABLES`, `information_schema`, `duckdb_tables()` and siblings, `pg_catalog`, `GET /v1/tables`, MCP `list_tables`, Arrow Flight `ListFlights` and `CommandGetTables`) omit tables on which the caller holds no right. Statements naming a table on which the caller holds no right return the same error (HTTP 404, SQLSTATE `42P01`, `there is no table <name>`) as a nonexistent table.

## Who is asking

Queries can use the caller's identity:

```sql
SELECT current_user, iceblood_principal_tenant(), iceblood_principal_groups();
INSERT INTO audit.events SELECT now(), current_user, 'export';
```

| Function | Result |
|---|---|
| `current_user`, `session_user`, `user`, `current_role` | The subject |
| `iceblood_principal_id()` | Subject and provider: `oidc~corp~u123`, `api-key~loader`, `local~ana` |
| `iceblood_principal_subject()`, `iceblood_principal_provider()`, `iceblood_principal_tenant()`, `iceblood_principal_email()` | Text, empty where nothing is known |
| `iceblood_principal_kind()` | `human` or `service` |
| `iceblood_principal_groups()` | Groups, separated by commas |

Callers see only their own queries, results, transactions and MCP tasks. Others get 404 for them, except that `ICEBLOOD_TOKEN` is one caller, however many use it.

Use [HTTPS](server.md#deployment) wherever these credentials cross a network.
