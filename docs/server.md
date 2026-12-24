# Server and ADBC

`iceblood serve` exposes SQL queries over HTTP using Apache Arrow IPC streams, consumable by any Arrow client or through the included ADBC driver.

## Starting the server

```sh
# Serves catalogs attached in ~/.iceblood/init.sql (or ICEBERG_CATALOG_URI)
iceblood serve --listen 127.0.0.1:8123

# Or serve a directory-backed warehouse without a catalog
iceblood serve --listen 127.0.0.1:8123 --folder s3://bucket/warehouse

# Query with curl
curl -s --data 'SELECT count(*) FROM lineitem' http://127.0.0.1:8123/v1/query > result.arrows
```

See the [HTTP protocol specification](protocol.md) for endpoints, parallel result streams, LZ4/Zstd compression, and Arrow-encoded query parameters (`?` / `$1`).

### Server options

| Option | Default | Description |
|---|---|---|
| `--listen ADDRESS` | `127.0.0.1:8123` | Bind address and port. Non-loopback addresses require `ICEBLOOD_TOKEN` |
| `--init PATH` | `~/.iceblood/init.sql` | Startup SQL file attaching catalogs (also configurable via `ICEBLOOD_INIT`) |
| `--no-init` | off | Skip loading `init.sql` |
| `--namespace NAME` | from `USE` | Override default namespace for unqualified table names |
| `--folder PLACE` | none | Serve directory-backed tables from a local path or object-store URL without a catalog |
| `--workers N` | `4` | Worker threads per query |
| `--queries N` | `2` | Maximum concurrent queries |
| `--transactions N` | `4` | Maximum open transactions (up to 64), each pinned to an engine process. Requires `--allow-writes` |
| `--transaction-timeout SECONDS` | `3600` | Maximum duration of a transaction, at most 86400 |
| `--memory MB` | `(80% RAM - cache) / queries` | Per-query spill threshold |
| `--engine-memory MB` | `2 * --memory` + cache share + about 2 GB, capped at physical memory | `RLIMIT_DATA` of each engine process (Linux only). Minimum 1000; `0` disables the limit |
| `--cache-memory MB` | `25% RAM` | Total object-store block cache budget across all engine processes |
| `--disk-cache DIR` | off | Persistent local disk cache directory shared across engines and restarts |
| `--disk-cache-size MB` | `10000` | Maximum disk cache size |
| `--temp DIR` | system temp dir | Spill directory for temporary files |
| `--cert PATH`, `--key PATH` | off | PEM certificate chain and private key for HTTPS |
| `--allow-paths` | off | Allow statements to name arbitrary paths/URLs (such as standalone Parquet/JSON files, or a table's `location`) |
| `--allow-writes` | off | Allow DDL/DML write statements (`COPY ... TO` requires both `--allow-paths` and `--allow-writes`) |

### Security and isolation

- **Read-only by default**: Write statements require `--allow-writes`, and direct file paths/URLs require `--allow-paths`. Without `--allow-paths`, paths in statements (`location`, `write.*.path`, `add_files`, `register_table`, `staging_location`) must resolve inside `--folder`, or inside the table's own location for catalog tables. Writes to paths outside it are refused even if table metadata names them. Clients cannot run `ATTACH` or `USE`—catalogs are fixed at server startup via `init.sql`, `--init`, or environment variables.
- **Authentication & TLS**: Set `ICEBLOOD_TOKEN` to require `Authorization: Bearer <token>` on all requests (mandatory when binding beyond loopback). Pass `--cert` and `--key` for HTTPS:

```sh
ICEBLOOD_TOKEN=secret ./iceblood serve --listen 0.0.0.0:8123 --cert cert.pem --key key.pem
curl --cacert cert.pem -H 'Authorization: Bearer secret' https://localhost:8123/v1/tables
```

> [!WARNING]
> Built-in TLS uses Blood's unaudited TLS implementation. On untrusted networks, terminate TLS at a trusted reverse proxy in front of `iceblood serve`.

- **Origin validation**: Without a token, the server accepts only requests with a loopback `Host` (`localhost`, `127.0.0.0/8`, `[::1]`) and rejects foreign `Origin` and cross-site `Sec-Fetch-Site` headers with 403. This blocks cross-site requests and DNS rebinding from a local browser. Set `ICEBLOOD_TOKEN` to serve under any other host name, including behind a reverse proxy.

<<<<<<< HEAD
- **Process isolation**: Queries execute in managed engine subprocesses (up to `2 * --queries + 2`, plus `--transactions` with `--allow-writes`). If a query crashes an engine process, only unread results on that worker are lost; the server stays up and spawns a replacement. The same happens to an engine that doesn't stop within about 5 seconds of its query's cancelling, or up to a minute if it holds results that others haven't read yet. Spill files are in a new directory that only the server's user can enter (`iceblood-serve-*` in `--temp`), and are cleaned up on query completion, worker crash, or server exit. Results remain buffered in memory until consumed by the client.
=======
- **Process isolation**: Queries execute in managed engine subprocesses (up to `2 * --queries + 2`). If a query crashes an engine process, only unread results on that worker are lost; the server stays up and spawns a replacement. An engine that doesn't acknowledge a cancel within about 5 s (60 s if it buffers unread results of other queries) is terminated and respawned. Spill files are written to a new directory with mode `0700` (`iceblood-serve-*` in `--temp`) and are cleaned up on query completion, worker crash, or server exit. Results remain buffered in memory until consumed by the client.
>>>>>>> origin/main
- **Speculative execution on cached metadata**: Once an engine has opened a remote table or a named Parquet file, later queries execute against the cached metadata while a conditional request revalidates it concurrently. Results are returned only after validation. If the table changed, the query re-executes on the current snapshot. Repeated queries save one round trip and never return stale data. Globs, transactions, and sessions with sequences revalidate before execution.
- **Memory limit**: `--memory` is the spill threshold and doesn't account for every allocation. On Linux, `--engine-memory` is a hard limit per engine process: exceeding it terminates the engine and fails its queries, and engines are preferred OOM-killer victims. Raise it if a legitimate query fails with "crashed". macOS and Windows have no equivalent; run the server in a container or VM if clients are untrusted.
- **Connection limits**: At most 4,096 concurrent connections, or less if the hard `RLIMIT_NOFILE` is lower (the server raises the soft limit itself). At the limit, the oldest connection without an accepted request is evicted. See [timeouts](protocol.md#timeouts-and-connection-limits).
- **Cross-process cache sharing**: On Linux, engine subprocesses share a single `--cache-memory` pool backed by `/dev/shm` (automatically unlinked on exit or crash). If `/dev/shm` has less than one-third of `--cache-memory` available (for example, Docker containers without `--shm-size`), or on macOS/Windows, each engine maintains an independent slice of `--cache-memory`.

## Reading results over HTTP

Any Arrow IPC library can read `/v1/query` responses directly. Example with Python and `pyarrow`:

```python
import urllib.request
import pyarrow as pa

reply = urllib.request.urlopen("http://127.0.0.1:8123/v1/query", data=b"SELECT count(*) FROM notes")
print(pa.ipc.open_stream(reply).read_all())
```

Errors return HTTP status `>= 400` with a JSON body:

```json
{"error":{"message":"there is no column nope","sqlstate":"42000","line":1,"column":8}}
```

Large results can be fetched in parallel streams with LZ4 or Zstd compression, and bound parameters (`?`, `$1`) are sent out-of-band as Arrow batches rather than interpolated into SQL strings (see [HTTP protocol](protocol.md)).

## Profiling and tracing

Send `Iceblood-Profile: 1` and a query id with a query, then read its profile as JSON within a minute. It contains the phases, operators, and storage requests of the query, and its SQL without literals:

```sh
curl -s -H 'Iceblood-Profile: 1' -H 'Iceblood-Query-Id: q1' --data 'SELECT count(*) FROM lineitem' http://127.0.0.1:8123/v1/query > result.arrows
curl -s http://127.0.0.1:8123/v1/query/q1/profile
```

To export a trace of every request to an OpenTelemetry Collector, set `OTEL_EXPORTER_OTLP_ENDPOINT` when starting the server. Spans join the trace of clients that send `traceparent`. See [Tracing](tracing.md).

## ADBC driver

The [ADBC driver](../pkg/adbc/README.md) compiles to a native shared library compatible with Python, Go, Rust, R, and other ADBC clients:

```sh
blood build pkg/adbc --emit cdylib -o libadbc_driver_iceblood.so   # .dylib on macOS, .dll on Windows
pip install adbc_driver_manager pyarrow
```

```python
import adbc_driver_manager.dbapi as adbc

options = {
    "uri": "https://localhost:8123",
    "adbc.iceblood.token": "secret",
    "adbc.iceblood.ca_file": "cert.pem",
}
with adbc.connect(driver="/path/to/libadbc_driver_iceblood.so", db_kwargs=options, autocommit=True) as conn:
    with conn.cursor() as cur:
        cur.execute("SELECT id, body FROM notes WHERE id > ? ORDER BY id", [1])
        print(cur.fetch_arrow_table())
```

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

Other HTTP clients use [`POST /v1/transaction`](protocol.md#transactions).
