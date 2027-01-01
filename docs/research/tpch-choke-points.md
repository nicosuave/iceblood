# TPC-H choke points

iceblood checked against the two papers that list what TPC-H tests:

- **A**: Boncz, Neumann, Erling, [TPC-H Analyzed: Hidden Messages and Lessons Learned from an Influential Benchmark](https://homepages.cwi.nl/~boncz/snb-challenge/chokepoints-tpctc.pdf), TPCTC 2013. 28 choke points.
- **B**: Dreseler, Boissier, Rabl, Uflacker, [Quantifying TPC-H Choke Points and Their Optimizations](https://vldb.org/pvldb/vol13/p1206-dreseler.pdf), PVLDB 13(8), 2020. Ablations of the logical ones in Hyrise, SF10, one thread.

**Basis:** plans of all 22 queries at SF1 ([`tests/rewrites/expected/tpch.txt`](../../tests/rewrites/expected/tpch.txt)), `EXPLAIN ANALYZE` of selected ones at SF10, the code, and hand-written variants. Main b563069, 2027-01-01, Iceberg tables on local disk, 4 x86 cores, warm, `--without join-cache`. Both papers were read through a text extraction that lost A's Table 1 (impact per query), so that isn't used.

## Result

The two optimizations that B finds to matter most, predicate placement (about 4x on average) and subquery flattening (about 5x), are built, as are the other cardinality-reducing ones. Missing or partial, by measured or bounded gain:

| # | Gap | Papers | Queries | Gain |
|---|---|---|---|---|
| CP1 | Date ranges carried across a join | A 3.2, 3.3 | Q3, Q4, Q5, Q7, Q8, Q10, Q12 | 1.1x to 3.1x where tables are sorted by date; mixed where they aren't |
| CP2 | GroupJoin | A 2.1 | Q13 | At most about a fifth of Q13 (estimate) |
| CP3 | Group keys that a join key determines | A 1.4, B 5.1 | Q10 (Q3, Q18 in theory) | Q10 about 1.15x; Q3 within noise |
| CP4 | Result cache | A 6.3, B 4.10 | Any repeated query | Not measured |
| CP5 | Co-partitioned joins and groupings | A 6.1, 2.1 | Q9, Q18, Q21 | Memory above all, see LH3, Y1 |

### CP1: date ranges carried across a join

`o_orderdate` and `l_shipdate` are at most 121 days apart for rows that join, so a range on one implies a range on the other. Join keys can't express that: `l_orderkey` says nothing about the date, so the filter on `orders` prunes no row group of `lineitem`. Written out by hand, with equal answers, ms, two rounds of the median of 7 runs, `orders` sorted by `o_orderdate` and `lineitem` by `l_shipdate`:

| Query | As it is | With the implied range | |
|---|---:|---:|---:|
| Q3 | 137, 141 | 48, 45 | 3.0x |
| Q4 | 155, 171 | 50, 54 | 3.1x |
| Q5 | 202, 208 | 109, 107 | 1.9x |
| Q7 | 145, 140 | 118, 114 | 1.2x |
| Q8 | 195, 222 | 107, 114 | 1.9x |
| Q10 | 167, 168 | 151, 150 | 1.1x |
| Q12 | 81, 84 | 58, 55 | 1.5x |

[`tests/academic/choke_points.py`](../../tests/academic/choke_points.py) repeats it.

On unsorted tables (dbgen's order) the range prunes no row group and only saves join probes: one round gave Q3 193 to 153 ms and Q7 222 to 182, but Q10 198 to 251 and Q4 116 to 130. So it has to be weighed by the row groups it prunes. The published TPC-H benchmarks use unsorted files and would gain little. Tables partitioned or sorted by time are the case for it.

SQL Server has this as [`DATE_CORRELATION_OPTIMIZATION`](https://learn.microsoft.com/nl-be/previous-versions/sql/sql-server-2008-r2/ms177416(v=sql.105)), off by default: an indexed view per foreign key keeps how the two date columns relate, and the optimizer adds the implied range after checking that it holds for the current data.

**Sketch for iceblood:** the least and greatest difference of two date columns over the pairs that join, kept with the snapshot ids of both tables. It is exact for those snapshots, and needs no declared foreign key, since an inner or semi join never asks about rows without a partner. Outer joins that keep the restricted side's partnerless rows, and anti joins, are excluded. Any newer snapshot invalidates it unless the added files are joined and folded in. Open: who computes it (a maintenance call, or a join that has both columns in hand anyway) and where it is kept. Bounds are fragile: one late shipment widens the range for all.

### CP2: GroupJoin

Q13 groups `orders` by `o_custkey`, then joins the groups to `customer`: two structures over the same key. A GroupJoin aggregates into the join's own table. The grouping's merge is 45 ms and the join's index build and probe about 10 ms of about 240, which bounds the gain at about a fifth. Q13 is also the one TPC-H query on which iceblood without its data cache trails Quixote's hand-written plans ([TPC-H SF10](../benchmarks/tpch-sf10-local.md)). Counting dense keys in an array per worker attacks the same merge.

### CP3: determined group keys

Q10 groups by `c_custkey, n_name`, Q3 by `l_orderkey, o_orderdate, o_shippriority`. The other columns of `customer` are already left out of Q10's grouping, and a check at run time proves that each group has one row of it. `n_name`, one join further, stays. Grouped by `o_custkey` alone, with `customer` and `nation` joined to the 20 winners: 207, 198, 222 to 176, 179, 182 ms. Part of that is the later join, not the shorter key. Q3 with one key: 183, 198, 179 to 174, 180, 206 ms, no gain. B also finds Q10 the only one worth it (+24%).

### CP4: result cache

Missing (LH1, OS11), but equal queries in flight run once (H17), and join build sides are kept between queries. B calculates that caching all parameter combinations is impractical for most of TPC-H. Dashboards, not TPC-H, are the case for it.

## All choke points

| Paper | Choke point | iceblood |
|---|---|---|
| A 1.1 | Ordered aggregation | Built: rising keys need no hash table (`rising` in `exec/groups.blood`), and groups complete per row group are finalized early (Q18) |
| A 1.2 | Interesting orders | **Partly:** by detection at run time, not by planning for an order |
| A 1.3 | Small group-by keys in an array | Built: direct tables in `exec/groups.blood` |
| A 1.4, B 5.1 | Dependent group-by keys | **Partly**, CP3 |
| A 2.1 | Large joins; GroupJoin | Partitioned and spilling joins built; GroupJoin **missing**, CP2 |
| A 2.2 | Sparse foreign key joins (Bloom filters) | Built: join keys filter later scans, as sets, intervals or Bloom filters (J3) |
| A 2.3, B 4.1 | Join ordering | Built (`engine/order.blood`), corrected by row counts while the query runs |
| A 2.4 | Late projection | Built: `winners`, `joined-winners`, `late-joins` (Q10, Q18) |
| A 3.1 | Columnar locality | Parquet |
| A 3.2, B 4.5 | Physical locality by key | Pruning by partition, file, row group and page built; across a join **missing**, CP1 |
| A 3.3, B 4.6 | Correlated columns | Within a table through the bounds of each column; across tables **missing**, CP1 |
| A 4.1a | Arithmetic on narrow integers | Built: decimals as scaled integers |
| A 4.1b | Overflow checks | Built: wrapping arithmetic with one check per batch (`arith_wrap`). Not proven away from column bounds |
| A 4.1c | Compressed execution | Built: predicates and sums on dictionary codes and runs |
| A 4.1d | Interpreter overhead | Vectorized; no JIT, see [JIT](jit.md) |
| A 4.2a | Common subexpressions | Works: in Q1, `sum(x * (1 - d))` beside `sum(x * (1 - d) * (1 + t))` costs nothing measurable (290, 281 ms alone, 283, 295 both) |
| A 4.2b, B 4.4 | Filters derived from a join's OR | Built: Q7, and Q19 on both scans |
| A 4.2c, B 5.2 | Large IN lists | Built: as sets |
| A 4.2d, B 4.2 | Predicate pushdown and order | Built: order by measured selectivity and cost (P14) |
| B 4.3 | BETWEEN composition | Built: a range per column |
| A 4.3a | LIKE prefix as a range | Built |
| A 4.3b, c | String matching | Built: substring search in pages before strings are copied; lazy automata (X8) |
| A 5.1, B 4.7 | Subquery flattening | Built: all of Q2, Q4, Q15, Q17, Q18, Q20, Q21, Q22 (J19) |
| A 5.2 | Predicates moved into subqueries | Built: Q2, Q17, Q20 |
| A 5.3, B 4.9 | Overlap of outer query and subquery | Built: `share`, `fuse` (Q2, Q11, Q15, Q17, Q21, Q22) |
| B 4.8 | Semi-join reduction | Built: Q2, Q4, Q17, Q20. Q21 reads `lineitem` once instead; reduced by hand to the orders of the nation's suppliers it is slower, 228, 238, 274 to 316, 343, 323 ms |
| A 6.1 | Parallel plans | Built: morsels. Partition-wise joins **missing**, CP5 |
| A 6.2 | Workload management | Built in `serve`: queue and workers by running queries (H4, H11). A query keeps its worker count |
| A 6.3, B 4.10 | Result reuse | **Partly**, CP4 |
