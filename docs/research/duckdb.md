# DuckDB: changes the first surveys missed

*Written on 23 December 2026 and kept as written, apart from links and who it addresses. What iceblood does about each technique today is in [the list](../research.md). What it says about iceblood describes commit e97b764 and is mostly out of date.*

Yes, there is a lot more to add. The design and the two surveys cover DuckDB’s async reads, page index and exact runtime filters well. They miss most of what DuckDB Iceberg shipped since the summer, plus several engine changes that decide how much a remote scan reads. The biggest addition is pruning Iceberg files by the actual set of join keys. I also compared the list with the Iceberg reader that landed in iceblood today, which already does several of these things and has a few problems DuckDB has just fixed in its own code.

Every speedup below is the DuckDB or DataFusion authors’ own number. None has been reproduced here.

## Add these first

Ranked for a remote, Iceberg-native engine. “Main” means merged but not found in DuckDB v2.0.1.

| # | Addition | Authors’ measured gain | DuckDB status | iceblood today |
| --- | --- | --- | --- | --- |
| 1 | Prune files by the exact join-key set, not its min and max ([#1600](https://github.com/duckdb/duckdb-iceberg/pull/1600)) | TPC-DS `store_sales`, December only: 1,824 files read down to 155 | Merged Nov 5 | Text filters are already sets. Integer filters are only ranges, so integer join keys can’t do this yet |
| 2 | Fetch and decode manifests and delete files in parallel ([#1766](https://github.com/duckdb/duckdb-iceberg/pull/1766), [#1755](https://github.com/duckdb/duckdb-iceberg/pull/1755), [#1304](https://github.com/duckdb/duckdb-iceberg/pull/1304)) | Partition-scoped deletes on S3: 10.4 s to 3.4 s | Merged | Manifests are fetched together but decoded on one thread. Puffin files are fetched one after another |
| 3 | Bloom filters read last, and in merged requests ([#28199](https://github.com/duckdb/duckdb/pull/28199), [#28095](https://github.com/duckdb/duckdb/pull/28095)) | Missing-string lookup: 763 ms to 144 ms, about 460 requests to 22 | #28199 in v2.0.1, #28095 on main | No bloom filter support |
| 4 | Cache the exact byte ranges read, not aligned blocks ([#26096](https://github.com/duckdb/duckdb/pull/26096)) | TPC-H SF5, cold: 16.4 GB down to 5.9 GB transferred | In v2.0.1 | No cache yet, so this is a design choice to get right once |
| 5 | Retries with full jitter, a 20 s cap, `Retry-After` and a per-host retry quota ([#26947](https://github.com/duckdb/duckdb/pull/26947)) | None given; it copies the AWS SDK’s rules | In v2.0.1 | Fixed delays that add up to about 1.2 s, then the query fails |
| 6 | Make a scan wait when the build side feeding its filter is tiny ([#28768](https://github.com/duckdb/duckdb/pull/28768)) | One IMDB scan: 295,628 rows down to 798 | Main | No general join planning yet |
| 7 | Rule out equality-delete files by comparing their key bounds with each data file’s, before reading them ([#1269](https://github.com/duckdb/duckdb-iceberg/pull/1269)) | None given | Merged | Compares keys with row groups, but only after every delete file has been read |
| 8 | Answer `COUNT(*)` from metadata even with deletion vectors ([#1852](https://github.com/duckdb/duckdb-iceberg/pull/1852)) | 3,000 files: 180 ms to 2 ms | Open | Scans |
| 9 | Drop the sort when files are sorted and their ranges don’t overlap ([DataFusion](https://datafusion.apache.org/blog/2026/07/20/sort-pushdown/)) | `ORDER BY` with a limit: 80 ms to 3 ms | Shipped in DataFusion | No sort support yet |
| 10 | Shape file metadata so Iceberg V4 fits without a rewrite | Mostly avoided work later | DuckDB merged V4 development in December | Accepts versions 1 to 3 |

For number 1, the reason is easy to see. Keys such as “every December” are scattered, so their min and max cover almost the whole table. On DuckDB’s 24-file test, bounds alone still read 13 files and the key set read 2. The set should be used everywhere bounds exist: manifests, partitions, files, row groups and pages. It also makes `bucket` partitions prunable by join keys.

When the set is capped, count distinct values rather than build rows. DuckDB counted rows, and one scan went from 434 files to 1,586 when the build side grew from 50 rows to 51 ([#28106](https://github.com/duckdb/duckdb/pull/28106)).

## Fix in iceblood now

I read iceblood at commit [e97b764](https://github.com/nicosuave/iceblood/commit/e97b764) against DuckDB’s recent fixes. These come from reading the code. I did not run it or write failing tests.

**Correctness**

- **Position deletes ignore the partition spec.** `apply_positions` and `apply_vectors` in `pkg/scan/table.blood` match by file path and sequence number only. The spec also requires the same partition spec and values. Only equality deletes may be global. DuckDB fixed the same gap in [#1863](https://github.com/duckdb/duckdb-iceberg/pull/1863).
- **The scan trusts min and max without checking the column order.** The vendored reader’s `stats_can_match` requires a known order, but the scan’s own checks in `pkg/scan/unit.blood` don’t. A file with an order we don’t understand could be pruned wrongly. DuckDB has this fix open in [#30382](https://github.com/duckdb/duckdb/pull/30382).

**Speed on remote tables**

- **Puffin files are read one at a time.** The comment on `Pool.read_ranges` says “side by side”, but it waits for each object before asking for the next. A table with deletion vectors in 100 Puffin files pays 100 round trips in a row.
- **Planning uses one worker’s connections.** Manifests and Puffin reads all go through `loops[0]`, which gets `max_conns / workers`. With the defaults that is 64 of 256 connections.
- **Planning is a chain of waits.** Manifests, deletion vectors, position deletes, equality deletes and data footers each finish before the next begins. Footers for surviving files could start as soon as their manifest is decoded. That last idea is mine, not DuckDB’s.
- **One burst of throttling can close the tap.** Each 503 halves that worker’s request cap, so six in one burst take 64 down to 1, and each success adds back only one. Halve once per round trip instead.
- **The read gap divides by the most requests ever in flight, not the current number.** Late in a scan, when few requests remain, it still behaves as if the network were full. DuckDB doesn’t divide at all and allows gaps up to 32 MiB, where iceblood stops at 1 MiB. Which is better needs a benchmark.
- **Text sets are searched one by one.** `any_between` loops over every value for each row group and page. Position-delete scans pass every surviving data file’s path, so this grows as files times pages. Sort once and use binary search, as `names_any` already does.

**Already right, no work needed**

- Skips manifests with no live files (DuckDB [#1769](https://github.com/duckdb/duckdb-iceberg/pull/1769)).
- Reads old 4-byte bounds after an `int` to `long` change ([#1711](https://github.com/duckdb/duckdb-iceberg/pull/1711)).
- Reads deletion vectors directly from the manifest’s offset, without the Puffin footer ([#1787](https://github.com/duckdb/duckdb-iceberg/pull/1787)).
- Applies deleted positions once per row group, without a lock or a lookup per row ([#1840](https://github.com/duckdb/duckdb-iceberg/pull/1840)).
- Reads only the needed rows of shared position-delete files ([#1869](https://github.com/duckdb/duckdb-iceberg/pull/1869), still open in DuckDB).

## More for Iceberg planning and deletes

**Before any data file is opened**

- **Load all of a query’s tables at once, before binding** ([#1646](https://github.com/duckdb/duckdb-iceberg/pull/1646)). At 20 ms per catalog request, binding all 99 TPC-DS queries fell from 11.8 s to 3.0 s.
- **Keep parsed table metadata apart from credentials** ([#1739](https://github.com/duckdb/duckdb-iceberg/pull/1739)). Vended credentials expire while the metadata stays valid. Caching them together throws away good metadata.
- **Cache parsed manifests and the index from data files to their deletes** ([#1741](https://github.com/duckdb/duckdb-iceberg/pull/1741), [#1737](https://github.com/duckdb/duckdb-iceberg/pull/1737), [#1738](https://github.com/duckdb/duckdb-iceberg/pull/1738)). Both are immutable for a snapshot.
- **Prune on `OR`, `NOT IN` and `!=`** ([#1826](https://github.com/duckdb/duckdb-iceberg/pull/1826)). An `OR` across different columns is still open ([#1873](https://github.com/duckdb/duckdb-iceberg/pull/1873)). iceblood’s filter type can’t express any of these yet, so settle its shape early.
- **Step a strict bound before transforming it** ([#1861](https://github.com/duckdb/duckdb-iceberg/pull/1861), open). `ts < midnight` should not read the day that starts at midnight. iceblood’s inclusive integer ranges give this for free if the SQL layer subtracts one first.
- **Skip a file by its partition value before opening it, inside distributed tasks too** ([#1804](https://github.com/duckdb/duckdb-iceberg/pull/1804)). One TPC-DS task needed 366 of its 2,002 files but touched all of them.
- **Let the catalog plan the scan when it can** ([#1204](https://github.com/duckdb/duckdb-iceberg/pull/1204), [#1375](https://github.com/duckdb/duckdb-iceberg/pull/1375)). The request has to carry `IN` lists, or the server returns every file.
- **Read only what changed between two snapshots** ([#1372](https://github.com/duckdb/duckdb-iceberg/pull/1372), open), filtering at the manifest level.

**Ordered queries**

- **Order files by their bounds for `ORDER BY ... LIMIT`** ([#1089](https://github.com/duckdb/duckdb-iceberg/pull/1089), [#1779](https://github.com/duckdb/duckdb-iceberg/pull/1779)). The ClickHouse survey has the idea. DuckDB adds the traps: ties under a multi-column sort, and float files that may hold NaN.

**Deletes**

- **Use a hash filter for equality deletes** ([#1324](https://github.com/duckdb/duckdb-iceberg/pull/1324)). A table of about 15 billion rows went from unfinished after 10 minutes to 28 s. iceblood already uses hash sets.
- **Treat equal lower and upper `file_path` bounds as naming one file** ([#1752](https://github.com/duckdb/duckdb-iceberg/pull/1752), [#1754](https://github.com/duckdb/duckdb-iceberg/pull/1754)). It cut candidate checks from 84,640 to 1,840. iceblood gets the same result from its binary search, but its equality-delete matching still compares every delete with every data file.
- **Split delete reads into small tasks that waiting workers also run** ([#1766](https://github.com/duckdb/duckdb-iceberg/pull/1766)). Otherwise the threads that wait are the ones the reads need. DuckDB settled on four delete files per task.

## More for remote reads and Parquet

**Bloom filters**

- Check every filter’s min and max for the row group first. Read a bloom filter only if they can’t decide ([#28199](https://github.com/duckdb/duckdb/pull/28199)).
- Use them only for equality ([#29105](https://github.com/duckdb/duckdb/pull/29105), [#29135](https://github.com/duckdb/duckdb/pull/29135)).
- Limit what a merged read may hold. DuckDB allows 32 MiB per column and an eighth of free memory.
- Look through casts that keep the value, such as `int` to `bigint` ([#28550](https://github.com/duckdb/duckdb/pull/28550)).

**Cache**

- **Switch to whole chunks when page reads pile up** ([#27772](https://github.com/duckdb/duckdb/pull/27772)). After four small cached pieces of a chunk, the next miss fetches all of it, if it fits in a quarter of memory. Without this, page pruning slowly fills the cache with fragments.
- **Read small files whole** ([#26096](https://github.com/duckdb/duckdb/pull/26096)). For 300 small files this meant 300 requests instead of 1,200.
- **Don’t open a file that is fully cached** ([#30455](https://github.com/duckdb/duckdb/pull/30455)). DuckDB was sending a request only to estimate network speed.
- **Size speculative reads separately from large ones** ([#30498](https://github.com/duckdb/duckdb/pull/30498), open). Larger blocks then cut requests up to 4x without wasting bytes on guesses.
- **Share an on-disk cache between processes** ([#30464](https://github.com/duckdb/duckdb/pull/30464), open), or spill the memory cache to disk ([#24062](https://github.com/duckdb/duckdb/pull/24062)).

**Scheduling and memory**

- **Start all payload reads together after the filter** ([#27690](https://github.com/duckdb/duckdb/pull/27690)). DuckDB found 12 requests going out in 8 waves.
- **Cap the read-ahead backlog at an eighth of memory** ([#25183](https://github.com/duckdb/duckdb/pull/25183)), and give the memory back when the scan runs dry, not when the query ends ([#28687](https://github.com/duckdb/duckdb/pull/28687)). Otherwise later operators spill for no reason.
- **Tell the scan about a plain `LIMIT`** ([#30615](https://github.com/duckdb/duckdb/pull/30615), open). One test claimed 1 row group instead of 256.
- **Keep read-ahead in one layer.** httpfs removed its hidden read-ahead so the scan decides ([httpfs #381](https://github.com/duckdb/duckdb-httpfs/pull/381)).

**Transport**

- S3 can answer a slow request with `400 RequestTimeout`. Retry it, although other 400s are final. iceblood treats it as final today.
- Reusing connections was worth 1.9x to 3.0x over TLS ([httpfs #343](https://github.com/duckdb/duckdb-httpfs/pull/343)). iceblood already does this.
- Refresh DNS now and then. DuckDB shares a lookup cache with a 5 s lifetime ([httpfs #441](https://github.com/duckdb/duckdb-httpfs/pull/441)). iceblood resolves each host once per worker and keeps it for as long as the pool lives.

**Decoding**

- **Unpack bits with shuffles the compiler can vectorise** ([#29515](https://github.com/duckdb/duckdb/pull/29515)). This matters more for us, because Blood has no 64-bit integer SIMD lanes or gathers.
- **Validate a dictionary’s text once** ([#30112](https://github.com/duckdb/duckdb/pull/30112)), 11 to 17% faster.
- **Group delta decoding around skipped rows** ([#30072](https://github.com/duckdb/duckdb/pull/30072)), 13 to 18% faster.
- **Pass run-length data on as dictionary vectors** ([#29075](https://github.com/duckdb/duckdb/pull/29075)). DuckDB did this for its own storage format. The idea carries over to Parquet.

## Joins, runtime filters and the optimizer

These matter to a remote scanner because a filter that arrives in time means bytes never requested. All are on main only, except keeping dictionaries alive through joins, which appears in v2.0.1’s history.

- **Build one filter per key column in multi-key joins** ([#28726](https://github.com/duckdb/duckdb/pull/28726), [#28789](https://github.com/duckdb/duckdb/pull/28789)). A filter on the combined hash can’t be checked against a single column. In TPC-DS Q93 at SF10, all 28.8 million fact rows reached the join.
- **Also probe the key combinations a row group could hold** ([#30206](https://github.com/duckdb/duckdb/pull/30206)). If two columns have few possible values, test up to 2,048 pairs against the combined filter. One test went from 96 row groups to 3.
- **Push filters through casts that keep the value** ([#28689](https://github.com/duckdb/duckdb/pull/28689), [#28717](https://github.com/duckdb/duckdb/pull/28717), [#29938](https://github.com/duckdb/duckdb/pull/29938)). The first author reported TPC-DS Q72 at SF1000 going from 56 s to 1.5 s, measured before the final version was narrowed.
- **Create filters for more join types**: right anti joins ([#28791](https://github.com/duckdb/duckdb/pull/28791)), exact single-key anti joins ([#30402](https://github.com/duckdb/duckdb/pull/30402)), and joins that keep the right side ([#29591](https://github.com/duckdb/duckdb/pull/29591)).
- **Stop applying a filter that no longer removes anything** ([#29476](https://github.com/duckdb/duckdb/pull/29476)). Measure that in rows, not dictionary entries ([#28515](https://github.com/duckdb/duckdb/pull/28515)).
- **Test a small filter before hashing and before touching buckets** ([#29738](https://github.com/duckdb/duckdb/pull/29738), [#29768](https://github.com/duckdb/duckdb/pull/29768)). Up to 23% and 9% faster.
- **Keep dictionaries alive through joins** ([#23360](https://github.com/duckdb/duckdb/pull/23360), [#23447](https://github.com/duckdb/duckdb/pull/23447)), so text stays as ids until output.
- **Estimate a scan from the rows left after pruning** ([#28793](https://github.com/duckdb/duckdb/pull/28793)). Iceberg manifests let us do that before opening any file.
- **Aggregate only the keys that are needed** ([#28579](https://github.com/duckdb/duckdb/pull/28579)), and partly aggregate below joins even under `ROLLUP` ([#28790](https://github.com/duckdb/duckdb/pull/28790)).
- **Turn a join into a semi join when its columns aren’t used** ([#28880](https://github.com/duckdb/duckdb/pull/28880)).

## Get ready for Iceberg V4

V4 is still a proposal with no release date, but DuckDB merged working support between December 4 and 20. Three changes affect how iceblood should store file metadata now:

- **Manifests become Parquet, in a tree.** One root file can list data files directly or point to leaf manifests ([#1862](https://github.com/duckdb/duckdb-iceberg/pull/1862), [#1866](https://github.com/duckdb/duckdb-iceberg/pull/1866)). Planning could then use our own Parquet scanner and read only the columns it needs.
- **A data file and its deletion vector sit in one entry** ([#1889](https://github.com/duckdb/duckdb-iceberg/pull/1889)). Matching deletes to files almost disappears.
- **Column stats become typed, with a flag for whether they are exact** ([#1886](https://github.com/duckdb/duckdb-iceberg/pull/1886)). Counts from metadata are safe only when that flag is set.

For now, keep planning’s internal file list independent of Avro, store bounds as typed columns, and let an entry carry its own deletion vector. Don’t implement V4 itself yet.

## Worth taking from DataFusion

- **Drop the sort entirely** ([sort pushdown](https://datafusion.apache.org/blog/2026/07/20/sort-pushdown/)). If each file is sorted and no ranges overlap, read the files in order. Full sorts ran about 2x faster and `LIMIT 100` queries 27x to 49x. Iceberg records both the sort order and the bounds, so we can check this while planning. The surveys only reorder files.
- **Skip nested fields nobody asked for** ([#24090](https://github.com/apache/datafusion/pull/24090)). One Comet query went from 1.35 TB read to 30.9 GB. iceblood reads only top-level columns today, so build this in when nested types arrive.
- **Re-check remaining row groups as a top-N fills up** ([#22450](https://github.com/apache/datafusion/pull/22450)), up to 4.2x.
- **Reuse the physical plan for repeated point lookups** ([point queries](https://datafusion.apache.org/blog/2026/10/24/point-queries/)). A prototype got 2x to 3x more lookups per second on local disk. Remote latency would hide most of that gain unless the data is cached.

## Bugs to turn into tests

Each returned wrong rows, failed, or skipped too little in DuckDB. None is in the two surveys.

| Case | What must hold |
| --- | --- |
| Column widened after files were written ([#1711](https://github.com/duckdb/duckdb-iceberg/pull/1711), [#1839](https://github.com/duckdb/duckdb-iceberg/pull/1839)) | Old bounds and old equality deletes compare in the new type |
| Partition field and its source column both dropped ([#1885](https://github.com/duckdb/duckdb-iceberg/pull/1885)) | Deletes under the old spec still apply |
| Position delete stored under another spec ([#1863](https://github.com/duckdb/duckdb-iceberg/pull/1863)) | It does not apply. Only equality deletes are global |
| Partitions `+0.0` and `-0.0` ([#1819](https://github.com/duckdb/duckdb-iceberg/pull/1819)) | They are different partitions |
| NaN partition against delete-manifest bounds ([#1715](https://github.com/duckdb/duckdb-iceberg/pull/1715)) | The delete manifest is kept |
| Several deletion vectors in one Puffin file ([#1450](https://github.com/duckdb/duckdb-iceberg/pull/1450)) | The offset is part of a vector’s identity |
| Delete files without field ids ([#1896](https://github.com/duckdb/duckdb-iceberg/pull/1896)) | The name mapping applies to them too |
| Manifest without a `content` header, as BigQuery writes ([#1892](https://github.com/duckdb/duckdb-iceberg/pull/1892)) | Use the manifest list’s value |
| Row ids with several Avro blocks or DELETED entries ([#1765](https://github.com/duckdb/duckdb-iceberg/pull/1765)) | Ids follow block order and skip DELETED entries |
| Truncated text bounds that aren’t valid UTF-8 ([#1418](https://github.com/duckdb/duckdb-iceberg/pull/1418)) | Compare as bytes |
| Integer `truncate` near the type’s minimum ([#1916](https://github.com/duckdb/duckdb-iceberg/pull/1916)) | No wraparound |
| Ties with a multi-column `ORDER BY ... LIMIT` ([#1774](https://github.com/duckdb/duckdb-iceberg/pull/1774)) | Tied files are still read |
| `LIMIT` above `UNNEST` or with a computed `OFFSET` ([#29015](https://github.com/duckdb/duckdb/pull/29015)) | The scan doesn’t stop early |
| Unknown Parquet column order ([#30382](https://github.com/duckdb/duckdb/pull/30382)) | Ignore min, max and the page index |

From reading the code, iceblood looks right on widened columns, dropped sources, the missing header and truncated text. It looks wrong on the position-delete and column-order cases.

## Corrections to the earlier research

- **The self-tuning read gap is not new to ClickHouse.** The ClickHouse survey ranks it first, from an open pull request. DuckDB merged the same idea on June 2 and ships it in v2.0.1 ([#23003](https://github.com/duckdb/duckdb/pull/23003)). iceblood has its own version too.
- **Pruning by small key sets is proven for Iceberg.** The StarRocks survey proposed it. DuckDB’s #1600 is a merged version with numbers.
- **Native transport and a C SQL parser are out.** The design still recommends both. The pure-Blood rule replaces that advice, so the design text should be updated.
- **V4 is further along than the design suggests.** It mentions one DuckDB change. DuckDB has since merged the metadata tree, deletes and writes.

## What was checked

- About 4,000 DuckDB pull requests merged from June to December, by title, with the relevant ones read in full. Also 658 for DuckDB Iceberg, 147 for httpfs, and many of the open ones. GitHub caps each search at 1,000 results, so a few may be missing.
- DuckDB’s source for the read gap, prefetch choice, read-ahead memory and deletion vectors. Other items rest on the pull request text.
- Release status from v2.0.1’s git history. For DuckDB Iceberg, “merged” doesn’t say which extension release has it.
- The DuckDB and DataFusion blog posts, partly through a summariser.
- Nothing was built or benchmarked.
