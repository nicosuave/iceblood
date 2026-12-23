# bench

Runs the same queries on iceblood, DuckDB and ClickHouse over the same Iceberg tables, and checks every answer.

```sh
blood build bench_app.main -o bench && blood build s3sim_app.main -o s3sim
./bench make --sf 1 --root s3root plain dated deletes
./s3sim s3root &
./bench run --sf 1 plain dated deletes
```

`make` needs DuckDB 2.0 with its `iceberg`, `avro`, `httpfs` and `tpch` extensions. DuckDB generates the rows and the Parquet files, and `pkg/lake` writes the Iceberg metadata over them.

## What is measured

- **Cold**: a new process opens the tables and runs the query once. The time covers both, but not starting the process or loading extensions. The files are in the operating system's memory on the store's side.
- **Warm**: the same query again in one process, after its first run.
- **Engines ending in `-nocache`** keep file metadata between runs but not file contents. iceblood has no cache of file contents, so compare it with these when warm.
- ClickHouse runs without its query condition cache, which remembers which row groups a filter matched. Everything else is at its default, except that `clickhouse-local` gets room for the page cache that a server has by default.
- **Reference answers** come from DuckDB's own tables, not from the Iceberg ones. Numbers may differ by rounding in the last printed digit or by one part in 10^9.

Rounds visit the engines in a new random order each time. Pin the engines with `--cpus` and run `s3sim` on another core with `taskset`, or the store takes time from the engine being measured.

## Layouts

| Name | Layout |
|---|---|
| `plain` | Generator's order, files of about 128 MB, row groups of a million rows, page indexes |
| `weak` | `plain` without page indexes or column bounds in the manifests |
| `dated` | Lineitem and orders partitioned by month and sorted by date |
| `deletes` | `dated` with position deletes for 1% of lineitem and equality deletes for a few orders |
| `small` | One row group of 60,000 rows in each file |
