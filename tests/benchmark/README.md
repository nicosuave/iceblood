# Scripts around the benchmark

[apps/bench](../../apps/bench/README.md) runs the benchmark. These set the machine up for it and read what it prints.

| Script | What it does |
|---|---|
| `tls.py DIR` | Starts nginx in front of `s3sim`, with a throwaway certificate, so the engines read over HTTPS |
| `pin.py LAKE_DIR` | Keeps the lake's files in memory, so no engine waits for the store's disk |
| `fallback.py DIR` | Rewrites Parquet files so that dictionaries overflow. `bench make --rewriter` calls it for the `fallback` layout |
| `rank.py RESULT.md` | Ranks the queries of a `bench run` by ratio to each other engine |
| `concurrent.py ENGINE STREAMS` | Runs TPC-H in several streams at once, checks the answers and counts what was read |
| `conditions.py SUITE LAKE` | Runs iceblood and DuckDB on the Iceberg tables and on their plain Parquet files, with the tables' metadata at hand before the clock starts and without, at any network |
| `memory.py` | Shows what `iceblood serve` holds in memory after each query |

A full run at scale factor 10, on four cores with the store on the last one:

```sh
taskset -c 3 ./s3sim --port 9100 s3root &
python3 tests/benchmark/tls.py /tmp/tls
./bench make --suite tpcds --sf 10 --root s3root --extensions "$EXT" plain
python3 tests/benchmark/pin.py s3root/lake/tpcds-sf10-plain &
./bench run --suite tpcds --sf 10 --root s3root --extensions "$EXT" --tls localhost:9443 --ca /tmp/tls/ca.pem \
  --cpus 0-2 --threads 3 --other-threads 12 --total-mbps 600 --engines iceblood,duckdb,clickhouse \
  --rounds 2 --again 2 --queries all plain > tpcds.md
python3 tests/benchmark/rank.py tpcds.md
```

Unset `HTTPS_PROXY` first, or requests to the store may go to the proxy. Pass DuckDB's real program with `--duckdb`:
the `duckdb` command from PyPI is a Python wrapper, which adds its own start to every process. Don't build or
test on the machine while it measures. Where extensions.duckdb.org can't be reached, the `duckdb-core-ext-*`
packages on PyPI hold the same extensions.
