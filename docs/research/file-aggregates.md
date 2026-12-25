# Aggregates kept per data file

Whether a session or server should keep the partial aggregates of each data file, so that a grouping that comes back only reads files it hasn't seen. A design with a measured prototype, not built: too few queries would gain. Read and measured in December 2026.

## Problem

Repeated queries already find decompressed pages, footers and file lists in memory, but they filter, decode and group every row again. A cache of whole results doesn't help where they need it most: a dashboard's time range moves with `now()`, and each commit changes the snapshot.

## Other engines

| Engine | What is kept | After a change of the table | Moving time range |
|---|---|---|---|
| Snowflake ([persisted results](https://docs.snowflake.com/en/user-guide/querying-persisted-results)) | Whole results, by exact query text, 24 hours after the last use | Nothing is reused. Reclustering counts as a change | Not stated on that page |
| BigQuery ([cached results](https://docs.cloud.google.com/bigquery/docs/cached-results)) | Whole results, by exact query text, about 24 hours | Nothing is reused | Never cached with `CURRENT_TIMESTAMP` |
| BigQuery ([materialized views](https://docs.cloud.google.com/bigquery/docs/materialized-views-use)) | Aggregates that a user declares | Appended rows are combined at query time. `UPDATE`, `MERGE` or `DELETE` stops that until a refresh, per partition | By partition |
| StarRocks ([query cache](https://docs.starrocks.io/docs/using_starrocks/caching/query_cache/)) | First-stage aggregates per tablet, 512 MB, LRU | Reads the new rowsets only. Deletes force a recompute | Range conditions on a single partition column are split by partition |
| Doris ([query cache](https://doris.apache.org/docs/dev/query-acceleration/query-cache/)) | The same, 512 MB, kept from the second use on (LRU-K) | A miss. Experimental: merges appended rowsets, up to 8 times | The same. `now()` turns the cache off |

StarRocks and Doris don't do this for external tables. Iceberg suits it better than their own: a data file never changes, so an entry needs no version, only the deletes that apply to the file.

## Prototype

Branch [`claude/file-aggregates-1798142246`](https://github.com/nicosuave/iceblood/tree/claude/file-aggregates-1798142246): one table, filters, any deterministic keys, `count`, `sum` of integers and decimals, `min`, `max`. The scan of new files groups by file number and keys. A second grouping merges those rows with the kept ones.

28 files of 1M rows sorted by event over 14 days, then 20 commits of 20,000 rows. 4 workers, simulated S3 with 20 ms to the first byte, all pages in memory. ms:

| | Groups | Today | With entries |
|---|---|---|---|
| **Repeated, same snapshot** | | | |
| By day | 15 | 158 | 22 |
| By event | 64 | 148 | 23 |
| By day and event | 960 | 263 | 22 |
| By user, top 5 | 200,000 | 276 | 37 |
| By event, 20 equality delete files | 64 | 234 | 22 |
| **First query after each commit** | | | |
| By event | 64 | 202 | 91 |
| By day and event | 960 | 298 | 70 |
| By user, top 5 | 200,000 | 315 | 215 |
| By event, last 7 days, bound moves a minute each time | 64 | 117 | 93 |
| By event, the commit has an equality delete | 64 | 332 | **403** |
| By user, the same | 200,000 | 522 | **1,245** |

- **Floor.** Of the 22 ms, 20 are the request that asks for the current snapshot. After a commit, about 70 ms are requests in sequence. Merging takes 1 to 2 ms, or 15 for 1.5M kept rows.
- **Making entries isn't free**, since groups aren't shared between files. For queries that never come again, with all pages in memory: 110 to 145 ms with 64 groups, 263 to 347 with 23,000, 345 to 910 with 200,000.
- **Memory.** All 48 files: 57 KB with 64 groups, 1 MB with 23,000, 39 MB with 200,000.
- **Answers.** 525 random groupings over random snapshots of both tables agree with DuckDB 2.0.1. The first version ignored deletes, and the comparison between the two modes found it.

## Equality deletes decide

An equality delete applies to all older files of its partition, or of the table if it has none. If its keys are spread, bounds rule out no file. On a table written by upserts, each commit then voids every entry, and the cache costs time. So the simple key, a file and its delete files, isn't enough here.

**Repair.** An entry made under deletes `D` is valid under `D + new` once the rows that only `new` takes are subtracted:

1. Scan the kept files at the entry's delete state, with the new files' keys as a semi join. Rows of other keys are dropped after one column is compared.
2. Group what is left like the entry. Subtract `count` and integer `sum`. A group whose `count(*)` reaches 0 goes, so every entry carries one.
3. A file whose `min` or `max` equals a taken value is aggregated again. So is one with a `sum` of doubles, which subtraction would leave inexact.
4. The entry is now one under `D + new`. A file without a hit only gets the new state.

Not prototyped, but timed as a query: for a delete file of 20,000 keys, steps 1 and 2 take 74 to 83 ms with all pages in memory, against 332 ms for the whole query after such a commit. The delete's own requests come on top in both. Text keys will take longer, as they do in today's scans.

Position deletes and deletion vectors name their data files. Only those are aggregated again.

## Design

**Key.** Of a grouping: table location with the credentials' scope, field ids and types of columns, the plain form of keys and aggregates, and session settings that change values, such as the time zone. Of a file in it: its path, the conditions its bounds don't prove, and the deletes that apply to it.

**Moving time ranges.** A condition that a file's bounds prove for all rows isn't in its key, as when a scan skips filters. `ts >= now() - INTERVAL 7 DAY` then shares the entries of all files inside the range. A file on its edge is read each time. This gains little if all files span the range, such as unpartitioned tables without order by time.

**Which plans.** A grouping directly over a scan, with projections and filters between. No sampling, sequences or row numbers. No filter from a join, as it depends on another table; keyed by both snapshots it could follow. Never under a top-N or group limit filter, whose effect depends on scheduling: StarRocks had wrong results from that.

**States.** `avg` as sum and count. `count(DISTINCT)` needs the set of values of each file: worth it for small sets only, under the same limit as groups. Repair can't subtract from it, so a hit file is aggregated again. Percentiles, lists and `first` aren't kept.

**When to keep.** From the second time a file's key is seen, as in Doris, remembering 8 bytes for the first. One-off queries then cost nothing extra, nor do conditions with a moving constant. Not if a file has more than one group for each 8 rows, which the first run tells, nor beyond StarRocks' 4 MiB or 409,600 rows a file.

**Memory.** An LRU of its own, an eighth of the data cache's size and counted in `--memory`. It gives way first, since it is a copy of what pages can make again. In memory only: `--disk-cache` could hold entries later, and K10 is the form that all readers share.

**Exactness.** The current snapshot decides which files count, and it is still asked for on each query. An entry that is missing, evicted or in doubt costs a scan, never an answer.

## What it would save

Measured on December 25, 2026, after the prototype, to decide whether to build it. Not for now.

**Repeats of the [event queries](../../tests/events/README.md)** ([repeats.py](../../tests/events/repeats.py), 3 workers, store with 1 ms latency, all pages in memory). An entry saves at most the time in which scans and groupings run. ms:

| Query | Repeat | Scans | Entries apply |
|---|---:|---:|---|
| `text_functions` | 25.1 | 16.6 | Yes |
| `one_hour` | 8.4 | 4.1 | Yes, with a small set for `count(DISTINCT)` |
| `constants_cte` | 14.3 | 2.6 | Yes |
| `nine_ranges` | 995.0 | 986.7 | No: grouped above a join with nine ranges. 870 of it is a `count(DISTINCT)` over 9.45M rows, whose sets are too large to keep |
| `correlated_few` | 725.9 | 723.1 | No: filtered by keys of another table. Entries keyed by those would only serve the same users again |
| `distinct_wide`, `distinct_union` | 148.3 | 140.4 | No: nearly unique values |
| `count_deletes` | 105.1 | 104.5 | No: the time goes to deleted positions |
| `json_carried` | 97.8 | 81.5 | No: joins, and a grouping with nearly as many groups as rows |
| `correlated_empty`, `small_table` | 21.0 | 0.9 | No |

Under the rules above, entries save 23 of 2,141 ms, 1%.

**After a commit with an equality delete**, all rows still have to be looked up among the new keys, which entries can't avoid. A repeat without a commit does everything but that, so its time above the catalog's request is the most that entries plus a free repair could save. 2 million rows, 2 million deleted keys, 4 workers, 15 ms latency, with rows remembered between queries (`keyset/marks.blood`, `scan/newer.blood`):

| Keys | Grouping | After a commit | Repeat | Most to save |
|---|---|---:|---:|---:|
| Text | None | 127.6 | 23.2 | 7.6 |
| Text | 20 groups | 130.2 | 26.3 | 10.7 |
| Text | 20,000 groups | 131.4 | 26.8 | 11.2 |
| Numbers | None | 104.7 | 22.8 | 7.2 |
| Numbers | 20 groups | 106.4 | 26.2 | 10.6 |
| Numbers | 20,000 groups | 108.5 | 26.2 | 10.6 |

That is 6 to 10%. The remembered rows would make the repair simpler than described above: they tell which rows of a file a commit took, so only those have to be aggregated and subtracted, without a semi join.

## Alternatives

- **Whole results by snapshot id** ([Dremio](lakehouse-engines.md#result-reuse)): simpler, any plan, and as fast when nothing changed. No help after a commit or with `now()`.
- **Remembered filters** (P15, K3): blocks without a match. Any plan above the scan, but gained 5 to 7% when tried.
- **Totals in Puffin** (K10): also for a first run and for other engines, but the writer has to choose the groupings.

## Recommendation

Don't build it until a workload has large groupings over append-only tables that repeat: few of the event queries qualify, and tables that are written by upserts gain little. If one does, build it in this order, each step by itself:

1. Entries from the second use on, for tables and partitions without equality deletes newer than the entry.
2. The repair. Until then, a table whose commits bring equality deletes keeps no entries, as they would slow it down.
3. Small `count(DISTINCT)` sets.

The gain is CPU time only. It pays from tens of millions of rows after pruning. A repeated query that reads a few million is mostly waiting for the catalog already.
