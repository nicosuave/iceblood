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

To share one server and its caches between clients, connect them to `iceblood serve`:

```sh
ICEBLOOD_TOKEN=secret iceblood serve --notebooks /srv/notebooks
claude mcp add --transport http iceblood http://127.0.0.1:8123/mcp --header "Authorization: Bearer secret"
```

## Tools

| Tool | Offered | Description |
|---|---|---|
| `list_tables` | Always | Tables, views, and schemas of a schema or catalog |
| `describe_table` | Always | Columns, types, and the `CREATE` statement with the partitioning |
| `query` | Always | Runs one statement that only reads. Returns `max_rows` rows, 100 by default and 10,000 at most |
| `explain` | Always | The plan; with `analyze`, the plan of a run with times and row counts |
| `execute` | `--allow-writes` | Runs one statement that changes tables. Each commits by itself |
| `list_notebooks`, `read_notebook` | `--notebooks` | Notebooks of the directory, and the cells of one |
| `create_notebook`, `edit_notebook` | `--notebooks` | Writes a notebook, or inserts, replaces, deletes, and moves cells |
| `run_notebook` | `--notebooks` | Runs cells and returns the first rows of each |

- **Results** are JSON with column names, types, and rows. A query without a `LIMIT` gets one, so it can stop early. Results end at 64 KB and values at 2,000 bytes; `truncated` says that rows are missing. Decimals, dates, nested values, and integers of 16 digits or more are strings.
- **No session**: `SET`, `USE`, temporary tables, and transactions end with the call.
- **Annotations** mark tools that only read, so clients can run `query` without asking and ask for `execute`.
- **Resources**: `iceblood://table/{name}` and `iceblood://notebook/{path}`.

## Notebooks

`--notebooks DIR` lets models read, run, create, and change the `.sql` and `.sqlnb` [notebooks](notebook.md) below `DIR`. A notebook window that has the file open shows edits within two seconds and keeps [versions](notebook.md#saving-and-version-history) to go back to.

- **Conflicts**: An edit names the version of the file that was read. If it has changed since, the edit is refused.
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

Cancelling a call or task, or closing its connection, cancels the query.

## Security

- **Rights** are those of [`iceblood serve`](server.md#security): without `--allow-writes` nothing changes tables, and without `--allow-paths` statements can only name tables. The model can read all that the credentials of the attached catalogs can. Give it a read-only role where that is too much.
- **Notebooks**: `--notebooks` allows writing notebook files, also without `--allow-writes`. Paths outside the directory, hidden files, and symbolic links are refused.
- **Content of tables is untrusted**: a value can contain text that tries to instruct the model. Don't combine `--allow-writes` with data that others can write unless the client asks before each `execute`.
- **HTTP**: a token is required beyond the loopback interface. `/mcp` refuses requests of web pages from other origins, with a token as well. There is no OAuth: clients that support nothing else, such as connectors on claude.ai, need a proxy that adds it.

## Options

`iceblood mcp` takes the [options of `iceblood serve`](server.md#server-options) except `--listen`, `--cert`, and `--key`. It runs 4 queries at once by default (`--queries`), in processes of their own: a query that crashes or runs out of memory fails without ending the server. Messages go to standard error.

## Protocol versions

The server speaks 2026-07-28, and 2025-11-25 and 2025-06-18 with clients that begin with `initialize`. Tasks need a client that speaks 2026-07-28. [Research](research/mcp.md) has the details, client support, and deviations.
