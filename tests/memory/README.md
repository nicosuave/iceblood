# Memory limit

```sh
python tests/memory/peak.py ./iceblood [--memory 700] [--slack 150] [--only 'wide join']
```

`peak.py` runs scans, aggregations, `count(DISTINCT)`, grouped `list()` and `string_agg`, a window, and joins over synthetic Parquet files served by HTTP, once without
a limit and once with `--memory`. It samples `RssAnon` from `/proc` every 2 ms and fails if the peak is over the limit plus the
slack, if the answers differ, or if a query that can't spill (one `string_agg` over 16M strings) isn't refused with an out-of-memory
error. Text functions over nearly unique strings run with 64 workers, and a chain of joined tables also has a most without a limit.
Linux only. About two minutes, and 2 GB of memory.

```sh
python tests/memory/limits.py ./iceblood results.jsonl --tpch LAKE --tpcds LAKE [--clickbench queries.sql HITS] --memory 1000 2000 [--only h1 ds23 cb33] [--report]
```

`limits.py` runs TPC-H and TPC-DS under each `--memory` in iceblood and in DuckDB with the same `memory_limit` and 4 threads, and
appends time, peak `RssAnon` and answer to a file. `--report` lists the queries where iceblood fails, differs, goes over the limit by
more than 10%, or is slower. iceblood maps local files, whose pages aren't in `RssAnon`, while DuckDB reads them into its buffers.

```sh
python tests/memory/full_machine.py ./iceblood
```

`full_machine.py` runs a join that outgrows the machine with the default `--memory`, alone and beside a process that holds a third of the
memory. It has to fail with `out of memory` before the kernel kills it. Linux only, about 15 seconds, and all but 2% of the memory.

```sh
python tests/memory/writes.py ./iceblood results.jsonl --tpch LAKE [--memory 1000 500] [--only sorted] [--timeout 900]
```

`writes.py` runs 39 statements that write (26 `COPY`, 13 `CREATE TABLE AS`, `INSERT`, `UPDATE`, `DELETE` and `MERGE`) over TPC-H under
each limit in both engines, and compares the rows they wrote by sums of hashes, and the order of files after `ORDER BY`. SF10 needs 15 GB
of free disk and several hours.

```sh
python tests/memory/order_by.py ./iceblood [SEED [ROUNDS [ROWS]]]
```

`order_by.py` sorts random rows by random keys under limits from 120 MB, with and without `LIMIT` and `OFFSET`, to CSV and through
`COPY` to Parquet, and compares the rows and their order with DuckDB. It prints how many of the queries spilled. 30 queries take 90 s.

```sh
python tests/memory/hungry.py ./iceblood [--memory 8000 1000 600 300] [--clickhouse PROGRAM] [--duckdb] [--only sort] [--folder DIR]
```

`hungry.py` times groupings by 10 million texts (counted, the first ten, by two keys, all written to Parquet), a self-join and a full sort of 10 million rows under each limit, one at a time, and prints
CPU time and peak memory beside those of ClickHouse and DuckDB. It fails if iceblood fails or an answer differs. Two minutes for iceblood alone.

```sh
sudo python tests/memory/pressure.py ./iceblood SEED SECONDS [CACHE_MB LIMIT_MB]
```

`pressure.py` runs a server in a memory cgroup, 1,500 MB by default, beside a process that keeps taking and freeing most of what is left, and
compares the answers of random queries with DuckDB's. It fails if an answer differs, or if a query fails because the system killed an engine.
