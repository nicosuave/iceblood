# StarRocks and PhoenixAI: techniques for iceblood

*Written on 23 December 2026 and kept as written, apart from links and who it addresses. What iceblood does about each technique today is in [the list](../research.md).*

StarRocks’ best ideas for this project are in Iceberg planning: using more predicates and join results to avoid opening files, and keeping file statistics cheap enough to use every time. The public pull requests from October to December 2026 explain most of it in detail.

All timings are StarRocks authors’ own. None has been reproduced here. This list leaves out what the [ClickHouse survey](clickhouse.md) already covers, except where noted.

## The proprietary engine

**The closest match is the PhoenixAI database kernel, versions 26.2 and 26.3. No product sold as a separate “Iceberg engine” turned up.** CelerData, the company behind StarRocks, [renamed itself PhoenixAI](https://www.phoenixdata.ai/newsroom/press-release-relaunch-may-2026) in May 2026. It is probably the engine this survey was asked about.

- **It has its own version line.** Its kernel shared version numbers with StarRocks until 4.1. What would have been 4.2 became 26.2, and the company says the two [can no longer be compared](https://docs.phoenixdata.ai/Cloud/4.0/maturity/release_model/). 26.2.0 came out on September 21 and [26.3.0 on November 29](https://docs.phoenixdata.ai/Cloud/releasenotes/kernel_release/version_26_3/). The docs label both Preview.
- **Most of its documented Iceberg speedups are also in open source.** The 26.3.1 notes list file skipping by runtime filter, a shared planning pool, cached manifests and v4 reads. [StarRocks 4.2.1](https://github.com/StarRocks/starrocks/blob/main/docs/en/release_notes/release-4.2.md) lists the same work with pull requests.
- **Three documented features are missing from open source, and one matters to a scanner: reading v3 deletion vectors.** PhoenixAI reads and writes them ([26.2 notes](https://docs.phoenixdata.ai/Cloud/4.0/releasenotes/kernel_release/version_26_2/)). Open-source StarRocks [fails the query](https://github.com/StarRocks/starrocks/blob/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c/fe/fe-core/src/main/java/com/starrocks/connector/iceberg/IcebergConnectorScanRangeSource.java#L382) when a file has one, as of December 23. The other two are `UPDATE` and `MERGE INTO` on v3 tables, and scheduled Iceberg maintenance.
- **Its own launch talk presents Iceberg as updates and upkeep, not scan speed.** The [October 15 webinar](https://www.youtube.com/watch?v=7t6_lEjSSpQ&t=1372s) covers row-level changes, deletion vectors, shredded VARIANT and automatic maintenance. It gives no Iceberg timings, and says many features will reach StarRocks later.
- **It publishes no Iceberg benchmark that I found**, and no description of closed scan internals. Its [lakehouse page](https://www.phoenixdata.ai/solutions/data-lakehouse) quotes customer results only.

Alibaba Cloud’s Stella, a separate StarRocks-compatible kernel, is the other candidate. Its [2.2.0 announcement](https://juejin.cn/post/7665366339243655202) covers Paimon tables and search, not Iceberg scanning.

## Take these first

The order is my judgement for a remote, Iceberg-native scanner. Gains are the authors’ best relevant case, not an average.

| # | Technique | Measured effect | Status |
| --- | --- | --- | --- |
| 1 | Turn predicates on functions, such as `date_trunc('month', d) = …`, into column ranges, then prune files, row groups and pages with them | `to_date(ts)` on daily partitions: 2,406 files planned → 1 | Merged, [#82048](https://github.com/StarRocks/starrocks/pull/82048), [#82628](https://github.com/StarRocks/starrocks/pull/82628) |
| 2 | Cache manifest statistics column by column, storing a value once when every file shares it | About 25 bytes per column per file, down from about 500. One warm query plans 7 files instead of 2,406 | Merged, [#82139](https://github.com/StarRocks/starrocks/pull/82139) |
| 3 | Feed finished join filters back into file planning, so excluded files never become scan tasks | 3.6M files: 77.7 → 29.0 s | Merged, [#85145](https://github.com/StarRocks/starrocks/pull/85145) |
| 4 | Apply join filters to equality-delete files too, by partition | 1.88x with 10% of rows deleted; date-filtered queries 4.6–6.2x | Merged, [#81437](https://github.com/StarRocks/starrocks/pull/81437) |
| 5 | Fetch a column only when some row reaches the predicate branch that needs it | No timing in the pull request | Merged, [#74886](https://github.com/StarRocks/starrocks/pull/74886) |
| 6 | Merge adjacent small row groups into one task, up to 4 MB | 124,070 small files: 3.89 → 1.48 s | Merged, [#85114](https://github.com/StarRocks/starrocks/pull/85114) |
| 7 | Prefetch footers using only spare I/O slots, at the lowest priority | Cold scan of about 1,200 files: 2.32 → 1.55 s | Open, [#74239](https://github.com/StarRocks/starrocks/pull/74239) |
| 8 | Reuse the built delete index across queries on the same delete manifests | Building it was part of about 80% of planner CPU under concurrency; no timing after | Merged, [#81796](https://github.com/StarRocks/starrocks/pull/81796) |
| 9 | Estimate rows from a per-partition summary built in the background | No timing in the pull request | Merged December 21, [#87640](https://github.com/StarRocks/starrocks/pull/87640) |
| 10 | Filter cached manifests on their own CPU pool, away from manifest reads | Light query under heavy load: median 1,093 → 313 ms | Merged, [#85402](https://github.com/StarRocks/starrocks/pull/85402) |

## Remote Parquet scanning

- **Keep predicate and payload ranges in separate buffers when payload is often skipped.** If they are merged, reading the filter column also fetches the payload it was meant to avoid. StarRocks keeps [one counter per scan](https://github.com/StarRocks/starrocks/blob/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c/be/src/formats/parquet/read_range_planner.cpp): up when a finished row group needed its payload, down when it did not. It merges while the counter is zero or more. That is a cheap starting policy, but it begins by merging.
- **Handle OR predicates branch by branch.** In `(date in January AND discount > x) OR (date in March AND quantity < y)`, most batches need neither `discount` nor `quantity`. A column used only for filtering, and never reached, costs no I/O (#74886).
- **Test join filters on decoded keys before fetching payload.** Range pruning alone let 26.5M rows through in TPC-DS 1 TB Q27, where the native-table scan read about 701K. This is the reason given for the change, not its measured result ([#77467](https://github.com/StarRocks/starrocks/pull/77467)).
- **Test the join filter against manifest bounds before opening the file.** On a table clustered by join key, 2,190 of 2,920 ranges were skipped without a footer read ([#82491](https://github.com/StarRocks/starrocks/pull/82491)).
- **Do not merge row groups too far.** Raising the cap from 4 MB to 64 MB made a CPU-heavy scan take 1.93 s instead of 1.00 s, because each file then had one reader (#85114).
- **Delay payload past joins and top-K.** Carry a row address and fetch other columns at the end. This is [on by default in 4.2](https://github.com/StarRocks/starrocks/pull/70412). An open change replaces the v3 row ID with file plus position, which also works on v2 ([#67030](https://github.com/StarRocks/starrocks/pull/67030)). The design’s row identity already matches that.
- **Size memory admission by recent, large reads.** A lifetime average hardly moves when row groups suddenly get wider, so StarRocks switched to exponentially weighted estimates ([#81513](https://github.com/StarRocks/starrocks/pull/81513)).

### Decoding

These come from one pull request, [#81535](https://github.com/StarRocks/starrocks/pull/81535), aimed at TPC-DS 1 TB with data already cached.

- Decode nullable plain columns in batches and expand around NULLs: 67.5 → 10.2 µs per 64K INT32 values at 1% NULLs, and 1,001 → 9.4 µs at 50%.
- Turn one-bit definition levels straight into null flags. The old route through 16-bit integers was the largest scan cost outside Zstd.
- Guess 1 KB for a page header, not 16 KB. The larger guess copied about 78 GB over 102 queries.

### Not available for Iceberg yet

- The new remote I/O scheduler, with weights for queries, loads and prefetch, serves StarRocks’ [own table format](https://github.com/StarRocks/starrocks/pull/83084) only.
- Parallel fetching of merged ranges for external tables was proposed and [closed without merging](https://github.com/StarRocks/starrocks/pull/73303). In the current source, a scan task fetches each merged range only when a decoder first needs it, one at a time.

### Limits in the source to beat

These come from reading open-source StarRocks at [commit 8213fd2](https://github.com/StarRocks/starrocks/tree/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c). PhoenixAI’s closed kernel may differ. The improvements are my proposals and are untested.

| What StarRocks does | What to do instead |
| --- | --- |
| Fetches a task’s merged ranges one after another, on demand | Start all needed ranges at once, within a memory and request budget |
| Merges ranges across gaps of up to 1 MB, capped at 8 MB, whatever the store’s latency | Set the gap from measured latency and bandwidth |
| Reads the last 48 KB for every footer, and again if that is too small | Size the first read from file size and column count, and remember sizes per table |
| Finds a good filter order by trying ten random ones, costed by type width | Order by compressed bytes and measured selectivity |
| Adjusts parallel read tasks by one or two every 50 ms per scan operator, between 2 and 16. Slow storage can raise the count to 4 or 8 sooner | Start near the store’s known good level, then adjust |
| Decodes a string join key before testing the join filter | Test the dictionary once, then filter by code |

## Iceberg planning and deletes

### Predicates

- **Functions covered by #82048:** `year`, `to_date`, `date_trunc`, `date_format` with a prefix format, `datediff`, time arithmetic, and string prefixes through `left`, `substr` or `starts_with`.
- **Safety rule:** the derived range must contain every matching value, and the original predicate still runs on rows. It is never used under `NOT`.
- **It goes beyond Trino on some shapes.** `date_format(d, '%Y-%m')` plans 1 file where Trino plans 86.
- **Limits worth copying:** skip `IN` lists over 128 values, and reject text such as `'2024-3'` that does not sort like its date. If one `IN` value has no safe range, drop the whole derived filter ([source](https://github.com/StarRocks/starrocks/blob/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c/fe/fe-core/src/main/java/com/starrocks/sql/optimizer/rewrite/FunctionPreimage.java)).
- **Combine related filters.** `year(d) = 2024` and `month(d) = 3` together give one month. Neither does alone.

### Planning

- **Stream tasks as manifests are read.** StarRocks [stopped choosing distributed planning by default](https://github.com/StarRocks/starrocks/pull/73851), because it had to collect every result before starting any scan.
- **Plan a query’s tables at the same time.** With 16 Iceberg scans and no manifest cache, preparation fell from 554 to 90 ms (#85402).
- **Give each query its own lane for manifest reads.** With 32 heavy queries running, a light query’s median fell from about 1,190 to 338 ms ([#85611](https://github.com/StarRocks/starrocks/pull/85611)).
- **Never poll for planning results.** A fixed 10 ms sleep in Iceberg’s Java library cost most of the time on 2,040 cached manifests: 224 → 15 ms on 16 cores ([#81855](https://github.com/StarRocks/starrocks/pull/81855)).
- **Pick which statistics to cache.** Rank columns that have bounds first, up to a limit of 100 ([#82294](https://github.com/StarRocks/starrocks/pull/82294)).
- **Join feedback into planning (#3) is narrow today.** It covers only broadcast or replicated joins, sends only a minimum and maximum, and supports integers, dates, timestamps and strings up to 256 bytes ([source](https://github.com/StarRocks/starrocks/blob/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c/be/src/exec_primitive/runtime_filter/runtime_filter_helper.cpp)). Sending small key sets as well would prune scattered keys. A filter must hold every build key before it can drop a file.
- **Evaluate cached statistics in place.** StarRocks stores them as compact arrays (#2), but rebuilds a byte buffer for each bound it reads, to satisfy Iceberg’s Java interface ([source](https://github.com/StarRocks/starrocks/blob/8213fd2fd68f52ef86e1aaebb0e6e11e82cee22c/fe/fe-core/src/main/java/com/starrocks/connector/iceberg/ManifestColumnStats.java)). Blood can compare whole typed arrays directly.

### Statistics

- **Walking every file for an estimate did not last.** StarRocks added it, gave it a time budget, then replaced it on December 21 with the background partition summary (#87640). Until the summary exists, it counts from the manifest list. Start with that final design.
- **Subtract deletion vectors exactly.** Leave position and equality deletes in, so the count stays an upper bound (#87640).
- **Use a table’s stored distinct counts only when they are newer** than the engine’s own ([#87248](https://github.com/StarRocks/starrocks/pull/87248)).
- **Skewed tenant columns need histograms.** Rows divided by distinct values was up to about 1,000x too low for large tenants ([#87301](https://github.com/StarRocks/starrocks/pull/87301)).

### Deletes

- **Why #4 in the table is safe:** a delete in partition `v` only removes rows from `v`. If the join already rejects `v`, those deletes do not matter. It needs one identity-partitioned spec, and it does not apply when a limit sits in between (#81437).
- **The delete index can be shared only for position deletes and deletion vectors.** Equality deletes are pruned by the query’s own filter, so their index depends on the query (#81796).

### Answering from metadata, still open

- `COUNT(col)` from manifest null counts, decided file by file ([#79690](https://github.com/StarRocks/starrocks/pull/79690)).
- `SELECT DISTINCT` from dictionary pages alone. It trusts only files written by parquet-mr, because other writers can leave unused values in the dictionary ([#73745](https://github.com/StarRocks/starrocks/pull/73745)).
- Top-K file ordering by manifest bounds, which ClickHouse has already merged. StarRocks measured 1,948 → 749 ms on about 1,180 files ([#74911](https://github.com/StarRocks/starrocks/pull/74911)).

## Bugs to turn into tests

Each of these could return wrong rows or wrong row IDs in StarRocks. None is in the ClickHouse list.

| Trap | Safe rule | Fix |
| --- | --- | --- |
| A partition value is decoded with the table’s current spec | Decode with the spec the file was written under | [#81789](https://github.com/StarRocks/starrocks/pull/81789) |
| Min/max is answered from metadata while filtering on `k`, partitioned by `bucket(k)` | Allow it only if the filter column is constant within every file | [#84993](https://github.com/StarRocks/starrocks/pull/84993) |
| `GROUP BY` from metadata after the partition spec changed | Require identity partitioning in every spec, not just the current one | [#86339](https://github.com/StarRocks/starrocks/pull/86339) |
| A filter spans two partition columns, such as `p1 + p2 = 3` | Evaluate it before answering a count from metadata | [#86816](https://github.com/StarRocks/starrocks/pull/86816) |
| An equality delete removes the same key in other partitions | Match on partition too, unless the delete is unpartitioned | [#81139](https://github.com/StarRocks/starrocks/pull/81139) |
| Manifests are cached by path across a v2 to v3 upgrade | Include `first_row_id` in the cache key | [#83903](https://github.com/StarRocks/starrocks/pull/83903) |
| Old parquet-mr files report too few NULLs | Do not let `null_count` alone choose decoding or prune `IS NULL` | [#78329](https://github.com/StarRocks/starrocks/pull/78329) |
| One row group has no min/max for a column | Treat the whole file’s bounds as unknown | Open, [#86277](https://github.com/StarRocks/starrocks/pull/86277) |
| A local timestamp falls in a daylight-saving change | Use the earlier instant for lower bounds and the later one for upper bounds | [#82628](https://github.com/StarRocks/starrocks/pull/82628) |
| The scan and the join pick different parts of a partitioned filter | Share one routing function, and keep the row when unsure | [#77467](https://github.com/StarRocks/starrocks/pull/77467) |

## Changes to the design document

1. **Make file planning a stream that accepts filters while it runs.** The design applies join filters to queued reads. They should also stop files from becoming tasks.
2. **Add one step that turns predicates into column ranges**, shared by partition, file, row-group and page pruning. The design does not mention function predicates.
3. **Let join filters reach delete files**, with the safety conditions above.
4. **Specify the manifest cache layout:** typed columns per manifest, shared values stored once, long strings shortened safely, and a column limit.
5. **Separate the CPU pool for cached metadata from the I/O pool** for uncached manifests.

Items 1, 2 and 4 affect scanner interfaces, so they are cheapest to settle now.

## What was checked

- I read open-source StarRocks at commit 8213fd2 for techniques 1, 2, 3, 5, 8 and 9, plus range merging, footer reads, read concurrency and deletion vectors. Other technical claims, and all timings, come from pull request descriptions and release notes. I did not run anything.
- I read PhoenixAI’s 26.2 and 26.3 release notes and its main Iceberg catalog page directly. Other claims about it come from its website through a page summarizer. Its closed code cannot be inspected, so nothing here shows how its deletion vector reader works.
- I read the transcript of the Iceberg, versioning and late-materialization parts of the October 15 webinar, not the whole talk. I also searched for a named Iceberg engine in English and Chinese.
