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
- **CLI**: set `TRACEPARENT` (and `TRACESTATE`) in the environment.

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

## SQL logging and profiling

In addition to OTLP tracing and `--profile`, iceblood implements DuckDB's SQL logging and profiling interfaces for session-local inspection and file export.

### Logging (`CALL enable_logging`, `duckdb_logs`)

```sql
CALL enable_logging('FileSystem');
SELECT count(*) FROM 'orders.parquet';
SELECT op, path, sum(bytes) FROM duckdb_logs_parsed('FileSystem') GROUP BY op, path;
CALL disable_logging();
CALL truncate_duckdb_logs();
```

- **Procedures**:
  - `CALL enable_logging([type | types], [level := 'INFO'], [storage := 'memory'|'stdout'|'file'], [storage_path := '<path>'], [storage_config := {...}])`
  - `CALL disable_logging()` — disables recording while preserving in-memory entries.
  - `CALL truncate_duckdb_logs()` — clears in-memory entries and contexts (and truncates CSV log files when using file storage).
  - `CALL write_log(message, [type := 'UserLog'], [level := 'INFO'])` — emits a log entry if enabled and accepted by level and type filters.
- **Settings**: `enable_logging`, `logging_level` (`TRACE`..`FATAL`), `logging_mode` (`LEVEL_ONLY`, `ENABLE_SELECTED`, `DISABLE_SELECTED`), `logging_storage` (`memory`, `stdout`, `file`), `enabled_log_types`, and `disabled_log_types`.
- **Views & functions**: `duckdb_logs()` / `duckdb_logs`, `duckdb_log_contexts()` / `duckdb_log_contexts`, `duckdb_logs_parsed([type])`, and `parse_duckdb_log_message(type, message)`.
- **Recorded events**: `QueryLog` (executed SQL statements), `FileSystem` (local file `OPEN`, `READ`, `WRITE` operations with paths, byte counts, and offsets), `HTTP` (object-store and catalog requests from `pkg/trace`), and `UserLog`.
- **File storage**: a `.csv` `storage_path` writes a single denormalized CSV file; a directory path (or `storage_config := {'normalize': true}`) writes `duckdb_log_contexts.csv` and `duckdb_log_entries.csv`.

### Profiling output (`PRAGMA enable_profiling`, `profiling_output`)

```sql
PRAGMA enable_profiling = 'json';
SET profiling_output = '/tmp/profile.json';
SET custom_profiling_settings = '{"CPU_TIME": true, "LATENCY": true, "OPERATOR_TIMING": true, "OPERATOR_CARDINALITY": true}';
SELECT region, sum(total) FROM orders GROUP BY region;
PRAGMA disable_profiling;
```

- **Formats**: `query_tree` (default when `PRAGMA enable_profiling` has no value), `query_tree_optimizer` (includes planner/optimizer phase timings), `json`, `html`, `graphviz`, and `no_output`.
- **Settings**: `enable_profiling` (`enable_profile`), `profiling_output` (`profile_output`, overwritten per profiled statement), `profiling_mode` (`standard`, `detailed`, `all`), `profiling_coverage` (`SELECT` or `ALL`), `custom_profiling_settings`, and `tracked_metrics`.
- When `profiling_output` is empty and format is not `no_output`, the CLI prints the rendered profile to `stderr`.

