# Architecture

iceblood is written entirely in [Blood](https://github.com/anomalyco/blood)—SQL parser, optimizer, execution engine, Parquet/ORC/Avro readers, Iceberg implementation, cloud storage clients, and TLS—with no C, C++, or Rust dependencies.

## Query lifecycle

1. **Parsing (`pkg/sql`)**: Lexes and parses SQL statements (including `ATTACH`/`USE` session commands) into an AST.
2. **Binding & planning (`pkg/engine`, `pkg/catalog`)**: Resolves catalog/folder tables at a consistent snapshot, binds columns and types, rewrites expressions, and pushes predicates into scans.
3. **Adaptive execution (`pkg/engine`)**: Runs small or selective subplans first, chooses join order from observed cardinalities, and pushes runtime join key filters into downstream scans.
4. **Scanning & I/O (`pkg/scan`, `pkg/objstore`, `pkg/parquet`)**: Reads Iceberg manifests, Parquet footers, and page indexes; issues coalesced byte-range requests via per-worker non-blocking I/O loops; decodes columns into 4,096-row vectorized batches. Filters execute inside the scan stage because they drive byte-range pruning and late materialization.
5. **Operators (`pkg/exec`)**: Evaluates expressions, joins, hash aggregations, sorts, window functions, and set operations over batches, spilling to disk under memory pressure.
6. **Output (`apps/iceblood`, `pkg/results`, `pkg/server`)**: The CLI formats CSV to `stdout`; `iceblood serve` encodes Arrow record batches (`pkg/results`) and streams them over HTTP.

Writes follow the reverse path: `pkg/pqwrite` encodes Parquet files (with adaptive encodings, page indexes, and column statistics) and `pkg/ledger` commits atomic Iceberg metadata snapshots.

## Package map

| Package | Responsibility |
|---|---|
| `apps/web` | WebAssembly module and its JavaScript host for browsers (see [WebAssembly](webassembly.md)) |
| `apps/iceblood` | Main CLI binary (`iceblood`, `iceblood serve`, `tables`, `fetch`) |
| `pkg/sql` | SQL lexer, parser, AST, and session statement parser |
| `pkg/engine` | Binder, optimizer, adaptive join driver, session/catalog manager, and `read_csv`/`read_json`/`read_parquet` planners |
| `pkg/exec` | Vectorized expression evaluator, joins, aggregations, sorts, windows, statistics, sketches, and spill operators |
| `pkg/scan` | Table/file scan planner and executor: pruning, delete application, prefetching, late materialization, 4,096-row batches |
| `pkg/parquet` | Parquet decoder: footers, page indexes, Bloom filters, and value encodings |
| `pkg/pqwrite` | Parquet encoder: levels, adaptive encodings/dictionaries, page indexes, column bounds (pure, no I/O) |
| `pkg/avro` | Avro data-file reader (transcodes into in-memory Parquet pages for the scan pipeline) |
| `pkg/orc` | ORC reader (maps stripes/statistics to the Parquet scan model and decodes projected stripes into Parquet pages) |
| `pkg/csv` | CSV dialect detection, row splitter, and quoting rules |
| `pkg/json` | JSON/NDJSON parser, path evaluator, and serializer |
| `pkg/variant` | Parquet/Iceberg `VARIANT` binary encoding/decoding and shredding (pure, no I/O) |
| `pkg/wkb` | Well-Known Binary (`GEOMETRY`/`GEOGRAPHY`), WKT, GeoJSON, and bounding-box handling |
| `pkg/iceberg` | Iceberg metadata JSON, manifests, partition transforms, schema evolution, and deletion vectors (pure, no I/O) |
| `pkg/ledger` | Table/view mutations, snapshot commits, compaction, and maintenance procedures |
| `pkg/catalog` | Iceberg REST catalog client (OAuth2, AWS SigV4, vended credentials, remote signing, multi-catalog links) |
| `pkg/puffin` | Iceberg Puffin file reader/writer for statistics and search indexes |
| `pkg/fts` | Full-text tokenization, phrase/token matching, and BM25 scoring |
| `pkg/vector` | Vector distance metrics, k-means clustering, 1-bit quantization, and IVF index structures (pure, no I/O) |
| `pkg/regex` | RE2-compatible regular expression engine |
| `pkg/reals` | Correctly rounded transcendental math lookup tables and kernels |
| `pkg/sequence` | Counters behind `CREATE SEQUENCE` and `NEXTVAL` (pure, no I/O) |
| `pkg/zone` | IANA time zone rules built into the binary, for `AT TIME ZONE` |
| `pkg/time` | IANA time zone rules (from the Blood repository; used by ORC file time zones) |
| `pkg/objstore` | Non-blocking HTTP/S3/GCS/Azure client, per-worker event loop, request coalescing, retries, hedging, caching, and signing |
| `pkg/pages` | Decompressed Parquet page cache, and pages that idle workers decompress ahead of a unit's decoder |
| `pkg/tls`, `pkg/tls/io` | TLS stack from Blood 0.0.19 with bulk-read optimizations and RS256 support |
| `pkg/bitmap` | Roaring bitmaps from Blood 0.0.19, with a decoder that accepts every valid portable bitmap |
| `pkg/arrow`, `pkg/lz4` | Arrow IPC and LZ4 from Blood 0.0.19 with direct columnar batch encoding |
| `pkg/results` | Query result to Arrow record-batch conversion |
| `pkg/trace` | Spans of a statement: recorder, text and JSON profiles, W3C trace context (pure, no I/O) |
| `pkg/otlp` | OpenTelemetry settings, OTLP protobuf encoding, and the background exporter |
| `apps/notebook`, `pkg/notebook` | The notebook's window; its file format, text editing, and the messages between window and engine |
| `pkg/server` | HTTP server, worker-process pool, concurrency limits, and query cancellation |
| `pkg/client` | Parallel HTTP Arrow stream client |
| `pkg/adbc` | Native C-ABI ADBC driver shared library |
| `apps/bench`, `pkg/bench`, `pkg/lake` | Benchmark harness and synthetic Iceberg dataset generators |
| `apps/s3sim`, `pkg/s3sim` | Local simulated S3 server for repeatable benchmarking |

## Contributing and testing

Read [Writing Blood](writing-blood.md) before editing Blood code.

```sh
blood test $(ls -d pkg/*/)    # run all unit tests
blood test pkg/<name>         # run one package's tests
tests/quick.sh ./iceblood     # randomized differential tests against DuckDB
```

- Integration and differential test suites live under [tests/](../tests/README.md) (Python required). Query semantics follow DuckDB, so planner and operator changes should be validated against DuckDB.
- Before implementing an optimization or technique drawn from another engine, review [research.md](research.md) and update it in the same pull request.
- [design.md](design.md) preserves the original pre-implementation design document (the current implementation diverges in places).
