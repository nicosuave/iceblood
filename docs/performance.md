# Performance and tuning

Analytical queries over object storage are typically I/O-bound, so iceblood focuses on minimizing bytes fetched and request count before decoding or computing. Two things decide most of a query's time: how the table is laid out, and whether the query's predicates can use that layout. This page covers both, then how to read a profile, and finally the caches, memory limit, and flags.

## Diagnosing a slow query

Run the query with [`EXPLAIN ANALYZE`](#reading-explain-analyze) and find the stage with the longest time. Its `read ... of ... files` line and the `network` line usually name the cause:

| Symptom | Cause | Fix |
|---|---|---|
| `read 6 of 6 files` although the query filters | The predicate matches no partition field or sort order, or [can't be used for pruning](#predicates-that-prune) | Rewrite the predicate, or [partition](#partitioning) or [sort](#sorting) by the column |
| Few files, but all row groups and pages of them | Matching rows are scattered within each file | [Sort](#sorting) by the filter column. For unique ids, add a [Bloom filter](#bloom-filters) |
| Hundreds of requests for a few MB | Small files | [Compact](#file-size) the table |
| `planning` is a large share of the total | Many small manifests, or a slow catalog | `CALL system.rewrite_manifests(...)`, `expire_snapshots`. On `iceblood serve` and in the shell, metadata stays cached between queries |
| Many MB in few requests, workers `waited for the network` | Bandwidth-bound scan | Select fewer columns, run closer to the bucket, or keep the process running to use the [cache](#caching) |
| `decoded` and later steps dominate, little waiting | CPU-bound | More cores (`--workers`), or fewer rows from the scan |
| `expected` and `rows` differ by orders of magnitude at a join | Missing distinct counts | [`compute_table_stats`](maintenance.md#statistics) after the last write |
| `written to temporary files` | Operator state exceeds the memory limit | Raise [`--memory`](#memory), or point `--temp` at a fast disk |

`CALL system.maintenance_report('sales.orders')` checks a table for small files, delete files, fragmented manifests, and missing statistics, and returns the `CALL` statement for each problem, most urgent first.

## Table layout

The layout sets the lower bound on what a scan has to read. The following measurements use 8 million events (six months, 200,000 users, about 190 MB) partitioned by `month(ts)`, read by a new process with nothing cached:

| Query | Layout | Files | Row groups | Requests | Data read |
|---|---|---:|---:|---:|---:|
| One user: `WHERE user_id = 4242` | 600 small files | 600 | 600 | 1,300 | 57.1 MB |
| | Compacted, unsorted | 6 | 34 | 64 | 21.4 MB |
| | Compacted, sorted by `user_id` | 6 | 6 of 34 | 12 | 0.2 MB |
| One day: `WHERE ts >= ... AND ts < ...` | 600 small files | 100 of 600 | 100 | 300 | 10.4 MB |
| | Compacted, unsorted | 1 of 6 | 6 | 12 | 3.7 MB |
| | Compacted, sorted by `user_id` | 1 of 6 | 6 | 14 | 11.2 MB |
| Full scan: `GROUP BY country` | 600 small files | 600 | 600 | 1,300 | 35.6 MB |
| | Compacted, unsorted | 6 | 34 | 34 | 21.5 MB |

Reproduce them with [`tests/docs/layouts.py`](../tests/docs/layouts.py).

### Partitioning

Partition by the column that most queries filter on, usually time, with a transform coarse enough to give files of 100 MB or more:

```sql
CREATE TABLE demo.events (
    ts TIMESTAMP, user_id BIGINT, kind VARCHAR, country VARCHAR, amount DECIMAL(9, 2)
) PARTITIONED BY (month(ts));
```

- Queries filter on `ts` itself. Iceberg derives the partition from the predicate, so no separate `month` column is needed.
- Every partition gets at least one file per `INSERT`. Partitioning by `hour` or by a high-cardinality column multiplies the number of files, and with it the requests of every query that reads more than one partition.
- Use `bucket(n, id)` only if most queries look up single ids and the table is too large for sorting to be enough.
- `ALTER TABLE ... SET PARTITIONED BY` is a metadata change. `rewrite_data_files` then moves existing files to the new spec.

### Sorting

Within a partition, files, row groups, and pages are pruned by the minimum and maximum of each column. This works only if rows with similar values are stored together. Sort by the most selective column that queries filter on after the partition column:

```sql
INSERT INTO demo.events SELECT * FROM staging ORDER BY user_id;              -- at write time

ALTER TABLE demo.events WRITE ORDERED BY user_id;                            -- order for later compactions
CALL system.rewrite_data_files(table => 'demo.events', strategy => 'sort',   -- re-sort existing files
    options => map('rewrite-all', 'true'));
```

- A sort order `a, b` helps filters on `a`, and filters on `b` only where `a` has few distinct values. For independent filters on several columns, use `sort_order => 'hilbert(a, b)'`.
- Data that arrives in time order is already sorted by time. Sorting it by another column gives up page pruning on time within a partition, and the timestamps compress worse: above, the one-day query reads 11.2 MB instead of 3.7 MB, and the table grows from 189 to 213 MB.

### File size

Each file costs at least one request for its footer and one for its data, regardless of its size. Frequent small `INSERT`s are the usual cause of small files. `rewrite_data_files` packs them into files of `write.target-file-size-bytes` (default: 512 MB):

```sql
CALL system.rewrite_data_files('demo.events');
```

It took 4.9 s to compact and sort the 600 files above. See [Compaction](maintenance.md#compaction) for options and a [maintenance schedule](maintenance.md#maintenance-schedule).

### Bloom filters

A Bloom filter tells whether a row group may contain a value, without any order in the data. Use one for equality filters on ids that are in few row groups and can't be the sort column:

```sql
ALTER TABLE demo.events ADD COLUMN request_id UUID;
CREATE INDEX by_request ON demo.events (request_id);
```

iceblood has no B-tree. `CREATE INDEX [CONCURRENTLY] [IF NOT EXISTS] [name] ON t (a, b)`, also with `USING art` or `btree`, makes iceblood write a filter for each of the columns. Expressions such as `(lower(name))` are accepted and listed, but get no filter, so they make no lookup faster. `DROP INDEX name` ends that, `duckdb_indexes()` and `SHOW INDEXES FROM t` list the indexes, and `COPY FROM DATABASE` and `EXPORT DATABASE` keep them. A column with an index can't be dropped or rewritten to another type. For other engines to write the filters too, set Iceberg's own property, which wins over an index where both are there:

```sql
ALTER TABLE demo.events SET ('write.parquet.bloom-filter-enabled.column.request_id' = 'true');
```

Both apply to files written afterwards; `CALL system.rewrite_data_files('demo.events', options => map('rewrite-all', 'true'))` rewrites those that are there. In a table of 3 million rows with random 64-bit ids, a lookup of one id reads 1 of 12 row groups, 2 MB instead of 24. A filter on a value that is in most row groups saves nothing: with 40 events per user spread over 34 row groups, one for `user_id` ruled out only 6 to 12 of them, and the query took as long as without.

## Predicates that prune

iceblood inverts many functions into a range of the underlying column, so these need no rewriting:

| Predicate | Prunes by |
|---|---|
| `ts >= '2026-05-10' AND ts < '2026-05-11'`, `ts::DATE = '2026-05-10'`, `date_trunc('month', ts) = '2026-05-01'` | Range of `ts` |
| `year(ts) = 2026 AND month(ts) = 5` | Range of `ts` |
| `ts > now() - INTERVAL 7 DAY`, `epoch_ms(ts) < 1769904000000` | Range of `ts` |
| `ts AT TIME ZONE 'America/New_York' >= ...`, `time_bucket(...)` | Range of `ts` |
| `DATE '1970-01-01' + day::INTEGER = '2026-05-10'`, `epoch_ms(second * 1000) >= '2026-05-10'` | Value or range of `day` and `second`. Where file bounds or the type rule out an overflow, the comparison is replaced by one of the stored integer |
| `user_id + 1 = 4243`, `user_id::VARCHAR = '4242'`, `coalesce(user_id, 0) = 4242` | Value of `user_id` |
| `user_id IN (1, 7, 9)`, `user_id = 1 OR user_id = 9` | Each value |
| `name LIKE 'abc%'`, `name ILIKE 'abc%'`, `lower(name) = 'abc'` | Prefix or value of `name` |
| `ts >= '2026-05-10' AND day BETWEEN ts::DATE - 1 AND ts::DATE + 1`, `a < 20 AND a + b > 35` | Ranges of `day` and `b` that follow from those of `ts` and `a` |
| `shipped > received + 30` | Files in which no two values are that far apart |
| `ts >= (SELECT max(day) FROM loads)`, `JOIN` keys | Values found at run time |

These read every file:

| Predicate | Alternative |
|---|---|
| `month(ts) = 5` without a year | Add `ts >= ... AND ts < ...`. A month of any year isn't a range |
| `strftime(ts, '%Y-%m') = '2026-05'`, `ts::VARCHAR LIKE '2026-05%'` | `date_trunc('month', ts) = '2026-05-01'` |
| `user_id % 1000 = 42` | A column with the computed value, sorted by |
| `user_id = 1 OR kind = 'x'`, unless both sides prune | `UNION ALL` of two queries, the second excluding the rows of the first |
| `user_id <> 1`, `name LIKE '%abc%'` | For text, a [search index](search.md#substring-and-pattern-filters) |

### Other query patterns

- **Name the columns**: `SELECT *` for one user reads 2.6 MB from the sorted table above, `SELECT user_id, amount` 0.2 MB. Unused columns of subqueries and views are pruned before the main rewrite passes, and repeated queries over settled local or remote glob patterns overlap directory/listing revalidation with planning and execution.
- **Top-N**: `ORDER BY ts DESC LIMIT 10` keeps queued row groups in a min-heap by best bound, starts with the row groups that have the earliest rows by their statistics whichever file they are in, drops all queued units past the current tenth row in one pass when the bar tightens, reads the sort column first, and fetches the other columns for the winners only. Sorting by a strictly monotonic conversion of an integer or a date, such as `epoch_ms(second * 1000)` or `day::TIMESTAMP`, does the same with the stored column if its bounds rule out an overflow.
- **Metadata answers**: `count(*)`, with or without a filter on whole partitions, reads no data files. Neither do `count(x)`, and over plain Parquet files or whole Iceberg tables of Parquet files without deletes `min(x)` and `max(x)` of integers, dates, times, timestamps, decimals up to 18 digits, and functions that keep their order such as `year(x)`, matching Iceberg's Java library; bare `min(s)` and `max(s)` on plain `VARCHAR` columns also answer without scanning when Parquet footers mark the winning bound exact (`is_min_value_exact`/`is_max_value_exact`), reading at most 64 candidate footers for Iceberg tables. For plain local Parquet files, pre-reading all footers for partial metadata answers runs only when it drops a scan, removes a scanned column, or removes a `min`/`max` that would disable dictionary-run summing. Tables with wrong metadata bounds are repaired with `repair_table(repair_column_metrics => true)`.
- **`GROUP BY` a sorted column with `HAVING` or nested groupings**: Where row groups share few values of a whole-number, date, or decimal key, one of several or the only one, groups that fail `HAVING` on a count, sum, minimum or maximum are dropped after each row group, before the merge. When the grouping is grouped again (one or more outer levels with only projections and filters in between) by a subset of its keys that still includes a clustered key, complete non-rival inner groups are fed straight into the worker's outer grouping(s) and outer `HAVING` bounds after each row group and discarded, leaving only overlapping boundary keys for the normal merge. No `ORDER BY` is needed.
- **Join order**: Written order doesn't matter. See the [example below](#example-a-join). Inner-join equalities that add or subtract exact integers, dates, or decimals of one scale across multiple tables (`e.i5 = a.i5 + b.i5 + c.i5 + d.i5`) move terms across `=` so any split of the region can hash-join (choosing bushy or left-deep splits by cost), using 64-bit wrapping keys while keeping the original equality in the residual. Joins that multiply rows share their deferred work across idle workers whenever row order is not required.

## Scan pruning pipeline

Before fetching data pages, each scan eliminates work in stages. The names in parentheses are the counters of [`--stats`](#cli-diagnostics---explain-and---stats):

1. **Manifest & file pruning** (`manifests_pruned`, `files_pruned`): Drops manifests and data files using Iceberg partition values and column min/max bounds, and on repeated local `read_parquet` scans drops and orders files using per-file column bounds cached lazily beside kept footers.
2. **Row-group & page skipping** (`groups_pruned`, `pages_pruned`, `dict_pruned`, `bloom_pruned`): Skips Parquet row groups and pages using row-group statistics, Parquet page indexes, dictionary pages, and Bloom filters. On local Parquet files where footer `encoding_stats` prove a filtered column has only dictionary-encoded data pages, the dictionary page is checked first (pinned from the page cache or read alone, smallest dictionary first) so pruned row groups never read data pages or map the file. Filters on functions of a column become ranges of the column: `date_trunc`, `time_bucket`, `epoch_ms`, date casts and arithmetic, all of these on `ts AT TIME ZONE 'America/New_York'`, and `lower(s) = 'x'`, `ILIKE 'x%'` and `LIKE 'x_y%'`.
3. **Column projection & late materialization** (`early`, `late`): Reads only referenced columns; unfiltered payload columns can be fetched only for rows that pass predicates, including predicates on `EXISTS` and `IN` subqueries combined with `OR`. A filter on a long column, such as text, waits for one on a column a quarter as long or less that asks for certain values: a constant, a list, or a join's keys. The literal of `LIKE '%abc%'` or `contains(s, 'abc')` is searched for in the decompressed pages, before strings are copied and other columns are decoded.
4. **Metadata-only execution** (`counted`): Satisfies `count(*)` and eligible aggregates directly from Iceberg/Parquet metadata without scanning row data.
5. **Runtime join filter pushdown**: Adaptive execution runs smaller/selective inputs first and pushes discovered join keys into downstream scans. A table that keeps at most one row in 50 is read before one at least eight times its size. Inequality joins push the range of the build side's bounds, so `s.day >= t.today - 16` prunes files, row groups and pages like a literal. Computed keys (`b.name = a.id::varchar`) are evaluated on the finished side first. When the scan's side is computed too (`b.text::bigint = a.id`) and grouped, up to 1,024 keys filter the rows below the grouping, and the scan reads its other columns only for pages with matches. If a finished input has no rows, the remaining scans of the join are skipped. An `ASOF` join whose left side has at most half as many rows as the right reads the right side only for the keys of the left. When a scan is filtered by equality on a plain column against an input that reads no table (such as `VALUES`, constants, or an in-memory table) and the join drops unmatched target rows, its footers are not read ahead before those keys are applied; failed speculative side reads do not fail the statement unless the file is actually scanned.

## Profiling with `EXPLAIN` and `EXPLAIN ANALYZE`

`EXPLAIN <statement>` prints the logical/physical plan without running it, for queries, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CREATE TABLE AS`, and `COPY`. For a statement that writes, the first line names the target and the plan below it produces the rows. `EXPLAIN ANALYZE <query>` executes the query and reports actual row counts, I/O volume, and operator timings. `EXPLAIN ANALYZE` of a statement that writes executes it too, commit included, and reports the time of each phase and operator as a tree. For a query it prints:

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

### Reading `EXPLAIN ANALYZE`

- **Execution order**: Stages are printed in the order they executed; adaptive planning uses observed sizes of earlier stages to order subsequent joins.
- **`expected` vs. `rows`**: Estimated vs. actual output rows per operator. For scans, `expected` reflects static scan predicates only (not runtime join keys pushed down from earlier stages). Blank estimates indicate unestimated operators.
- **`all workers` vs. `elapsed`**: `all workers` sums CPU + network-wait time across worker threads (and may exceed wall-clock stage time). `elapsed` measures single-threaded pre-/post-worker work.
- **`memory`**: Peak private memory of the process (RSS without mapped files; footprint on macOS), sampled every 10 ms, and the part of it that was cache. Then the peak of what is counted: tables and hash tables, bytes fetched but not decoded, and delete bitmaps. The peaks need not coincide.
- **`network`**: All requests of the query, metadata included. The first line counts those of the stages only. High time to first byte indicates store latency; long receive time indicates a bandwidth bound.
- **`workers decoded ... waited`**: Wall time summed over worker threads. `decoded` covers the scan's jobs without the pipeline steps after it, so it includes time without a core when there are more threads than cores. Workers have nothing to do when they decode faster than data arrives, or when what is left can't be split further. On Linux the line also gives the CPU time of the scan's workers, network code and later steps included, and how long they were runnable without a core.
- **Spilling**: Stages that spill show the bytes written to and read from `--temp`.
- **Bytes**: Stage headers show bytes transferred over the network; page byte counts reflect compressed page sizes (which may be served from cache).

### Example: a join

This query sums the purchases of 200 VIP users in June. Nothing in it filters `events` by user directly:

```sql
EXPLAIN ANALYZE
SELECT u.name, sum(e.amount) AS total
FROM demo.events e JOIN demo.users u ON e.user_id = u.id
WHERE u.vip AND e.kind = 'purchase' AND e.ts >= '2026-06-01'
GROUP BY u.name ORDER BY total DESC LIMIT 5;
```

```text
5 rows in 85.78 ms, of which planning 44.97 ms, 6.43 MB in 10 requests
network: 42 requests, 7.17 MB, first byte 20.47 ms median, 23.22 ms slowest

2. scan demo.users: 200 rows in 6.90 ms
   read 200,000 rows of 1 of 1 files, 1 of 1 row groups, 39 pages with 131,352 bytes
   step                                            expected            rows   all workers       elapsed
   scan demo.users                                  200,000         200,000       5.70 ms
   filter vip                                                           200       0.25 ms

3. scan demo.events: 332 rows in 33.13 ms, 6.43 MB in 10 requests
   read 1,288,713 rows of 1 of 6 files, 5 of 5 row groups, 237 pages with 6.38 MB; skipped 1 pages
   scan demo.events                                 128,227             332       9.09 ms

4. read a table: 164 rows in 0.20 ms
   inner join with 332 rows on id = user_id             332             332       0.02 ms
   into groups by name, aggregates: 1                 1,000             164       0.01 ms
```

(Abridged.) From top to bottom:

1. The smaller input, `users`, ran first and left 200 keys.
2. These keys were pushed into the scan of `events`, so 332 rows left the scan, not the 128,227 that the predicates on `kind` and `ts` alone let through (`expected`). The join itself had almost nothing to do.
3. The predicate on `ts` pruned five of six files. Within the sixth, all row groups were read: the 200 users are scattered over all of them. In a table sorted by `user_id`, this stage could skip most pages.
4. Planning, mostly round trips to the store, took half of the time. A second run in the same process doesn't repeat it.

### Other plan formats

Pass `EXPLAIN (ANALYZE, FORMAT JSON) <statement>` for machine-readable JSON output. Over the HTTP server and ADBC, `EXPLAIN` returns DuckDB's `(explain_key, explain_value)` schema.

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

A statement that fails or is stopped has a profile too, marked as `incomplete`, with the step that was running and the storage requests that had no answer. On `SIGINT`, `SIGTERM`, or Ctrl-C in the shell it is written at once, without waiting for the statement's workers.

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
| `early`, `late` | Scan units (row groups or split pieces) read eagerly alongside filter columns vs. lazily after filtering |
| `counted`, `answered` | Files satisfied from metadata (`counted`) or search indexes (`answered`) without reading data pages |
| `requests`, `bytes` | Object-store requests issued and bytes transferred |
| `max_inflight`, `bulk_limit` | Peak requests in flight, summed over workers, and the current limit on concurrent bulk requests, in connections |
| `retries`, `throttles`, `timeouts`, `hedges`, `hedge_wins` | Transient storage errors, speculative hedged requests issued for slow responses, and how many of those finished first |
| `races`, `race_wins` | Second connections dialed beside one that was not answered, and how often another connection was ready first |
| `lookups`, `lookup_ns` | DNS lookups, and the duration of the longest |
| `send_wait_ns`, `limit_wait_ns`, `away_ns` | Longest time a request waited before it left, the longest wait for the limit on bulk requests within that, and longest time a worker stayed away from connections in use |

The last line lists the changes of the limit on bulk requests: milliseconds since the first one, the limit, the connections in use and the MB/s received at that moment.

## Request concurrency

The number of concurrent bulk reads adapts to the link, between 8 and 256 connections per process:

- **Bandwidth-bound**: The limit starts at 32 connections and rises only while delivered bandwidth rises with it. It stops rising only on a rate measured over as many bytes as are in flight. If a higher limit lowers bandwidth, as on many client links, it is reduced. Once found, the limit is probed upwards and downwards in turn, 3 to 60 s apart.
- **Latency-bound**: The limit doubles within a round trip while requests spend most of their time waiting for the first byte.
- **Small requests**: Reads up to 64 KiB, `HEAD` requests, and catalog calls are exempt, so footers and page indexes never queue behind column data. Reads under 1 MiB count for part of a connection.
- **Sharing**: Connections are divided evenly among the workers that issue requests. A worker with more reads queued than its share, as for the last row group of a scan, also uses connections that the others leave idle.

## CLI tuning flags

| Flag | Default | Description |
|---|---|---|
| `--workers N` | available cores, at most 64 | Worker threads for decoding and execution. The default respects CPU affinity and Linux cgroup v1/v2 CPU quotas, and is capped at four workers per GB of `--memory` (but at least 4). During a scan, 4 workers issue object-store requests, up to 16 when the network never makes them wait; the others decode and block while there is no backlog |
| `--cache-memory MB` | 25% of RAM or of `--memory`, whichever is less | Maximum in-memory cache of fetched blocks and decompressed pages, within `--memory`. `0` keeps no data between statements |
| `--disk-cache DIR` | off | Enable persistent cross-process local disk cache in `DIR` |
| `--disk-cache-size MB` | `10000` | Maximum size of the disk cache |
| `--memory MB` | `80% RAM` | Memory limit of the process, cache included. On macOS, large joins and groupings can be [up to 10% slower](#memory) below 4000 |
| `--temp DIR` | system temp dir | Directory for spilled temporary files |
| `--fetch-memory N` | auto | Prefetch buffer size in bytes, shared by concurrent scans. Default: the largest of 512 MB, 64 MB per worker and half a second of measured traffic, at most 1/8 of `--memory` |
| `--payload MODE` | `auto` | Materialization mode for unfiltered columns: `auto` (chooses based on store throughput: measured, or 80 MB/s per connection until a 512 KiB body was timed), `early`, or `late` |
| `--no-page-index` | off | Disable Parquet page index pruning |
| `--repeat N`, `--cold` | `1`, warm | Run the query `N` times for benchmarking; `--cold` drops connections and in-memory caches between runs |
| `--without NAMES` | none | Comma-separated list of [optimizations](#optimizations-for---without) to disable for differential testing |

### Optimizations for `--without`

| Name | Optimization |
|---|---|
| `ahead` | Footers and first columns of later scans are fetched beside the first, and more columns of tables whose files' bounds say that join keys won't rule out any file |
| `apart` | Each reader of a `WITH` query that only names or filters a table reads the table itself |
| `bar` | The scan stops looking at rows that can't be among the first of an order |
| `best-groups` | Only the first groups in the order of an aggregate are finalized in each partition of the merge |
| `case-filters` | `agg(CASE WHEN c THEN x END)` is computed as `agg(x) FILTER (WHERE c)` |
| `complete-groups` | Groups that a filter on an aggregate drops are dropped by the workers once their row group is read, if no other has rows of them. Nested groupings whose outer keys are a subset of the inner keys (with projections and filters between) feed complete non-rival inner groups straight into the outer grouping(s) and outer `HAVING` after each row group and discard them. Rows that settle that their group fails `MIN(x) = MAX(x)` stand for the whole group before it is grouped |
| `counts` | Counts and columns of one value come from metadata, and filters that metadata proves for every row are dropped |
| `dictionaries` | The dictionary of a column chunk isn't fetched for pages that come after the ones that use it |
| `early-groups` | The right side of a left join is grouped before it is joined, and rows that `UNPIVOT` or a constant list repeats before they are, if the keys tell the elements apart. If a key also reads the row, as the values of an unpivot do, each element is grouped on its own, all from one scan. A table joined by ranges, as for running totals, is grouped by what the ranges read of it. Below `count(DISTINCT x)`, `min` and `max`, tables with repeated rows enter a join with one of each. `unnest([a, b])` takes elements by number instead of making lists |
| `early-values` | Arithmetic on several columns that only what is above a join reads is computed before a result of the join is stored |
| `either` | A join on an OR of equalities gets a hash key, and the rows of a side once for each branch |
| `empty` | Relations that can't have rows, such as `LIMIT 0`, are taken out of the plan with what needs their rows |
| `extracts` | Values are extracted from JSON columns below joins, not above them |
| `few-rows` | The rows of a small join side, put into the join's condition, filter the scan of the other side |
| `few-units` | Where filters leave fewer row groups of local files than one or two per worker, they are cut into pieces of at least 32,768 rows in proportion to each row group's share of the unbegun live rows left in the scan. A filtered column in long runs, such as one that the file is sorted by, first tells which rows count and updates the scan's row estimate |
| `fewer-keys` | Group keys computed from other keys, or fixed by a filter, are computed after grouping, and texts made from columns with few values after a grouping by these. Texts of integers and dates with separators (`a \|\| '-' \|\| b`) are grouped, counted, partitioned and joined by the columns |
| `fuse` | Totals over the same tables, and groupings by the same keys that are joined on them, are computed in one scan |
| `gather` | Lists of the rows of each group are stretches of the sorted rows, and aren't written as bytes. Structs aren't either, to group by them or count different ones. Quantiles by group are computed from a count per value where file metadata shows a narrow range |
| `heavy-keys` | `GROUP BY a, b ORDER BY count(*) DESC LIMIT n` counts the most frequent values of one key first and groups only their rows by all keys |
| `id-keys` | UUIDs and texts of up to 15 bytes in the keys of a `GROUP BY` are numbers of 64 or 128 bits, and texts of up to 7 bytes and decimal integers in the keys of a join are numbers of 64 bits, and joins on columns that no other condition reads, of type `UUID`, UUIDs stored as text or texts of up to 15 bytes after a common prefix, compare numbers of 128 bits that the scan decodes. So does a `GROUP BY` such texts and other keys, if a `LIMIT` in the order of an aggregate leaves few of the groups or nothing reads the texts |
| `id-texts` | Counts distinct short texts, and UUIDs stored as text, as numbers of 64 or 128 bits |
| `join-cache` | Immutable hash join build tables and their equijoin indexes are reused across queries over the same Iceberg snapshot and deterministic build subplan |
| `joined-winners` | The first rows of an order are found before their other columns are read, over a join |
| `kept-sides` | A limit over left joins also limits their left side |
| `kept-values` | Medians, other quantiles, also several at once, `approx_quantile`, `max(x, n)` and `min(x, n)` by group take their values from the hash aggregation, which keeps them in memory, instead of from the sorted rows |
| `key-runs` | Keys of a join are several intervals to the scans still to come, not one from the least to the greatest |
| `keys` | Finished inputs of a join filter the scans still to come by their keys |
| `late-extremes` | The text that `arg_min`, `arg_max` or an ordered `first` and `last` give is read once a grouping has found the rows |
| `late-joins` | The first rows of an order are found before the joins that only add columns to them. A ranking with a limit, such as one by `fuse`, joins its best rows first, and the others only if too few of these have a match |
| `late-texts` | Texts that a join is on beside a unique number are compared once that has found the row |
| `latest` | A join makes only the pairs with the latest rows, where a grouping looks at no others |
| `leaps` | Long runs of one variable in a row pattern gone through by the bounds of 64 rows |
| `limit-order` | A `LIMIT` without an order over one table takes rows in table order. Files and row groups behind those whose statistics, or without filters their row counts, prove enough rows aren't read. Under joins, where any rows do, those in which every row passes the filters are read first instead |
| `linear-sums` | Sums of `x + 1` and `x + 2` are worked out from one of `x` |
| `lists-apart` | Lists and quantiles with a FILTER, or beside aggregates of texts, get a scan of their own |
| `narrow-windows` | Windows over wide rows run on the columns they read, and the wide rows gain the results in place. Rows that don't fit in memory are split once by the keys that stacked windows share |
| `one-scan` | A scan joined to a grouping of the same rows is read off the groups, if these fit in memory or the table is stored in the order of their key. In local files without that order, not where the other joins leave far fewer rows than there are keys |
| `pairs-first` | Rows are grouped by the keys and the argument of the distinct aggregates before these are worked out |
| `parts` | Partitions without a row that a match needs are dropped before `MATCH_RECOGNIZE` sorts them |
| `picks` | Of lists and structs made from JSON only the elements that are read are extracted |
| `pieces` | Groups that only another grouping reads stay in the partitions they were merged in, instead of being copied into one table |
| `pivot` | Conditional aggregates that compare one column with constants, whatever else their conditions ask, are computed as a grouping by it and a pivot |
| `plainly` | Filters said more plainly, so that they compare columns with constants, and keys of a top-N that are conversions of stored integers as these |
| `range-joins` | Inequality join predicates, also on differences such as `abs(a.x - b.x) < 5` and `date_diff('day', a.t, b.t) <= 7`, probe a build side sorted per key instead of filtering all pairs |
| `ranks` | Rows whose rank can't be low enough are dropped before a window sorts them, or a list of the first few is made |
| `reads` | Chunks of local files that are used nearly whole are read into a buffer, of pages that the cache has only the headers, and page indexes and Bloom filters of files whose footer is in memory; unordered local Parquet scans with fewer files than workers also plan and decode guided row-group ranges in parallel from the shared footer. Without it all of them are mapped |
| `screen` | Filters that aren't ranges or sets are asked before other columns are fetched or decoded |
| `semi` | Joins that only check for a match become semi joins |
| `sets-apart` | Grouping sets with few keys in common are groupings of their own, if nearly every row has other keys in all of them together |
| `share` | Scans that read the same rows run once, also where one waits for a value computed from the other (`x > (SELECT avg(x) FROM t WHERE c) AND c`), or where join keys would filter a second scan of a small table, as do groupings and `IN` or `EXISTS` subqueries that are written out twice. Groupings of the same rows by other keys take them from one scan |
| `skip` | Files, row groups and pages that metadata shows to have no row that passes are skipped, and filters that it shows every row to pass aren't applied |
| `some-groups` | Only as many groups as an unordered limit asks for are made |
| `sort-elim` | Files that declare the order of an `ORDER BY`, also by monotonic functions of the sorted columns and behind joins, and whose bounds don't overlap, are read in that order or backwards instead of sorted. The order of the rows is checked |
| `split-unions` | Shared unions whose readers want one side each are taken apart, and what all readers of a shared query are joined to limits what it computes |
| `stray-rows` | Occasional out-of-order rows in a single-key integer, date, or 64-bit decimal grouping are buffered aside so rising aggregation continues without hashing, and absorbed back into sorted stretches during the merge |
| `text-index` | Text indexes say which rows can have the words that a filter wants |
| `text-search` | Texts that a `LIKE` needs are searched for in the pages, before their strings are copied and other columns read |
| `together` | The groupings that the sides of a union end in run side by side, and so do the small inputs of a join that can't filter each other. With `ORDER BY` a key of a small table and a limit, that table is read along with them. A small input of a left or anti join is read along with the build side before it |
| `totals` | `SUM`, `AVG` and `COUNT` of whole-number and decimal columns without `GROUP BY` or a filter are made from the dictionary codes of a row group, a run of equal codes at once, without decoding batches of values. Distinct counts, minima, maxima and `SELECT DISTINCT` over one column of numbers get each value of the dictionary once |
| `turned` | A left join whose left side is the smaller one builds it and probes with the right side |
| `unique-keys` | A grouping by a column with another value in every row is left out, where one pass over a sorted column shows that |
| `unread-keys` | Text keys that nothing above a grouping reads are only compared, not put in one table |
| `useful-rows` | Rows that can't help their group pass a filter on its aggregates are filtered in the scan: `HAVING max(ts) >= DATE '2026-09-20'` reads only rows from that day on, and `HAVING count(*) FILTER (WHERE c) > 0` only rows with `c`. Every aggregate has to do without the other rows, so a plain `count(*)` or `sum(x)` beside it rules this out. Where the filter would keep three quarters of the rows or more, by a row group's bounds or by estimate, it isn't applied row by row |
| `wanted-partitions` | Windows followed by non-partition filters or dropped join keys first read only the partition and filter columns to collect distinct surviving partitions, then rerun the window with those partition keys pushed into the scan (plus a null-safe semi join when per-column keys overshoot or for NULLs, doubles, computed keys, or stored inputs) when few partitions survive. When the window has a single level of whole-partition totals (`whole-windows`) and the surviving rows are far fewer than their partitions, Pass 1 stores those rows, Pass 2 scans only partition and aggregate columns with the surviving partition keys (and null-safe semi join when needed) straight into a grouping without storing or sorting the partition rows, and the grouped totals are joined back to the stored rows |
| `whole-windows` | Windows over whole partitions become groupings, which are joined to the rows where these are needed one by one |
| `window-limit` | A top-N on a partition key is pushed below the window, with a fallback to the full window |
| `winners` | The first rows of an order are found before their other columns are read, over one table |

## Caching

### In-memory cache

Fetched data-file byte ranges stay in memory up to `--cache-memory` (default: a quarter of system RAM or of `--memory`, whichever is less), accelerating `--repeat` runs and subsequent queries on `iceblood serve`. Remaining budget within the same pool caches decompressed Parquet pages for frequently re-read columns, and up to a quarter of it checked posting lists and text lengths of [text indexes](search.md) for rankings (an eighth of an engine's share where engines share the cache). Uncompressed `DELTA_BINARY_PACKED` pages without nulls, which iceblood's own writes use for integers, are cached decoded, at 4 bytes a value where all of a page fit. On Linux, that part shrinks while a statement reads local files that fit in memory without it but not beside it, down to a sixteenth of `--cache-memory`: the system would otherwise read those files from disk in every run. Use `--cold` in CLI benchmarks to clear caches and connections between runs.

A statement that reads more than four times what the cache holds fills at most an eighth of it. Each range would be evicted before the next run gets to it, so keeping them all costs memory and copies without a single hit.

With `--cache-memory 0`, a statement still holds what it reads ahead over object storage, such as small tables of a join and columns of later scans, and pages that it decompressed twice, in up to a tenth of `--memory` and at most 1 GiB. That memory is emptied when the statement ends, so the next one downloads its data again.

Decoded footers of local Parquet files are kept as well, so later queries neither read nor parse them again. The first query reads each into a buffer of its worker (64 KiB, with a second read for longer footers up to 1 MiB) instead of mapping the file, decodes only the mentioned columns for footers of any size (including single-row-group files, without decoding any footer twice), reuses the decoded schema, leaf table, and column selection across files with identical raw Thrift schema bytes on the same worker, and skips unmentioned `ColumnMetaData` entries without recursive generic skipping. Per-file column bounds for filtered, ordered, and total columns are computed lazily from row-group statistics and stored beside each kept footer within the same memory cap, letting repeated `read_parquet` scans prune and order local files before opening them. They take up to about 1/32 of `--memory`, within 128 to 512 MB, and one footer at most half of that: with 16 GB, a file of 16 columns and 32,000 row groups. This is separate from the data cache and also on with `--cache-memory 0`. An entry holds for one version of a file, told by size, modification and change time, device and inode.

### Remote metadata and file cache validation

Repeated queries over remote stores reuse cached metadata and file footers while validating them concurrently (`Pool.settle_doubts`). Two rules avoid redundant round trips when a remote file cannot have changed:

- **UUID-named Iceberg metadata files (default)**: Direct reads of `<digits>-<uuid>.metadata.json` (UUID v4 or v7, with optional `.gz` before or after `.metadata.json`) skip revalidation for 5 minutes from when the confirming request was sent, provided the effective credentials fingerprint (endpoint, region, keys, token, signer) is unchanged and this process has not written or deleted the URL. Plain names such as `v1.metadata.json`, `00001.metadata.json`, and `metadata.json` still revalidate on every statement.
- **`SET validate_external_file_cache`**: `'NO_VALIDATION'` skips revalidation for all direct remote metadata URLs and single-file remote reads (`read_parquet`, etc.) without an age limit, subject to the same credential-fingerprint and local-mutation checks. Setting `'VALIDATE_ALL'` or `'VALIDATE_REMOTE'` explicitly forces revalidation of all assumptions, including UUID-named metadata files; `RESET` restores the default rule. Catalog tables, `--folder` tables, glob patterns, and local files always validate regardless of this setting.
- **Stale-read recovery**: If a statement that skipped revalidation fails because a referenced object is missing or changed length/ETag, the engine forgets the skipped entries and re-executes once with full validation. If a batch has already entered a streaming `Flow`, the statement fails instead and the next one validates. Each server engine maintains its own confirmations; access rules (`--auth-config`, `allowed_paths`, `enable_external_access`) are always enforced before cache lookup.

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

On Linux, workers also spill while less than a tenth of the machine's or cgroup's memory is available, if the query holds more than 256 MB beside the cache. The cache also gives way when the machine runs short of memory, whichever process took it: on Linux once less than a tenth of the machine's memory, or of the limit of a cgroup that the process is in, is available, on macOS once swap in use grows by 32 MB within half a second; memory that macOS only compresses is no shortage. It shrinks step by step to no less than a sixteenth of its size. From 2 seconds after the shortage ends it grows again, by its full size in 10 seconds: on Linux as far as 15% of the memory stays available, on macOS not while the system reports memory pressure (`kern.memorystatus_vm_pressure_level` above 1). Until there was no strain for 30 seconds it stays below seven eighths of the size it had when memory became short.

With more than 8 workers a statement aims below the limit, by up to a sixth of it from 32 workers on: each of them can hold buffers and freed memory that no operator counts. The percentages here are of that lower aim.

Independently of this, operators spill once what they count exceeds their budget: the limit less `--cache-memory`, and at least nine tenths of the limit, as the cache shrinks to make room for them. A grouping with `ORDER BY aggregate LIMIT n` may gather up to three quarters of the limit, less 256 MB per worker, as merging it needs little more; others half. Where it names only the first groups, cached pages that its keys stay in don't count while the cache has room for them. The merge frees the texts of the keys share by share while it matches them, so they count about once, and memory reserved for texts to come doesn't count for such a grouping. Bytes fetched ahead by a scan are limited to an eighth of that budget, at least 64 MB where the limit allows. Row groups whose filters are done wait before they fetch their remaining columns once the scan holds a quarter of the budget. A write in source order holds partial row groups until the rows before them are done. Once these take an eighth of the limit, at most 2 GB, the largest are encoded as row groups of their own, so one slow or large file doesn't keep the rows of all later ones in memory. Spilled rows are encoded, and stay in memory in that form while they and the tables take less than half of the limit, so a stage may split its input without writing to `--temp`. While the pieces are worked on one by one, those that wait may take up to a quarter of the limit beyond that half; past it, the pieces needed last are written out.

- **Out of memory**: A query fails with `out of memory` once it holds 125% of the limit plus 512 MB beside the cache. On Linux, with a limit of at most the memory of the machine or cgroup, it also fails before that memory is used up: once it holds 90% of it and more than the limit, or more than half while less than a sixteenth is available. That doesn't apply while more than a sixteenth of the memory is free as swap space. If it goes on growing, in a merge that can't be interrupted, the process removes its temporary files and exits.
- **Overshoot**: Each worker holds at least one decompressed page and the row group it reads. With pages of 100 MB, plan for about 500 MB per worker.
- **Results**: The CLI and `COPY` read results larger than memory from `--temp` in pieces, and sort each piece of an `ORDER BY` as they get to it. `iceblood serve` sends large results without an `ORDER BY` while the query runs, and others from `--temp` where they don't fit in memory.
- **In-memory exceptions**: Non-equi joins (joins without an equality predicate) and `list()` without `GROUP BY` currently have to fit in memory. `UNNEST` spills expanded rows mid-batch, but a single Parquet scan batch of a nested list column (up to 4,096 rows), a single row's input list, and list lambdas (`list_transform`, `list_filter`, `list_reduce`) stay in memory. So does a window partition, or the whole input without `PARTITION BY`, for calls that aren't computed by ranges of the first `ORDER BY` key: frames with `GROUPS` offsets or offsets from a column, `RANGE` offsets that reach over more than an eighth of the keys or have a `DOUBLE` key, `ROWS` offsets, `lag` and `lead` past 1,024 rows (65,536 without `PARTITION BY`), nested values, and over frames that start with the partition `DISTINCT`, `IGNORE NULLS`, `EXCLUDE`, `nth_value` and aggregates other than counts, sums, averages, `min` and `max`.
- **Freed memory between statements**: `iceblood serve`, the shell and `iceblood pipe`, which the Python and Node packages start, return free memory to the system once they hold too much beside their caches: more than 256 MB in the shell, and in `iceblood pipe` after the client was quiet for 50 ms, so that statements in quick succession find their memory in place.
- **Freed memory (Linux)**: with `--memory` below 1000, once a statement holds three quarters of the limit beside the cache, glibc's `mmap_threshold` is set to 768 KB, and to 512 KB below 400. Larger buffers then go back to the system as soon as they are freed, where glibc would keep 100 to 170 MB of them. The process keeps this setting.
- **Freed memory (macOS)**: the system allocator keeps up to about 0.9 GB of freed blocks, which count against the limit. Near the limit iceblood pushes the large ones out. With `--memory` below 4000 a command or the shell also restarts itself once with `MallocLargeCache=0`, so that the allocator keeps none. That costs about 1 ms at the start, and a query that allocates large blocks all the time takes up to 10% longer, large joins and groupings above all. `iceblood serve` doesn't. Set `MallocLargeCache=1` to turn it off.
- **Freed memory (Windows)**: the manifest of `iceblood.exe` selects the segment heap (Windows 10 2004 and newer). The NT heap, the default, decommits freed memory almost at once, so every query faults its buffers in again. Blocks over 508 KB still go back to the system when they are freed. A [build from source](../README.md#build-from-source) gets the manifest from `packaging/manifest.sh iceblood.exe`, which needs the Windows SDK. The ADBC driver uses the heap of the program that loads it.
- **Large pages (Linux)**: when THP is in `madvise` mode (the common default), iceblood restarts itself once with `GLIBC_TUNABLES` that enable 2 MB transparent huge pages. `glibc.malloc.hugetlb=1` covers the main heap and large blocks. Commands, the shell and larger servers also set `top_pad` to 64 MB and `mmap_threshold` to 32 MB, which map the heaps of worker threads whole instead of growing them by a few 4 KB pages: large aggregations and joins take fewer page faults, and the process exits faster. Peak memory grows by up to 2 MB for each worker and heap. `iceblood serve` does so where its queries divide 16 GB or more, and a command doesn't with `--memory` below 2000. Set `GLIBC_TUNABLES=glibc.malloc.hugetlb=0` to turn it off.

## Benchmarks

See [TPC-H SF10](benchmarks/tpch-sf10.md) and [SF100](benchmarks/tpch-sf100.md), and [TPC-DS SF10](benchmarks/tpcds-sf10.md) and [SF100](benchmarks/tpcds-sf100.md) on Iceberg tables, and [TPC-H SF100](benchmarks/local-parquet.md), [TPC-H SF10](benchmarks/tpch-sf10-local.md) and [ClickBench](benchmarks/clickbench.md) on local Parquet, for comparisons against DuckDB, ClickHouse and Quixote, and [Benchmark methodology](benchmarks/methodology.md) for versions, machines, settings and commands.
