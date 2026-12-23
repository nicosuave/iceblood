# Performance

A query on object storage mostly waits for bytes, so iceblood tries not to ask for them.

## What a scan skips

In order, each step ruling out more before anything is fetched:

1. **Files**, by the partition values and column bounds in Iceberg's manifests.
2. **Row groups and pages**, by Parquet's statistics, page indexes, dictionaries and Bloom filters.
3. **Columns** the query doesn't name. Columns that aren't filtered may be read only for the rows that pass.
4. Whole answers: `count(*)` and some other results come from metadata.

Joins help too: the keys found on one side filter the scan of the other.

So filter on partition columns where you can, and when you write a table, `order by` the columns you filter on. Many
small files cost a request or more each.

## Where the time goes

`EXPLAIN query` prints the plan. `EXPLAIN ANALYZE query` runs the query and prints what each step did instead of the answer:

```
7 rows in 131.79 ms, of which planning 41.68 ms, 2.14 MB in 9 requests

2. scan lineitem: 7 rows in 48.35 ms, 2.09 MB in 7 requests
   read 1,469,317 rows of 2 of 84 files, 2 of 2 row groups, 5 pages with 1.65 MB
   step                                            expected            rows   all workers       elapsed
   scan lineitem                                     46,730          46,068      74.35 ms
   into groups by l_shipmode, aggregates: 1           1,000               7       0.42 ms
   merge                                                                                        0.05 ms
```

- Parts are listed in the order they ran. Small inputs come first, and what they turn out to be decides the rest of the plan.
- `rows` is what a step let through, and `expected` what the planner thought. For a scan that counts the scan's own filters, not the keys that earlier tables left for it, which often keep far less. A step without a number wasn't estimated.
- `all workers` is the time that the workers spent in a step, added up, so it can be more than the part took. For a scan it includes waiting for the network. `elapsed` is for work before and after the workers run.
- The bytes in a heading came over the network, those of pages are compressed and may come from memory.

`EXPLAIN (ANALYZE, FORMAT JSON) query` gives the same as JSON. Over the server and ADBC the answer has DuckDB's columns `explain_key` and `explain_value`. Only queries can be explained so far.

## Plan and counters on the command line

`--explain` prints the plan without running it:

```
sort 1 keys
  project #6 = #5, #7 = #4
    aggregate #5 = #2, #4 = sum(#3)
      scan 0 [#2 #3] Op.LessEq(2026-02-01 00:00:00, #1)
```

`--stats` runs it and prints, after the result, each step's row counts and two records for diagnosis. The ones to look
at first:

| Field | Meaning |
|---|---|
| `files`, `files_pruned` | Data files considered and skipped. `manifests_pruned`, `groups_pruned`, `pages_pruned`, `bloom_pruned` and `dict_pruned` likewise |
| `early`, `late` | How often the other columns were read with the filtered ones, or after |
| `counted`, `answered` | Rows that were counted or found without being read |
| `requests`, `bytes` | What was fetched from the store |
| `retries`, `throttles`, `timeouts`, `hedges` | Trouble with the store, and second requests sent when one was late |

## Options worth knowing

| Option | Effect |
|---|---|
| `--workers N` | Threads that decode and compute. 4 unless told otherwise, so raise it on a larger machine |
| `--cache-memory MB` | What is kept of data files for the next read |
| `--disk-cache DIR`, `--disk-cache-size MB` | Keeps it in files too, see [below](#cache) |
| `--memory MB`, `--temp DIR` | When to move work to disk, and where |
| `--fetch-memory N` | Fetched bytes each scan may hold at once |
| `--payload early\|late` | Overrides when unfiltered columns are read. The default, `auto`, decides from the store's measured speed |
| `--repeat N`, `--cold` | Time a query several times, with or without what the earlier runs kept |
| `--without NAMES` | Turns shortcuts off, to check that an answer doesn't depend on one |

## Cache

What a query reads of data files stays in memory, up to a quarter of the machine's (`--cache-memory MB`), so
`--repeat` runs and later queries on a server don't download it again. `--cold` turns that off between runs.
Pages that queries read again are also kept decompressed, in what that leaves of the same memory.

`--disk-cache DIR` keeps what is read of tables, their manifests and footers included, in files there too. They last
longer than the process, and all processes that name the same directory share them, on one machine. They take at most
`--disk-cache-size MB`, 10,000 by default. What was read once and longest ago goes first. Everything read back is checked
against a checksum, and queries go on without the directory when it is full or damaged.

It is off unless asked for, because it doesn't always help. Many connections to an object store together often send more
than an SSD does, above all a network volume or one that other programs use too, and everything read has to be written
once. It pays on a fast local disk, when the same data is read again by a new process, or when requests and traffic cost
money. iceblood measures the disk and reads from the store while that is faster, trying the disk again from time to time,
so a slow one costs little but gains nothing. A disk limited to 125 MB/s took five queries of TPC-H from 5.1 to 5.3
seconds, and to 11.2 without that check.

- Only the user who runs the queries can read the files, but they aren't encrypted, and whoever can read them needs no
  credentials for the store.
- A file that a table's metadata names is taken to never change, as Iceberg demands. Empty the directory after replacing
  such files in place.

## Memory

`--memory 2000` keeps a query near 2,000 MB by moving what it gathers to temporary files, in the
system's temporary directory or the one that `--temp` names. By default the limit is 80% of the machine's memory less the cache. The
scan's buffers, the cache and the answer come on top, so allow about 100 MB more for wide text columns.
Joins without an equality and windows without `PARTITION BY` still need their input in memory.

## Measurements

[TPC-H at scale factor 10](benchmarks/tpch-sf10.md) against DuckDB and ClickHouse, from a simulated store. The
[benchmark harness](../apps/bench/README.md) says how to run it and what it can't show.
