# Frontier engines and papers (2025–2026)

*Written on 24 December 2026. Covers 2024–2026 execution, caching, storage, and optimizer techniques across DuckDB 2.1, ClickHouse 25.3–26.12, Meta Velox/Nimble, Trino, Polars 2.0–2.2, DataFusion 43–57, Umbra/CedarDB, StarRocks 3.5–4.2, Apache Doris 4.0–4.2, commercial cloud warehouses, and 2024–2026 systems/DB papers not tracked in earlier write-ups. The ranked shortlist (`FR1`–`FR6`) lives in [research.md](../research.md#frontier-engines-and-papers-20252026); everything else below is kept as an unranked reading list until measured.*

**How to read the numbers.** Except where cross-referenced to `iceblood` runs in [duckdb-2.1.md](https://github.com/nicosuave/iceblood/blob/ada9a47f/docs/benchmarks/duckdb-2.1.md) or [academic.md](academic.md), **every speedup, memory reduction, and I/O figure below is its source authors' own on their own benchmarks and has not been measured in `iceblood`.**

- [Ranked shortlist (FR1–FR6)](#ranked-shortlist-fr1fr6)
- [Reading list](#reading-list)
- [Safeguards and traps](#safeguards-and-traps)
- [Limits](#limits)

---

## Ranked shortlist (FR1–FR6)

### FR1. High-load-factor grouping hash tables (ClickHouse `#125001`, `#127625`; `MultiTable` `arXiv:2609.39233`)

- **Mechanism.** [CH #125001](https://github.com/ClickHouse/ClickHouse/pull/125001) switches high-cardinality aggregation and `uniqExact` hash tables to in-place Robin Hood open addressing at **0.9 load factor** (up from 0.5); the authors report **2x less HT memory**, and **4.3x** faster `uniqExact` with **2.9x less RAM**. `MultiTable` (`arXiv:2609.39233`) uses portable 64-bit SWAR 8-bit tag probing with multi-bucket overflow routing up to **0.9999 load factor** without power-of-2 doubling cliffs (authors report **1.9x–3.2x** over `hashbrown`).
- **Safeguards.** [CH #127625](https://github.com/ClickHouse/ClickHouse/pull/127625) caught a severe regression when merging two 0.9-full Robin Hood tables without pre-sizing the destination; pre-grow the destination from the combined or HLL-estimated cardinality before merging.
- **In `iceblood`.** `Groups.slots_for` currently defaults to 12.5%–25% load factor (`size >= n*4`) with a 128 KiB floor, so grouping tables touch more memory than ClickHouse's ~90% tables; `L10` uses 0.67-LF linear probing for joins. Unmeasured in `iceblood`.

### FR2. Local run reduction of equal keys before the hash table (Polars `#30813`)

- **Mechanism.** [Polars #30813](https://github.com/pola-rs/polars/pull/30813) collapses adjacent identical keys within each batch before probing the group hash table, reducing probes and state writes on clustered or partially ordered inputs.
- **Safeguards.** Turn off per batch or per pipeline when a sample shows a low adjacent-key repeat rate, so uniform random keys do not pay an extra pass.
- **In `iceblood`.** `L27` (`Groups.append_rising`) permanently abandons sorted grouping on the first key reversal rather than collapsing adjacent equal-key runs per batch. Cheap to test; unmeasured in `iceblood`.

### FR3. `agg(CASE WHEN ...)` to `FILTER` rewrite and shared `FILTER` evaluation (DuckDB `#28799`, `#28264`)

- **Mechanism.** [DuckDB #28799](https://github.com/duckdb/duckdb/pull/28799) rewrites `agg(CASE WHEN c THEN x [ELSE NULL] END)` to `agg(x) FILTER (WHERE c)` so aggregate states update only on matching rows (associated with DuckDB 2.1's measured **2.63x** on TPC-DS Q2, **2.38x** on Q59, and 1.22x–1.39x across Q43/Q50/Q62/Q72/Q99 in [duckdb-2.1.md](https://github.com/nicosuave/iceblood/blob/ada9a47f/docs/benchmarks/duckdb-2.1.md)). [DuckDB #28264](https://github.com/duckdb/duckdb/pull/28264) evaluates identical `FILTER` predicates once per chunk and shares the resulting selection vector across every aggregate using that predicate.
- **Safeguards.** Rewrite only when `ELSE` is omitted or `NULL` (`SUM(CASE WHEN c THEN x ELSE 0 END)` returns `0`, not `NULL`, when no rows match); never rewrite if `x` can throw on rows where `c` is false/null unless evaluation of `x` is also masked by `c`; do not rewrite `COUNT(CASE WHEN c THEN 1 ELSE 0 END)` where a non-null `ELSE` counts rows.
- **In `iceblood`.** `L30` pivots >=4 constant `CASE` branches and `L34` lifts global `FILTER` ORs without `GROUP BY`, while general `agg(CASE WHEN ...)` (including `max(case when ...)`) computes the condition for every row and updates states only for the rows that pass, where at most a third do (`State.add_few`). Measured: see `FR3` in [research.md](../research.md).

### FR4. `TOP_KEY_FILTER` pushed across joins (DuckDB `#28809`)

- **Mechanism.** [DuckDB #28809](https://github.com/duckdb/duckdb/pull/28809) maintains the `n`-th distinct key for `GROUP BY k ORDER BY k LIMIT n` in a shared bound and pushes that filter through joins into base table scans (authors report up to **22.6x**; hits 9 TPC-DS queries: Q15, Q17, Q35, Q41, Q43, Q50, Q62, Q69, Q99).
- **Safeguards.** No `HAVING` or `GROUPING SETS`, and the `ORDER BY` prefix must match `GROUP BY` keys (not an aggregate). Through joins, tighten the bound only from post-join surviving rows, keep ties when secondary sort keys exist, and match `NULLS FIRST`/`LAST` and total ordering (exclude unsorted `NaN` floats).
- **In `iceblood`.** `first_groups` (`L24`) prunes single-table scans before decode. Over joins, a running bound from the rows that the joins leave filters the scan of the key's table (`exec/top_key.blood`). Keys of a small table are found there first and semi joined to it, with a check that enough groups came out (`first_joined`). Measurements and limits are in [FR4](../research.md).

### FR5. Transcoded decoded-column cache (`LiquidCache` PVLDB '25, `SqueezeCache` '26, ClickHouse `use_columns_cache` 26.11–26.12)

- **Mechanism.** Transcodes immutable Parquet column chunks on local cache admission into SIMD-friendly pushdown encodings (FastLanes FFOR bit-packing, ALP floats, dictionary + FSST strings) so repeat scans avoid Zstd decompression and Parquet decoding. `LiquidCache` authors report **~1x Parquet RAM** (4x smaller than Arrow) and up to **10x lower cache CPU**; `SqueezeCache` (2026) evicts FSST string bodies under RAM pressure while keeping dict codes + 1-gram fingerprints (authors report **2x–4x hit ratio**, up to **22x lower latency**, **12x less I/O**); ClickHouse `use_columns_cache` authors report **5x–62x** on warm S3 Parquet queries.
- **Safeguards.** Keep S3 files standard Parquet/Iceberg; transcode lazily on 2nd read so cold one-shot scans pay zero transcoding CPU; enforce strict admission and memory caps.
- **In `iceblood`.** `pages.Cache` holds raw decompressed Parquet pages (not transcoded/pushdown columns). Highest engineering scope on the shortlist; unmeasured in `iceblood`.

### FR6. Latency-/size-aware eviction (`LARA` `arXiv:2611.33977`, `Clock2Q+` PVLDB '26) and Phase-2 cache bypass (Doris `#66414`)

- **Mechanism.** `LARA` models object-store miss cost as `α + β·s` (fixed TTFB plus size-proportional transfer) and ranks #1 in Unified Hit Ratio across 22 policies in the authors' evaluation, favoring small ranges and footers over large streaming chunks. `Clock2Q+` (PVLDB '26) targets scan-resistant lock-free metadata/buffer caches (authors report **-28.5% metadata misses**; `S4-FIFO`, OSDI '26, extends `S3-FIFO` for lock-minimal shared queues). [Doris #66414](https://github.com/apache/doris/pull/66414) skips writing sparse late-materialization Phase-2 payload fetches to the local SSD cache so random point lookups do not evict hot ranges.
- **Safeguards.** Bound metadata overhead per cached entry; keep bypass scoped to sparse Phase-2 fetches rather than sequential scans.
- **In `iceblood`.** `C1`/`C2` use size-blind SLRU and `/dev/shm` `Disk.fetch` writes every fetched range (`K9`, `OS9`). Unmeasured in `iceblood`.

---

## Reading list

Unranked reference notes from 2024–2026 engine releases and papers. None of these have been measured in `iceblood` unless cross-referenced to an existing write-up.

### Joins, subqueries and runtime filters

- **Unchained hash table (`DaMoN '24` Best Paper) and Diamond Hardened `Lookup`/`Expand` (`PVLDB '24`, Umbra/CedarDB).** Packs a 48-bit slice pointer and a 16-bit Bloom tag (4 bits set via a 4 KiB LUT) into one 64-bit directory word with contiguous duplicate slices (authors report up to **16x** on skewed joins, **2x average** over open addressing). Diamond Hardened pushes multiple `Lookup`s below `Expand`s to intersect cyclic/diamond joins without trie machinery (authors report up to **500x** on cardinality-explosion queries, **>3x** over Free Join, ~0% TPC-H/JOB regression; relates to `JR14`, `J10`). Earlier [academic.md](academic.md#read-and-set-aside) set Unchained aside because `Groups` already batches first-slot reads; worth revisiting only if `Groups.find` profiling justifies a layout change.
- **Compressed dictionary join probing and small-build dict emission (DuckDB `#22789`, `#22340`, `#28718`).** Probes join hash tables once per unique dictionary entry when `dict_size < sel_len` (authors report **2.39x**) and emits small build payloads as dictionary vectors (authors report **6.25x** downstream). Relates to `C7`, `J7`.
- **`ColumnReplicated` lazy 1-to-N join fanout (ClickHouse `#88752`, `#127911`).** Wraps multiplied payload columns as `(nested_column, index_vector)` rather than duplicating values per match (authors report **1.9x** on an `orders` self-join). Safeguard: materialize when fanout drops below 1 so selective filters do not pin dead payload memory.
- **Unique-inner exact membership bitmaps (DuckDB `#29962`, `#30110`, `#30485`).** Uses a dense membership bitmap for unique bounded-range integer keys and prunes anti-join row groups whose `[min, max]` falls inside a gapless all-ones interval (authors report **1.30x** on TPC-H Q03; requires exact complete build and explicit NULL handling; relates to `J3`, `JR9`).
- **`RIGHT SEMI` duplicate-chain early stop (Velox, Jun 2026).** Stops walking a duplicate build chain once the chain head is marked probed (authors report **2.49x–9.86x**; valid only with zero residual non-equi filter; relates to `J47`).
- **Dual-HT 3VL `IN`/`NOT IN` (Birler & Neumann, `CIDR '26`).** Evaluates nullable multi-column `IN`/`NOT IN` in `O(N)` time using a primary hash table for non-null tuples plus null-subset structures, avoiding nested-loop or double-`Mark`-join scans (`pkg/engine/subquery.blood`).
- **Streaming sort-merge, range-sharded merge, `IEJoin`, `HCIJ` (`EDBT '27`), `TIDY` (`SIGMOD '26`).** [Polars #29852](https://github.com/pola-rs/polars/pull/29852) streams joins over pre-sorted inputs (authors report **3.5x–18x**); ClickHouse 26.8–26.12 added `IEJoin` (**105x** vs. nested loops) and parallel PK range-sharded merge joins (**9.1 s → 0.78 s**); `HCIJ` and `TIDY` report **10x–50x** on skewed overlapping interval joins (relates to `J45`, `V2`, `U5`).

### Aggregation, sorting, top-N and windows

- **Exported-state partial-aggregate pushdown (`DuckDB #28790`, `#23287`) and streaming `PPA` (`arXiv:2603.26698`).** DuckDB `#23287` cascades rollups via CTEs and `#28790` pushes exported aggregate states below joins (associated with DuckDB 2.1's measured 6.26x on TPC-DS Q22). As already recorded in `J14`, `iceblood` groups rollups once at the finest level (`L7`), so rollup pushdown is not needed on that basis; inner-join pushdown tested earlier in [academic.md](academic.md#totals-before-the-join) helped Q22 (2.4x) while regressing Q04/Q11/Q74. `PPA` proposes a worker-local streaming pre-aggregator with a runtime off-switch (`d × (1 − e^(−B/d))`) that would need measurement here before revisiting `J14`.
- **`AVLL` `min_nlz` floor (`arXiv:2608.12575`).** Keeps a 1-byte `min_nlz` floor across HLL/UltraLogLog registers to skip register updates early (authors report **2.7x–4.5x** under cache pressure; relates to `X10`).
- **General `PartitionedTopKExec` (DataFusion `#26133`, `#27197`).** Bounded per-partition heaps for `ROW_NUMBER`/`RANK`/`DENSE_RANK <= K` with arbitrary `K` and strings (authors report **3.08x–5.32x**; safeguard: keep ties at rank `K` and fall back when `partitions * K` exceeds RAM; relates to `Y8`, `L13`).
- **Exact sort elimination, reverse row-group emission, and row-based wide sort (DataFusion `#19064`, `#21182`; Velox Dec 2025).** Drops `SortExec` on pairwise non-overlapping sorted files and emits descending order by reversing row groups (DataFusion authors report **2.1x** full sort, **27x–49x** with `LIMIT`; relates to `L5`, `Y4`). Velox packs >=64-column wide sorts into row format before sorting (authors report **2.0x–3.9x** and **35x fewer LLC misses**; relates to `X24`).
- **van Herk rolling min/max and parallel cumulative window scan (Polars `#29445`, `#31062`).** van Herk computes fixed-width sliding min/max in 3 branchless comparisons per row; Polars `#31062` parallelizes single-partition cumulative aggregates via a 2-pass prefix scan (safeguard: exact integer/decimal types or compensated floats; relates to `Y9`, `L33`).

### Decoding, expressions, strings, semi-structured and search

- **Singleton dictionary `CONSTANT` (DuckDB `#30361`) and external Iceberg global dicts (StarRocks 3.5 `#55167`, BigQuery Jun '25).** DuckDB promotes 1-entry Parquet dictionaries to `CONSTANT` vectors (authors report **-24% to -35%**). StarRocks 3.5 builds automatic global dictionaries over external Iceberg/Parquet tables (authors report **2.6x average**, **3.59x `GROUP BY`**); BigQuery pushes multi-layer encoding peeling through expressions (authors report **21x** on dict-heavy scans; relates to `C7`, `LH7`).
- **Metadata-driven overflow-free SIMD dispatch (Firebolt Sep 2024).** Propagates exact column/row-group `[min, max]` bounds onto vectors so interval arithmetic proves overflow impossibility once per batch and dispatches unchecked SIMD wraparound kernels (authors report recovering **4x–5x** checked-arithmetic overhead).
- **SIMD `DELTA_BINARY_PACKED` (Velox `#17633`, `#17728`), in-decoder string filtering (ClickHouse 26.10), flat nested Parquet (Umbra `SIGMOD '25`), and Roaring forward-skip cursor (DuckDB `#30720`).** Velox authors report **4.5x scan CPU / 2.9x wall** on `DELTA_BINARY_PACKED`; ClickHouse `apply_string_filters_during_scan` authors report **-98% peak RAM** (safeguard: do not drop rows needed by other predicates/`OR` branches; relates to `E6`); Umbra decodes nested Parquet directly to flat buffers (authors report **10x–100x**); DuckDB `#30720` caches container cursor position for sorted Roaring probes (relates to `D7`).
- **Small-integer bitmap `IN` (DataFusion `#19241`), trailing-`.*` regex strip (DataFusion `#21379`), and `cappedUnicodeImpl` (Velox).** Authors report **9.7x–14.7x** for dense small-int bitmap `IN` and **2.4x** on ClickBench Q28 for trailing-`.*` stripping (safeguard: preserve `(?s)` newline behavior and captures); Velox vectorizes bounded ASCII/UTF-8 scanning.
- **`FlatMapVector` / Hybrid FlatMap (Velox May/Oct 2026) and shared JSON serialization (ClickHouse `#83777`, `#92511`).** Velox shreds hot map keys into flat channels with an overflow map (authors report **17.3x CPU / 1,338x I/O**); ClickHouse stores dynamic JSON paths with a shared sparse fallback (authors report **58x / 3,300x RAM**; relates to `EX1`, `EX5`, `EX11`).
- **S3-native FTS superblocks (Doris 4.2 `SNII`, `abc` `arXiv:2611.28555`) and quantized/split SSD vector search (`SAQ` `SIGMOD '26`, `RaBitQ-SSD` `arXiv:2610.02652`).** Doris `SNII` co-locates a 2-level superblock impact directory for range-GETs (authors report **6.4x–57.4x** and **99.6x fewer S3 requests**; relates to `SV6`, `SV14`); `abc` fuses SIMD-BP128 prefix sums with block-max skipping (authors report **13x–55x** vs. Lucene); `SAQ` (up to **12.5x QPS**) and `RaBitQ-SSD` separate compact 1-/4-bit codes in RAM from full-precision rerank vectors on NVMe/S3 (relates to `SV16`).

### Caching, object-store I/O, memory, optimizer and lakehouse maintenance

- **Subresult and join hash-table cache (Firebolt `NEW`, Velox `HashTableCache` `#15768`, `#17662`).** Caches subresults and built dimension hash tables keyed by canonical plan, filters, and immutable file+delete IDs (Firebolt authors report **>100x** subresult hit, **>5x** dimension HT hit; Velox authors report **10x** build-time reduction; relates to `E3`, `LH1`).
- **Time-grid `now()` condition cache (ClickHouse `#115522`, Redshift `SIGMOD '24`, Doris 4.1).** Snaps `now()` down on cache reads and up on cache writes so sliding windows like `today()-3` reuse negative verdicts (ClickHouse authors report **100M → 3.2M rows** scanned; relates to `P15`, `K3`).
- **Adaptive S3 rate limiter, spill-coupled backpressure (Polars `#30102`, `#30296`) and DP range coalescing (`WaRP` `arXiv:2610.29689`).** Polars cuts dispatch rate to 70% on 503/429 with smooth ramp and pauses prefetch under spill pressure (authors report **1.7x–4.2x** single-node, **3.1x–6.7x** cluster on S3 Q6 SF1000; relates to `R17`, `R8`); `WaRP` optimizes multi-range coalescing globally (authors report **1.1x–3.5x QPS**, **2.1x–5.2x fewer GETs**; relates to `R1`).
- **Inverted-predicate `LIMIT` pruning (Snowflake `SIGMOD '25`, DataFusion `#18868`), Optima expression metadata (Snowflake Apr '26), and compact sidecar filters (`Binary Fuse` `2201.01174`, `Grafite` `2311.15380`, `Diva++` `2608.27616`).** Schedules `P7`-proven full-match row groups with zero active deletes first for `LIMIT` (relates to `K8`); Binary Fuse (~9 bits/key at 1% FPR) and Grafite/Diva++ provide compact immutable point/range sidecars.
- **Optimizer and cardinality estimation.** `DPhyp` + `CD-E` (`DBPL '25`, Birler et al.) orders complex outer/semi/anti join graphs past blind `3^n` DP limits (relates to `J22`); Neumann top-down unnesting (`BTW '25`, relates to `J19`); Hyrise validated snapshot data dependencies UCC/FD/IND/OD (`EDBT '26`, authors report **+35% TPC-DS / +29% JOB** via OD join-to-range; relates to `K4`); `Ultron` runtime cardinality cache (`PVLDB '26`, **25% median**; relates to `K7`); `xBound`/`LpBound` degree-bounded cardinality clipping (`SIGMOD '25`/`PVLDB '26`, up to **20x**; relates to `K6`); Trino `#31925` `max_partition_ndv` Puffin metadata (relates to `O9`, `U16`).
- **Memory, spilling and `io_uring`.** DuckDB `BlockAllocator` + `AllocationCache` (`#27472`, `#27520`: authors report **-12.9% TPC-H**, **-14.5% TPC-DS**, **-62.8% ClickBench RSS**; relates to `MM13`), selective `MADV_HUGEPAGE` on join HT arrays (`#25869`; relates to `S10`), and `CVE-2026-97945` (`#28267`: ban `MADV_FREE` alongside Linux THP). `OBASE` (`OSDI '26`) separates hot/cold arenas; `Umami` (`SIGMOD '25`) delays transient spill writes (authors report **2.4x–5.1x**); DataFusion `#26627` delta-length string spill (**3.4x**); `LLM Token Tables` (`PVLDB '26`) 65K subword spill compression; Oracle (`2609.22781`) and Jasny et al. (`PVLDB '26`, `2512.04859`) isolate per-worker `io_uring` (`IORING_SETUP_DEFER_TASKRUN`) for async spills and cold NVMe while keeping sync `pread` for footers (authors report **-29% CPU / +34% write throughput**; `H10` set aside socket `io_uring` only).
- **Lakehouse maintenance.** `WAIR` (`SIGMOD '26`, boundary-only incremental reclustering; authors report **60% faster scans at 13% rewrite cost**; relates to `U7`, `MW2`) and `Enzyme` (`SIGMOD '26`, incremental materialized views over delta logs; authors report **52% faster TPC-DI**; relates to `U23`, `LH2`).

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

- Source pull requests, release notes, engineering blogs, and 2024–2026 conference/arXiv papers were surveyed through 24 December 2026 without reproducing the external authors' benchmarks on `iceblood`'s test hardware (except the DuckDB 2.1 alpha runs already linked in [duckdb-2.1.md](https://github.com/nicosuave/iceblood/blob/ada9a47f/docs/benchmarks/duckdb-2.1.md)).
- Commercial systems (Snowflake Optima, Firebolt `NEW` cache / SIMD dispatch, BigQuery encoding pushdown, Redshift predicate caching) are closed source; only published papers, talks, and engineering write-ups were inspected.
- Several papers (`MultiTable`, `WaRP`, `LARA`, `AVLL`, `abc`, `RaBitQ-SSD`, `Oracle io_uring`) are 2026 arXiv preprints; check final camera-ready revisions and reference implementations before building.
