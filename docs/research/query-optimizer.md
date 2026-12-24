# Query optimizers and statistics

*As of 24 December 2026. iceblood was measured at 7347d8d.* The status of each technique is in [the list](../research.md#optimizer-and-statistics).

**Scope:** join ordering, cardinality estimation from Iceberg and Parquet statistics, logical rewrites, re-planning at run time, and feedback from earlier runs. Join algorithms, runtime filter formats and aggregation operators are separate areas.

**Result:** the largest losses are missing rewrites, not bad estimates. In four kinds of query a value known before the big scan starts never reaches its pruning, and in a fifth a join is run whose result nobody reads. DuckDB 2.0.1 prunes or removes four of the five, with up to 330 times fewer bytes read. Estimates of group counts are off by a factor of 15 to 200 at the median, but few decisions use them, because iceblood orders joins by real sizes.

- [Ranking](#ranking)
- [What we measured](#what-we-measured)
- [Rewrites](#rewrites)
- [Cardinality estimation](#cardinality-estimation)
- [Join ordering](#join-ordering)
- [Re-planning and sampling](#re-planning-and-sampling)
- [Feedback from earlier runs](#feedback-from-earlier-runs)
- [Not recommended](#not-recommended)
- [Limits](#limits)

"Measured" means here. "Read" means checked in the source at the version named. Every other number is the authors' own.

## Ranking

Ordered by expected gain on remote Iceberg tables, where the bytes and files a scan reads decide the time.

| | Technique | Evidence | Effort | Main safeguard |
|---|---|---|---|---|
| 1 | Fold the columns of a one-row input into constants, at plan time for constant CTEs and at run time for finished inputs | Measured: 60 of 60 files instead of 1 to 5 | Small for constants, medium at run time | Inner side of the condition only; never volatile expressions |
| 2 | Pass runtime keys below a window on its partition columns | Measured: 66.5 MB against 6.5 | Small | The column must partition every window of the operator |
| 3 | Reduce FULL joins to LEFT, RIGHT or INNER | Measured: 28.7 MB against 7.2 | Small | The condition must reject nulls |
| 4 | Drop a left join whose columns are unused and whose right side is unique | Measured: 198 MB against 0.6 | Small | Uniqueness proven by a grouping, never by a sketch or identifier fields |
| 5 | Prune by runtime keys on an expression of one column in `IN` and semi joins | Measured: 60 of 60 files where one matches. DuckDB does not do it either | Medium | Monotone, or evaluated on both bounds; time zones and overflow |
| 6 | Sample a filter whose selectivity statistics cannot tell | Snowflake: 37 s to 2.3 s on a TPC-DS variant | Medium | Only for scans that cost far more than the sample |
| 7 | Keep the real cardinalities of subplans in the server | Databricks: median 25% on changed plans. Worst case 2.5 times slower | Large | Keyed by input size; revoked when a run gets slower |
| 8 | Better distinct counts for groupings | Measured: 200 times off at the median for one key on TPC-H. No speedup found | Small | Estimates only, never proof |
| 9 | Aggregate below inner joins | DuckDB and Snowflake ship it. Our own trial slowed three TPC-DS queries | Medium | Switch it off while running when it does not reduce rows |

Items 1 to 4 need no statistics at all.

## What we measured

### Pruning by values from elsewhere in the query

`tests/estimates/reads.py`: 60 daily files of 100,000 rows, one row group each. DuckDB 2.0.1 reads the same Parquet files directly, without Iceberg metadata. Answers agree in all 39 cases. The files column is for the scan of the big table.

| Query shape | iceblood files | iceblood MB | DuckDB MB |
|---|---:|---:|---:|
| Constant one-row CTE, read once, `ts < p.a + INTERVAL 2 DAY` | 2 of 60 | 0.02 | 1.32 |
| The same CTE read twice | 60 of 60, twice | 78.59 | 2.62 |
| Constant one-row CTE read twice, `day >= p.a - 1` | 60 of 60, twice | 0.57 | 0.05 |
| Constant one-row CTE read twice, `day = p.a OR day = p.b` | 60 of 60, twice | 0.57 | 0.63 |
| Constant one-row CTE read twice, `date_trunc('day', ts) = p.a` | 60 of 60, twice | 78.59 | 78.67 |
| `VALUES` with one row, read once, `ts < p.a + INTERVAL 2 DAY` | 60 of 60 | 39.58 | 1.32 |
| `SELECT max(day)` CTE, `ts < p.a + INTERVAL 2 DAY` | 60 of 60 | 39.58 | 0.64 |
| Any of these CTEs, `day BETWEEN p.a AND p.b` | 1 or 3 of 60 | 0.01 to 0.03 | 0.03 |
| `row_number()` partitioned by `day`, joined on `day` | 60 of 60 | 66.48 | 6.53 |
| The same with a constant instead of the join | 1 of 60 | 1.14 | 1.15 |
| FULL JOIN below an inner join on `day` | 60 of 60 | 28.65 | 7.15 |
| LEFT JOIN in its place | 1 of 60 | 1.17 | 7.15 |
| FULL JOIN with `WHERE day = constant` | 60 of 60 | 28.55 | 28.62 |
| `day + 1 IN (SELECT …)` | 60 of 60 | 0.57 | 0.61 |
| `date_trunc('day', ts) IN (SELECT …)` | 60 of 60 | 40.27 | 40.32 |
| LEFT JOIN on a grouping, none of its columns used | 60 of 60, twice | 198.13 | 0.59 |

`tests/estimates/over_store.py`, cold, over a simulated store with 30 to 40 ms to the first byte, 90 MB/s a connection and 600 MB/s in all. Medians of five runs, iceblood only:

| Query shape | Time | Requests | MB |
|---|---:|---:|---:|
| Constant CTE read once, `ts < p.a + INTERVAL 2 DAY` | 207 ms | 126 | 2.5 |
| The same CTE read twice | 382 ms | 246 | 41.6 |
| Window, constant partition key | 229 ms | 68 | 1.8 |
| Window, join on the partition key | 594 ms | 187 | 68.5 |
| LEFT JOIN below the inner join on `day` | 305 ms | 78 | 1.9 |
| FULL JOIN in its place | 463 ms | 255 | 31.9 |
| Without the unused join | 212 ms | 126 | 2.0 |
| With the unused LEFT JOIN | 1,067 ms | 246 | 101.4 |

The table has 60 files of about 1.7 MB. The times grow with the table, since the pruned scan does not and the other one does.

### Estimates against real rows

`tests/estimates/qerror.py`: q-errors, which are the larger of expected/real and real/expected, over all 121 queries at SF1. iceblood reads Iceberg tables without Puffin statistics. DuckDB reads its own tables, which have a HyperLogLog sketch for every column.

| Step | iceblood, TPC-H median / p90 | DuckDB, TPC-H | iceblood, TPC-DS | DuckDB, TPC-DS |
|---|---:|---:|---:|---:|
| Join on one key | 1.00 / 1.0 | 1.85 / 27.9 | 1.03 / 2.2 | 9.50 / 107 |
| Join on several keys | 7.49 / 460 | 20.8 / 1,022 | 2.05 / 83 | 11.1 / 522 |
| Grouping by one key | 200 / 3,571 | 2.53 / 2,932 | 57.8 / 3,000 | 6.65 / 240 |
| Grouping by several keys | 148 / 250,000 | 24.3 / 19,569 | 15.5 / 495 | 9.22 / 229 |
| Scan | 2.50 / 174 | 5.26 / 201 | 1.64 / 366 | 5.20 / 594 |

> The columns are not a contest. The plans differ, so the steps differ. iceblood estimates each join after its inputs have run, DuckDB before anything has. Scans of both engines pass fewer rows than expected where a runtime filter applies that the estimate leaves out.

The worst group estimates have two causes, both in `guess` (`region.blood`):

- **Undamped products.** The estimate is the product of the distinct counts, capped by the input. TPC-H Q1 expects 1,000,000 groups by two text columns and gets 4. On the synthetic table three keys that determine each other give 6,000,000 expected for 221 real groups.
- **Expressions count as unique.** `note` gives any computed key as many distinct values as there are rows, `year()` excepted. `lower(event)`, `event_id % 10` and `date_trunc('day', ts)` each expect 6,000,000 groups and get 221, 10 and 60.

**What the error costs.** The group estimate shows in `EXPLAIN ANALYZE`, sizes grouped inputs in join ordering, and gates `grouped_early`, two top-N shortcuts and `together.blood`, which runs a grouping of more than 500,000 expected groups alone instead of beside others. It does not size hash tables.

- **Join order:** in two pairs of queries that differ only in how well the group count is estimated (27,149 against 60, and 6,000,000 against 221), the scans read the same files in the same order.
- **Concurrency:** three groupings in a UNION ALL run side by side with one key and one after another with two dependent keys, only because of the estimate. Over the simulated store that took 414 and 379 ms, so the mistake cost nothing here. The serial plan reused fetched columns and read 42 MB instead of 107.
- **TPC:** an earlier trial found no gain from perfect distinct counts ([write-up](academic.md)).

So better group estimates are worth having for `EXPLAIN` and for aggregation below joins. We found no query that they make faster today.

## Rewrites

### One-row inputs as constants

**Cause here.** A constant CTE that is read once is inlined, and constant folding does the rest. Read twice, it stays `.Shared`, because `is_near_scan` (`apart.blood`) accepts only plans over a scan. Its values then reach later scans through `learn_ranges`, which handles a bare column compared with a bare column of whole-number type. An offset, a cast, an `OR` or a function defeats it. Aggregated CTEs always take that path.

| Source | What it does | Safeguards |
|---|---|---|
| DuckDB 2.0.1, `CTEInlining` (read) | Inlines a CTE that ends in a dummy scan or an empty result however often it is read | Not when volatile, MATERIALIZED, or with side effects |
| DataFusion 56, `EliminateConstantJoin` (read) | Replaces a cross or inner join against one row of literals with a filter over the other input | Inner joins only; not when the filter has a lambda |
| [Doris #67044](https://github.com/apache/doris/pull/67044) | Inlines constant one-row CTEs and removes the nested-loop join against them | Rejects mark joins. Whether it merged is unknown |
| Databricks, [Adaptive Query Execution](https://www.vldb.org/pvldb/vol17/p3947-bu.pdf) (closed source) | When a stage ends with one row, its values become constants in the join condition, which then prunes files | Stage boundaries only. The whole of its re-planning gives 1.56 times on TPC-H SF1000, at a median cost under 1% |

**For iceblood.** Two independent changes. At plan time, treat `.One` under cheap projections, and `VALUES` with one row, as inlinable at any number of readers. At run time, once an input of a region is finished and has one row, substitute its columns in the conditions that remain, fold them, and push them down as literals. The second also covers `max(day) - 1`, and gives the scan's page and dictionary filters an exact predicate instead of a range.

An `ON` condition of an outer join may prune only the null-supplying side. An input with zero rows empties an inner join, which `Region` can answer without reading the rest.

### Keys below windows

**Cause here.** `windowed` (`lower.blood`) calls `rows_to_rank` with an empty key list, so runtime keys stop at any window. A literal filter on a partition column does pass.

DuckDB's `FindWindowFilterTargets` (read) passes a key when its column appears as a bare reference in `PARTITION BY` of every window expression in the operator. Its recursion stops at any operator with a volatile expression. ClickHouse reverted its version for constant filters ([#125463](https://github.com/ClickHouse/ClickHouse/pull/125463)): it was up to 8 times slower where the filter removes every row and a join lies below the window, so test that case (E7 in [the list](../research.md)). The usual "latest row per key" view joined to a small set of keys has this shape.

### Outer joins

**Cause here.** `promote` (`rewrite.blood`) turns LEFT into INNER and skips FULL.

DuckDB's `OuterJoinSimplification` (read) collects columns that a filter or a join condition above rejects as null, then reduces the join. A null-rejecting condition on the left columns turns FULL into LEFT, on the right columns into RIGHT, on both into INNER. It looks through casts for this. For `IS NULL` it accepts only casts that are invertible and not `TRY_CAST`. DuckDB's `PushdownOuterJoin` also pushes a filter on `COALESCE(l.k, r.k)` into both inputs of a FULL join, for equality conditions only.

`drops_nulls` already decides this for LEFT joins, so FULL needs no new analysis. Conditions of joins above must count as well as `WHERE`, or the runtime keys of the inner join in the table above still do not reach the scan.

### Joins without effect

DuckDB's `JoinElimination` (read) removes a LEFT join when nothing above reads the right side and the join keys contain a whole distinct group of it. The group comes from `GROUP BY` or `DISTINCT` below. Its safeguards:

- No grouping sets.
- Equality conditions between bare columns only.
- LIMIT, top-N, samples and windows above clear what is known from above. `UNNEST` clears what is known from below.
- The right side has no filter in DuckDB. The rewrite does not need this for LEFT joins, where filtering the right side cannot change the number of rows.

Views that attach several aggregates to a table are where this pays: each query uses a few of them. Iceberg's identifier fields are not enforced, so they prove nothing.

### Keys on expressions

An inner join on `day + 1` against one row prunes to 1 file. The same condition as `IN` reads all 60. For a semi join, the expression over the scan's column needs either an inverse (`col + c`) or monotonicity, so that `f(lo)` and `f(hi)` of a file bound `f(col)`. The code that prunes by literals in `date_trunc('day', ts) = constant` has these rules already.

Safeguards: integer overflow in `col + c` makes the function non-monotone, `date_trunc` in a time zone with clock changes is monotone only on the instant, and text functions are not monotone under byte order. Snowflake reports runtime pruning for "joins with expressions" ([2026 review](https://www.snowflake.com/en/blog/engineering/sql-performance-improvements-2026/)), without details.

### Aggregation below joins

DuckDB's `PartialAggregatePushdown` (read) requires that the join keeps at least 70% of the aggregated side's rows, and that this side has at least 4 times the rows of the other. It adds at most one grouping column beside the join keys. An argument that can throw is pushed only when column bounds prove that it cannot. iceblood has one shape, over the right side of a left join. A trial on inner joins with DuckDB's limits gained 14% on one query and slowed TPC-DS Q11, Q23 and Q74 (J14 in [the list](../research.md)), so a wider version needs both a sound group estimate and a way to stop while running.

## Cardinality estimation

### What engines take from Iceberg

| Engine | Distinct counts | Everything else |
|---|---|---|
| iceblood | `ndv` of the theta blob, only from a statistics file of the very snapshot; else rows, bounds, or bytes a value for text | Bounds and counts of the files a filter keeps |
| DuckDB Iceberg | The same rule | Footers of the files it opens |
| Trino 484 (read) | Walks parent snapshots to the latest statistics file | Bounds and null counts over the files that match |
| Spark 4.3 (read, catalyst only) | From the source's statistics | Plain product for groupings, and no estimate at all unless every key is a column |

**Statistics of an ancestor.** Engines rarely rewrite Puffin statistics on each commit, so an exact match finds none on a table that is appended to. Trino's `getLatestStatisticsFile` takes the nearest ancestor. For iceblood it is safe because distinct counts are only estimates. Scale nothing, cap by the current rows, and stop where the snapshot chain has been expired.

**Table-wide counts mislead filtered scans.** [Trino #31925](https://github.com/trinodb/trino/issues/31925) (open): a key had 360,001 values in the table and 10 in the partition read. The join was estimated at 444,000 rows instead of 16 billion and ran out of memory. The proposals there are a maximum per partition as an extra blob property, sketches per partition, or no count at all. iceblood reads the true size of finished inputs, but uses table-wide counts for scans still to come.

**Iceberg V4.** Two votes passed in October 2026: a file-level `tight_stats` flag and [statistics for expressions](https://datalakehousehub.com/blog/iceberg-v4-stats-only-fields-tight-stats/), such as `lower(email)`. Neither carries distinct counts. Expression statistics would let a file be pruned by functions that are not monotone.

### Group counts

| Source | Formula |
|---|---|
| DuckDB 2.0.1 (read) | `P` = product of current domains × 0.95^(keys − 1), then `P × (1 − e^(−rows/P))`, capped by the input |
| DuckDB, domain after a filter (read) | `D × (1 − (1 − s)^(rows/D))` for selectivity `s`; an equality or `IN` caps it at the number of constants |
| DuckDB, computed keys (read) | An expression over one column has at most that column's domain |
| Trino 484, Spark 4.3, DataFusion 56 (read) | Undamped product of distinct counts, plus one for nulls, capped by rows |
| Calcite 1.41 (read) | Constant keys are dropped before counting; occupancy formula for a sample of rows |
| [Freitag and Neumann, CIDR 2019](https://mail.vldb.org/cidrdb/papers/2019/p23-freitag-cidr19.pdf) | A sample estimate bounded by the sketches of single columns: at least the largest, at most the product. Mean error 1.6 at a 0.1% sample |

**For iceblood**, in this order: take the domain of the one column that an expression reads, `date_trunc` by the range of the column divided by the unit; cap the domain by equality and `IN` constants; add the occupancy step. The damping of 0.95 a key is too weak to correct dependent keys: for the three keys above, both steps together give 4.5 million groups instead of 6 million, where 221 are real. Dependent keys need a sample. `grouped_early` could take one from the first batches of the scan it is about to run.

DuckDB's work since 2.0 shows the risk. PR [#28013](https://github.com/duckdb/duckdb/pull/28013) applied current domains to semi and anti joins and to groupings. Regressions were reported afterwards, and issue [#30650](https://github.com/duckdb/duckdb/issues/30650) on anti joins was open when last seen.

### Joins without distinct counts

[ClickHouse #128102](https://github.com/ClickHouse/ClickHouse/pull/128102) (open): the smallest relation in a class of equal keys bounds their distinct count, which gives `max(l, r, l × r / smallest)`. TPC-H Q5 went from a timeout to about one second. It leaves out composite keys. iceblood caps composite keys by the largest input (`link`), and its median error on several keys is 7.5 on TPC-H and 2.1 on TPC-DS. The worst case, TPC-DS Q85, expects 1 row and gets 11,425: two correlated demographic columns are treated as independent. A stricter cap is not free: an earlier trial with the smaller table's rows corrected TPC-H Q9 and doubled the time of TPC-DS Q25. DuckDB limits the combined retention of a composite key to a ratio of 8. Trino weakens every clause after the first by an exponent of 0.25.

[ClickHouse #124320](https://github.com/ClickHouse/ClickHouse/pull/124320) (draft, seen as of November) goes the other way. It removes the optional damped models and lets the most selective key decide. It also reports an unknown estimate as unknown instead of a number. `EXPLAIN ANALYZE` here should do the same for a guess with no statistics behind it.

### Bounds instead of guesses

[Out-of-Bounds](https://www.vldb.org/pvldb/vol19/p4510-stoian.pdf) clips estimates to an upper bound from degree sequences and takes the median q-error in Microsoft Fabric from 16.8 to 8.8. The sketches must be built by reading the join columns. With real sizes known for finished inputs, the exact form is cheap: after a build side is hashed, its largest number of rows for one key bounds the growth of the join. That number would catch exploding joins before the probe starts.

## Join ordering

iceblood enumerates subsets with up to 13 inputs and uses a greedy order beyond that. It reads small inputs first, then orders the rest by real sizes. It changes the order only for a gain of 30%.

| Source | Finding | For iceblood |
|---|---|---|
| [Bitvector-aware optimization](https://arxiv.org/abs/2005.03328), SQL Server | With Bloom filters, the best right-deep plan of a star is one of `n + 1`. 22% to 64% less CPU. Filters are made only when they remove more than 5% of the probe side | `better_order` costs the rows after key filters. Fact tables joined to each other are the case left to compare |
| [Bloom filters in bottom-up optimization](https://arxiv.org/abs/2505.02994), GaussDB | Filters inside the enumeration cut TPC-H SF100 by 52%, against 29% when added afterwards | Same direction. Filters here change the size of later scans before they are ordered |
| [Robust predicate transfer](https://arxiv.org/abs/2502.15181) | The worst random order costs 1.2 times the best on JOB, against 30 without transfer. Cyclic queries are not covered | The forward pass exists. A backward pass would re-read remote data, so it pays only for inputs kept in memory |
| [ClickHouse #120110](https://github.com/ClickHouse/ClickHouse/pull/120110) and its blog | Subset enumeration with a conflict detector reorders outer, semi and anti joins. Q2 55% and Q5 44% faster, default since 26.11 | Checked: a small inner join above a LEFT or anti join runs first and prunes the big scan to 1 of 60 files. No FULL joins, see above |
| [ClickHouse #135820](https://github.com/ClickHouse/ClickHouse/pull/135820) | A filter between joins must not end the reorder region | Checked: the filter joins the region's conditions, and a join above it still prunes to 1 of 60 files |
| [Simpli²](https://arxiv.org/abs/2111.00163) | Table sizes and key constraints alone come within 16% of the best on JOB | Supports real sizes over better distinct counts |

## Re-planning and sampling

| Source | What it does | Result and safeguards |
|---|---|---|
| Databricks, [Adaptive Query Execution](https://www.vldb.org/pvldb/vol17/p3947-bu.pdf) | Re-optimizes at stage ends: join algorithm, empty inputs, one-row inputs | 1.21 times on TPC-DS SF3000. Joins are not reordered |
| Trino 484, `AdaptiveReorderPartitionedJoin` (read) | Swaps the sides of a partitioned join from real sizes | Only with fault-tolerant execution |
| [RPT+](https://yimingqiao.github.io/files/rpt_plus.pdf) | Stops making a filter once 100,000 rows were seen and more than 35% pass, unless 60% is done | 1.17 times on TPC-H, 1.47 on JOB |
| [Plan-based approximate processing in DuckDB](https://arxiv.org/abs/2511.16455) | Splits plans to learn sizes | 1.36 times on JOB, about half the speed on DSB, because splitting broke pipelines |
| Snowflake, [dynamic sampling](https://www.snowflake.com/en/blog/engineering/snowflake-optima-planning-dynamic-sampling/?lang=es) (closed source, August 2026) | Applies a filter to a small sample at compile time when statistics cannot tell its selectivity: `LIKE`, functions, correlated columns | 37 s to 2.3 s on a TPC-DS variant, 3m39s to 3 s for one customer. Only for expensive queries. Sample size is not given |

**For iceblood.** Reading the inputs in order of size already gives most of what these add. `worth_knowing` goes further and reads an input early when a numeric range makes its size uncertain.

What it does not cover is a filter on the biggest tables, whose size is known only after the scan it should have pruned. There a sample helps: the filter columns of one row group in each of a few files, spread over the partition range. It costs one round trip, and the pages can be kept for the scan itself. The gate should be the bytes at stake. On a link of 100 MB/s with 50 ms to the first byte, a round trip pays when it may save more than 5 MB. Files sorted by the filtered column make a sample of few files useless, and their bounds show that.

## Feedback from earlier runs

| Source | Key | What is kept | Results | Safeguards |
|---|---|---|---|---|
| Presto, [history-based optimization](https://www.vldb.org/pvldb/vol17/p4077-shankhdhar.pdf) | Hash of the canonical subplan, literals removed in tiers | Rows and bytes by input size, about 184 bytes a node | Within range for 90% to 93%. Overhead at most 0.5% | About 10% of queries use 8% more CPU, because true and guessed sizes mix |
| Databricks, [Ultron](https://www.vldb.org/pvldb/vol19/p4358-marcus.pdf) (closed source) | Subplan hash with the logarithm of the input sizes, with and without literals | Sizes, for a week | 86% of changed queries improved, median 25%, worst 2.5 times slower | No exploration. Literals are never stored |
| StarRocks 3.4, [query feedback](https://docs.starrocks.io/docs/using_starrocks/query_feedback/) | The exact query | A correction: join side, distribution, or pre-aggregation | None given | Only after 5 s; 300 entries, in memory |
| BigQuery (closed source) | Similar queries | What to change | None given | Compares runs and revokes a change that did not help |
| Snowflake, [Optima Planning](https://www.snowflake.com/en/blog/engineering/snowflake-optima-planning-cross-query-performance/) (closed source, October 2026) | Hash of each plan fragment and each operator | Not described | Two hours to 30 s for one query with 19 joins | A match is a candidate, dropped where it would over-generalize |

About 80% of the queries in half of all Redshift clusters repeat exactly ([PVLDB 17](https://www.vldb.org/pvldb/vol17/p3694-saxena.pdf)). Repeats are therefore the common case in `iceblood serve`.

**For iceblood.** The profile has the expected and real rows of every step already. What to store is the real rows of each scan with its filters, and of each finished region subset, by subplan hash. The snapshot id makes an entry exact. For a newer snapshot, the logarithm of the input rows decides whether it still applies. The first use should be the one place where run-time sizes come too late: the size of the largest inputs. When history is missing for part of a region, use it for none of it, which avoids Presto's mixing problem. Keep a hash of literals, never their values, since entries outlive the query that made them. Entries must not cross principals with different table access.

## Not recommended

| Technique | Why not |
|---|---|
| Learned cardinality models | They need training on each table. In [a 2026 comparison](https://arxiv.org/abs/2607.00868) no estimator wins, and filters raise errors by 11 to 123 times |
| A backward pass of predicate transfer over remote scans | It reads the first tables again. See J21 |
| Writing histograms or join sketches as part of a query | It costs a full read, and real sizes are known for most inputs. Compaction, which reads everything anyway, could write theta sketches |
| Removing the grouping estimate from join ordering | Grouped inputs over the big table should still run late |

## Limits

- **Read as source:** DuckDB 2.0.1, Trino 484, Iceberg Java 1.12.0, Spark catalyst 4.3.0, Calcite 1.41.0, DataFusion 56.0.0, all from released packages. Only the parts named here.
- **Could not be read:** DuckDB PRs 28193, 28243, 28341 and 29845 and issue 30650 beyond their titles and search summaries, because the fetch service had reached its limit for GitHub. The state of open pull requests comes from stored copies up to four months old.
- Papers were read through a tool that answers questions about a page. Read the paper before building from it.
- The pruning measurements use local files and count bytes, not seconds over a network. Files hold one row group each.
- TPC data is uniform and its columns mostly independent, so it understates both skew and correlation.
