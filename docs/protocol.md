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
| `DELETE /v1/query/ID` | Cancels the query and frees its result. 204, also for an id that isn't known. Cancellation is cooperative and checked per batch; a sort or the final aggregation phase runs to completion first. An engine that hasn't acknowledged the cancel within about 5 s is terminated, or within 60 s if it still buffers unread results of other queries, which are then lost as in a crash. Disconnecting before the response starts also cancels the query |
| `POST /v1/schema`, SQL in the body | The result's schema, without running the query: an Arrow stream with no batches |
| `GET /v1/namespaces[?parent=NAME]` | `{"namespaces":[["sales"],["sales","eu"]]}` |
| `GET /v1/tables[?namespace=NAME]` | `{"tables":[["sales","orders"]]}` |
| `GET /v1/server` | `{"name":"iceblood","version":"0.1.0","protocol":1,"codecs":["lz4","zstd"],"max_streams":16,"parameters":true}` |

Bodies are UTF-8. A namespace of several parts is written with `%1F` between them, as in Iceberg's
REST catalogs, and each part is percent-encoded. A table's own schema is that of
`select * from "sales"."orders"`.

### Request headers

| Header | Meaning |
|---|---|
| `Authorization: Bearer TOKEN` | Required on every request when the server has a token |
| `Accept: application/vnd.apache.arrow.stream; codecs="zstd, lz4"` | The compression the client can read, best first. Without `codecs`, buffers aren't compressed |
| `Iceblood-Max-Streams: 8` | How many streams the client will read side by side. 1 when absent |
| `Iceblood-Query-Id: ID` | An id for the query, chosen by the client so that it can cancel before the answer starts. 1 to 64 letters, digits, `-` and `_`, and hard to guess: an id is a key to its result. The server makes one when absent |
| `Iceblood-Profile: 1` | Records the query's profile, for `GET /v1/query/ID/profile` |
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

## Results

A successful `POST /v1/query` answers 200 with `Content-Type: application/vnd.apache.arrow.stream`
and these headers, before any data:

| Header | Meaning |
|---|---|
| `Iceblood-Query-Id` | The query's id |
| `Iceblood-Streams` | How many streams the result has, from 1 to what the client asked for |
| `Iceblood-Rows` | Rows in the whole result. Absent if the server doesn't know yet |

The body is stream 0. A result of one stream therefore takes one round trip, and a small result always
has one stream. When there are more, the client fetches the others with `GET /v1/query/ID/N`, each on
its own connection, while it reads the first.

Each stream is complete by itself: a schema message, record batches, and the end-of-stream marker. All
streams of a result have the same schema. Compression is only ever Arrow's own, of buffers inside a
batch (`BodyCompression`, `LZ4_FRAME` or `ZSTD`). There is never a `Content-Encoding`.

**Order.** Batches are dealt out in turn: batch `b` of the result is in stream `b mod N`. To get rows
in the query's order, read one batch from each stream in turn, from stream 0, until one ends. A client
that doesn't care about order can take batches as they come. Batches are of any size.

**Each stream is read once.** The server frees the result once all its streams are read, or when
nobody has read a stream of it for 60 seconds.

### Types

| SQL | Arrow |
|---|---|
| boolean | `Bool` |
| integers | `Int64`, or `Decimal128(38, 0)` when a value of the column is past 64 bits |
| decimal(p, s) | `Decimal128(p, s)` |
| real, double | `Float64` |
| date | `Date32` |
| timestamp | `Timestamp(MICROSECOND)`, or `NANOSECOND` for one in nanoseconds, without a time zone |
| timestamptz | `Timestamp(MICROSECOND)`, or `NANOSECOND` for one in nanoseconds, with the time zone `UTC` |
| text | `Utf8` |
| interval | `Interval(MONTH_DAY_NANO)` |
| list | `List` |
| map | `Map`, keys not sorted |
| struct | `Struct` |
| null | `Null` |

A decimal column with a value past 64 bits, or past the precision it was declared with, has precision
38. What `POST /v1/schema` says is
therefore a forecast: these columns can differ in the result.

Clients must follow the schema and not this table: later versions may send narrower integers,
dictionaries or views to clients that say they can read them.

## Errors

A failed request answers with a status of 400 or more and JSON:

```json
{"error":{"message":"no column l_quantty","sqlstate":"42000","line":1,"column":8}}
```

`line` and `column` count from 1, and are only there when the error has a place in the query.

| Status | `sqlstate` | When |
|---|---|---|
| 400 | `42000` | The SQL is wrong |
| 400 | `08P01` | The request is wrong |
| 400 | `22003` | A number doesn't fit. Results hold up to 38 digits |
| 400 | `22000` | A value isn't what a function or a cast takes, or something is divided by zero |
| 401 | `28000` | The token is missing or wrong |
| 403 | `28000` | No token is configured, and the request has a non-loopback `Host`, a foreign `Origin`, or a cross-site `Sec-Fetch-Site` |
| 403 | `25006` | The statement changes a table, and the server was started without `--allow-writes` |
| 400 | `42P02` | The query has a parameter without a value |
| 404 | `42P01` | There is no such table |
| 404 | `02000` | There is no such query or stream, or it was read already |
| 405 | `08P01` | The address takes another method |
| 409 | `42710` | The query id is in use |
| 411, 413, 431 | `08P01` | The query has no `Content-Length`, or it or the request's head is too long |
| 499 | `57014` | The query was cancelled |
| 500 | `XX000` | Internal error, or the engine process crashed or exceeded `--engine-memory`. Queries on other engines are unaffected |
| 501 | `0A000` | Not supported |
| 502 | `58030` | Storage or the catalog failed |
| 503 | `53300` | Too many queries at once. `Retry-After` says when to try again |

Connections are kept alive after an error, except after a malformed request, a 401, or a 403 for a rejected origin. Those
responses carry `Connection: close`.

### Timeouts and connection limits

| Limit | Value |
|---|---|
| TLS handshake | 10 s |
| Request head | 10 s |
| Request body | 30 s + 1 s per 64 KB |
| Keep-alive idle | 2 min |
| Response throughput | At least 17 KB/s, averaged over 1 min |
| `GET /v1/query/ID/N` on a running query | 30 s, then 503 |
| Concurrent connections | 4,096, or less if `RLIMIT_NOFILE` is lower. At the limit, the oldest connection without an accepted request is evicted |

**After a stream has started,** a failure can't change the status. The server then closes the
connection without the last HTTP chunk and without Arrow's end-of-stream marker. A client must treat a
body that ends early as a failure, never as a short result. `GET /v1/query/ID` then says why:

```json
{"id":"q1","state":"failed","error":{"message":"...","sqlstate":"58030"}}
```

`state` is `running`, `ready`, `done`, `failed` or `cancelled`. It is kept for 60 seconds after the end,
or less on a busy server, which forgets the queries that ended longest ago once it knows 1,024.

## Versions

`/v1/` changes only by addition: new headers, JSON fields and types. A client ignores what it doesn't
know. Anything else gets a new prefix.
