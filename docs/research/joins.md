# Joins and runtime filters

As of 24 December 2026. Hash, radix, range, semi and cyclic joins, predicate transfer, and the filters that joins hand to scans, in DuckDB, ClickHouse, StarRocks, Trino, DataFusion, Spark, Umbra, Snowflake and Databricks. Status per technique is in [research.md](../research.md#joins-and-runtime-filters-second-pass).

**In short**

- **The hash join is not the gap.** With the right build side, iceblood is level with DuckDB 2.0.1 or up to three times faster over builds of 10,000 to 5 million rows, in long chains, and with 40 million matching pairs.
- **Which keys reach the scan is.** On a remote table a join key that doesn't prune costs the whole column. Of 61 join shapes measured, 18 read more than the answer needs; DuckDB 2.0.1 prunes one of those. Another 13 were closed while this was written, by [#375](https://github.com/nicosuave/iceblood/pull/375).
- **One interval per key column is the common weakness**, in every engine. Several date ranges, or keys at two ends of a table, read everything in between. iceblood has passed up to 64 since this was written: see [Union of intervals](#union-of-intervals).
- **Three joins fall back to all pairs** or many: ranges without an equality (15 times slower than DuckDB at 1,000 ranges), an `OR` of equalities (9 times), and cycles (3 times).

Contents: [Ranking](#ranking) · [Method](#method) · [Keys that reach the scan](#keys-that-reach-the-scan) · [Filter formats](#filter-formats) · [Waiting for a filter](#waiting-for-a-filter) · [Range joins](#range-joins) · [Joins on OR](#joins-on-an-or-of-equalities) · [Build side](#build-side) · [Hash tables](#hash-tables) · [Predicate transfer](#predicate-transfer) · [Cyclic joins](#cyclic-joins) · [Rewrites](#rewrites) · [Correctness traps](#correctness-traps) · [Set aside](#set-aside)

## Ranking

By expected gain on remote Iceberg tables. The order is a judgement; figures without a source are our measurements.

| | Technique | Source | Measured or claimed | Main risk |
|---:|---|---|---|---|
| 1 | Union of key intervals instead of one | ClickHouse [117322](https://github.com/ClickHouse/ClickHouse/pull/117322) (open), DuckDB [21279](https://github.com/duckdb/duckdb/pull/21279), DataFusion [25602](https://github.com/apache/datafusion/pull/25602) | Three one-day ranges read 384 of 400 row groups, needed 12. 200,000 keys at two ends: 400, needed 8. ClickHouse claims 660 to 30 MiB | Cost of the check per file when nothing is pruned |
| 2 | Build side by counted rows, not by guessed ones | DuckDB `BuildProbeSideOptimizer` | `fact JOIN dim` on random 64-bit keys builds the fact table: 275 ms and 737 MB against 56 ms | Join orders that depend on the reduced estimate |
| 3 | Range join operator | DuckDB `PhysicalIEJoin`, `PhysicalPiecewiseMergeJoin`; Umbra | 1M points in 1,000 ranges: 3.8 s against 0.24 | Skewed range lengths |
| 4 | `OR` of equalities as one hash join per branch | DuckDB [22797](https://github.com/duckdb/duckdb/pull/22797) | 4M rows against 1,000: 14.4 s, and 20 ms when written as two joins | Duplicate pairs, NULL |
| 5 | Null-safe equality passes keys to the scan | DuckDB [30466](https://github.com/duckdb/duckdb/pull/30466) | 400 row groups against 1, 144 MB against 0.3 | NULL on the build side; outer joins below |
| 6 | `INTERSECT` and `EXCEPT` pass keys from the small side | Ours; both are semi or anti joins | 400 row groups against 1, where `NOT EXISTS` over the same sides reads 1 | None if the rewrite is null-safe |
| 7 | `ANY`, `ALL` and `NOT EXISTS` with one inequality use the extremum | DataFusion [28129](https://github.com/apache/datafusion/pull/28129) (open) | 400 row groups, needed 1 | NULL, empty sets, NaN |
| 8 | Composite keys test the tuple against row group bounds | DuckDB [30206](https://github.com/duckdb/duckdb/pull/30206), ClickHouse [140301](https://github.com/ClickHouse/ClickHouse/pull/140301) (open) | 400 row groups, needed 40 | Useful only if the columns cluster together |
| 9 | Top-N bound below joins | ClickHouse 104268, Trino [32250](https://github.com/trinodb/trino/pull/32250), [32663](https://github.com/trinodb/trino/pull/32663) (open) | 396 row groups, needed 1 | For inner joins the bound may only come from surviving rows |
| 10 | Bloom filters past 4 million build rows, sized after the build | ClickHouse [138719](https://github.com/ClickHouse/ClickHouse/pull/138719), Spark [59866](https://github.com/apache/spark/pull/59866) | ClickHouse claims 1.0 to 3.3 times | CPU only, unless whole pages miss |
| 11 | Anti joins skip row groups inside a gapless key interval | DuckDB [30485](https://github.com/duckdb/duckdb/pull/30485) | 400 row groups, needed 200 | The interval must be proven gapless |
| 12 | Runtime keys through a cast to text and other preimages | Trino [31330](https://github.com/trinodb/trino/pull/31330) | 400 row groups, needed 1 | Several texts per number |
| 13 | Cyclic joins without growing intermediates | [SplitJoin](https://arxiv.org/abs/2510.25684), Umbra, [Free Join](https://arxiv.org/abs/2301.10841) | 448M pairs for 5M triangles: 11.5 s against 4.1 | Rare outside graphs |

## Method

- **iceblood:** main at 4795536, release build, 4 threads, local files. **DuckDB:** 2.0.1 from PyPI, 4 threads. All answers were compared and agree.
- **Pruning** is measured in row groups, of 400 in 100 files, since that is what a remote read pays for. Bytes are those iceblood fetched.
- **Source reading** at pinned commits: [DuckDB 5b661ff](https://github.com/duckdb/duckdb/tree/5b661ff8e667588a116d806a71af2db925c53e12), [ClickHouse 21b2b28](https://github.com/ClickHouse/ClickHouse/tree/21b2b280470e6ae28e8f754b4e0a5b8a2953d178), [StarRocks eb49c8d](https://github.com/StarRocks/starrocks/tree/eb49c8d252ae31e7a8767181b6713e3d2b749e36), [Trino cd89767](https://github.com/trinodb/trino/tree/cd897675c25ae6893a15c872c4d56958aebc06fd), [DataFusion 536bc4a](https://github.com/apache/datafusion/tree/536bc4a6dec9901b005e36e42dde4014a57d52f2). Pull requests were read through their descriptions; their speedups are the authors' own, and none was reproduced unless it says so.

| Script | What it measures |
|---|---|
| `tests/range-joins/check.py` | Row groups scanned under 35 shapes of inequality joins |
| `tests/range-joins/intervals.py` | Several key intervals against one, where they help and where they can't |
| `tests/range-joins/speed.py` | Point-in-range and overlap joins by number of ranges |
| `tests/runtime-filters/check.py` | Row groups and bytes under 32 shapes of equality, semi, anti and top-N joins |
| `tests/hash-joins/sizes.py` | Hash joins by build size, key layout and match rate |
| `tests/hash-joins/sides.py` | The build side chosen on random keys |
| `tests/hash-joins/shapes.py` | Cycles, chains, self-joins, `OR`, many rows a key, payload width |

## Keys that reach the scan

### Inequalities

Row groups scanned, of 400:

| Shape | Needed | iceblood | DuckDB |
|---|---:|---:|---:|
| `s.day >= t.x AND s.day < t.y`, one row in `t` | 8 | 8 | 8 |
| Date column, timestamp bounds | 8 | 8 | 400 |
| Bound plus an interval | 8 | 8 | 200 |
| One-row CTE read by two scans, bound computed from its column | 8 | 8 | 8 |
| `LEFT JOIN` on a range | 8 | 8 | 8 |
| `EXISTS` over the small side | 8 | 8 | 400 |
| Three rows in `t`, each one day | 12 | **384** | 388 |
| Three rows and an equality | 12 | **384** | 388 |
| 200 rows on six days | 24 | **372** | 376 |

Before [#375](https://github.com/nicosuave/iceblood/pull/375) iceblood pruned only by bare columns of the build side: computed bounds, left joins and semi joins read everything. The case that matters in practice is a CTE of one computed row, `WITH t AS (SELECT DATE '…' AS d)`. Read once it is inlined and its bounds are constants. Read by two scans it became a table, and `t.d - 16` was no longer a bare column.

**What the others do.** Trino (`DynamicFilters.applyComparison`), StarRocks (`NestLoopJoinNode`: inner, right, left semi and cross joins, bare slot on the probe side) and DuckDB pass the build side's minimum and maximum. DataFusion's nested-loop join only forwards filters from joins above it. None passes a union of the rows' own intervals.

### Union of intervals

One interval over the build side covers the gaps. Three engines have a finer form, all for equality keys:

| Source | Structure | Bounds |
|---|---|---|
| ClickHouse 117322 (open) | Widest gaps between sorted keys, 8 ranges in the example | 587,821 keys in two clusters: 660 to 30 MiB, authors' figures |
| DuckDB 21279, 2.0 | Prefix-range filter: one bit per equal-width bucket of the key range | At most 2^20 bits. Built if exact, or if the build has under half as many rows as bits |
| DataFusion 25602 | `KeyRangeBitmap`, the same idea | Declined when keys could fill half the buckets, or when every bucket is set |

**Here:** `Keys` holds one `lo` and `hi`, plus an exact bitmap or a list of up to 65,536 keys, which do prune. Past that a scattered key set keeps the range and a Bloom filter, which prunes no file and no page. For inequalities only the range exists. `ScanSpec.either` already takes a union of range sets, from `OR` in filters.

**Proposal:** one structure for both. Sort the build rows' intervals (an equality key is an interval of length zero), merge those that overlap, and while more than some 64 to 1,024 remain, close the narrowest gaps. The result is exact in what it excludes, costs one sort of the build side, and serves manifests, files, row groups and pages by binary search. An equal-width bitmap is cheaper to build but loses to outliers: a single far key widens every bucket.

**Safeguards:** drop it when the gaps cover under some tenth of the span. Intervals with a NULL end or `lo > hi` match nothing and are left out. The join still checks every row.

**Built since** (`exec/runs.blood`, `engine/key_runs.blood`), with up to 64 intervals. They go to the scan as `ScanSpec.either`, one test per interval, not a binary search: the third row below has 64 of them. Sides of more than 16,384 rows go through a histogram of the starts with the exact least start and greatest end of each part, instead of a sort. Of large sides 4,096 rows are looked at first: more rows only narrow the gaps. Expressions over the scanned column, such as `ts::DATE`, map up to 16 intervals to the column.

| `tests/range-joins/intervals.py`, 10M rows, local files | Row groups | Bytes | ms | One interval | DuckDB |
|---|---:|---:|---:|---:|---:|
| Three one-day ranges | 12 | 2.3 MB | 15 | 384, 73.8 MB, 147 ms | 89 ms |
| 200 ranges on six days, and a key | 24 | 5.4 MB | 15 | 372, 83.7 MB, 75 ms | 97 ms |
| 64 ranges of an hour, 36 hours apart | 74 | 18.3 MB | 69 | 379, 119.6 MB, 1,094 ms | 874 ms |
| One range | 8 | 1.5 MB | 9 | 8, 1.5 MB, 9 ms | 13 ms |

### Equalities

Row groups scanned, of 400 in one table or 800 in two:

| Shape | Needed | iceblood | DuckDB |
|---|---:|---:|---:|
| Inner, `IN`, left join from the small side, below grouping or `UNION ALL` | 1 to 2 | same | same |
| Right side of a left join, key from above | 2 | 2 | 800 |
| Small side `NOT EXISTS` in the big one | 1 | 1 | 400 |
| Key plus a constant; text cast to the key's type | 1 | 1 | 1 |
| Empty build side | 0 | 0 | 0 |
| `EXISTS` with one inequality | 1 | 1 | 400 |
| `IS NOT DISTINCT FROM` | 1 | **400**, 1 since | 1 |
| Small `EXCEPT` big, small `INTERSECT` big | 1 | **400**, 1 since | 400 |
| `< ANY`, `< ALL`, `NOT EXISTS` with one inequality | 1 | **400**, 1 since | 400 |
| Key cast to text | 1 | **400** | 400 |
| Below a window partitioned by the key | 1 | **400** | 401 |
| 200,000 keys at the two ends | 8 | **400** | 400 |
| Two keys whose pairs are few | 40 | **400** | 400 |
| Big side `NOT EXISTS` in a gapless half of its keys | 200 | **400** | 400 |
| `ORDER BY f.id DESC LIMIT 5` above an inner or left join | 1 | **396** | 400 |

- **Null-safe equality.** `tied` and `class_of` only see `=`. With no NULL in the build side the keys pass unchanged; with one, the scan must keep NULLs too, and a row group may be skipped only if its null count is 0.
- **Set operations.** `EXCEPT` and `INTERSECT` with a small left side are null-safe anti and semi joins after a distinct. Read as such they would take the path that `NOT EXISTS` takes already.
- **One inequality.** `x < ANY (S)` is `x < max(S)`, `x < ALL (S)` is `x < min(S)`. DataFusion 28129 declines two cross-side comparisons, `<>`, volatile or failing expressions, and floats, because Parquet bounds leave out NaN. `ALL` over an empty set is true, and never true if the set holds a NULL.
- **Tuples.** DuckDB 30206 enumerates the tuples within a row group's bounds, 2,048 at most, against a composite Bloom filter. For a remote scan the reverse is better: go through the build tuples, or their merged boxes, and test each against the file's bounds in all key columns. J5 records that a row filter on tuples didn't pay here. That was measured on TPC data as CPU, not as pruning.
- **Anti joins.** DuckDB 30402 and 30485 drop rows of the kept side that surely match. The build's keys must form an interval without holes, which its bitmap proves. NULLs stay.
- **Text.** `id::VARCHAR = t` holds only for the canonical text of a number. Parse each text of the build side, print it again, and pass the numbers whose text comes back the same. Trino 31330 generalizes this to preimages, the set of inputs that a function maps to a given output, shared by static and runtime predicates.
- **Windows** are row O2, top-N row E1.

## Filter formats

| Build side | iceblood | Best elsewhere |
|---|---|---|
| Dense integers | Exact bitmap | Same in DuckDB, StarRocks, ClickHouse |
| Up to 65,536 scattered integers | Sorted list in the scan | ClickHouse [143320](https://github.com/ClickHouse/ClickHouse/pull/143320) (open): two-level sparse bitmap in blocks of 128 values, capped at 16 bytes per key. TPC-H Q17 at SF40: 606 to 348 ms, authors' figures. CPU only |
| 65,536 to 4 million | Range and split-block Bloom filter | ClickHouse 136580 and 138719: the same blocks, sized by the finished build |
| Over 4 million | Range | ClickHouse 138719: 1.3 to 3.3 times at 4M to 20M keys with few matches, 1.0 when all match |
| Too big for one filter | Range | Spark 59866, 60752 and 61217: one filter per partition of a storage-partitioned join, folded down to the target false-positive rate, off by default. A partition without a filter isn't read |

- **Trino and Presto have no runtime Bloom filter.** They fall back to minimum and maximum, by the survey in DataFusion [26442](https://github.com/apache/datafusion/pull/26442), where 11 of 13 engines have one.
- **When to stop asking.** ClickHouse [131210](https://github.com/ClickHouse/ClickHouse/pull/131210) (open) also requires a high cumulative pass ratio, because date-ordered files pass for long stretches and then don't. Our counters fade per unit instead (J9).
- **Order of filters.** ClickHouse [144838](https://github.com/ClickHouse/ClickHouse/pull/144838) (open) runs runtime filters after cheap conditions on other columns, but before `LIKE`: 737 to 24 MB read in its example, where the join key is a long text. PR 297 made ours wait for stronger filters.
- **Pruning without filtering.** DataFusion [28312](https://github.com/apache/datafusion/pull/28312) (open) lets a scan use a runtime filter for files, row groups and pages only, and leave the rows to the join.

## Waiting for a filter

| Engine | Policy |
|---|---|
| iceblood | Small inputs always finish first. A big scan never starts before the build sides it depends on |
| DuckDB [28768](https://github.com/duckdb/duckdb/pull/28768), 28086 | The scan waits for small producers, then for eligible ones; independent builds run in parallel |
| Trino [32994](https://github.com/trinodb/trino/pull/32994), open, opt-in | Waits up to 60 s if only streaming operators lie between scan and join. The connector's own budget applies if under 100 MB would reach the join or the filter keeps over half the rows. Behind a pipeline breaker, 10 s at most, and only if it removes half the rows and costs a quarter of the work it saves |

Trino's own figures on TPC-DS SF1000 are mixed: wall time 0.97 to 1.38 of the fixed policy, depending on one degraded run, and CPU 0.95. Its caps protect against slow builds in a cluster. In one process a wait costs an idle link, not a wrong plan, so the useful part here is narrower: while a build side is still being read, a scan whose files the build can't prune, by the partition or sort order of the key, could start. We have not measured that.

## Range joins

1 million points, ms. iceblood compares every pair unless an equality splits the work.

| Ranges | Condition | iceblood | DuckDB |
|---:|---|---:|---:|
| 10 | point in range | 67 | 182 |
| 100 | point in range | 369 | 394 |
| 1,000 | point in range | **3,771** | 241 |
| 1,000 | point in range and an equality | 388 | 832 |
| 1,000 | overlap | **19** | 4 |

At 10,000 ranges iceblood took over 20 s against 224 ms.

| Structure | Used by | Lookup | Weakness |
|---|---|---|---|
| Nested loops | All, for small inputs | Every pair | Quadratic |
| Piecewise merge join | DuckDB for one inequality, DataFusion | Both sides sorted, one inequality merged | The second inequality is a residual |
| IEJoin | DuckDB for two or more inequalities, [Khayyat et al.](https://elmi.hbku.edu.qa/en/publications/lightning-fast-and-space-efficient-inequality-joins/) | Two sort orders and a bitmap | Materializes and sorts the probe side |
| kd-tree over range ends | [Umbra](https://www.vldb.org/pvldb/vol15/p3018-reif.pdf) | Index nested loop, probe side streams | Slower than an interval tree in one dimension: 1.9 s against 0.2 for 1M probes of 100,000 ranges on one core, in a prototype of ours that isn't in the repository |
| Sorted starts with a prefix maximum of ends (implicit interval tree) | Interval libraries | Logarithmic plus matches | Static; one dimension |
| Equal-width bins | [Databricks](https://docs.databricks.com/aws/en/optimizations/range-join) (closed source) | Hash join on the bin | Bin width chosen by hand or from samples; long ranges are copied to many bins |

For a remote scan the probe side should stream, so an index over the finished build side fits best: sorted starts for one inequality, an implicit interval tree for two. With an equality the same index is built inside each key's group, as `ASOF` does already (J34). DuckDB instead picks the hash join whenever there is an equality and checks the ranges on every pair, so it is quadratic in the rows per key.

**Safeguards from the sources:** DuckDB uses nested loops under a row threshold; [29097](https://github.com/duckdb/duckdb/pull/29097) had disabled IEJoin anywhere near recursive CTEs, too broadly; [28193](https://github.com/duckdb/duckdb/pull/28193) estimates a strict inequality at half the cross product, after smaller guesses produced 30 million intermediate rows.

## Joins on an OR of equalities

`ON s.o = d.i OR s.o = d.j`, 4 million rows against 1,000: 14.4 s in iceblood and 1.6 s in DuckDB 2.0.1, both over all pairs. The same answer as two joins under `UNION ALL` takes 20 ms. DuckDB main has the rewrite (22797, `DisjunctiveJoinRewriter`):

- 2 to 16 branches, each an equality between the inputs, null-safe ones included.
- Branch *k* excludes pairs that an earlier branch accepted: `lhs IS NULL OR rhs IS NULL OR lhs <> rhs` for each.
- Outer joins append unmatched rows from a chain of anti joins. Semi joins are a chain of mark joins.
- Not for volatile predicates or ones that can fail. Inputs are shared as CTEs.

For a remote probe side two scans would be the wrong cost, so iceblood repeats rows instead of scans (`pkg/engine/either.blood`), 4 threads:

| 4M rows against | Before | Now | DuckDB 2.0.1 |
|---|---:|---:|---:|
| 1,000, `s.o = d.i OR s.o = d.j` | 14.4 s | 24 ms | 1,553 ms |
| 1,000, `s.o = d.i OR s.h = d.j` | 18 s | 165 ms | |
| 1,000, `EXISTS (.. s.o = d.i OR s.h = d.j)` | 4.8 s | 40 ms | 802 ms |
| 10, `s.o = d.i OR s.h = d.j` | 190 ms | 190 ms | |
| 2, `s.o = d.i OR s.h = d.j` | 81 ms | 187 ms | |

In the first, each row of `d` comes once per distinct key, and `s` streams through a plain hash join that also filters its scan. In the others `s` comes once a branch, which costs more than comparing all pairs below about 10 rows. The scan of a repeated side isn't filtered by the keys yet: `ScanSpec.either` could take the union of both key sets.

## Build side

Key values that are hashes or snowflake ids span more than the table has rows, so the footer bounds give no distinct count and the row count stands in. After the dimension is read, the fact table's estimate becomes `rows * keys / distinct`, exactly the dimension's own count. The tie went to the first table in `FROM`.

| 10M-row fact | Built | Memory | iceblood | DuckDB |
|---|---:|---:|---:|---:|
| `fact JOIN dim`, 10,000 random keys | 10,000,000 | 737 MB | 275 ms | 45 |
| `dim JOIN fact` | 10,000 | | 56 | 42 |
| `fact JOIN dim`, 1M random keys | 10,000,000 | 769 MB | 429 | 188 |
| `dim JOIN fact` | 1,000,000 | 58 MB | 94 | 181 |
| `fact JOIN dim`, dense keys | 10,000 | | 23 | 32 |

DuckDB compares each input's own cardinality times its row width, and divides the cost of a filtered build side by the ratio of target to build rows when its keys reach a large scan. It never credits the probe side with rows that the join is only expected to remove. An unread scan's reduced estimate should not make it a build side. A fix is on its way.

ClickHouse has the mirror image of this bug. It caches build sizes between queries, and a size that a runtime filter had reduced misled later plans: TPC-DS Q64 at SF10 took 12.1 s instead of 0.7 ([137479](https://github.com/ClickHouse/ClickHouse/pull/137479)). This matters if iceblood ever keeps sizes of past runs (K7).

## Hash tables

10 million probe rows, ms:

| Build | iceblood | DuckDB |
|---|---:|---:|
| 10,000, two keys, all match | 34 | 93 |
| 1M dense, all match | 85 | 110 |
| 1M, two keys, all match | 75 | 220 |
| 1M scattered, a tenth match | 119 | 117 |
| 1M scattered, anti join | 91 | 143 |
| 4M x 4M, 40M pairs counted | 304 | 278 |
| Payload of 8 columns | 121 | 125 |

- **Radix partitioning isn't worth adding.** [Bandle et al.](https://db.in.tum.de/~bandle/papers/bandle-partitionVsNonPartition.pdf) found the partitioned join ahead in 1 of 59 TPC-H joins. ClickHouse and DuckDB partition to spill and to build in parallel, as iceblood does.
- **Rows with equal keys side by side.** DataFusion [27746](https://github.com/apache/datafusion/pull/27746) (merged) claims 1.76 times on TPC-DS Q72 and 1.14 to 10.6 on its join microbenchmarks. A [report on DuckDB](https://duckdb.org/library/when-contiguous-hash-joins-pay-off/) finds the copy faster on graph queries and slower overall on JOB, LDBC and TPC-DS: one join moved 5.5 million rows for three probes. We are level at 10 rows a key.
- **Filters inside the join** (DuckDB [29738](https://github.com/duckdb/duckdb/pull/29738), [29768](https://github.com/duckdb/duckdb/pull/29768)): 17% to 23% on left joins with 1% matches, nothing on TPC-H. Relevant only for joins whose keys can't reach a scan (J20).
- **Dictionaries kept through the build** (DuckDB [23360](https://github.com/duckdb/duckdb/pull/23360)). iceblood stores texts by id, which has the same effect.
- **Denser tables under memory pressure** (ClickHouse [134419](https://github.com/ClickHouse/ClickHouse/pull/134419)): filling to 90% before spilling, 2.3 to 6.7 times faster than the spill it avoids. Not checked here.

## Predicate transfer

| Method | Idea | Reported |
|---|---|---|
| [Robust Predicate Transfer](https://arxiv.org/abs/2502.15181) | Forward and backward Bloom passes over a join tree, then joins in any order | Bounds the loss of a bad join order |
| [RPT+](https://yimingqiao.github.io/files/rpt_plus.pdf) | Asymmetric plan, minimum and maximum first, filters switched off when they don't pay | 1.17 times on TPC-H, 1.47 on JOB, 1.28 on SQLStorm; worst query 0.37. Local data only |
| [Yannakakis variants, survey](https://arxiv.org/abs/2601.00098) | Full semi-join reduction before or inside the joins | Theory; engines adopt the forward pass |
| Snowflake, [join pruning](https://arxiv.org/abs/2504.11540) (closed source) | Summary of build values prunes the probe side's partitions | 79% of probe partitions pruned where it applies |

iceblood runs inputs in order of size and passes each finished input's and join's keys to all later ones, which is the forward pass with exact sets. The backward pass would only reduce what has already been fetched. On a remote table that saves no bytes, and in `shapes.py` a chain of three 2M-row links with one filter at the far end takes 32 ms against DuckDB's 44. J21 stays partly built on purpose.

## Cyclic joins

Triangles in a skewed graph of 942,614 edges: 448 million pairs after the first join, 5 million triangles, 11.5 s against 4.1 in DuckDB. Both use binary joins.

- **SplitJoin** (PVLDB 19) splits a join attribute into heavy and light values and gives each part its own order. It needs no new operator. On DuckDB it completes 66 instead of 48 graph queries, 1.8 times faster on average. It doesn't split where the degree sequence is flat, and shares overlapping work poorly.
- **Free Join and worst-case optimal joins** intersect candidates per key. A [unified implementation](https://arxiv.org/abs/2505.19918) reports 1.42 to 1.49 times over Free Join on JOB, single-threaded.
- **Cheaper first step here:** when a join is followed by one that closes a cycle, check the closing pair inside the probe loop rather than emitting the pairs first. That keeps the pairs but not their materialization.

Graph queries are not what a remote Iceberg table is mostly asked. This ranks last.

## Rewrites

| Rewrite | Source and safeguards | iceblood |
|---|---|---|
| Self-join on a key and `<>`, read only for its keys, becomes `GROUP BY k HAVING min(x) <> max(x)` | DuckDB [28259](https://github.com/duckdb/duckdb/pull/28259): one inequality, parent reads keys only. TPC-DS Q95 45 to 17 ms | Missing. Already ahead of 2.0.1: 422 ms against 749 on 4M rows |
| Semi join pushed below inner joins and into groupings | DataFusion [26218](https://github.com/apache/datafusion/pull/26218) (open) | Built by keys: the scan below is pruned before it runs |
| Keys of a semi join below `OR` over left joins | StarRocks [82518](https://github.com/StarRocks/starrocks/pull/82518), DuckDB [29302](https://github.com/duckdb/duckdb/pull/29302): Q78 657 to 388 ms | Built (J27) |
| Filter copied from the preserved to the null-supplying side by key equality | DataFusion [25550](https://github.com/apache/datafusion/pull/25550) (open): never the other way | Built: 2 row groups against DuckDB's 800 |
| Join skipped when a side is empty | Trino [32394](https://github.com/trinodb/trino/pull/32394), StarRocks | Built: nothing is read |
| Filters inferred from a subquery with `LIMIT` | DuckDB [29578](https://github.com/duckdb/duckdb/pull/29578) | Covered by runtime keys |

## Correctness traps

Bugs that these engines shipped and fixed. The first four were tried on iceblood and give DuckDB's answers.

| Trap | Source |
|---|---|
| NaN in the build side turns the minimum and maximum into NaN or narrows them | StarRocks [86274](https://github.com/StarRocks/starrocks/pull/86274) |
| `0.0` and `-0.0` are equal but hash and compare apart | ClickHouse 138632, DuckDB [29320](https://github.com/duckdb/duckdb/pull/29320) (open) |
| A null-safe filter pushed into the null-supplying side of an outer join drops preserved rows | StarRocks [87097](https://github.com/StarRocks/starrocks/pull/87097) |
| NULL in a set compared by `ALL` or `NOT IN` | DataFusion 28129 |
| A filter whose key expression can fail runs on rows that a step above would have removed | ClickHouse [134032](https://github.com/ClickHouse/ClickHouse/pull/134032) (open) |
| A filter pushed below `WITH TOTALS` or `LIMIT` changes what they see | ClickHouse [138201](https://github.com/ClickHouse/ClickHouse/pull/138201), DuckDB [22963](https://github.com/duckdb/duckdb/pull/22963) |
| A non-deterministic build side runs twice, once for the filter and once for the join | Spark [60176](https://github.com/apache/spark/pull/60176) |
| A filter published while it is still being merged | ClickHouse [125671](https://github.com/ClickHouse/ClickHouse/pull/125671) (open) |

## Set aside

- **Learned and range filters such as Grafite or Diva.** Built once and asked by range. A sorted interval list is exact and small enough for one query's keys.
- **Merging filters by partition** (DataFusion's routed `CASE`, replaced in 25677 and 26442). iceblood has one build side per join.
- **Radix joins, AMAC and prefetch rings.** CPU only, and J10 has the simpler form.

## What was not checked

- Joins over a real or simulated object store. Row groups and bytes stand in for them.
- Velox and Photon joins, which have [their own write-up](velox-photon-datafusion.md), and joins by partition, which are in [the one on lakehouse engines](lakehouse-engines.md#partition-wise-execution).
- The plain Parquet tables of `tests/runtime-filters` have no bounds at planning time when there are 100 files, so filters are guessed to keep a third. On Iceberg tables the estimate is right.
