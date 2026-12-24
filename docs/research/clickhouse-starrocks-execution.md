# ClickHouse and StarRocks execution, second pass

*Written on 24 December 2026. The first pass ([ClickHouse](clickhouse.md), [StarRocks](starrocks.md)) covered scans and Iceberg metadata. This one covers joins, aggregation, runtime filters, sorting, windows, strings, the planner and statistics, caches and full-text search. What iceblood does for each technique is in [the list](../research.md).*

Sources: ClickHouse at `b011316`, StarRocks at `eb49c8d`, iceblood at `7347d8d`, and pull requests from 24 December 2025 to 24 December 2026. **Every speedup below is the authors' own. None was reproduced.** "Open" marks a pull request that wasn't merged on the day of writing. [What was checked](#what-was-checked) says which claims were verified in source.

## Ranking

Ordered by expected gain on remote Iceberg tables: bytes and round trips avoided first, then CPU. The order is a judgement, not a measurement.

| # | Technique | Source | iceblood today | Why it ranks here |
|---|---|---|---|---|
| 1 | [Late materialization across joins, for every column type](#late-materialization-across-joins) | [CH 122682](https://github.com/ClickHouse/ClickHouse/pull/122682), [SR 69753](https://github.com/StarRocks/starrocks/pull/69753) | Across joins only if a waiting column is text or binary | Payload is read for the rows that survive the `LIMIT` instead of every row the scan keeps |
| 2 | [Top-N below the preserved side of an outer join](#top-n-below-outer-joins) | [CH 104268](https://github.com/ClickHouse/ClickHouse/pull/104268) | The scan gets no row count once a join is in the pipeline, so it can't derive a bar | At most `limit + offset` probe rows remain, and their keys prune the other side's scan |
| 3 | [Several key ranges for a large join key set](#several-ranges-for-large-key-sets) | [CH 117322](https://github.com/ClickHouse/ClickHouse/pull/117322) (open) | One range plus a Bloom filter past 65,536 scattered keys | One range over clustered keys prunes almost nothing. The authors go from 660 to 30 MiB with eight ranges |
| 4 | [Partial aggregates cached per data file](#partial-aggregates-per-data-file) | StarRocks query cache | Missing | A repeated dashboard query reads only new files. Data files are immutable, so invalidation is simpler than in StarRocks |
| 5 | [Condition cache per file and filter](#condition-cache) | [CH 122127](https://github.com/ClickHouse/ClickHouse/pull/122127), [CH 124808](https://github.com/ClickHouse/ClickHouse/pull/124808) | Missing (P15) | Skips pages and row groups that bounds can't rule out. Repeats only |
| 6 | [Early stop for `GROUP BY k LIMIT n` without `ORDER BY`](#group-by-with-a-limit-and-no-order) | [CH 104473](https://github.com/ClickHouse/ClickHouse/pull/104473), [CH 114690](https://github.com/ClickHouse/ClickHouse/pull/114690) | Reads the whole input | `SELECT DISTINCT k … LIMIT n` can end after the first pages |
| 7 | [Skew-aware estimates for partitions and frequent values](#statistics) | [SR 86178](https://github.com/StarRocks/starrocks/pull/86178), [SR 86300](https://github.com/StarRocks/starrocks/pull/86300), [SR 87301](https://github.com/StarRocks/starrocks/pull/87301), [SR 87365](https://github.com/StarRocks/starrocks/pull/87365) | No histograms or frequent values | A wrong join order loses the key filter on the largest scan |
| 8 | [Semi-join reduction below an aggregate, from an `OR` over outer joins](#aggregation-below-joins) | [SR 82518](https://github.com/StarRocks/starrocks/pull/82518) | Built (J27, `match_first`) | Compare the safeguards only |
| 9 | [Join keys through window partitions](#windows) | Ours, after [CH 110114](https://github.com/ClickHouse/ClickHouse/pull/110114) | Constant filters only | Prunes the scan below the window. Few queries have the shape |
| 10 | [Substring filter inside the Parquet decoder](#strings) | [CH 115848](https://github.com/ClickHouse/ClickHouse/pull/115848), [CH 124503](https://github.com/ClickHouse/ClickHouse/pull/124503) | Strings are stored first, then searched | CPU and memory only, no bytes saved |
| 11 | [Frozen hash tables with partitioned misses](#adaptive-aggregation) | [CH 111459](https://github.com/ClickHouse/ClickHouse/pull/111459), [CH 123531](https://github.com/ClickHouse/ClickHouse/pull/123531) | Part of the gain comes from L14 | CPU only |
| 12 | [Top-N by an aggregate with a merge bound](#top-n-by-an-aggregate) | [CH 116101](https://github.com/ClickHouse/ClickHouse/pull/116101) | All groups are merged, then sorted | CPU only; every row is still read |

### Missing and partly built rows of the list

The rows of [the list](../research.md) that come from these two engines and aren't fully built, ranked by the same rule.

| Rank | Row | Gain on remote tables | Reason |
|---|---|---|---|
| 1 | J11 late materialization past joins | High | Saves payload bytes in every selective join with a `LIMIT` |
| 2 | P15 condition cache | High on repeats, none on first runs | Extends pruning to filters without useful bounds. The academic pass measured 5% to 7% on repeated benchmark queries |
| 3 | J4 clustered key sets | High where keys cluster, for the ranges | What matters remotely is pruning by several ranges (third technique above). The bitmap itself only makes the test per row cheaper |
| 4 | I17 scans that start during manifest reads | Medium | Only for tables with many manifests. It overlaps the planning time with the first data reads, and it conflicts with bounds-ordered top-N and with deletes |
| 5 | I3 pruning while decoding, I5 typed statistics | Medium | CPU on large manifests, before the first data request. Build both together: comparing typed bounds makes pruning during decoding possible |
| 6 | I21 histograms | Medium | Join order on skewed keys. Frequent values matter more than buckets |
| 7 | L24 first groups by key, over joins | Medium | Prunes the scan that supplies the key. Only valid where the join can't drop a key's rows, or with the bar taken from surviving rows |
| 8 | P3 column read only when an `OR` branch needs it | Medium | Saves column chunks where one cheap branch settles most rows. Costs a round trip, so it needs the same test as C16 |
| 9 | P1 `date_format` ranges | Medium where used | Turns a full scan into partition pruning. Rare outside generated SQL |
| 10 | R13 small adjacent row groups in one task | Low to medium | Range coalescing already merges the requests. What remains is per-task overhead |
| 11 | L6 frozen hash tables | Low | CPU only, and L14 already sets aside keys that don't repeat |
| 12 | J10 prefetch in probes | Low | CPU only. StarRocks found prefetch to be a 4% to 9% loss inside L2 ([SR 73943](https://github.com/StarRocks/starrocks/pull/73943)); string tables here gained 0% to 2% |
| 13 | I10 row counts per partition | Low | Planning already reads every matching manifest entry and derives exact counts from it (I2, I19) |
| 14 | I12 split offsets | Low | The footer is needed anyway, and it has the exact row group positions |
| 15 | J26 decision log | None by itself | Needed to judge ranks 1 to 4: what each filter and each deferred column saved |

Two rows were open questions:

- **J13, filters between joins don't hide a subtree: built.** `gather` in `pkg/engine/rewrite.blood` flattens filters and projections between inner joins into one region, and join keys pass through projections (`keys_through`) and grouping keys. They stop at windows and at limits.
- **J22, join order beside outer, semi and anti joins: built, with a simpler legality rule.** Each such input is a unit of the join order search with the set of inputs its condition needs (`units` in `pkg/engine/region.blood`), so it can be placed anywhere after those. ClickHouse uses a conflict detector (`conflictDetector.cpp`) that also allows reordering between two non-inner joins. Match shares are estimated from distinct counts, or 0.5 without them.

## Joins

### Late materialization across joins

[CH 122682](https://github.com/ClickHouse/ClickHouse/pull/122682), [CH 136517](https://github.com/ClickHouse/ClickHouse/pull/136517) and [CH 145298](https://github.com/ClickHouse/ClickHouse/pull/145298) (merged) carry a row index through filters, joins and the sort, and read deferred columns above the `LIMIT` by that index. It applies to object storage as well as MergeTree. StarRocks does the same for Iceberg v3 with `_row_id`: [SR 69753](https://github.com/StarRocks/starrocks/pull/69753), [SR 70618](https://github.com/StarRocks/starrocks/pull/70618).

ClickHouse decides per value rather than per column ([`lazyFrontier.h`](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Processors/QueryPlan/Optimizations/lazyFrontier.h#L42)). A value is computed below the limit, carried across it, deferred, or computed on both sides. The cost is counted in columns that cross the plan, because a crossing column is read for every scanned row and replicated by every join, while recomputing touches at most `limit` rows.

Safeguards to copy:

- An outer join pads the unmatched side. The row index becomes nullable there, and a value recomputed above the limit is masked by it. Only functions that can't throw are recomputed that way.
- A source with non-deterministic computed columns is read once.
- ClickHouse caps the limit at 10,000 rows ([setting](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Core/Settings.cpp#L9110)). StarRocks allows four fetch operators and limits below 4,096 ([`GlobalLateMaterializationRewriter`](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/fe/fe-core/src/main/java/com/starrocks/sql/optimizer/rule/tree/lazymaterialize/GlobalLateMaterializationRewriter.java#L813)).
- `WITH TIES` has no row bound, so ClickHouse uses it only when the query sorts everything it reads.
- StarRocks refuses scans that expose row lineage columns, and tables below v3. Position in the file, which iceblood uses, needs neither restriction.

**Here:** `pick_waiting` in `pkg/engine/joined_winners.blood` skips a scan when none of the waiting columns is text or binary. That test measures decode cost. For a remote scan the test should be bytes: column sizes from the manifest times the share of rows read, against one more round trip and the pages that hold the winners.

### Top-N below outer joins

`ORDER BY l.x LIMIT n` over `l LEFT JOIN r`: every row of `l` yields at least one output row, so the result's rows come from the first `limit + offset` rows of `l`. [CH 104268](https://github.com/ClickHouse/ClickHouse/pull/104268) and [CH 128926](https://github.com/ClickHouse/ClickHouse/pull/128926) (merged) insert `Sort` and `Limit` below the join; the authors report 1,958 to 315 ms.

Safeguards ([`topKThroughJoin.cpp`](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Processors/QueryPlan/Optimizations/topKThroughJoin.cpp#L197)):

- The sort key must be a plain column of the preserved side. An output that merely has an input's name isn't enough (`l.k + r.b AS k`).
- Not for inner, full, semi or anti joins.
- Not with `WITH TIES`, nor where a total row count is wanted.
- `USING` may cast the key to a common type that sorts differently.
- The outer sort and limit stay, because matches multiply rows.
- No filter may sit between the join and the sort unless it reads only the preserved side, in which case it goes below as well.

**Here:** `scan_order` in `pkg/exec/run.blood` sets the wanted count to 0 for any step other than a projection, so a scan below a left join only gets a bar from the sink, after other columns were read. Two changes follow. A left join keeps every probe row, so it needn't reset the count. And where the other side is a large scan, taking the top rows first gives it an exact key set of at most `n` keys, which prunes files, row groups and pages. The second is worth more. It is the same mechanism that J8 uses.

For `UNION ALL`, [CH 145960](https://github.com/ClickHouse/ClickHouse/pull/145960) (open) pushes top-N into the branches. That is built here: branches share one sink and one bar (`run_branches`).

### Several ranges for large key sets

Past the exact-set limit a runtime filter usually degrades to minimum, maximum and Bloom filter. Pruning by bounds then depends on the span. [CH 117322](https://github.com/ClickHouse/ClickHouse/pull/117322) (open) keeps several disjoint ranges: its example has 587,821 keys in two clusters, with 97.4% of the span empty. Eight ranges cut the probe side from 660 to 30 MiB, and from 132 to 28 ms. [CH 143320](https://github.com/ClickHouse/ClickHouse/pull/143320) (open) stores exact `UInt32` sets of up to 65,535 keys as a sparse bitmap, to test a row with two loads. That saves CPU, not bytes.

**Here:** a key set is a bitmap when dense, a list up to 65,536 scattered keys, and otherwise one range with a Bloom filter (J3). The Bloom filter drops rows after the key column was fetched; only the range prunes files, row groups and pages. A list of the widest gaps, some 64 to 1,024 ranges, costs one pass over the sorted or partitioned build keys. The ranges must cover every key, so they are widened and never dropped when the list is full. `Members.reaches` already answers the overlap question that pruning asks.

### When to disable a filter

Stock ClickHouse decides from a single block: above a pass ratio of 0.7 the filter is skipped for the next 30 blocks ([`updateStats`](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Processors/QueryPlan/RuntimeFilterLookup.cpp#L183)). Date-ordered files break that rule, since long stretches pass entirely before the selective part begins. [CH 131210](https://github.com/ClickHouse/ClickHouse/pull/131210) (open) also requires a high cumulative ratio and reports TPC-DS Q72 at SF100 over Iceberg going from 30.6–50.3 s to 5.0–5.2 s.

**Here (J9):** the threshold is 90% over at least 65,536 rows, exact sets and ranges are never disabled, and counters are halved from one unit to the next (`Sifted.fade`), which gives the filter another trial in each. The failure that ClickHouse describes is confined to one row group: if its first 65,536 rows pass, the rest of that row group isn't tested. No change is needed until a profile shows it. The authors name the cost of their rule: a filter that stays on can cost more than the lookups it saves, and only weighing both would tell.

StarRocks reevaluates periodically and keeps filters that pass at most half of the rows ([`update_selectivity`](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/be/src/exec_primitive/runtime_filter/runtime_filter_probe.cpp#L405)). Both engines order filters behind cheap constant predicates: [CH 122452](https://github.com/ClickHouse/ClickHouse/pull/122452) fixed a runtime filter that ran first and read four times the bytes.

### Other join work

| Technique | Source | Verdict |
|---|---|---|
| Bitmap filters exempt from the row limit, filters pushed to siblings | [SR 81539](https://github.com/StarRocks/starrocks/pull/81539) | Built: J3 has no such limit for dense keys, J21 passes keys sideways |
| One join algorithm that picks its layout by size | [CH 115605](https://github.com/ClickHouse/ClickHouse/pull/115605), [CH 121707](https://github.com/ClickHouse/ClickHouse/pull/121707) (open) | Built differently: J18 |
| Build payload in row-major layout, 1.5x to 1.6x for ten columns, none for one or two | [CH 104884](https://github.com/ClickHouse/ClickHouse/pull/104884), [CH 121981](https://github.com/ClickHouse/ClickHouse/pull/121981) | CPU only. Late materialization removes most wide payloads first |
| Coroutine probes | [SR 74177](https://github.com/StarRocks/starrocks/pull/74177) (open) | Pays only past L3 with long chains; a loss of up to 3.5x below. Not for our linear probing |
| Build side for a small probe input when the filter reaches a larger scan | [CH 132904](https://github.com/ClickHouse/ClickHouse/pull/132904) (open) | Covered: the join order search accounts for scans cut by keys |
| Outer join turned inner by a later join's condition | [CH 114817](https://github.com/ClickHouse/ClickHouse/pull/114817), [CH 120253](https://github.com/ClickHouse/ClickHouse/pull/120253) | Partly here: `promote` reads the region's own conditions. The transitive case has no test |
| Reduced join graph under `DISTINCT`, `min`, `max` | [CH 138813](https://github.com/ClickHouse/ClickHouse/pull/138813), [CH 144782](https://github.com/ClickHouse/ClickHouse/pull/144782) (open) | Built: `thin.blood` |
| Skewed keys split off | [SR 67067](https://github.com/StarRocks/starrocks/pull/67067), [SR 68680](https://github.com/StarRocks/starrocks/pull/68680), [SR 72918](https://github.com/StarRocks/starrocks/pull/72918) | A shuffle problem. J23 splits heavy keys |
| `INTERSECT ALL` and `EXCEPT ALL` as counting joins | [CH 129530](https://github.com/ClickHouse/ClickHouse/pull/129530) (open) | Missing: ours run on one core. Rare |
| Merge joins over sorted inputs | [CH 128519](https://github.com/ClickHouse/ClickHouse/pull/128519), [CH 133581](https://github.com/ClickHouse/ClickHouse/pull/133581) | Missing. Up to 2.7x and 6x to 15x less memory, but only for files sorted by the join key with disjoint bounds |

## Aggregation

### Partial aggregates per data file

StarRocks caches the output of the first aggregation per tablet, below the merge. On a later version it reads only the new rowsets and merges. The cache key is a digest of the normalized plan fragment, so constants, column aliases and conjunct order don't matter.

This works only for its own tables. External scans are refused because they give no version ([`FragmentNormalizer`](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/fe/fe-core/src/main/java/com/starrocks/planner/FragmentNormalizer.java#L374)). Iceberg has something better than a version: a data file never changes, so an entry is valid for as long as the file is live.

Design for Iceberg, ours and untested:

- **Key:** file path, the delete files and vectors that apply to it, the field ids read, the digest of filters, computed expressions, grouping keys and aggregates, and the engine version.
- **Moving time ranges:** drop from the digest every conjunct that the file's bounds or partition prove for all its rows. `ts >= now() - 7 days` then shares the entries of all files that lie wholly inside the range. StarRocks does this per partition.
- **Value:** mergeable states only. `avg` is a sum and a count, distinct counts are sketches or small sets.

Safeguards from StarRocks:

- A runtime filter changes what a file contributes. A join's filter must be part of the digest together with the data versions of its build side. A top-N or group-limit filter depends on scheduling, so such a fragment isn't cacheable at all; caching it gave wrong results.
- An entry above 4 MiB or 409,600 rows switches to pass-through ([`_should_passthrough`](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/be/src/exec/query_cache/cache_operator.cpp#L534), [limits](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/fe/fe-core/src/main/java/com/starrocks/qe/SessionVariable.java#L3195)).
- Deletes since the cached version force a recompute. With the delete files in the key that needs no extra rule.

It should be off for groupings that barely reduce their input. K10 (totals in Puffin) is the persistent form of the same idea, and [JetStream](academic.md) the paper behind it.

### GROUP BY with a LIMIT and no order

`SELECT k, count(*) … GROUP BY k LIMIT n` may return any `n` groups. [CH 104473](https://github.com/ClickHouse/ClickHouse/pull/104473) and [CH 114690](https://github.com/ClickHouse/ClickHouse/pull/114690) (merged) let all streams agree on `n` kept keys and drop rows with other keys, which leaves the aggregates of the kept groups exact.

- Without aggregates (`SELECT DISTINCT k LIMIT n`) the scan can stop at the `n`th distinct key.
- With aggregates the input must be read to the end, but the `n` keys become an exact filter on every unit that hasn't started.
- Not with `HAVING`, grouping sets or `WITH TIES`. The kept set must be shared: with one set per stream the groups are incomplete.

**Here:** `first_groups` needs a sort key, and a plain `LIMIT` stops only scans and recursive queries (`lower_sort`, `stop_after`). An unordered `LIMIT` over a grouping aggregates everything.

### Adaptive aggregation

[CH 111459](https://github.com/ClickHouse/ClickHouse/pull/111459) and [CH 123531](https://github.com/ClickHouse/ClickHouse/pull/123531), on by default. A thread's table freezes at 16,384 keys or 4 MiB. Rows of known keys update it in place; other rows are staged by hash and aggregated once, in the merge. ClickBench gains 1.13x to 2.9x.

A thaw returns to ordinary aggregation when staged keys repeat. It needs at least 65,536 staged records in a thread, a quarter of the rows staged, and a cost comparison of staged bytes with state bytes ([constants](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Interpreters/AdaptiveAggregation/AdaptiveAggregationImpl.h#L169)). The verdict is remembered per query shape.

**Here:** L14 stops lookups for a worker where fewer than 5% of rows repeat. The difference is a mixed stream, a few heavy keys and a long tail, where L14 keeps looking everything up. Worth an experiment on skewed data. Direct arrays (L23) and sorted keys (L27) already cover the dense cases.

### Top-N by an aggregate

`GROUP BY k ORDER BY count(*) DESC LIMIT n`. With groups partitioned by hash, a group outside its partition's best `n` can't be in the result, so its other aggregates needn't be finalized or its key materialized. [CH 116101](https://github.com/ClickHouse/ClickHouse/pull/116101) goes further with Fagin's threshold algorithm: partial states give an upper bound, and groups below the `n`th are never merged.

The bound holds for `count`, sums of unsigned integers up to 64 bits, `uniqExact`, `max` descending and `min` ascending. It doesn't hold for signed sums, floating point or HyperLogLog. ClickHouse documents a visible effect: an aggregate that would fail on a skipped group no longer fails ([setting](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Core/Settings.cpp#L8759)).

[CH 128515](https://github.com/ClickHouse/ClickHouse/pull/128515) (open) samples 128 granules, aggregates only the candidates and proves the rest by row counts. That reads the table again, which rules it out for remote scans.

### Aggregation below joins

- **[SR 82518](https://github.com/StarRocks/starrocks/pull/82518), TPC-DS Q78.** Left joins under a filter `B matches OR C matches`: the preserved side's aggregation is reduced first by the union of matching keys. J27 (`match_first`) does this. StarRocks skips it when the key set is estimated at over three times the aggregation's input, and rejects chains with a limit in the middle, volatile expressions, or anything but left joins, projections and filters ([rule](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/fe/fe-core/src/main/java/com/starrocks/sql/optimizer/rule/transformation/OuterJoinSemiJoinReductionRule.java#L99)).
- **[SR 78004](https://github.com/StarRocks/starrocks/pull/78004), TPC-DS Q23.** `COUNT` pushed below dimension joins, about 1.5x. J14 is built for one shape, the looked-up side of a left join. This is the wider case.
- **[SR 81525](https://github.com/StarRocks/starrocks/pull/81525), [SR 77832](https://github.com/StarRocks/starrocks/pull/77832).** Rollups computed level by level, `avg` as sum and count. Built: L7.
- **[SR 73930](https://github.com/StarRocks/starrocks/pull/73930).** Aggregates split into `UNION ALL` branches. Built: L12 feeds one sink.

### Smaller CPU items

| Technique | Source | Verdict |
|---|---|---|
| `any_value` fed only the rows that create a group, 12% of Q67's CPU | [SR 81540](https://github.com/StarRocks/starrocks/pull/81540) | Check: cheap to add where a batch already marks new groups |
| Hash kept beside the string key, so growth needn't read keys again | [SR 81528](https://github.com/StarRocks/starrocks/pull/81528) | Not applicable: our text keys are dictionary ids |
| Compact length prefix and packed staging of serialized keys | [SR 81523](https://github.com/StarRocks/starrocks/pull/81523), [SR 81530](https://github.com/StarRocks/starrocks/pull/81530) | Not applicable, same reason |
| Hash table reserved from the planner's estimate | [SR 74120](https://github.com/StarRocks/starrocks/pull/74120) (open) | Built from a sketch of the data, which is safer than an estimate |
| Rows of one key combined within a block for `max`, `argMax` | CH `adaptive_aggregator_combine_rows` | Partly: X16 copies a winner once a batch |

## Sorting and windows

- [CH 137800](https://github.com/ClickHouse/ClickHouse/pull/137800), [CH 143047](https://github.com/ClickHouse/ClickHouse/pull/143047) detect sorted and reversed runs. [CH 131476](https://github.com/ClickHouse/ClickHouse/pull/131476) (open) packs several integer keys into one word, [CH 126386](https://github.com/ClickHouse/ClickHouse/pull/126386) (open) sorts by 8-byte prefixes for 10% to 30%. [SR 87764](https://github.com/StarRocks/starrocks/pull/87764) merges column by column along the merge path. All are CPU only.
- [CH 133919](https://github.com/ClickHouse/ClickHouse/pull/133919) aggregates sliding frames with two stacks in constant time a row. L25 uses segment trees. Two stacks suit frames whose ends only move forward, and need no tree build, which is the one-core part of L25.

### Windows

[CH 110114](https://github.com/ClickHouse/ClickHouse/pull/110114) pushed filters on the partition columns below a window. [CH 125463](https://github.com/ClickHouse/ClickHouse/pull/125463) reverted it: with a filter that removes every row, such as `IN` over an empty subquery, and a join below the window, queries became up to 8x slower, because the join built its right side before the filter could end the query. That pushdown is built here for constant filters (K5). The trap to test is the empty key set: an input whose filter can match nothing should end the region before any build side is read.

Join keys stop at a window here: `windowed` passes none to its input, although `rows_to_rank` takes them. The keys of a finished build side are as valid below the window as a constant filter, if every call has the column in its `PARTITION BY`.

[SR 67944](https://github.com/StarRocks/starrocks/pull/67944) and [SR 76905](https://github.com/StarRocks/starrocks/pull/76905) split skewed partitions off. A window without `PARTITION BY` still sorts on one core here.

## Strings

- **Substring filter while decoding.** [CH 115848](https://github.com/ClickHouse/ClickHouse/pull/115848), [CH 124503](https://github.com/ClickHouse/ClickHouse/pull/124503) and [CH 124507](https://github.com/ClickHouse/ClickHouse/pull/124507) pass the literal of a `LIKE '%x%'` to the Parquet decoder. Values without it are written as empty strings, since the filter drops them later ([`string_value_filter`](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Processors/Formats/Impl/Parquet/Reader.h#L215)). [CH 126862](https://github.com/ClickHouse/ClickHouse/pull/126862) (open) searches a whole plain page at once. Conditions: the text must have no other reader that sees filtered rows, and an empty string must fail the pattern. C9 already searches in bulk, but after each value was stored.
- **Ordered literals.** [CH 144987](https://github.com/ClickHouse/ClickHouse/pull/144987) (open) runs `'%a%b%'` as successive searches, 7% to 11% on TPC-H Q13. `like_all` searches one literal and confirms with the general matcher.
- **Lengths only.** [CH 124146](https://github.com/ClickHouse/ClickHouse/pull/124146) and [CH 132728](https://github.com/ClickHouse/ClickHouse/pull/132728) (open) read only string lengths for `length(x)` and `x <> ''`, 30% to 40% on two ClickBench queries. In Parquet the plain encoding interleaves lengths with bytes, so nothing is saved on the network. Only the copy is avoided. `char_length` needs the bytes unless the text is ASCII.
- **Division by a constant** through multiplication: [SR 87492](https://github.com/StarRocks/starrocks/pull/87492).
- **`CASE` branches evaluated for their own rows:** [SR 79484](https://github.com/StarRocks/starrocks/pull/79484), 25.3 to 6.8 s of CPU on a 13-branch `CASE` over maps. X15 covers filters. Compare for branches with expensive functions.
- **JSON:** nothing in either engine beyond allocation fixes ([CH 123755](https://github.com/ClickHouse/ClickHouse/pull/123755), [SR 75533](https://github.com/StarRocks/starrocks/pull/75533) open).

## Statistics

Better estimates matter remotely because join order decides which scan gets a key filter.

| Technique | Source | Here |
|---|---|---|
| Rows counted per matching partition from manifest entries, with a budget of 50,000 entries. Error factor 190 to 1.0 for one probe, planning 6.8 to 306 ms | [SR 86178](https://github.com/StarRocks/starrocks/pull/86178) | Built: I19 uses the files that remain, without a budget |
| A partly matched file interpolated over its own bounds (`rows × 4/24` for four hours of a day) | [SR 86300](https://github.com/StarRocks/starrocks/pull/86300) | Built: `draft_rows` interpolates file by file |
| Distinct count 1 for a column that a filter pins; scaled for a range; unchanged through a lossy cast | [SR 88016](https://github.com/StarRocks/starrocks/pull/88016) | Join cuts model part of it (`cut_of`). Compare on TPC-DS Q11, their example |
| Nulls left out of equality, range and inequality estimates | [SR 74960](https://github.com/StarRocks/starrocks/pull/74960), [SR 78865](https://github.com/StarRocks/starrocks/pull/78865) | Missing: `share_by_shape` and `draft_rows` ignore null counts, which manifests have |
| Unknown key statistics borrowed from the join's other side | [SR 81544](https://github.com/StarRocks/starrocks/pull/81544) | Integers always have a bound from their range. Text falls back to bytes per row |
| Frequent values and histograms, also through simple expressions | [SR 68292](https://github.com/StarRocks/starrocks/pull/68292), [SR 73452](https://github.com/StarRocks/starrocks/pull/73452), [SR 87728](https://github.com/StarRocks/starrocks/pull/87728) | Missing (I21) |
| Per-partition statistics merged per tenant when there are too many | [SR 87365](https://github.com/StarRocks/starrocks/pull/87365) | A direct sum over files by identity partition value does the same without stored statistics |
| Distinct counts of a sample extrapolated from their growth over nested subsets | [SR 82516](https://github.com/StarRocks/starrocks/pull/82516) | Relevant to K2 and to sampled sketches |
| Exact join order search for up to 12 tables | [CH 137638](https://github.com/ClickHouse/ClickHouse/pull/137638) (open) | Built, up to 13 (`WIDEST`) |
| Hash table sizes of past runs | [CH 137662](https://github.com/ClickHouse/ClickHouse/pull/137662), [CH 137776](https://github.com/ClickHouse/ClickHouse/pull/137776) | K7. Trap: a run with a join filter leaves a smaller size than one without, so key them apart |

Two estimates cost nothing to add: null fractions, and frequent values of identity partition columns. The rows of each partition value are exact in the manifests, so equality on a skewed tenant column needs no histogram. The remaining gap is a skewed column that isn't a partition column.

## Caches

### Condition cache

ClickHouse records which granules had no match for a filter and skips them next time. [CH 122127](https://github.com/ClickHouse/ClickHouse/pull/122127) extends it to files, with the path and a version token in the key ([`makeFilePartName`](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Interpreters/Cache/QueryConditionCache.h#L105)). For immutable data lake files the path alone suffices.

Safeguards for P15:

- "No match" is the only safe verdict. Blocks start as "may match", so an aborted scan leaves nothing wrong behind.
- Settings that change a function's result are part of the key. For us that is at least the session time zone and collation.
- **Top-N reads need their own entries.** A moving bar drops rows that match the filter. ClickHouse keys them by the plan, the predicate and the snapshot ([CH 124808](https://github.com/ClickHouse/ClickHouse/pull/124808)).
- Rows dropped by a join filter mustn't be recorded under the constant filter ([CH 137748](https://github.com/ClickHouse/ClickHouse/pull/137748)). Record the constant part before the join filter runs.
- Deletes only remove rows, so an entry made without them stays valid. One made with them isn't valid for time travel to an older snapshot.
- `now()` is rounded to a grid, down for reading the cache and up for writing. Off by default ([CH 115522](https://github.com/ClickHouse/ClickHouse/pull/115522)).
- [CH 127479](https://github.com/ClickHouse/ClickHouse/pull/127479) (open) reuses an entry after the constant moved, by testing the band between the old and new bound again.

Granularity decides the value: a bit a page saves bytes only with a page index. Without one the unit is a row group.

### Result cache

[CH 142218](https://github.com/ClickHouse/ClickHouse/pull/142218) (open) makes concurrent queries with the same key wait for one execution. In a server that applies to scans of the same file ranges too.

## Full-text search

| Technique | Source | Verdict |
|---|---|---|
| `LIKE` by a dictionary scan, limits of 4 characters and 50 large posting lists | [CH 98149](https://github.com/ClickHouse/ClickHouse/pull/98149), [limits](https://github.com/ClickHouse/ClickHouse/blob/b011316de4e8d4dbda767ce970763bb5b5327fb7/src/Core/Settings.cpp#L12347) | T13, missing. Copy the limits |
| Cost test: compressed dictionary bytes against the compressed column bytes of the rows still to be read | [CH 133140](https://github.com/ClickHouse/ClickHouse/pull/133140) | Needed for T13. Remotely, add the round trips |
| A substring automaton that skips dictionary blocks, 7,813 to 8 blocks in one case | [CH 121650](https://github.com/ClickHouse/ClickHouse/pull/121650), [CH 120495](https://github.com/ClickHouse/ClickHouse/pull/120495) | Local latency only |
| All dictionary blocks chosen from the sparse index before any is read | [CH 135743](https://github.com/ClickHouse/ClickHouse/pull/135743) (open) | The form that suits object storage: one round of requests |
| Skip the index when another filter leaves few rows (60 against 5 ms) | [SR 86777](https://github.com/StarRocks/starrocks/pull/86777) (open) | The same test, with the rows that other filters leave |
| Posting lists read in runs and merged many at a time | [SR 86778](https://github.com/StarRocks/starrocks/pull/86778) (open) | For T13, where many words match |
| Absent words cached per part | [CH 112742](https://github.com/ClickHouse/ClickHouse/pull/112742) | Cheap, for repeated searches. T14 is the persistent form |
| `ILIKE` through the index leaves out words that start with `s` or `k` | [CH 123173](https://github.com/ClickHouse/ClickHouse/pull/123173) (open) | Trap: U+017F and U+212A fold to `s` and `k` |
| `count(*)` and `LIMIT` answered from the index | [SR 78676](https://github.com/StarRocks/starrocks/pull/78676) | `count(*)` is built (T6) |
| Dictionary blocks of 8,192 words instead of 512 | [CH 132804](https://github.com/ClickHouse/ClickHouse/pull/132804) | Fewer entries in the head, larger reads. Measure per round trip |

## Traps to turn into tests

| Trap | Rule |
|---|---|
| Cached partial aggregates hold rows that a top-N filter thinned out (StarRocks) | Never populate under a filter that depends on scheduling |
| A condition cache entry recorded after a join filter or a bar | Record only what the constant filter alone rejects |
| Top-N pushed below a join by column name, where the output is computed | Follow the column's identity |
| `USING` casts the key before the outer sort | Push only when both types sort alike |
| A value recomputed above an outer join on padded rows | Mask it, and only if it can't fail |
| Merge bounds with signed sums or floating point | Refuse them |
| `LIMIT` over groups with one kept-key set per worker | Share the set, or counts are too small |
| `sum` over rows cut by a filter that keeps only part of a group | A group filter must decide by the whole key |

## Not worth taking

- Shuffle, exchange and distributed skew work: one process here.
- Global dictionaries (SR low-cardinality rewrites): StarRocks 3.5 ([SR 55167](https://github.com/StarRocks/starrocks/pull/55167), Aug 2025) added automatic global dictionaries on external Iceberg/Parquet tables (reporting 2.6x average and 3.59x on `GROUP BY`, extended to Flat JSON V2 in 4.0); the Iceberg V3 lazy-materialization path checked earlier ([source](https://github.com/StarRocks/starrocks/blob/eb49c8d252ae31e7a8767181b6713e3d2b749e36/fe/fe-core/src/main/java/com/starrocks/sql/optimizer/rule/tree/lazymaterialize/IcebergV3LazyMaterializationSupport.java)) is separate. Texts are ids here until output (C7); cross-file dictionary propagation is tracked in FR16.
- ClickHouse's order by primary key, projections and granule statistics, which need its own storage.
- JIT for regular expressions ([CH 135809](https://github.com/ClickHouse/ClickHouse/pull/135809)): X4 explains why not now.

## What was checked

- **Pull requests:** 5,773 titles were collected: 2,392 of ClickHouse labelled as performance work and 3,381 StarRocks enhancements and features. Titles were filtered by keyword before reading, so work with an unusual title may be missing. A few hundred descriptions were read, most of them only in their first part.
- **Read in source:** the ClickHouse settings and constants quoted here, the rule that disables runtime filters, top-N through joins, the placement of deferred values and the condition cache key; the StarRocks query cache conditions and limits, late materialization limits, the runtime filter ratio and the rule for Q78. Everything else comes from the pull requests.
- **iceblood:** statements come from reading the code at `7347d8d`. Nothing was run, so plans weren't confirmed with `EXPLAIN`.
- **Not covered:** memory use and `count(DISTINCT)`, which have a write-up of their own.
