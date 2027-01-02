# Memory limits, spilling and count(distinct) in other engines

As of 24 December 2026. How DuckDB, ClickHouse, Velox, Photon, Umbra, Trino, StarRocks and DataFusion account for memory, stay under a limit, spill, return memory to the operating system and count distinct values, and what iceblood lacks. Status per technique is in [research.md](../research.md#memory).

**In short**

- **One process-wide total.** Every engine read here compares a query-wide or process-wide total with the limit, and most count their cache in it. Iceblood does since then: `Pool.govern` compares the private memory of the process with the limit every 10 ms.
- **Tracked memory is corrected or given headroom.** ClickHouse overwrites its counter from resident memory every 50 to 100 ms. Trino keeps 30% of the heap for what it doesn't track. We do neither.
- **Freed is not returned.** On macOS the system allocator keeps up to 64 large freed blocks, and `malloc_zone_pressure_relief` does nothing in the allocator that current versions use on Apple silicon. Only `munmap` works on every version.
- **count(distinct) with few groups** should be partitioned by value, not by group. DuckDB partitions by both, and ClickHouse does it by value since 26.11 for a query without `GROUP BY`. Measured: one set per value partition, shared by all streams, takes a third of the memory of a set per stream with 10 groups, and 40% with 220.
- **A spilling join should be hybrid.** Ours took 5 times as long once it passed the limit. Since it keeps the pieces that fit in memory, it takes 1.9 times as long at a quarter of the memory, DuckDB 1.7 times.
- **Wide strings: evaluate below the join first.** Extracting two fields of a 4 KB JSON column in the scan instead of above the join takes 4 times less memory. Fetching the column later by row number saves little unless few rows are left.

- [Ranking](#ranking)
- [Accounting and enforcement](#accounting-and-enforcement)
- [Returning memory to the system](#returning-memory-to-the-system)
- [Spilling](#spilling)
- [count(distinct)](#countdistinct)
- [Read-ahead](#read-ahead)
- [Measured: count(distinct)](#measured-countdistinct)
- [Measured: joins past memory](#measured-joins-past-memory)
- [Measured: wide strings through joins](#measured-wide-strings-through-joins)
- [Measured: buffers in Blood](#measured-buffers-in-blood)
- [Several queries and bad estimates](#several-queries-and-bad-estimates)
- [Rows rechecked](#rows-rechecked)
- [Limits](#limits)

**How to read it.** Constants and mechanisms were read in the source at the commits below. Speedups and memory figures are the authors' own, except in the sections titled "Measured", which ran on synthetic data on 4 cores and 15 GB under Linux with the programs in [tests/memory](../../tests/memory/README.md). Peaks there are resident memory.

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

By expected effect on peak memory for remote Iceberg scans. Rows with a figure were measured on a prototype or by rewriting the query, the others are judgement from source.

| | Technique | Source | Measured | Cost or risk |
|---:|---|---|---|---|
| 1 | Partition count(distinct) by value hash, one set per partition shared by workers and by the branches of a `UNION ALL` | DuckDB, ClickHouse | Peak 2,220 to 741 MB, time 4.9 to 2.8 s | Locks per partition; untested above 4 cores |
| 2 | Evaluate expressions that shrink a row below joins and `UNION ALL` | DuckDB, ClickHouse | Peak 2,994 to 730 MB, time 1.81 to 0.48 s | An expression that fails on a row the join would drop |
| 3 | One process-wide total, with the block cache and read buffers in it, and the cache evicted first | DuckDB, ClickHouse, Velox | | Every large allocation has to report |
| 4 | Hybrid join: write only the partitions that don't fit | DuckDB, Umami | Built. 2.7 instead of 3.8 s at 400 MB | |
| 5 | Pack UUIDs into 128 bits | Photon | Another 17 to 24% off the shared set | Text that isn't canonical needs the slow path |
| 6 | Correct the total from what the system reports | ClickHouse | | On macOS, resident size counts pages that are already free |
| 7 | A pool of pages for tables and gathered columns | DuckDB, Umami | 38% less time, same peak | Holds its peak until the query ends |
| 8 | Spill the largest holder, not the worker that happens to pass its share | Velox, Photon, Umbra | | Needs a request from one worker to another |
| 9 | Soft limit and admission by remembered peaks on the server | ClickHouse, MEMO, Trino | | Peaks have to be kept per query text |
| 10 | Read-ahead as a share of memory | DuckDB | | Must stay above bandwidth × latency |
| 11 | More merge partitions when the groups need them | DuckDB | | Small files |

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
| Iceblood | `malloc_trim` on Linux when the process nears its limit, also during a query; on macOS the large blocks that its allocator keeps. Nothing on Windows |

**Windows.** The NT heap decommits free ranges once 64 KB of them have gathered, and maps blocks over 508 KB on their own. The segment heap keeps more of what is freed below that size and maps large blocks in the same way. A program gets it by `heapType` in its manifest. Same commit (6c39db1a), 4 workers, 1M rows, warm medians of the queries of `tests/shapes`, GitHub's 4-core machines, geometric mean of Windows over Linux on the same processor:

| Processor | Queries | NT heap | Segment heap |
|---|---|---|---|
| EPYC 7763 | 307 | 1.55 | 1.26 |
| EPYC 9V45 | 105 | 1.58 | 1.22 |
| EPYC 9V74 | 105 | 1.58 | 1.23 |

Page faults over all runs with 4 workers, on machines of each system: 38 million with the NT heap, 17 million with the segment heap, 0.45 million with glibc, which gets 2 MB pages and keeps blocks of up to 32 MB. The working sets peak 16% higher in sum than with the NT heap. Under `--memory 500` and `1000` a sort, a grouping, a join and a window over 6 to 20 million rows stay within the limit with both, and commit up to 110 MB more at their peak with the segment heap.

**macOS.** libmalloc has two allocators for large blocks, and both keep what is freed:

| | Magazine allocator | xzone malloc |
|---|---|---|
| Used | Default through libmalloc 792 except for chosen processes, and on Intel | Default on Apple silicon in libmalloc 812 |
| Cache of freed large blocks | 64 blocks of up to 512 MB each with 32 GB of memory or more, else 16 of up to 128 MB | 64 blocks of up to 4 GB each |
| Freed pages | `MADV_FREE_REUSABLE` once the cache holds more than 1/1024 of memory | Listed in a ring from which the kernel may reclaim |
| `malloc_zone_pressure_relief` | Empties the cache and turns it off | A stub that returns 0 |

`MADV_FREE_REUSABLE` takes pages out of `phys_footprint` at once (xnu's `pmap.c`), but they stay in the resident size until the kernel needs them. So a limit on macOS should be checked against `phys_footprint` (`task_info` with `TASK_VM_INFO`), which is also what the system limits a process by. xzone's ring is tracked in a ledger of its own, `est_reclaimable`, and we found nothing that subtracts it from the footprint. `MallocLargeCache=0` in the environment turns the xzone cache off, but only if it is set before the process starts.

A freed block takes the place of the oldest in the cache. So 64 blocks that are allocated, never written and freed push all others out, and hold no memory themselves. On an M5 Pro with macOS 27.2.1, 1.3 GB of 20 MB blocks left the footprint that way in 6 ms, while `malloc_zone_pressure_relief` returned 0. Blocks of 256 KB stay with the process either way, and no public call gives them back. With `MallocLargeCache=0` they don't stay, so a command with a small `--memory` sets that and starts itself again.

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

## Measured: count(distinct)

40 million rows, up to 6 million distinct 36-byte strings, skewed, 4 threads. Streams stand for workers × `UNION ALL` branches. Time and peak:

| | A set per stream | Buffers per partition | Shared set per partition | Shared, 128-bit keys |
|---|---:|---:|---:|---:|
| 12 streams, 10 groups | 4.9 s, 2,220 MB | 2.5 s, 2,485 MB | 2.8 s, 741 MB | 2.7 s, 592 MB |
| 4 streams, 10 groups | 5.2 s, 1,740 MB | 2.8 s, 2,643 MB | 3.1 s, 673 MB | 2.9 s, 525 MB |
| 12 streams, 220 groups, 32.1 million pairs | 5.7 s, 2,654 MB | 2.7 s, 2,704 MB | 3.2 s, 1,070 MB | 3.1 s, 889 MB |
| Hardly any repeats, 34.2 million pairs | 6.4 s, 3,495 MB | 2.9 s, 2,689 MB | 3.4 s, 2,297 MB | 3.4 s, 1,740 MB |

- **Shared sets win on memory, buffers on time** by 10 to 20%. ClickHouse's buffers need their deduplication tuned to come near the shared set; the prototype drops repeats as buffers fill, without ClickHouse's growth rule.
- **128-bit keys** here are hashes, which stand for the size of a packed UUID. Packing is exact, hashing isn't.
- **Not tested:** more than 4 cores, where a lock per partition can queue threads up behind a hot value. Then a thread should try the lock and keep its buffer if it is taken.

## Measured: joins past memory

30 million rows joined to 15 million, a string of 10 to 20 bytes on each side, ending in totals, at falling limits. Time and peak at the start, once pieces were read, written and aggregated in parallel, once payload strings kept their repeats, and with the hybrid join. Columns 4 and 5, and the last two, are from one session each:

| Limit | At `0fc321ce` | Parallel pieces | With repeats | DuckDB 2.0.1 | Hybrid | DuckDB 2.0.1 |
|---|---:|---:|---:|---:|---:|---:|
| 3,200 MB | 2.5 s, 1,360 MB | 2.1 s, 1,362 MB | 1.6 s, 898 MB | 2.1 s, 1,250 MB | | |
| 1,600 MB | 10.8 s, 1,381 MB | 3.5 s, 1,673 MB | 1.6 s, 908 MB | 2.0 s, 1,208 MB | 1.4 s, 1,154 MB | 1.8 s, 1,198 MB |
| 1,200 MB | | | 4.0 s, 1,097 MB | 2.4 s, 1,248 MB | 1.4 s, 1,103 MB | 2.2 s, 1,249 MB |
| 1,000 MB | | | | | 2.9 s, 868 MB | 2.7 s, 1,091 MB |
| 800 MB | 9.1 s, 655 MB | 3.6 s, 730 MB | 3.7 s, 742 MB | 3.1 s, 903 MB | 3.0 s, 714 MB | 2.8 s, 900 MB |
| 400 MB | 8.5 s, 435 MB | 3.5 s, 374 MB | 4.1 s, 407 MB | 3.7 s, 479 MB | 2.7 s, 438 MB | 3.1 s, 483 MB |
| Numbers only, 3,200 MB | 0.4 s, 337 MB | 0.4 s, 336 MB | 0.6 s, 339 MB | 1.2 s, 591 MB | 0.5 s, 467 MB | 0.9 s, 593 MB |
| Numbers only, 200 MB | 1.1 s, 200 MB | 1.1 s, 203 MB | 1.4 s, 211 MB | 1.6 s, 305 MB | 0.9 s, 334 MB | 1.4 s, 312 MB |
| Grouped by the join key, 1,600 MB | 13.6 s, 1,457 MB | 7.5 s, 1,675 MB | 7.4 s, 1,345 MB | 8.8 s, 1,659 MB | 7.3 s, 1,364 MB | 7.0 s, 1,666 MB |
| Grouped by the join key, 800 MB | 11.4 s, 651 MB | 7.3 s, 758 MB | 8.8 s, 790 MB | 6.0 s, 878 MB | 7.5 s, 709 MB | 5.1 s, 877 MB |

The machine's speed differs between sessions by up to a fifth, so compare each of ours with the DuckDB column after it. In the last session main without the hybrid join took 1.4, 3.6, 3.4, 3.6 and 3.8 s from 1,600 down to 400 MB, and peaked at 559 MB at 400 MB.

What was slow at first: one core loaded pieces and looked up every string, one core wrote what each worker still held, the build side was written whole and then split, and the join's result was written and read again before it was aggregated.

What was slow after that: a string column of a stored table had one number per string, so 15 million payload strings that nearly all differ were hashed and looked up to find the few that don't. That took 0.5 of the 0.7 seconds of collecting the build side. Its size with the table to look strings up in then missed the bound for a join in memory by 2% at 1,600 MB, so both sides were written, 800 MB, and joined in 4 pieces. The peak above the limit was the build side in memory while it was split. DuckDB copies payload strings as they come. Now a build side's dictionary may hold a string more than once, and whatever compares a column by its numbers (a group key, `count(DISTINCT)`, a second join, a set operation, a window) settles that first.

What changed with the hybrid join:

- A build side that outgrows its room while it is collected goes to disk in 16 pieces by the hash of its first join key, so it isn't read and split again. If a piece has more than half of the rows, all keys split it anew.
- While it is collected, its rows count with the 16 bytes that each will take in the index, against the same 3/4 of the limit that decides whether it is joined in memory. Before, it could be collected in memory and then turn out too large.
- Pieces that fit in half of what the limit leaves above 100 MB are loaded before the probe side is read. Probe rows of those pieces run through the join and the pipeline's end at once, in a second program beside the one that splits, and only the others are written.
- Rows on their way to disk become files of about 4 MB, each written before the next is made. A worker used to encode all it had first, so the rows were in memory twice.

This is for pipelines that end in totals or few rows. With `GROUP BY` on the join key, the pieces kept took their room from the groups, which made it 15% slower at 1,600 MB, so nothing stays in memory there.

**Groups that no two pieces share.** The groups of each piece used to be grouped once more at the end. If the group's key has the columns that the join is on, every group is whole in its piece, so that is left out, and aggregates that can't be merged, such as `count(DISTINCT)`, run piece by piece too. Medians of two runs of the join grouped by its key, before, after and DuckDB 2.0.1:

| Limit | Before | After | DuckDB 2.0.1 |
|---|---:|---:|---:|
| 1,600 MB | 7.6 s, 1,299 MB | 5.6 s, 1,219 MB | 7.3 s, 1,665 MB |
| 800 MB | 8.0 s, 716 MB | 6.1 s, 695 MB | 5.2 s, 877 MB |
| 400 MB | 8.5 s, 524 MB | 6.1 s, 403 MB | 11.0 s, 483 MB |

**What an index takes.** The direct table of a build side had up to eight places a row, whatever the limit: 268 MB for 4.6 million rows of 32 bytes in TPC-DS Q51 at SF10, nearly twice what the rows took and not foreseen by the estimate of 16 bytes a row. Once a sparse index could take an eighth of the limit, direct tables now have at most four places a row, 16 bytes, and hash tables fill to two thirds.

**Full joins, unions and windows over tables on disk.** A full join with a side on disk ran as a left and an anti join, and both sides were split for each. Now the build side is loaded if it needs at most half of the limit, and the probe side is read from disk once. `ORDER BY key LIMIT n` above a window partitioned by the key ranks only the first sixteenth of the partitions, from a sample of the key, for inputs on disk too.

TPC-DS at SF10 on 4 cores, medians of five runs of ours with the greatest resident size of a typical run, and single runs of DuckDB 2.0.1 (private memory, `tests/memory/limits.py`):

| Query | Limit | Before | After | DuckDB 2.0.1 |
|---|---|---:|---:|---:|
| Q97, full join of two groupings | 500 MB | 1.16 s, 498 MB | 0.55 s, 346 MB | 0.63 s, 333 MB |
| | 250 MB | 1.07 s, 314 MB | 0.60 s, 260 MB | 0.86 s, 261 MB |
| Q51, windows above a full join | 500 MB | 1.94 s, 776 MB | 1.32 s, 529 MB | 1.73 s, 491 MB |
| | 250 MB | 2.98 s, 364 MB | 1.74 s, 330 MB | 3.26 s, 275 MB |
| Q78, two left joins of groupings | 500 MB | 1.82 s, 643 MB | 1.96 s, 502 MB | 5.31 s, 526 MB |
| | 250 MB | 2.11 s, 523 MB | 2.53 s, 455 MB | 7.40 s, 273 MB |

Q78 is slower because its build sides now count together: the larger one is split where both used to be loaded past the limit. At 250 MB it is still over by 80%, most of it the groups of `store_sales` and the tables held beside them.

What is left against DuckDB on the join above: between 800 and 1,000 MB we are up to 10% slower. Most of that is splitting and encoding rows. The grouped join takes 1.2 times as long at 800 MB, where the greatest strings of all workers' groups are merged on one core. Numbers alone at 200 MB pass the limit by two thirds, as DuckDB does by half: the scan's buffers and the cache are most of it.

**DuckDB's external join** (`physical_hash_join.cpp`, `join_hashtable.cpp`):

1. The build side is always collected in 16 partitions of evictable pages. Whether the join is external is decided once it is complete, from its measured size.
2. It tries a higher load factor of the hash table first, which can avoid spilling.
3. It repartitions until an estimated partition is at most a quarter of what fits, unless one partition holds 80% of the rows.
4. Partitions are taken from small to large, as many as fit and at least one. Probe rows of these are joined at once through a selection vector, and only the others are written.
5. The reservation shrinks as partitions finish, so other operators get the memory.

**Umami** starts to partition only when the size stored so far suggests it, and decides to spill when a page is allocated: it writes a full page instead of taking another. Threads agree on the partitions to spill through a shared bitmask. Its authors write 4 GB where spilling everything writes 144.

**Sharing memory between joins** ([Saving Private Hash Join](https://www.vldb.org/pvldb/vol18/p2748-kuiper.pdf), in DuckDB): operators ask for memory only once their input is materialized, since estimates are unreliable. The authors' join of 200 by 500 million rows on 32 GB takes about 51 s in DuckDB and 388 s in HyPer, and Umbra aborts. A single key larger than memory still fails there.

**Groupings** spill well since [#365](https://github.com/nicosuave/iceblood/pull/365). 30 million rows into as many groups by a number and a string take 6.9, 4.9, 4.5 and 6.7 s at the same four limits and 4.8 s without one. DuckDB takes 1.9 s without a limit and 4.1 s at 800 MB.

## Measured: wide strings through joins

400,000 rows with 4 KB of JSON each through a CTE, a `UNION ALL` and a left join that holds them in its hash table. Two short fields are needed at the end.

| | Iceblood | DuckDB 2.0.1 |
|---|---:|---:|
| Carried, parsed above the join | 1.81 s, 2,994 MB | 4.40 s, 4,667 MB |
| Fields extracted in the scans | 0.48 s, 730 MB | 1.27 s, 2,444 MB |
| Row numbers carried, column fetched afterwards | 1.40 s, 2,736 MB | 1.55 s, 2,260 MB |

- **Extraction below the join wins everywhere**, also when the wide side is only streamed past the hash table (1.00 s to 0.49 s).
- **Our planner undoes it.** A projection in a plain subquery is inlined and evaluated above the join: 1.25 s and 2.7 GB, against 0.7 s and 0.8 GB when a `UNION ALL` keeps it below.
- **Fetching later** pays when few rows are left. Here all rows stay and the second read costs as much as was saved. Under a limit of 1,000 MB it took 6.95 s against 2.29 s.
- **The rule from DuckDB:** cost is rows × (input width + output width + the expression's cost), plus rows × width for each join crossed. Strings count only with a known maximum length. We could use a column's bytes per value from the Parquet footer instead.

**Fetching by row number in other engines**

| Engine | Where | Limits |
|---|---|---|
| DuckDB | Top-N, `LIMIT` and samples of up to 50 rows | Its own tables only |
| ClickHouse | Also through joins since 26.11, `LIMIT` up to 10,000 | Files on object storage are pinned by ETag; a file that changed fails the query |
| StarRocks | On by default, up to 4,096 rows and 4 fetches, by cost | Iceberg format version 3 with Parquet only |

[Selective late materialization](https://people.iiis.tsinghua.edu.cn/~huanchen/publications/slm-vldb25.pdf) picks the point per column by cost. On JOB the authors gain 14.7% over fetching early and 8.9% over fetching everything late. Wide strings gain, integers don't. Rows of a pinned Iceberg snapshot can be addressed by file and position in every format version, so we need no `_row_id`. See J11 and L4.

## Measured: buffers in Blood

Four threads grow and drop ten columns of 16 to 256 MB over 8 rounds:

| | Time | Peak | Left at the end |
|---|---:|---:|---:|
| A `Vec` that doubles | 2.49 to 2.58 s | 2.2 GB | 0.14 to 0.17 GB |
| 256 KB pages, freed one by one | 1.81 to 1.92 s | | 1.9 GB |
| 256 KB pages from a shared pool | 1.56 to 1.58 s | 2.1 GB | all of it, by design |

- **Doubling doesn't double the peak on Linux:** glibc grows large blocks with `mremap`. macOS wasn't measured.
- **Pages freed one by one are the worst of both.** They are below glibc's `mmap` threshold and stay in the process. With the threshold set to 128 KB they are returned, but the run takes 4.9 s.
- **Returning pages is an open question.** Blood [allows a local FFI package](https://github.com/anomalyco/blood/blob/v0.0.24/docs/guide/ffi.md#imports-extern-service) to provide `std.Unsafe`, as [the ADBC driver](../../pkg/adbc/abi.blood) does. Such a package could own mappings and release them with `munmap` on Unix. This would need a Windows implementation and a way to lend the pages to kernels. It does not replace the allocator of `Vec`.

## Several queries and bad estimates

| Engine | Admission | Under pressure |
|---|---|---|
| Velox `SharedArbitrator` | | A request takes free capacity, then spills its own query, then waits for one global thread, 5 minutes by default. That frees at least 10% of the capacity a run, from the largest victims first, and skips those with less than 128 MB to give. After half the time it aborts the youngest query of the lowest priority |
| ClickHouse workloads | `reserve_memory` waits until it is free, with a deadline | `max_memory_before_spill` asks allocations that can spill, `max_memory` kills |
| ClickHouse overcommit | | One query is chosen by its overcommit ratio, the others wait up to 5 s for its memory |
| Trino, with task retries | A task gets a quantile of the peaks of finished ones | Multiplied after a task runs out |
| StarRocks | Slots by parallelism, or by estimated memory or CPU | Spills from 80% of a query's limit |
| Iceblood | A fixed number of queries, and memory: see [Many clients: memory](serve-memory.md) | Each has what its text needed before, or a part of what is left, until it ends |

**Estimates fail exactly where memory matters.** All engines above that spill well decide from measured sizes. For admission, [MEMO](https://www.vldb.org/pvldb/vol20/p826-zhang.pdf) (Databricks) finds that remembering earlier runs beats predicting: about 60% of queries are exact repeats and templates cover 80%. [SafeLoad](https://www.vldb.org/pvldb/vol19/p713-li.pdf) (AnalyticDB) trains a classifier for queries that overload memory and reports a precision of 0.81 and a recall of 0.88.

**What a fixed share costs.** Two groupings at once with half the memory each took 11.3 s, one after the other with all of it 13.6 s, so sharing is fine for work that spills well. The join above took 5 times as long with half the memory.

**For iceblood:** keep the observed peak per query text in the server. Admit while the sum of the remembered peaks fits, with today's share for a text not seen before. Let a query pass its share while the total is free, and ask the largest one to spill at a soft limit. Our queries run in processes of their own, so the total has to live in shared memory.

## Rows rechecked

| Row | Finding |
|---|---|
| R8, read ahead under a budget | "Built" was too generous. A fixed 512 MB is half of a 1 GB limit and isn't counted toward it |
| R10, concurrency | A fixed 256 connections is too many for slow links. Request concurrency is being made adaptive separately |
| S3, merge by piece | As described. 64 pieces don't grow, DuckDB's go to 256 |
| S7, one budget | Partly, as described. Workers compare their own share, never a total, so what isn't counted comes on top |
| S9, count(distinct) | Works past memory, but keeps up to one copy per worker and branch, and cuts by group first |

## Limits

- The measurements are single runs or best of two on one Linux machine with 4 cores, on synthetic data, and the prototypes hold no aggregate states. Scaling to more cores and macOS weren't measured. The macOS behaviour is from source, for released versions of libmalloc and xnu; which of them a given macOS has wasn't checked.
- Whether xzone's reclaimable pages count in `phys_footprint` was read from ledger code, not observed.
- Photon and Umbra are closed source, so theirs comes from papers. Snowflake publishes no source either and isn't covered.
- Joins, sorts and windows past memory are in the [spilling rows](../research.md#spilling-to-disk), checked earlier.
