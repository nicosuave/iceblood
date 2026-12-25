# Event query shapes

A standing benchmark of query shapes from product analytics that TPC-H and TPC-DS lack, against DuckDB on the same Iceberg tables and REST
catalog. The tables are synthetic. Results: [docs/benchmarks/events.md](../../docs/benchmarks/events.md).

- `make.py BUCKETS [SCALE]`: writes the tables. Requires 5 GB of disk and about 5 minutes.
- `run.py NAME=ICEBLOOD..`: runs `queries/*.sql` cold, checks that results match, and reports latency, CPU time, peak RSS, requests and bytes.
  With two or more builds, exits with 1 if the last exceeds the first by more than 15% (`--limit`) in latency, CPU time or RSS.
- `repeats.py ICEBLOOD [REPEATS]`: repeats each query in one session and reports the first run, later ones, and how long scans and groupings ran in
  those. `STORE` is the address of `s3sim`, without TLS.

```sh
python3 make.py s3root
taskset -c 3 ./s3sim --port 9100 s3root &
python3 ../benchmark/tls.py /tmp/tls
python3 run.py old=./iceblood-main new=./iceblood --ca /tmp/tls/ca.pem --duckdb "$DUCKDB" --extensions "$EXT"
```

| Table | Partitions | Layout |
|---|---|---|
| `events` | `day(ts)`, 365 | 8 files of 485 MB, sorted by event with unordered timestamps; 10,000 small files; 100 columns; one manifest of 12 MB |
| `payments` | `day(created_at)`, 120 | One file of 150,000 rows a day |
| `users` | `month(created_at)`, 24 | One file of 100,000 rows a month, with a wide JSON column |
| `visits` | None | 100M rows, 50M position deletes |
| `settings` | None | 1,000 rows |

Each table has 5,000 snapshots, a metadata file of 4 MB.

| Query | Shape |
|---|---|
| `constants_cte` | Bounds computed from a one-row CTE of constants, read by two scans |
| `nine_ranges` | Four independent aggregates over nine seven-day ranges, joined at the end |
| `correlated_few`, `correlated_empty` | Correlated `count` and `max` over an outer side of three rows, or none, with casts on both sides of the key |
| `count_deletes` | `count(*)` over a table with 50M position deletes |
| `distinct_wide` | Ungrouped `count(DISTINCT)` on a nearly unique 48-byte string; also with 64 threads |
| `distinct_union` | Three regex-filtered scans under `UNION ALL` into one `count(DISTINCT)` |
| `json_carried` | A wide JSON column carried through a CTE, `UNION` and `LEFT JOIN` |
| `text_functions` | Regular expressions over `lower(coalesce(..))`, JSON extraction, a filter with `AT TIME ZONE` |
| `one_hour` | One hour of one event, on files that aren't ordered by time |
| `small_table` | A lookup in a table of one small file |

- **near** is 1-2 ms TTFB and 1,250 MB/s, **far** is 40 ms TTFB and 88 MB/s. `near` is bounded by TLS termination on the store's core, about 750 MB/s.
- `s3sim` delays responses but not TCP and TLS handshakes, which favors the engine that opens more connections.
- Don't compile or run tests on the host during a measurement.
