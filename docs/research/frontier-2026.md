# Frontier engines and papers (2025–2026)

*Written on 24 December 2026. Covers net-new 2024–2026 execution, caching, storage, and optimizer techniques across DuckDB 2.1, ClickHouse 25.3–26.12, Meta Velox/Nimble, Trino, Polars 2.0–2.2, DataFusion 43–57, Umbra/CedarDB, StarRocks 3.5–4.2, Apache Doris 4.0–4.2, commercial cloud warehouses (Snowflake, Firebolt, Redshift, BigQuery), and 2024–2026 SIGMOD/PVLDB/CIDR/OSDI/EDBT/DaMoN/DBPL/BTW/arXiv papers that are not yet tracked in earlier write-ups. Status rows live in [research.md](../research.md#frontier-engines-and-papers-20252026) (`FR1`–`FR25`).*

**How to read the numbers.** Except where explicitly cross-referenced to `iceblood` runs in [duckdb-2.1.md](../benchmarks/duckdb-2.1.md) or [academic.md](academic.md), **every speedup, memory reduction, and I/O figure below is its source authors' own and was not reproduced here.** Every section lists the exact safeguards required before adoption and the limits of applying the technique to `iceblood`'s single-node, Iceberg/Parquet, Blood-compiled architecture.

- [DuckDB 2.1](#duckdb-21)
- [ClickHouse 25.3–26.12](#clickhouse-2532612)
- [Meta Velox (2025–2026), Nimble and Trino](#meta-velox-20252026-nimble-and-trino)
- [Polars 2.0–2.2 and DataFusion 43–57](#polars-2022-and-datafusion-4357)
- [Umbra/CedarDB, StarRocks, Doris and cloud warehouses](#umbracedardb-starrocks-doris-and-cloud-warehouses)
- [Transcoded caches and 2024–2026 papers](#transcoded-caches-and-20242026-papers)
- [Safeguards and traps](#safeguards-and-traps)
- [Limits](#limits)

---

## DuckDB 2.1

In our local TPC-DS SF10 benchmark ([duckdb-2.1.md](../benchmarks/duckdb-2.1.md)), DuckDB 2.1 alpha (`168f583e39`) gained **+21% geometric mean** over DuckDB 2.0.1 (+6% on TPC-H SF10), with large single-query jumps on TPC-DS Q22 (6.26x), Q2 (2.63x), Q59 (2.38x), Q15 (1.67x), Q41 (1.60x), Q93/Q95 (1.48x), and TPC-H Q21 (1.85x) and Q9 (1.47x). Plan inspection and DuckDB's merged PR history attribute those gains — plus several allocator and decoding improvements — to the following mechanisms.

### Exported-state ROLLUP pushdown and cascading (`#28790`, `#23287`)

- **Mechanism.** DuckDB previously evaluated each grouping set of a `ROLLUP`/`CUBE`/`GROUPING SETS` independently from base rows. [DuckDB #23287](https://github.com/duckdb/duckdb/pull/23287) cascades rollups via a CTE over the finest grouping level, and [DuckDB #28790](https://github.com/duckdb/duckdb/pull/28790) extends `PartialAggregatePushdown` so decomposable aggregates export intermediate aggregate states below joins for `ROLLUP`/`CUBE`/`GROUPING SETS`, merging those states above the join (driving our measured **6.26x** on TPC-DS Q22).
- **Safeguards.** Decomposable aggregates only (`count`, `sum`, `min`, `max`, `avg` via `(sum, count)`); no `DISTINCT`, `FILTER`, or `ORDER BY` inside the aggregate; arguments drawn from one join side; disallow fallible arithmetic (including 128-bit/38-digit sums that can overflow on rows a later join drops, `#28573`); gate on sufficient input-to-key reduction (DuckDB uses >=4 rows/key).
- **For `iceblood` (`FR11`, `J14`).** `iceblood` already cascades grouping sets from the finest level (`L7`, `merge_sets`) and pushes aggregates below the right side of left joins (`J14`), but lacks inner-join partial-agg pushdown with a runtime off-switch. Hand-rewriting Q22 in [academic.md](academic.md#totals-before-the-join) yielded 2.4x while regressing Q04/Q11/Q74, so adoption requires a runtime off-switch (see `PPA` below).

### Conditional `CASE` to `FILTER` rewrite and shared `FILTER` evaluation (`#28799`, `#28264`)

- **Mechanism.** [DuckDB #28799](https://github.com/duckdb/duckdb/pull/28799) rewrites `agg(CASE WHEN c THEN x [ELSE NULL] END)` to `agg(x) FILTER (WHERE c)` so aggregate states update only on matching rows (driving **2.63x** on Q2, **2.38x** on Q59, and 1.22x–1.39x across Q43, Q50, Q62, Q72, Q99). [DuckDB #28264](https://github.com/duckdb/duckdb/pull/28264) evaluates identical `FILTER` predicates once per chunk and shares the resulting selection vector across every aggregate that uses that filter.
- **Safeguards.** Only when `ELSE` is omitted or `NULL` (or `ELSE 0` for `SUM` only if empty-group semantics are preserved — note `SUM(CASE WHEN c THEN x ELSE 0 END)` returns `0` on empty/all-false groups whereas `SUM(x) FILTER (WHERE c)` returns `NULL`); never rewrite if `x` can throw on rows where `c` is false/null unless evaluation of `x` is also masked by `c`; ignore `COUNT(CASE WHEN c THEN 1 ELSE 0 END)` where non-null `ELSE` counts rows.
- **For `iceblood` (`FR11`, `L30`, `L34`).** `iceblood` pivots >=4 constant `CASE` branches (`L30`) and lifts global `FILTER` ORs without `GROUP BY` (`L34`), but evaluates general `CASE` expressions unconditionally across all 4,096 rows and updates `SumReal`/`Min`/`Max` even for filtered-out rows (`pkg/exec/state.blood`). Rewriting `CASE`→`FILTER` plus shared filter bitmasks and sparse-null aggregate loops directly closes this gap.

### `TOP_KEY_FILTER` pushed over joins (`#28809`)

- **Mechanism.** [DuckDB #28809](https://github.com/duckdb/duckdb/pull/28809) derives a dynamic top-key bound for `GROUP BY k ORDER BY k LIMIT n` (keeping the `n`-th distinct key in a shared structure) and pushes that filter down through joins into base table scans (reported up to **22.6x**; hits 9 TPC-DS queries: Q15, Q17, Q35, Q41, Q43, Q50, Q62, Q69, Q99).
- **Safeguards.** No `HAVING`, no `GROUPING SETS`, and the `ORDER BY` prefix must match `GROUP BY` keys (not an aggregate). Through joins, the bound may only be tightened from rows that survived the join (not unjoined scan rows), must be inclusive on ties if further sort keys exist, and must respect `NULLS FIRST`/`LAST` and total ordering (exclude unsorted `NaN` floats).
- **For `iceblood` (`FR13`, `L24`, `JR13`).** `iceblood`'s `first_groups` (`L24`) already outperforms DuckDB on single-table scans by pruning files and pages before decode, but stops at any join. Extending `ScanOrder.distinct` across inner/left joins (tightening the bar only after join survival) closes all 9 TPC-DS queries.

### Compressed dictionary probing and small-build dictionary emission (`#22789`, `#22340`, `#28718`)

- **Mechanism.** When a probe key column arrives as a dictionary vector (`D` distinct entries across `N` rows), [DuckDB #22789](https://github.com/duckdb/duckdb/pull/22789) and [#22340](https://github.com/duckdb/duckdb/pull/22340) hash and probe the join hash table once per unique dictionary entry (`D` probes instead of `N`, reported **2.39x** on dictionary-encoded probes) and map probe rows through the per-entry match vector. [DuckDB #28718](https://github.com/duckdb/duckdb/pull/28718) emits small build-side payload columns as dictionary vectors over the build table's payload array instead of gathering/copying strings and wide values row by row (**6.25x** reported downstream when paired with dictionary-aware operators).
- **Safeguards.** Only profitable when `D` is significantly smaller than the active selection size (otherwise probing unused dictionary entries wastes work; guard on `dict_size < sel_len` or track active dictionary codes); multi-key joins require all key columns to share the same dictionary or combine codes only for the active subset; small-build dictionary emission requires build cardinality to fit compact 32-bit selection indices and resets if downstream operators flatten dictionaries unconditionally.
- **For `iceblood` (`FR8`, `C7`, `J7`).** Fits `iceblood`'s dictionary-ID string model directly: `pkg/parquet` already exposes per-row-group dictionaries and `J7` tests Bloom filters per dictionary entry, but `pkg/exec` joins still flatten to row-level probes and gather string IDs/payloads per matched pair.

### Unique-inner exact membership bitmaps (`#29962`, `#30110`, `#30485`)

- **Mechanism.** [DuckDB #29962](https://github.com/duckdb/duckdb/pull/29962), [#30110](https://github.com/duckdb/duckdb/pull/30110), and [#30485](https://github.com/duckdb/duckdb/pull/30485) replace general hash-bucket storage with a dense membership bitmap when an inner/semi/anti join has unique integer keys spanning a bounded range (and no build payload columns are needed, or only existence is tested). In anti joins (`#30485`), a contiguous all-ones range in the bitmap proves that every integer in `[lo, hi]` exists on the build side, allowing entire probe row groups whose `[min, max]` falls inside that gapless interval to be pruned unread (reported **1.30x** on TPC-H Q03).
- **Safeguards.** Range span must stay within a tight memory cap; nulls must be handled separately (for `NOT IN`, any null on the build side voids all anti-join output; for `ANTI`/`LEFT IS NULL`, probe nulls survive and cannot be pruned by an integer interval); gapless-interval pruning requires an exact, complete build side (never a Bloom filter or sampled/partial build).
- **For `iceblood` (`FR9`, `J3`, `JR9`).** `J3` already builds bitmaps for close integer runtime filters and `J48` uses concise rank bitmaps for join indexes, but `JR9` (gapless-interval anti-join row-group pruning) and bucketless unique-inner membership joins are missing.

### `BlockAllocator`, `AllocationCache`, `MADV_HUGEPAGE`, and `CVE-2026-97945` (`#27472`, `#27520`, `#25869`, `#28267`)

- **Mechanism.** [DuckDB #27472](https://github.com/duckdb/duckdb/pull/27472) and [#27520](https://github.com/duckdb/duckdb/pull/27520) introduce a custom `BlockAllocator` and per-thread/global `AllocationCache` for large query allocations, bypassing general-purpose `malloc` fragmentation and page-fault churn (source reports **-12.9% TPC-H**, **-14.5% TPC-DS**, and **-62.8% ClickBench RSS**). [DuckDB #25869](https://github.com/duckdb/duckdb/pull/25869) issues `MADV_HUGEPAGE` specifically on large join hash-table pointer arrays to cut TLB misses on random probes without enabling global THP bloat.
- **Safeguard (`CVE-2026-97945`, `#28267`).** [DuckDB #28267](https://github.com/duckdb/duckdb/pull/28267) mitigates a Linux kernel memory-corruption bug (`CVE-2026-97945`) triggered when `MADV_FREE` interacts with Transparent Huge Pages (THP) during split/reclaim. When THP/`MADV_HUGEPAGE` is enabled on Linux, allocators **must not** use `MADV_FREE`: configure jemalloc with `muzzy_decay_ms:0` and release memory strictly with `MADV_DONTNEED`.
- **For `iceblood` (`FR23`, `MM13`, `S10`).** Directly addresses `iceblood`'s `MM13` page-pool gap, `events` `correlated_few` RSS deficit (746–797 vs. 587–645 MB), and macOS `xzone` retention. Any THP adoption (`S10`, `apps/iceblood/pages.blood`) must enforce the `MADV_FREE`-ban safeguard.

### Roaring forward-skip cursor, singleton dictionary `CONSTANT`, and interleaved aggregate probing (`#30720`, `#30361`, `#29593`)

- **Roaring forward-skip cursor (`#30720`).** [DuckDB #30720](https://github.com/duckdb/duckdb/pull/30720) caches the current container index and offset in a stateful cursor when scanning/probing sorted row IDs against a Roaring bitmap, turning repeated binary searches into `O(1)` forward advances. Directly applies to `pkg/bitmap` (`D7`) during Iceberg delete-vector application (`FR17`).
- **Singleton dictionary `CONSTANT` (`#30361`).** [DuckDB #30361](https://github.com/duckdb/duckdb/pull/30361) promotes any 1-entry Parquet dictionary page directly into a `CONSTANT` vector, bypassing per-row code unpacking and letting downstream filters/hashes evaluate once per batch (reported **-24% to -35%** on constant-heavy columns). Applies directly to `pkg/parquet/cursor.blood` (`FR16`).
- **Interleaved aggregate HT probing (`#29593`).** [DuckDB #29593](https://github.com/duckdb/duckdb/pull/29593) pipelines multiple concurrent hash-probe state machines in a single loop (prefetches next slot/payload while comparing the current one), hiding DRAM miss latency without relying on out-of-order depth alone. Already cross-referenced in `Y14`; complements fixing `Groups.find`'s double DRAM miss on misses in `pkg/exec/groups.blood`.

---

## ClickHouse 25.3–26.12

### `ColumnReplicated` for lazy 1-to-N join fanout (`#88752`, `#127911`)

- **Mechanism.** [CH #88752](https://github.com/ClickHouse/ClickHouse/pull/88752) and [#127911](https://github.com/ClickHouse/ClickHouse/pull/127911) introduce `ColumnReplicated`: when a join multiplies rows (1-to-N fanout), payload columns from the low-fanout side are wrapped as `(nested_column, index_vector)` rather than physically duplicating wide strings, arrays, or JSON blobs across the output block (source reports **1.9x** on an `orders` self-join fanout). Downstream projections and filters either operate once on the unique underlying rows or gather lazily after further filtering.
- **Safeguards.** Replicated columns must be materialized when crossing operators that mutate in place or require contiguous physical memory, and when fanout drops below 1 (e.g., selective filters where `index_vector` references a tiny fraction of `nested_column`, which would otherwise pin dead payload bytes in memory).
- **For `iceblood` (`FR8`).** `iceblood` already avoids copying text bytes via dictionary IDs, but wide `Reg.fetch` gathers on multi-match joins (`Worker.pair_up`) still copy 8-byte arrays per column per match; lazy index indirection cuts memory bandwidth on wide-payload fanout joins.

### 0.9 load-factor Robin Hood hash tables and pre-grow merge safeguard (`#125001`, `#127625`)

- **Mechanism.** [CH #125001](https://github.com/ClickHouse/ClickHouse/pull/125001) switches ClickHouse's high-cardinality aggregation and `uniqExact` hash tables to in-place Robin Hood open addressing at **0.9 load factor** (up from 0.5), cutting hash-table memory by **2x** and speeding up `uniqExact` by **4.3x** with **2.9x less RAM** by keeping probe tables inside L3/RAM instead of thrashing or spilling.
- **Safeguard (`#127625`).** [CH #127625](https://github.com/ClickHouse/ClickHouse/pull/127625) uncovered a severe regression when merging two 0.9-full Robin Hood tables: inserting directly into a destination already near 0.9 LF causes pathological displacement chains and repeated resize storms. The fix **pre-grows the destination table** using the sum (or HLL-estimated union) of source sizes before merging.
- **For `iceblood` (`FR7`, `L10`).** `Groups.slots_for` currently defaults to 12.5%–25% load factor (`size >= n*4`) with a 128 KiB floor, and `L10` only raises join tables to 67%. Adopting 0.85–0.90 LF Robin Hood (or `MultiTable` SWAR tags below) with pre-grown merge tables halves join/group memory.

### `use_columns_cache` and `apply_string_filters_during_scan` (`26.10`–`26.12`)

- **`use_columns_cache` (`26.11`/`26.12`).** Caches decoded/re-encoded Parquet column chunks in local memory/disk keyed by immutable object ETag + chunk offset, bypassing repeated Parquet decompression and RLE/dict decoding on warm S3 queries (source reports **5x–62x** on warm S3 Parquet queries). Requires strict memory budgeting and admission filtering so one-off full scans do not evict hot columns.
- **`apply_string_filters_during_scan` (`26.10`).** Pushes string equality, prefix, and substring filters directly into the Parquet `PLAIN`/`DELTA_LENGTH_BYTE_ARRAY` page decoder so non-matching strings are never copied into the output `ColumnString` arena (source reports **-98% peak RAM**, 275 MB to 5 MB, on selective string scans). Safeguard: must not drop rows read by another predicate or `OR` branch (`E6`).
- **For `iceblood` (`FR1`, `FR17`, `E6`).** Directly attacks `iceblood`'s `fallback` warm regression (Q14 171→641 ms, Q15 146→694 ms where non-dictionary `PLAIN`/`DELTA` strings ignore `sel` and copy all strings before filtering).

### `IEJoin`, parallel PK-range and multiway merge joins (`26.8`–`26.12`)

- **Mechanism.** ClickHouse added `IEJoin` for multi-inequality joins (source reports **105x** over nested-loop evaluation), parallel primary-key range-sharded merge joins (**9.1 s → 0.78 s** by splitting sorted key ranges across workers without hash builds), and multiway merge joins for chains of tables sharing a sort key.
- **Safeguards.** Range-sharded merge joins require exact non-overlapping or bounded-overlap sorted splits and fall back to hash join when key skew leaves one range dominant; `IEJoin` requires total ordering for floats (`NaN`, `-0.0`) and bounded output chunks.
- **For `iceblood` (`FR10`, `J45`, `V2`).** Iceberg tables compacted with `U5` (`sort_order`) already carry sorted files with exact min/max bounds; range-partitioned streaming merge joins avoid hash-table build RAM completely on sorted fact-fact joins.

### Time-grid `now()` condition cache (`#115522`) and shared JSON serialization (`#83777`, `#92511`)

- **Time-grid `now()` (`#115522`).** [CH #115522](https://github.com/ClickHouse/ClickHouse/pull/115522) makes sliding-window queries like `ts >= now() - INTERVAL 3 DAY` cacheable in the query condition cache by snapping `now()` to a configurable grid: **round down** when probing the cache (only reusing proven non-matching blocks for a wider/earlier window) and **round up** when writing entries (so recorded "no match" verdicts remain sound for future queries until the grid tick advances; source reports **100M → 3.2M rows** scanned on `today()-3` shapes). Off by default because aggressive grid steps widen the write predicate.
- **Shared JSON serialization (`#83777`, `#92511`).** [CH #83777](https://github.com/ClickHouse/ClickHouse/pull/83777) and [#92511](https://github.com/ClickHouse/ClickHouse/pull/92511) store typed JSON paths as shared dynamic subcolumns with a single shared-data fallback column for rare paths, eliminating per-path sparse column explosion (source reports **58x** faster and **3,300x** less RAM on wide semi-structured schemas).
- **For `iceblood` (`FR3`, `FR19`, `P15`, `EX1`, `EX5`).** Time-grid snapping fits `iceblood`'s `remember-filters.patch` (`K3`) cleanly; shared subcolumn + sparse-overflow layout directly informs `EX1` path sidecars and zero-reassembly Variant reading.

---

## Meta Velox (2025–2026), Nimble and Trino

### `FlatMapVector` and Hybrid FlatMap (Velox / Nimble, May & Oct 2026)

- **Mechanism.** Instead of storing maps as `(offsets, keys, values)` arrays where reading one key (`m['k7']`) decodes all 50+ keys per row, Velox and Nimble (`FlatMapVector`) shred map keys into independent columnar channels (`in_map` bitmask + typed value vector per distinct key). Hybrid FlatMap (Oct 2026) promotes hot/frequent keys to flat channels while routing long-tail rare keys to a traditional overflow `MapVector`, preventing schema explosion on high-cardinality key spaces. Source reports **17.3x CPU** and **1,338x I/O** reduction on selective map-key lookups over Nimble/Parquet.
- **Safeguards.** Cap promoted flat keys (e.g., top-K by frequency or fixed channel limit) and merge overflow maps on `map_keys()`/`map_entries()` full-map materialization; null map vs. absent key vs. key-mapped-to-null must remain distinct via separate row-level and `in_map` bitmasks.
- **For `iceblood` (`FR19`, `EX11`).** Directly applicable to Iceberg shredded Variant subcolumns (bypassing `variant.Maker` blob reassembly) and future Puffin/Parquet map-key pruning (currently unranked in [velox-photon-datafusion.md](velox-photon-datafusion.md#map-keys-pruned-in-the-scan)).

### Row-based wide-payload sort (Velox, Dec 2025)

- **Mechanism.** Sorting narrow `(sort_key, row_id)` pairs and gathering wide payload columns afterward incurs one random DRAM cache miss per column per row during the final gather. Velox (Dec 2025) packs key + payload into contiguous row-format buffers before sorting whenever payload width exceeds a threshold (e.g., >=64 columns), trading sequential pre-packing for sequential post-sort output. Source reports **2.0x–3.9x** faster wide sorts and **35x fewer LLC misses** on >=64 columns.
- **Safeguards.** Only trigger past a column-count / byte-width threshold where random gather cost exceeds row-pack + swap cost; keep variable-length strings out-of-line in a string buffer (pointer + length/prefix in the row) so swaps do not move large strings.
- **For `iceblood` (`FR14`, `X24`).** `iceblood`'s `sort_wide` sorts `(key_prefix, row_id)` words and then gathers every payload column by `row_id`. For wide `SELECT * ORDER BY ...` queries without `LIMIT`, row-based packing avoids LLC thrashing during gather.

### `RIGHT SEMI` duplicate-chain early stop (Velox, Jun 2026)

- **Mechanism.** In a `RIGHT SEMI` (or turned `LEFT SEMI`) hash join, duplicate build keys are linked in a collision/duplicate chain. When a probe matches a build key whose chain head already has its `probed` bit set, Velox (Jun 2026) stops walking the duplicate chain immediately instead of re-marking every duplicate build row. Source reports **2.49x–9.86x** on duplicate-heavy semi joins.
- **Safeguards.** Valid only when there is **no residual non-equi filter** (with a residual filter, different rows in the duplicate chain can pass or fail independently and must still be tested until all are marked).
- **For `iceblood` (`FR9`, `J47`).** Directly applies to `iceblood`'s turned `LEFT`/`SEMI` joins (`pkg/engine/turned.blood`, `pkg/exec/worker.blood`).

### SIMD `DELTA_BINARY_PACKED` decoding (`#17633`, `#17728`), `HashTableCache` (`#15768`, `#17662`), and `cappedUnicodeImpl`

- **SIMD `DELTA_BINARY_PACKED` (`#17633`, `#17728`).** [Velox #17633](https://github.com/facebookincubator/velox/pull/17633) and [#17728](https://github.com/facebookincubator/velox/pull/17728) vectorize Parquet `DELTA_BINARY_PACKED` miniblock bit-unpacking and prefix-sum reconstruction in SIMD registers instead of scalar loops (source reports **4.5x scan CPU** and **2.9x wall-clock** speedup). Critical for `iceblood` once `pqwrite` (`K1`/`W11`) writes delta-encoded integers by default (`FR17`).
- **`HashTableCache` (`#15768`, `#17662`, Aug 2026).** [Velox #15768](https://github.com/facebookincubator/velox/pull/15768) and [#17662](https://github.com/facebookincubator/velox/pull/17662) cache built join hash tables across concurrent and sequential tasks sharing the same build subplan and split set (source reports **10x** build-time reduction). Safeguards: key strictly by canonical build plan, filter predicates, and immutable file/delete-file identifiers; reference-count cached tables against eviction while probes run (`FR2`).
- **`cappedUnicodeImpl` SIMD UTF-8.** Vectorized ASCII fast-path and SIMD UTF-8 validation/length counting with early exit at a byte/character cap (useful for `substring`, `left`, `length`, and bounded string validation). Replaces scalar `is_ascii` loops across `pkg/exec/case.blood`, `pkg/exec/accents.blood`, and `pkg/regex/regex.blood` (`FR18`).

### Trino `#31925`: `max_partition_ndv` Puffin property

- **Mechanism.** [Trino #31925](https://github.com/trinodb/trino/issues/31925) proposes storing per-partition NDV bounds (`max_partition_ndv` in Puffin statistics metadata) alongside whole-table Theta sketches. When a query filters to 1 of 365 daily partitions on a column whose values are disjoint across days (e.g., `order_id`), whole-table NDV overestimates partition NDV by 365x, distorting join ordering and group-count estimates.
- **Safeguards.** Treat `max_partition_ndv` as an upper-bound estimate per surviving partition (multiply by surviving partition count capped at whole-table NDV and surviving row count); never treat as proof of uniqueness.
- **For `iceblood` (`FR22`, `O9`).** Extends `U16` (`compute_partition_stats`) with negligible metadata overhead and zero Puffin file reads at planning time.

---

## Polars 2.0–2.2 and DataFusion 43–57

### Polars 2.0–2.2

- **Adaptive S3 rate limiter and spill-coupled backpressure (`#30102`, `#30296`).** [Polars #30102](https://github.com/pola-rs/polars/pull/30102) replaces coarse concurrency halving on S3 503/429 with an adaptive token-bucket pacer (cuts dispatch rate to **70%** on throttle, then smoothly ramps up as clean responses arrive; source reports **1.7x–4.2x** single-node and **3.1x–6.7x** cluster on S3 TPC-H Q6 SF1000). [Polars #30296](https://github.com/pola-rs/polars/pull/30296) couples object-store fetch-ahead directly to operator spill backpressure so prefetchers pause instead of filling memory with unread buffers while downstream hash tables spill.
  - *Safeguards:* Keep a floor rate (never stall to zero); separate retry jitter from the steady-state rate bucket.
  - *For `iceblood` (`FR5`, `R10`, `R17`, `H5`):* Upgrades `R17` (50% drop per 200 ms) and links `ScanOptions.budget` (`R8`) to `exec` spill pressure (`MM14`/`MM15`).
- **Streaming sort-merge join (`#29852`).** [Polars #29852](https://github.com/pola-rs/polars/pull/29852) streams joins over pre-sorted inputs in bounded memory without building a hash table (source reports **3.5x–18x** on sorted inputs). Safeguards: verify sort order, direction, and null placement; buffer tie groups on one side so many-to-many runs spill cleanly if one key exceeds memory (`FR10`).
- **Local run reduction (`#30813`).** [Polars #30813](https://github.com/pola-rs/polars/pull/30813) collapses adjacent identical keys within each batch before probing the group hash table. Unlike `iceblood`'s `L27` (`Groups.append_rising`), which permanently switches to a hash table upon seeing the first out-of-order key, local run reduction continues exploiting clustered runs across imperfectly sorted or concatenated files. Safeguard: disable when a sample shows low adjacent-key repeat rate (`FR12`).
- **van Herk rolling min/max (`#29445`) and parallel cumulative scan (`#31062`).** [Polars #29445](https://github.com/pola-rs/polars/pull/29445) computes fixed-width sliding-window `min`/`max` via the van Herk / Gil-Werman prefix-suffix block algorithm: **3 branchless comparisons per element**, independent of window size, with zero dynamic queues. [Polars #31062](https://github.com/pola-rs/polars/pull/31062) parallelizes single-partition cumulative aggregates (`SUM`/`COUNT`/`MIN`/`MAX` over `UNBOUNDED PRECEDING TO CURRENT ROW`) via a 2-pass parallel prefix scan (per-chunk totals → prefix offsets → parallel apply; safeguard: floating-point sums change rounding order unless compensated or restricted to exact integers/decimals). Directly closes `Y9` and complements `L33` (`FR15`).

### DataFusion 43–57

- **Exact sort elimination and reverse row-group emission (`#19064`, `#21182`).** [DataFusion #19064](https://github.com/apache/datafusion/pull/19064) and [#21182](https://github.com/apache/datafusion/pull/21182) eliminate `SortExec` when files are declared sorted and file min/max bounds are pairwise non-overlapping, and reverse row-group/page emission order to satisfy `ORDER BY ... DESC` directly from ascending-sorted Parquet files (source reports **2.1x** on full sorts and **27x–49x** with `LIMIT`). Safeguards: exact (non-truncated) bounds, matching null placement, and bounded prefetch ahead so sequential emission does not starve I/O (`FR14`, `L5`, `Y4`).
- **`LIMIT` full-match row-group pruning (`#18868`).** [DataFusion #18868](https://github.com/apache/datafusion/pull/18868) identifies row groups whose min/max statistics *prove* the filter for every row (`P7`) and schedules those first for `LIMIT` queries, halting as soon as `LIMIT` rows are guaranteed without scanning uncertain row groups. Safeguard: only count row groups without active deletes (`FR21`, `K8`).
- **General `PartitionedTopKExec` (`#26133`, `#27197`).** [DataFusion #26133](https://github.com/apache/datafusion/pull/26133) and [#27197](https://github.com/apache/datafusion/pull/27197) replace full sort + filter for `ROW_NUMBER()`/`RANK()`/`DENSE_RANK() <= K` with a bounded per-partition heap supporting arbitrary `K`, strings, and `DENSE_RANK` (source reports **3.08x–5.32x**). Safeguards: keep all ties at rank `K` for `RANK`/`DENSE_RANK`, and fall back to sort when `partitions * K` exceeds memory (`FR13`, `Y8`, `L13`).
- **Trailing `.*` regex strip (`#21379`), small-int bitmap `IN` (`#19241`), and delta-length spill (`#26627`).**
  - [DataFusion #21379](https://github.com/apache/datafusion/pull/21379) strips redundant trailing `.*` in unanchored/prefix `REGEXP_REPLACE` and match patterns (**2.4x** on ClickBench Q28); safeguard: preserve semantics when dot-matches-newline (`(?s)`) is off and input contains `\n`, or when the trailing group is captured (`FR18`).
  - [DataFusion #19241](https://github.com/apache/datafusion/pull/19241) compiles dense small-integer `IN (...)` sets into a compact bitset tested in O(1) without hashing (source reports **9.7x–14.7x**; safeguard: range-check before bit test and handle nulls explicitly, `FR18`).
  - [DataFusion #26627](https://github.com/apache/datafusion/pull/26627) encodes string offset buffers in spill files as delta lengths rather than raw 64-bit offsets (**3.4x** faster string spilling, `FR24`).

---

## Umbra/CedarDB, StarRocks, Doris and cloud warehouses

### Umbra / CedarDB

- **Unchained Hash Table (`DaMoN '24` Best Paper) and Diamond Hardened `Lookup`/`Expand` (`PVLDB '24`).**
  - *Unchained HT* (Birler, Kemper, Neumann, DaMoN 2024): packs a 48-bit slice pointer and a **16-bit Bloom filter tag** (4 bits set via a 4 KiB precomputed lookup table) into one 64-bit directory word per partition bucket. Probe misses reject in **10 instructions and 1 cache line** (`andn` against the 16-bit tag) with zero pointer chasing, and duplicate keys live contiguously in the slice (eliminating linked-list chains). Source reports **up to 16x** on skewed joins and **2x average** over open addressing. Earlier [academic.md](academic.md#read-and-set-aside) set this aside because `Groups` already has tags and batches first-slot reads; however, our audit found `Groups.find` suffers a second DRAM miss on every miss and an 11-pass duplicate build, making Unchained's contiguous slices + 1-line miss rejection directly attractive (`FR6`).
  - *Diamond Hardened `Lookup`/`Expand`* (Birler, Kemper, Neumann, PVLDB 2024): separates hash-table `Lookup` (which produces a contiguous match slice `(ptr, len)` without materializing pairs) from `Expand` (which enumerates pairs). Pushing multiple `Lookup`s below `Expand`s evaluates cyclic/diamond join intersections before intermediate fanout explodes — reported **up to 500x** on cardinality-explosion queries, **>3x** over Free Join, and ~0% regression on TPC-H/JOB, without worst-case-optimal trie machinery (`FR6`, `JR14`).
- **`DPhyp` + `CD-E` (`DBPL '25`).** Combines `DPhyp` hypergraph join enumeration with Conflict-Driven Equivalence (`CD-E`, Birler et al., DBPL 2025) to order complex outer/semi/anti join graphs exactly without the exponential blowup of blind `3^n` DP. Directly removes `iceblood`'s 13-input DP cutoff in `pkg/engine/order.blood` (`FR22`, `J22`).
- **Neumann Top-Down Unnesting (`BTW '25`).** Replaces fragile bottom-up `Mark`/`DependentJoin` rewrite rules with a general top-down decorrelation pass that handles arbitrary nesting, lateral joins, outer joins, and aggregates in a single unified framework (`FR22`, `J19`).
- **Dual-HT 3VL `IN`/`NOT IN` (`CIDR '26`).** Birler & Neumann (CIDR 2026) solve nullable multi-column `IN`/`NOT IN` (`(a, b) NOT IN (SELECT x, y ...)`) in **`O(N)` linear time** (avoiding `O(N^2)` nested-loop fallback when nulls appear in either key) by maintaining a primary hash table for non-null tuples alongside lightweight per-column/subset null-key structures, eliminating the double-scan `Mark` join currently emitted by `pkg/engine/subquery.blood` (`FR9`).

### StarRocks 3.5–4.2 and Apache Doris 4.0–4.2

- **StarRocks 3.5 external Iceberg global dictionaries (`#55167`, Aug 2025).** [SR #55167](https://github.com/StarRocks/starrocks/pull/55167) builds and refreshes automatic global low-cardinality dictionaries across external Iceberg/Parquet tables (source reports **2.6x average** and **3.59x on `GROUP BY`**), and StarRocks 4.0 extends them to Flat JSON V2 subcolumns. Safeguards: track per-file validity against Iceberg snapshot evolution, fall back transparently on new unmapped strings, and cap dictionary cardinality (`FR16`).
- **Doris 4.2 `SNII` (S3-Native Inverted Index).** Replaces Lucene-style multi-file random reads on S3 with a 2-level superblock impact directory co-located in compact segments and fetched via lazy range-GETs (source reports **6.4x–57.4x** faster queries and **99.6x fewer S3 requests**). Directly informs `iceblood`'s `SV6`/`SV14` FTS block-max and range-GET gaps (`FR20`).
- **Doris 4.1.4 Phase-2 no-write file cache (`#66414`).** [Doris #66414](https://github.com/apache/doris/pull/66414) skips writing sparse late-materialization Phase-2 payload fetches into the local SSD file cache so random point lookups after a selective filter do not thrash cache capacity or burn SSD write endurance. Directly applicable to `iceblood`'s `payload_later` / `winners` fetches (`FR4`).

### Snowflake, Firebolt, Redshift and BigQuery

- **Firebolt subresult + join hash-table cache (`NEW` eviction) and metadata-driven overflow-free SIMD dispatch.**
  - Firebolt caches both query subresults and built dimension hash tables using a `NEW` (normalized compute-saved per byte-time) eviction policy: source reports **>100x** on full subresult hits, **>5x** when fact filters change but the dimension hash table hits, and **2x more compute saved** than LRU (`FR2`).
  - Firebolt (Sep 2024) propagates column/row-group `[min, max]` metadata onto runtime vectors so arithmetic operators prove overflow impossibility once per batch and dispatch directly to unchecked SIMD wraparound kernels, recovering the **4x–5x** checked-arithmetic overhead at ~0 runtime cost (`FR16`). Safeguards: widen interval arithmetic conservatively across intermediate ops, verify no `NULL` sentinel interference, and fall back to checked loops whenever bounds are absent or tight.
- **Snowflake inverted-predicate `LIMIT` pruning (`SIGMOD '25`) and Optima Expression Metadata (`Apr '26`).**
  - Snowflake (`SIGMOD '25`, `arXiv:2504.11540`) evaluates both a predicate `P` and its negation `NOT P` against micro-partition bounds; partitions where `NOT P` is provably false match 100% of rows, letting `LIMIT` and `Top-N` short-circuit immediately (source reports **99.4%** overall micro-partition pruning across production workloads, `FR21`, `K8`).
  - Snowflake Optima (`Apr '26`) automatically builds lightweight expression metadata and 5-gram Bloom filters for recurring predicates on micro-partitions, cutting **74% of data scanned** on the ~40% of partitions that otherwise pass min/max bounds yet return zero rows (`FR21`, `LH11`).
- **Redshift (`SIGMOD '24`) and BigQuery (`Jun '25`).** Redshift's predicate caching (tracked in `K3`, up to 10x) pairs with ClickHouse's `#115522` time-grid `now()` and pre-footer negative hits (`FR3`). BigQuery (Jun 2025) pushes multi-layer encoding/dictionary peeling through expressions and filters (source reports **21x** on dictionary-heavy scans, `FR16`, `LH7`).

---

## Transcoded caches and 2024–2026 papers

### Caching, memory and I/O

- **`LiquidCache` (`PVLDB '25`) and `SqueezeCache` (`2026`).** Transcodes immutable Parquet column chunks on local cache admission into SIMD-friendly pushdown encodings (FastLanes FFOR bit-packing, ALP floats, dictionary + FSST strings) that occupy **~1x Parquet RAM** (4x smaller than Arrow) while cutting warm cache CPU by **up to 10x** because predicates evaluate directly on compressed codes without Zstd decompression. `SqueezeCache` (2026) adds memory-pressure shedding: under RAM pressure, FSST string bodies are evicted while keeping compact dictionary codes + 1-gram fingerprints in RAM (source reports **2x–4x hit ratio**, **up to 22x lower latency**, and **12x less I/O**). Safeguards: keep S3 files 100% standard Parquet/Iceberg; transcode lazily on 2nd read only so cold one-shot scans pay zero transcoding CPU (`FR1`).
- **`LARA` (`arXiv:2611.33977`), `Clock2Q+` (`PVLDB '26`), and `S4-FIFO` (`OSDI '26`).** `LARA` models remote S3 miss cost as `α + β·s` (fixed TTFB plus size-proportional transfer, ~45 ms + 12 ms/MiB) and ranks #1 in Unified Hit Ratio across 22 eviction policies, strongly favoring caching small ranges and footers over large streaming chunks (`FR4`, `K9`). `Clock2Q+` (`PVLDB '26`) improves scan resistance and lock-free scalability for buffer/metadata caches (**-28.5% metadata misses**). `S4-FIFO` (`OSDI '26`, extending `S3-FIFO` from SOSP '23, which reported 6x throughput and up to 72% lower miss ratio) provides lock-minimal scan-resistant FIFO queues suited to shared `/dev/shm` caches (`FR4`).
- **`WaRP` (`arXiv:2610.29689`).** Formulates multi-range S3 read coalescing as a global budget-aware convex-surrogate DP problem across all active ranges rather than greedy per-gap thresholds (`R1`), balancing GET latency against wasted gap bytes and buffer memory (source reports **1.1x–3.5x QPS** and **2.1x–5.2x fewer GETs**, `FR5`).
- **`OBASE` (`OSDI '26`), `Umami` (`SIGMOD '25`), and `LLM Token Tables` (`PVLDB '26`).** `OBASE` segregates hot metadata/hash-table structures from cold payload arenas to reduce TLB and allocator fragmentation (`FR23`). `Umami` (`SIGMOD '25`) delays spill writes lazily while memory pressure is transient and keeps hot partitions resident, avoiding eager spill cliffs (source reports **2.4x–5.1x** on memory-constrained joins/aggs, `FR24`). `LLM Token Tables` (`PVLDB '26`) compresses analytical string columns and spill buffers using a pre-trained global 65,536-entry subword token dictionary, achieving near-Zstd compression ratios at SIMD decoding speeds (`FR24`).
- **Oracle (`arXiv:2609.22781`) and Jasny et al. (`PVLDB '26`, `arXiv:2512.04859`) `io_uring`.** Both papers demonstrate that naive drop-in `io_uring` for small synchronous reads or sockets barely beats `epoll`/`pread` (consistent with `H10`), whereas **per-worker `io_uring` with `IORING_SETUP_DEFER_TASKRUN`** dedicated to high-queue-depth asynchronous spill writes and cold NVMe scans cuts CPU by **-29%** and raises write throughput by **+34%**. Safeguard: keep synchronous `pread` for small metadata/footer reads and isolate one ring per worker with no cross-thread submission locking (`FR24`).

### Execution, indexing and sketches

- **`MultiTable` (`arXiv:2609.39233`).** Uses portable 64-bit SWAR 8-bit tag probing with multi-bucket overflow routing to sustain **0.9999 load factor** without power-of-2 doubling cliffs (source reports **1.9x–3.2x** over `hashbrown`). Because it relies purely on 64-bit integer SWAR rather than AVX2/AVX-512 intrinsics, it maps cleanly to Blood's portable execution layer (`FR7`).
- **`PPA` (`arXiv:2603.26698`).** Partial Partial Aggregates push only a lightweight worker-local streaming pre-aggregator below a join, predicting batch reduction via `d × (1 − e^(−B/d))` for `d` distinct keys and batch size `B` and bypassing the pre-aggregator automatically when live reduction falls below threshold (`FR11`, `J14`).
- **`AVLL` (`arXiv:2608.12575`).** Maintains a 1-byte `min_nlz` floor across HLL/UltraLogLog registers: any incoming hash with leading zeros below `min_nlz` exits immediately without touching the register array (source reports **2.7x–4.5x** under L1/L2 cache pressure, `FR12`).
- **`HCIJ` (`EDBT '27`) and `TIDY` (`SIGMOD '26`).** High-performance interval join structures using hierarchical/B-rail partitioning and cache-friendly sweep indexes (source reports **10x–50x** over sort-merge/IEJoin baselines on skewed overlapping intervals), closing `iceblood`'s `JR3`/`V2` interval-join gap (`FR10`).
- **`Nested Parquet Is Flat` (`SIGMOD '25`, Umbra).** Decodes nested Parquet repetition/definition levels directly into flat columnar/Arrow buffers in a single pass rather than reconstructing tree-structured intermediate objects (source reports **10x–100x** on deeply nested schemas, `FR17`).
- **Compact sidecar filters: `Binary Fuse` (`arXiv:2201.01174`), `Grafite` (`arXiv:2311.15380`), and `Diva++` (`arXiv:2608.27616`).** Binary Fuse filters use ~9 bits/key at 1% FPR (~25% smaller than split-block Bloom filters) for immutable per-file Puffin point-lookup sidecars. `Grafite` and `Diva++` provide optimal/near-optimal range filters for immutable files where min/max bounds are wide but keys are sparse (`FR21`).
- **`abc` (`arXiv:2611.28555`), `SAQ` (`SIGMOD '26`), and `RaBitQ-SSD` (`arXiv:2610.02652`).** `abc` combines SIMD-BP128 fused prefix-sum decoding with block-max skipping for full-text search (source reports **13x–55x** vs. Lucene, `FR20`). `SAQ` (`SIGMOD '26`) optimizes scalar/asymmetric quantization layouts for SIMD ANN (**up to 12.5x QPS**), and `RaBitQ-SSD` (`arXiv:2610.02652`) splits compact 1-bit/4-bit RaBitQ codes (evaluated in RAM via 4-bit `FastScan` popcount/`pshufb`) from full-precision rerank vectors on NVMe/S3 (`FR20`, `SV16`).

### Optimizer, cardinality and lakehouse maintenance

- **Hyrise Data Dependencies (`EDBT '26`, `arXiv:2406.06886`).** Discovers and validates Unique Column Combinations (UCC), Functional Dependencies (FD), Inclusion Dependencies (IND), and Order Dependencies (OD), enabling grouping-key elimination, join-to-semi-join rewrites, and **OD join-to-range** (turning a `date_dim` join into a direct date-key range on the fact table, source reports **+35% TPC-DS**, **+29% JOB**). Because Iceberg snapshots are immutable, once validated a dependency holds forever for that snapshot; safeguard: never infer dependencies from unenforced Iceberg `identifier-field-ids` or approximate sketches (`FR22`, `K4`).
- **`Ultron` (`PVLDB '26`) and `xBound`/`LpBound` (`SIGMOD '25`, `PVLDB '26`).** `Ultron` caches observed runtime cardinalities keyed by canonical subplan hash and `⌊log(input_size)⌋` (source reports **25% median speedup** across plan-changed queries, `K7`). `xBound` and `LpBound` compute provable upper/lower join cardinality bounds from degree statistics / linear programs to clip wildly off independence-assumption estimates (**up to 20x**, `K6`, `FR22`).
- **`WAIR` (`SIGMOD '26`) and `Enzyme` (`SIGMOD '26`).** `WAIR` (Workload-Aware Incremental Reclustering) selects only files whose min/max boundaries overlap hot query predicates rather than rewriting entire partitions (source reports **60% faster scans at 13% rewrite cost**, addressing `U7`). `Enzyme` (`SIGMOD '26`) provides incremental materialized view maintenance over lakehouse delta logs (source reports **52% faster TPC-DI**), aligning directly with `iceblood`'s Iceberg v3 `_row_id`, deletion vectors, and `table_changes` (`U8`, `U23`, `FR25`).

---

## Safeguards and traps

| Technique | Trap | Mandatory safeguard |
|---|---|---|
| `MADV_HUGEPAGE` / THP (`#25869`, `#28267`) | Linux `CVE-2026-97945` silent corruption under `MADV_FREE` + THP | Never emit `MADV_FREE` with THP; set `muzzy_decay_ms:0` and use `MADV_DONTNEED` only |
| 0.9-LF Robin Hood merge (`#125001`, `#127625`) | Merging into an already 0.9-full destination triggers displacement storms | Pre-grow destination table from sum/HLL union of inputs before merging |
| `CASE` → `FILTER` (`#28799`) | `SUM(CASE WHEN c THEN x ELSE 0 END)` returns `0`, not `NULL`, on empty match | Rewrite only `ELSE NULL` (or omitted `ELSE`), and mask fallible `x` by `c` |
| `TOP_KEY_FILTER` over joins (`#28809`) | Tightening bar from pre-join rows drops winning keys that survive the join | Update top-key bound only from post-join surviving rows; keep ties on secondary keys |
| `RIGHT SEMI` early stop (Velox Jun '26) | Stopping duplicate-chain walk with a residual predicate skips passing rows | Enable only for pure equi-joins with zero residual conditions |
| Time-grid `now()` cache (`#115522`) | Rounding in the wrong direction caches false "no match" verdicts | Round `now()` **down** on cache reads and **up** on cache writes |
| Full-match `LIMIT` pruning (`#18868`, Snowflake) | Deleted rows inside a full-match row group leave fewer than `LIMIT` live rows | Count only row groups with zero active position/equality deletes |
| Metadata-driven overflow-free SIMD (Firebolt) | Missing/untrusted bounds or intermediate sign flips silently wrap | Dispatch only when every input bound is exact and interval arithmetic proves no overflow |
| Snapshot data dependencies (Hyrise) | Iceberg `identifier-field-ids` are unenforced metadata hints | Use only dependencies validated on immutable snapshot data |

---

## Limits

- Source pull requests, release notes, engineering blogs, and 2024–2026 conference/arXiv papers were surveyed through 24 December 2026 without reproducing the external authors' benchmarks on `iceblood`'s test hardware (except the DuckDB 2.1 alpha runs already linked in [duckdb-2.1.md](../benchmarks/duckdb-2.1.md)).
- Commercial systems (Snowflake Optima, Firebolt `NEW` cache / SIMD dispatch, BigQuery encoding pushdown, Redshift predicate caching) are closed source; only published papers, talks, and engineering write-ups were inspected.
- Several papers (`MultiTable`, `WaRP`, `LARA`, `AVLL`, `abc`, `RaBitQ-SSD`, `Oracle io_uring`) are 2026 arXiv preprints; check final camera-ready revisions and reference implementations before building.
