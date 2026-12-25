# Why ClickHouse groups faster on ClickBench

*Written on 24 December 2026. ClickHouse 26.12.2.9 (`395efd2`), Quixote 0.5.1 and iceblood `873eb4b`, all measured by us. Adaptive aggregation as a technique is described in [ClickHouse and StarRocks execution](clickhouse-starrocks-execution.md#adaptive-aggregation); this page says what it is worth and what else differs. Status rows: L6, Y3, Y6 and Y16 to Y18 in [the list](../research.md).*

**Result.** ClickHouse's lead on high-cardinality `GROUP BY` is its adaptive aggregation. With `enable_adaptive_aggregator=0` it falls to iceblood's level on the four groupings below. Its caches, its Parquet decoder on integers, its hash table's load factor and its handling of runs of equal keys are not the cause.

## Setup

- 4 x86 cores (Xeon, 2.1 GHz, 2 MB L2 each), 15 GB of memory, 4 threads, warm page cache, no data cache in iceblood (`--cache-memory 0`). Medians without the first run, one process per query.
- The 100 public `hits` files, 13 of the columns, rewritten by PyArrow 27: zstd, 250,000 rows per row group, binary as UTF-8. 16M rows means the first 16 files. The one-core scans, the freeze thresholds and the cache test ran on copies with the original row groups (the cache test on the Snappy originals).
- ClickHouse reads the files through `file()`, with external aggregation off.
- Phases come from `perf` call stacks: `tests/benchmark/group_phases.py`. Idle is 4 times wall minus CPU. The host varies by about 10% between runs.
- There are no hardware counters on this VM, so cache misses are inferred, not measured.

## Wall time, 100M rows

| ms | ClickHouse | without adaptive aggregation | iceblood | Quixote |
|---|---:|---:|---:|---:|
| Q35 `ClientIP` (and three keys derived from it) | 355 | 804 | 851 | 1,282 |
| Q15 `UserID` | 403 | 1,062 | 938 | 1,644 |
| Q12 `SearchPhrase` | 756 | 1,220 | 1,350 | 1,033 |
| Q16 `UserID, SearchPhrase` | 1,726 | 3,140 | 3,076 | 3,760 |
| Q5 `COUNT(DISTINCT SearchPhrase)` | 619 | | 1,649 | 1,647 |
| Q4 `COUNT(DISTINCT UserID)` | 310 | | 552 | 876 |

Q5 and Q4 don't use adaptive aggregation (level with it on and off at 16M rows). At 16M rows Q33 (`URL`) takes 692 ms in ClickHouse, 1,071 in iceblood and 969 in Quixote; Q32 (`WatchID, ClientIP`) 391, 378 and 857. Q33 isn't compared at 100M rows: iceblood spills 4 GB there on this machine and takes 16 s against 4.5 s.

## Phases

Core-ms per run. These are separate recordings from the table above, with `perf` attached.

| 100M rows | Engine | Decode | Probe | Count | Grow | Stage | Split and merge | Text ids | Distinct sets | Idle |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Q35 | ClickHouse | 436 | 514 | | 1 | 345 | 13 | | | 131 |
| | iceblood | 516 | 1,298 | 445 | 417 | | 948 | 1 | | 153 |
| Q15 | ClickHouse | 568 | 519 | | | 349 | 11 | | | 70 |
| | iceblood | 589 | 1,270 | 311 | 394 | | 1,429 | 1 | | 375 |
| Q12 | ClickHouse | 1,499 | 470 | | 1 | 489 | 18 | | | 195 |
| | iceblood | 1,718 | 137 | 77 | | | 704 | 2,817 | | 434 |
| Q5 | ClickHouse | 1,604 | | | | | 1 | | 885 | 256 |
| | iceblood | 1,224 | 31 | 301 | | | 18 | 3,126 | 2,355 | 16 |
| Q4 | ClickHouse | 610 | | | | | | | 698 | 89 |
| | iceblood | 570 | 81 | 854 | 5 | | 1 | | 959 | 0 |

ClickHouse's probe includes its count update. Its `memcpy` has no caller in most stacks, so 155 to 766 core-ms a query are left out as "other"; most of that belongs to staging and string copies.

## What makes the difference

1. **Rare keys never enter a table that outgrows the cache.** A worker's table freezes at 16,384 keys. Rows of keys it has update it in place, other rows are appended to a buffer by hash partition ([`Producer.cpp`](https://github.com/ClickHouse/ClickHouse/blob/v26.12.2.9-stable/src/Interpreters/AdaptiveAggregation/Producer.cpp), `executeFrozenImpl` and `appendDelayedRecords`). iceblood grows a table to all of a worker's keys, splits it by hash and merges it with the others'. On Q35 that is 1,365 core-ms of growing, splitting and merging against 358 of staging and merging, and a probe 2.5 times as expensive. The gap grows with the rows, 2.1x at 16M and 2.4x at 100M.
2. **Most staged rows are never grouped.** For `ORDER BY count() DESC LIMIT n`, each worker adds its rows to 262,144 counters by hash. Their sums bound every group's count, so partitions, records and cells below the `n`th best count are skipped ([`AdaptiveTopKPruning.h`](https://github.com/ClickHouse/ClickHouse/blob/v26.12.2.9-stable/src/Interpreters/AdaptiveAggregation/TopK/AdaptiveTopKPruning.h)). On Q33 the merge is 17 of 2,551 core-ms. Without the `LIMIT`, Q15's grouping takes 560 ms instead of 403, and 1,045 without adaptive aggregation: staging saves about 485 ms of it and the counters about 155.
3. **Texts aren't numbered.** iceblood's scan and workers intern strings in a `StrTable` and group by the number. ClickHouse hashes the string, probes the frozen table and copies the bytes to a partition. The `StrTable` work alone (2,817 core-ms on Q12) exceeds ClickHouse's probe, staging and merge together (977, up to 1,743 with all of "other"). Staging that still takes its ids from a `StrTable` would keep most of this cost.
4. **`COUNT(DISTINCT x)` without keys is an operator of its own** ([`RadixUniqExactTransform.h`](https://github.com/ClickHouse/ClickHouse/blob/v26.12.2.9-stable/src/Processors/Transforms/RadixUniqExactTransform.h)). A stream fills one set of up to 1 MiB, then appends keys to buffers by hash bucket. Each bucket becomes one set sized for half of L2, and nothing is merged. A string of up to 15 bytes is packed into 128 bits exactly; **a longer one is replaced by 127 bits of its SipHash**, so the count is exact only up to a hash collision. iceblood and DuckDB compare the strings. iceblood counts by partition too since [#739](https://github.com/nicosuave/iceblood/pull/739), which is in the build measured here, but every string goes through a `StrTable` first.

## Safeguards to copy

- **Thaw.** Freezing loses when staged keys repeat. After 65,536 staged records, a worker goes back to ordinary aggregation once the repeats waste more than 300 bytes per distinct key. With several workers this also needs a quarter of the rows staged. A lone worker, which has nothing to merge, thaws at 75 bytes ([`AdaptiveAggregationImpl.h`](https://github.com/ClickHouse/ClickHouse/blob/v26.12.2.9-stable/src/Interpreters/AdaptiveAggregation/AdaptiveAggregationImpl.h)).
- **Probe bypass.** After 65,536 rows a worker stops probing its frozen table if fewer than one row in four hits it. All four workers did on Q33.
- **Combining neighbours.** A staged row whose key equals the last record of its partition increments that record. This matters: `ClientIP`, `UserID` and `SearchPhrase` repeat 7.6 to 8.2 times in a row on average.
- **Memory.** Staged records spill by partition once they hold 16 MiB per worker, and a frozen table spills only if its states grew by as much.

## Ruled out

| Suspect | Test | Result |
|---|---|---|
| Result, condition, metadata and page caches | All switched off, 8 queries | Same or faster. The query cache is off by default |
| Parquet decoder on integers | `SUM(ClientIP)`, both pinned to one core | 68 to 70 ms against 75 to 76, 16M rows |
| Parquet decoder on zstd strings | `SUM(LENGTH(URL))`, one core | 1,356 ms against 1,287, 16M rows |
| Load factor | `Groups.slots_for` with half the slots, 3 alternating rounds | Medians in ms, 16M rows: Q35 130 to 133, Q15 135 to 145, Q16 393 to 388. No gain |
| Runs of equal keys | Source | iceblood has them too: `has_runs` and `number_runs` in `exec/groups.blood`. `count(*)` was still counted row by row, and since rows of a run add to the same counter each waited for the last. `Groups.count_runs` adds a run's length once: Q35 458 to 399 ms, 100M rows |
| A second cache miss for absent keys | Source of `Groups.find` | No: an absent key reads its slot, and a key column only if 32 bits of the hash agree. A present key does read two places, as slots and keys are separate arrays |
| The exact freeze threshold | 0 to 262,144 keys, 16M rows | Within 14% of the default on Q35, Q12 and Q33, 22% on Q15 |

`LENGTH` counts bytes in ClickHouse and characters in iceblood, which is up to 14% of iceblood's time in these scans, so its decoding is slightly better than they say.

ClickHouse with `max_threads=1` still decodes on a second thread. Compare engines at one thread only with both pinned to one core.

## Ranking

Wall time at 4 threads and 100M rows. The first two rows are what the technique is worth in ClickHouse, measured by switching it off or taking the `LIMIT` away; they are not predictions for iceblood. The others are the difference in core-ms divided by 4, an upper bound.

| # | Build | Worth | Queries |
|---|---|---|---|
| 1 | Frozen tables with staged misses, pruning included (Y6) | Q35 450 ms, Q15 660, Q12 460, Q16 1,410 | Every grouping whose keys outgrow the cache |
| 2 | Row counters by hash that bound a group's count (Y16), part of 1 | Q15 155 ms | `ORDER BY count(*) DESC LIMIT n` |
| 3 | Strings staged with their hash, without a `StrTable` (Y17) | Up to 700 ms on Q12, overlapping with 1 | Q12, Q13, Q14, Q16, Q33, Q34 |
| 4 | `COUNT(DISTINCT)` straight into hash buckets (Y18) | Up to 1,120 ms on Q5, 260 on Q4 | Q4, Q5 |
| 5 | Idle cores: the end of the scan, late table growth, uneven splits | Up to 75 ms on Q15, 60 on Q12, 500 on Q16 | Rows 1 to 3 remove part of it |

**Snappy.** The public files are Snappy, and there iceblood's string scans are slower: `SUM(LENGTH(URL))` takes 1,304 ms against 774 on one core. `snappy_decode_fast` is 46% of our time, about 2.0 GB/s, against about 3.4 GB/s for the library in ClickHouse. zstd files don't show this. Since then a decoder without branches on the token type does 2.8 GB/s on `URL` (PD25).

## Limits

- One machine with 4 cores. On an 18-core laptop with the same file layout Q32 also falls behind (472 ms against 240), which 4 cores don't reproduce. Splitting and merging is 955 of its 1,502 core-ms here, the likely cause.
- ClickHouse's phases come from stacks with missing frames, so its small numbers are lower bounds.
- Nothing was built in iceblood except the load factor experiment.
