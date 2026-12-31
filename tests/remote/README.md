# Times over a store that is far away

A simulated store (30 to 40 ms a request, 90 MB/s a connection, 600 in all) with nginx in front of it for HTTPS, on core 3 of four;
queries run on cores 0 to 2. These are for looking into one query or two builds. The numbers that iceblood quotes come from `apps/bench`.
Linux, with `nginx`, `openssl`, `taskset` and `curl`.

```sh
blood build s3sim_app.main --release -o s3sim && export S3SIM=$PWD/s3sim
python lakemk.py tpch:1 wh 1000000                         # TPC-H, or a DuckDB file's tables, in the bucket wh
./up.sh                                                    # NET='latency-us=5000' for other delays; ./up.sh stop
                                                           # NET='latency-us=40000&conn-mbps=22&total-mbps=88&crowd-conns=32': a client link that loses bandwidth over 32 connections
python remote.py QUERIES wh old=./old new=./new duck=duck  # a folder of .sql files
```

- `remote.py DIR BUCKET NAME=BIN.. [duck=duck]`: cold runs of every query, in random order: time, CPU, requests, bytes. Says when two
  builds answer differently. DuckDB's time to create its views is given apart. `N` is the number of rounds, `Q=q01,q02` picks queries.
- `warm.py DIR BUCKET NAME=BIN..`: each query repeated in one process, `R` times.
- `ib.sh BIN BUCKET args`: one run.
- `workers.py BUCKET NAME=BIN..`: one scan with 1 to 16 workers (`W`): time, CPU, context switches, requests, bytes. `N` is the number of rounds, `SQL` the statement.
  Start the store with `NET='latency-us=30000&jitter-us=0&conn-mbps=22&total-mbps=88' ./up.sh` for a scan that the link bounds.
- `to_store.py SRC DST URL`: copies a lake made with a local path into the store and rewrites the paths in its metadata. A lake linked in
  as it is reads its data files from local disk. Check `network:` in `EXPLAIN ANALYZE` before quoting a time. Needs `fastavro`.
- `many_manifests.py BUCKETS SOURCE TABLE NEW MANIFESTS FILES`: a table that lists the files of another one many times, to time planning. Needs
  `pyiceberg`. `$ICEBLOOD_TESTS/buckets h10 lineitem many 100 500` makes 50,000 files. Its counts are those of the copies.
- `many_files.py NAME=BIN..`: repeated queries of tables with 50,000 files and with 5,000 files of 100 columns, which it makes with that script.
- `wide_footers.py NAME=BIN..`: a cold scan of files whose footers are 1.1 MB long, which counts the round trips before the first data. It makes the table.
- `side_reads.py LAKE BINARY`: joins whose fact table is read ahead on the side. It fails if a run never finishes, answers differ from `--without ahead`, or at SF10 the fact table's columns don't come during the scan of an unfiltered dimension or come from days that the query rules out.
- `large_metadata.py BUCKETS [even]`: a table with large metadata behind a REST catalog: 10,000 files, a manifest of 8 MB beside 96 small ones, 92 delete
  manifests, 5,200 snapshots, 80 schemas. The catalog's answers are files that s3sim serves. Needs `fastavro`; takes half a minute.
- `large_metadata_time.py NAME=BIN.. [duck]`: cold queries of that table: time, CPU, requests, bytes. `HOST_PORT` names another endpoint, such as `far.py`'s.
- `commits_between.py ICEBLOOD..`: a repeated query of that table (`even`) with a commit of a small manifest between any two repeats: time, statistics, decoding, requests.
  It swaps the catalog's answer meanwhile, so nothing else may use the table.
- `far.py PORT TARGET_PORT RTT_MS`: a TCP relay that adds a round trip time and slow start, for containers whose kernel has no `netem`.
- `lost_syn.py NAME=BIN.. PORT FOLDER SQL`: time of a query whose first SYN to the store is dropped by a full accept queue, and how many connects were raced.
- `lost_hello.py BIN.. FOLDER SQL`: time of a query over HTTPS when the store never answers the first TLS handshake, or every third one. Needs `up.sh`.
- `bucket_names.py ICEBLOOD [OLD]`: six tables whose buckets have host names of their own, behind a DNS server that takes 20 ms: the lookups run side by side,
  each name once. Linux, needs root and pyiceberg.
- `lossy_dns.py NAME=BIN.. PORT FOLDER SQL`: DNS packets and time of a query whose store is resolved by a DNS server that drops one packet, with the
  `resolv.conf` of a Kubernetes pod. Needs root and `unshare`.
- `delete_files.py NAME=BIN..`: `DELETE` of whole files of a table that it makes before each run, with the memory that takes.
- `position_deletes.py ICEBLOOD..`: merge-on-read of position deletes (sorted, repeated, unsorted): time, peak memory, requests, answers. Needs `pyiceberg`.
- `id_lookup.py ICEBLOOD..`: one row by its id with and without Bloom filters, and DuckDB on the same tables.
- `dictionaries.py ICEBLOOD BUCKETS [SEED [N]]`: random range queries on chunks whose writer gave the dictionary up part of the way, some with footers that misstate
  which pages use it, compared with DuckDB and with `--without dictionaries`, and LIMIT over such chunks in memory. Needs a running s3sim, `pyarrow` and `duckdb`.
- `screen_bytes.py BUCKET_DIR ICEBLOOD..`: bytes and time of an aggregate over text keys cast to BIGINT, of which a join wants three, over a fast and a slow link.
- `trips.py ICEBLOOD`: how often a query waits for the store before it has data, over a small store of its own, for tables found in a folder and for those named by their metadata files. Needs `pyiceberg`; `quick.sh` runs it.
- `unasked.py ICEBLOOD S3SIM`: repeated remote queries over `s3sim` (50 ms latency) checking 0-request reuse for UUID metadata and `validate_external_file_cache = 'NO_VALIDATION'`, replacement safety, credential changes behind a SigV4 proxy, `DROP`/`CREATE OR REPLACE` invalidation, deleted data-file errors, and 8-client `iceblood serve` access enforcement.
- `tpch_files.py SF OUT`: TPC-H as plain Parquet files of 250,000 rows a row group, written by PyArrow. Needs `duckdb` and `pyarrow`.
- `slow_link.py QUERIES BUCKET NAME=BIN.. [duck]`: cold queries of such files over a home connection to a distant store (80 ms, 100 MB/s, slow start), views
  included: time, requests, bytes. `NET` sets another link.
- `rest_trips.py ICEBLOOD [OLD]`: the same through a REST catalog, for `max` and `count` over a time range of one table and of three: sequential
  round trips, bytes fetched twice, connections to the catalog. Also as S3 Tables, with the prefix that AWS documents and with another. Six tables
  with 72 manifests, and one with 110, must request all of them at once. Needs `pyiceberg`.
- `throttled.py S3SIM ROOT BUCKET QUERIES NAME=BIN..`: cold queries in a store that allows only so many reads a second, or refuses each nth with 503. Prints times, reads and refusals.
- `stalls.py S3SIM ICEBLOOD [OTHER]`: reads 400 ranges at once from a store of its own, some of whose bodies stop for 200 ms or whose first bytes come late. Prints times and hedges.
- `large_deletes.py ICEBLOOD..`: `count(*)` over 300 MB of position delete files, on a wide and on a slow link, with 4, 16 and 64 workers, from a store and a catalog of its own (`$S3SIM`).
- `S3SIM=.. merge_deletes.py ICEBLOOD..`: a sum over a table that lost 154M rows to position deletes, from a store without delays: decoding delete files and building the bitmaps. Needs `pyiceberg` and 700 MB of disk.
- `scan_tail.py S3SIM ICEBLOOD..`: uneven row groups, one more than workers, cold and warm, and a `UNION ALL` with one slow branch: percentiles of the time and idle workers. Needs `pyarrow`.
- `clustered_matches.py S3SIM ICEBLOOD [OTHER]`: filters whose matches fill whole pages or are spread over all of them, which bounds can't tell apart:
  time, bytes, and units read in one round or two. Needs `pyarrow` and 1.3 GB of disk.
- `beside_filters.py S3SIM ICEBLOOD [SEED [N]]`: random tables whose short columns are read together with the filter columns beside them, compared with DuckDB. Needs `pyarrow` and `duckdb`.
- `waiting_filters.py S3SIM ICEBLOOD [SEED [N]]`: random joins whose filters on long columns wait for those on short ones, compared with DuckDB. Prints how many units took more than one pass. Needs `pyarrow` and `duckdb`.
- `last_group.py S3SIM ICEBLOOD [OTHER]`: 208 small reads that all belong to one row group, with many and with few connections per worker. Needs `pyarrow`.
- `nothing_kept.py S3SIM ICEBLOOD [OTHER]`: a star join run again with the data cache off, which reads ahead and downloads everything again. Needs `pyarrow`.
- `union_builds.py S3SIM ICEBLOOD [OTHER]`: a table `UNION ALL` its returns, which look up their sale first: the first branch is fetched while the second builds its join table. Needs `pyarrow` and `fastavro`.
- `S3SIM=.. skipped_pages.py ICEBLOOD..`: a join in a `UNION ALL` that reads part of every row group of a table with position deletes, which the scan before it began to read ahead.
  `--share` sets how much, `--scattered` makes it many small reads. Needs `pyiceberg` and `pyarrow`.
- `opened.py LAKE_DIR LAKE_URL SQL_DIR ICEBLOOD OTHER`: cold queries over tables that views have opened, the query alone, for builds side by side.
- `open_files.py ICEBLOOD`: a query with hard limits of 4096 to 64 open files and several numbers of workers, all of which must answer. Needs the table of `large_metadata.py`.
- `stalls.py S3SIM ICEBLOOD [OTHER]`: reads 400 ranges at once from a store of its own, some of whose bodies stop for 200 ms or whose first bytes come late. Prints times and hedges.
- `receive_buffers.py ICEBLOOD FOLDER [SIM]`: whether sockets left alone during decoding cost time, by the size of TCP receive buffers. Needs root.
- `connections.py ICEBLOOD [RTT_MS [WORKERS..]]`: connections and handshake waves of cold queries over a TLS store that limits connections as S3 does,
  and the same queries with free handshakes. Needs `pyiceberg` and `openssl`.
- `trust.py S3SIM ICEBLOOD ..`: which servers are trusted by 21 bundles of right, expired and forged certificates, over real TLS. Needs `cryptography` and `pyarrow`.
- `s3_probe.py [REGION BUCKET KEY OTHER_BUCKET]`: how real S3 treats connections: tickets, idle timeouts, requests a connection, pipelining,
  other buckets on one connection, times by range size. Reads a public bucket without credentials.
- `plain.py QUERIES BUCKETS BUCKET OUT`: the same queries over the tables' data files as plain Parquet, for `remote.py`.
- `columns.py ICEBLOOD|duckdb BUCKET QUERY.sql`: bytes requested by table and column, for iceblood or DuckDB on the same Iceberg tables. Needs `nginx`, `pyarrow`
  and DuckDB's extensions.
- `reqlog.py BIN BUCKET FILE`: when each request goes out. Needs `strace`.
- `tl.py BIN BUCKET FILE..`: cores in use and MB/s, every 50 ms.
- `prof.sh BIN BUCKET FILE..`: `perf` over several queries. `PERF` names the program.

The test certificates are made by `up.sh` and stay in `$ICEBLOOD_TESTS/tls`, or `iceblood-tests/tls` in the temporary directory.
