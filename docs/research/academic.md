# Academic papers: what could make iceblood faster

As of 23 December 2026. We went through every title of PVLDB volumes 18 and 19 and of SIGMOD 2025 and 2026, the CIDR 2027 programme, and arXiv by topic, then read about 40 papers. What is built is tracked in [research.md](../research.md#academic-papers), not here.

**In short.** Five ideas were tried on iceblood itself, on TPC-H and TPC-DS at scale factor 10. Three hold up:

- **Better encodings in the files we write** make all 22 TPC-H queries together 38% faster locally and 24% faster cold over simulated S3, while reading 26% fewer bytes.
- **Letting a worker's grouping table grow while it runs** takes a grouping of 133 million rows from 6.5 to 1.4 seconds. It cost other queries about 4%, which has to go first.
- **Distinct counts worked out from Parquet footers** are typically 1.3 times off for text, where today's guess is 143 times off.

Remembering which rows passed a filter makes repeated queries 5% to 7% faster, and a few TPC-DS queries 1.5 to 2 times. Totals made before the join help one TPC-DS query by 2.4 times and slow three others.

- [Ranking](#ranking)
- [What we measured](#what-we-measured)
- [The papers](#the-papers)
- [Read and set aside](#read-and-set-aside)
- [Limits](#limits)

**How to read the numbers.** Those under "What we measured" are ours. All others are the papers' own, on their machines and mostly against their own baselines. None of those was reproduced.

## Ranking

By likely gain for iceblood against effort. "Measured" means here; the rest is judgement from the paper and our code.

| | Idea | Gain | Effort | Loses when |
|---:|---|---|---|---|
| 1 | [Encoding and codec per column](#1-encoding-and-codec-chosen-per-column), when writing and compacting | Measured: 38% local, 24% cold, 26% fewer bytes | Small to medium: delta encodings in the writer, and a choice | Network is far slower than decoding, so that size alone counts; other readers may decode deltas slowly |
| 2 | [Grouping tables that grow](#2-grouping-tables-that-grow-while-running) | Measured: 4.7 times on one shape | Small, trial exists | Few keys repeat, and the larger table no longer fits the cache |
| 3 | [Distinct counts from footers](#3-distinct-counts-from-footers) | Measured as estimates, not as plans | Small | Values come in runs; dictionaries that overflowed |
| 4 | [Remember which rows passed a filter](#4-remember-which-rows-passed-a-filter), joins included | Measured: 5% to 7% on repeated queries, twice on the best | Small, trial exists | Filters that never repeat: about 2% to 3% slower the first time |
| 5 | [Drop filters that don't pay, and pass them back too](#5-predicate-transfer-with-an-off-switch) | 1.17 times on TPC-H, 1.47 on JOB | Medium | Filters that drop little: 0.37 times at worst |
| 6 | [Rewrites from data dependencies](#6-rewrites-from-data-dependencies) | 25% on TPC-DS, 9% on TPC-H in Hyrise | Medium | Nothing, once a dependency is proven; proving costs |
| 7 | [Window rewrites](#7-window-rewrites) | Up to 40.7 times on single queries | Small each | Shapes that TPC-DS may not have |
| 8 | [Estimates clipped to bounds, sizes remembered](#8-estimates-clipped-to-bounds-and-sizes-remembered) | Median 25% on repeated queries | Small, then medium | Data or constants change |
| 9 | [Row groups that match in full](#9-row-groups-that-match-in-full) come first for a LIMIT | Bytes, for LIMIT with a filter few rows pass | Small | No group matches in full |
| 10 | [A cache that weighs size and latency](#10-a-cache-that-weighs-size-and-latency) | Remote and larger than memory only | Small | Everything fits |
| 11 | [Totals before the join](#11-totals-before-the-join), switched off while running | Measured: 2.4 times on Q22, losses elsewhere | Medium | Few rows a key |
| 12 | [Partial totals kept in Puffin](#12-partial-totals-kept-in-puffin) | Very large where it applies | Large | Any filter or grouping finer than the totals |

## What we measured

A 4-core cloud machine that drifts by up to 15% between hours, so every comparison took turns within one run and the best time counts. Each query ran from SQL through the planner. Scripts: [tests/academic](../../tests/academic/README.md).

### Encodings

The question comes from [Zeng et al.](https://arxiv.org/abs/2304.05028), who find that block compression shouldn't be the default, and from [Should I Hide My Duck in the Lake](https://arxiv.org/abs/2602.18775), where decoding Parquet is 46% of TPC-H time. In our profiles zstd alone is about half of TPC-H's CPU time and a sixth of TPC-DS's.

Three copies of TPC-H at SF10, with the same rows in the same files:

- **Usual:** a dictionary where it fits, zstd everywhere.
- **No codec:** a dictionary where it fits, nothing compressed.
- **Chosen:** each column gets the encoding (dictionary, plain, delta) and codec (none, zstd) that take a core least time to fetch and undo, on a sample of 500,000 rows. The cost is compressed bytes / 0.3 GB/s, plus uncompressed bytes / 1.0 GB/s where zstd is used.

| All 22 queries | Usual | No codec | Chosen |
|---|---:|---:|---:|
| Local, warm | 15.4 s | 8.2 s | 9.6 to 9.8 s |
| Cold, simulated S3 | 33.1 s | 44.5 s | 25.2 s |
| Read cold | 9,820 MB | 19,163 MB | 7,271 MB |
| Requests, cold | 6,583 | 10,009 | 6,105 |
| `lineitem` | 1,682 MB | 3,734 MB | 1,420 MB |
| `orders` | 407 MB | 1,233 MB | 337 MB |
| `partsupp` | 300 MB | 1,115 MB | 254 MB |

All answers were equal, and with the chosen encodings every query was faster cold than with the usual ones. Locally Q6 went from 316 to 166 ms, Q17 from 549 to 174, Q8 from 1,080 to 524, and Q13 only from 821 to 774.

What was chosen for `lineitem`:

| Columns | Choice |
|---|---|
| `l_partkey`, `l_suppkey`, `l_extendedprice` | Delta, no codec |
| `l_orderkey` | Delta, zstd |
| Dates, flags, quantity, discount, tax and other columns of few values | Dictionary, no codec (`l_linenumber` kept zstd) |
| `l_comment` | Delta lengths, zstd |

**What it means here.** `pkg/pqwrite` writes a dictionary or plain values, and compresses everything the same way. Keys and prices past 65,536 distinct values so get plain values and zstd, the slowest combination to read. Delta packing and a choice of codec would help every table that iceblood writes or compacts.

**Safeguards.** Decide per column from a sample, and store what is gained: the rule's 0.3 and 1.0 GB/s are guesses for this machine, and a slower link should favour size. A first version called zstd free when it saved under 2%, which was wrong. Decimals were stored as integers, without which delta doesn't apply.

**Not measured:** TPC-DS, other engines reading these files, and the time to write them. The S3 times are the best of two single runs with 30 ms to first byte and 600 MB/s in all. The bytes come from a later pass.

### Grouping tables that grow

`sum(inv_quantity_on_hand)` by warehouse and item, over 133.1 million rows that make 510,000 groups, is the weakest grouping found.

| | Time |
|---|---:|
| DuckDB 2.0.1 | 7.5 s |
| iceblood at 7dad7bc | 9.2 to 9.8 s |
| iceblood at 597b489 | 6.5 to 8.5 s |
| Larger tables always | 1.2 to 1.5 s |
| Tables that grow, trial | 1.4 to 1.7 s |

A key comes back only after 510,000 other rows, so a worker's table of 65,536 groups is always full before anything repeats. The worker sets it aside with nothing merged, again and again, and in the end spills.

Larger tables for every query are no answer: Q97 went from 550 to 797 ms, Q78 from 1,600 to 2,198 and Q23 from 1,740 to 2,074. DuckDB decides while running, from a HyperLogLog of the keys, and the trial does the same. When a worker sets its table aside, it adds the keys to a sketch of 2,048 registers. It grows its table to 1.25 times the keys seen when three things hold: rows outnumber those keys three to one, the new size stays under 4 million groups, and it is larger than the present one.

Over 17 TPC-DS queries the trial was 5% slower, and 4% slower over five of them with the order swapped. Q78 (1,456 to 1,558 ms) and Q67 (2,061 to 2,146) lost most, probably to sketching keys that never come back. **To do before merging:** sketch only a sample of the keys, or stop after a few tables that show no repeats. The trial also needs the random comparisons with tiny limits, and a look at memory while spilling. It is [grow-groups.patch](../../tests/academic/grow-groups.patch).

### Distinct counts

Without a Puffin sketch, iceblood took a text column to have at most 1,000 distinct values, and a number to have as many as its bounds allow. [Zero-Cost NDV](https://arxiv.org/abs/2603.24606) gets a count from a footer: a chunk with a dictionary takes `d × width + rows × ⌈log2 d⌉ / 8` bytes, so its size gives `d`.

We took the largest estimate of a column's chunks, or their sum where row groups don't overlap, and capped it by the rows and the bounds. Against true counts over 194 columns of 13 TPC-H and TPC-DS tables, by the factor of error:

| Columns | Method | Median | 90th percentile | Worst |
|---|---|---:|---:|---:|
| 56 text | Footers | 1.33 | 1.8 | 33 |
| 56 text | Today: at most 1,000 | 143 | 1,514 | 34,177 |
| 138 other | Footers | 1.28 | 29 | 18,346 |
| 138 other | Bounds alone | 1.06 | 109 | 6,665,117 |

For text the footers were closer on 52 columns and never worse. For numbers they were closer on 58 and further off on 35.

**Safeguards.**

- **Runs break the formula.** `ss_ticket_number` has 2.3 million values and came out as 127, because its rows come in runs and the codes take fewer bits than assumed. For numbers, prefer the bounds when they are tight, and don't let a footer pull an estimate far down.
- **A dictionary that overflowed gives only a lower bound.** That is the worst text case, `l_comment`.
- **Never proof.** These are estimates and must not make a key count as unique.
- **Cost.** Planning needs a footer or two for each table, which the scan reads anyway.

A dictionary page's header also states its number of values exactly. That would avoid the formula, for one small read a column. We haven't tried it. 

**What better counts are worth.** Next to nothing here. With a count of every column written by `compute_table_stats`, which is as good as an estimate gets, TPC-H SF10 took 11.1 s against 10.7 s without and TPC-DS SF10 26.2 s against 26.8 s, best of six runs each on a busy machine, all from local files. No query changed by more than the noise, but for Q09 of TPC-H, which chose a worse order and took 1.9 s instead of 1.5 s. Join keys are numbers, whose bounds are close already, and the order is weighed again from true sizes after each build side (J12). So we don't read footers for this.

### Remembered filters

Iceberg's data files never change, so whether a row passes a filter never changes either. That allows more than the paper does. The trial keeps a bit for every row, not every block: a repeated filter then leaves exactly the right rows, and its columns aren't read unless the query needs their values. That can pay on uniform data too, where every block has a match.

An entry is found by the data file, the row group and a hash of the filters. Join keys are part of the hash as values, so the build side and its snapshot need not be tracked: another build with the same keys finds the same entry. An entry also says which rows were asked about, and is used only if they include every row that is live now. Deletes, page pruning and scans cut short by a LIMIT are then safe without special cases.

| Queries repeated in one process, main at 597b489 | Without | With |
|---|---:|---:|
| TPC-H, local | 12.3 s | 11.4 s |
| TPC-DS, local | 23.8 s | 22.5 s |
| TPC-H, simulated S3, 1 MB of page cache | 28.4 s | 26.3 s |
| A brand, a container and a size of `part` joined to `lineitem` | 339 ms | 221 ms |
| TPC-H, first run | 12.2 s | 12.6 s |
| 13 TPC-DS queries, first run | 1.90 s | 1.94 s |

All answers were equal. The most gained TPC-DS Q96 (50 to 25 ms), Q54 (101 to 59) and Q49 (287 to 189), and TPC-H Q20 (428 to 306) and Q19 (428 to 334). Over S3, Q6 read 23% fewer bytes over its three runs and Q20 17%, and all 22 queries 5% fewer. Repeats come from one round of three runs, first runs are the best of three, so single queries within 10% say nothing.

**Why no more.** Most of these queries spend their time on the columns that they return, and matches are spread evenly, so few pages are left out. Tables sorted by what is filtered, dashboards that ask one filter for many figures, and data larger than the page cache should gain more. We haven't measured those.

**Before it is built.** It takes two bits a row for each filter: 15 MB for `lineitem` at SF10. One is enough where a whole group was asked, and sparse ones pack well. The trial forgets everything when 256 MB are full, where it should drop the oldest. It matches filters by a 128-bit hash. It has had no unit tests or random comparisons, deletes included. It is [remember-filters.patch](../../tests/academic/remember-filters.patch).

### Totals before the join

Queries rewritten by hand in SQL, so that the fact table is grouped by its join key first. This tests the idea, not the planner. Answers were equal.

| Query | As it is | Totals first |
|---|---:|---:|
| Inventory by item | 653 ms | 578 ms |
| TPC-DS Q22 | 378 ms | 155 ms |
| TPC-DS Q67 | 2,209 ms | 2,139 ms |
| TPC-DS Q11 | 807 ms | 1,079 ms |
| TPC-DS Q74 | 596 ms | 905 ms |
| TPC-DS Q04 | 1,286 ms | 2,060 ms |
| Sales by the customer's state | 327 ms | 569 ms |

It pays with very many rows a key (inventory by item) and loses with few (sales by customer). That agrees with what J14 records at SF1.

### Sparse batches

[Data chunk compaction](https://yimingqiao.github.io/files/data-chunk-compaction-sigmod25.pdf) merges batches that filters and joins have left nearly empty, which gave DuckDB 6.1% on TPC-DS. We counted how many rows each instruction of a pipeline sees, over all 99 queries at SF10:

| Rows | Runs of an instruction |
|---|---:|
| under 16 | 1.18 million |
| 16 to 63 | 0.96 million |
| 64 to 255 | 0.84 million |
| 256 to 4,096 | 3.25 million |

One run costs about 50 ns however few its rows, measured with 200 more instructions on batches of one or two rows. So all runs under 64 rows cost 0.1 of 60 seconds of CPU time. A join already gathers its pairs into full batches (`pass_pairs`). There is nothing to win.

## The papers

### 1. Encoding and codec chosen per column

See [above](#encodings). Related: [Oasis](https://arxiv.org/abs/2608.02268) offloads Parquet decoding to an FPGA SmartNIC rather than changing lakehouse file layouts, and [overlay bitmaps](https://www.vldb.org/pvldb/vol19/p3834-aluc.pdf) and [bit slicing](https://arxiv.org/abs/2608.26368) need formats that other Iceberg readers can't read. Those would only fit a cache of ours or a sidecar.

### 2. Grouping tables that grow while running

See [above](#grouping-tables-that-grow). The academic alternative is one shared table: [Global Hash Tables Strike Back](https://arxiv.org/abs/2505.04153) gives each key a number in a shared table and updates per thread or atomically. It reports 1.78 times at 48 threads with few groups. It loses with a few very common keys, when the table must grow, and when it must spill. On few cores we expect little.

### 3. Distinct counts from footers

See [above](#distinct-counts). The paper also estimates from how many different minima and maxima the row groups have. Its authors lost their data, so its accuracy claims can't be checked. On sorted columns per-group dictionaries undercount, which the sum over disjoint groups repairs.

### 4. Remember which rows passed a filter

See [above](#remembered-filters). [Predicate Caching](https://www.db.in.tum.de/~schmidt/papers/predicate-caching-slides.pdf) (Redshift, SIGMOD 2024) keeps, per filter, the row ranges or a bit a block that had matches. It includes filters that came from joins. The next query with that filter reads only those blocks. The authors report up to 10 times, and nothing on uniform data.

### 5. Predicate transfer with an off switch

[RPT+](https://www.vldb.org/pvldb/vol19/p1278-qiao.pdf) passes filters forward and back over the join tree, bounds first and then Bloom filters. Over DuckDB it reports geometric means of 1.17 on TPC-H, 1.47 on JOB and 1.28 on SQLStorm. The worst query ran at 0.37 times the speed. It gives no TPC-DS numbers.

Iceblood passes the keys of each finished input to every later one (J21). Past 65,536 scattered keys it passed only their range, which removes nothing, and then expected so few rows of the big table that it put that one in memory. Now such keys make a Bloom filter (J3), and only a filter lowers the estimate. The scan stops asking it where 90% of the rows pass (J9).

Measured on a third of TPC-H SF10 (20 million rows of `lineitem`) with all keys hashed to 64 bits, local files, 4 threads, best of 10:

| Query | Before | With the filter |
|---|---|---|
| `lineitem` joined with the 187,000 orders of one quarter | 982 ms | 115 ms |
| TPC-H Q3 on those keys | 162 ms | 138 ms |

DuckDB 2.0.1 takes 109 ms for the first one. TPC-H and TPC-DS themselves have dense keys and are neither faster nor slower.

Text keys get the same filter over their hashes. It is asked once for each text of a dictionary, and before a text is copied. With the keys as MD5 texts of 32 characters:

| Query | Before | With the filter | DuckDB 2.0.1 |
|---|---|---|---|
| the orders of one quarter | 382 ms | 242 ms | 303 ms |
| the orders of ten days | 331 ms | 174 ms | 257 ms |
| TPC-H Q3 | 943 ms | 404 ms | |

Where the big table is sorted by such ids, a short list of keys does far more than the filter, since bounds rule out files, row groups and pages before they are read. Up to 1,024 different texts are passed that way (`few_texts`). With `lineitem` sorted by its MD5 key:

| Query | Filter alone | With the list |
|---|---|---|
| the lines of one customer's 8 orders | 324 ms, 122 MB read | 72 ms, 1.0 MB read |
| the lines of the 2 most expensive orders | 276 ms, 87 MB read | 8 ms, 0.2 MB read |

More keys than that pass on their least and greatest text (`text_ends`). It serves ids that begin with the time they were made, such as UUIDs of version 7 and ULIDs: rows written together have ids that lie together, so a filter on the date of one table limits the ids read from the other. Where the keys are random the ends say nothing, so a scan only looks at them if they leave under 70% of the table by the bounds of its files. With such ids and both tables in the order of their dates:

| Query | Keys | Filter alone | With the ends |
|---|---|---|---|
| urgent orders of one month | 38,537 | 155 ms, 135 MB read | 15 ms, 2.0 MB read |
| large orders of the last two weeks | 26,143 | 152 ms, 141 MB read | 11 ms, 1.4 MB read |
| the orders of a year by priority | 2,275,919 | 550 ms, 131 MB read | 358 ms, 21 MB read |

Q3 also needed a better guess of how many keys there are. The planner now reads that from the bytes a row takes: ids take 60 bits and more, the names of 1,000 brands at most 10.

Exact sets and ranges have no switch. Turning all of them off, query by query at SF10, made no query of TPC-H faster and two of TPC-DS, Q51 by 58 ms and Q09 by 34 ms, which is about the noise. So there is little to win.

Still missing are two things:

- giving up on a filter while it is built, when over 35% of the rows pass before 60% of the input is read;
- the pass back.

[TDSQL](https://www.vldb.org/pvldb/vol19/p4009-chu.pdf) switches filters off by a sliding window, so that a filter can come back when the data changes.

### 6. Rewrites from data dependencies

[Data dependencies](https://arxiv.org/abs/2406.06886) (EDBT 2026) finds unique columns, functional and order dependencies as queries need them, and uses them for three rewrites:

- drop grouping keys that another key determines;
- turn a join into a semi join;
- turn a join into a plain range on the fact table, as for a year of `date_dim`.

In Hyrise that saves 25% on TPC-DS, 9% on TPC-H and 20% on JOB. Proving the dependencies took 0 to 285 ms, mostly from statistics.

For Iceberg a proven dependency holds for its snapshot, so it can be kept beside it. **Safeguards.** Iceberg's identifier fields aren't enforced, so they prove nothing. A dependency that sketches suggest must be checked on the data before it is used.

### 7. Window rewrites

[Window Function Optimization](https://www.vldb.org/pvldb/vol19/p3525-lindner.pdf) reports up to 40.7 times on single queries for these:

- frames that amount to the whole partition become a grouping;
- filters on a window's result become filters below it;
- windows with related bounds are evaluated together.

There are no TPC-DS numbers. The second is built: filters on partition columns go below the window, and those on a rank through L13. The first is built where repeated rows don't count (`pkg/engine/whole.blood`): over TPC-DS SF10, distinct totals by store and item, 5.2 million of 28.8 million rows, went from 3.5 to 1.1 seconds, and those by item, 102,000, from 2.5 to 0.25.

### 8. Estimates clipped to bounds, and sizes remembered

[How Out-of-Bounds Are Your Cardinality Estimates?](https://www.vldb.org/pvldb/vol19/p4510-stoian.pdf) clips each join estimate to what is provably possible. It is cheap insurance for our estimates from bounds.

[Ultron](https://www.vldb.org/pvldb/vol19/p4358-marcus.pdf) keeps the true sizes of past runs by a hash of the plan and the logarithm of the input sizes. Of the queries whose join choice changed, 86% improved, by a median of 25%. Iceberg's snapshots say exactly when a remembered size is out of date.

[Databricks](https://vldb.org/pvldb/vol17/p3947-bu.pdf) replans at the end of each stage from true sizes. Iceblood already orders joins from true sizes of small inputs (J12).

### 9. Row groups that match in full

[Pruning in Snowflake](https://arxiv.org/abs/2504.11540) also marks partitions where every row matches. A LIMIT can then stop after those alone, and a top-N has a bar before it reads anything. Our top-N already reads its most promising page first and has a bar after that, so it would save one page. A LIMIT doesn't yet start with the groups that P7 proves to match in full. **Safeguard.** Rows removed by deletes don't count.

### 10. A cache that weighs size and latency

[Cache replacement in cloud OLAP](https://arxiv.org/abs/2611.33977) finds a miss on S3 costs about 45 ms plus 12 ms a MiB, so small ranges are worth more a byte than large ones. Its policies weigh that. Ours is a segmented LRU. [SAP HANA's lakehouse engine](https://www.vldb.org/pvldb/vol18/p4831-ritter.pdf) found no policy clearly best and gained more from size. Its metadata cache alone cut run time to 32%. So this matters only once data outgrows the cache.

### 11. Totals before the join

See [above](#totals-before-the-join). [Partial Partial Aggregates](https://arxiv.org/abs/2603.26698) pushes only the per-batch part down. It predicts a batch's reduction as `d × (1 − e^(−B/d))` for `d` keys and `B` rows, which is a test we could use, but it has no benchmarks. [Guarded aggregates](https://www.vldb.org/pvldb/vol18/p1398-selzer.pdf) avoid the join's output where grouping needs one table only: 1.08 times on TPC-H, 1.02 on TPC-DS, 24 on STATS.

**Verdict.** Only with an off switch while running, and only from many hundreds of rows a key. Better distinct counts (3) come first, since they decide it.

### 12. Partial totals kept in Puffin

[JetStream](https://arxiv.org/abs/2610.20527) writes an engine for each workload and gains much from totals prepared per month and from prefix sums. [Bespoke OLAP](https://arxiv.org/abs/2603.02001) and [GenDB](https://arxiv.org/abs/2603.02081) do the same with layouts. The generated code isn't for us, but the data structures could be: totals per file and month in a Puffin sidecar would answer matching groupings without reading data. This is our idea, not theirs, and untested. **Safeguards.** One entry a data file, ignored when that file has deletes. It must be made by an explicit command and not for a benchmark's queries.

## Read and set aside

| Paper | Claim | Why not now |
|---|---|---|
| [SplitJoin](https://www.vldb.org/pvldb/vol19/p2045-he.pdf) | A plan each for common and rare keys | Tested on cyclic graph queries only |
| [The Data World Is Not Flat](https://www.vldb.org/pvldb/vol19/p3006-lehner.pdf), [linear-chained tables](https://mail.vldb.org/cidrdb/papers/2025/p21-gro.pdf), [FFX](https://arxiv.org/abs/2609.09002) | Join results kept factorized | Pays from about 12 matches a key and loses on key joins, which is what star schemas have. Worth another look for graph-like joins |
| [Shredded Yannakakis](https://www.vldb.org/pvldb/vol18/p2413-vansummeren.pdf) | No join blows up | 0.40 times at worst; predicate transfer gives most of it |
| [POLAR](https://www.vldb.org/pvldb/vol17/p1350-justen.pdf) | Routes batches between join orders: 1.9 times on skewed SSB | 0.99 on plain SSB; our orders already use true sizes |
| [Unchained tables](https://db.in.tum.de/~birler/papers/hashtable.pdf), CAMEL (EDBT 2026), [tiny pointers](https://www.vldb.org/pvldb/vol19/p2168-tang.pdf) | Faster or smaller join tables | `Groups` has tags and reads a batch's first slots together already |
| [Saving Private Hash Join](https://www.vldb.org/pvldb/vol18/p2748-kuiper.pdf) | Joins that degrade gently past memory | Our spilling follows DuckDB, where this comes from |
| [CrocSort](https://www.vldb.org/pvldb/vol19/p2978-otaki.pdf), [F5](https://arif-arman.github.io/papers/F5_icde_26.pdf) | External sort; 226 million keys a second with AVX-512 | Sorting isn't a leading cost in our profiles |
| [Selective late materialization](https://people.iiis.tsinghua.edu.cn/~huanchen/publications/slm-vldb25.pdf) | Chosen per column, 10.9% on TPC-DS | Partly there (R11, C10). Next in line after the ranking, with J11 |
| [Data chunk compaction](https://yimingqiao.github.io/files/data-chunk-compaction-sigmod25.pdf) | Merge sparse batches, 6.1% on TPC-DS | Measured, see [sparse batches](#sparse-batches): nothing to win |
| [LIKE matching](https://arxiv.org/abs/2608.23307), token tables for strings | Faster wildcards | C9 already searches whole columns; passed to the search work |
| [Automatic liquid clustering](https://www.vldb.org/pvldb/vol19/p4023-liang.pdf) | Chooses clustering keys from 30 days of scans; half of 10,000 tables improved, 3% got worse | Needs a service that watches queries. Relevant to U5 and U6 |

## Limits

- Papers were read through a tool that answers questions about a page, so details of a proof or a figure may be missed. Read the paper itself before building.
- We read no code of these papers. Check for it before building.
- **Couldn't be read:** the DaMoN 2026 programme, the contents of PVLDB volume 20, and arXiv 2612.37274.
- **Seen, not read:** PTO (a table optimizer for lakehouses), workload-aware incremental reclustering, LZ4 for queries, FastCompose, OptFSST, "Know Thy State" (CIDR 2027), "Reports of mmap()'s Death" and [Smart Compaction](https://arxiv.org/abs/2608.08639).
- Everything measured is at scale factor 10 on one machine. TPC data is uniform, which hides what skew does to ideas 2, 4 and 5.
- TPC-DS Q39 printed different output from run to run on main as well. The cause isn't known, and the trial didn't bring it.
