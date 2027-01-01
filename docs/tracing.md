# Tracing with OpenTelemetry

The CLI and `iceblood serve` export traces over OTLP to an OpenTelemetry Collector, or to any backend with an OTLP/HTTP endpoint (Jaeger, Tempo, Honeycomb, Datadog Agent). Tracing is off by default. The exporter is part of iceblood and needs no SDK or agent.

```sh
export OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318   # turns tracing on

iceblood 'SELECT count(*) FROM prod.sales.orders'          # one trace per statement
iceblood serve                                             # one trace per HTTP request
```

For a profile on the terminal or as JSON, without a collector, see [profiling](performance.md#profiling-with-explain-and-explain-analyze).

## Spans

| Span | Kind | Content |
|---|---|---|
| `POST /v1/query` and other routes | server | HTTP request to `iceblood serve`: method, route, status |
| `wait for an engine`, `send the answer` | internal | Queueing for one of `--queries` slots, and streaming of the result |
| `SELECT orders`, `INSERT`, ... | internal | The statement: tables, returned rows, SQLSTATE on failure |
| `parse`, `open tables`, `bind`, `optimize`, `run`, `write files`, `commit` | internal | Phases of the statement. `run` carries total network wait, the peak private memory of the process (`iceblood.peak_bytes`, sampled) and what operators, block cache, read buffers and delete bitmaps held of it |
| `scan orders`, `sort by ...`, ... | internal | Stages, with files, row groups and pages read and skipped, decode time, spilled bytes |
| `scan`, `join`, `aggregate`, ... | internal | Operators of a stage: `iceblood.step`, rows, expected rows, summed worker time |
| `GET`, `PUT`, ... | client | Object-store and catalog requests: URL, range, status, bytes, time to first byte, retries, hedges |
| `connect` | client | A new connection to an object store or catalog: server, time for DNS, TCP and TLS. The wait of a request that dialed is part of its own span too |
| `look up` | internal | One DNS lookup, for all event loops: host name |

Attributes follow the OpenTelemetry [database](https://opentelemetry.io/docs/specs/semconv/database/database-spans/) and [HTTP](https://opentelemetry.io/docs/specs/semconv/http/http-spans/) semantic conventions. Those without a convention start with `iceblood.`. A statement keeps up to 4,096 spans.

## Trace context

- **HTTP clients**: `iceblood serve` reads the W3C `traceparent` and `tracestate` request headers, so its spans join the caller's trace.
- **ADBC**: set `adbc.telemetry.trace_parent` on a database, connection, or statement.
- **CLI, notebook engine**: set `TRACEPARENT` (and `TRACESTATE`) in the environment.

With the default sampler, a caller that marks its trace as not sampled turns tracing off for that request.

## Privacy

> [!WARNING]
> Traces contain table names, column names, and object URLs. Send them only to a backend that may hold these.

| `ICEBLOOD_TRACE_SQL` | Exported SQL |
|---|---|
| `redacted` (default) | Statement text with every literal replaced by `?` |
| `off` | No statement text |
| `full` | Statement text with literals, and operator descriptions with constants |

Statements that hold credentials (`CREATE SECRET`, `ATTACH`) are redacted in every mode. Query strings (such as presigned signatures), user names, and passwords are removed from URLs in every mode, and partition values in paths are replaced by `*`. Request headers, query ids, and parameter values are never exported.

## Configuration

The standard variables apply. Variables named `OTEL_EXPORTER_OTLP_TRACES_*` take precedence over `OTEL_EXPORTER_OTLP_*`.

| Variable | Default | Description |
|---|---|---|
| `OTEL_EXPORTER_OTLP_ENDPOINT` | none | Base URL of the collector. `/v1/traces` is appended |
| `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` | none | Full URL for traces, used as it is |
| `OTEL_TRACES_EXPORTER` | `otlp` with an endpoint, else `none` | `otlp` without an endpoint exports to `http://localhost:4318` |
| `OTEL_EXPORTER_OTLP_HEADERS` | none | Headers for the collector, such as `authorization=Bearer%20TOKEN` |
| `OTEL_EXPORTER_OTLP_PROTOCOL` | `http/protobuf` | The only supported protocol. `grpc` turns tracing off with a warning |
| `OTEL_EXPORTER_OTLP_COMPRESSION` | `none` | `gzip` or `none` |
| `OTEL_EXPORTER_OTLP_TIMEOUT` | `10000` | Milliseconds per batch, retries included |
| `OTEL_EXPORTER_OTLP_CERTIFICATE` | system CAs | PEM file of trusted certificate authorities |
| `OTEL_SERVICE_NAME`, `OTEL_RESOURCE_ATTRIBUTES` | `iceblood` | Resource attributes |
| `OTEL_TRACES_SAMPLER`, `OTEL_TRACES_SAMPLER_ARG` | `parentbased_always_on` | `always_on`, `always_off`, `traceidratio`, and their `parentbased_` forms |
| `OTEL_BSP_SCHEDULE_DELAY` | `5000` | Longest time that spans wait for a batch, in milliseconds |
| `OTEL_BSP_MAX_QUEUE_SIZE`, `OTEL_BSP_MAX_EXPORT_BATCH_SIZE` | `2048`, `512` | Spans queued and spans per request |
| `OTEL_SDK_DISABLED` | `false` | `true` turns tracing off |

## Failure behavior and overhead

- **Queries never wait for the collector**: a background thread exports spans. When the queue is full, new traces are dropped. An unreachable collector is reported on `stderr` once per outage.
- **CLI exit**: the CLI waits up to 1 second at exit for the last batch.
- **Stopped statements**: a statement that fails, is cancelled, or is ended by `SIGINT` or `SIGTERM` is exported with `iceblood.incomplete` on its span, the running step, and requests without an answer. The trace doesn't wait for the statement's workers.
- **Server exit**: termination by signal drops request spans from the last `OTEL_BSP_SCHEDULE_DELAY`; engine processes still export their spans, those of running statements included.
- **Overhead**: over the 22 TPC-H queries at SF1 on local files (4 cores), CPU time with tracing off was within 1% of a build without it, which is the noise of the measurement. With tracing on, the CLI used about 5% more CPU and 1% more wall time ([script](../tests/tracing/overhead.py)).

## Current limitations

- OTLP export covers traces only; metrics and logs are not exported over OTLP.
- OTLP over HTTP with protobuf only: no gRPC, no JSON, and no client certificates.

## SQL logging

A session can log its statements, file reads and requests with DuckDB 2.0's procedures, views and settings:

```sql
CALL enable_logging('FileSystem');
SELECT count(*) FROM 'orders.parquet';
SELECT op, path, sum(bytes) FROM duckdb_logs_parsed('FileSystem') GROUP BY ALL;
CALL disable_logging();
```

| Log type | Lowest level | Entries |
| :--- | :--- | :--- |
| `QueryLog` | `INFO` | The text of each statement, literals and secrets included |
| `FileSystem` | `TRACE` | `OPEN`, `READ` and `WRITE` of local files, with path, bytes and position |
| `HTTP` | `DEBUG` | Requests to object stores and catalogs, with URL, duration and status. Headers aren't logged |

| Statement | Effect |
| :--- | :--- |
| `CALL enable_logging([types], level = .., storage = .., storage_path = .., storage_config = {..})` | Starts logging. Naming types selects them and sets `logging_level` to the lowest level they need, whatever `level` says |
| `CALL disable_logging()` | Stops logging and keeps the entries |
| `CALL truncate_duckdb_logs()` | Removes the entries, those in files too |
| `FROM duckdb_logs` | Entries with their connection, transaction and query |
| `FROM duckdb_logs()`, `FROM duckdb_log_contexts()` | Entries and contexts apart |
| `FROM duckdb_logs_parsed('HTTP')` | Entries of one type, with the message's fields as columns |
| `parse_duckdb_log_message('HTTP', message)` | A message as a struct |

- **Storage**: `memory` (the default) keeps the last 65,536 entries or 64 MB, and drops the older half beyond either. `stdout` prints CSV lines. `iceblood pipe`, and so the Python and Node packages, refuses it, as answers go there. `file` appends to a `.csv` file, or to `duckdb_log_contexts.csv` and `duckdb_log_entries.csv` in a directory. If the log can't be written, the next statement fails before it does anything.
- **Settings**: `logging_mode` is `LEVEL_ONLY`, `ENABLE_SELECTED` (only `enabled_log_types`) or `DISABLE_SELECTED` (all but `disabled_log_types`).
- **Servers don't log**: clients of `iceblood serve` share sessions, so a log would show one client's statements to the others. Settings in `init.sql` have no effect there. Its queries have traces and [profiles](server.md) instead.

## SQL profiling

```sql
PRAGMA enable_profiling = 'json';
SET profiling_output = 'profile.json';
SELECT region, sum(total) FROM orders GROUP BY region;
PRAGMA disable_profiling;
```

| Setting | Values |
| :--- | :--- |
| `enable_profiling` | `query_tree` (`PRAGMA enable_profiling` alone), `query_tree_optimizer` (with the time of each planning phase), `json`, `graphviz`, `no_output` |
| `profiling_output` | A file, overwritten by each profiled query. Without one, the CLI prints the profile to standard error |
| `profiling_coverage` | `SELECT`, or `ALL` for other statements too |
| `profiling_mode` | `standard`, `detailed`, `all` |
| `tracked_metrics` | Patterns of the metrics in the JSON, such as `['query.*', 'operator.timing']`. The default is `[*]` |

`CALL enable_profiling(format = .., save_location = .., mode = .., coverage = .., metrics = ..)` sets them in one statement. The JSON has DuckDB's groups (`io`, `operator`, `optimizer`, `physical_planner`, `planner`, `query`, `system`) with the metrics that iceblood measures. Operators are the steps of iceblood's own plan, and phases have its names. A server ignores these settings: its clients read profiles [over HTTP](server.md).
