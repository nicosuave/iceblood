# Times over a store that is far away

A simulated store (30 to 40 ms a request, 90 MB/s a connection, 600 in all) with nginx in front of it for HTTPS, on core 3 of four;
queries run on cores 0 to 2. These are for looking into one query or two builds. The numbers that iceblood quotes come from `apps/bench`.
Linux, with `nginx`, `openssl`, `taskset` and `curl`.

```sh
blood build s3sim_app.main --release -o s3sim && export S3SIM=$PWD/s3sim
python lakemk.py tpch:1 wh 1000000                         # TPC-H, or a DuckDB file's tables, in the bucket wh
./up.sh                                                    # NET='latency-us=5000' for other delays; ./up.sh stop
python remote.py QUERIES wh old=./old new=./new duck=duck  # a folder of .sql files
```

- `remote.py DIR BUCKET NAME=BIN.. [duck=duck]`: cold runs of every query, in random order: time, CPU, requests, bytes. Says when two
  builds answer differently. DuckDB's time to create its views is given apart. `N` is the number of rounds, `Q=q01,q02` picks queries.
- `warm.py DIR BUCKET NAME=BIN..`: each query repeated in one process, `R` times.
- `ib.sh BIN BUCKET args`: one run.
- `to_store.py SRC DST URL`: copies a lake made with a local path into the store and rewrites the paths in its metadata. A lake linked in
  as it is reads its data files from local disk. Check `network:` in `EXPLAIN ANALYZE` before quoting a time. Needs `fastavro`.
- `many_manifests.py BUCKETS SOURCE TABLE NEW MANIFESTS FILES`: a table that lists the files of another one many times, to time planning. Needs
  `pyiceberg`. `$ICEBLOOD_TESTS/buckets h10 lineitem many 100 500` makes 50,000 files. Its counts are those of the copies.
- `many_files.py NAME=BIN..`: repeated queries of tables with 50,000 files and with 5,000 files of 100 columns, which it makes with that script.
- `large_metadata.py BUCKETS`: a table with large metadata behind a REST catalog: 10,000 files, a manifest of 8 MB beside 96 small ones, 92 delete
  manifests, 5,200 snapshots, 80 schemas. The catalog's answers are files that s3sim serves. Needs `fastavro`; takes half a minute.
- `large_metadata_time.py NAME=BIN.. [duck]`: cold queries of that table: time, CPU, requests, bytes. `HOST_PORT` names another endpoint, such as `far.py`'s.
- `far.py PORT TARGET_PORT RTT_MS`: a TCP relay that adds a round trip time and slow start, for containers whose kernel has no `netem`.
- `delete_files.py NAME=BIN..`: `DELETE` of whole files of a table that it makes before each run, with the memory that takes.
- `position_deletes.py ICEBLOOD..`: merge-on-read of position deletes (sorted, repeated, unsorted): time, peak memory, requests, answers. Needs `pyiceberg`.
- `id_lookup.py ICEBLOOD..`: one row by its id with and without Bloom filters, and DuckDB on the same tables.
- `dictionaries.py ICEBLOOD BUCKETS [SEED [N]]`: random range queries on chunks whose writer gave the dictionary up part of the way, some with footers that misstate
  which pages use it, compared with DuckDB and with `--without dictionaries`, and LIMIT over such chunks in memory. Needs a running s3sim, `pyarrow` and `duckdb`.
- `trips.py ICEBLOOD`: how often a query waits for the store before it has data, over a small store of its own. Needs `pyiceberg`; `quick.sh` runs it.
- `plain.py QUERIES BUCKETS BUCKET OUT`: the same queries over the tables' data files as plain Parquet, for `remote.py`.
- `reqlog.py BIN BUCKET FILE`: when each request goes out. Needs `strace`.
- `tl.py BIN BUCKET FILE..`: cores in use and MB/s, every 50 ms.
- `prof.sh BIN BUCKET FILE..`: `perf` over several queries. `PERF` names the program.

The test certificates are made by `up.sh` and stay in `$ICEBLOOD_TESTS/tls`, or `iceblood-tests/tls` in the temporary directory.
