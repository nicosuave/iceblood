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

## Seeing what a query did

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

The `EXPLAIN` statement isn't supported.

## Options worth knowing

| Option | Effect |
|---|---|
| `--workers N` | Threads that decode and compute. 4 unless told otherwise, so raise it on a larger machine |
| `--cache-memory MB` | What is kept of data files for the next read |
| `--memory MB`, `--temp DIR` | When to move work to disk, and where |
| `--fetch-memory N` | Fetched bytes each scan may hold at once |
| `--payload early\|late` | Overrides when unfiltered columns are read. The default, `auto`, decides from the store's measured speed |
| `--repeat N`, `--cold` | Time a query several times, with or without what the earlier runs kept |
| `--without NAMES` | Turns shortcuts off, to check that an answer doesn't depend on one |

## Cache

What a query reads of data files stays in memory, up to a quarter of the machine's (`--cache-memory MB`), so
`--repeat` runs and later queries on a server don't download it again. `--cold` turns that off between runs.
Pages that queries read again are also kept decompressed, in what that leaves of the same memory.

## Memory

`--memory 2000` keeps a query near 2,000 MB by moving what it gathers to temporary files, in the
system's temporary directory or the one that `--temp` names. By default the limit is 80% of the machine's memory less the cache. The
scan's buffers, the cache and the answer come on top, so allow about 100 MB more for wide text columns.
Joins without an equality and windows without `PARTITION BY` still need their input in memory.

## Measurements

[TPC-H at scale factor 10](benchmarks/tpch-sf10.md) against DuckDB and ClickHouse, from a simulated store. The
[benchmark harness](../apps/bench/README.md) says how to run it and what it can't show.
