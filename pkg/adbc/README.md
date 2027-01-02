# The ADBC driver

A shared library that any [ADBC](https://arrow.apache.org/adbc/) client can load. It contains the whole engine
and runs it in the client's process, or queries a remote `iceblood serve`: Python's `adbc_driver_manager`, pandas, Polars, and the driver
managers of C, C++, Go, Rust, R and others. Results are Arrow data from the engine's memory to the client's.

Release archives and Linux packages [contain it](../../docs/server.md#adbc-driver) from 0.5.0 on. From source:

```sh
packaging/driver.sh libadbc_driver_iceblood.so --release
```

Without `uri`, queries run in the client's process. The library is all it takes:

```python
import adbc_driver_manager.dbapi as adbc

with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so",
                  db_kwargs={"adbc.iceblood.folder": "/path/to/warehouse"}, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select l_shipmode, count(*) from lineitem group by 1")
        print(cur.fetch_arrow_table())
```

Each connection is a session of its own, as in the shell: `ATTACH`, `USE`, `SET`, macros and temporary tables last
until it closes.

With `adbc.iceblood.process` set to `true`, the database starts and owns an `iceblood` process instead (looked up from
`adbc.iceblood.engine`, `ICEBLOOD_BINARY`, or `PATH`), so that nothing the engine does can end the client's: see
[Limits](#limits).

With `uri`, the database connects to an existing `iceblood serve`:

```python
import adbc_driver_manager.dbapi as adbc

with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so",
                  db_kwargs={"uri": "http://localhost:8123"}, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("select l_shipmode, count(*) from lineitem group by 1")
        print(cur.fetch_arrow_table())
```

### A server and the engine together

With `uri`, a connection can also have a session in the client's process, in which the server is attached as `remote` and is the
current catalog:

```python
cur.execute("create temp table picked as select * from 'orders.parquet'")            # a file of the client
cur.execute("select o.region, sum(p.total) from shop.orders o join picked p using (id) group by 1")
cur.execute("attach 'https://catalog.example.com' as lake (type iceberg, secret 'c')")  # another catalog
cur.execute("select count(*) from remote.shop.orders")                               # the server's, also after USE lake
```

- **Start**: the first statement for the session starts it, in about 10 ms: `ATTACH`, `USE`, `SET`, `BEGIN`, `PREPARE`, `CREATE MACRO`,
  `CREATE TEMP TABLE` and the like. A connection that sends only queries never has one. With `adbc.iceblood.init` or
  `adbc.iceblood.read_only`, it starts with the connection. `~/.iceblood/init.sql` isn't read.
- **Where statements run**: whole on the server, if all their tables are the server's and nothing depends on the session. That
  includes files: `select * from 'orders.parquet'` reads the server's. The driver reads the server's result streams itself. Others run in
  the client's process, which fetches what it needs of the server's tables.
- **Session state**: once there are variables, macros, types, or settings that change results, statements that depend on them run in the
  client's process. With `SET timezone` and the like, that is every query.
- **Transactions** span both, but only one database can be changed in each.
- **Writing rows from the client's side** to the server's tables, as in `insert into remote.shop.orders select * from picked` or with
  [bulk ingestion](#bulk-ingestion), uploads them within the transaction. The server needs `--allow-writes` and a version that takes uploads.
- **Several statements in one text** go through the session, which sends them one by one. A server takes only one at a time.

## Options

| Option | Set on | Meaning |
|---|---|---|
| `uri` | database | The remote server's address: `http://host[:8123]` or `https://host[:port]`. Unset or empty runs queries locally |
| `adbc.iceblood.token` | database | The remote server's token (requires `uri`; cannot be read back with `GetOption`) |
| `adbc.iceblood.ca_file` | database | PEM certificates to trust instead of the system's (requires `uri`) |
| `adbc.iceblood.process` | database | `true` runs a local engine in a process of its own. Default: `false`, or `true` if `adbc.iceblood.engine` is set |
| `adbc.iceblood.engine` | database | Path to the `iceblood` binary for that process. Default: `ICEBLOOD_BINARY`, then `iceblood` (`iceblood.exe`) on `PATH` |
| `adbc.iceblood.folder` | database | Local table directory or object-store URL (`--folder`) |
| `adbc.iceblood.init` | database | Startup SQL file (`--init`), or `none` for `--no-init`. Default: `~/.iceblood/init.sql`, or `none` with `uri` |
| `adbc.iceblood.namespace` | database | Default namespace for unqualified table names (`--namespace`) |
| `adbc.iceblood.workers` | database | Worker threads per query (`--workers`) |
| `adbc.iceblood.queries` | database | Concurrent queries (`--queries`). Only with a process of its own |
| `adbc.iceblood.memory` | database | In the client's process, the most that each statement may take, in MB, [beside open results](#limits). With a process of its own, what all running queries divide (`--total-memory`) |
| `adbc.iceblood.cache_memory` | database | Shared block cache budget in MB (`--cache-memory`) |
| `adbc.iceblood.disk_cache` | database | Persistent disk cache directory (`--disk-cache`) |
| `adbc.iceblood.disk_cache_size` | database | Maximum disk cache size in MB (`--disk-cache-size`) |
| `adbc.iceblood.temp` | database | Spill directory for temporary files (`--temp`) |
| `adbc.iceblood.read_only` | database | `true` or `false` (default). With `uri`, statements that change something are refused before they are sent. Local engines always allow direct file paths (`--allow-paths`) |
| `adbc.iceblood.max_streams` | any | Connections that one result may be read from, 1 to 64. 8 by default |
| `adbc.iceblood.compression` | any | `none`, `lz4`, `zstd`, or `auto`: by the round-trip time, none on the same machine, LZ4 in the same network and Zstd farther away |
| `adbc.telemetry.trace_parent` | any | A W3C `traceparent`: the server's [traces](../../docs/tracing.md) of queries go under that span. Empty for none |

With `uri`, the options for the engine apply to the session beside the server. Those that say where the tables or the engine are
(`folder`, `namespace`, `process`, `engine`, `queries`) can't be mixed with `uri`. That, or setting `adbc.iceblood.token` / `adbc.iceblood.ca_file` without `uri`,
fails at `AdbcDatabaseInit`. Setting a local option after the local engine has started fails with
`INVALID_STATE`. All options except `adbc.iceblood.token` can be read back with `GetOption`.

## What works

Queries, their schema without running them (`ExecuteSchema`), cancelling from another thread,
`GetInfo`, `GetObjects`, `GetTableSchema`, `GetTableTypes`, prepared statements, [parameters](#parameters), [bulk ingestion](#bulk-ingestion), and the current
catalog and schema, in ADBC 1.0 and 1.1. The [validation suite](../../tests/adbc/README.md#the-driver-foundrys-validation-suite) of the ADBC Driver Foundry passes. Statements can be used
from any threads, and results can be read in any order. Rows come in the query's order.

In the client's process, a connection runs one statement at a time and others wait for it; use a connection for each
thread. Its results are complete before the first row is read, spilled to disk where memory is short. With a process of its own or
`uri`, the statements of one connection run at the same time.

`GetObjects` lists every attached catalog under its name, and that of the server of `uri` as `remote`, which `GetTableSchema` means without a catalog. A nested namespace is a schema with dots in its name, and the server's tables in no
namespace are in `main`. With a process of its own, that catalog and that schema have no name, and views and constraints aren't listed. `GetObjects` lists `PRIMARY KEY`, `UNIQUE` and `CHECK` constraints and which columns take no nulls.

`adbc.connection.catalog` and `adbc.connection.db_schema` get and set the current catalog and schema, as `USE` does. With a process of its own, they can't be set.

## Parameters

A query can have parameters, `?` or `$1`, `$2` and so on. Their values travel beside the SQL as typed Arrow
data and never become part of its text:

```python
cur.execute("select count(*) from lineitem where l_shipmode = ? and l_shipdate < ?", ["AIR", date(1995, 1, 1)])
```

Values can be numbers, decimals of up to 128 bits, booleans, text, bytes, dates, times, timestamps and nulls. Binding by name isn't supported.

With several rows of values (`executemany`), a statement that changes a table runs once for each row, all in one transaction, and answers with the sum of the
counts. A query gives its results one after the other, for which `uri` starts the session; with a process of its own, it takes only one row.

`Prepare` checks the syntax (a server does so only when the statement runs), and `GetParameterSchema` tells the parameters' types, as far as the query decides them. The others have the type null, and so have all those of a statement that a server runs whole.

## Bulk ingestion

Arrow data goes into a table without passing through SQL text:

```python
cur.adbc_ingest("events", table_or_reader, mode="create")   # or append, replace, create_append
```

- **Target**: `adbc.ingest.target_catalog` and `adbc.ingest.target_db_schema` name a place other than the current one, and `adbc.ingest.temporary` makes a temporary table.
- **Columns** are matched by name. A new table has the closest types: fields that aren't nullable become `NOT NULL`, dictionaries are decoded, seconds and
  milliseconds become microseconds, half floats `FLOAT`, and decimals with a negative scale `NUMERIC(p, 0)`.
- **Transactions**: all rows are one transaction, or part of the connection's if autocommit is off. A failure or a cancel leaves nothing behind.
- **Memory**: rows are gathered up to an eighth of the memory limit, 16 to 512 MiB, and each such portion is written as an `INSERT`. The texts of a
  dictionary column count once for each batch, however many rows have them. Dictionaries inside of lists and structs are decoded, a part of the
  batch at a time.
- **Refused**: maps, unions, durations and decimals of 256 bits.

With `uri`, the rows are uploaded to the server, or go into a temporary table or an attached catalog of the session. With a process of its own, there is no bulk ingestion.

## Limits

`INSERT`, `UPDATE`, `DELETE` and other statements that change tables work on a local engine unless
`adbc.iceblood.read_only` is `true`, and on a remote server started with `--allow-writes`, answering with
the number of rows. With autocommit off, statements run in a [transaction](../../docs/server.md#transactions).

Not there yet: partitioned results and statistics.

In the client's process:

- An internal error ends the session of the connection it happened on, with SQLSTATE `XX000`. Other connections and the process go on.
  What that statement had allocated isn't given back.
- What can't be contained: a crash that the operating system causes, such as a stack overflow, or the system's out-of-memory
  killer. Either ends the client's process.
- `adbc.iceblood.memory` limits each statement, not all that the engine takes. A result that fits in memory stays there until it is closed,
  and doesn't count towards the limit of later statements, so many open results can take far more than the limit. Memory that the client
  allocates while a statement runs counts towards that statement's limit. Without the option, a statement may take a share of the machine's
  memory less what the process already holds, open results included, but at least a quarter of that share.
- After `fork`, the child can't use an engine that ran before the fork, and is told so. Python's `multiprocessing` needs `spawn` or
  `forkserver`.
- The library's threads outlive its connections, so it stays loaded until the process ends, also where a driver manager
  unloads it.
- Don't attach a DuckLake catalog in an SQLite or DuckDB file while another library in the process, such as `sqlite3` or `duckdb` in Python, has that
  file open. On Linux and macOS, a process loses its POSIX locks on a file when it closes any descriptor of it, and the engine closes one after
  each read. Another process can then write to the file during the other library's transaction, or open a DuckDB file that is in use, and
  [damage it](https://www.sqlite.org/howtocorrupt.html#_posix_advisory_locks_canceled_by_a_separate_thread_doing_close_). With
  `adbc.iceblood.process`, or a server, the engine's descriptors are another process's and the locks stay.
- The engine leaves the process's signal handlers, environment and limits as they are. Where the limit on open files is
  low (256 on macOS), many connections may need a higher one.

With a process of its own:

- `ATTACH` and `USE` cannot be run through the driver; attach catalogs in `init.sql` (`adbc.iceblood.init`) or environment variables.
- Statements on a connection do not share session state: `SET`, `SET VARIABLE`, `CREATE MACRO`, `PREPARE`, and temporary tables are refused by the engine (set variables and macros in `init.sql` instead).
- Each local `AdbcDatabase` starts and owns its own engine process and cache, so share one database across connections rather than opening a database per query. If the local engine exits unexpectedly, statements fail with SQLSTATE `08006` without restarting it, or with `08007` if they may have changed something before.

## Inside

In the client's process, each connection has a session of the engine (`inside.blood`). A call from C runs it on
a thread of Blood's, whose stack is large enough, and through a second exported function, at which a trap ends (`carry.blood`).

`pkg/client` speaks [the protocol](../../docs/protocol.md) and knows nothing of C. With `adbc.iceblood.process`,
`local.blood` spawns `iceblood` in its own process group over loopback HTTP with a random per-database
token and stops it on `AdbcDatabaseRelease` (in a forked child process, release closes descriptors without
killing the parent's engine). This package decodes Arrow's IPC messages into columns (`decode.blood`),
copies them into memory that C frees (`export.blood`), and answers ADBC's calls (`driver.blood`). Every
length and offset from the network is checked before a client gets a pointer.
