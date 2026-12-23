# bench

Runs the same queries on iceblood, DuckDB and ClickHouse over the same Iceberg tables, and checks every answer.

```sh
blood build bench_app.main --release -o bench && blood build s3sim_app.main --release -o s3sim
blood build iceblood.main --release -o iceblood
./bench make --sf 1 --root s3root plain dated deletes
./s3sim s3root &
./bench run --sf 1 --queries all plain dated deletes
./bench run --sf 1 --queries all --latency-us 50000 --conn-mbps 25 --total-mbps 100 plain
```

`make` needs DuckDB 2.0 with its `iceberg`, `avro`, `httpfs` and `tpch` or `tpcds` extensions. DuckDB generates the rows and the Parquet files, and `pkg/lake` writes the Iceberg metadata over them.

## What is measured

Every engine gets the same SQL text. iceblood parses and plans it like any other query, and its time includes that.

- **Cold**: the first run of the query in a new process. The files are in the operating system's memory on the store's side. DuckDB and ClickHouse need a statement for each table first, and it already fetches the table's metadata. That time is under **Opening**, not under Cold, which favours them: iceblood fetches all metadata during the query. Written into the query, the tables would cost DuckDB about 20 ms each.
- **Warm**: the same query again in one process, after its first run.
- **Process**: a whole cold process by the harness's own clock, so with starting up, loading extensions and printing.
- **Requests and MB**: what the store counted, for each engine alike. The last command above simulates a slower link, where reading more than a query needs costs the most.
- **Exit status**: 1 when iceblood fails a query, answers it differently, or reads over 10% more than the thriftier DuckDB when cold. `--read-limit` changes the 10%.
- **Threads**: iceblood gets `--threads`, one for each core. DuckDB and ClickHouse get `--other-threads`, about four for each core, because theirs wait on reads and both are mostly faster that way.
- **Engines ending in `-nocache`** keep file metadata between runs but not file contents. Compare them with each other when warm.
- **Cache memory**: iceblood and ClickHouse each get `--cache-mb` for file contents. DuckDB can't limit its cache alone, so it keeps its default, which is more: up to 80% of the machine's memory, shared with its queries.
- ClickHouse runs without its query condition cache, which remembers which row groups a filter matched. It runs with settings that make outer joins, rollups, `UNION` and casts of NULL mean what SQL says. It refuses TPC-DS Q47, Q49, Q57, Q66 and Q75. It still differs on TPC-H Q8, where its decimal division keeps four digits. Everything else is at its default, except that `clickhouse-local` gets room for the page cache that a server has by default.
- **Reference answers** come from DuckDB's own tables, not from the Iceberg ones. Numbers may differ by rounding in the last printed digit or by one part in 10^9.

Rounds visit the engines in a new random order each time. Pin the engines with `--cpus` and run `s3sim` on another core with `taskset`, or the store takes time from the engine being measured.

## TLS

Real stores are read over TLS, and decryption is a large part of a fast scan, so publish numbers measured with it. `s3sim` speaks plain HTTP. Run a TLS server such as nginx in front of it, on the same core, with `proxy_buffering off` and TLS 1.3 with AES-128-GCM as S3 has, and pass `--tls localhost:9443 --ca ca.pem`. All three engines then check its certificate.

## What this can't show

- Opening a connection costs no round trips here. On a real network it costs two or three with TLS, which hurts the engine that opens the most.
- The simulated network is steady unless `--jitter-us` is set, and never drops a request.
- iceblood is developed against this simulator. The other engines were not tuned for it.
- iceblood refuses some queries. They are listed as failed, and a total over all queries must not leave them out silently.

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
