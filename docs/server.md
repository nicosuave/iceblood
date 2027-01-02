# Server and ADBC

`iceblood serve` exposes SQL queries over HTTP using Apache Arrow IPC streams, consumable by any Arrow client or through the included ADBC driver.

Use it when several clients or users share tables, when clients can't hold storage credentials, or when queries repeat: the process keeps connections, table metadata, and hot data in memory.

## Quick start

Start the server with the catalogs of `~/.iceblood/init.sql`, or with a folder of tables:

```sh
iceblood serve                                       # http://127.0.0.1:8123
iceblood serve --folder s3://bucket/warehouse        # without a catalog
```

Send SQL as the body of a `POST`. The response is an Arrow IPC stream:

```python
import urllib.request
import pyarrow as pa

sql = b"SELECT region, count(*) AS n FROM shop.orders GROUP BY region"
reply = urllib.request.urlopen("http://127.0.0.1:8123/v1/query", data=sql)
print(pa.ipc.open_stream(reply).read_all())
```

## Clients

| Client | Use |
|---|---|
| [ADBC driver](#adbc-driver) | Python (pandas, Polars), Go, Rust, R, and C/C++. Runs the engine in the same process when `uri` is omitted, or connects to `iceblood serve`. Parameters, bulk ingestion, transactions, cancellation, and parallel result streams |
| [Python](python.md) and [Node.js](node.md) packages | Run the engine locally, and can attach a remote `iceblood serve` with [`ATTACH ... (TYPE iceblood)`](storage.md#attached-iceblood-servers) |
| [PostgreSQL clients](postgresql.md) | psql, psycopg, asyncpg, and other drivers, with `--pg-listen` |
| [Arrow Flight SQL](flight.md) | Flight SQL's ADBC driver and `pyarrow.flight`, with `--flight-listen` |
| [MCP](mcp.md) | AI models, at `/mcp` |
| [HTTP](#http) | Any language with an Arrow library, including browsers |
| [`iceblood` shell](shell.md) | Runs the engine locally, and can attach a remote `iceblood serve` with [`ATTACH ... (TYPE iceblood)`](storage.md#attached-iceblood-servers) |

### ADBC driver

The [ADBC driver](../pkg/adbc/README.md) is a native shared library. It contains the engine: without `uri`, queries run in the client's process, and `ATTACH`, `USE` and temporary tables last as long as the connection; with `uri`, it connects to `iceblood serve`, and [the engine in the client's process](../pkg/adbc/README.md#a-server-and-the-engine-together) can join the server's tables with local ones. From 0.5.0 on, the [release downloads](https://github.com/nicosuave/iceblood/releases/latest) contain it:

| Download | Driver | `driver=` |
|---|---|---|
| `.deb`, `.rpm` | In the system's library folder | `"adbc_driver_iceblood"` |
| `.tar.gz` for Linux and macOS | `libadbc_driver_iceblood.so`, `.dylib` on macOS | Its path |
| `.zip` for Windows | `adbc_driver_iceblood.dll` | Its path |

To keep the engine out of the client's process, set `adbc.iceblood.process` to `true`: the driver then starts the `iceblood` on the `PATH`, or the one that `ICEBLOOD_BINARY` or `adbc.iceblood.engine` names. [What a crash in the engine means for the client](../pkg/adbc/README.md#limits). To build the driver from source:

```sh
packaging/driver.sh libadbc_driver_iceblood.so --release   # .dylib on macOS, .dll on Windows
```

From Python, it needs `pip install adbc_driver_manager pyarrow`:

```python
import adbc_driver_manager.dbapi as adbc
import polars as pl

options = {"uri": "http://localhost:8123"}  # or {"adbc.iceblood.folder": "/data/warehouse"} to query without a server
with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so", db_kwargs=options, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT id, total FROM shop.orders WHERE id > ? ORDER BY id", [1])
        print(cur.fetch_arrow_table())              # or fetch_df() for pandas, fetch_polars(), fetchall()

        cur.execute("SELECT * FROM shop.orders")
        for batch in cur.fetch_record_batch():      # one batch at a time, for results larger than the client's memory
            print(batch.num_rows)

    frame = pl.read_database("SELECT region, sum(total) AS total FROM shop.orders GROUP BY region", conn)
```

For a remote server with a token or HTTPS, add `"adbc.iceblood.token"` and, for a private CA, `"adbc.iceblood.ca_file"`. Without a server, set `"adbc.iceblood.folder"`, `"adbc.iceblood.init"`, `"adbc.iceblood.read_only"`, and memory or worker limits. See [all options](../pkg/adbc/README.md#options).

### Transactions

On a server with `--allow-writes`, `autocommit=False` (the DB-API default) runs statements in a [transaction](tables.md#transactions), begun by the first statement and ended by `commit()` or `rollback()`. Closing the connection rolls back.

```python
with adbc.connect(driver=driver, db_kwargs=options) as conn:
    with conn.cursor() as cur:
        cur.execute("UPDATE bank.accounts SET balance = balance - 10 WHERE id = 1")
        cur.execute("UPDATE bank.accounts SET balance = balance + 10 WHERE id = 2")
    conn.commit()
```

> [!NOTE]
> Reads also open a transaction, which occupies one of the server's `--transactions` slots until it ends. Use `autocommit=True` for read-only connections.

If the answer to a commit is lost, or with autocommit on the answer to a statement that may change something, the call fails with SQLSTATE `08007`: the change may have been made, so check the tables before running it again.

### HTTP

JavaScript with [`apache-arrow`](https://www.npmjs.com/package/apache-arrow):

```js
import { tableFromIPC } from 'apache-arrow'

const reply = await fetch('http://127.0.0.1:8123/v1/query', { method: 'POST', body: 'SELECT * FROM shop.orders LIMIT 10' })
if (!reply.ok) throw new Error((await reply.json()).error.message)
console.table((await tableFromIPC(reply)).toArray().map(row => row.toJSON()))
```

Errors return HTTP status `>= 400` with a JSON body:

```json
{"error":{"message":"there is no column nope","sqlstate":"42000","line":1,"column":8}}
```

`GET /v1/namespaces` and `GET /v1/tables?namespace=shop` list tables of a catalog, and `POST /v1/schema` returns a query's schema without running it. Large results can be fetched in parallel streams with LZ4 or Zstd compression, and bound parameters (`?`, `$1`) are sent out-of-band as Arrow batches rather than interpolated into SQL strings. Transactions use [`POST /v1/transaction`](protocol.md#transactions). See the [HTTP protocol](protocol.md).

## Deployment

A server that other machines can reach needs a token, and HTTPS unless a proxy in front of it provides that:

```sh
ICEBLOOD_TOKEN=secret iceblood serve --listen 0.0.0.0:8123 --cert cert.pem --key key.pem
curl --cacert cert.pem -H 'Authorization: Bearer secret' https://localhost:8123/v1/server
```

> [!WARNING]
> Built-in TLS uses Blood's unaudited TLS implementation. On untrusted networks, terminate TLS at a trusted reverse proxy in front of `iceblood serve`.

### systemd

```ini
[Unit]
Description=iceblood SQL server
Wants=network-online.target
After=network-online.target

[Service]
ExecStart=/usr/local/bin/iceblood serve --listen 0.0.0.0:8123 --init /etc/iceblood/init.sql --temp /var/lib/iceblood
# ICEBLOOD_TOKEN and the variables that init.sql reads with getenv()
EnvironmentFile=/etc/iceblood/env
User=iceblood
StateDirectory=iceblood
Restart=on-failure
# Keep the server out of swap, see Sizing
MemorySwapMax=0

[Install]
WantedBy=multi-user.target
```

### Containers

There is no published image. The binary needs glibc and, for HTTPS, the system's CA certificates:

```dockerfile
FROM debian:trixie-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates && rm -rf /var/lib/apt/lists/*
COPY iceblood /usr/local/bin/
USER nobody
ENTRYPOINT ["iceblood", "serve", "--listen", "0.0.0.0:8123", "--init", "/etc/iceblood/init.sql"]
```

```sh
docker run --init --shm-size 4g -p 8123:8123 -e ICEBLOOD_TOKEN=secret -v ./init.sql:/etc/iceblood/init.sql:ro iceblood
```

- **`--init`** (Docker's) adds an init process. As process 1, iceblood ignores `SIGTERM`, and stopping the container would take until the kill timeout.
- **`--shm-size`** has to hold `--cache-memory`, which the engine processes [share](#caching) in `/dev/shm`, with a third more as headroom. Docker's default is 64 MB. Give it room for the memory that queries [lend the cache](#caching) as well: the shared pool uses up to three quarters of `/dev/shm`.
- **Limits**: The defaults of `--workers` respect the container's CPU quota. So do those of `--total-memory` and `--cache-memory` its memory limit, and the server [acts](#execution) before the kernel ends a process for it. Each process starts at most a quarter of the threads that the container's PID limit allows. Below a limit of about 1,000, fewer slow clients can be served at once.
- **Swap**: With `--memory`, set `--memory-swap` to the same value, which [keeps the container out of swap](#sizing).
- **Health check**: `GET /v1/server`, with the token. It answers while all query slots are busy.

### Cloudflare Containers

[packaging/cloudflare](../packaging/cloudflare/README.md) runs the server in a [Cloudflare Container](https://developers.cloudflare.com/containers/) behind a Worker: it starts with the first request that has the token, and stops after five minutes without one. The configuration attaches 47 of Google's public Iceberg tables.

### Sizing

`--queries` sets how many queries run at once. By default that is one per core, but at least 8 and at most 32, and fewer where each would have less than 250 MB. Others wait. A turn goes to the client that has the fewest at that moment, then to the one whose queries took the least time lately, and among the queries of one client to the oldest. So a client with a thousand queries doesn't hold up one that has a single query. A client is an IPv4 address or an IPv6 /64 network, for `/mcp` with access tokens the token's user; clients behind one proxy count as one. A query that waits holds a connection but no thread, and is refused only if `--max-waiting` or `--wait-timeout` says so.

Equal queries run once. If the same text with the same parameters is already waiting when a query gets its turn, or arrives while it runs, all of those clients get its answer. Before late arrivals get it, the engine checks that no table has changed since; otherwise they run again. So every query still sees all commits that completed before it was sent. Each keeps its own query id and can be cancelled alone, and the query goes on as long as anyone waits for it. Queries with `random()` or `uuid()`, in transactions, with a profile, with more than one result stream or over 8 MB of results run on their own. Nothing is cached: the same query a moment later runs again.

While long queries have all those places, a short one would wait for as long as they take. So `--trials` more places, a quarter of `--queries` by default, are for queries that wait: each is tried there once, for half a second. If it hasn't ended by then, it is stopped, returns to its place in the queue and runs again from the start when its turn comes. Only queries are tried, not statements that write. The server remembers queries that took longer by their text without numbers and strings, and doesn't try those again until one is short. Failed trials take at most an eighth of the time of these places. A query whose text took less than half a second the last time doesn't need a trial: one more place per core, 4 to 16 and at most `--queries`, is for those. While such queries arrive, long ones run at a lower CPU priority (`nice` 5, not on Windows), at which they still get about a third of the cores. With `--trials 0`, never more than `--queries` run, and all at the same priority.

Running queries divide `--total-memory` and the cores. A quarter of an equal share is reserved for each query that may run, and the rest goes to those that start:

- **Known text**: The server remembers how much memory each long query needed, by its text without numbers and strings, and what it wrote to temporary files counts too. The next one gets a quarter more than that, up to half of the rest, and waits until it is free, even if fewer than `--queries` run. Those behind it wait too, except those that need no more than what is reserved. With less memory it would spill, take several times as long and hold its small part all that time.
- **Unknown text**: It gets half of the rest if nothing else runs, and otherwise a quarter of what is left and at least 1 GB (an eighth of the rest on small machines), for which it waits.

That is what a query starts with. On Linux, its limit then follows what is used: 20 times a second the server looks at the private memory of all engines and what the machine or cgroup has left. A query that comes near its limit gets a higher one while there is room, the oldest first. When room runs out, the youngest that has more than it started with goes back to that and spills (and further down when other programs, `/dev/shm`, or memory stalls leave less than queries started with), and engines without a query give back what they keep. Where queries divide 6 GB or more, an engine keeps the memory of its last query for the next while more than half of the machine's or cgroup's is available, and gives it back after 10 s without one. All together may hold `--total-memory` and what the shared cache leaves of `--cache-memory`, capped by what the machine has left above a tenth (floored at half of RAM when free swap is at least a tenth). They get less while programs on the machine wait for memory (`full` in `/proc/pressure/memory` above 10% of the time) and engines are partly in swap or less than a fifth of the memory is available. With `--memory` or `--engine-memory`, and on other systems, each keeps what it started with.

ClickBench's 43 queries in random order from 10 clients (100 million rows, 100 Parquet files on a local disk, 4 cores, 16 GB, 80 s): 1.10 queries/s with 11 GB written to temporary files, against 0.85/s and 17 GB with fixed parts. Queries 32, 33 and 34 alone, warm: 2.1, 3.5 and 3.6 s, against 4.0, 7.6 and 7.6 s.

Keep the server out of swap on Linux: `MemorySwapMax=0` in its systemd unit (cgroup v2), or no swap on the machine. With a page cache full of the tables' files, Linux moves memory of running queries to swap rather than drop the files, and then all queries wait. ClickBench's queries from 10 clients on 16 ARM64 cores and 32 GB (AWS c8g.4xlarge, 14 GB of Parquet files, all cached at the start, files and swap on one gp2 disk), median number of queries in 100 s: 298 with swap (8 runs, from 190 to 813), 694 with `MemorySwapMax=0` (5 runs, from 548 to 813), 768 without swap on the machine (4 runs). Without swap, a server that runs out of memory is ended by the kernel instead of slowed down; it [acts](#execution) before that, but leave room for other programs.

A query that fails with `53200` has the next one with its text start with twice as much. What the server remembers is gone when it restarts. With `--memory`, every query gets that fixed amount instead and none waits for memory. The defaults keep `--cache-memory` + `--total-memory` at 80% of RAM.

64 clients that send only such sorts, joins and groupings of 10 million rows, on the same machine: 1.2/s with at most 7.0 GB of private memory and no failure. When all that arrived got half of what was left at once, it was 0.5/s with 8.7 GB, and some failed for want of memory.

On a machine with 16 cores and 64 GB:

| Queries running | Threads per query |
|---|---|
| 1 or 2 | 16 |
| 4 | 8 |
| 16 | 2 |

A smaller `--queries` suits large queries: with 32 clients on 3 cores that repeat TPC-H at SF10, 4 at once give 20% more throughput than 8. Short queries over remote tables wait for storage most of the time and need more: 4 at once give 30% less than 8.

## Server options

| Option | Default | Description |
|---|---|---|
| `--listen ADDRESS` | `127.0.0.1:8123` | Bind address and port. Non-loopback addresses require `ICEBLOOD_TOKEN`, `--oauth-issuer`, or `--auth-config` |
| `--pg-listen ADDRESS` | Off | Bind address and port for [PostgreSQL clients](postgresql.md). Non-loopback addresses require `ICEBLOOD_TOKEN` or `--auth-config` |
| `--flight-listen ADDRESS` | Off | Bind address and port for [Arrow Flight SQL](flight.md). Non-loopback addresses require `ICEBLOOD_TOKEN` or `--auth-config` |
| `--init PATH` | `~/.iceblood/init.sql` | Startup SQL file attaching catalogs (also configurable via `ICEBLOOD_INIT`) |
| `--no-init` | off | Skip loading `init.sql` |
| `--namespace NAME` | from `USE` | Override default namespace for unqualified table names |
| `--folder PLACE` | none | Serve directory-backed tables from a local path or object-store URL without a catalog |
| `--notebooks DIR` | none | Let [MCP](mcp.md#notebooks) clients read, run, and change the notebooks in this directory |
| `--oauth-issuer URL`, `--public-url URL` | none | Accept access tokens of this identity provider at `/mcp`, and the address at which clients reach the server. See [OAuth](mcp.md#oauth) |
| `--oauth-audience NAME` | none | Accept tokens for this audience too, beside `<public URL>/mcp` |
| `--auth-config FILE` | none | Who may sign in and what they may do: identity providers, API keys, users with passwords. Also `ICEBLOOD_AUTH_CONFIG`. See [authentication](authentication.md) |
| `--workers N` | `min(cores, 2 * cores / running queries, 64)` | Worker threads per query, set when it starts. `cores` respects CPU affinity and cgroup quotas. Capped at four per GB of the query's memory, but at least 4 |
| `--queries N` | cores, 8 to 32 | Maximum concurrent queries, at most 32. See [sizing](#sizing) |
| `--trials N` | a quarter of `--queries` | Waiting queries that are tried for half a second beside the running ones, at most 32. `0` turns that off, and the places for queries known to be short. See [sizing](#sizing) |
| `--max-waiting N` | connection limit | Queries that may wait for their turn. Those on trial count too. More are refused with 503 `53300`. `0` refuses all that can't start at once |
| `--wait-timeout SECONDS` | none | How long a query may wait for its turn, within 2 seconds, before it is refused with 503 `53300` |
| `--query-timeout SECONDS` | none | How long a statement may run, from 1 to 86,400 (waiting for a turn doesn't count), before it is cancelled with 499 `57014` |
| `--max-result MB` | none | Maximum uncompressed Arrow buffer bytes of one statement's result before it fails with 413 `54000`, or ends early once rows were sent |
| `--transactions N` | `4` | Maximum open transactions (up to 64), each pinned to an engine process. Without `--allow-writes`, only [PostgreSQL clients](postgresql.md#transactions) have them, read-only |
| `--transaction-timeout SECONDS` | `3600` | Maximum duration of a transaction, at most 86400 |
| `--max-upload-bytes BYTES` | `10000000000` (10 GB) | Maximum raw upload bytes held at once per caller across open transactions (with `--auth-config`/OAuth), or per transaction without identities |
| `--max-uploads-total BYTES` | `20000000000` (20 GB) | Maximum total raw upload bytes held across all open transactions on the server |
| `--total-memory MB` | `80% RAM - cache` | Memory that running queries divide, beside the cache |
| `--memory MB` | off | Fixed memory for each query instead |
| `--engine-memory MB` | 3 times physical memory, and `--total-memory` | Private memory of each engine process, enforced with `RLIMIT_DATA` (Linux only), which counts reserved address space, not resident memory: set it well above `--memory`. Minimum 1000; `0` disables the limit |
| `--cache-memory MB` | `25% RAM` | Total object-store block cache budget across all engine processes |
| `--disk-cache DIR` | off | Persistent local disk cache directory shared across engines and restarts |
| `--disk-cache-size MB` | `10000` | Maximum disk cache size |
| `--temp DIR` | system temp dir | Spill directory for temporary files |
| `--cert PATH`, `--key PATH` | off | PEM certificate chain and private key for HTTPS |
| `--allow-paths` | off | Allow statements to name arbitrary paths/URLs (such as standalone Parquet/JSON files, or a table's `location`) |
| `--exchange-root DIR`, `--shuffle-peers URLS`, `--recovery-store URL`, `--write-root URL` | off | Experimental: serve as a worker of [distributed queries](distributed.md) |
| `--allow-writes` | off | Allow DDL/DML write statements (`COPY ... TO` requires both `--allow-paths` and `--allow-writes`) |

## Security

- **Read-only by default**: Write statements require `--allow-writes`, and direct file paths/URLs require `--allow-paths`. Without `--allow-paths`, paths in statements (`location`, `write.*.path`, `add_files`, `register_table`, `staging_location`) must resolve inside `--folder`, or inside the table's own location for catalog tables. Writes to paths outside it are refused even if table metadata names them. Clients cannot run `ATTACH` or `USE`—catalogs are fixed at server startup via `init.sql`, `--init`, or environment variables.
- **Authentication**: Set `ICEBLOOD_TOKEN` to require `Authorization: Bearer <token>` on all requests, or name users, API keys and identity providers in [`--auth-config`](authentication.md), with who may read and who may write. One of them is mandatory when binding beyond loopback, unless `--oauth-issuer` is set. `/mcp` also takes [access tokens of the provider of `--oauth-issuer`](mcp.md#oauth), which count nowhere else. Whoever may query can read everything that the attached catalogs' credentials can, unless [`access`](authentication.md#table-access) names the tables of each caller.
- **Origin validation**: Without a token or `--auth-config`, the server accepts only requests with a loopback `Host` (`localhost`, `127.0.0.0/8`, `[::1]`) and rejects foreign `Origin` and cross-site `Sec-Fetch-Site` headers with 403. This blocks cross-site requests and DNS rebinding from a local browser. Set either to serve under any other host name, including behind a reverse proxy. A foreign `Origin` can't use a password. `/mcp` rejects a foreign `Origin` with a token too.
- **Untrusted SQL**: A query can use all the CPU and memory that the server allows it. Set `--engine-memory`, and on macOS and Windows run the server in a container or VM. Set `--query-timeout` and `--max-result` to bound how long a statement runs and how much data it can return.
- **Transactional uploads**: `POST /v1/upload/NAME/N` and `DELETE /v1/upload/NAME` require `--allow-writes` and, with `--auth-config`, both `transaction:manage` and `query:mutate`. Authorization, transaction ownership, and `--max-upload-bytes` / `--max-uploads-total` / per-transaction name (16) and part (100,000) limits are enforced from the request head before the body is read or `100 Continue` is sent. Each client is also capped to one quarter of the in-flight request-body budget (`256 MB`). Parts are validated in full with `ArrowReader` (`told = false`) before storage, written to numbered `0600` files in `0700` directories under `--temp`, and cleaned up on delete, transaction end/expiry, engine termination, or server shutdown. See [protocol.md#uploads](protocol.md#uploads).

## Execution

- **Process isolation**: Queries execute in managed engine subprocesses (up to `3 * --queries + --trials + 2`, plus `--transactions` with `--allow-writes` or `--pg-listen`). If a query crashes an engine process, only unread results on that worker are lost; the server stays up and spawns a replacement. The backtrace goes to standard error; on Linux, engines write no core dump, since clients would wait for it. An engine that doesn't acknowledge a cancel within about 5 s (60 s if it buffers unread results of other queries) is terminated and respawned. Spill files are written to a new directory with mode `0700` (`iceblood-serve-*` in `--temp`) and are cleaned up on query completion, worker crash, or server exit.
- **Memory limit**: Each engine holds its query to its part of `--total-memory` (or `--memory`) plus its share of the part of `--cache-memory` that `/dev/shm` doesn't hold (at least an eighth of its share): it evicts cached blocks, then spills, and fails a query that can do neither with SQLSTATE `53200` (see [memory and spilling](performance.md#memory)). An engine whose query keeps growing after that exits, which its clients see as `53200` too. On Linux, `--engine-memory` is a hard limit per engine process: exceeding it terminates the engine and fails its queries, and engines are preferred OOM-killer victims. Raise it if a legitimate query fails with "crashed". macOS and Windows have no equivalent; run the server in a container or VM if clients are untrusted.
- **Memory runs short** (Linux): The server looks 20 times a second at what the machine, or the cgroup with the least limit, has left. Queries that start get no more than there is, whatever `--total-memory` says, and otherwise wait. Below a tenth, running queries spill what they hold, and idle engines that hold more than 64 MB end. Below a twentieth, when several queries run, the query furthest beyond its part ends with `53200`, one at a time, and transactions last. When only one query runs, it is given a chance to spill: with free swap of at least a tenth of RAM, it is ended only as a last resort if its private and swapped memory exceeds all physical RAM without shrinking for 2 s; without swap, it gets 500 ms unless less than a fortieth of RAM is left. Should the kernel be faster, it ends an engine rather than the server (`oom_score_adj`).
- **Connection limits**: At most 4,096 concurrent connections, or less if the hard `RLIMIT_NOFILE` is lower (the server raises the soft limit itself). At the limit, a connection that has been silent for a second makes room for a new one. If there is none, new clients wait in the backlog of the operating system (4,096 on Linux, less if `net.core.somaxconn` is), and the server closes connections after each answer until all have been let in. With 6,000 clients that ask for one row again and again (3 cores), the server gives 1,670 answers a second and refuses nobody. See [timeouts](protocol.md#timeouts-and-connection-limits).
- **Clients that vanish**: A client that closes its connection ends its query at once. One whose machine or network fails says nothing, so on Linux and macOS the system asks after 30 s of silence, and the query ends when three questions, 10 s apart, had no answer.
- **Idle connections** hold no buffers. 1,000 of them take 17 MB, over TLS 28 MB.

### Caching

- **Cross-process cache sharing**: On Linux, engine subprocesses share a single `--cache-memory` pool backed by `/dev/shm` (automatically unlinked on exit or crash). Small metadata files count for the 4 KB pages that they take. If `/dev/shm` has less than one-third of `--cache-memory` available (for example, Docker containers without `--shm-size`), or on macOS/Windows, each engine maintains an independent slice of `--cache-memory`.
- **Decompressed pages**: Pages of 64 KiB and more that were read more than once stay in the engine's private cache while only that engine reads their column chunk, and move to the shared pool once another engine asks for the same chunk within 60 s, as long as 3/16 of the pool are free. They are evicted before fetched ranges, and after 60 s without a read. If the working set of compressed columns and decompressed pages exceeds the pool, engines decompress the rest again for each query.
- **Lent memory**: Queries rarely fill their part of `--total-memory`, so the shared pool grows into what they leave. The server measures the engines' private memory ten times a second and raises the pool's limit once the memory has been free for 3 s, keeping 1/16 of `--total-memory` as a reserve. When queries need it back, or the machine or container has less than a tenth of its memory available, the limit drops at once and pages are evicted. `--cache-memory` + `--total-memory` still bounds both together. After 60 s without a query the pool returns to `--cache-memory`. Nothing is lent with `--memory`, or where engines share no pool.
- **Private pages**: Each engine keeps smaller pages in what the shared pool leaves of `--cache-memory`, but at least an eighth of its share. That budget is divided among the engines running a query, so a single client gets all of it. An idle engine keeps its share until its next query or its exit, and no engine gets less than `1 / engines`; while load changes, engines can therefore hold up to twice the budget.
- **Large results**: Rows are sent while the query runs, unless they have an `ORDER BY` or a `LIMIT`, come out of a final aggregation, or have a computed `BIGINT` or narrow `DECIMAL` column whose range isn't known in advance. Those are sent once the query is done, from `--temp` if they don't fit in memory. When a client reads slower than the query runs, up to 64 MB of batches wait in memory. After 1 s of waiting they go to `--temp`, which needs room for the uncompressed (or client-compressed) result, so a slow client doesn't keep others from running. All such results together leave half of the space that `--temp` had when the server started to queries that spill. Beyond that the query waits for its client and keeps its turn. If other queries wait for a turn, the oldest one that has waited for 10 s for a client reading less than 16 MB/s fails with `53100`. An error after the first row ends the stream early, see [Errors](protocol.md#errors).
- **Speculative execution on cached metadata**: Once an engine has opened a remote table or Parquet files, later queries execute against the cached metadata while a conditional request revalidates it concurrently. A REST catalog without ETag support is asked with a plain `loadTable`; the table counts as unchanged if `metadata-location` and the settings are the same. An answer identical to the first one isn't parsed for that. Files behind a pattern are listed again, and must be the same with the same ETags. Results are returned only after validation. If the table changed, the query re-executes on the current snapshot. Repeated queries save one round trip and never return stale data. Engines share these revalidations through shared memory: a query accepts one that another engine requested after the query arrived at the server, so queries that waited for a slot often need no request of their own, and every query still sees all commits that completed before it was sent. Transactions, patterns with more than 1,000 files, and statements with sequences revalidate before execution.

## Profiling and tracing

Send `Iceblood-Profile: 1` and a query id with a query, then read its profile as JSON within a minute. It contains the phases, operators, and storage requests of the query, and its SQL without literals. The profile of a cancelled query is there as soon as the cancel is answered, marked as `incomplete`:

```sh
curl -s -H 'Iceblood-Profile: 1' -H 'Iceblood-Query-Id: q1' --data 'SELECT count(*) FROM lineitem' http://127.0.0.1:8123/v1/query > result.arrows
curl -s http://127.0.0.1:8123/v1/query/q1/profile
```

To export a trace of every request to an OpenTelemetry Collector, set `OTEL_EXPORTER_OTLP_ENDPOINT` when starting the server. Spans join the trace of clients that send `traceparent`. See [Tracing](tracing.md).
