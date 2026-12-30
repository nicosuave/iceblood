# The ADBC driver

A shared library that any [ADBC](https://arrow.apache.org/adbc/) client can load to run a local iceblood
engine or query a remote `iceblood serve`: Python's `adbc_driver_manager`, pandas, Polars, and the driver
managers of C, C++, Go, Rust, R and others. Results are Arrow data from the engine's memory to the client's.

Release archives and Linux packages [contain it](../../docs/server.md#adbc-driver) from 0.5.0 on. From source:

```sh
blood build pkg/adbc --emit cdylib --release -o libadbc_driver_iceblood.so
```

Without `uri`, the database starts and owns a local `iceblood` process (looked up from
`adbc.iceblood.engine`, `ICEBLOOD_BINARY`, or `PATH`):

```python
import adbc_driver_manager.dbapi as adbc

with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so",
                  db_kwargs={"adbc.iceblood.folder": "/path/to/warehouse"}, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select l_shipmode, count(*) from lineitem group by 1")
        print(cur.fetch_arrow_table())
```

With `uri`, the database connects to an existing `iceblood serve`:

```python
import adbc_driver_manager.dbapi as adbc

with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so",
                  db_kwargs={"uri": "http://localhost:8123"}, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select l_shipmode, count(*) from lineitem group by 1")
        print(cur.fetch_arrow_table())
```

## Options

| Option | Set on | Meaning |
|---|---|---|
| `uri` | database | The remote server's address: `http://host[:8123]` or `https://host[:port]`. Unset or empty starts a local engine |
| `adbc.iceblood.token` | database | The remote server's token (requires `uri`; cannot be read back with `GetOption`) |
| `adbc.iceblood.ca_file` | database | PEM certificates to trust instead of the system's (requires `uri`) |
| `adbc.iceblood.engine` | database | Path to the `iceblood` binary for a local engine. Default: `ICEBLOOD_BINARY`, then `iceblood` (`iceblood.exe`) on `PATH` |
| `adbc.iceblood.folder` | database | Local table directory or object-store URL (`--folder`) |
| `adbc.iceblood.init` | database | Startup SQL file (`--init`), or `none` for `--no-init`. Default: `~/.iceblood/init.sql` |
| `adbc.iceblood.namespace` | database | Default namespace for unqualified table names (`--namespace`) |
| `adbc.iceblood.workers` | database | Worker threads per query (`--workers`) |
| `adbc.iceblood.queries` | database | Concurrent queries (`--queries`) |
| `adbc.iceblood.memory` | database | Total query memory budget in MB (`--total-memory`) |
| `adbc.iceblood.cache_memory` | database | Shared block cache budget in MB (`--cache-memory`) |
| `adbc.iceblood.disk_cache` | database | Persistent disk cache directory (`--disk-cache`) |
| `adbc.iceblood.disk_cache_size` | database | Maximum disk cache size in MB (`--disk-cache-size`) |
| `adbc.iceblood.temp` | database | Spill directory for temporary files (`--temp`) |
| `adbc.iceblood.read_only` | database | `true` or `false` (default). When `false`, the local engine starts with `--allow-writes`. Local engines always allow direct file paths (`--allow-paths`) |
| `adbc.iceblood.max_streams` | any | Connections that one result may be read from, 1 to 64. 8 by default |
| `adbc.iceblood.compression` | any | `none`, `lz4`, `zstd`, or `auto`: by the round-trip time, none on the same machine, LZ4 in the same network and Zstd farther away |
| `adbc.telemetry.trace_parent` | any | A W3C `traceparent`: the server's [traces](../../docs/tracing.md) of queries go under that span. Empty for none |

Mixing `uri` with a local option, or setting `adbc.iceblood.token` / `adbc.iceblood.ca_file` without `uri`,
fails at `AdbcDatabaseInit`. Setting a local option after the local engine has started fails with
`INVALID_STATE`. All options except `adbc.iceblood.token` can be read back with `GetOption`.

## What works

Queries, their schema without running them (`ExecuteSchema`), cancelling from another thread,
`GetInfo`, `GetObjects`, `GetTableSchema` and `GetTableTypes`, in ADBC 1.0 and 1.1. Statements of one
connection can run at the same time, from any threads, and results can be read in any order. Rows come in
the query's order.

There is one catalog, without a name. A nested namespace is a schema with dots in its name, and tables in no
namespace are in a schema without a name.

## Parameters

A query can have parameters, `?` or `$1`, `$2` and so on. Their values travel beside the SQL as typed Arrow
data and never become part of its text:

```python
cur.execute("select count(*) from lineitem where l_shipmode = ? and l_shipdate < ?", ["AIR", date(1995, 1, 1)])
```

A query runs with one row of values. They can be numbers, decimals of 128 bits, booleans, text, dates,
timestamps and nulls. Binding by name isn't supported.

## Limits

`INSERT`, `UPDATE`, `DELETE` and other statements that change tables work on a local engine unless
`adbc.iceblood.read_only` is `true`, and on a remote server started with `--allow-writes`, answering with
the number of rows. With autocommit off, statements run in a [transaction](../../docs/server.md#transactions).

- `ATTACH` and `USE` cannot be run through the driver; attach catalogs in `init.sql` (`adbc.iceblood.init`) or environment variables.
- Statements on a connection do not share session state: `SET`, `SET VARIABLE`, `CREATE MACRO`, `PREPARE`, and temporary tables are refused by the engine (set variables and macros in `init.sql` instead).
- Each local `AdbcDatabase` starts and owns its own engine process and cache, so share one database across connections rather than opening a database per query. If the local engine exits unexpectedly, statements fail with SQLSTATE `08006` without restarting it.
- Not there yet: partitioned results, statistics and bulk ingestion.

## Inside

`pkg/client` speaks [the protocol](../../docs/protocol.md) and knows nothing of C. For a local database,
`local.blood` spawns `iceblood` in its own process group over loopback HTTP with a random per-database
token and stops it on `AdbcDatabaseRelease` (in a forked child process, release closes descriptors without
killing the parent's engine). This package decodes Arrow's IPC messages into columns (`decode.blood`),
copies them into memory that C frees (`export.blood`), and answers ADBC's calls (`driver.blood`). Every
length and offset from the network is checked before a client gets a pointer.
