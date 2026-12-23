# A Blood query engine for Iceberg

> The original design, whole, as it was before any code was written. The engine is built from it, but the code differs in places. Everything is written in Blood, so there is no native library behind an FFI for storage and TLS, and no libpg_query for parsing. The engine also writes tables by now. What is built, built differently or missing is in [research.md](research.md). The CSV file mentioned below isn't here.

**Design review · 22 December 2026 · SQL analytics first, full-text search as a scan access path**

I would build a read-only, embeddable engine that can turn a join, a text predicate or an Iceberg delete into a selection of physical Parquet rows. The optimizer should know how many compressed pages that selection will touch, which columns can stay encoded, and how much work remains downstream. Make all three decisions independently.

**First performance target.** Lowest wall time for one query on a fixed CPU host reading a fixed Iceberg snapshot in S3 or R2. Measure both the full suite and its worst regressions. Separately test cold objects, warm metadata, warm data, concurrency and scale-out. Keep raw Iceberg, optional acceleration and user-controlled rewrites on separate scoreboards. There is no hardware-independent fastest engine.

This is a proposal. The experiments here cover SQL features and compressed page coverage. No Blood engine throughput or TPC result is claimed.

## 1. Start with the plan that eliminates the most work

I inspected the [22 H queries](https://github.com/duckdb/duckdb/tree/fb14e8592695c59f9173c7664748bad2061b216d/extension/tpch/dbgen/queries) and [99 DS queries](https://github.com/duckdb/duckdb/tree/fb14e8592695c59f9173c7664748bad2061b216d/extension/tpcds/dsdgen/queries) bundled with DuckDB at `fb14e85926`. Every query matched the source blob. The companion CSV records token counts after stripping literals, quoted identifiers and comments. The test focus in each row is a proposed experiment. These are syntax counts, so multiple occurrences need not mean multiple physical scans.

| Feature in DS | Queries | Implementation consequence |
|---|---:|---|
| Equality involving `d_date_sk` | 89 | Build filtered date keys early. 39 queries have multiple such equalities, 164 occurrences in all. |
| GROUP BY | 82 | Specialize grouping and combine partial aggregates while data is local. |
| ORDER BY and LIMIT both present | 80 | Fast bounded selection matters. Many sort after aggregation, where file-level Top-K would be wrong. |
| WITH | 32 | Choose between inlining, sharing and partial fusion. |
| UNION, INTERSECT or EXCEPT | 23 | Implement set semantics including duplicates and NULLs. |
| Window functions | 15 | Share compatible sorts and support spill. |
| Explicit left, right or full joins | 11 | Track which side must survive, even if an equality fails. |
| ROLLUP | 9 | Encode the grouping set separately from real NULLs. |

### First target plan · DS Q3

[Q3](https://github.com/duckdb/duckdb/blob/fb14e8592695c59f9173c7664748bad2061b216d/extension/tpcds/dsdgen/queries/03.sql) filters November dates and one manufacturer, then groups sales by year and brand. It is a better architecture test than a single-column sum.

1. Read the two small dimensions concurrently with sales metadata. Verify uniqueness of each filtered build key after deletes, and create exact mappings from date key to year ID and item key to the ID of the full pair `(brand_id, brand)`. Reserve a miss code. Choose offset arrays for dense domains and a compact hash table for sparse ones.
2. Pass exact domains down to the sales reader. November across years has gaps. A single min/max interval is safe for rejection outside its bounds, insufficient for membership. Test file and page ranges against the actual domain where cheap.
3. For a dictionary-coded fact key, translate each dictionary entry once to its group ID or miss. Operate on the code stream. Map plain fallback pages separately. Never equate local dictionary codes across column chunks.
4. Intersect both masks with visibility. Sum the scaled sales value directly into per-worker slots for `(year_id, brand_pair_id)`. Use a small dense array only when the product fits the worker budget. Track whether any non-null measure contributed. Merge, attach labels and select the ordered 100.
5. If either build has duplicates, a single-valued mapping would lose multiplicity. Use a general join or a proven multiplicity-aware aggregate. Do the same for residual conditions that require build rows.

The ingredients are [Oracle key vectors](https://docs.oracle.com/en/database/oracle/oracle-database/26/inmem/optimizing-in-memory-aggregation.html), [dependency validation](https://openproceedings.org/2026/conf/edbt/paper-138.pdf), [BitEngine](https://www.vldb.org/pvldb/vol19/p5011-athanassoulis.pdf) and [DuckDB's exact probe bitmap](https://github.com/duckdb/duckdb/pull/30110). The experiment is whether building these translations on demand over ordinary Parquet saves enough probes and memory traffic. Compare a normal hash join, a runtime filter plus hash join, direct dimension lookup, and dictionary-to-group translation on identical files.

### First adversarial plan · DS Q72

[Q72](https://github.com/duckdb/duckdb/blob/fb14e8592695c59f9173c7664748bad2061b216d/extension/tpcds/dsdgen/queries/72.sql) joins catalog sales to inventory on item, then requires the sold and inventory dates to have the same week sequence. Joining on item first can create an enormous intermediate. Look up the date attributes on both sides first. Hash on **(item, week sequence)** and evaluate the quantity inequality within the matching bucket. Transfer the legal week domain from filtered sold dates to inventory. Applying the sold-year predicate directly to inventory risks dropping cross-year weeks. Preserve the ship-date test, the two left joins and their multiplicities.

Generalize this into a rule that looks for cheap many-to-one lookups exposing another equijoin condition before a high-fanout join. Cost the extra lookup against avoided candidate pairs. Record build size, pre-residual pair count and peak memory. This is a falsifiable plan hypothesis.

## 2. The core contract

| Boundary | Value passed | Invariant |
|---|---|---|
| Catalog → planner | Table UUID, pinned snapshot, schema IDs, partition specs, policy and immutable file references | All branches, later fetches and retries see the same version of each table. |
| Planner → scheduler | File slices, required field IDs by phase, residual predicates, relevant deletes, filter dependencies | A slice owns a disjoint range of input rows. Reads may overlap. |
| Access path → reader | File identity, absolute row range, selection, exactness, optional scores or group IDs | Distinguish proven matches, possible matches and unknown coverage. Only definitive misses can prune. |
| Reader → pipeline | Encoded column views, validity, selection, ownership of pinned bytes | Every value has an explicit row coordinate and encoding lifetime. |
| Pipeline → breaker | Compact keys, payload references, partial states, estimated and actual bytes | Preserve multiplicity. An expanding join emits matching row pairs or factors, never just a mask. |

Keep physical identity as an interned file handle plus zero-based absolute row position. Represent it implicitly as a base and lane offsets in dense batches. Use `all`, `none`, intervals, bitsets or sparse sorted offsets as appropriate. A selection describes a single input domain. Carry a gather map after compaction and an explicit selection for each input after joins. Keep SQL validity separate from filtering so UNKNOWN survives where required. A dictionary belongs to one encoding domain.

### What to reuse in Blood

Pin [Anomaly Blood v0.0.19](https://github.com/anomalyco/blood/releases/tag/v0.0.19). Treat compiler upgrades like performance-sensitive dependencies. Its [README](https://github.com/anomalyco/blood/blob/v0.0.19/README.md) marks it early pre-alpha and warns about ownership gaps and unaudited TLS.

- Fork [pkg/parquet](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/parquet/README.md) at the decoder boundary. [reader.blood](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/parquet/reader.blood) already has selection bits and scratch buffers. Expose the [footer-only parser](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/parquet/meta.blood), use validated range views with absolute offsets, separate page navigation from decoding and emit typed vectors. The existing whole-file filter/sum interface cannot express Q6's product.
- Reuse Thrift, levels, dictionary kernels and codec implementations after differential tests. Add page indexes, Bloom metadata and exact DECIMAL from integer, fixed and binary storage immediately. Add missing physical types and encodings as fixtures demand. Fail explicitly on unsupported schemas. Nested data can follow the flat benchmarks.
- [pkg/decimal](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/decimal/README.md) has a 96-bit mantissa. Bind precision and scale explicitly, specialize scaled 32/64-bit lanes, widen checked products and partial sums, and provide multiword fallback where the result or intermediate requires it. Test scale and rounding at every cast, division and aggregate boundary.
- Use [Arrow](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/arrow/README.md) for interchange. [pkg/sql](https://github.com/anomalyco/blood/blob/v0.0.19/pkg/sql/README.md) is a database client abstraction. Start with a parser such as libpg_query behind a narrow adapter for the chosen dialect. Own binding through execution in Blood. No delegated query execution.
- Test [SIMD](https://github.com/anomalyco/blood/blob/v0.0.19/std/simd.blood), [work stealing](https://github.com/anomalyco/blood/blob/v0.0.19/std/tasks.blood) and compile-time specialization with [assembly and allocation inspection](https://github.com/anomalyco/blood/blob/v0.0.19/docs/guide/perf.md). Compare bit unpack, Zstd, decimal multiply-add, select, hash probe and group update against tuned native kernels on x86-64 and arm64. Check bounds, overflow branches and accidental copies before betting on the compiler. Keep object-store transport and TLS behind a mature native client via [FFI](https://github.com/anomalyco/blood/blob/v0.0.19/docs/guide/ffi.md). A strict all-Blood dependency rule would change that choice.

## 3. Plan Iceberg and object reads together

Start with REST catalog + Parquet-backed v2 and v3 reads. Resolve a statement's table snapshots concurrently and bind fields by Iceberg ID with name mapping, promotions and missing-field defaults. Project predicates separately through each partition spec. Use inclusive projection for rejection and strict projection to remove proven predicates. Retain residual checks for truncated or uncertain bounds, NULLs, NaNs and schema conversions. Keep the metadata reader replaceable. [The spec](https://iceberg.apache.org/spec/) still marks v4 as developing, while [DuckDB Iceberg #1932](https://github.com/duckdb/duckdb-iceberg/pull/1932) is already preparing for Parquet root and leaf manifests.

**One manifest pass.** Start from the manifest list, reject by partition summaries, decode relevant manifest fields into typed arrays and build file tasks alongside cardinality estimates. Cache immutable decoded manifests across snapshots, with snapshot-specific views for membership, inherited sequence numbers, residuals and visibility. Use known lengths for tail reads. Avoid an extra HEAD per file. Share one in-flight footer decode among readers. Exploit split offsets where present to distribute work before opening huge files, then finalize disjoint row assignments against actual metadata.

**Statistics are hints.** Read the single-field theta sketch's `ndv` property from matching snapshot blob metadata when available, as in [DuckDB Iceberg #1772](https://github.com/duckdb/duckdb-iceberg/pull/1772). Opening Puffin is unnecessary for that estimate. Track confidence separately for post-filter counts, correlations, composite keys and deletes. Never infer uniqueness from an NDV estimate or an Iceberg identifier field. Under weak statistics, sample selectively or build small sides first and reprice the remaining join graph.

The strongest warning comes from [ClickHouse #130058](https://github.com/ClickHouse/ClickHouse/pull/130058). On 98 DS queries over SF100 Iceberg, x86, local disk and 16 threads, enabling both manifest statistics and NDVs reduced total time from **505 to 283 seconds**. The geometric mean time ratio was **0.828**. Q50 and Q93 each went from about 100 seconds to under one second. Q72 slowed 1.44×. Planning also regressed with thousands of manifests. Put a time and request budget on statistics gathering. Record the last estimate and the actual cardinality at every pipeline boundary.

**Visibility.** Resolve applicable delete files concurrently with footer work. Apply the [Iceberg scan rules](https://iceberg.apache.org/spec/#scan-planning) for path, partition and data sequence. Position deletes and vectors can apply at equal sequence, equality deletes require an older data sequence. Account for vector precedence and global unpartitioned equality deletes. Represent position exclusions in file coordinates. Read any equality keys missing from the projection and apply Iceberg's equality semantics. Gate even index-only counts on live visibility. A missing required delete file is a query error.

### Range scheduling

- Maintain per-store limits on outstanding **bytes** and request rate, separately from the CPU worker count. Grow the byte budget while throughput rises. Back off for queueing, throttles and memory pressure. Bound the compressed queue and reserve space for expanded pages before dispatch. Learn S3 and R2 separately. See [Polars, December 2026](https://pola.rs/posts/fast-object-store-reads/) and [DuckDB asynchronous I/O](https://duckdb.org/2026/07/31/asynchronous-io).
- Prioritize critical small dimension builds, delete dependencies, footer reads and dictionary ranges. Overlap those with cheap fact metadata and early reads certain to be used. For pending filters compare expected avoided downstream work to delay on the critical path. A filter may exclude rows only after its producing domain is complete, globally or for a sealed partition.
- Forecast the cost of a range plan from compressed bytes, effective bandwidth, uncovered latency waves, decode throughput and downstream work. Compare alternatives by the bottleneck of overlapped stages plus true dependencies. Coalesce gaps when overfetch costs less than an additional request. A warm resident range bypasses task submission. Recheck queued requests when a filter or Top-K threshold arrives.
- Split large files into row-group batches, then subdivide giant groups by independently decodable page intervals when useful. Assign overlapping source pages a shared owner. Keep metadata and hot ranges in RAM, compressed ranges on NVMe and a limited set of repeatedly expensive columns in execution-ready encodings. Admit them by measured reuse and saved CPU per retained byte. [LiquidCache](https://www.vldb.org/pvldb/vol18/p5662-hao.pdf) motivates this last tier. Include cache population costs.

## 4. Late fetching and late decoding are separate choices

I wrote a single 4,096,000-row INT64 payload column to Parquet with Zstd, varied the page cap and read every actual `OffsetIndex` using Arrow C++. Each trial selected the same **4,096 rows (0.1%)**. The only difference was how clustered they were.

| Rows per selected run | 1,024-row pages | 8,192-row pages | 65,536-row pages | Adjacent ranges at 8,192 |
|---:|---:|---:|---:|---:|
| 1 | 63.93% | 100.00% | 100.00% | 1 |
| 8 | 12.14% | 64.44% | 100.00% | 114 |
| 64 | 1.68% | 12.18% | 64.79% | 53 |
| 512 | 0.30% | 1.61% | 12.79% | 8 |
| 4,096 | 0.13% | 0.40% | 1.60% | 1 |

Percentages are median compressed payload page bytes touched across 101 trials, including page headers. Ranges merge directly adjacent pages. The calculation excludes metadata, predicate columns, extra prefetch and request latency. It measures the opportunity for skipping, not actual network traffic. A real-world warning appears in [Comet #4988](https://github.com/apache/datafusion-comet/issues/4988), where an unsorted warm H Q6 run kept about 1.9% of rows yet read the same bytes with pushdown.

At the 8,192-row cap, runs of 64 touched about 1.58 MiB in 53 ranges versus 13.00 MiB for the entire chunk. Suppose a worker gets 1 GiB/s, has eight concurrent request slots and pays 8 ms of exposed latency per request wave. A simple model gives 7 × 8 + 1.55 ≈ 58 ms for the fragmented option and 8 + 12.70 ≈ 21 ms for one contiguous read. These are illustrative assumptions. Try bridging short gaps before choosing. If other work hides latency, the smaller transfer can win.

For independent matches at probability `p`, a page of `r` rows is touched with probability `1 − (1 − p)^r`. Once a mask exists, count actual intersecting bytes and ranges in each target column. Learn from adjacent groups to predict coverage before the mask exists.

| Conditions | Read strategy | Execution strategy |
|---|---|---|
| Many survivors or cheap fixed-width data | Fetch contiguous projected ranges early | Decode once and stream dense vectors. |
| Few survivors spread everywhere | Prefetch payload bytes in parallel with keys | Avoid unnecessary conversions, string copies and arithmetic. Decompress a touched compressed page as required. |
| Few surviving page intervals | Resolve predicates first, then coalesce per-column ranges | Skip whole pages and selectively unpack the remainder. |
| Few winners after a limit | Carry row references if later fetch is cheap | Regroup winners by file and page, gather and restore result order. |

Use [ColumnIndex and OffsetIndex](https://parquet.apache.org/docs/file-format/pageindex/) to turn predicate pages into **row intervals** and those intervals into each column's own page offsets. Do not assume equal page boundaries. Include required dictionaries and handle mixed plain and dictionary pages. On missing optional indexes use coarser reads. Keep predicate values needed in projection. Profile [selecting packed integers before unpack](https://www.microsoft.com/en-us/research/publication/selection-pushdown-in-column-stores-using-bit-manipulation-instructions/) per CPU and encoding against a dense SIMD loop.

For each safe predicate stage measure elapsed decode/evaluation cost per rejected input, including marginal I/O for new columns. Reorder only deterministic, non-throwing independent operations, then trial the full chain. Keep trial state separate from filter-disable heuristics. Re-evaluate on layout or selectivity drift. Hoist repeated expressions and comparisons into dictionary lookups where valid. [ClickHouse #136498](https://github.com/ClickHouse/ClickHouse/pull/136498) and [Arrow's late-materialization work](https://arrow.apache.org/blog/2025/12/11/parquet-late-materialization-deep-dive/) are useful implementation references.

## 5. Optimize the whole query

### Relational optimizer

Bind to a typed relational DAG with explicit column lineage, nullability, volatility, keys, row width, sort order and partitioning. Normalize scalar expressions, fold constants, propagate equalities, simplify null-rejecting outer joins, push filters and projections, and decorrelate subqueries before enumerating joins. Include semi, anti, mark and single-row semantics. Keep a general dependent execution fallback for correctness, with a counter that should reach zero on the standard workloads.

Use connected-subgraph dynamic programming with legality checks for non-inner joins. Keep alternatives for order, partitioning, materialized width and valuable runtime filters. Apply a planning budget with a greedy or beam fallback. Price build memory, fanout before residuals, bytes actually fetched, when a filter will be available, spill and downstream sorting. Reoptimize unfinished work only at safe barriers when actual sizes change the winner. The references are [ClickHouse's join enumerator](https://clickhouse.com/blog/the-new-cost-based-join-optimizer-with-reordering-support-for-non-inner-joins) and [SQL Server's bitmap cost model](https://vldb.org/cidrdb/papers/2026/p29-zhao.pdf).

**Runtime filters are plan outputs.** Publish intervals, short exact sets, dense bitmaps, key-to-group arrays or blocked Bloom filters according to domain width, density, expected probes and cache cost. Reuse structures already built by the join. Apply them to equivalent keys across safe projections, grouping keys and encodings. Use [RPT+](https://yimingqiao.github.io/files/rpt_plus.pdf) to guide selective propagation across multiple edges. Drop unprofitable filters without affecting results. Bloom positives still need verification. A Bloom miss on the preserved side of an outer join may bypass a probe but cannot discard the row. An anti join requires exact evidence to discard matches.

**Share work beyond identical CTEs.** Compare a shared wider scan plus separate masks against specialized scans. Price added payload columns, lost pruning and buffer lifetime. Apply [Bruno et al., PVLDB 20(3)](https://www.vldb.org/pvldb/vol20/p623-bruno.pdf) to fuse compatible expressions.

| Query | Plan to test | Failure to guard against |
|---|---|---|
| H6 | Read ship date, quantity and discount. Reuse discount in the product. | Reading discount twice or doing a second remote round for nearly every price page. |
| H11 | Share the filtered partsupp join between grouped and global sums. | Losing the global aggregate's empty-input semantics. |
| H17 / H21 | Restrict correlated work to selected part or order keys. | In H21 the evidence must involve a different supplier. |
| DS9 | One sales scan, five quantity masks, five counts and ten AVG states. Preserve the outer reason filter. | Rewriting CASE unsafely, mishandling NULL denominators, or returning a row when the outer relation is empty. |
| DS28 / DS88 | Share fact scans across branches with different filters or time windows. | Merging distinct states or branch criteria. |
| DS50 / DS93 | Build filtered returns early. In Q93 prove the reason join rejects unmatched returns. | Matching on just one column of the item and ticket key. |
| DS51 / DS67 | Partitioned window sorting and prefix frames, plus rollup for Q67. | Treating input NULLs as subtotal markers or losing peer semantics. |
| DS78 | Push an OR of two composite candidate filters only after proving both misses cannot survive. | Using AND or removing the actual left joins. |

### Make the runtime decisions inspectable

An EXPLAIN ANALYZE profile should make these choices explicit. For each dimension, record filter creation time and which file, row-group, page or CPU work it actually saved. For each payload column, record the estimated and actual page coverage, compressed bytes and request waves. Use this decision rule as a starting point and calibrate against traces.

```text
now       = critical_path(prefetch_now, decode_after_masks, downstream)
wait      = critical_path(finish_masks, coalesced_survivor_reads, selective_decode, downstream)
probe     = critical_path(early_key_ranges, sample_then_replan, remaining_work)
decision  = lowest expected elapsed time under memory and request limits
```

At high uncertainty, run a bounded sample while other files make progress. Charge a shared column only once. Retain a baseline path and randomly replay sampled decisions outside the timed trial to estimate policy regret. A controller trained only on its own choices can get stuck in the wrong mode.

### Execution and memory

- Start with push pipelines and work-stealing morsels. Tune batch size to live bytes, sweeping 512–8,192 rows independently of I/O units. Dispatch by type, encoding and validity outside the loop. Precompile common scan/filter/project, probe and aggregate kernels. Fall back to vector expressions for rare combinations.
- Generate a small typed instruction sequence for each pipeline. Compose existing kernels immediately. Only compile a hot pipeline when estimated remaining CPU savings exceed compilation and switching cost. Switch at a batch boundary with the same state layout. [Redshift FastCompose, VLDB 2026](https://www.amazon.science/publications/fastcompose-eliminating-compilation-cold-starts-in-query-execution-with-composition) and [LingoDB with TPDE](https://www.vldb.org/2026/Workshops/VLDB-Workshops-2026/ADMS/ADMS26_2.pdf) motivate measuring this against an AOT-only baseline.
- Use direct-address joins for dense keys, compact hash tables with fingerprints and batched probes otherwise. Partition when a shared build exceeds cache or memory. Split skewed partitions, isolate heavy keys and bound output buffers for duplicate explosions. Benchmark shared vs NUMA-local partitioned tables.
- Aggregate into tiny arrays, local hash tables or radix partitions. Estimate reduction while scanning. Bypass unproductive local grouping when nearly every key is distinct. When order and disjoint ranges are proven, aggregate in order and reconcile any boundary groups. File-local sort metadata alone does not imply global order.
- Use bounded local heaps and shared Top-K thresholds, normalized sort keys and external merging. Push a bound to file or page statistics only when final ordering permits it. Preserve ties, NULL ordering and secondary sort keys. Windows share compatible partitioning and ordering. Spill giant partitions.
- One byte budget covers caches, I/O, pinned pages, dictionaries, hash tables, aggregate states, sorts and result queues. Reserve a minimum for progress. Reclaim speculative reads, evict cheap caches, compact payloads, then spill independent partitions to NVMe. Avoid pinning entire input pages for a few long-lived strings. Test with a forced small cap from day one. See [Saving Private Hash Join](https://duckdb.org/library/saving-private-hash-join-vldb/).

### What was current on December 22

| Evidence | What I would carry over |
|---|---|
| [DuckDB 2.0](https://duckdb.org/2026/10/21/announcing-duckdb-200) and [2.0.1](https://duckdb.org/2026/11/20/announcing-duckdb-201) | Async reads with memory limits, then page-index pruning. [Page-index writing](https://github.com/duckdb/duckdb/pull/27326) is opt-in, so benchmark existing files without indexes too. |
| DuckDB main, Dec 4–17 · [resident ranges](https://github.com/duckdb/duckdb/pull/29778), [column comparisons](https://github.com/duckdb/duckdb/pull/30369), [constant dictionary survivors](https://github.com/duckdb/duckdb/pull/30361), [reusing perfect hash membership](https://github.com/duckdb/duckdb/pull/30485), [two-left-join filtering](https://github.com/duckdb/duckdb/pull/29302) | Remove warm-path handoffs, filter across columns early, specialize survivors, and reuse exact or composite membership. These merges have different scopes. Validate the actual Iceberg scan path. |
| DuckDB Iceberg · [Top-N](https://github.com/duckdb/duckdb-iceberg/pull/1366), [async delete manifests](https://github.com/duckdb/duckdb-iceberg/pull/1755), [parallel position/DV tasks](https://github.com/duckdb/duckdb-iceberg/pull/1954) | Preserve snapshot and file position when gathering. Maintain concurrency in the presence of deletes. Pin the extension revision independently. |
| [ClickHouse 26.11](https://presentations.clickhouse.com/2026-release-26.11/) and [26.12](https://presentations.clickhouse.com/2026-release-26.12/) | Dictionary PREWHERE, adaptive aggregation, experimental Parquet column cache, cost-based joins, Iceberg statistics, ordered aggregation and denser hashes under memory pressure. Test assumptions inherited from sorted native tables. |
| ClickHouse master, Dec 21–22 · [shared footer](https://github.com/ClickHouse/ClickHouse/pull/141719), [parallel object](https://github.com/ClickHouse/ClickHouse/pull/131197), [split offsets](https://github.com/ClickHouse/ClickHouse/pull/141711), [adaptive PREWHERE](https://github.com/ClickHouse/ClickHouse/pull/136498) | Split large scans without multiplying metadata work. Measure marginal filter cost and trial new orders. These are development references beyond the 26.12 baseline. |

Later, test GPU offload only for batches where measured transfer, decode and residency costs leave room for a win. [Oasis](https://www.vldb.org/pvldb/vol20/p941-dann.pdf) is a useful recent example of moving Parquet decoding into specialized hardware. It requires different hardware assumptions from the CPU target.

## 6. Full-text search as another scan access path

Build this after the row-selection contract stabilizes. No search component should be required to read a standard Iceberg table.

**Iceberg has two relevant mechanisms.** [Puffin](https://iceberg.apache.org/puffin-spec/) can contain arbitrary blobs for indexes or statistics. Its defined blob types cover theta sketches and deletion vectors. The open [secondary-index proposal #16961](https://github.com/apache/iceberg/pull/16961) describes separate index metadata, per-snapshot extracts, tracking files and immutable regions. Its [December draft](https://github.com/pvary/iceberg/blob/1d3df0520caed524fd930e57211f5b4e45663bc3/format/index-spec.md) defines only `scalar`. [REST registration](https://github.com/apache/iceberg/pull/16963) and a [scalar reference implementation](https://github.com/apache/iceberg/pull/18187) are still open. There is no interoperable FTS posting format to target yet.

### Layout and lifecycle

1. Keep a separate catalog pointer to an immutable, versioned coverage manifest, outside the table's orphan-file cleanup prefix. Publish by atomic compare-and-swap after all objects validate. Design the catalog adapter around snapshot extracts. A custom Puffin blob is a packaging option. Independently seekable blocks must remain range-readable.
2. Bind each logical segment to table UUID, immutable file identity, file row interval, source field IDs, analyzer fingerprint and index format version. Index complete physical rows once and apply visibility at query time. NULL text, stop words, token positions and normalization must agree with the fallback tokenizer.
3. Pack small segments into objects by partition and time locality. Store partition summaries and a term-to-segment routing layer above them so an unscoped rare term need not trigger one GET per file. Treat missing routing entries as unknown unless coverage is complete. Map dense segment doc IDs to file row positions with a run table. A segment can span files, but compaction must never silently transfer old row ordinals to new files. Index added files, reuse unchanged files, ignore removed ones and retain objects needed by older snapshots or active queries.
4. At query time intersect the pinned file list with validated coverage. Scan uncovered ranges using the identical analyzer. Missing or bad optional indexes fall back to source data. Exact token hits may bypass the text column. N-gram or approximate prefilters require residual verification. Reapply deletes and access policies, including for counts.

[Quickwit splits](https://quickwit.io/blog/quickwit-101), [IndexTables companion indexes](https://www.indextables.io/blog/companion-mode-0.5.0), [StarTree on Iceberg](https://startree.ai/resources/full-text-search-on-iceberg/) and [AWS's December OpenSearch design](https://aws.amazon.com/blogs/big-data/inside-the-amazon-opensearch-service-optimized-engine/) offer concrete precedents. Use Tantivy as a reference and optionally as a local index builder behind a coarse adapter. A native Blood reader should issue planned byte ranges, avoiding a remote request per local seek.

### Two query paths

**Boolean predicates and analytics.** Cache the segment directory and a sparse term-to-block map. Batch dictionary lookups into front-coded blocks. Inline rare document IDs, use delta-packed blocks or PFor for ordinary postings and switch to bitmaps for dense local ranges. Tune the crossover. Keep term frequencies, lengths and positions independently readable. A phrase requests positions only for viable candidates or verifies text. A count over an exact term can skip all scoring data. Intersect with SQL, runtime join and delete masks, then aggregate or fetch the needed Parquet pages. Cache raw immutable hits independently of sliding time windows, as in [Quickwit #6760](https://github.com/quickwit-oss/quickwit/pull/6760).

**Ranked search.** Define BM25 over the authorized live snapshot corpus. SQL filters determine eligible hits. Compute live document count, per-field length totals and term document frequencies across all relevant segments and the uncovered tail, with corrections for deletions. If exact statistics are unavailable, scan to recover them. Share one set of weights across workers. Only eligible, confirmed hits establish a competitive threshold. A join that can multiply or reorder results can prevent early limiting. Fetch winner payloads grouped by file and page.

Begin with exhaustive scoring for a correctness oracle. Compare block-max WAND on sparse queries and vectorized block-max MAXSCORE on dense disjunctions. Store conservative per-term block max frequency and minimum length, or all competitive frequency/length pairs. Derive safe bounds using current corpus statistics, round upward and only skip below the threshold. Break ties deterministically. The [Tantivy scorer](https://github.com/quickwit-oss/tantivy/blob/0.27.0/src/query/term_query/term_scorer.rs) documents the risk of caching only a segment-local maximizing pair.

Useful implementation details come from [ClickHouse's sparse dictionary](https://clickhouse.com/blog/clickhouse-full-text-search-object-storage), [lazy PFor](https://github.com/ClickHouse/ClickHouse/pull/127489), [ParadeDB's dense posting tests](https://www.paradedb.com/blog/opening-a-closed-tin-part-2), [turbopuffer MAXSCORE](https://turbopuffer.com/blog/fts-v2-maxscore), and [Pinot's November preprint](https://arxiv.org/abs/2611.11031). ClickHouse's [December 17 BM25 storage merge](https://github.com/ClickHouse/ClickHouse/pull/125775) is distinct from its [open query-time scoring PR](https://github.com/ClickHouse/ClickHouse/pull/117519).

## 7. Build sequence and evidence required

| Milestone | Deliverable | Acceptance test |
|---|---|---|
| 0 · Harness | Pin binaries, compiler, SQL corpus, schemas, seeds, snapshots and physical objects. Add counters before optimization. | Independently reproduce reference answers. Include NULL, decimal, skew, duplicates, boundary timestamps and empty inputs. |
| 1 · Reader | Narrow end-to-end SQL over an Iceberg REST snapshot, plus a standalone reader harness. | H6, H1 and H12. Match an independent decoder, including dictionary fallback, page V1/V2, uneven columns and page-index absence. Track correctness before timing. |
| 2 · Joins | General equality and residual joins, exact maps, key transfer, aggregation, Top-K. | H3, H5, DS3 and DS72. Compare each optimized plan with the general plan and force duplicate build keys. |
| 3 · SQL coverage | Decorrelator, single/mark/semi/anti joins, CTEs, full joins, sets, rollups, exact distinct and windows. | All 22 H and 99 DS fixed cases, then independently generated query substitutions and every statement of multipart templates. A separate [Spark DS corpus](https://github.com/apache/spark/tree/master/sql/core/src/test/resources/tpcds) includes 103 files, with a/b variants for 14, 23, 24 and 39. |
| 4 · Iceberg and scale | Partition evolution, mixed schemas, position and equality deletes, deletion vectors, spill, skew and cancellation. | Compare with an independent Iceberg reader through append, delete, rewrite, rollback and historical scans. Run suites at SF100 and SF1000 with full and restricted memory. |
| 5 · Search | Asynchronous indexing, exact term and phrase masks, then BM25. | Results equal a full retokenization and exhaustive scorer after mutations, partial builds and compaction. Include both broad and scoped searches. |
| 6 · Scale out | Explicit exchange boundaries permit broadcast, repartition, partial reduction, global Top-K and cache-affine scheduling. | Measure remote scan scaling against a single node and against equal aggregate resources. Global runtime filters must cover every producer before exclusion. |

### Benchmark protocol

- Compare [DuckDB 2.0.1](https://github.com/duckdb/duckdb/releases/tag/v2.0.1) with its exact Iceberg extension and [ClickHouse 26.12.4.14](https://github.com/ClickHouse/ClickHouse/releases/tag/v26.12.4.14-stable), then pinned development revisions separately. Include a DataFusion + Iceberg baseline if it covers the same semantics. Record unsupported queries, timeouts and incorrect answers. Report the common subset and the all-query completion count.
- Use unmodified object bytes across engines within each trial. Run unordered and date-clustered tables, both with and without page indexes, and weak versus rich stats. Vary small-file fragmentation, oversized row groups, Snappy vs Zstd, dictionary fallback, skew and delete density independently. Keep optional derived indexes and transformed caches in separate, costed runs.
- Start with local NVMe for CPU isolation, then measure same-region S3 and R2 independently. Fix core count, CPU model, NUMA, RAM, disk, network and connection policy. Disable result caches. Randomize engine order, repeat, record uncertainty and retain plans. A cold client does not guarantee cold provider caches.
- Time catalog resolution through full result consumption. Compare exact values and bags where appropriate. Validate specified order, permit legal ties, and predeclare floating tolerances. Track planning, first byte, first batch, drained time, total suite time, geometric mean paired ratios, worst regressions and concurrent throughput. Measure latency percentiles only with enough samples.
- Explain results with files, groups and pages skipped by each stage, compressed bytes requested and used, requests and retries, wait for filters, decoded values, cycles per row, branch/cache misses, join fanout, peak memory, spill, cache build cost and index freshness. Report raw and indexed search bytes, background work and p99 separately.
- Keep a randomized differential mode that disables one optimization at a time. Test every query under low memory. These are [TPC-H](https://www.tpc.org/tpch/) and [TPC-DS](https://www.tpc.org/tpcds/) derived engineering workloads. Official scores would require the complete benchmark procedures.

**First investment decision.** Run H6, DS3 and DS72 against ordinary Parquet with the same memory and object-store limits as the baselines. If H6 is network-bound, prioritize fewer bytes and fewer serial requests. If DS3 is CPU-bound, inspect translation and grouping. If DS72 explodes before its residual, fix join enumeration. Start specialized compilation only when a measured CPU bottleneck survives those changes.

### Reproducing the page coverage experiment

PyArrow 25.0.1 and NumPy 2.3.5. Initialize `default_rng(123)`. Generate 4,096,000 uniform int64 values in [0, 10⁷). Use one row group, Zstd level 3, no dictionary, page indexes enabled, 1,024-row write batches and a 4 MiB page byte cap. Vary `max_rows_per_page` as shown. For run sizes 1, 8, 64, 512 and 4,096 in that order, take 101 trials each. Reuse the same selections for all three files.

```python
# rng is the generator immediately after producing the payload
n = 4_096_000
runs = 4096 // run_size
starts = np.sort(rng.choice(n - 4096 + runs, runs, replace=False))
starts += (run_size - 1) * np.arange(runs)
rows = (starts[:, None] + np.arange(run_size)).ravel()
# first_row and size are the actual OffsetIndex first_row_index
# and compressed_page_size arrays for the column chunk
pages = np.unique(np.searchsorted(first_row, rows, side="right") - 1)
fraction = size[pages].sum() / size.sum()
ranges = 1 + np.count_nonzero(np.diff(pages) > 1)
```

The 1,024, 8,192 and 65,536 caps produced 4,000, 500 and 63 pages, respectively. Summed page sizes matched the compressed column chunk sizes of 14,063,867, 13,629,391 and 14,181,661 bytes. All pages were contiguous on disk.

