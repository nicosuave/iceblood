# MCP server

iceblood offers its tables and notebooks to AI models over the [Model Context Protocol](https://modelcontextprotocol.io). `iceblood mcp` is started by the client and talks over standard input and output. [`iceblood serve`](server.md) offers the same tools at `/mcp`.

## Quick start

For Claude Code, with the catalogs of `~/.iceblood/init.sql`:

```sh
claude mcp add iceblood -- iceblood mcp
claude mcp add iceblood -- iceblood mcp --notebooks ~/notebooks           # with notebooks
claude mcp add iceblood -- iceblood mcp --folder s3://bucket/warehouse    # tables of a directory, without a catalog
```

Other clients take the same command in their configuration:

```json
{"mcpServers": {"iceblood": {"command": "iceblood", "args": ["mcp", "--notebooks", "/home/me/notebooks"]}}}
```

The [notebook window](notebook.md#ai-clients) shows both for its own folder and tables, ready to copy.

To share one server and its caches between clients, connect them to `iceblood serve`:

```sh
ICEBLOOD_TOKEN=secret iceblood serve --notebooks /srv/notebooks
claude mcp add --transport http iceblood http://127.0.0.1:8123/mcp --header "Authorization: Bearer secret"
```

Connectors on claude.ai sign in with [OAuth](#oauth) instead.

## Tools

| Tool | Offered | Description |
|---|---|---|
| `list_tables` | Always | Tables, views, and schemas of a schema or catalog |
| `describe_table` | Always | Columns, types, and the `CREATE` statement with the partitioning |
| `query` | Always | Runs one statement that only reads. Returns `max_rows` rows, 100 by default and 10,000 at most |
| `explain` | Always | The plan; with `analyze`, the plan of a run with times and row counts |
| `execute` | `--allow-writes` | Runs one statement that changes tables. Each commits by itself |
| `list_notebooks`, `read_notebook` | `--notebooks` | Notebooks of the directory, and the cells of one |
| `create_notebook`, `edit_notebook` | `--notebooks` | Writes a notebook, or inserts, replaces, deletes, and moves cells, at most 1,000 in a call |
| `run_notebook` | `--notebooks` | Runs cells and returns the first rows of each |

- **Results** are JSON with column names, types, and rows. A query without a `LIMIT` gets one, so it can stop early. Results, plans, and definitions end at 64 KB and values at 2,000 bytes, with their full length behind them. `truncated` says that rows are missing. A row that is too wide has values of 20 bytes in its last columns. Decimals, dates, nested values, and integers of 16 digits or more are strings.
- **No session**: `SET`, `USE`, temporary tables, and transactions end with the call.
- **Annotations** mark tools that only read, so clients can run `query` without asking and ask for `execute`.
- **Resources**: `iceblood://table/{name}` and `iceblood://notebook/{path}`.

## Notebooks

`--notebooks DIR` lets models read, run, create, and change the `.sql` and `.sqlnb` [notebooks](notebook.md) below `DIR`. A notebook window that has the file open shows edits within two seconds and keeps [versions](notebook.md#saving-and-version-history) to go back to.

- **Conflicts**: An edit names the version of the file that was read. If it has changed since, the edit is refused. Servers with the same directory take turns, except on Windows.
- **Runs** return results to the model and store nothing. Each cell runs by itself, with the statements of the cells that it reads as CTEs, so `SET`, `ATTACH`, and temporary tables of one cell don't reach the next.
- **Inputs** have their defaults unless the call gives other values.

## Skills

The server has [skills](https://github.com/modelcontextprotocol/ext-skills): instructions that a client loads when a task needs them. Claude Code lists them as `/iceblood:iceblood-sql` and `/iceblood:iceblood-notebook`, and asks before it uses a new version.

| Skill | Content |
|---|---|
| `iceblood-sql` | Exploring tables, the dialect, snapshots, metadata tables, slow queries |
| `iceblood-notebook` | Cells, inputs, charts, and how to structure a report. With `--notebooks` |

## Long queries

A call that takes longer than 5 s becomes a [task](https://github.com/modelcontextprotocol/ext-tasks) if the client supports them: the client gets an id, goes on, and asks for the result later. Finished tasks are kept in memory for an hour, 256 at most. For other clients the call stays open and reports progress every 2 s if they ask for it.

Calls wait for their turn in the same line as other queries, and short ones pass long ones on its [places for trials](server.md#sizing), within [`--max-waiting` and `--wait-timeout`](server.md#server-options). At most 192 are under way at once. Tools that run no statement have threads of their own, so they don't wait behind long queries.

Cancelling a call or task, or closing its connection, cancels the query.

## OAuth

`iceblood serve` accepts access tokens of an OAuth 2.1 or OpenID Connect provider at `/mcp`, such as Keycloak, Auth0, Okta, or Entra ID. It publishes where to get them, so a client needs only the address:

```sh
iceblood serve --listen 127.0.0.1:8123 --allow-writes \
  --oauth-issuer https://auth.example.com/realms/data --public-url https://sql.example.com
```

Here a reverse proxy serves `https://sql.example.com` and forwards to port 8123; `--cert` and `--key` do without one. The connector's URL on claude.ai is `https://sql.example.com/mcp`, exactly as in `--public-url`.

Set up at the provider:

- **Client**: let clients register themselves (dynamic registration or client ID metadata documents), or register one and enter its ID in the connector's advanced settings. The redirect URI of claude.ai is `https://claude.ai/api/mcp/auth_callback`.
- **Audience**: tokens need `https://sql.example.com/mcp` in `aud`. Keycloak adds it with an audience mapper in the client scope. If the provider has names of its own, pass them with `--oauth-audience`.
- **Scopes**: `iceblood.read` for all requests, and `iceblood.write` for `execute`, for notebook edits, and for notebook runs that change tables. The provider decides who gets which. `iceblood.write` includes the other and allows nothing that `--allow-writes` or `--notebooks` doesn't.

Tokens have to be JWTs signed with RSA or with ECDSA on P-256 or P-384; opaque tokens are refused. The signature, `iss`, `aud`, `exp`, and `nbf` are checked with the provider's public keys, which are fetched every 10 minutes and count for an hour if it can't be reached. A revoked token therefore works until it expires, so give tokens short lives. `HTTPS_PROXY` and `AWS_CA_BUNDLE` apply to these requests.

With standalone `--oauth-*` flags alone, all users read with the credentials of the server's catalogs: scopes separate reading from writing, not tables. For per-caller table access rules on `/mcp` and unified OIDC, API-key, and password authentication across HTTP, PostgreSQL, Flight SQL, and MCP, use [`--auth-config`](authentication.md). Users can't see each other's [tasks](#long-queries). `ICEBLOOD_TOKEN` still works at `/mcp` if set when `--auth-config` is not configured.

## Security

- **Rights** are those of [`iceblood serve`](server.md#security): without `--allow-writes` nothing changes tables, and without `--allow-paths` statements can only name tables. The model can read all that the credentials of the attached catalogs can. Give it a read-only role where that is too much.
- **Notebooks**: `--notebooks` allows writing notebook files, also without `--allow-writes`. Paths outside the directory, hidden files, and symbolic links are refused.
- **Content of tables is untrusted**: a value can contain text that tries to instruct the model. Don't combine `--allow-writes` with data that others can write unless the client asks before each `execute`.
- **HTTP**: a token is required beyond the loopback interface. `/mcp` refuses requests of web pages from other origins, with a token as well. For users of their own, see [OAuth](#oauth).

## Options

`iceblood mcp` takes the [options of `iceblood serve`](server.md#server-options) except `--listen`, `--pg-listen`, `--flight-listen`, `--cert`, `--key`, `--auth-config`, and those for OAuth. It runs 4 queries at once by default (`--queries`), in processes of their own: a query that crashes or runs out of memory fails without ending the server. Messages go to standard error.

## Protocol versions

The server speaks 2026-07-28, and 2025-11-25 and 2025-06-18 with clients that begin with `initialize`. Tasks need a client that speaks 2026-07-28. [Research](research/mcp.md) has the details, client support, and deviations.
