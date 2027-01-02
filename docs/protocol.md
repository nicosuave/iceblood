# The iceblood wire protocol, version 1

SQL goes in over HTTP/1.1 and Apache Arrow comes out. Results are standard Arrow IPC streams, so any
Arrow library reads them, and `curl` is a working client:

```sh
curl -s --data 'select 1 as x' http://localhost:8123/v1/query > result.arrows
```

`iceblood serve` starts the server; `iceblood serve --help` lists its options.

It follows Arrow's [conventions for Arrow over HTTP](https://github.com/apache/arrow-experiments/tree/main/http)
where they say something.

## Requests

| Request | Answer |
|---|---|
| `POST /v1/query`, SQL in the body | Runs a query. Stream 0 of the result |
| `GET /v1/query/ID/N` | Stream `N` of the result, from 1 |
| `GET /v1/query/ID` | The query's state, as JSON |
| `GET /v1/query/ID/profile` | Where the query's time went, as JSON, for a query sent with `Iceblood-Profile`. 404 for others, and once the query is forgotten |
| `DELETE /v1/query/ID` | Cancels the query and frees its result. 204, also for an id that isn't known. Cancellation is cooperative: it is checked per batch, and reads from the catalog or the store are abandoned within about 20 ms; a sort, an upload, a commit that has been sent, and the final aggregation phase run to completion first. An engine that hasn't acknowledged the cancel within about 5 s is terminated, or within 60 s if it still buffers unread results of other queries, which are then lost as in a crash. Disconnecting before the response starts also cancels the query. If [equal queries](server.md#sizing) of other clients share its run, only this client's part ends |
| `POST /v1/schema`, SQL in the body | The result's schema, without running the query: an Arrow stream with no batches, and `Iceblood-Estimated-Rows: N` when the planner knows an estimate without reading extra data files |
| `GET /v1/namespaces[?parent=NAME]` | `{"namespaces":[["sales"],["sales","eu"]]}` |
| `GET /v1/tables[?namespace=NAME]` | `{"tables":[["sales","orders"]]}` |
| `POST /v1/transaction` | Begins a transaction: `{"id":"ID","idle_seconds":60}` |
| `POST /v1/transaction/commit`, `POST /v1/transaction/rollback` | Ends the transaction named by `Iceblood-Transaction`: `{}` |
| `POST /v1/upload/NAME/N` | Stages part `N` (from `0`) of Arrow IPC upload `NAME` inside the transaction named by `Iceblood-Transaction`: `{"rows":R,"parts":N+1}` |
| `DELETE /v1/upload/NAME` | Deletes staged upload `NAME` and frees its disk space and byte counters inside `Iceblood-Transaction`: `204` (`404` if unknown) |
| `POST /mcp` | The [Model Context Protocol](mcp.md), a protocol of its own: errors are JSON-RPC's, except those for the token and the origin |
| `GET /v1/auth/whoami` | The [caller](authentication.md): `{"principal_id":"local~ana","subject":"ana","provider":"local","scopes":["query:execute"],…}` |
| `POST /auth/token` | A [short-lived token](authentication.md#short-lived-tokens) for the credential that the request has: `{"access_token":"…","token_type":"Bearer","expires_in":60,"expires_at":1767052800}` |
| `POST /auth/temporary-password` | A [user and a password](authentication.md#temporary-passwords) for a few minutes: `{"username":"tmp_…","password":"…","expires_in":300,"expires_at":1767053040}` |
| `POST /auth/browser/start`, `GET /auth/browser/callback`, `POST /auth/browser/token` | What [`iceblood login`](authentication.md#signing-in-with-a-browser) uses |
| `GET /v1/server` | `{"name":"iceblood","version":"0.1.0","commit":"15bc42b0","protocol":1,"codecs":["lz4","zstd"],"max_streams":16,"parameters":true,"transactions":false,"features":["types","estimates"]}` (with `--allow-writes`, `"features"` also includes `"uploads"` and `"max_upload_bytes"` reports `--max-upload-bytes`) |

Bodies are UTF-8. A namespace of several parts is written with `%1F` between them, as in Iceberg's
REST catalogs, and each part is percent-encoded. A table's own schema is that of
`select * from "sales"."orders"`.

### Request headers

| Header | Meaning |
|---|---|
| `Authorization: Bearer TOKEN` | The server's token, or a token or key of [`--auth-config`](authentication.md). Required on every request when the server has either |
| `Authorization: Basic CREDENTIALS` | A [user and a password](authentication.md#users-and-passwords) |
| `Accept: application/vnd.apache.arrow.stream; codecs="zstd, lz4"` | The compression the client can read, best first. Without `codecs`, buffers aren't compressed |
| `Iceblood-Batch-Bytes: 8388608` | Cut batches to about this many bytes. One row can have more. Left to the server when absent |
| `Iceblood-Max-Streams: 8` | How many streams the client will read side by side. 1 when absent |
| `Iceblood-Query-Id: ID` | An id for the query, chosen by the client so that it can cancel before the answer starts. 1 to 64 letters, digits, `-` and `_`, and hard to guess: an id is a key to its result. The server makes one when absent |
| `Iceblood-Transaction: ID` | Runs the request in this transaction. Applies to `/v1/query`, `/v1/schema`, `/v1/namespaces`, `/v1/tables`, and `/v1/upload` |
| `Iceblood-Profile: 1` | Records the query's profile, for `GET /v1/query/ID/profile` |
| `Iceblood-Types: sql` | Adds `iceblood:type` field metadata on `POST /v1/query` and `POST /v1/schema` wherever the SQL type differs from the Arrow type's default meaning below (including nested inner fields). Absent by default, leaving wire bytes unchanged |
| `traceparent`, `tracestate` | The client's span, as in [W3C Trace Context](https://www.w3.org/TR/trace-context/). The server's spans go under it when it [exports traces](tracing.md) |

A profile is `{"spans":[...],"spans_dropped":0}`. A span has a `name`, `start_ns` since the first one began, `elapsed_ns`,
`attributes`, the `spans` within it, and an `error` if it failed. Names and attributes can change between versions.

### Parameters

A query can have parameters, written `?` or `$1`, whose values travel beside the SQL and are never part of
its text. They follow the SQL in the body of `POST /v1/query` or `POST /v1/schema`:

| Header | Meaning |
|---|---|
| `Iceblood-Sql-Length: N` | The body's first `N` bytes are the SQL, and the rest is an Arrow IPC stream. Without it, the whole body is SQL |

The stream has one row, and its column `k` is parameter `k`, whatever the column is called. The types are:

| Arrow type | Becomes |
|---|---|
| Null, and a null of any type below | NULL |
| Bool, Utf8, LargeUtf8 | The same |
| Int8 to Int64, UInt8 to UInt64 | A whole number |
| Decimal128 with a scale of 0 or more | A decimal of that precision and scale |
| Float32, Float64 | A double |
| Date32, Date64 | A date. A Date64 with a time of day is an error (`22003`) |
| Timestamp in any unit | A timestamp, in nanoseconds if the parameter is and in microseconds otherwise, with a time zone if the parameter has one. One out of range is an error (`22003`) |

Any other type is refused with 501 `0A000`. `"parameters":true` in `/v1/server` says that the server takes
parameters.

## Transactions

Servers with `"transactions":true` in `/v1/server` (started with `--allow-writes`) support multi-statement transactions
with the [isolation and conflict rules](tables.md#transactions) of the CLI. `BEGIN`, `COMMIT` and `ROLLBACK` as SQL text are
refused with 501 `0A000`.

```sh
S=http://127.0.0.1:8123/v1
TX=$(curl -s -X POST $S/transaction | jq -r .id)
curl -s -H "Iceblood-Transaction: $TX" --data 'DELETE FROM sales.orders WHERE id = 1' $S/query > /dev/null
curl -s -H "Iceblood-Transaction: $TX" -X POST $S/transaction/commit
```

- **Ownership**: The id has 128 random bits, and the server never repeats it in errors, logs or traces. With [`--auth-config`](authentication.md), it works only for the caller who began the transaction; others get 404.
- **Concurrency**: One statement at a time per transaction; a second one gets 409 `55006`. Transactions beyond
  `--transactions` wait up to 10 seconds for a slot, then get 503 `53300`.
- **Idle timeout**: 60 seconds when another client waits for a slot, 10 minutes otherwise, from the end of the last request. A transaction isn't idle while the body of an upload part arrives. Afterwards requests get 409 `25P03`.
- **Maximum duration**: `--transaction-timeout`, 1 hour by default. Afterwards statements and commit get 409 `25P04`, also in an active
  transaction.
- **Engine loss**: The transaction is pinned to one engine process. If that crashes, or is terminated because a cancelled
  statement didn't stop, the transaction is aborted (409 `25P02`). Data files it had written stay until `remove_orphan_files`.
- **Commit**: Not cancelled by a client disconnect. The outcome is kept for 10 minutes (4,096 outcomes, commits longest), so commit and
  rollback are idempotent: after a lost response, repeat the request. A repeated commit that gets 404 `25P01` has an unknown outcome, also if the first one was answered with 503 `55006`.
  So has one that gets 401, 403, 429 or `55006`: that answer was given without looking at what the first request did.
  Commit of an aborted transaction returns why it was aborted, and rollback of one succeeds. Rollback of a committed transaction gets 409 `25P01`. A failed commit, such as a write conflict (`40001`), aborts the transaction.
- **Unknown outcome**: 502 `08007` means that the engine or the catalog's answer was lost during the commit, or that only a part of it was done, which the message names. Check the tables before
  running the transaction again.
- **Lost statement response**: A statement that may write and whose response is lost may or may not be part of the transaction, so roll it
  back. The ADBC driver does: after such a failure `Commit` sends a rollback and fails with `25P02`. A lost `SELECT` can be repeated.

## Uploads

Servers with `"uploads"` in `GET /v1/server`'s `"features"` (started with `--allow-writes`) accept client-supplied Arrow IPC streams inside an open transaction and expose them to SQL as `iceblood_upload('NAME')`.

- **Staging parts**: `POST /v1/upload/NAME/N` with `Iceblood-Transaction: ID`. `NAME` matches `[a-z0-9_]{1,64}` and `N` counts from `0`. The body is one complete Arrow IPC stream (schema, optional dictionaries, zero or more record batches, and end-of-stream marker), up to 16 MB, with plain, LZ4 (`LZ4_FRAME`), or Zstd (`ZSTD`) compressed buffers. Field metadata `iceblood:type` is honored. Schema-only streams (zero batches) and zero-row batches are valid.
- **Validation and response**: The engine validates the stream in full before storing it raw and answers `200 OK` with `{"rows":R,"parts":N+1}`. Schema differences from part `0` (column names, types, or `iceblood:type`) return `400 22000`; unsupported Arrow types return `501 0A000` naming the type. Any failed part leaves earlier parts and the transaction intact.
- **Ordering and retries**: Parts arrive in order starting at `0`. Repeating the last accepted `N` with identical bytes (verified by SHA-256 and length) returns `200 OK` without storing or charging again. Repeating `N` with different bytes, skipping a part, or repeating an earlier part returns `409 55000`.
- **Deletion and reuse**: `DELETE /v1/upload/NAME` returns `204` (`404 02000` if unknown), removes the part files, and returns the byte counters. The same `NAME` may then be uploaded again in the same transaction starting at `N = 0` with a different schema.
- **Reading in SQL**: Inside the owning transaction, `iceblood_upload('NAME')` is a table function usable anywhere a table is (`SELECT`, `JOIN`, `INSERT INTO ... SELECT`, `CREATE TABLE AS`, `MERGE`, subqueries, repeated references). Row order is not preserved without `ORDER BY`. Calling it outside a transaction or for an unknown name returns the same error without revealing whether any upload exists. Views (`CREATE [TEMP] VIEW`), materialized views, and stored macros (`CREATE MACRO`) cannot reference `iceblood_upload`.
- **Authorization and quotas**: Checked from the request head before reading the body or sending `100 Continue`. Without `--allow-writes`: `403 25006`. With `--auth-config` / OAuth: requires both `transaction:manage` and `query:mutate` (`403 42501`), and the transaction must belong to the caller (foreign transactions answer `404 25P01`). Per-caller (or per-transaction when no identities are configured) bytes are capped by `--max-upload-bytes` (`413 54000`, also reported as `max_upload_bytes` in `GET /v1/server`), server-wide bytes by `--max-uploads-total` (`503 53100`), and each transaction is capped at 16 active upload names and 100,000 parts (`413 54000`). Full disk returns `503 53100` after removing any partial file. Uploads do not take or wait for a query turn.
- **Lifecycle**: Part files are stored with mode `0600` inside `0700` numeric directories under the engine's temporary directory and are removed (and front-side counters returned) on `DELETE`, `COMMIT`, `ROLLBACK`, idle or `--transaction-timeout` expiry, engine termination, or server shutdown.

## Results

A successful `POST /v1/query` answers 200 with `Content-Type: application/vnd.apache.arrow.stream`
and these headers, before any data:

| Header | Meaning |
|---|---|
| `Iceblood-Query-Id` | The query's id |
| `Iceblood-Streams` | How many streams the result has, from 1 to what the client asked for |
| `Iceblood-Rows` | Rows in the whole result. Absent if the query still runs: large results are sent meanwhile |

`POST /v1/schema` answers with `Iceblood-Estimated-Rows: N` when the planner can estimate the result's row count from metadata already loaded by planning without reading extra data files (for `SELECT * FROM t`, the row count of `t`'s current snapshot). The header is omitted when the estimate is unknown or when the caller reads through a restricted barrier such as a secure view whose underlying cardinality would otherwise be revealed.

`"features"` in `GET /v1/server` advertises optional protocol additions: `"types"` (`Iceblood-Types: sql`), `"estimates"` (`Iceblood-Estimated-Rows`), and `"uploads"` (`POST`/`DELETE /v1/upload` and `iceblood_upload(...)`, present only when `--allow-writes` is enabled). Clients must accept servers whose `/v1/server` JSON omits `"features"`.

The body is stream 0. A result of one stream therefore takes one round trip, and a small result always
has one stream. When there are more, the client fetches the others with `GET /v1/query/ID/N`, each on
its own connection, while it reads the first.

Each stream is complete by itself: a schema message, record batches, and the end-of-stream marker. All
streams of a result have the same schema. Compression is only ever Arrow's own, of buffers inside a
batch (`BodyCompression`, `LZ4_FRAME` or `ZSTD`). There is never a `Content-Encoding`.

**Order.** Batches are dealt out in turn: batch `b` of the result is in stream `b mod N`. To get rows
in the query's order (`ORDER BY`), read one batch from each stream in turn, from stream 0, until one ends. A client
that doesn't care about order can take batches as they come. Batches are of any size.

**Each stream is read once.** The server frees the result once all its streams are read, or when
nobody has read a stream of it for 60 seconds.

### Types

| SQL | Arrow |
|---|---|
| `BOOLEAN` | `Bool` |
| `TINYINT`, `SMALLINT`, `INTEGER`, `BIGINT` | `Int8`, `Int16`, `Int32`, `Int64` (`Decimal128(38, 0)` when a value overflows 64 bits) |
| `UTINYINT`, `USMALLINT`, `UINTEGER`, `UBIGINT` | `UInt8`, `UInt16`, `UInt32`, `UInt64` |
| `HUGEINT` | `Decimal128(38, 0)` |
| `DECIMAL(p, s)` | `Decimal128(p, s)` |
| `REAL` (`FLOAT`) | `Float32` |
| `DOUBLE` | `Float64` |
| `DATE` | `Date32` |
| `TIME` | `Time64(MICROSECOND)` |
| `TIMESTAMP_S`, `TIMESTAMP_MS`, `TIMESTAMP`, `TIMESTAMP_NS` | `Timestamp(SECOND \| MILLISECOND \| MICROSECOND \| NANOSECOND)` without a time zone |
| `TIMESTAMPTZ`, `TIMESTAMPTZ_NS` | `Timestamp(MICROSECOND \| NANOSECOND)` with time zone `UTC` |
| `BLOB` | `Binary` |
| `UUID` | `FixedSizeBinary(16)` |
| `VARCHAR`, `JSON`, `BIT`, `ENUM`, `TIMETZ`, `TIME_NS`, `UHUGEINT`, `BIGNUM` | `Utf8` |
| `INTERVAL` | `Interval(MONTH_DAY_NANO)` |
| `LIST` | `List` |
| `MAP` | `Map`, keys not sorted |
| `STRUCT` | `Struct` |
| `NULL` | `Null` |

Inside nested types (`LIST`, `MAP`, `STRUCT`), narrow integers widen to `Int64` (`UBIGINT` to `Decimal128(20, 0)`), `REAL` to `Float64`, and `TIMESTAMP_S`/`TIMESTAMP_MS` to `Timestamp(MICROSECOND)`. Geometries are encoded as WKB with extension `geoarrow.wkb`, and `VARIANT` columns as `arrow.parquet.variant`.

A decimal column with a value past 64 bits, or past the precision it was declared with, has precision
38. What `POST /v1/schema` says is
therefore a forecast: these columns can differ in the result.

Clients must follow the schema and not this table: later versions may send dictionaries or views to
clients that say they can read them.

When `Iceblood-Types: sql` is sent on `POST /v1/query` or `POST /v1/schema`, any field (or nested inner
field) whose SQL type differs from what its Arrow type stands for carries the metadata key
`iceblood:type` set to a `CAST(... AS <type>)`-compatible SQL type name (for example `JSON`, `UUID`,
`BIT`, `ENUM('a', 'b')`, `TIME WITH TIME ZONE`, `TIME_NS`, `BIGNUM`, `UHUGEINT`, `HUGEINT`, `VARIANT`,
`GEOMETRY(...)`, `TUPLE(...)`, `UNION(...)`, `T[N]`, or narrowed/widened nested leaves). Fields whose
SQL type already matches the Arrow type omit the key. Without `Iceblood-Types: sql`, no `iceblood:type`
metadata is emitted.

## Errors

A failed request answers with a status of 400 or more and JSON:

```json
{"error":{"message":"no column l_quantty","sqlstate":"42000","line":1,"column":8}}
```

`line` and `column` count from 1, and are only there when the error has a place in the query.

| Status | `sqlstate` | When |
|---|---|---|
| 400 | `42000` | The SQL is wrong |
| 400 | `08P01` | The request is wrong. This includes a second `Host`, `Authorization`, `Mcp-Method`, `Mcp-Name`, or `MCP-Protocol-Version` header |
| 400 | `22003` | A number doesn't fit. Results hold up to 38 digits. In an upload also a batch that is too large for `--memory` once decompressed |
| 400 | `22000` | A value isn't what a function or a cast takes, or something is divided by zero |
| 400 | `25001` | `POST /v1/transaction` with an `Iceblood-Transaction` header |
| 401 | `28000` | The credential is missing, wrong, or has expired. Tokens of the [provider of `--oauth-issuer`](mcp.md#oauth) count only at `/mcp` |
| 403 | `28000` | No credential is configured, and the request has a non-loopback `Host`, a foreign `Origin`, or a cross-site `Sec-Fetch-Site`. A foreign `Origin` with a password. At `/mcp`, a foreign `Origin` with a token too |
| 403 | `42501` | The caller lacks the [scope](authentication.md#scopes) |
| 403 | `25006` | The statement changes a table or begins a transaction, and the server was started without `--allow-writes` |
| 429 | `53300` | Too many wrong passwords or browser logins |
| 400 | `42P02` | The query has a parameter without a value |
| 404 | `42P01` | There is no such table |
| 404 | `02000` | There is no such query or stream, or it was read already |
| 405 | `08P01` | The address takes another method |
| 404 | `25P01` | There is no such transaction, or its outcome has expired |
| 409 | `25P01` | The transaction was already committed or rolled back |
| 409 | `25P02`, `25P03`, `25P04` | The transaction was aborted: engine loss, idle timeout, maximum duration |
| 409 | `55006` | Another statement of the transaction is running, or its commit or rollback |
| 409 | `40001` | A write conflict that retries did not resolve, or a local file was replaced while the statement read it |
| 409 | `42710` | The query id is in use |
| 411, 413, 431 | `08P01` | The query has no `Content-Length`, or it or the request's head is too long |
| 413 | `54000` | The result is larger than `--max-result`, or an upload exceeds `--max-upload-bytes`, 16 names, or 100,000 parts in a transaction |
| 499 | `57014` | The statement was cancelled, or ran longer than `--query-timeout`. If it may have made its change before that, the message says so |
| 500 | `XX000` | Internal error, or the engine process crashed or exceeded `--engine-memory` during a query. Queries on other engines are unaffected |
| 500 | `53200` | The query exceeded its memory with state that can't be spilled |
| 500 | `53100` | No space left on the server's disk for a file that `COPY` or a local table writes |
| 501 | `0A000` | Not supported (including unsupported Arrow types in uploads, naming the type) |
| 502 | `58030` | Storage or the catalog failed |
| 502 | `08007` | Outcome unknown or partly done: the catalog's answer was lost, a part was committed and the rest failed, or the engine process during a commit or a statement that changes tables. Check the tables before running it again |
| 503 | `55006` | A repeated commit or rollback waited 30 seconds for the first one, or too many others wait |
| 503 | `53100` | The result was read too slowly, `--temp` has no room for more of it, and other queries waited (seen as the reason of a stream that ended early); or an upload exceeded `--max-uploads-total` or ran out of disk space (`ENOSPC`) |
| 503 | `53300` | More queries wait than `--max-waiting`, the query waited longer than `--wait-timeout`, or too many transactions are open. `Retry-After` says when to try again |

Connections are kept alive after an error, except after a malformed request, a 401, or a 403 for a rejected origin. Those
responses carry `Connection: close`.

### Timeouts and connection limits

| Limit | Value |
|---|---|
| TLS handshake | 10 s |
| Request head | 10 s |
| Request body | 30 s + 1 s per 64 KB |
| Keep-alive idle | 2 min |
| Client's machine doesn't answer (TCP keepalive, not on Windows) | 1 min |
| Response throughput | At least 17 KB/s, averaged over 1 min |
| Responses blocked on a slow client | 128. Beyond that, responses blocked for over 2 s per MB are cut off, first those of the client address with the most, longest blocked first. All IPv6 clients count as one address |
| Waiting for a turn to run | None, unless `--wait-timeout` sets one. A client that disconnects or cancels leaves the line. The state is `running` meanwhile |
| Statement runtime | None, unless `--query-timeout` sets one (1 to 86,400 s). Waiting for a turn doesn't count; past it the statement is cancelled with 499 `57014` |
| `GET /v1/query/ID/N` on a running query | 30 s, then 503. At most 64 at once |
| Concurrent connections | 4,096, or less if `RLIMIT_NOFILE` is lower. At the limit, one that has been silent for a second makes room for a new client. If there is none, new clients wait to connect, and connections are closed after each answer (`Connection: close`) so that all have their turn |

**After a stream has started,** a failure can't change the status. A large result starts before its query has ended, so this can be any error of the query. The server then closes the
connection without the last HTTP chunk and without Arrow's end-of-stream marker. A client must treat a
body that ends early as a failure, never as a short result. `GET /v1/query/ID` then says why:

```json
{"id":"q1","state":"failed","error":{"message":"...","sqlstate":"58030"}}
```

`state` is `running` (no stream can be read yet), `ready`, `done`, `failed` or `cancelled`. It is kept for 60 seconds after the end,
or less on a busy server, which forgets the queries that ended longest ago once it knows 1,024.

## Child server mode (`--as-child`)

Bindings that manage a local engine process can start `iceblood serve --as-child` with normal engine flags (`--folder`, `--init`, `--no-init`, `--namespace`, `--workers`, `--queries`, `--total-memory`, `--cache-memory`, `--disk-cache`, `--disk-cache-size`, `--temp`, `--allow-paths`, `--allow-writes`) and speak the HTTP/1.1 protocol above over loopback:

- **Token**: write a single non-empty bearer token line (`<token>\n`) to standard input (never pass it in argv or the environment). `ICEBLOOD_TOKEN` is ignored; an empty token exits with code 2.
- **Listener**: binds `127.0.0.1:0` only. `--listen`, `--pg-listen`, `--flight-listen`, `--cert`, `--key`, `--auth-config`, `ICEBLOOD_AUTH_CONFIG`, `--oauth-*`, and `--public-url` are refused.
- **Startup handshake**: writes exactly one JSON line to standard output and nothing else (`listening on` is suppressed):
  - Ready: `{"port":40123,"version":"iceblood 0.4.2 (abcd1234)"}`
  - Failure: `{"error":"..."}` followed by a non-zero exit.
- **Lifecycle**: keep standard input open while the server is needed. When standard input reaches EOF (including if the parent dies with `SIGKILL`), the front terminates its engine subprocesses, removes its temporary directories and `/dev/shm` cache, and exits 0.

## Versions

`/v1/` changes only by addition: new headers, JSON fields and types. A client ignores what it doesn't
know. Anything else gets a new prefix.
