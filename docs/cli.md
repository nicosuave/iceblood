# Command line

`iceblood` runs SQL statements from an argument, a file, or standard input, and starts the shell, the notebook, the server, and the MCP server. One binary contains all of them.

## Commands

| Command | Description |
|---|---|
| `iceblood` | [Interactive shell](shell.md). If standard input is not a terminal, runs the statements read from it |
| `iceblood [OPTIONS] STATEMENTS` | Runs statements separated by semicolons |
| `iceblood [OPTIONS] --file PATH` | Runs the statements of a file |
| `iceblood tables [NAMESPACE]` | Lists the namespaces of the current catalog, or the tables of a namespace |
| `iceblood notebook [FILE]` | Opens a [notebook](notebook.md) window |
| `iceblood serve [OPTIONS]` | Starts the [HTTP server](server.md), which has its own [options](server.md#server-options) |
| `iceblood login --endpoint URL --output PATH` | [Signs in to a server](authentication.md#signing-in-with-a-browser) through a browser |
| `iceblood auth hash-password`, `iceblood auth gen-key` | Prints what a server keeps of a password, or a key for its tokens, for [`--auth-config`](authentication.md) |
| `iceblood mcp [OPTIONS]` | Offers tables and notebooks to AI models over standard input and output, see [MCP server](mcp.md) |
| `iceblood pipe [OPTIONS]` | A session over standard input and output for language bindings, see the [pipe protocol](pipe.md) |
| `iceblood fetch URL [KB]` | Downloads one object in ranges of 8 MiB, or of `KB`, and prints its length and SHA-256. Tests storage credentials and throughput without a table |
| `iceblood --help`, `iceblood serve --help`, `iceblood mcp --help` | Lists the options |
| `iceblood --version` | Prints the version and the commit that it was built from, as [`version()`](functions.md#version) does |

## Examples

```sh
iceblood "SELECT count(*) FROM shop.orders"                      # catalogs of ~/.iceblood/init.sql
iceblood --folder s3://bucket/warehouse "SELECT * FROM orders"   # tables of a directory, without a catalog
iceblood --file report.sql > report.csv                          # CSV on stdout, timing and errors on stderr
iceblood --mode json "SELECT * FROM shop.orders" | jq '.[0]'     # another output format
iceblood --init prod.sql "SHOW SCHEMAS"                          # another startup file
iceblood --mode trash --repeat 5 --cold --file q.sql             # time a query without printing rows
```

## Output and exit codes

- **Standard output**: Results in the format of `--mode`, by default CSV with a header line. The interactive shell defaults to `duckbox`.
- **Standard error**: Errors, a `time_us=` line with the time of the run in microseconds, from planning to the last byte of output (repeated runs format their rows and drop them), and the output of `--stats` and `--profile`.
- **Errors**: Start with the line and column of the statement text, such as `1:8: there is no column nope`. Statements before the failed one have taken effect, and those after it don't run. To make several changes atomic, use a [transaction](tables.md#transactions).

| Exit code | Meaning |
|---|---|
| `0` | All statements succeeded |
| `1` | A statement failed |
| `2` | Unknown option or invalid value |
| `53` | [Out of memory](performance.md#memory) in a step that can't be interrupted; temporary files are removed |
| `141` | The reader of standard output closed the pipe, as `head` does. Ends by SIGPIPE, without a message and with temporary files removed; statements after it don't run |

## Catalog and output options

| Option | Default | Description |
|---|---|---|
| `--init PATH` | `~/.iceblood/init.sql` | [Startup file](storage.md#configuring-catalogs-with-initsql-and-attach) that attaches catalogs |
| `--no-init` | off | Skip the startup file |
| `--extension PATH[=CONFIG]` | none | Experimental. Load a [trusted native extension](extensions.md) (scalar, aggregate, table, or [row-source](table-sources.md#row-producing-sources) functions) at startup. Repeat for multiple libraries. Disabled in safe mode |
| `--safe-mode` | off | Block external files, URLs, and `ATTACH`, as [`SET enable_external_access = false`](sql.md#session-state) does |
| `--namespace NAME` | from `USE` | Namespace of unqualified table names |
| `--folder PLACE` | none | Resolve table names in a directory or object-store URL [without a catalog](storage.md#table-name-resolution-and---folder-mode) |
| `--file PATH` | none | Run the statements of a file |
| `--mode NAME` | `csv` | [Output format](shell.md#output-formats) |

## Execution and diagnostic options

| Option | Default | Description |
|---|---|---|
| `--workers N` | available cores, at most 64 | Worker threads. At most four per GB of `--memory` by default |
| `--memory MB` | 80% of RAM | [Memory limit](performance.md#memory) of the process, cache included. On macOS, large joins and groupings can be up to 10% slower below 4000 |
| `--temp DIR` | system temp dir | Directory of spilled data |
| `--cache-memory MB` | 25% of RAM, or of `--memory` if less | [In-memory cache](performance.md#caching) of data files, within `--memory` |
| `--disk-cache DIR`, `--disk-cache-size MB` | off, `10000` | [Disk cache](performance.md#local-disk-cache---disk-cache) shared by processes |
| `--explain` | off | Print the plan without running the query |
| `--stats` | off | Print [scan and storage counters](performance.md#cli-diagnostics---explain-and---stats) |
| `--profile`, `--profile-output PATH` | off | Print the [time of each step](performance.md#statement-profiles---profile-and---profile-output), or write it as JSON |
| `--verify-files` | off | [Verify](parquet.md#verifying-files) page checksums, UTF-8 text and decimals of data files |
| `--repeat N`, `--cold` | `1`, off | Run `N` times and print each time; `--cold` drops connections and in-memory caches between runs |

`--distributed` and the options after it in `--help` belong to experimental [distributed queries](distributed.md).

`--fetch-memory`, `--payload`, `--no-page-index`, and `--without` exist for experiments and tests, see [CLI tuning flags](performance.md#cli-tuning-flags).

## Environment variables

| Variable | Description |
|---|---|
| `ICEBLOOD_INIT` | Startup file, as with `--init` |
| `ICEBLOOD_HISTORY` | [History file](shell.md#history) of the shell; an empty value disables it |
| `ICEBLOOD_TOKEN` | Bearer token that [`serve`](server.md#security) requires from clients |
| `ICEBLOOD_AUTH_CONFIG` | Who may use [`serve`](authentication.md), as with `--auth-config` |
| `ICEBLOOD_TRACE_SQL` | SQL text in [traces](tracing.md): `redacted` (default), `off`, or `full` |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | OpenTelemetry Collector that receives [traces](tracing.md) |
| `ICEBERG_CATALOG_*` | [A catalog without a startup file](storage.md#configuring-a-catalog-with-environment-variables) |
| `AWS_*`, `GOOGLE_*`, `AZURE_*` | [Storage credentials and endpoints](storage.md#object-stores) |
| `HTTPS_PROXY` | Proxy for HTTPS requests |
| `NO_COLOR` | Disables colors in the shell |
