# Performance and tuning

Analytical queries over object storage are typically I/O-bound, so iceblood focuses on minimizing bytes fetched and request count before decoding or computing.

## Scan pruning pipeline

Before fetching data pages, each scan eliminates work in stages:

1. **Manifest & file pruning**: Drops manifests and data files using Iceberg partition values and column min/max bounds.
2. **Row-group & page skipping**: Skips Parquet row groups and pages using row-group statistics, Parquet page indexes, dictionary pages, and Bloom filters. Filters on functions of a column become ranges of the column: `date_trunc`, `time_bucket`, `epoch_ms`, date casts and arithmetic, all of these on `ts AT TIME ZONE 'America/New_York'`, and `lower(s) = 'x'`, `ILIKE 'x%'` and `LIKE 'x_y%'`.
3. **Column projection & late materialization**: Reads only referenced columns; unfiltered payload columns can be fetched only for rows that pass predicates, including predicates on `EXISTS` and `IN` subqueries combined with `OR`.
4. **Metadata-only execution**: Satisfies `count(*)` and eligible aggregates directly from Iceberg/Parquet metadata without scanning row data.
5. **Runtime join filter pushdown**: Adaptive execution runs smaller/selective inputs first and pushes discovered join keys into downstream scans. Inequality joins push the range of the build side's bounds, so `s.day >= t.today - 16` prunes files, row groups and pages like a literal. Computed keys (`b.name = a.id::varchar`) are evaluated on the finished side first. When the scan's side is computed too (`b.text::bigint = a.id`) and grouped, up to 1,024 keys filter the rows below the grouping, and the scan reads its other columns only for pages with matches. If a finished input has no rows, the remaining scans of the join are skipped.

**Best practices**: Filter on partition columns when possible, sort data by common filter columns on `INSERT` or via `rewrite_data_files`, and compact small files so scans do not pay per-file request overhead.

## Profiling with `EXPLAIN` and `EXPLAIN ANALYZE`

`EXPLAIN <query>` prints the logical/physical plan without running it. `EXPLAIN ANALYZE <query>` executes the query and reports actual row counts, I/O volume, and operator timings:

```text
7 rows in 91.73 ms, of which planning 32.58 ms, 1.39 MB in 17 requests
before the first step: open tables 32.23 ms, bind 0.22 ms, optimize 0.09 ms, read statistics 0.62 ms
network: 27 requests, 1.41 MB, first byte 15.33 ms median, 15.49 ms slowest

2. scan lineitem: 76,742 rows in 35.28 ms, 820,825 bytes in 5 requests
   read 98,304 rows of 1 of 1 files, 1 of 23 row groups, 33 pages with 264,999 bytes; skipped 25 pages
   workers decoded for 3.27 ms, waited for the network for 45.95 ms and took in what came for 1.03 ms
   step                                                        expected            rows   all workers       elapsed
   scan lineitem                                                 73,649          76,742      33.27 ms
   into a table                                                                  76,742       1.67 ms
   merge                                                                                                    0.01 ms
```

Reading the output:
- **Execution order**: Stages are printed in the order they executed; adaptive planning uses observed sizes of earlier stages to order subsequent joins.
- **`expected` vs. `rows`**: Estimated vs. actual output rows per operator. For scans, `expected` reflects static scan predicates only (not runtime join keys pushed down from earlier stages). Blank estimates indicate unestimated operators.
- **`all workers` vs. `elapsed`**: `all workers` sums CPU + network-wait time across worker threads (and may exceed wall-clock stage time). `elapsed` measures single-threaded pre-/post-worker work.
- **`memory`**: Peak private memory of the process (RSS without mapped files; footprint on macOS), sampled every 10 ms, and the part of it that was cache. Then the peak of what is counted: tables and hash tables, bytes fetched but not decoded, and delete bitmaps. The peaks need not coincide.
- **`network`**: All requests of the query, metadata included. The first line counts those of the stages only. High time to first byte indicates store latency; long receive time indicates a bandwidth bound.
- **`workers decoded ... waited`**: Wall time summed over worker threads. `decoded` covers the scan's jobs without the pipeline steps after it, so it includes time without a core when there are more threads than cores. Workers have nothing to do when they decode faster than data arrives, or when what is left can't be split further. On Linux the line also gives the CPU time of the scan's workers, network code and later steps included, and how long they were runnable without a core.
- **Spilling**: Stages that spill show the bytes written to and read from `--temp`.
- **Bytes**: Stage headers show bytes transferred over the network; page byte counts reflect compressed page sizes (which may be served from cache).

Pass `EXPLAIN (ANALYZE, FORMAT JSON) <query>` for machine-readable JSON output. Over the HTTP server and ADBC, `EXPLAIN` returns DuckDB's `(explain_key, explain_value)` schema. Only `SELECT` queries are currently supported by `EXPLAIN`.

### Statement profiles (`--profile` and `--profile-output`)

`--profile` runs any statement, writes included, and prints its phases, stages, and operators with their times to `stderr`. The result still goes to `stdout`:

```text
SELECT                      8.45 ms
  parse                     0.07 ms
  open tables               0.15 ms
  bind                      0.13 ms
  optimize                  0.07 ms
  run                       7.98 ms  peak 2,552 bytes
    scan u                  1.19 ms  10 rows; decode 1.52 ms; held 824 bytes; 1 files; 1 row groups; 2 pages
    ...
```

`--profile-output PATH` writes the same as JSON, one line per statement, with every storage request and with literals removed from the SQL. The server returns this [over HTTP](server.md#profiling-and-tracing), and [Tracing](tracing.md) exports it to OpenTelemetry.

## CLI diagnostics (`--explain` and `--stats`)

- `--explain` prints the query plan without executing it:

```text
sort 1 keys
  project #6 = #5, #7 = #4
    aggregate #5 = #2, #4 = sum(#3)
      scan 0 [#2 #3] Op.LessEq(2026-02-01 00:00:00, #1)
```

- `--stats` executes the query and prints operator row counts plus scan and object-store counters to `stderr`:

| Counter | Description |
|---|---|
| `files`, `files_pruned` | Data files considered vs. skipped (also `manifests_pruned`, `groups_pruned`, `pages_pruned`, `bloom_pruned`, `dict_pruned`) |
| `early`, `late` | Payload columns read eagerly alongside filter columns vs. lazily after filtering |
| `counted`, `answered` | Rows satisfied from metadata or search indexes without reading data pages |
| `requests`, `bytes` | Object-store requests issued and bytes transferred |
| `max_inflight`, `bulk_limit` | Peak requests in flight, summed over workers, and the current limit on concurrent bulk requests, in connections |
| `retries`, `throttles`, `timeouts`, `hedges`, `hedge_wins` | Transient storage errors, speculative hedged requests issued for slow responses, and how many of those finished first |
| `races`, `race_wins` | Second connections dialed beside one that was not answered, and how often another connection was ready first |
| `lookups`, `lookup_ns` | DNS lookups, and the duration of the longest |
| `send_wait_ns`, `limit_wait_ns`, `away_ns` | Longest time a request waited before it left, the longest wait for the limit on bulk requests within that, and longest time a worker stayed away from connections in use |

## Request concurrency

The number of concurrent bulk reads adapts to the link, between 8 and 256 connections per process:

- **Bandwidth-bound**: The limit starts at 32 connections (two per worker on larger machines) and rises only while delivered bandwidth rises with it. If a higher limit lowers bandwidth, as on many client links, it is reduced. Once found, the limit is probed upwards and downwards in turn, 3 to 60 s apart.
- **Latency-bound**: The limit doubles within a round trip while requests spend most of their time waiting for the first byte.
- **Small requests**: Reads up to 64 KiB, `HEAD` requests, and catalog calls are exempt, so footers and page indexes never queue behind column data. Reads under 1 MiB count for part of a connection.
- **Sharing**: Connections are divided evenly among the workers that issue requests. A worker with more reads queued than its share, as for the last row group of a scan, also uses connections that the others leave idle.

## CLI tuning flags

| Flag | Default | Description |
|---|---|---|
| `--workers N` | available cores | Worker threads for decoding and execution. The default respects CPU affinity and Linux cgroup v1/v2 CPU quotas, and is capped at one worker per GB of `--memory` (but at least 4). During a scan, 4 workers issue object-store requests, up to 16 when the network never makes them wait; the others decode and block while there is no backlog |
| `--cache-memory MB` | `25% RAM` | Maximum in-memory cache of fetched blocks and decompressed pages, within `--memory` |
| `--disk-cache DIR` | off | Enable persistent cross-process local disk cache in `DIR` |
| `--disk-cache-size MB` | `10000` | Maximum size of the disk cache |
| `--memory MB` | `80% RAM` | Memory limit of the process, cache included |
| `--temp DIR` | system temp dir | Directory for spilled temporary files |
| `--fetch-memory N` | auto | Per-scan prefetch buffer size in bytes |
| `--payload MODE` | `auto` | Materialization mode for unfiltered columns: `auto` (chooses based on store throughput: measured, or 80 MB/s per connection until a 512 KiB body was timed), `early`, or `late` |
| `--no-page-index` | off | Disable Parquet page index pruning |
| `--repeat N`, `--cold` | `1`, warm | Run the query `N` times for benchmarking; `--cold` drops connections and in-memory caches between runs |
| `--without NAMES` | none | Comma-separated list of optimizations to disable for differential testing (`skip`, `counts`, `ahead`, `keys`, `bar`, `winners`, `joined-winners`, `early-groups`, `pairs-first`, `fuse`, `semi`, `share`, `plainly`, `ranks`, `text-index`, `screen`, `whole-windows`, `parts`, `leaps`, `gather`, `together`, `window-limit`, `dictionaries`, `range-joins`, `kept-sides`, `either`, `empty`, `extracts`, `key-runs`, `pivot`, `picks`, `some-groups`, `turned`) |

## Caching

### In-memory cache

Fetched data-file byte ranges stay in memory up to `--cache-memory` (default: 25% of system RAM), accelerating `--repeat` runs and subsequent queries on `iceblood serve`. Remaining budget within the same pool caches decompressed Parquet pages for frequently re-read columns. Use `--cold` in CLI benchmarks to clear caches and connections between runs.

Decoded footers of local Parquet files are kept as well, up to about 128 MB, so later queries neither read nor parse them again. This is separate from the data cache and also on with `--cache-memory 0`. An entry holds for one version of a file, told by size, modification and change time, device and inode.

### Local disk cache (`--disk-cache`)

`--disk-cache DIR` persists fetched table blocks, manifests, and Parquet footers to local disk, shared across processes and restarts on the same machine up to `--disk-cache-size` (default: 10,000 MB).

- **Eviction & integrity**: Evicts single-use and oldest entries first. Every read is checksum-verified; queries fall back cleanly to object storage if the disk is full or corrupted.
- **When to enable**: Disabled by default because high-concurrency object storage often outpaces shared/network disks, and every miss incurs a write. Enable it on fast local NVMe/SSD when repeated cold processes read overlapping data or when request/egress costs matter.
- **Automatic slow-disk bypass**: iceblood continuously measures disk vs. store throughput and bypasses the disk cache when the store is faster, re-probing periodically. On a disk throttled to 125 MB/s, five TPC-H queries ran in 5.3s (vs. 5.1s uncached and 11.2s without the throughput guard).
- **Security & immutability**: Cache files are owner-readable only (`0600`) but unencrypted—anyone who can read the directory bypasses object-store credentials. Iceberg data files are assumed immutable; clear the cache directory if you ever overwrite files in place.

## Memory

`--memory MB` (default: 80% of system RAM) limits the private memory of the process, the block cache included. Every 10 ms iceblood compares what the operating system reports with the limit. Near it, memory is reclaimed in this order:

1. The block and page cache shrinks to what the query leaves of 90% of the limit, down to nothing.
2. The allocator returns free memory to the system (glibc's `malloc_trim`).
3. Workers spill aggregations, join inputs, and sort runs to `--temp` at a quarter of their usual share.

Independently of this, operators spill once what they count exceeds their budget: the limit less `--cache-memory`, and at least nine tenths of the limit, as the cache shrinks to make room for them. Bytes fetched ahead by a scan are limited to an eighth of that budget, at least 64 MB where the limit allows. Row groups whose filters are done wait before they fetch their remaining columns once the scan holds a quarter of the budget. Spilled rows are encoded, and stay in memory in that form while they and the tables take less than half of the limit, so a stage may split its input without writing to `--temp`.

- **Out of memory**: A query fails with `out of memory` once it holds 125% of the limit plus 512 MB beside the cache. If it goes on growing, in a merge that can't be interrupted, the process removes its temporary files and exits.
- **Overshoot**: Each worker holds at least one decompressed page and the row group it reads. With pages of 100 MB, plan for about 500 MB per worker.
- **Results**: The CLI and `COPY` read results larger than memory from `--temp` in pieces, and sort each piece of an `ORDER BY` as they get to it. `iceblood serve` holds complete results in memory.
- **In-memory exceptions**: Non-equi joins (joins without an equality predicate), window functions without `PARTITION BY`, and `list()` without `GROUP BY` currently have to fit in memory.
- **Freed memory (Linux)**: with `--memory` below 1000, once a statement holds three quarters of the limit beside the cache, glibc's `mmap_threshold` is set to 768 KB, and to 512 KB below 400. Larger buffers then go back to the system as soon as they are freed, where glibc would keep 100 to 170 MB of them. The process keeps this setting.
- **Large pages (Linux)**: when THP is in `madvise` mode (the common default), iceblood restarts itself once with `GLIBC_TUNABLES` that enable 2 MB transparent huge pages. `glibc.malloc.hugetlb=1` covers the main heap and large blocks. Commands and the shell also set `top_pad` to 64 MB and `mmap_threshold` to 32 MB, which map the heaps of worker threads whole instead of growing them by a few 4 KB pages: large aggregations and joins take fewer page faults, and the process exits faster. Peak memory grows by up to 2 MB for each worker and heap. `iceblood serve` doesn't, as `malloc_trim` can't give such heaps back, nor does a command with `--memory` below 2000. Set `GLIBC_TUNABLES=glibc.malloc.hugetlb=0` to turn it off.

## Benchmarks

See [TPC-H SF10](benchmarks/tpch-sf10.md), [TPC-DS SF10](benchmarks/tpcds-sf10.md), [DuckDB scan configurations](benchmarks/conditions.md), [event query shapes](benchmarks/events.md), [DuckDB 2.1 alpha](benchmarks/duckdb-2.1.md), [Quixote on local Parquet](benchmarks/quixote.md), [harder file layouts](benchmarks/tpch-sf10-layouts.md), and [concurrent streams](benchmarks/tpch-sf10-streams.md) for comparisons against DuckDB, ClickHouse and Quixote, and the [benchmark harness](../apps/bench/README.md) for methodology and reproduction instructions.
