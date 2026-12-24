# Memory limits, spilling and count(distinct) in other engines

As of 24 December 2026. How DuckDB, ClickHouse, Velox, Photon, Umbra, Trino, StarRocks and DataFusion account for memory, stay under a limit, spill, return memory to the operating system and count distinct values, and what iceblood lacks. Status per technique is in [research.md](../research.md#memory).

**In short**

- **One process-wide total.** Every engine read here compares a query-wide or process-wide total with the limit, and most count their cache in it. Iceblood gives each worker a fixed share of `--memory` and never compares a total with it.
- **Tracked memory is corrected or given headroom.** ClickHouse overwrites its counter from resident memory every 50 to 100 ms. Trino keeps 30% of the heap for what it doesn't track. We do neither.
- **Freed is not returned.** On macOS the system allocator keeps up to 64 large freed blocks, and `malloc_zone_pressure_relief` does nothing in the allocator that current versions use on Apple silicon. Only `munmap` works on every version.
- **count(distinct) with few groups** should be partitioned by value, not by group. DuckDB partitions by both, and ClickHouse does it by value since 26.11 for a query without `GROUP BY`.

- [Ranking](#ranking)
- [Accounting and enforcement](#accounting-and-enforcement)
- [Returning memory to the system](#returning-memory-to-the-system)
- [Spilling](#spilling)
- [count(distinct)](#countdistinct)
- [Read-ahead](#read-ahead)
- [Rows rechecked](#rows-rechecked)
- [Limits](#limits)

**How to read it.** Constants and mechanisms were read in the source at the commits below. Speedups and memory figures are the authors' own. Nothing was built or measured here.

| Project | Commit |
|---|---|
| DuckDB 2.0.1 | `8d78114e` |
| ClickHouse | `b011316d` |
| Velox | `26ce8ec6` |
| Trino | `cd897675` |
| StarRocks | `eb49c8d2` |
| DataFusion | `536bc4a6` |
| Apple libmalloc 812.100.31, with 715.140.5 and 792.80.2 | `c49dafa2` |
| Apple xnu 12377.1.9 | `f6217f89` |

## Ranking

By expected effect on peak memory for remote Iceberg scans. This is judgement from source, not measurement.

| | Technique | Source | Cost or risk |
|---:|---|---|---|
| 1 | Partition count(distinct) by value hash, shared by workers and by the branches of a `UNION ALL` | DuckDB, ClickHouse | Buffers must be deduplicated as they fill, or memory grows with rows |
| 2 | One process-wide total, with the block cache and read buffers in it, and the cache evicted first | DuckDB, ClickHouse, Velox | Every large allocation has to report |
| 3 | Correct the total from what the system reports | ClickHouse | On macOS, resident size counts pages that are already free |
| 4 | Allocate large buffers with `mmap` and free them with `munmap`, or pool them | Velox | System calls and page faults for each buffer |
| 5 | Spill the largest holder, not the worker that happens to pass its share | Velox, Photon, Umbra | Needs a request from one worker to another |
| 6 | Read-ahead as a share of memory | DuckDB | Must stay above bandwidth × latency |
| 7 | More merge partitions when the groups need them | DuckDB | Small files |

## Accounting and enforcement

| Engine | What counts | At the limit |
|---|---|---|
| DuckDB | Buffer manager: pages, cache of remote files, temporary data. 80% of memory by default | Evicts persistent blocks and the file cache first, then writes temporary buffers to disk |
| ClickHouse | Every allocation, in a tree of counters: thread, query, user, server. 90% of memory | Shrinks the page cache, then the columns cache, then kills a query by its overcommit ratio, else fails the allocation |
| Velox | Every allocation from a tree of pools: query, task, node, operator. Reserved in steps of 1 MB or more | The arbitrator spills the query with the largest capacity, else aborts one |
| Photon | Reservations per operator | Spills the first operator, from the smallest up, that holds enough |
| Trino | Reservations per operator, revocable or not. 30% of the heap is left for the rest | Revokes from 90% of the pool down to 50% |
| StarRocks | Every allocation, in a tree of trackers. 90% of memory | With spilling enabled, from 80% of a query's limit |
| DataFusion | Large operators only; the documentation suggests about 10% of headroom | The operator that asks gets an error and spills itself |

**DuckDB's reservations** (`temporary_memory_manager.cpp`). A join, sort or aggregation registers how much it would need. If all requests fit in 90% of the limit, each gets its own. Otherwise memory goes where the next byte saves most, by a cost function of the share each operator already has. One operator gets at most 90% of the free memory, and room is kept for the minimum of 8 to 32 others. The minimum is 512 blocks a thread, at most a sixteenth of the limit. Without a temporary directory nothing is limited, since nothing could spill.

**ClickHouse's correction** (`MemoryWorker.cpp`). A background thread reads the cgroup's usage every 50 ms, or jemalloc's or the system's every 100 ms. It overwrites the counter and reserves the last tick's growth for the next one. The limit itself follows the memory that other processes leave free. The counter drifts because not every allocation is seen and freed the same way; the setting's documentation says that drift alone can make a server refuse all queries.

**Shrinking the cache.** `PageCache::autoResize` sizes the page cache from the peak of all other memory over a recent window, so a query's burst doesn't make the cache oscillate.

**Reserve, then allocate** ([Photon](https://www.databricks.com/wp-content/uploads/2022/07/Photon-A-Fast-Query-Engine-for-Lakehouse-Systems.pdf)). An operator reserves for a batch before it starts, and only that step can spill, its own state or another operator's. Allocation after it can't, so no operator is asked to spill halfway through a batch. Velox does the same in `GroupingSet::ensureInputFits`: it reserves for the growth of the table and twice the batch's string bytes before adding a batch.

**DataFusion's drift tracker** (`memory_pool/drift.rs`) logs when allocated minus reserved bytes grow by 64 MB, with the operator that triggered the check. It is a cheap way to find what isn't counted.

**Paged operators.** [Resource-Adaptive Query Execution with Paged Memory Management](https://par.nsf.gov/servlets/purl/10613178) (CIDR 2025) puts all operator state in 256 KB pages of a buffer pool, so memory can be taken from a running operator. In the authors' prototype 7 of 22 TPC-H queries ran more than 1.5 times slower. Not worth it for one query per process.

**Iceblood.** `Context.room` gives a worker half of what the limit leaves, divided by the workers and by the branches of a `UNION ALL`. `Worker.gathered` counts its strings, groups and states at their capacity. Not counted are the block cache, read buffers, decoded pages, deletes, the second copy while a `Vec` doubles, and what the allocator keeps.

## Returning memory to the system

| Engine | When |
|---|---|
| DuckDB | Once freed but unreturned memory reaches a sixteenth of the limit and used plus freed exceeds the limit; also after a single request over 512 MB. A thread flushes its own cache after 0.5 s idle. jemalloc is built on Linux only. Otherwise `malloc_trim` with glibc, and nothing on macOS and Windows |
| ClickHouse | jemalloc with a decay of 5 s. Purges when resident memory passes 90% of the limit or dirty pages 20%, and sets the decay to 0 while pressure lasts longer than 5 s |
| Velox | `munmap` for large contiguous allocations, `MADV_DONTNEED` for the pages of its size classes. `MmapAllocator` requires 4 KB system pages, so not Apple silicon |
| Iceblood | `malloc_trim` on Linux, between the queries of a server. Nothing during a query, nothing on macOS and Windows |

**macOS.** libmalloc has two allocators for large blocks, and both keep what is freed:

| | Magazine allocator | xzone malloc |
|---|---|---|
| Used | Default through libmalloc 792 except for chosen processes, and on Intel | Default on Apple silicon in libmalloc 812 |
| Cache of freed large blocks | 64 blocks of up to 512 MB each with 32 GB of memory or more, else 16 of up to 128 MB | 64 blocks of up to 4 GB each |
| Freed pages | `MADV_FREE_REUSABLE` once the cache holds more than 1/1024 of memory | Listed in a ring from which the kernel may reclaim |
| `malloc_zone_pressure_relief` | Empties the cache and turns it off | A stub that returns 0 |

`MADV_FREE_REUSABLE` takes pages out of `phys_footprint` at once (xnu's `pmap.c`), but they stay in the resident size until the kernel needs them. So a limit on macOS should be checked against `phys_footprint` (`task_info` with `TASK_VM_INFO`), which is also what the system limits a process by. xzone's ring is tracked in a ledger of its own, `est_reclaimable`, and we found nothing that subtracts it from the footprint. `MallocLargeCache=0` in the environment turns the xzone cache off, but only if it is set before the process starts.

## Spilling

| | DuckDB | ClickHouse | Velox | DataFusion | Iceblood |
|---|---|---|---|---|---|
| Trigger for `GROUP BY` | The reservation isn't enough | The whole query is past 50% of the memory available | Arbitration, or no room for the next batch | The pool refuses | The worker passes its fixed share |
| Partitions | 16 to 256, fewer for wide rows | 256 | 8 by default | None: sorted runs, merged | 64, fixed |
| Unit | Pages, as the buffer manager needs them | A thread's whole table | The whole operator | The whole table | A worker's whole table |
| Merge | As many partitions at once as the reservation holds, at least one | Bucket by bucket | Partition by partition, merging its sorted runs | Streaming merge | As many pieces as fit |

- **A small table in front.** DuckDB's threads aggregate into a table of 32,768 entries and only clear its pointers when it fills; rows stay in partitioned pages. It is described in [Robust External Hash Aggregation in the Solid State Age](https://ir.cwi.nl/pub/34106/34106.pdf), which used 131,072 entries. The paper names the weakness: a group can be stored once per thread and per reset.
- **ClickHouse's adaptive aggregator** (on by default since 26.8) avoids that. A thread's table freezes at 16,384 keys or 4 MiB. Rows of keys it holds go on aggregating in place. Others are staged by hash and aggregated once, in the merge. It thaws a table whose staged keys keep repeating.
- **States outside the pages.** A string kept by `max` lives in an arena that can't be evicted. DuckDB writes such states into typed columns when a partition is spilled ([#24499](https://github.com/duckdb/duckdb/pull/24499), present in 2.0.1).
- **Partition only when needed.** [Umami](https://www.cs.cit.tum.de/fileadmin/w00cfj/dis/papers/umami.pdf) starts to partition while rows are being stored, once their size suggests it, and spills full pages of a few partitions chosen by all threads together. Authors' numbers: 89% of in-memory throughput on TPC-H at scale factor 10,000 with 384 GB, and 5.1 instead of 12.4 s against spilling everything at a 4 GB limit.
- **A floor.** Without a minimum size each thread writes every block as a file of its own once another operator holds the query over the threshold. ClickHouse added `min_bytes_before_external_group_by` for it, off by default. Ours is `w.floor * 2`.
- **Recursion needs an end.** Velox splits a partition of a join again up to a maximum level, and DuckDB and iceblood stop splitting a join partition that is mostly one key.

## count(distinct)

| Engine | Set | Few groups, many values | Spills |
|---|---|---|---|
| DuckDB | One table per distinct aggregate, keyed by group and value | Spreads: partitioned by the hash of both | Yes, by partition |
| ClickHouse with `GROUP BY` | A set per group, two-level with 256 buckets when large | Merged bucket by bucket on several threads | Not a single group's set |
| ClickHouse without `GROUP BY` | Buckets by value hash | | Yes, by bucket |
| Velox | A set of whole values per group. `MarkDistinct` is a separate operator | One driver per group | As an array per group |
| StarRocks | A set of whole strings per group, two-level when large. The optimizer can shuffle by group and value, or add a bucket of the value to the key | Spreads by plan | By plan |
| Trino | Chosen by estimate, see below | `MarkDistinct` or pre-aggregation by group and value | Pre-aggregation as any `GROUP BY` |
| DataFusion | A set per group, or `GROUP BY` twice for a single distinct aggregate | By the rewrite | By the rewrite |

**Trino's rule** (`DistinctAggregationStrategyChooser`). It aggregates in one step only if the grouping keys have more than 64 distinct values for each concurrent task, or more than 8 with three or more keys. Below that it spreads by group and value. An unknown estimate counts as few groups, since that error costs CPU while the other one fails the query.

**ClickHouse's partitioned `uniqExact`** (`RadixUniqExactTransform`, [#123552](https://github.com/ClickHouse/ClickHouse/pull/123552), [#127252](https://github.com/ClickHouse/ClickHouse/pull/127252)):

1. A thread inserts into a local set until that passes 1 MiB, so few distinct values never pay for partitioning.
2. After that it appends keys to its own 256 to 4,096 buffers, by the top bits of the hash. No locks.
3. One thread builds a bucket's set, at most 2 MiB, or partitions the bucket again. The result is the sum of the sizes.

Safeguards, most of them added after the first version:

- Buffers are deduplicated once they hold 8 times the distinct keys left by the previous pass (4 times at first, never under 65,536 keys). Without it memory grew with the rows: about 30 GiB under a limit of 200 MiB.
- A buffer with a hot value is deduplicated alone, and a cache of 64 recent keys drops repeats before they are routed.
- A thread returns to a local set if most keys repeat and the distinct ones fit in 4 MiB.
- The slot in a set comes from a hash independent of the bucket's. Otherwise the keys of a bucket cluster.
- Strings of up to 15 bytes are packed into the 128-bit key, which is exact. Longer ones are hashed, with the top bit set, so that the two kinds never collide.
- Before a spill, repeats are dropped if that removes at least a tenth.

Authors' numbers on 100 million rows with 16 threads: `UserID` 0.135 to 0.049 s and 1.01 GiB to 285 MiB, `URL` 1.46 to 0.80 s with memory about level. Repeats at medium cardinality can take up to 15% longer and 3 times the memory on the first run.

**Exactness.** ClickHouse counts 128-bit hashes. With n distinct values the chance of any collision is about n² / 2¹²⁹, or 1.5 × 10⁻²¹ for a billion. [Uber](https://www.uber.com/us/en/blog/scaling-exact-count/) counts 64-bit hashes in Roaring bitmaps and calls the result exact. At their 3.6 billion ids about 0.35 collisions are expected, so it isn't. Iceblood compares the values themselves.

**Iceblood.** `State.see` keeps pairs of group and dictionary id per worker, and a dictionary per worker holds the strings. A pair takes 16 bytes and 16 to 32 bytes of slots. A string takes its bytes, 8 for its end and 16 to 32 of slots. Spilled pairs are cut by group first and by value second, and every branch of a `UNION ALL` has its own workers, so a value is held up to workers × branches times.

**For iceblood:** one set per aggregate, partitioned by the hash of the value, shared by all workers and branches, with a small table per worker in front. A group and a value's number within its partition fit in one word. Partitions spill whole, the largest first, and counts add up over them.

## Read-ahead

| | DuckDB | ClickHouse | Iceblood |
|---|---|---|---|
| Most | 64 MB a thread, at most an eighth of the limit | 4 GB for all files of a query | 512 MB |
| Least | 8 MB a thread, at most a sixteenth of the limit | 2 MB, below which it always schedules | |
| Growth | Doubles when what is pending passes the reservation, if the memory manager grants it | Between the two, only while fewer batches than parsing threads are in work | None |
| Under pressure | Below 8 MB it keeps no backlog and reads nearly synchronously | | None |
| Release | When the scan is exhausted | | When units are done |

ClickHouse splits the budget over its read stages, so that column data can't starve the indexes of later files. The first unfinished row group may always go on, since a budget held by row groups that wait for it would deadlock.

A budget below bandwidth × latency leaves the link idle: 125 MB at 10 Gbit/s and 100 ms. An eighth of memory with 64 MB a worker stays above it on machines with 2 or more workers and 1 GB or more.

## Rows rechecked

| Row | Finding |
|---|---|
| R8, read ahead under a budget | "Built" was too generous. A fixed 512 MB is half of a 1 GB limit and isn't counted toward it |
| R10, concurrency | A fixed 256 connections is too many for slow links. Request concurrency is being made adaptive separately |
| S3, merge by piece | As described. 64 pieces don't grow, DuckDB's go to 256 |
| S7, one budget | Partly, as described. Workers compare their own share, never a total, so what isn't counted comes on top |
| S9, count(distinct) | Works past memory, but keeps up to one copy per worker and branch, and cuts by group first |

## Limits

- Nothing was run. The macOS behaviour is from source, for released versions of libmalloc and xnu; which of them a given macOS has wasn't checked.
- Whether xzone's reclaimable pages count in `phys_footprint` was read from ledger code, not observed.
- Photon and Umbra are closed source, so theirs comes from papers. Snowflake publishes no source either and isn't covered.
- Joins, sorts and windows past memory are in the [spilling rows](../research.md#spilling-to-disk), checked earlier.
