# How it is built

For people changing iceblood. Everything is [Blood](https://github.com/anomalyco/blood): SQL, execution, Parquet,
Iceberg, the storage clients and TLS. There is no C, C++ or Rust library underneath.

## A query, start to end

1. `pkg/sql` turns text into a syntax tree.
2. `pkg/engine` looks up the tables, each at one snapshot, in a directory or through `pkg/catalog`. It binds names,
   rewrites the plan and pushes filters into scans.
3. Planning goes on while the query runs: small and filtered inputs go first, the join order is chosen from their real
   sizes, and the keys they produce filter later scans.
4. `pkg/scan` reads manifests, then footers and page indexes, and asks `pkg/objstore` for only the byte ranges it
   needs. Each worker thread has its own non-blocking network loop. `pkg/parquet` decodes into batches of 4096 rows.
5. `pkg/exec` filters, joins, aggregates, sorts and runs windows over those batches, on disk if memory runs short.
6. The command line prints CSV. The server turns the result into Arrow with `pkg/results`.

Writes go the other way: `pkg/pqwrite` encodes files and `pkg/ledger` commits a new snapshot.

A filter is part of a scan and not a step after it, because it decides which bytes are fetched.

## Packages

| Package | What it does |
|---|---|
| `pkg/sql` | Lexer, parser and syntax tree |
| `pkg/engine` | Binder, optimizer, and the driver that plans joins as it runs them |
| `pkg/puffin` | Iceberg's container for statistics and indexes |
| `pkg/fts` | Full-text search: words and matching |
| `pkg/regex` | Regular expressions |
| `pkg/vector` | Vector search: distances, clusters, 1-bit codes, index parts. No I/O |
| `pkg/exec` | Expressions, joins, aggregation, sort, windows and set operations |
| `pkg/server` | The HTTP server: connections, queries under way, cancelling |
| `pkg/results` | A result's rows as Arrow record batches |
| `pkg/arrow`, `pkg/lz4` | Arrow and LZ4 from Blood 0.0.19, with a writer of batches straight from columns |
| `pkg/parquet` | Decodes Parquet: footers, page indexes, Bloom filters, every value encoding |
| `pkg/avro` | Takes the rows of Avro data files apart into Parquet pages in memory, which the scan then reads |
| `pkg/orc` | Lays the stripes of ORC data files out as Parquet, with their statistics, and turns the parts that a query needs into Parquet pages in memory |
| `pkg/time` | Time zone rules, from Blood's repository. ORC needs them for the zone a file was written in |
| `pkg/iceberg` | Table metadata, manifests, partition transforms, deletion vectors. No I/O |
| `pkg/pqwrite` | Encodes Parquet: levels, dictionaries, page indexes, bounds. No I/O |
| `pkg/variant` | Reads and writes variants, as Parquet and Iceberg have them. No I/O |
| `pkg/ledger` | Changes tables: new metadata, snapshots and commits, in directories and through catalogs |
| `pkg/catalog` | Iceberg REST catalogs |
| `pkg/objstore` | HTTP, S3, Google Cloud Storage and Azure: one non-blocking network loop per worker, request merging, retries, signing |
| `pkg/scan` | Plans and runs a scan: pruning, deletes, prefetching, late reads, batches of 4096 rows |
| `pkg/pages` | Parquet pages that queries read again, kept decompressed |
| `pkg/tls`, `pkg/bitmap` | TLS and Roaring bitmaps from Blood 0.0.19, with faster bulk reads and RS256 signatures in TLS |
| `pkg/client` | Client of an iceblood server: parallel result streams over HTTP |
| `pkg/adbc` | The ADBC driver, a shared library with a C interface |
| `apps/iceblood` | `iceblood`, the command line, and `iceblood serve` |
| `apps/bench`, `pkg/bench`, `pkg/lake` | Benchmarks, and the Iceberg tables they are run on |
| `apps/s3sim`, `pkg/s3sim` | The simulated S3 store |

## Working on it

Read [Writing Blood here](writing-blood.md) before changing code.

```sh
blood test pkg/<name>        # one package's tests
tests/quick.sh ./iceblood    # random queries compared with DuckDB
```

The [check scripts](../tests/README.md) need Python. Answers follow DuckDB's, so a change to the planner or to
operators is compared with it. A technique taken from another engine has a row in [research.md](research.md): read it
first, and update it in the same pull request.

[design.md](design.md) is the design as it was before any code. The code differs from it in places.
