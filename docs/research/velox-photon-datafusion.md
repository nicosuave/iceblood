# Velox, Photon and DataFusion

*Written on 24 December 2026. Covers Velox with Presto and Gluten, Databricks Photon, and Apache DataFusion with arrow-rs and Comet: remote Parquet and Iceberg scans, expressions, joins and aggregation. Memory accounting and `count(DISTINCT)` are in [memory](memory.md). What iceblood does for each technique is in [the list](../research.md).*

Only techniques that iceblood lacks or does worse are described. Numbers under [What was measured](#what-was-measured) are ours. **Every other speedup is its authors' own and was not reproduced.** "Open" marks a pull request that wasn't merged on the day of writing.

- [Ranking](#ranking)
- [What was measured](#what-was-measured)
- [Joins](#joins)
- [Scans](#scans)
- [Sorting and aggregation](#sorting-and-aggregation)
- [Photon](#photon)
- [Already covered or set aside](#already-covered-or-set-aside)
- [Sources and limits](#sources-and-limits)

## Ranking

By expected gain on remote Iceberg tables: bytes and round trips first, then CPU. The first four rest on measurements, the rest is judgement. V numbers are the rows of [the list](../research.md#velox-photon-and-datafusion).

| # | Row | Technique | Source | Iceblood at `fee043c` |
|---:|---|---|---|---|
| 1 | V1 | [Runtime bounds from computed build columns and semi joins](#runtime-bounds-from-range-conditions) | DuckDB dynamic filters | Bare columns of inner joins only. 82 of 82 row groups read where 1 is needed. [#375](https://github.com/nicosuave/iceblood/pull/375) (open) adds it |
| 2 | V2 | [Range joins](#range-joins) | DuckDB `IEJoin`, DataFusion [23741](https://github.com/apache/datafusion/pull/23741) (open), Databricks | All pairs: 92 times slower than DuckDB on 1M points and 5,000 intervals |
| 3 | V3 | [Residual semi and anti joins stop at the first passing match](#early-exit-in-semi-and-anti-joins) | DataFusion [28163](https://github.com/apache/datafusion/pull/28163) (open) | All pairs: 36 s against 44 ms at a fan-out of 10,000 |
| 4 | V4 | [Footers decoded for the needed columns only](#partial-footer-decoding) | arrow-rs `ParquetMetaDataOptions` | Every column chunk is decoded: 1.7 times DuckDB's time on 1,000 columns |
| 5 | J11 | [Lazy columns past joins](#lazy-columns-past-joins) | Velox `LazyVector` | Missing, except below a `LIMIT` with text |
| 6 | L5 | [No sort for sorted files that don't overlap](#sort-elimination) | DataFusion [sort pushdown](https://datafusion.apache.org/blog/2026/07/20/sort-pushdown/) | Missing |
| 7 | E3 | [Fragment results cached by plan and split](#fragment-result-cache) | Presto `FileFragmentResultCacheManager` | Missing |
| 8 | V5 | [ALP, and tolerance of unknown encodings](#alp-and-unknown-encodings) | arrow-rs, Parquet format | One ALP column makes the whole file unreadable |
| 9 | V6 | [Partition transforms prove filters](#partition-values-that-prove-a-filter) | Velox `6be32f4` | Identity partitions only. Costs a footer per file for `count(*)` without column bounds |
| 10 | V7 | [Page indexes of surviving row groups only](#page-indexes-after-pruning) | DataFusion [28502](https://github.com/apache/datafusion/pull/28502), [28330](https://github.com/apache/datafusion/pull/28330) (open) | Requested for every row group of the file |
| 11 | V8 | [Sorted input isn't sorted again](#presorted-input) | Velox `6e4aa83` | Sorted in full: 1.7 times DuckDB's time |
| 12 | V9 | [Dense ids for scattered group keys](#dense-ids-for-group-keys) | Velox `VectorHasher` | Packs by range only (L17, L23) |
| 13 | V10 | [Aggregates computed while decoding](#aggregation-inside-the-decoder) | Velox `ValueHook` | Batches are materialized first |
| 14 | J10 | [Wider probe windows, accumulators prefetched](#probe-windows) | Velox `5d809f1`, `d9a0c1c` | First slot of each row only |

## What was measured

Iceblood at `fee043c` against DuckDB 2.0.1, 4 threads, local Parquet, best of 3, process start excluded, answers equal. `tests/engine-gaps/gaps.py`. The machine has 4 virtual cores; short times vary by 10% to 20% between runs.

| Query | Iceblood | DuckDB |
|---|---:|---:|
| 1M points in 5,000 disjoint intervals | 12,788 ms | 138 ms |
| 100,000 points in 100,000 intervals | over 40 s | 57 ms |
| Equality and `BETWEEN`, fan-out 500, 1M rows a side | 2,358 ms | 1,347 ms |
| `EXISTS` with `=` and `<>`, 1M rows, fan-out 10 | 64 ms | 83 ms |
| The same, fan-out 100 | 311 ms | 56 ms |
| The same, fan-out 1,000 | 2,866 ms | 46 ms |
| The same, fan-out 10,000 | 36,185 ms | 44 ms |
| `sum` over 10M rows by `row_number()` on a sorted key | 366 ms | 218 ms |
| The same on a random key, with `k` instead of a second column | 311 ms | 419 ms |
| One of 1,000 columns, 100 row groups, 11.2 MB footer | 242 ms | 140 ms |
| One of 10 columns, 100 row groups | 8 ms | 5 ms |

The two sort queries read different columns, so they compare the engines, not sorted with random input.

Row groups of a 10M-row sorted file that a join with three intervals reads:

| Condition | Read | Bytes |
|---|---:|---:|
| `k >= s.lo AND k < s.hi` | 1 of 82 | 0.5 MB |
| `k >= s.lo + 5000000 AND k < s.hi + 5000000` | 82 of 82 | 40 MB |
| The first condition in `EXISTS` | 82 of 82 | 40 MB |
| The first condition, with intervals far apart | 82 of 82 | 40 MB |

DuckDB reads 1 of 82 in the second case, by its plan. Its plans for the last two weren't inspected.

## Joins

### Runtime bounds from range conditions

`learn_ranges` in `pkg/engine/region.blood` turns `a.x < b.y` into a bound on `a.x` once `b` is finished, but only where `b.y` is a bare column. DuckDB takes the minimum and maximum of whatever the build side computes. [#375](https://github.com/nicosuave/iceblood/pull/375) evaluates the expression over the finished table and covers `EXISTS`.

**Safeguards.** Joins that keep unmatched probe rows (anti, left, mark) can't use the bounds. An expression that fails gives no bound instead of an error.

**Beyond the sources:** none of these engines passes more than one envelope for a range condition. Intervals that lie far apart, such as campaigns or sessions joined to events, have an envelope over the whole table. Merging the intervals and passing the disjoint ranges would let the third query of the table above read 3 row groups. E2 proposes the same representation for equality keys.

### Range joins

A join without an equality is planned as a join "on nothing": every pair is formed and then filtered. Three designs:

- **DuckDB** uses `IEJoin` for two or more inequalities and a piecewise merge join for one. Both sort both sides.
- **DataFusion** has a piecewise merge join behind `enable_piecewise_merge_join`, off by default ([`config.rs`](https://github.com/apache/datafusion/blob/536bc4a6dec9901b005e36e42dde4014a57d52f2/datafusion/common/src/config.rs#L1855)). `IEJoinExec` ([23741](https://github.com/apache/datafusion/pull/23741), open, off by default) sorts by both conditions, computes the permutation between the orders and scans a hierarchical bitmap. It covers inner joins with exactly two inequalities, partitions by equality keys if there are any, and doesn't spill.
- **Databricks** splits the values into bins of equal width and compares rows whose bins overlap ([range join optimization](https://docs.databricks.com/aws/en/optimizations/range-join)). The width comes from a hint or a setting, or in Databricks SQL from a sample of the intervals.

**Safeguards.** Nulls match nothing. NaN and signed zeros need a total order that agrees with the comparison. Volatile conditions never drive the join. Further conditions are residuals. Output is emitted in bounded batches, since the result can still be quadratic.

**For iceblood:** the ASOF index (J34) is already sorted by one bound inside each equality key, so a build side probed by binary search, with the other bound checked over the remaining run, covers short intervals without a sort of the probe side. That keeps the scan streaming. Long overlapping intervals need the bitmap of `IEJoin` or a tree over the second bound. This is a proposal; nothing was built.

### Early exit in semi and anti joins

With a residual condition, `pkg/exec/worker.blood` forms all pairs of a probe row, even after one has passed, so the cost is probe rows times fan-out. DataFusion [28163](https://github.com/apache/datafusion/pull/28163) retires a row at its first passing match: 33.1 to 9.8 ms for `<>` at a fan-out of 10. DuckDB joins the distinct pairs of correlated columns instead and marks the rows afterwards, which is why its time doesn't grow above.

**Safeguard.** The authors measure 20% to 21% more time where `=` passes for few rows, so rounds per row should start small and grow while rows stay undecided.

Early exit doesn't help rows without any passing match. For one residual `<`, `<=`, `>`, `>=` or `<>` against a build column, that column's minimum and maximum per key decide the row at once. This is our inference, not taken from a source.

### Lazy columns past joins

Velox passes unloaded columns as [`LazyVector`](https://github.com/facebookincubator/velox/blob/26ce8ec63c10e2d56b96d2554adcbb0b7f24b634/velox/vector/LazyVector.h) and decodes them at first use, for the rows that are left. The file reader has to stay at the batch until then. The remote gain depends on fetching, not decoding: Velox tracks for each column how much of what it requested was used (`ScanTracker`) and stops prefetching columns whose share is low. Iceblood decides once per scan (C16 and `payload_later`), before joins above the scan have dropped rows. J11 is the row; the [ClickHouse and StarRocks write-up](clickhouse-starrocks-execution.md#late-materialization-across-joins) has the design that suits a remote store better, which fetches by row position after the join.

## Scans

### Partial footer decoding

`decode_column_metadata` in `pkg/parquet/meta.blood` decodes all fields of every column chunk and allocates its path, encodings and statistics. For 100,000 chunks, opening the table takes 185 of 248 ms, on one core: about 1.9 µs a chunk. By extrapolation, 1,000 files of 300 columns and 4 row groups cost 2 core seconds, whatever the query reads.

arrow-rs [`ParquetMetaDataOptions`](https://github.com/apache/arrow-rs/blob/96f178a7149e00b814c1c7ce2c4fcdc9b2cdfb57/parquet/src/file/metadata/options.rs) takes a policy each for column statistics, encoding statistics and size statistics (keep all, skip all, or skip all but given columns), and a schema known from another file.

**Safeguards.** Offsets and sizes of all chunks stay, since they position the others. A cached partial footer must record which columns it covers. A supplied schema must be compared with the file's.

### ALP and unknown encodings

ALP (encoding 10) stores `FLOAT` and `DOUBLE` as scaled integers with exceptions. The format lists it as [preview](https://parquet.apache.org/docs/file-format/implementationstatus). arrow-rs reads and writes it, and DataFusion 56 writes it on request. An open arrow-rs prototype evaluates range filters on the encoded integers ([12469](https://github.com/apache/arrow-rs/pull/12469)).

`encoding_from_i32` rejects codes it doesn't know while decoding the footer, so a file with one ALP column fails for queries that never read it. DuckDB 2.0.1 fails too. The error belongs to the first page decoded with that encoding. This matters for every future encoding, and is independent of an ALP decoder.

### Partition values that prove a filter

Velox [`6be32f4`](https://github.com/facebookincubator/velox/commit/6be32f4) lets the planner name fields whose filters the split's partition value already enforces, such as a whole-day range under `day(ts)`. The reader then disables the filter and doesn't read the column for it. Dynamic filters on that column must stay on, as they arrived later.

`column_all_match` in `pkg/iceberg/manifest.blood` uses partition values of identity transforms only, and column bounds otherwise. Bounds can be missing: Iceberg writers keep them for the first 100 columns by default.

**Measured:** three day partitions of a table without bounds, over simulated S3 (`tests/engine-gaps/partitions.py`). `sum(v)` reads the same bytes as with bounds, since the footer's statistics prove the filter. `count(*)` needs footers instead of the manifest alone: 739 KB instead of 467 KB, and one more request at this size. So the gain is a footer per file, for counts on tables without bounds.

**Safeguard.** A null source value lands in the null partition, so a non-null partition value also proves that no row is null. Partition values from old writers for times before 1970 may be one too high.

### Page indexes after pruning

`index_ranges` in `pkg/scan/unit.blood` asks for the indexes of the needed columns in every row group, before row group statistics are applied. DataFusion [28502](https://github.com/apache/datafusion/pull/28502) asks only for groups that survive: 28,393 to 5,052 bytes for two values in 32 groups. [28330](https://github.com/apache/datafusion/pull/28330) checks Bloom filters first. Here the indexes usually arrive with the footer, so this helps only large files with many row groups, and running Bloom filters first would add a round trip.

### Fragment result cache

Presto keys the output of a leaf fragment by its serialized canonical plan and the split ([`FileFragmentResultCacheManager`](https://github.com/prestodb/presto/blob/03945a750a16922998e37c03c405adccac35fa37/presto-main-base/src/main/java/com/facebook/presto/operator/FileFragmentResultCacheManager.java)). A partial aggregation over an unchanged file is then read from local disk. Defaults: 10,000 entries, 2 days, 500 MB an entry, 1 GB of writes in flight, 100 GB in total. A write that would pass a limit is dropped, not queued, and an unreadable file counts as a miss.

This is E3 with a different source. For iceblood the key would be the data file, its delete files and the plan with all runtime filters. It pays only on repeats.

### Map keys pruned in the scan

Gluten [`6fb23c7`](https://github.com/apache/incubator-gluten/commit/6fb23c7) passes the literal keys that a query reads from a map to the Parquet scan, which drops other entries while decoding. It saves CPU and memory, no bytes. `sum(m['k7'])` over 200,000 maps of 50 keys takes iceblood 230 ms and DuckDB 136 ms, from single runs outside the script. Not ranked: we didn't establish how much of that is entries that pruning would drop.

## Sorting and aggregation

### Sort elimination

DataFusion orders files by their bounds and drops the sort when each file is declared sorted and `max` of one is at most `min` of the next ([sort pushdown](https://datafusion.apache.org/blog/2026/07/20/sort-pushdown/)). The authors report 2.1 times on full sorts and 27 to 49 times with a `LIMIT`. For remote tables, the output then streams, and a window or merge above needs no copy of its input. Iceblood already gets most of the `LIMIT` gain by its bar (L2, L3). L5 is the row.

**Safeguards.** Every file's sort order must be declared and equal to the query's in direction and null placement. Bounds must be exact, not truncated. Reading in order limits parallelism, so DataFusion buffers a few row groups ahead.

### Presorted input

Velox [`6e4aa83`](https://github.com/facebookincubator/velox/commit/6e4aa83) compares 10 sampled rows and, if they rise, every neighbour; if all rise, it skips the sort. 1M rows with equal keys go from 343 to 21 ms, and the worst case adds 6 ms per 1M rows. `pkg/exec` has such a check for grouping (`rises`), not for sorts and windows. Tables sorted by time and queried with windows by time have this shape.

### Dense ids for group keys

[`VectorHasher`](https://github.com/facebookincubator/velox/blob/26ce8ec63c10e2d56b96d2554adcbb0b7f24b634/velox/exec/VectorHasher.h#L136) maps a key column to small integers, by its range or by a table of up to 100,000 distinct values. Several columns then combine into an array index or one 64-bit key. Iceblood packs by range and by dictionary id for text, so scattered integers, such as hashed ids with few distinct values, don't pack. The mode has to be left when new values overflow the table, which rehashes all groups.

### Aggregation inside the decoder

Velox passes a [`ValueHook`](https://github.com/facebookincubator/velox/blob/26ce8ec63c10e2d56b96d2554adcbb0b7f24b634/velox/vector/LazyVector.h#L36) to the column reader, which adds each decoded value to its group's accumulator without materializing a vector. Only for `sum`, `min` and `max` of one plain column that nothing else has loaded. CPU only.

### Probe windows

[`5d809f1`](https://github.com/facebookincubator/velox/commit/5d809f1) keeps 64 probe rows in flight instead of 4 (2 to 3 times in a microbenchmark), and [`d9a0c1c`](https://github.com/facebookincubator/velox/commit/d9a0c1c) prefetches the accumulator of the matched row (TPC-H SF300: Q17 -5.3%, Q18 -6.8%). `AdaptivePrefetch.h` measures 16 iterations and picks a look-ahead of 4 to 32. Blood has no prefetch intrinsic, and loading heads early gave 0% to 2% on string tables here, so this ranks last.

## Photon

Closed source. From the [SIGMOD 2022 paper](https://www.databricks.com/wp-content/uploads/2022/07/Photon-A-Fast-Query-Engine-for-Lakehouse-Systems.pdf), the [adaptive execution paper](https://www.cs.cmu.edu/~15721-f24/papers/AQP_in_Lakehouse.pdf), Databricks' documentation and its posts. Nothing here could be checked in code.

| Technique | Claim | Iceblood |
|---|---|---|
| Batch-level adaptivity: kernels for batches without nulls, without inactive rows, all ASCII | Part of 4 times on average, 23 at most, over Databricks Runtime on TPC-H SF3000 | Built (X rows) |
| Sparse batches compacted before a hash probe | TPC-DS Q24: 120 to 76 s | Measured, not worth it (K11) |
| UUID text as 128-bit integers in shuffles, chosen per batch | 1,715 to 763 MB, about 15% end to end | Missing. Applies to spill files and to UUID text as a group key |
| Adaptive plans: stages cancelled once a side proves empty, join sides switched, filters added by cost | 1.72 times on TPC-H, 1.21 on TPC-DS, both SF3000 | Mostly built (J12, replanning) |
| [Predictive I/O](https://docs.databricks.com/gcp/optimizations/predictive-io): a model of the chance that rows match, and of where the next match lies, decides when to read other columns | No reproducible number | `payload_later` decides from sampled coverage. The documentation doesn't give the model |
| Range joins by bins, spatial joins by an R-tree | [Spatial joins](https://www.databricks.com/blog/2025-review-databricks-sql-faster-every-workload) up to 17 times faster from 2024 to 2025 | V2 |

## Already covered or set aside

- **Built here as well:** group keys as array indexes, top-N bars on row groups, exact and Bloom join filters, dictionary page pruning, footers read ahead, coalesced reads, deletion vectors without expansion, ASCII paths, `BYTE_STREAM_SPLIT`, grouping of sorted runs.
- **Aggregate output as a join key** (DataFusion [28216](https://github.com/apache/datafusion/pull/28216), open; TPC-H Q2). Run on the same shape: the outer keys filter the inner table before grouping, and the minimum filters the second scan. 80 ms against DuckDB's 100.
- **Null-safe keys** (Velox `48c253a` fixed exact key filters that dropped null keys) **and signed zeros** in filters and joins. `INTERSECT`, `IS NOT DISTINCT FROM` and `-0.0 = 0.0` gave the right answers.
- **Static key bounds through joins** (DataFusion [27633](https://github.com/apache/datafusion/pull/27633), open): intersects exact bounds at planning; TPC-DS Q2 -17.7%, Q59 -13.6%. Here runtime keys do this once the small side is read. Not measured for joins of two large tables.
- **Adaptive placement of filters** (DataFusion [25727](https://github.com/apache/datafusion/pull/25727), closed unmerged): compares unread bytes in 64-row windows without a match with the cost of another decoding stage, with 10% hysteresis. `payload_later` makes the same comparison from sampled coverage.
- **Split offsets** (I12): footers are needed anyway.
- **Bucket-wise joins** (Iceberg storage-partitioned joins, DataFusion [25421](https://github.com/apache/datafusion/issues/25421)): avoid a shuffle, which one machine doesn't have. What remains is a smaller hash table per bucket.
- **Hyperthreads:** a DataFusion experiment ([27985](https://github.com/apache/datafusion/pull/27985)) ran TPC-H SF100 about 12% faster with one worker a physical core than one a thread, on 16 cores. Relevant to the default of `--workers`; not measured here.

## Sources and limits

| Project | Commit |
|---|---|
| [Velox](https://github.com/facebookincubator/velox) | `26ce8ec6` |
| [Presto](https://github.com/prestodb/presto) | `03945a75` |
| [Gluten](https://github.com/apache/incubator-gluten) | `f6678742` |
| [DataFusion](https://github.com/apache/datafusion) | `536bc4a6` |
| [Comet](https://github.com/apache/datafusion-comet) | `6cbd07f8` |
| [arrow-rs](https://github.com/apache/arrow-rs) | `96f178a7` |
| [iceberg-rust](https://github.com/apache/iceberg-rust) | `892e78ad` |

History was read from May to December 2026, by commit titles for Velox, Presto, Gluten, Comet and iceberg-rust and by pull request titles for DataFusion and arrow-rs, then in full where a title looked relevant. Work described only in its text can have been missed. The Photon papers and posts were read as extracted text, without their figures.

Our measurements are on generated local files with one shape each. They show how the cost grows, not how often real queries have that shape: no TPC-H query has a join on inequalities alone.
