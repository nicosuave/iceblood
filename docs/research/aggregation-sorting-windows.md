# Aggregation, sorting, window functions and sketches in other engines

As of 24 December 2026. How DuckDB, ClickHouse, Velox, DataFusion, Polars, StarRocks and Snowflake group, sort, evaluate window functions and approximate aggregates, and what iceblood lacks for remote Iceberg tables. Status per technique is in [research.md](../research.md#aggregation-sorting-and-windows). Memory accounting, spilling and `count(distinct)` sets are in [memory.md](memory.md).

**In short**

- **File bounds and partition values drive nothing above the scan.** DuckDB, ClickHouse, DataFusion and StarRocks split `GROUP BY`, `ORDER BY` and windows by partition or by value range before any row is hashed or sorted. Iceberg gives the same information per file, without opening it. Iceblood uses it to prune files and discovers disjoint key ranges only in the merge, once every group is in memory.
- **`GROUP BY k ORDER BY count(*) DESC LIMIT n` finalizes every group.** ClickHouse selects the top n per merge partition and skips groups that can't qualify.
- **Our policy for skipping hash table lookups is DuckDB 2.0's.** DuckDB replaced it: one unrepresentative fill no longer disables pre-aggregation for a million rows.
- **ClickHouse's frozen tables (L6) are now its default**, and were reworked in every release since 26.8.
- **Windows sort once per distinct `(PARTITION BY, ORDER BY)` pair**, even where one order is a prefix of the other, and evaluate a large partition's running aggregates on one core.

Contents: [Ranking](#ranking) · [Partition-wise and range-wise execution](#partition-wise-and-range-wise-execution) · [Hash aggregation](#hash-aggregation) · [Aggregate rewrites](#aggregate-rewrites) · [Sorting and top-N](#sorting-and-top-n) · [Window functions](#window-functions) · [Sketches](#sketches) · [Built rows rechecked](#built-rows-rechecked) · [Set aside](#set-aside) · [Limits](#limits)

**How to read it.** Mechanisms and constants marked *read* were read in the source at the commits below. Others come from pull request descriptions, changelogs or papers. All speedups are the authors' own, on their hardware. What iceblood does was read in its code at 03d047e. **Nothing was built or measured here**, so the ranking is a judgement.

| Project | Commit | Date |
|---|---|---|
| DuckDB | `5b661ff8e6` | 23 December 2026 |
| ClickHouse | `21b2b28047` | 24 December 2026 |
| Velox | `26ce8ec63c` | 23 December 2026 |
| DataFusion | `536bc4a6de` | 24 December 2026 |
| Polars | `c03d504a46` | 23 December 2026 |
| StarRocks | `eb49c8d252` | 24 December 2026 |
| Blood (standard library) | `0d14d96eec` | 23 December 2026 |

## Ranking

By expected gain on remote Iceberg tables. Where the network dominates, only the techniques that avoid reads or cut peak memory matter much. The others count for cached data and high-cardinality groupings.

| | Row | Technique | Gain | Effort | No gain when |
|---:|---|---|---|---|---|
| 1 | Y1 | [Partition-wise and range-wise aggregation, sort and windows](#partition-wise-and-range-wise-execution) | Peak memory falls to the largest range, the merge disappears, first rows arrive early | Large | Keys unrelated to partitioning or file order; one range holds most rows |
| 2 | Y2 | [`MIN`, `MAX` and `COUNT` from metadata for files and row groups that a filter fully covers](#aggregates-from-metadata-under-a-filter) | Reads only the boundary files of a range filter | Medium | Deletes, truncated bounds, other aggregates that read the same columns |
| 3 | Y3 | [Top-N per merge partition for `ORDER BY aggregate LIMIT n`](#top-n-over-aggregates) | ClickHouse: 1.15x to 1.4x geometric mean, less peak memory | Small for the selection, medium for skipping the merge | Few groups; `HAVING` or windows in between |
| 4 | Y4 | [Drop or reduce the sort for sorted files](#sorted-files) (extends L5) | `ORDER BY` streams instead of materializing | Medium | Overlapping files; unsorted writers |
| 5 | Y5 | [Lookup skipping with history and a shorter retry](#skipping-lookups) | DuckDB: TPC-DS Q67 at SF100 -6% | Small | Uniform key distribution |
| 6 | Y6 | [Frozen tables with staged misses](#frozen-tables) (extends L6) | ClickHouse 26.11: 1.47x at 16 threads, 1.62x at 64, up to 2.9x | Large | Few cores; keys that all fit one table |
| 7 | Y7 | [One sort for compatible windows](#shared-sorts) | One sort less per compatible window | Medium | A single window |
| 8 | Y8 | [Top-N for unpartitioned rank filters](#rank-filters) | n rows kept instead of all | Small | No filter on the rank |
| 9 | Y9 | [Parallel evaluation inside one partition](#large-partitions) | Up to the number of cores | Medium | Many small partitions |
| 10 | Y10 | [Redundant grouping removed](#aggregate-rewrites) | A hash aggregation, or keys of it | Small | Hand-written SQL without redundancy |
| 11 | Y11 | [String sort keys ranked on every core](#string-keys) | The serial part of a sort by text | Small to medium | Few distinct strings |
| 12 | Y12 | [Galloping search for `RANGE` frame bounds](#range-frames) | Velox: 2.2x to 16x on `first_value` | Small | Other frames |
| 13 | Y13 | [Sketches fed per dictionary entry and per batch](#sketches) | ClickHouse: up to 14x with few distinct values | Small | Plain-encoded, distinct values |
| 14 | Y14 | [Accumulators prefetched, or probes interleaved](#cache-misses-in-large-tables) | Velox: Q18 -6.8% | Small, needs prefetch from Blood | Tables that fit the cache |
| 15 | Y15 | [`approx_count_distinct` from Puffin theta sketches](#sketches) | No data read | Small | Filters; stale statistics |

## Partition-wise and range-wise execution

If two inputs can't share a grouping key, their groups never need to be merged, and each result can be emitted and freed on its own. The same holds for windows partitioned by that key and for sort ranges.

| Engine | How disjoint inputs are found | Applies to | Safeguards |
|---|---|---|---|
| DuckDB `PartitionedExecution` (*read*, `src/optimizer/partitioned_execution.cpp`) | Row-group minimum and maximum of up to 3 key columns are swept in order. The plan becomes a `UNION ALL` of copies, each with a range filter | `GROUP BY`, `ORDER BY` (first key only), windows whose calls have equivalent partitions | Estimated result of at least 4,194,304 rows; 32 row groups per thread per range; overlap of at most 10%, with a look-ahead of half a range for a better cut; no nulls in the column; single grouping set; only projections and filters above the scan |
| ClickHouse `allow_aggregate_partitions_independently`, on by default since 26.7 (*read*, `useDataParallelAggregation.cpp`). Also for windows, `DISTINCT` and `IN` sets since 26.8 | The partition expression is a deterministic function of the key columns, seen through injective functions | Aggregation, `DISTINCT`, `LIMIT BY`, window sorts | At most 128 partitions; none much larger than the rest; not with `max_rows_to_group_by`; an exploded array element isn't a key of the row |
| DataFusion [#26449](https://github.com/apache/datafusion/pull/26449), [#26835](https://github.com/apache/datafusion/pull/26835) | Range partitioning reused through `date_trunc` and `date_bin` if every split point falls on a bin boundary | Aggregation | Any evaluation error keeps the shuffle; month strides and explicit origins excluded |
| StarRocks [#82928](https://github.com/StarRocks/starrocks/pull/82928) | Range-colocated tablets | Aggregation, group by group | Plan validator falls back |
| Polars [#28444](https://github.com/pola-rs/polars/pull/28444) | Hive partition keys | Aggregation | |

**For Iceberg.** Manifests already hold what these engines derive from their own storage:

- **Identity partition values** are exact. With `GROUP BY day, x` on a table partitioned by `day`, no group spans two partitions.
- **Transforms** work in one direction: if the grouping keys determine the partition value, equal keys share a partition. `GROUP BY user_id` on `bucket(16, user_id)`, or `GROUP BY ts` on `day(ts)`, qualify. `GROUP BY month(ts)` on `day(ts)` doesn't, but month boundaries are range cuts, as in DataFusion.
- **Column bounds** give range cuts for tables that are only sorted or time-ordered. Bounds are conservative, so truncated and loose ones are safe here: they widen a range but never exclude a value.

**Proposed execution (ours, not in any engine above).** DuckDB's union of plan copies would open boundary files twice. A scan can instead take files in the order of their lower bound of the key and keep a watermark, the smallest lower bound among files not yet finished. Every group below the watermark is final. It can be emitted, or cut by a `LIMIT`, and its memory released. The same watermark closes window partitions and sort ranges.

**Safeguards needed here.**

1. Files of older partition specs are placed by bounds or go to a common range that is merged normally.
2. Null keys, missing bounds and NaN go to the common range too. DuckDB rejects the column instead.
3. The scan order must not reduce the number of requests in flight. Ranges need several files each, and read-ahead must cross range boundaries, or the link idles at every boundary.
4. Grouping sets qualify only if every set contains the key.
5. Skewed partitions need the ordinary parallel merge inside the range.

Iceblood's `Zones` (L9) skips the merge for disjoint key ranges, but finds them after the scan and only among the first four keys. It saves CPU time in the merge, not memory during the scan.

## Hash aggregation

### Skipping lookups

Where few keys repeat, appending rows without a lookup and leaving duplicates to the merge is cheaper. Iceblood copied DuckDB 2.0's rule (L14). [DuckDB #29004](https://github.com/duckdb/duckdb/pull/29004) replaced it (*read*, `radix_ht_adaptivity.cpp`):

| | Iceblood `Worker.set_aside` | DuckDB main |
|---|---|---|
| Evidence | The last fill removed under 5% of its rows | The last fill **and** a decayed history did, the history being halved once it holds 131,072 rows |
| Earliest | The first full table | After 1,048,576 input rows |
| Retry after | 1,048,576 rows | An eighth of the materialized rows, between 131,072 and 1,048,576 |
| Largest table that may skip | Any | A fill of at most 1,048,576 rows, so that a retry isn't delayed by the table's size |
| Growing | Considered first, at 8 times the table's bytes | Considered first, at 1 time the table's bytes, counting arena bytes that can't spill |
| Two threads or fewer | Same policy | Neither skips nor abandons: the table grows |

One fill over a stretch of unique keys therefore costs us a million rows without pre-aggregation in that worker. Files clustered differently make that likely. The authors report Q67 at SF100 with 8 GB going from 18.31 to 17.14 s. [#29232](https://github.com/duckdb/duckdb/pull/29232) then made tables grow earlier: Q22 and Q86 at SF500 gained 18% and 15%, Q39 and Q57 lost 3%. An earlier trial here found that always looking up is 10% to 34% slower, which the new rule doesn't contradict.

### Frozen tables

ClickHouse's adaptive aggregator (*read*, `src/Interpreters/AdaptiveAggregation/`), on by default since 26.8:

1. Each thread aggregates into its own table until it holds 16,384 keys or 4 MiB of cells, then freezes it.
2. Rows with a known key keep updating it. A miss is appended as a record to one of 256 hash buckets and is aggregated once, by the merge.
3. Misses of a key that arrive close together are combined in the buffer's tail. A gate closes these tail lookups when too few combine and samples closed partitions to reopen them.
4. A thread thaws when the staged bytes wasted per distinct key exceed a bound. If half of the frozen threads thaw, later runs of the query start thawed.
5. Rows with wide keys or arguments fall back, since staging copies them.

We drop a full table and start again (`set_aside`), so a frequent key is stored once per table and merged as often. Frozen tables keep frequent keys in cache and store rare keys once. Polars arrives at the same split with a fixed-size hot table (*read*, `fixed_index_table.rs`): two candidate slots per key, and an entry is evicted only on a second miss, its partial state going to the cold partitions. That adapts to changing keys, which a frozen table doesn't.

Of the two, eviction fits Iceberg better, as each file or row group may bring its own frequent keys. The clusters that `has_runs` and `append_rising` serve must keep their paths.

### Dictionary-encoded keys

DataFusion [#26826](https://github.com/apache/datafusion/pull/26826) caches a map from dictionary code to group while the same dictionary arrives, and falls back for new codes (1.3 times faster on dictionary-only input). DuckDB [#22813](https://github.com/duckdb/duckdb/pull/22813) resolves only codes seen. ClickHouse [#128149](https://github.com/ClickHouse/ClickHouse/pull/128149) reports 2.5 times for one low-cardinality key with `count`. Iceblood tried grouping by codes with no gain, since its strings already are numbers in a worker's dictionary. That leaves one lookup per row in a direct table. **Not proposed again** for one key. For several keys, a cached tuple of codes (ClickHouse [#121998](https://github.com/ClickHouse/ClickHouse/pull/121998)) remains untested.

### Few groups

DuckDB [#22230](https://github.com/duckdb/duckdb/pull/22230) sorts a batch's selection by group when it has at most 256 groups and sums each run in registers, about 2 times faster on TPC-H Q1. Iceblood has columnar states and four-way accumulators for up to 64 groups in integer sums and counts, which removes most of that cost. `DOUBLE` sums, `MIN` and `MAX` still go row by row through the group number (`add_reals`, `keep_least`). Splitting `DOUBLE` sums changes the last digits, as different thread counts already do.

### Cache misses in large tables

Velox [#19739](https://github.com/facebookincubator/velox/pull/19739) prefetches the accumulator as soon as the probe has a candidate, for rows of 64 bytes or more: TPC-H SF300 Q18 -6.8% and Q17 -5.3% on Intel. DuckDB [#29593](https://github.com/duckdb/duckdb/pull/29593) interleaves probes: Q18 at SF100 -16.5% on one thread. Iceblood reads the first slots of a batch before comparing (`first_guess`), which overlaps those misses, but not the misses on states. States are columnar here, so each aggregate has its own miss. ClickHouse [#131315](https://github.com/ClickHouse/ClickHouse/pull/131315) removed prefetching from a merge where it didn't help: measure per loop.

### Grouping sets

`merge_sets` (L7) derives each set from the smallest one that contains it, as DuckDB [#23287](https://github.com/duckdb/duckdb/pull/23287) and StarRocks [#81525](https://github.com/StarRocks/starrocks/pull/81525) now do. DuckDB excludes aggregates with a lossy merge ([#29003](https://github.com/duckdb/duckdb/pull/29003), `approx_top_k`). Ours cascades HyperLogLog, whose merge loses nothing, and KLL, whose error bound holds under merging. A new sketch without a mergeable bound has to be excluded.

## Aggregate rewrites

### Aggregates from metadata under a filter

DuckDB [#21831](https://github.com/duckdb/duckdb/pull/21831) (*read*, `propagate_aggregate.cpp`) sorts row groups into three classes by the filter: rejected, fully covered, and undecided. `MIN`, `MAX` and `COUNT(*)` take covered row groups from statistics, scan only the undecided ones and combine both. The authors report 14 to 0.6 ms on TPC-H SF10.

Iceblood answers `COUNT` that way per file (M1, M2). It computes `MIN` and `MAX` as a top-1 scan (M3), for at most two columns and never with keys. ClickHouse [#124583](https://github.com/ClickHouse/ClickHouse/pull/124583) uses manifest bounds, without a filter only, and warns that loose bounds would be returned as results.

**For Iceberg**, one scan can serve all three: a partial row from the metadata of each covered file or row group, and a scan of the rest. With `GROUP BY` on identity partition columns, covered files give partial rows per partition.

**Safeguards:** no delete may reach the file; Iceberg has no exactness flag for bounds, so manifest bounds only order the candidates; the footer's `is_max_value_exact` and `is_min_value_exact` allow an answer at the cost of one footer read; no `DOUBLE`, because of NaN and signed zeros; null counts must cover the filter column; evaluation must not be able to raise an error (DuckDB's `CanThrow`).

### Top-N over aggregates

For `GROUP BY k ORDER BY count(*) DESC LIMIT n`, iceblood merges all pieces, finalizes and concatenates every column of every group (`finish_groups`), and then runs a top-N. ClickHouse has three stages (*read*, `aggregationBucketTopK.cpp`, `AdaptiveTopKThreshold.h`):

1. **Selection per partition.** A group is in exactly one hash partition, so a group outside its partition's best n can't be in the global top n. Only n groups per partition are finalized. Any aggregate with an ordered result qualifies.
2. **Shared threshold.** Merge threads share the worst of the best n ranks found so far and drop groups below it before output.
3. **Threshold merge.** For `count`, unsigned `sum`, `uniqExact`, `max` descending and `min` ascending, partial states bound the final value, and groups that can't reach the threshold aren't merged.

An ascending `count` stops as soon as n groups of count 1 are found.

**Safeguards in the source:** not with `HAVING`, window functions, `LIMIT BY`, `WITH TOTALS` or `WITH TIES` in between; not when the total number of groups is asked for; no floating point for the threshold merge; ascending order excluded from it, since partial sums bound from below only; for limits above 50 only partitions with 64 times more groups than the limit. Skipped groups aren't finalized, so an overflow in one of them no longer fails the query. Our tests compare errors, so that needs a decision.

The first stage is small: it belongs in `Context.share`, which sees one merged piece at a time. Late columns of the winners can stay as they are.

### Redundant grouping

| Rewrite | Source | Safeguard | Iceblood |
|---|---|---|---|
| `DISTINCT` over input that is already distinct on those columns | DuckDB [#28792](https://github.com/duckdb/duckdb/pull/28792) (*read*) | Proof from plan structure only, never from statistics. Iceberg's identifier fields aren't enforced, so they prove nothing | Only `DISTINCT` directly under `DISTINCT` (`repeated`) |
| Keys computed from another key (`GROUP BY x, x + 1`) recomputed above | DuckDB [#22294](https://github.com/duckdb/duckdb/pull/22294), ClickHouse [#140151](https://github.com/ClickHouse/ClickHouse/pull/140151) | Base key must be a plain column; no volatile functions | Not found |
| Keys equal through a join predicate | DuckDB [#29267](https://github.com/duckdb/duckdb/pull/29267) | Inner joins | Partly: keys of one build row become one number (`group_rows`) |
| `SUM(x + c)` as `SUM(x) + c * COUNT(x)` | DuckDB [#28889](https://github.com/duckdb/duckdb/pull/28889), ClickHouse [#125011](https://github.com/ClickHouse/ClickHouse/pull/125011) | Integers; overflow behavior must stay | Built, `engine/linear_sums.blood`; `AVG`, `SUM` and `COUNT` of one argument already share a state |
| Self-join on inequality as `MIN(x) <> MAX(x)` | DuckDB [#28259](https://github.com/duckdb/duckdb/pull/28259), TPC-DS Q95 at SF3 45 to 17 ms | Semi join only | Not found |
| `EXCEPT ALL` and `INTERSECT ALL` as one aggregation over `UNION ALL` | DuckDB [#28873](https://github.com/duckdb/duckdb/pull/28873) | Nulls equal | One core today (L8) |

## Sorting and top-N

### Sorted files

DataFusion drops a sort when files are sorted and their ranges don't overlap ([#27982](https://github.com/apache/datafusion/pull/27982), [#27987](https://github.com/apache/datafusion/pull/27987)), including reversed scans. ClickHouse [#137664](https://github.com/ClickHouse/ClickHouse/pull/137664) aggregates disjoint ranges of the sort key in parallel, up to 6.5 times faster on 16 threads. Its read in order opens files only when the merge reaches their lower bound (`read_in_order_use_virtual_row`).

In Iceberg, `sort_order_id` in the manifest names the order a writer claims for a file. Three points matter:

- The order applies within a file, not between files. Bounds decide the latter.
- Writers may set it wrongly or leave it out. Checking adjacent keys while reading costs little and allows a fallback to a normal sort, which a plan that trusts the field doesn't have.
- `sorting_columns` in the Parquet footer is a second hint, per row group.

A bounded number of overlapping files needs a k-way merge. Reading many files in step limits read-ahead per file, so this pays off when each file's row groups are large compared with the bandwidth-delay product, or when a `LIMIT` ends the read. For a full sort over a fast link, range-wise sorting (Y1) needs no order inside the files and keeps requests parallel. It should come first.

Iceblood sorts materialized input always. `std.slice.sort_u64` returns after one pass on sorted input (*read*), but before that rows are ranked, sampled, scattered into ranges and copied. Velox [#20787](https://github.com/facebookincubator/velox/pull/20787) checks first: 10 sampled rows, then all neighbors. A million ties fell from 343 to 21 ms; the worst case, disorder in the last row, cost 6 ms more.

### String keys

`text_ranks` sorts all distinct strings of a key by comparison on one core. DuckDB sorts normalized prefixes of the key in parallel and compares full strings only on ties ([write-up](https://duckdb.org/2025/09/24/sorting-again)). Splitting our distinct strings into ranges by a sample, as `sort_marks` does with rows, would use every core without another format. An 8-byte big-endian prefix as first comparison avoids most pointer dereferences.

### Skew

`sort_marks` splits by the first packed word, so rows that share it land in one range and one worker. DuckDB's merge path splits merged runs at exact positions regardless of duplicates. For us, a heavy first word needs a split by the following word, as S5 does on disk.

### Top-N

L2 to L4 match the sources. Changes since they were written:

- ClickHouse [#128290](https://github.com/ClickHouse/ClickHouse/pull/128290) prunes row groups by dictionary when the minimum is useless, as with many empty strings and a `<> ''` filter (ClickBench Q26 -11%).
- ClickHouse [#124808](https://github.com/ClickHouse/ClickHouse/pull/124808) remembers, per snapshot, row groups that held no result of a top-N, keyed by filter, order and limit. It extends P15.
- Snowflake (closed source) shares the heap of a [top-N aggregation](https://www.snowflake.com/en/engineering-blog/optimizing-top-k-aggregation-snowflake) with the scan when the order is by a grouping key, which is our L24. It passes the limit through projections and outer joins. Ours requires a single scan below the grouping.

## Window functions

### Shared sorts

`Context.window` in `pkg/exec/window.blood` makes one sorted order per distinct pair of `PARTITION BY` and `ORDER BY`. DuckDB (*read*, `window_fusion.cpp`) fuses windows with the same partitioning when each ordering is a prefix of the longest. [Cao et al. (VLDB 2012)](https://www.vldb.org/pvldb/vol5/p1244_yucao_vldb2012.pdf) cover more: a set of partition columns can be sorted in any order, so `PARTITION BY a` and `PARTITION BY b, a` share the order `a, b`.

**Safeguards:** peers must be computed per window, by its own keys, not by the shared order. `ROW_NUMBER`, `FIRST_VALUE` and `ROWS` frames over ties may pick other rows than before, which SQL allows and our comparison with DuckDB must tolerate. Partition column order is free, `ORDER BY` column order, direction and null placement are not. A shared limit may only drop rows that no fused window needs.

### Rank filters

`row_number() <= n` prunes per worker when there is a partition, n is at most 16, and neither the partition nor the first key is text (`ranked_by`). Without `PARTITION BY`, all rows are kept and sorted, though columns that only the result needs can be read late (`ranked_late`). DuckDB [#29107](https://github.com/duckdb/duckdb/pull/29107) uses a heap for that case, unless the heap would be too large. DataFusion turned its window top-N on by default ([#27197](https://github.com/apache/datafusion/pull/27197), 1.7 to 7.9 times faster) and includes `DENSE_RANK`. Velox abandons partial `TopNRowNumber` where it removes little, now without partition keys too ([#19003](https://github.com/facebookincubator/velox/pull/19003)).

The unpartitioned case is an ordinary top-N with the rank computed on the result. It gets the scan's bar (L2) for free, so it also saves reads. `RANK` has to keep ties of the n-th row.

### Partition-wise windows

ClickHouse 26.8 sorts and evaluates each table partition in its own stream if the partition expression is a function of the `PARTITION BY` columns. That is Y1. It also bounds memory, since only the partitions in progress are held.

### Large partitions

A partition is evaluated by one worker (L11), so `sum(x) OVER (ORDER BY t)` is serial after the sort. Polars [#31062](https://github.com/pola-rs/polars/pull/31062) parallelizes cumulative aggregates. The textbook form has two passes: each worker aggregates its stretch, a prefix pass combines the totals, and each worker then computes running values from its starting value. It applies to `SUM`, `COUNT`, `MIN`, `MAX`, `ROW_NUMBER`, `RANK` and `DENSE_RANK`. `DOUBLE` sums change in the last digits, so results would depend on the number of workers.

### RANGE frames

`near_places` does a binary search over the partition for each row. Bounds of consecutive rows are close, so Velox [#20452](https://github.com/facebookincubator/velox/pull/20452) starts from the previous bound and doubles the step: 221 to 62 ms for a million unique keys, 971 to 59 ms with 100 rows a key. In the second case the old code also scanned duplicates linearly, which ours doesn't, so expect the first ratio.

### Sliding aggregates

ClickHouse 26.12 merges partial states for sliding frames of 1,000 rows or more. Our segment trees (L25) already cover this. [Window Function Optimization](https://arxiv.org/abs/2608.06043) adds analysis of empty and single-row frames, which need no window at all, and co-evaluation, which filters by a window's result while it is computed (up to 40.7 times faster by the authors' account). K5 tracks it.

## Sketches

| Technique | Source | Iceblood |
|---|---|---|
| Each dictionary entry of a batch added once | ClickHouse [#127940](https://github.com/ClickHouse/ClickHouse/pull/127940), up to 14 times faster | One add per row (`State.draw`) |
| Constant-time path once registers are in use | StarRocks [#87261](https://github.com/StarRocks/starrocks/pull/87261) | One branch per add between the exact and the register form |
| Quantiles ingested per batch | Polars [#30516](https://github.com/pola-rs/polars/pull/30516) | Per value |
| Exact quantiles by parallel selection, not a sort | Polars [#30570](https://github.com/pola-rs/polars/pull/30570) | Compare with how `quantile_cont` over one group sorts |
| [ExaLogLog](https://arxiv.org/abs/2402.13726) and [UltraLogLog](https://www.vldb.org/pvldb/vol17/p1655-ertl.pdf), smaller at equal error | Papers | 4,096 registers of a byte, 1.6% error |

**Theta sketches in Puffin.** `approx_count_distinct(c)` without a filter can be answered from the `apache-datasketches-theta-v1` blob that Spark, Trino and `compute_table_stats` write. Conditions: the statistics belong to the snapshot read, or only appends came after it and those files are scanned into the same sketch. A theta sketch can't absorb deletes. The result differs from a HyperLogLog's within the error of both, so repeated queries may change slightly when statistics appear.

**Sketch type.** ExaLogLog and UltraLogLog save space in stored sketches or with very many groups. A state of at most 4 KB, exact to 512 values, isn't our bottleneck, and neither format is an Iceberg blob type. Not proposed.

## Built rows rechecked

| Row | Finding |
|---|---|
| L6 | The source moved on: default since 26.8, with combined misses, a thaw rule, top-N pruning and a byte limit. The row described the first version |
| L7 | Current. Sketch merges are safe |
| L9 | Works after the scan only. See Y1 |
| L11 | Current. One worker per partition remains the gap (Y9) |
| L13 | DuckDB and DataFusion now also cover unpartitioned windows and `DENSE_RANK` (Y8) |
| L14 | Outdated: DuckDB changed the rule (Y5) |
| L24 | Current, narrower than Snowflake's, which passes joins |
| L25 | Current; bounds of `RANGE` frames are found the slow way (Y12) |
| L27 | Current. ClickHouse also parallelizes over disjoint key ranges, which workers here do by scanning different files |
| M3 | DuckDB combines statistics and a scan under a filter (Y2) |

## Set aside

| Technique | Why |
|---|---|
| [Global hash tables](https://www.vldb.org/pvldb/vol19/p523-marcus.pdf) instead of partitioned ones | Covered in [academic.md](academic.md) |
| Sorting by offset-value codes | Helps merges of many runs with long keys. We split by range and don't merge runs |
| [Linear-chained tables](https://www.vldb.org/cidrdb/papers/2025/p21-gro.pdf) | Aimed at joins with duplicates; groups are unique in a table |
| Compiling comparators and aggregates | See [jit.md](jit.md) |
| Prefix-based inline keys tuned as in DuckDB [#27477](https://github.com/duckdb/duckdb/pull/27477) | We sort numbers, not byte strings |

## Limits

- No benchmark was run. Before building, check the share of time: operators took about a quarter of TPC-DS CPU time in earlier profiles, and remote queries are often bound by the network.
- **Open pull requests are missing.** GitHub's search pages refuse automated readers, so this covers merged changes only, from 20 December 2025 on. For ClickHouse that means the changelog of 26.5 to 26.12 and the current source.
- Snowflake, Photon, BigQuery and Redshift are closed source. Only Snowflake's engineering post was used, and its claims can't be checked. Trino is covered with those engines, not here.
- For Polars and StarRocks, most rows rest on pull request titles and selected files.
- "Not found" means that a search of iceblood's planner and executor found no such rule, not that every path was traced.
