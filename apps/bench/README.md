# bench

Runs TPC-H and TPC-DS on iceblood, DuckDB and ClickHouse over the same Iceberg tables and verifies every result set.

```sh
blood build bench_app.main --release -o bench && blood build s3sim_app.main --release -o s3sim
blood build iceblood.main --release -o iceblood
./bench make --sf 1 --root s3root plain dated deletes
./s3sim s3root &
./bench run --sf 1 --queries all plain dated deletes
./bench run --sf 1 --queries all --latency-us 50000 --conn-mbps 25 --total-mbps 100 plain
```

`make` requires DuckDB 2.0 with the `iceberg`, `avro`, `httpfs` and `tpch` or `tpcds` extensions. DuckDB generates the Parquet data files; `pkg/lake` writes the Iceberg metadata.

## Metrics

All engines execute identical SQL text. iceblood's latency includes parsing and planning.

| Metric | Definition |
|---|---|
| **Cold** | First execution in a new process, with data files in the store's OS page cache. Excludes **Opening** |
| **Opening** | `CREATE VIEW`/`CREATE TABLE` per table in DuckDB and ClickHouse, which already fetches table metadata. Excluding it favors both; iceblood resolves all metadata during the query. Inlining the scans would cost DuckDB about 20 ms per table |
| **Warm** | Re-execution in the same process |
| **Process** | Wall time of a cold process, including startup, extension loading and output |
| **Requests, MB** | Counted by the store, identically for each engine |

- **Versions**: printed above each table and written to `--out` as rows of the kind `version`. Published results keep that line and link to the [methodology](../../docs/benchmarks/methodology.md).
- **Exit status**: 1 if iceblood fails a query, returns an incorrect result, or reads over 10% more bytes cold than DuckDB (`--read-limit`).
- **Store bypass**: the run aborts if a lake's Iceberg metadata has manifest or data file paths outside `s3://`, which engines would read from local disk. A query also fails if iceblood reads less than a third of DuckDB's bytes from the store.
- **Reference results** come from DuckDB native tables. Comparison tolerates rounding in the last printed digit and a relative error of 10^-9.
- Engine order is randomized per round.

## Engine configuration

- **Threads**: `--threads` for iceblood (one per core) and `--other-threads` for DuckDB and ClickHouse (about four per core). Their threads block on I/O, and both are mostly faster oversubscribed.
- **Data cache**: `--cache-mb` for iceblood and ClickHouse. DuckDB has no separate limit and keeps its default `memory_limit` (80% of RAM), shared with query execution.
- **Memory**: `--memory-mb` gives each engine the same limit, cache included: iceblood's `--memory`, DuckDB's `memory_limit`, ClickHouse's `max_server_memory_usage`. By default each keeps its own.
- **`-nocache` variants** cache file metadata between runs but not data. Compare them with each other when warm.
- **ClickHouse** runs without the query condition cache and with settings for standard outer join, rollup, `UNION` and NULL cast semantics. `clickhouse-local` gets the server's default page cache size. All else is default. It rejects TPC-DS Q36, Q47, Q49, Q57, Q66 and Q75, and differs on TPC-H Q8, where decimal division is limited to scale 4.
- **CPU isolation**: pin engines with `--cpus` and run `s3sim` on a separate core with `taskset`; otherwise the store competes with the engine for CPU.

## TLS

Publish numbers measured over TLS: object stores require it, and decryption is a significant share of scan CPU. `s3sim` serves plain HTTP, so terminate TLS in nginx on the store's core, with `proxy_buffering off` and TLS 1.3 with AES-128-GCM (as S3 negotiates), and pass `--tls localhost:9443 --ca ca.pem`. All three engines verify the certificate.

## Limitations

- Connection setup has no simulated latency. Over a real network it costs two to three round trips with TLS, which penalizes engines that open more connections.
- TTFB is constant unless `--jitter-us` is set, and requests never fail.
- iceblood is developed against this simulator; the other engines were not tuned for it.
- Queries that iceblood rejects are reported as failures and must not be silently dropped from totals.

## Layouts

| Name | Layout |
|---|---|
| `plain` | Generator's order, files of about 128 MB, row groups of a million rows, page indexes |
| `weak` | `plain` without page indexes or column bounds in the manifests |
| `dated` | Lineitem and orders partitioned by month and sorted by date |
| `deletes` | `dated` with position deletes for 1% of lineitem and equality deletes for a few orders |
| `small` | One row group of 60,000 rows in each file |
| `snappy` | `plain` compressed with Snappy |
| `fallback` | `plain` rewritten by [fallback.py](../../tests/benchmark/fallback.py): columns start with dictionary codes and go on with plain values once the dictionary is full |
| `skewed` | `plain` with 4 in 10 orders from ten customers and 4 in 10 lineitems of ten parts (TPC-H only) |
