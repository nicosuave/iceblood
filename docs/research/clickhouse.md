# ClickHouse: techniques for iceblood

*Written on 23 December 2026 and kept as written, apart from links and who it addresses. What iceblood does about each technique today is in [the list](../research.md).*

ClickHouse has a lot more to take than the design document lists. The most useful work landed between October and December 2026, and much of it targets Iceberg over object storage directly. The biggest gains come from fetching fewer bytes, waiting on fewer round trips and pruning files before opening them.

All timings are ClickHouse authors’ own measurements on ClickHouse. None has been reproduced here, and items marked open are not merged.

## Take these first

Ranked for a remote, Iceberg-native scanner. The gain column is the authors’ best relevant case, not an average.

| # | Technique | Measured gain | Status |
| --- | --- | --- | --- |
| 1 | Learn the read-through gap from measured first-byte time × bandwidth, instead of a fixed 4 MiB | Up to 9x fewer bytes and 8x faster; Q36 at 1 Gbit/s went from 147 to 41 MB | Open, [#138293](https://github.com/ClickHouse/ClickHouse/pull/138293) |
| 2 | Prune with join keys at three levels: file bounds, row groups, then pages | TPC-DS SF1 with date-partitioned sales: 23.3 → 16.2 s from file skipping alone | Merged, [#128145](https://github.com/ClickHouse/ClickHouse/pull/128145), [#129717](https://github.com/ClickHouse/ClickHouse/pull/129717), [#130906](https://github.com/ClickHouse/ClickHouse/pull/130906) |
| 3 | For ORDER BY … LIMIT, open files in order of their manifest bounds and skip the rest unopened | 10,000 files: 6,088 → 83 ms | Merged, [#139722](https://github.com/ClickHouse/ClickHouse/pull/139722) |
| 4 | Fetch upcoming row groups while the current one decodes, under a memory budget | Up to 2.4x at 20 ms latency over 100 objects | Merged, [#126368](https://github.com/ClickHouse/ClickHouse/pull/126368) |
| 5 | Fetch the next file’s offset index and first row group early, not just its footer | 34% less time over 101 Iceberg files at 20 ms latency | Open, [#129495](https://github.com/ClickHouse/ClickHouse/pull/129495) |
| 6 | Drop every HEAD request; sizes are already in Iceberg metadata | 1,678 fewer requests per query on 1,007 files and 671 manifests | Merged, [#127099](https://github.com/ClickHouse/ClickHouse/pull/127099) |
| 7 | Read manifests ahead on I/O threads, up to 64 at once, and parse them on query threads | 3.2x on 200 manifests at 400 ms per read | Merged, [#127100](https://github.com/ClickHouse/ClickHouse/pull/127100) |
| 8 | Decode short gaps between surviving rows, then drop them, instead of seeking per run | 0.60x time at 50% pass; 0.32x on dictionary columns with a page index | Merged for simple cases, [#131935](https://github.com/ClickHouse/ClickHouse/pull/131935); wider version open, [#128139](https://github.com/ClickHouse/ClickHouse/pull/128139) |
| 9 | Cache offset and column indexes alongside the footer | 203 → 110 requests on a warm 110-file scan, about 30% faster | Merged, [#129430](https://github.com/ClickHouse/ClickHouse/pull/129430), [#133099](https://github.com/ClickHouse/ClickHouse/pull/133099) |
| 10 | Answer partition-only queries, and min/max, from manifests | 215 MB → 0.6 MB read | Ungrouped min/max/count merged, [#124583](https://github.com/ClickHouse/ClickHouse/pull/124583); grouped and filtered open, [#141914](https://github.com/ClickHouse/ClickHouse/pull/141914) |

## Remote Parquet scanner

### Fetching

- **Do not merge a range before the pruning that could exclude it has run.** ClickHouse registers every column chunk up front, so a small dictionary read drags in whole neighbouring columns. One selective query read 235 MB with a 4 MiB gap and 14 MB with 256 KiB, for 45 more reads ([#126187](https://github.com/ClickHouse/ClickHouse/issues/126187)). This is a design mistake to avoid from day one.
- **Compute the gap per storage tier.** #138293 uses the slowly forgotten minimum first-byte time multiplied by average transfer rate, with a 64 KiB floor. Data already on local cache gets an 8 KiB gap ([#133103](https://github.com/ClickHouse/ClickHouse/pull/133103)).
- **Keep the bytes read with the footer.** Page indexes and bloom filters often sit just before it. Reusing them took a point lookup from 4.29 to 2.04 s with the same request count (open, [#138139](https://github.com/ClickHouse/ClickHouse/pull/138139)).
- **Grow request concurrency while reads wait on S3.** Doubling in-flight requests up to 32 made cold 100-file queries 6–39% faster (proposal, [#138259](https://github.com/ClickHouse/ClickHouse/issues/138259)). Tie concurrency to waiting, not to CPU thread count.
- **Give sparse late fetches their own concurrency.** Ten far-apart rows took about three rounds of requests at four threads; more async streams cut 37% (measured on ClickHouse’s native format, [#134087](https://github.com/ClickHouse/ClickHouse/issues/134087)).
- **Cancel in-flight reads when LIMIT is satisfied.** A LIMIT 2 query took 7.1 s because teardown waited for unused reads (open, [#127624](https://github.com/ClickHouse/ClickHouse/pull/127624)).
- **Split one large object across readers.** A 43-query ClickBench run took 0.80x the time at 32 threads ([#131197](https://github.com/ClickHouse/ClickHouse/pull/131197)). Share one parsed footer between those readers, or metadata work explodes: 118.6 → 2.7 s on a file with 60,235 row groups ([#141719](https://github.com/ClickHouse/ClickHouse/pull/141719)).

### Pruning

- Check the bloom filter before reading the much larger dictionary page ([#120907](https://github.com/ClickHouse/ClickHouse/pull/120907)).
- Hash and sort a large IN set once per query, not once per file: 5,380 → 241 ms for 1M values over 100 files ([#129502](https://github.com/ClickHouse/ClickHouse/pull/129502)).
- When row-group statistics prove every row passes, skip the predicate and do not fetch columns only it uses ([#137090](https://github.com/ClickHouse/ClickHouse/pull/137090)).

### Decoding

- **Gap limits that worked:** merge runs separated by at most 128 bytes of failing values, for values up to 8 bytes wide. A 512-byte gap was faster on plain pages but up to 7% slower on dictionary pages (#131935).
- **With a page index or NULLs:** decode densely when runs plus gaps average at most 16 rows, but never touch a page with no survivors (#128139).
- **Adaptive predicate order, with the trial details:** order by cost per rejected row, trial a new order for about 130K rows, and keep it only if it measures at least 3% cheaper. TPC-DS SF100 took 0.92x the time, but one join benchmark query ran 3.07x slower because a runtime filter moved forward and then disabled itself ([#136498](https://github.com/ClickHouse/ClickHouse/pull/136498)).

### Caching

- **Remember which 8,192-row blocks had no match** for a predicate, per immutable file. Repeat runs of three selective queries took 0.47–0.73x the time (open, [#124154](https://github.com/ClickHouse/ClickHouse/pull/124154)).
- **Cache decoded columns per row group**, keyed by file version and decoded type ([#124531](https://github.com/ClickHouse/ClickHouse/pull/124531)). If everything is cached, skip opening the file at all ([#133600](https://github.com/ClickHouse/ClickHouse/pull/133600)). ClickHouse calls this beta and still has it off by default.

## Iceberg planning and deletes

### Metadata

- **Prune before building manifest entries.** ClickHouse builds every entry with all its statistics, then filters. On 49 manifests with about 3.7M entries this cost 7.8 s of planning and 11 GiB of memory; Iceberg’s Java reader took 2.1–3 s ([#139477](https://github.com/ClickHouse/ClickHouse/issues/139477), still open). Evaluating bounds straight from decoded columns would beat ClickHouse here.
- **Keep statistics in typed columns or vectors sorted by field ID**, not maps. A prototype made cold planning of 10,000 files × 100 columns 2.5x faster ([#138394](https://github.com/ClickHouse/ClickHouse/issues/138394)); the merged part gives up to 1.9x ([#139244](https://github.com/ClickHouse/ClickHouse/pull/139244)).
- **Build each pruner once per partition spec and schema**, not once per manifest. Construction was about 62% of statistics-estimation samples ([#133243](https://github.com/ClickHouse/ClickHouse/pull/133243)).
- **Cache the row estimate per snapshot and filter.** Snapshots are immutable, so entries never go stale (open, [#144291](https://github.com/ClickHouse/ClickHouse/pull/144291)).
- **Use the metadata already in the REST catalog response** rather than downloading `metadata.json` again. One small query took 0.55x the time cold and 0.12x warm (open, [#139175](https://github.com/ClickHouse/ClickHouse/pull/139175)). Ask the catalog for referenced snapshots only when history is long ([#128354](https://github.com/ClickHouse/ClickHouse/pull/128354)).

### Deletes

- **Walk the deleted positions, not the rows.** Listing deletes inside each batch beat probing a bitmap per row in all 20 benchmarks, from 1.27x upward (open, [#113437](https://github.com/ClickHouse/ClickHouse/pull/113437)).
- **Force file order only for files whose position deletes need it.** Forcing it everywhere blocked parallelism and row-group reordering; top-K queries became up to 2.7x faster ([#131203](https://github.com/ClickHouse/ClickHouse/pull/131203)).
- **Cache each delete file’s `file_path` ranges.** This avoided opening delete files that cannot apply: 1,280 → 160 GETs (open, [#142899](https://github.com/ClickHouse/ClickHouse/pull/142899)).
- **Cache parsed deletion vectors** by object, offset and size (open, [#122899](https://github.com/ClickHouse/ClickHouse/pull/122899)).

### File layout, for the optional rewrite path

- **End pages at 20,000 rows as well as by size.** A sorted date column otherwise becomes one page per row group and its page index prunes nothing. TPC-DS SF100 on date-sorted files took 0.82x the time ([#132180](https://github.com/ClickHouse/ClickHouse/pull/132180)).
- **Do not interleave input streams within a file.** One writer per stream kept file bounds narrow and made filtered dashboard queries 11–21x faster (proposal, [#138821](https://github.com/ClickHouse/ClickHouse/issues/138821)).

## Joins and runtime filters

- **Choose the filter after the build finishes**, when key count and range are known. ClickHouse’s own review recommends this order: no filter, exact set, exact bitmap, then Bloom ([#131934](https://github.com/ClickHouse/ClickHouse/issues/131934)). In its TPC-H SF100 test, evaluating one filter took 90% of Q17’s CPU, mostly hashing dense integers.
- **Use a sparse exact bitmap for clustered integer keys.** Split the key range into 128-value blocks with a two-byte index per block. TPC-H SF40 Q17 went from 606 to 348 ms (open, [#143320](https://github.com/ClickHouse/ClickHouse/pull/143320)).
- **Otherwise use a split-block Bloom filter:** one hash and one 32-byte block per row, for 2–4.4x less checking CPU ([#136580](https://github.com/ClickHouse/ClickHouse/pull/136580)). Size it from the finished build side; fixed-size filters saturate and get dropped exactly when they matter ([#138719](https://github.com/ClickHouse/ClickHouse/pull/138719)).
- **Add one filter on the full key tuple** for multi-column joins, such as item and ticket number. Per-column filters accept the cross product (open, [#140301](https://github.com/ClickHouse/ClickHouse/pull/140301)).
- **Do not expect range pruning on scattered keys.** In that SF100 test, six rerun TPC-H queries skipped no files or row groups. The gain depends on layout.
- **Interleave probes with prefetching** once the hash table exceeds L2 cache: 11–31% less probe time ([#135959](https://github.com/ClickHouse/ClickHouse/pull/135959)).
- **Densify before spilling.** Filling tables to 90% instead of doubling at half full made joins just over the limit 2.3–3.9x faster than spilling at 8 threads ([#134419](https://github.com/ClickHouse/ClickHouse/pull/134419)).

### DS Q72

Enabling Iceberg statistics slowed Q72 by 1.44x because of join order ([#140278](https://github.com/ClickHouse/ClickHouse/issues/140278)). Two open fixes apply to any optimizer:

1. Let the join graph see through filters between joins. Q72’s inventory quantity comparison was hiding a whole subtree, and exposing it took SF1 from 0.126 to 0.086 s ([#135820](https://github.com/ClickHouse/ClickHouse/pull/135820)).
2. Use key ranges, not just distinct counts, when an earlier join has reduced a dimension. The inventory estimate was 37 times too low ([#137422](https://github.com/ClickHouse/ClickHouse/pull/137422)).

## Aggregation, top-K and set operations

- **Freeze small per-thread hash tables.** Frequent keys keep aggregating in place. A missed key becomes a record in a hash partition, so a rare key is inserted once overall rather than once per thread. If the missed keys keep repeating, the thread returns to normal aggregation. The October revision alone gave a 1.62x geometric mean over 13 ClickBench queries at 64 threads ([#123531](https://github.com/ClickHouse/ClickHouse/pull/123531)).
- **Share one top-K threshold across all threads.** Per-thread thresholds loosen as threads increase. Sharing doubled the row groups skipped and ran about 2x faster ([#124829](https://github.com/ClickHouse/ClickHouse/pull/124829)).
- **Recheck the threshold at every stage:** by page ([#139969](https://github.com/ClickHouse/ClickHouse/pull/139969), about 35% faster cold) and again at delivery ([#131143](https://github.com/ClickHouse/ClickHouse/pull/131143)).
- **Merge ROLLUP levels in parallel by key hash.** DS Q67 at SF100 went from 52.0 to 10.4 s (open, [#132919](https://github.com/ClickHouse/ClickHouse/pull/132919)).
- **Run INTERSECT and EXCEPT DISTINCT as hash joins.** Affected TPC-DS queries ran up to 3x faster ([#129089](https://github.com/ClickHouse/ClickHouse/pull/129089)).

## Pruning bugs to turn into tests

ClickHouse fixed each of these wrong-result bugs, all present in stable releases, between 26.9 and 26.12. They are ready-made fixtures for the pruning work above.

| Trap | Safe rule | Fix |
| --- | --- | --- |
| Iceberg float bounds leave out NaN | Prune negated predicates only when NaN counts are zero | [#126078](https://github.com/ClickHouse/ClickHouse/pull/126078) |
| A manifest’s lower bound exceeds its upper bound | Ignore the pair; it is not an empty range | [#116604](https://github.com/ClickHouse/ClickHouse/pull/116604) |
| The same inversion on a delete file’s `file_path` | Ignore it, or deleted rows come back | [#118181](https://github.com/ClickHouse/ClickHouse/pull/118181) |
| A column name was reused after a drop or rename | Resolve statistics by field ID, never by name | [#128679](https://github.com/ClickHouse/ClickHouse/pull/128679) |
| A manifest holds a NULL partition value | Check the contains-null flag for every partition field | [#129929](https://github.com/ClickHouse/ClickHouse/pull/129929) |
| The join key is a narrowing cast of a column | Do not apply the key’s range to the raw column | [#128128](https://github.com/ClickHouse/ClickHouse/pull/128128) |
| Float join keys: NaN, 0.0 and -0.0 | Make the filter’s equality match the join’s exactly | [#119720](https://github.com/ClickHouse/ClickHouse/pull/119720) |
| A runtime filter’s rejections were cached as the predicate’s | Never cache a verdict that depends on another table | [#119823](https://github.com/ClickHouse/ClickHouse/pull/119823) |
| The offset index does not start at row 0 | Validate the index before trusting row numbers | [#114530](https://github.com/ClickHouse/ClickHouse/pull/114530) |
| UUID statistics sort differently from engine order | Compare in the file’s declared order | [#118387](https://github.com/ClickHouse/ClickHouse/pull/118387) |

Answering min/max from manifests has its own trap: some writers store loose bounds, and ClickHouse returns those as the result (#124583). Treat bounds as pruning hints unless the writer is known to store exact values.

## Changes to the design document

1. **Make range merging depend on pruning state.** The document says to merge gaps when overfetch is cheaper than a request. It should also say that a range is not eligible until its pruning has run.
2. **Protect runtime filters from their own off switch** when predicates are reordered.
3. **Prune manifests during decode**, before materializing entries.
4. **Move file ordering by manifest bounds and the shared top-K threshold into the first scanner milestone.** They are small and need no join machinery.

## What was checked

- The two ClickHouse pull requests in the original plan hold up. #136498 merged on December 22. #130058 merged on December 11, and its 505 → 283 s result and Q72 slowdown match the pull request.
- The non-inner join reordering is confirmed only from the 26.11 changelog ([#120110](https://github.com/ClickHouse/ClickHouse/pull/120110)); the blog post was not read.
- The sweep covered the performance entries in the 26.5–26.12 changelogs that mention Parquet, Iceberg or object storage, plus open and recently merged performance pull requests. Join and aggregation coverage starts at 26.9.
- Descriptions and numbers come from changelog entries, pull requests and issues. Source code was read only for the 128-byte gap limit and the adaptive aggregation design.
- Full-text search was not researched in depth here.
