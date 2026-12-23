# What the fastest engines do, and what iceblood does

Every technique from our research, with what the source engine really does, its safeguards, and where we stand. It exists because we once copied ClickHouse's bandwidth formula without the guard that makes it safe, and read up to four times what DuckDB did.

**Using it**

1. Before building something listed here, read the source's change and copy its safeguards, or say here why not.
2. In the pull request, name the source and every deliberate difference.
3. Change the row in that same pull request.
4. A technique that skips work gets a name in `scan.SHORTCUTS`, so that `iceblood --without NAME` leaves it out. Its answers must be the same without it. A test in `pkg/engine` compares them.

**Status:** *built*; *differs* (built, but not as the source does it; the row says whether that is on purpose); *missing*. Statuses come from reading the code at 84f7270 on 23 December 2026, and from runs where a number is given. Speedups named are the source authors' own.

**Sources:** the write-ups, whole and with their limits, are in [research/](research): [ClickHouse](research/clickhouse.md), [StarRocks](research/starrocks.md), [DuckDB](research/duckdb.md), [full-text search](research/full-text-search.md), [vector search](research/vector-search.md), [table maintenance](research/table-maintenance.md), [JIT and SQL functions](research/jit.md) and [academic papers](research/academic.md). The [design](design.md) came before them; rows that come from it say "design" and its section. New research goes into `research/` when it is written, and each technique in it gets a row here, *missing* ones too. Below, CH, SR, D and DI stand for pull requests of ClickHouse, StarRocks, DuckDB and DuckDB Iceberg.

## Bytes read against DuckDB 2.0.1

TPC-H SF10 `lineitem`, one file a month (84 files), cold, from SQL, on `s3sim` with 20 ms to first byte. Single runs.

| Query | iceblood MB | DuckDB MB | Cause |
|---|---:|---:|---|
| Q1, Q6, Q12 | 310, 43, 107 | 311, 43, 108 | |
| Q12 with deletes | 107 | 108 | |
| Q1, Q6, Q12 on small files | 431, 426, 393 | 1579, 1579, 1973 | |
| `LIMIT 5` | 5 | 72 | |
| `ORDER BY l_shipdate DESC LIMIT 10` | 0.06 | 0.06 | |
| `ORDER BY l_extendedprice DESC LIMIT 5`, every column | 33 to 74 | 139 to 185 | |
| `ORDER BY l_quantity DESC, l_orderkey LIMIT 5`, every column | 276 | 335 | |
| The same on a table with equality deletes on `l_orderkey` | 276 | 336 | |
| `ORDER BY l_comment LIMIT 4`, every column | 119 | 293 | |
| `l_extendedprice > 104900` | 7.3 | 7.4 | |
| `COUNT(*)` | 0.05 | 0.005 | |
| `date_trunc('month', l_shipdate) = …` | 0.7 | 0.7 | |
| `year(l_shipdate) = 1994` | 7.2 | 7.4 | |
| `CAST(l_shipdate AS TIMESTAMP) = …` | 0.7 | 0.7 | |
| OR of two date ranges, each with another filter | 0.4 | 3.2 | |
| OR of two key ranges, with an OR of two dates | 122 | 484 | |
| `<>` with `NOT IN` | 231 | 233 | |
| `l_orderkey IN` three far-apart values | 191 | 233 | |
| `l_orderkey = 12345`, every column | 186 | 475 | |
| Join on one customer's orders | 278 | 668 | |
| `l_shipmode LIKE '%ZZ%'` | 56 | 100 | |
| `length(l_shipmode) > 20` | 50 | 100 | |
| `l_shipdate > l_receiptdate + 30` | 71 | 443 | |
| `LIKE` on two columns | 65 | 115 | |

## Requests and ranges

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| R1 | Read through gaps shorter than first-byte time × bandwidth (D 23003, CH 138293) | CH: the least first-byte time, slowly forgotten; 64 KiB floor. D: smoothed by half, 4 KiB to 32 MiB | **Differs on purpose.** While connections are free, a second request waits beside the first and costs no trip, so only gaps up to 64 KiB (CH's floor) are read through. When a unit needs more requests than there are free connections, gaps up to a round trip's bytes are, at most 1 MiB and at most a tenth of what the unit wants, because connections that share a full link pay for a gap as for data (without that limit a join read 56 to 83 MB from run to run, with it always 56, in the same time). Measured on a table with equality deletes: 16 to 25 MB less read for Q1, Q6 and Q12, at 10 to 50 more requests and equal or slightly better times |
| R2 | Register a range only after the pruning that could drop it (CH 126187) | | Built: `want_column` runs on pruned units |
| R3 | Size the footer read by the file (D: size / 1000, 16 to 256 KiB; SR: fixed 48 KB) | | Built: `objstore.first_read`. **Differs:** all files together read up to a quarter of a round trip's worth of bytes more, since a file's page indexes often begin just before D's guess, and missing them costs a whole trip |
| R4 | Read a small file whole (D 26096) | | Built, stricter than D: only when it takes no longer than another trip shared by the files read beside it. D reads whole files that need few columns |
| R5 | When the footer guess is short, read only the rest | | Built, for the footer and for page indexes. The rest comes with up to as much again of what precedes it, at most 256 KiB, as the indexes are there: on a file of 200 columns that saved a trip for 6% more bytes |
| R6 | Keep the bytes that came with the footer (CH 138139) | | Different on purpose: page indexes and Bloom filters are reused, indexes from a second read included, and column data when it covers all the file needs. Otherwise it is read again, at most a thousandth of the file |
| R7 | No HEAD requests (CH 127099) | | Built: 0 in every run |
| R8 | Fetch ahead while decoding, under a memory budget (CH 126368, D 25183) | An eighth of memory; given back when the scan runs dry (D 28687) | Built with a fixed 512 MB. **Missing:** a share of real memory |
| R9 | Fetch later files' footers early, at low priority (CH 129495, SR 74239) | Only with spare slots | Built: up to 64, after units. **Goes further**: a query's first scan also fetches the footers of the other tables' files, for tables left with at most 16 files, so that later scans start with their data (`footers_ahead`). CH and SR look ahead only within a scan. Tables with more files wait, as join keys may rule files out |
| R10 | Concurrency grows with waiting, not CPU count (CH 138259) | | Built: up to 256 connections whatever the workers |
| R11 | Start all payload reads together after the filter (D 27690, CH 134087) | | Built. Reading the filter columns first costs a round trip, so it is weighed (`payload_later`). A filter on names or join keys may leave nothing, so units go that way once others keep a 10 Gbit/s link busy |
| R12 | Split a large file or row group over workers, sharing one footer (CH 131197, CH 141719) | | Built: `split_unit`. A row group without a page index is split too when the file is local: `walk_pages` finds the pages by their headers. **Differs** from D, which gives each row group to one thread. On both sides of a cut the parts read the same dictionaries and one page of most columns, so a remote row group is cut only while that adds at most a twentieth, or a tenth when there are fewer row groups than workers. Without that limit TPC-H Q11 read 64 MB at SF10, and 54 with it, like D |
| R13 | Merge small adjacent row groups into one task, up to 4 MB (SR 85114) | A 64 MB cap was slower: one reader a file | **Missing** |
| R14 | Cancel queued reads once LIMIT is met (CH 127624) | Don't wait for them | Built: a scan ends when its sink is `full`, without waiting for what is in flight |
| R15 | Retries: full jitter, 20 s cap, `Retry-After`, a quota per host (D 26947) | Quota stops retry storms | **Differs:** half to full jitter, 5 s cap, 10 tries (13 for 503 and 429), no quota per host. Pauses grow with each try only while most tries fail. A cut-off read goes on where it stopped, under `If-Match`. A silent read is given up only after four times what everything on its way needs at the rate of late, since on a full link it may just wait its turn |
| R16 | Retry S3's 400 RequestTimeout | Other 400s are final | Built, once |
| R17 | Halve concurrency on a 503 | Once a round trip | Built: once in 200 ms, never under 4. A 503 that stands alone takes an eighth, not half |
| R18 | Refresh DNS (D httpfs 441, 5 s) | | Built, 5 s. **Differs:** each worker looks up for itself, when it opens a connection, and takes all addresses in turn. If the lookup fails, the old addresses stay |
| R19 | Coalesce separately for data already local (CH 133103, 8 KiB) | | Built, more strictly: what is in memory is never read again to save a request, except inside a gap that a request reads through anyway. Where the filters are in memory the other columns are read after them, since that costs no extra round trip |
| R20 | A second request for a read that is far later than usual | | Built, ours: not in the research. At most one in 20 requests, none within a second of a 503, and two answers share a buffer only when their ETags agree. Not before twice the time that everything on its way needs at the rate of late |
| R21 | Memory admission by recent, large reads (SR 81513) | | Not needed: each unit's exact bytes are counted |
| R22 | Manifest work of each query in its own lane, and cached metadata on its own CPU pool, so that a light query doesn't wait for heavy ones (SR 85402, 85611) | | Different by design: on a server each running query has an engine process of its own, with its own workers and connections. Not measured under load |
| R23 | Reuse connections (D httpfs 343) | | Built |
| R24 | Read ahead in one layer only (D httpfs 381), and size guesses apart from large reads (D 30498) | | Built: only the scan reads ahead, and it asks for exact ranges, so there are no blocks to size |

## Pruning by predicates

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| P1 | Functions into ranges: `year`, `to_date`, `date_trunc`, `date_format`, `datediff`, time arithmetic, string prefixes (SR 82048, 82628) | The range must hold every match and the filter still runs on rows; never under NOT; skip IN lists over 128; a value without a safe range drops the whole derived filter; the earlier and later instant around clock changes | Built for `year`, `date_trunc`, casts, date arithmetic and any other arithmetic on one column (`engine/span.blood`). **Differs:** no inverse for each function; the end of the range is found by trying values, which needs only that the function goes one way. A list gives one range from its least to its greatest value, not an OR of ranges. Text has ranges of its own (`engine/text_span.blood`): `LIKE 'ab%'`, `starts_with`, `substring(s, 1, n)`, comparisons, and ORs of them on one column, against file, partition, row group and page bounds. **Missing:** `date_format` (not in our SQL yet). Timestamps with a zone count as UTC, so clock changes don't arise |
| P2 | `year(d) = … AND month(d) = …` as one month (SR) | As P1 | Built the same way: within one year the month only goes up. Also quarter in a year, day in a month and hour in a day |
| P3 | OR across columns (DI 1873, CH), a column fetched only when a branch needs it (SR 74886) | A branch that says nothing about any column lets all rows through; the filter still runs | Built for files, row groups and pages: `split_or`, `Pred.either`, `prune_either`. Up to 128 branches. What an OR above a grouping or a window says of its keys alone goes below it (`weaker`), under D's conditions for whole filters (`PushdownAggregate`: never with grouping sets or without keys). Text in a branch is left to the filter. Ranges of one column become a set of values that the scan drops rows by, on dictionary codes where it can (`keep_ranges`). **Missing:** fetching a column only when a branch needs it |
| P4 | NOT IN and `<>` (DI 1826) | Only files with no NaN (CH 126078) | Built: numbers, dates and times become the gaps between the values (`exclude`, `ScanSpec.either`), and text the ranges around them (`outside`, `Column.within`), checked by partition, file, row group and page. `NOT LIKE 'x%'` and `IS DISTINCT FROM` a text work the same way, the latter keeping what may hold nulls. Doubles are P6. `NOT (a OR b)` is taken apart first. Not done: `IS DISTINCT FROM` a number, and a column that is cast for the comparison |
| P5 | LIKE prefixes and text ranges | Compare bytes; truncated bounds | Built for files, row groups and pages: `Column.within`, `text_span.blood`. Bounds that were cut short still count as bounds |
| P6 | Doubles | NaN is not in Iceberg's bounds (CH 126078) | Built: a comparison, `IN`, `<>` or OR on a double becomes ranges of `iceberg.real_key`, which skip partitions, files, row groups and pages (`real_ranges`, `ScanSpec.either`). The filter itself still runs. Where NaN matches, as in `x > 5`, bounds count only if the file, row group or page says it has no NaN: Iceberg's `nan_value_counts` and `contains_nan`, Parquet's `nan_count`. D checks the bounds and NaN apart in the same way, but takes a Parquet file without a count for one without NaN (`parquet_can_have_nan`), which can lose rows |
| P7 | Skip filters that statistics prove, with their columns (CH 137090) | Nulls | Built: `drop_proven`. See B7 |
| P8 | Bloom filters last, only for equality, in merged reads (D 28199, 28095, 29105, 29135) | 32 MiB a column, an eighth of memory | Built, and only when they should save time. `REQUEST_COST` is a fixed 64 KiB |
| P9 | Bloom filter before dictionary (CH 120907) | | Built. The dictionary decides only after the filter column is read, because page headers alone prove that it holds every value; a footer's word for it gave wrong counts in a test with false footers |
| P10 | Sort and hash an IN set once a query (CH 129502) | | Built: `sort_names`, `iceberg.prepare` |
| P11 | IN sets with far-apart values | | Built: `Members.far`, a sorted list for bounds, partitions and Bloom filters, and a hash table for rows. For join keys up to 65,536 rows |
| P12 | Page index into row intervals (design 4) | Check it starts at row 0 (CH 114530) | Built and checked |
| P13 | Strict bounds stepped before the transform (DI 1861) | | Built: ranges are inclusive |
| P14 | Adaptive filter order (CH 136498, D `AdaptiveFilter`) | Both try swaps and time them; we count what each filter keeps and compare pairs by cost, so nothing is tried or timed. A pair swaps at a tenth cheaper | Built (`scan/order.blood`) |
| P15 | Remember blocks without a match, per file and filter (CH 124154) | Never for a filter that depends on another table (CH 119823) | **Missing** |
| P16 | Bloom filters through casts that keep the value (D 28550) | | Built where a column was widened after files were written: the value is hashed as the file stores it (`bloom_hash_int`). A cast in the query is missing |

## Iceberg planning

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| I1 | Read and decode manifests in parallel (CH 127100, DI 1755, 1304) | Up to 64 at once | Built: every worker, for all tables of a query at once (`scan/listing.blood`) |
| I2 | One pass over manifests for statistics and files (design 3) | | Built: the files read for statistics are handed to the scans, with the bounds of the query's columns only. A manifest that no scan in the query can want isn't read; the list gives its rows. A scan that wants more than was read reads its manifests itself |
| I3 | Prune while decoding, before building entries (CH 139477) | | **Partly:** an entry is built and then dropped; only the filters' bounds are kept |
| I4 | Cache decoded manifests column by column (SR 82139, DI 1741, SR 82294) | About 25 bytes a column and file; 100 columns at most; `first_row_id` in the key (SR 83903) | **Missing:** only their bytes are cached |
| I5 | Typed statistics (CH 138394, 139244) | | **Partly:** bounds stay bytes until compared |
| I6 | Build a pruner once a spec (CH 133243) | | Built: `iceberg.prepare` |
| I7 | Metadata from the REST catalog's answer (CH 139175, 128354) | | Built. Asks for the snapshots that branches and tags name, not the whole history (`snapshots=refs`) |
| I8 | Load a query's tables together (DI 1646) | | Built |
| I9 | Keep metadata apart from credentials (DI 1739) | | Built: credentials live in the pool |
| I10 | Row counts per partition, kept in the background (SR 87640), or per snapshot and filter (CH 144291) | Subtract deletion vectors only | **Missing** |
| I11 | Distinct counts from Puffin statistics (DI 1772) | Only from a matching snapshot; never proof of uniqueness | Built: the `ndv` that a theta sketch's writer leaves in the metadata, for the very snapshot that is read, as D does. The Puffin file isn't opened. Estimates only |
| I12 | Split offsets (CH 141711) | Check against the footer | **Missing** |
| I13 | Column sizes from manifests, to know what a query needs before the footer | A hint only | Built, for files of one row group: the sizes also tell where each column should lie, so a small file's columns are asked for together with its footer (`iceberg.likely_ranges`). At most a round trip's worth of bytes a table: when not all columns fit, filtered ones come first, then numbers, which join keys may filter, then the rest. Never for a scan with a limit or an order. A wrong guess costs bytes only, because the footer decides what is used. No engine we read does this |
| I14 | The catalog plans the scan (DI 1204, 1375) | Must carry IN lists | **Missing** |
| I15 | Changes between two snapshots (DI 1372) | | **Missing** |
| I16 | V4 tables (DI 1862, 1866, 1886, 1889) | File list apart from Avro, typed bounds, a vector within its entry | **Missing**, on purpose until the format settles |
| I17 | Start scans while manifests are still being read (SR 73851) | | **Missing:** a query's manifests are all read before its first scan starts |
| I18 | Never poll for planning's results (SR 81855) | | Built: planning waits for its reads. The scan's own scheduler sleeps 50 µs at one place when it has nothing to do |
| I19 | Estimate a scan by the rows left after pruning (D 28793) | | Built: from the files that the filter leaves (`stats.blood`) |
| I20 | Key ranges, not only distinct counts, once an earlier join has cut a dimension down (CH 137422) | | Different by design: such a join has run by then and its real size counts (J12). Inputs still to come are estimated by bounds and distinct counts |
| I21 | Histograms for skewed columns (SR 87301) | Rows divided by distinct values was up to 1,000 times too low | **Missing** |
| I22 | A table's own distinct counts only when newer than the engine's (SR 87248) | | Not needed: we keep none of our own |
| I23 | Skip manifests without live files (DI 1769) | | Built |

## Deletes

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| D1 | Rule out equality deletes by key bounds before reading them (DI 1269) | Nulls equal nulls and are not in bounds | Built: `bounds_overlap` |
| D2 | The query's own filter on delete files (SR 81437) | Same partition, no limit in between | Built: `bounds_match`, join keys included |
| D3 | Hash sets for equality deletes (DI 1324) | | Built, one set for files with the same columns. Asked after the filters where there are any (`Unit.keys_last`), so that the key columns are read for survivors alone. A numeric key that the query reads anyway, and doesn't filter, is read once for both (`delivered`). A decimal over 18 digits takes two words of the key; floats and doubles as keys are refused, as the spec forbids them |
| D4 | Position deletes by `file_path` bounds (DI 1752, 1754, CH 142899) | Ignore inverted bounds (CH 118181) | Built, guarded |
| D5 | Read delete files beside data footers (design 3) | | Built: `lend_footers` |
| D6 | Puffin reads side by side (DI 1766) | | Built, over one worker's connections |
| D7 | Walk deleted positions, not rows (CH 113437, DI 1840) | | Built: cleared once a row group |
| D8 | Cache the delete index and vectors (SR 81796, CH 122899, DI 1737, 1738) | Only position deletes and vectors can be shared; key by object, offset and size | **Missing** |
| D9 | Force file order only where position deletes need it (CH 131203) | | Built: rows carry their position in the file, so nothing needs an order |
| D10 | A deletion vector by the manifest's offset, without its Puffin footer (DI 1787) | | Built |
| D11 | Of a shared position-delete file, only the rows for this scan's files (DI 1869) | | Built |

## Joins and runtime filters

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| J1 | Prune by the exact key set: manifests, partitions, files, groups, pages (DI 1600, CH 128145, 129717, 130906, SR 82491, 85145, 77467, DI 1804) | The set must be complete; count distinct values, not rows (D 28106) | Built: `Members` |
| J2 | Wait for a tiny build side (D 28768) | | Built, always: small inputs finish first |
| J3 | Choose the filter after the build: none, exact set, bitmap, Bloom (CH 131934), with one hash and one 32-byte block a row (CH 136580) | Size a Bloom filter by the finished build side; one of fixed size fills up just when it matters (CH 138719) | **Partly:** a bitmap for close keys, and a list for scattered ones of up to 65,536 rows. Past that the range alone, with no Bloom filter |
| J4 | Sparse bitmap for clustered keys (CH 143320) | | **Missing** |
| J5 | One filter a key column (D 28726, 28789) and one on the whole tuple (CH 140301, D 30206) | | A filter a column is built. The tuple is **missing** |
| J6 | Join filters through casts that keep the value (D 28689, 28717, 29938) | Never a narrowing cast (CH 128128) | Built as ranges (`span_across` in `engine/span.blood`): through casts, `year`, arithmetic and any other computation that goes one way, and for `<` and `<=` too. A cast to a DECIMAL with fewer whole digits is left alone, so that a value that doesn't fit is still read and fails the query (D keeps such rows as well). **Differs:** exact key sets don't pass through a computed key, only its ends. Our whole numbers are all 64-bit, so the narrowing and widening casts DuckDB meets don't occur |
| J7 | Text join keys tested on the dictionary once (SR's limit) | | **Missing** for join keys, built for constants |
| J8 | Filters for anti and right joins (D 28791, 30402, 29591) | An anti join needs exact evidence | Built where the kept side is the smaller one: `hang` runs it first, and its keys filter the other side's scan, for left, right, anti and mark joins (D 28791). Not for NOT IN, where a null on the other side counts. **Missing:** dropping rows of the kept side that surely have a match (D 30402), which pays when most do and the scan reads further columns |
| J9 | Turn off a filter that removes nothing (D 29476, 28515) | Count rows, not dictionary entries | **Missing** |
| J10 | Prefetching probes past L2 (CH 135959) | | **Partly:** the first slot of every row in a batch is read before any key is compared, so that cache misses overlap (`first_guess`). No prefetch instructions, and later slots wait one by one |
| J11 | Payload carried as row addresses past joins and top-N (SR 70412, 67030) | File and position; a pinned snapshot | **Missing** past joins; see L4 for top-N |
| J12 | Join order from real sizes (design 5) | Greedy past a budget | Built. Costs count what must be read as well: a table whose scan waits for all build sides reads its filter columns whole and the others only by the page (`read_cost`). DuckDB counts rows only (`CostModel::ComputeCost`). Different: a join on several columns is taken to have at most as many keys as rows; DuckDB does so only up to 8 rows a value of one column (`CompositeJoinPairStats`), else it multiplies the columns, which TPC-DS Q17 would need. The rest is weighed again after each build side, as one input of known size (`settle_order`), after [Kabra and DeWitt](https://www.engineering.upenn.edu/~zives/03s/cis650/P106.PDF). They look again only if times were off by 20%, since their optimizer is slow and they write what was made to disk. We always look, and what was made stays in memory. They take any cheaper plan. A new order here has to cost less than 0.7 of the old one, because the sizes further on are still guesses: TPC-DS Q25 lost 80% to an order that seemed 20% cheaper. DuckDB doesn't reorder once it runs |
| J13 | Filters between joins don't hide a subtree (CH 135820) | | Not checked |
| J15 | Filters pushed into a shared query when every reader has one (D CTEFilterPusher, CTEJoinFilterPusher) | | Built in PR 13, which lists the differences |
| J16 | A join that only tests for a match becomes a semi join (D 28880) | | Built in PR 13 |
| J17 | Parts of a plan that are the same run once (D `CommonSubplanOptimizer`, 2.0) | D only does it where it judges that keeping the rows pays | **Partly:** scans with filters alone that are kept as a table anyway, so that sharing one costs nothing. Scans narrowed by join keys are shared between a grouping and the rows compared with it, when the keys leave at most a tenth of the table (`twins.blood`). **Goes further** than D there: the columns may differ, and keys that only one has are applied to the kept rows. Totals over the same joins that differ in their filters are read once (`fuse.blood`), after Bruno et al. (PVLDB 20). **Differs** from them: totals without groups only, and only where the filters are on the same columns, instead of a cost estimate, as others got up to 3 times slower. Joins and groupings aren't shared |
| J18 | Build a join's hash table on every core (D `JoinHashTable::InsertHashes`) | D inserts with compare-and-swap, so equal keys need care | Built: `build.blood`. **Differs:** each worker owns a range of places, so nothing is shared. The rows of keys that repeat are listed by ranges of keys, each by one worker (`Index.list_wide`) |
| J19 | Correlated subqueries as joins on the distinct outer values (D `FlattenDependentJoin`, after Neumann and Kemper) | An aggregate without keys gives a row, so a count of 0, where nothing matches; nulls among the values match nulls | Built: `depend.blood`. **Differs:** a condition that can simply be pulled out of the subquery is, without a join on the values, which keeps the TPC plans as they were |
| J14 | Aggregate below joins (D `PartialAggregatePushdown`, 28790; also StarRocks, Snowflake) | D: no DISTINCT, FILTER or ORDER BY; arguments from one side only; nothing that can throw below a join that drops rows (28573), sums of 38 digits included; at least 4 rows a key. Snowflake turns it off while running when it doesn't pay | Built for one shape, `grouped_early`: count, sum, min and max over the right side of a left join (Q13), which D leaves out. A row without a match reads nulls, so arguments must be null when their columns are, and counts become `coalesce(n, 0)`, or 1 for `count(*)`. **Differs:** from 2 rows a key, since that side would otherwise be a hash table of all its rows. **Missing:** avg, rollups, turning it off while running. **Tried:** inner joins, with D's limits (4 rows a key, 0.7 of the rows kept, one extra key). At SF1 it gained 14% on a sum by item and nothing on three other queries, and made TPC-DS Q11, Q23 and Q74 slower: joining is cheap here with texts as numbers, and the scan of the customers could no longer be shared between the branches. By hand at SF10 it makes Q22 2.4 times faster and Q04, Q11 and Q74 slower ([write-up](research/academic.md#totals-before-the-join)) |
| J20 | Test a small filter before hashing and before touching buckets (D 29738, 29768) | | **Differs:** the exact key set filters in the scan (J1), so few misses reach the join. Nothing is tested again inside it, which matters only above 65,536 scattered keys (J3) |
| J21 | Pass filters over several joins, forward and back (RPT+, [paper](https://yimingqiao.github.io/files/rpt_plus.pdf)) | Drop those that don't pay | **Partly:** the keys of each finished input, and of each finished join, go to every later input with an equal column. No pass back to what has been read, and none is dropped (J9) |
| J22 | Join order beside outer, semi and anti joins (CH 120110) | | Not compared with the source |
| J23 | Split the work of keys that have most of a table (design 5; Spark splits skewed partitions, `OptimizeSkewedJoin`) | A row that counts once must not count once a share | Built where the probe side is a table: a batch with over a million pairs waits until all others are done, then workers take 262,144 pairs of it at a time (`run_heavy`). **Differs:** pairs are split, not partitions, since the build side is shared. D doesn't split a batch's matches. **Missing:** batches straight from a scan, where row groups spread common keys over the workers anyway; tables on disk |
| J24 | Grouping keys computed from one small table of a join (ours) | Only for expressions that can't fail, where that table has at most half the rows of the biggest | Built: `keys_below`. One row number then stands for all of that table's keys. Not compared with a source |
| J25 | `HAVING` on whole numbers applied before groups become rows (ours) | The filter still runs. Not with grouping sets or distinct values | Built: `Agg.keep`. DuckDB filters the finished groups |
| J26 | Show what the planner expected beside what happened (design 5 and 7) | A decision log for filters and late columns: what each saved, and estimated against real page coverage | **Partly:** `EXPLAIN ANALYZE` gives expected and real rows, time and bytes for each step, and what each scan skipped (`engine/profile.blood`). It doesn't say which filter saved what, nor compare page coverage |

## Limits, order and aggregation

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| L1 | A plain LIMIT stops the scan (D 30615, CH 127624) | Not above UNNEST or a computed OFFSET (D 29015) | Built: `ScanSpec.brief`. The first pieces are small and grow with what is done, so little is read ahead of the limit. Only a LIMIT straight over a scan and its joins; not one above a sort, a grouping or a union |
| L2 | One top-N bar for all workers, checked by file, group, page and row (CH 124829, 139969, 131143, DataFusion 22450) | Ties: only strictly worse is skipped (DI 1774); nulls; NaN | Built for numbers, dates and times: `ScanSpec.order`, `Sink.bar`, `within_bar`, `keep_places`. Unlike the sources, the scan also finds a bar itself from the ordering column alone, before other columns are read. Within a file the most promising pages are read first, a few at a time until there is a bar (`split_best`, `first_piece`), and workers pool what they found to agree on it (`share_bar`). Where every page ties on its best value, as with `l_quantity`, that order can't help. Ties pass while there are further keys, nulls follow NULLS FIRST or LAST, unknown and inverted bounds leave a file in. For text the first eight bytes serve as the number (`iceberg.text_key`) and whole strings are compared where those tie (`ScanOrder.past`), but only while the sink keeps every row it is given; rows past a text bar are turned away before they are stored (`pass_text_bar`), with the first key only and a bar for each worker, where DuckDB compares every key with one bar for all (`TopNBoundaryValue`); the scan is not told of it. None for doubles, whose bounds may leave out NaN |
| L3 | Take files in the order of their bounds (CH 139722, DI 1089, 1779, SR 74911) | As L2; files without bounds are read | Built: `entry_places`. Files without bounds come first and are always read |
| L4 | Fetch other columns only for the winners (SR 70412, D `LateMaterialization`) | D: up to 50 rows, only over filters and projections, never with a volatile expression; sorts again at the end | Built: `winners`, which finds the rows from the columns that order and filter them, then reads the others for those rows alone, by file and row number (`ScanSpec.place`, `ScanSpec.only`). **Differs:** up to 1,024 rows; the second scan doesn't read the first one's columns again, nor any deletes; not when the filters leave under 100,000 rows. Above joins and one aggregate, only for texts (`joined_winners`): groups go by the key alone, and since Iceberg promises no unique keys, the first and last place in each group show whether that was right. If it wasn't, the query runs again as written |
| L5 | Drop the sort when files are sorted and don't overlap (DataFusion) | Check bounds, not only the declared order | **Missing** |
| L6 | Freeze small hash tables, partition the misses (CH 123531) | Back to normal when misses repeat | **Missing** |
| L7 | ROLLUP levels merged in parallel (CH 132919 by key hash; `RollupTransform` makes each level from the one before) | D groups the rows for every set on its own | Built: `merge_sets`, for any grouping sets. The groups are split by the fewest keys that still spread them evenly (a sample decides), so each piece makes every set with those keys by itself, always from the smallest set at hand that has all its keys. The other sets are merged once more. Below 32,768 groups, and with DISTINCT, each set is still merged whole on one core. While spilling each set goes on its own (S3) |
| L8 | INTERSECT and EXCEPT by hash (CH 129089; D `PlanSetOperation` makes them semi and anti joins where nulls are equal) | D numbers the copies of a row for the ALL forms | Built as D has it: `set_join`, a semi or anti join with `same_nulls`, on every core and without a table between chained ones. **Differs:** D joins and then groups; here each side drops its duplicates first, so a row is looked up once however often it is there. The ALL forms, and sides whose types differ, still meet on one core |
| L9 | Skip merging clustered groups (design 5) | Reconcile boundary groups | Built: `Zones` |
| L10 | Fill hash tables denser before spilling (CH 134419, DuckDB 2.0.1 `EXTERNAL_LOAD_FACTOR`) | CH fills to 90% only with Robin Hood hashing, and only when a limit is near; D fills to two thirds with linear probing | Built for joins as D does it, since we probe linearly. **Differs:** decided before the table is built, from its row count |
| L11 | Windows on every core (D `PhysicalWindow`: rows are hashed into partitions, and threads take blocks of them) | | Built for tables with a `PARTITION BY`. **Differs:** all rows are sorted once, by every core, and cut only between partitions, so a single large partition is still one worker's. Where a row's whole key fits a word beside its number, the sorted words also tell where partitions and peers end (`sort_marks`). The sort splits rows by a sample of 8,192 keys into four ranges a worker, as sample sorts do; D sorts runs and merges them. When all calls sort alike, a large table with few columns is copied into that order first (`window_any`), so the calls read and write from front to back, as D's do within a hash group |
| L12 | UNION ALL runs each branch into the same end, not into a table first (D `PhysicalUnion::BuildPipelines`) | Branches run one after the other when one can keep all threads busy | Built: `run_branches`. A worker goes on to the next branch once others have all that is left of one (`run_plans`). **Differs:** its requests start only then, so branches don't share one wait for the network, and branches over stored tables follow the scans. Under a memory limit the branches share the room for what workers gather. Where a join ends in its build side's rows, or a build side is on disk, the union is stored first |
| L13 | A window of which only the first N rows per partition are kept doesn't sort the rest (D `TopNWindowElimination`: `arg_min(.., n)`) | Ties of `rank`; other calls that look ahead or in another order | Built for tables in memory: `leading_rows` finds each partition's Nth place by the first sort key and drops the rows past it, when at most 16 bits number the partitions and at least three quarters can go. **Differs:** D takes a lone `row_number` only; here `rank` too, since level rows stay, and calls beside it that look back in the same order |
| L14 | Workers stop looking group keys up where few repeat, and leave it to the merge (D `RadixHTAdaptivity`, 2.0) | Never when spilling; tried again after a million rows | Built: `Worker.set_aside`, with D's 5% and its million rows. Not beside DISTINCT aggregates. While spilling it stays on, since what is written out is merged in any case. Where keys come back once their table is gone, the next one gets room for 1.25 times all keys (`Worker.better_limit`, D's `TryGrow` with its safeguards: the groups spared must outweigh the new table, memory allows, never when spilling). **Differs:** eight times the table's size, not four, since a table made just before the rows end gains nothing; the HyperLogLog sees every fourth key, which costs 0.3% of CPU instead of 4%, and tables stop at 4 million groups ([write-up](research/academic.md#grouping-tables-that-grow)) |
| L15 | Merge groups in pieces whose hash table fits the cache (D's radix partitions) | | Built: about 32,768 groups a piece, up to 128 pieces, and each worker's groups are laid out piece by piece first (`split_part`). With DISTINCT, four pieces a worker |
| L16 | Sums skip the rows without a value, a word of them at a time (D `AggregateExecutor::UnaryFlatLoop`) | We add them as zeros when over a third of the rows have a value, since that runs without branches | Built, for whole numbers and decimals (`State.add_few`) |
| L17 | Group and join by keys packed into fewer bytes (CH `keys128`, `packFixed`; D `CompressedMaterialization`, which stores a number less its smallest value) | CH packs by the types' sizes, up to 256 bits, with bits for nulls; D goes by statistics and leaves alone what has none | Built for large joins (`Groups.expect`) and for merging groups in pieces (`Packing`): each key less its smallest value, one after the other in one word. **Differs:** the ranges are measured from the rows in hand, not taken from statistics, so they can't be wrong; 0 stands for null; keys that need 64 bits or more together stay in their columns. **Missing:** the workers' own tables |
| L18 | Aggregate only the keys that are needed (D 28579) | | **Partly:** what a filter says of the keys goes below a grouping. Whether join keys do in every shape isn't checked |
| L19 | Turn a dictionary code straight into a group's number (design 1, [Oracle's key vectors](https://docs.oracle.com/en/database/oracle/oracle-database/26/inmem/optimizing-in-memory-aggregation.html)) | Codes never compare across chunks; build keys must be unique | **Missing:** codes are filtered (C6), then values are looked up row by row |
| L20 | Reuse the plan of repeated point lookups (DataFusion) | | **Missing** |
| L21 | Texts kept as they are, equal ones too (D `StringHeap`, `string_t`) | Ours are numbers in a dictionary, so whatever goes by the number needs equal texts to have one | Built (`exec/texts.blood`): looked up only for keys and comparisons. What is only read, or put together later, is stored without a look. Workers' dictionaries become one on every core, by shares of the hash (`StrTable.unite`), as groups do |
| L22 | Year, month and day without division (Neri and Schneider; [JIT assessment](research/jit.md)) | Right only from March of year 0 to the end of 9999: a batch with any other day goes the old way | Built (`exec/dates.blood`), checked for every one of those days |

## Expressions and functions

From the [JIT assessment](research/jit.md), which also lists the functions we lack, most used first.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| X1 | Compile hot expressions, sums and sort keys to machine code (CH `compile_expressions`, Umbra, LingoDB) | CH only after 3 uses; a normal version of every function stays | **Missing, on purpose:** number and date expressions take 0.6% of CPU on TPC-H and 1.9% on TPC-DS. Look again when they take 20% to 30% in real queries |
| X2 | Loops compiled ahead for common chains of steps (Redshift FastCompose) | Falls back to one loop per step | **Missing.** One tried by hand was as fast as generated AVX2 code |
| X3 | Year and month from a date without divisions (Neri and Schneider) | Valid only in a range of days | **Missing.** Tried: 5 times faster on `sum(year * month)`, right for years 0 to 9999 |
| X4 | Compile regular expressions (CH, since 26.7) | | **Missing:** we have no regular expressions yet |
| X5 | Edit distance with a word of bits per character of the shorter text ([Myers](https://doi.org/10.1145/316542.316550), Hyyrö) | Patterns up to a word long, else the plain table | Built for ASCII up to 64 characters (`levenshtein`), else the plain table, which is what DuckDB always does. 20 times faster than DuckDB over 3 million texts |
| X6 | One table with each function's types, null handling and whether it can fail (DuckDB's `FunctionNullHandling` and `SetFallible`) | A function that may fail isn't run on rows the query would drop | Built: `pkg/engine/functions.blood` and `Func.traits`. [What is built and missing](functions.md) |
| X7 | Variances, covariances and correlations as running means that merge, and sums with the error carried along (DuckDB, after [Welford](https://doi.org/10.1080/00401706.1962.10490022), Chan and Kahan) | Shares of several workers give what one pass gives | Built: `pkg/exec/spread.blood`. `fsum` and `favg` carry the error in Neumaier's form, which also holds when a term is larger than the sum |

## Spilling to disk

The source is DuckDB 2.0.1 (`physical_hash_join.cpp`, `join_hashtable.cpp`, `radix_partitioned_hashtable.cpp`) and the paper behind it, [Saving Private Hash Join](https://www.vldb.org/pvldb/vol18/p2748-kuiper.pdf).

| # | Technique | Safeguards in the source | Status |
|---|---|---|---|
| S1 | Split both sides of a join by key and join piece by piece | Sizes are measured, not estimated; a piece that is still too large is split again, unless it has 80% of the rows, where splitting gains nothing | Built, with both. A piece of mostly one key is joined whole, as in D |
| S2 | Join the pieces that fit while the other side is still being read | | **Differs:** the whole probe side is written first. Costs writes when a join is only just too large |
| S3 | Merge groups piece by piece | Only as many pieces at once as fit; more pieces when memory is short | Built with the first. **Differs:** always 64 pieces, so groups past about 16 times the limit go over it. A rollup's sets are merged from the finest groups, and are split and spilled each on their own, as D's are; D also gathers each on its own, from every row |
| S4 | Keep join filters when the build side spills | Built from every build row, not only from the pieces in memory | Built: bounds are kept with the files, and the exact key set is read back from the key column alone |
| S5 | Sort larger than memory | D merges sorted runs, so equal keys don't matter | **Differs:** rows are split into ranges by the first key, and each is sorted alone. A range of one value is split by the next key |
| S6 | Windows and set operations in pieces | As S1 | Built. Without `PARTITION BY`, a window's input is loaded whole |
| S7 | One memory budget for the query | D shares it among operators and with its cache of pages; at most 90% of the free disk is used | **Partly:** by default 80% of the machine or container less the cache, as in D (`GetDefaultMaxMemory`). It covers tables, strings and hash tables, not the scan's buffers (R8), the answer or what the allocator keeps of freed memory, about a quarter more. Workers count the room their tables have to grow. No cap on disk use |
| S8 | Keep only the strings that top rows and least or greatest values refer to | D rebuilds a top-N's strings once it holds enough rows too many (`TopNHeap::Reduce`), and copies a string only when it wins (`BaseMinMaxStringState`) | Built: `drop_strings`, also without a limit. **Differs:** a string is copied before it is compared, and losers are dropped once a worker holds 1 MB of them |
| S9 | Count distinct values larger than memory (D gives each distinct aggregate a hash table by group and value, which splits and spills by both) | | Built. **Differs:** a group's values stay with its group, and where few groups have many values, each pass over them takes a share by value, in memory as well as on disk. A pass may read three times what it needs when small files leave too few classes, so memory gives way there |

## Answers from metadata

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| M1 | `COUNT(*)` (CH 124583, DI 1852) | Exact only without position or equality deletes; vectors subtract exactly; no filter over two partition columns (SR 86816) | Built. **Differs:** position deletes are read and subtracted, which is exact too. A filter counts as passed by all rows only when identity partition values or column bounds without nulls prove it, each filter on its own, so SR's case doesn't arise. A file that an equality delete can reach is read |
| M2 | `COUNT(col)` from null counts, file by file (SR 79690) | Old writers undercount nulls | Built, for files that no delete can reach. **Differs:** manifests don't name the writer, so a count is trusted when it covers every row, and one of zero only beside bounds |
| M3 | MIN and MAX (CH 124583) | Bounds may be loose or cut short: trust exact ones only | **Missing**. On purpose for Iceberg's bounds, until a file's own statistics say they are exact |
| M4 | Partition-only queries and grouping (CH 141914) | Identity in every spec, not only today's (SR 86339); not with `bucket(k)` under a filter on `k` (SR 84993) | Built, file by file, so each file goes by its own spec and only identity counts. A partition's value always comes from the manifest, as in Iceberg Java (`PartitionUtil.constantsMap`). **Differs:** a column whose bounds are equal and that has no nulls, or has nothing else, counts as one value too, except for doubles and for text of 16 bytes or more. StarRocks does that only for files it doesn't read at all. A file is opened if a filter isn't proven for all its rows |
| M5 | DISTINCT from dictionaries (SR 73745) | Only writers that leave no unused entries | **Missing** |

## Caches and decoding

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| C1 | Footer with page indexes (CH 129430, 133099) | Immutable files only | Built. A full cache drops what was used longest ago, and what was read once before what was read again |
| C2 | Data by exact ranges (D 26096) | Whole chunks once four pieces are cached (D 27772); no request for a cached file (D 30455) | Built, a quarter of memory by default (`--cache-memory`). On purpose: no check of ETag or age, since only files that an Iceberg table names are kept and those never change; pieces count only with gaps between them, and only for row groups that aren't split, because our parts of one would each read the chunk; dropping follows ClickHouse's SLRU, so one large scan can't empty it. On disk and shared between processes there (D 24062, D 30464) with `--disk-cache` (`pkg/objstore/disk.blood`), after ClickHouse's `FileCache` and StarRocks' `starcache`: what was read again is safe up to three fifths of the size (CH `slru_size_ratio`), checksums, a full or broken disk is left alone (CH `skip_cache_on_disk_failure`), and writing stops for a while below 100 MB/s. On purpose: ranges as they were read instead of blocks of one size, and file names that say all, so there is no index to load or share (CH loads its at the start); writing happens on the thread that read, not in the background (4% on TPC-H SF10 while it fills); memory is written through, not spilled. It is left alone while it reads slower than three quarters of what the store sends (SR `skip_read_factor`). Not done: keeping some of the disk free, waiting for a range that another query is fetching, one cache for all of a server's engines |
| C3 | Decoded columns (CH 124531, 133600) | File version and type in the key | Built for decompressed pages (`pkg/pages`), Zstandard and gzip. On purpose: pages instead of whole decoded columns, so parts of a row group and any use of a column share them; a page is kept when it is decompressed for the second time, where ClickHouse fills on the first read (24% slower there); it comes in only over pages asked for less often (TinyLFU) instead of a write budget for each query; the key is the file's path and the place in it, since a file that an Iceberg table names never changes. It uses what the cache of ranges (C2) leaves of `--cache-memory`. Not done: columns that are ready to run on |
| C4 | Decode short gaps and drop them (CH 131935, 128139) | 128 bytes of failing values at most, for values up to 8 bytes; never a page without survivors | **Missing** |
| C5 | Nullable values decoded densely, then spread (SR 81535) | | Built |
| C6 | Dictionary filters by code (design 1, CH, D `DictionaryDecoder::Filter`) | Codes never compare across chunks | Built, for ranges and join keys, when the dictionary is at most a quarter of the unit's rows and at most half of it passes |
| C7 | Dictionary text kept through joins (D 23360, 23447) | | Built: text is ids until output |
| C8 | Skip nested fields nobody asked for (DataFusion 24090) | | Built: a struct's fields are columns of their own, and only those a query names are read. **Differs:** a list or a map is read with all that it holds, so `l[1].a` also reads the other fields of the list's structs |
| C8b | Shredded variants (Parquet's VariantShredding.md, which D `VariantColumnReader` and Iceberg Java follow) | A value beside a typed one, an object that isn't one, and types that no variant has are errors; what is missing where a value must be reads as null | Built: `scan/variant.blood`, checked with the files of apache/parquet-testing. The bytes of every value are checked before use. In a file that has a field both in its column and in the rest, or in the rest only, the column counts, as Parquet leaves open. Only the columns of the fields that a query takes are read (`engine/paths.blood`), the leftover `value` of an object only when one of them isn't shredded. Row groups and pages are skipped by a field's bounds where the `value` beside it is all null, for a cast to the type the column holds or a comparison of the same kind (`scan/fields.blood`, after "Data Skipping" there). D reads all of the variant unless one field is wanted and fully shredded all through the file. `tests/variant/bytes.py` compares the bytes. Files are skipped by the same bounds in Iceberg's manifests (`iceberg/inside.blood`), and files and row groups by the box around their geometries for `&&` with a constant. **Missing:** leaving out the metadata when no `value` is read |
| C8c | Choose the columns of a shredded variant from the rows (Iceberg `VariantShreddingAnalyzer`, Spark `InferVariantShreddingSchema`), and bounds for them in manifests (Iceberg's "Bounds for Variant") | A field needs a tenth of the rows, 300 columns and a depth of 50 at most, and 1000 names are counted in an object; bounds only for values that are all of one type | Built: `pqwrite/shape.blood` with the same limits, `pqwrite/variant.blood`, `pqwrite/area.blood` for the boxes of geometries. **Differs:** 4096 rows spread over the whole insert are looked at, not the first ones; the tenth is of the objects that could have the field, so that fields in arrays and in rare objects count alike; mixed types take the commonest, as in Iceberg, where Spark gives up on the column; decimals of several scales aren't brought to one, because the digits would change; a geography has a box only when all are points, since edges on a globe leave the box around their ends. **Missing:** shredding of variants inside lists and structs |
| C9 | LIKE searches a whole column's bytes for text that a match must have, then looks only at the strings that have it (CH `MatchImpl`, `OptimizedRegularExpression`) | A hit that runs over the end of a string doesn't count; short needles are left to the plain way | Built for text without a dictionary: `like_all`. **Differs:** CH finds the text with Volnitsky's hash of byte pairs; ours compares the two rarest bytes of the text, 32 places at a time, and confirms hits with the whole pattern. ILIKE and patterns without two literal characters in a row go string by string |
| C10 | Later columns decode only the rows that filters left (D `ColumnReader::Select`, `PlainSelect`) | DuckDB picks among plain values and unpacks dictionary codes whole; we pick among the codes (`parquet/pick.blood`) when under a sixth of a batch is left | Built |
| C11 | Null levels and dictionary codes in short runs (D `RleBpDecoder::GetBatch` takes them run by run) | Ours: a null here and there makes runs of about 8, so runs with one-byte headers are decoded in one loop, null levels without branches; nulls are spread by copying what is between them | Built |
| C12 | Check a dictionary's text once (D 30112) | | **Differs:** text isn't checked at all. A file with text that isn't UTF-8 passes it on as it is |
| C13 | Decode delta-packed values around skipped rows (D 30072) | | **Missing:** the whole page is decoded first |
| C14 | Pass runs on as dictionary vectors (D 29075) | D did it for its own format | **Missing** |
| C15 | Unpack bits with shuffles (D 29515) | | Built, since Blood has no 64-bit integer lanes or gathers: `kernels.blood` |
| C16 | Any filter runs before the other columns are read, not only ranges (CH `PREWHERE`; D pushes expressions into the scan as `ExpressionFilter`) | CH moves a condition only if its columns are small beside the rest, and weighs it by selectivity. A filter that can fail must not meet rows that earlier filters or deletes took away | Built: `Sink.screen`. Ranges, sets, order and deletes come first; the wait for a round trip has to pay by what earlier row groups saved, else all is fetched at once. Not for fields of structs, nor before equality deletes that are read last |

## Data and delete files in Avro

None of the write-ups covers these. The source is Iceberg Java 1.10 with Avro 1.12.

| Technique | Source | Here |
|---|---|---|
| Splitting | `AvroIterable` seeks to a sync marker (`DataFileReader.sync`) and stops at the first block past the split's end | Same: a block belongs to the part its marker starts in. A part reads 1 MB past its end for its last block, and more if that isn't enough |
| Row positions | `AvroIO.findStartingRowPos` walks the block heads from the start of the file | Same in local files. A remote file whose row positions matter is read whole, as one part |
| Columns | Each row is decoded into an object, unread fields are skipped | Rows are taken apart into a page of Parquet per wanted column, 65,536 rows at a time, and then go the same way as Parquet: filters, deletes, orders |
| Skipping | None within a file | Same. Whole files are still skipped by the bounds in manifests |
| Deletes | `file_path` and `pos`, or equality keys, by field id | Same code as for Parquet |
| Unions of several types | Refused, except with null | Same, but only where the column is read |

## Data and delete files in ORC

None of the write-ups covers these either. The sources are ORC's specification, its Java library (1.9.7, which Iceberg Java 1.10 reads with) and its C++ library, which Arrow uses.

| Technique | Source | Here |
|---|---|---|
| Skipping stripes | `RecordReaderImpl.SargApplier` checks a filter against each stripe's statistics | Built: a stripe is a row group to the scan, so filters, equality keys, join keys and top-N bars all skip stripes |
| Skipping strides of rows | The row index has the statistics and positions of every 10,000 rows, and `RecordReaderUtils.planReadPartialDataStreams` reads only the chunks around the rows it wants | Built: a stride is a page to the scan. The stride's end is estimated as in `estimateRgEndOffset`, but never further than the second chunk known to start after it |
| Which row indexes to read | Those of the columns read or filtered | **Differs:** the stripe's whole index section, in one request with its footer |
| Bloom filters | Checked for `=` and `IN` | **Missing**: ORC's writer makes them only when asked, by column |
| Statistics that can't be trusted | `OrcFile.WriterVersion`: text before HIVE_8732, times before ORC_135. Sums that are NaN | Same. Also short decimals from ORC_135 itself, whose bounds are wrong |
| Files without row indexes | Java's writer then counts no values and no nulls, in the stripe's statistics and so in Iceberg's manifest too. Iceberg Java takes such a column to be all null | **Differs:** a count of no values without nulls says nothing, so no rows are lost |
| Positions in runs | `RunLengthIntegerReaderV2.seek` goes on into the next run | Same, for integers and bytes |
| Times | Written by the writer's clock. Java adds a second back below 1970, which can't be right for the last second before it | Same as Java, that second included. Zone rules are the system's (`/usr/share/zoneinfo`), and a dozen old names are known |
| Decimals of Hive 0.11 | Java rounds them to the type's digits. Arrow reads them with the wrong number of digits | As Java |
| Deletes, columns by field id | `iceberg.id` on each type, or the name mapping | Same code as for Parquet |
| Decoding | Into column vectors | Into pages of Parquet, only for strides with a live row, and then the same way as Parquet |

## Plain Parquet files

Compared with DuckDB 2.0.1 and its httpfs extension by [tests/plain-parquet](../tests/plain-parquet), whose queries give the same answers, and whose files DuckDB and pyarrow read back.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| F1 | Patterns, `read_parquet` and its options (D `multi_file_reader.cpp`, `glob`) | One `**`; links to directories aren't followed below it | Built: `objstore/glob.blood`, `engine/files.blood`. **Differs:** `?` works in a store too, where httpfs takes it for the start of settings; a directory works there as it does on disk; a name with `%` in it is found, whose files httpfs leaves out; a later file with another type for a column is an error that names `union_by_name`, where D casts it. **More** than D: a list of files, and options in parentheses, right after `FROM` |
| F2 | A flat listing first, then directory by directory where most names can't match (httpfs `S3FileSystem::Glob`) | Only when the first page is full | Built: `spreads` in `objstore/glob.blood` decides, 64 listings at a time |
| F3 | Files left out by partition directories before they are opened (D `hive_partitioning.cpp`) | A directory's value is of a type only if all are; `01` stays text | Built: directories are identity partitions of a table made up for the files (`scan/plain.blood`), so everything that prunes an Iceberg table's files works on them |
| F4 | Footers first, on every worker, for row counts, nulls and bounds (D reads the first footer, and all of them for `union_by_name`) | | Built, and more than D: up to 64 files that pass the filters have their footers read before the query is planned (`file_stats`), which gives joins real sizes and leaves files out. With more, each is opened as the scan gets to it |
| F5 | One version of a file throughout (httpfs checks the ETag at each open) | A weak ETag proves nothing | Built: requests carry `If-Match`, and what is kept in memory is kept under the name and the ETag together (`objstore.pinned`). Without an ETag nothing is kept from one query to the next |
| F6 | Size and footer in one request, by asking for the end of a file (Arrow, Polars) | Azure doesn't answer such requests | Built: `Pool.ends`; Azure is asked for the size first |
| F7 | `COPY .. TO` and its options (D `bind_copy.cpp`, `physical_copy_to_file.cpp`, `filename_pattern.cpp`) | A directory with files in it is refused; what a failed statement created is removed; a value that is the name for nulls is escaped | Built: `engine/copy.blood`; the names of directories and files are D's. **Differs:** `OVERWRITE` works in stores too, removes the old files after the new ones are there and not before, and refuses a directory with an Iceberg table; missing directories are made; rows are in no order without `ORDER BY`; sums past 64 bits stay exact as `DECIMAL(38, 0)`, where D writes doubles. **Missing:** `RETURN_STATS`, `ROW_GROUP_SIZE_BYTES`, `COMPRESSION_LEVEL`, `FIELD_IDS`, `PARTITION_PATH`, `ORDER_BY`, limits on dictionaries, Bloom filters, Brotli, and results larger than memory |
| F8 | Snappy as Google's `snappy.cc` compresses | Steps get longer where nothing repeats | Built: `pqwrite/snappy.blood`, for one page at a time |

## Full-text search

The whole write-up, with the sources and the engines one by one: [research/full-text-search.md](research/full-text-search.md). F1 to F14 there are the traps that each part has to pass.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| T1 | Searches for words and phrases by scanning, with the tokenizer that the index uses (Pinot on Iceberg, Lance) | F9, F10 | Built: `hasToken`, `hasAnyTokens`, `hasAllTokens`, `hasPhrase` (`pkg/fts`), named as in CH. **Differs** from CH: words ignore case and are split by Unicode letters and digits, where CH's default splits at ASCII only and keeps case; Chinese characters and hiragana are a word each, as in Lucene. As in CH, a search without words finds nothing. The words of each distinct text in a dictionary are looked at once |
| T2 | Index in Puffin files named in `statistics`, matched to data files by path (ours; Rottnest and IndexTables record coverage in tables of their own) | F4, F6; carry over the blobs that a snapshot's statistics already have | Built: `CREATE INDEX .. USING text`, `REINDEX`; `pkg/puffin`, `ledger.attach`, `scan/search.blood`. The new file has the blobs of the one before; over 16 MB of indexes stay where they are and an empty snapshot gives a free place. Files are matched by path and row count. An index file that is gone, or damaged, or made with other rules, counts as none |
| T3 | First terms in memory, front-coded dictionary blocks, rare terms' postings in the dictionary (Doris 66052, CH) | F7, F8, F12 | Built (`pkg/fts`): 32 KB blocks, each with a checksum; a list of up to 128 bytes is in the dictionary. Checksums per block and per part of a list, so that damage is noticed (F8, F12) |
| T4 | Lookups and postings each in one round of requests (Doris 66052, Quickwit) | F13 | Built (`scan/search.blood`): heads once, then a round for all words and parts, then one for the lists. A frequent word beside a rare one isn't read |
| T5 | Bit-packed posting blocks with a directory (Lucene, CH 127489) | F7: row numbers must ascend (CH 138969) | Built (`pkg/fts`): blocks of 128 rows, and the few large numbers of a block apart, as in PFOR, where that is shorter. Rows are checked to be as many as, and to end where, the directory says |
| T6 | The index answers the filter and the text isn't read (CH direct read) | F9, F11 | Built (`scan/search.blood`): a column that only searches read isn't opened where the index is sure, and `count(*)` opens no file without deletes. `NOT` is left to the scan (F9), and files with deletes are still masked (F11). **Differs** from CH: a list is read for a word in over an eighth of the rows only if that saves reading the column |
| T7 | Positions apart, read for candidates only (CH 125630, Doris) | | Built (`scan/search.blood`): positions are read in a third round, only for files that have candidates and only where that should be shorter than their text; else the candidates' text is read. A word's positions are read whole, not only the blocks with candidates |
| T8 | BM25 with statistics of the whole table, taken first (Pinot on Iceberg) | F5, F14 | Built (`engine/score.blood`): `bm25(text, 'words')`, Lucene's formula with exact lengths, by scanning or from the index (`engine/counted.blood`, `scan/tally.blood`), which gives each row's counts and length in place of its text. The statistics are of all live rows with a text, from the snapshot that is scored (F14). Ties are the query's to order (F5). Every row is scored: nothing is skipped by a bound yet (T9) |
| T9 | Block-max MAXSCORE by windows (Lucene, turbopuffer) | F1, F2, F3 | First step only (`engine/ranked.blood`): the first rows by score are looked for among rows that have one of the words, and among all if those are too few. Skipping blocks of rows by a bound is **missing** |
| T10 | Merging postings by renumbering rows (CH, Doris) | Doris rebuilds when settings differ | **Missing** |

## Vector search

The whole write-up, with our own measurements on 1 million embeddings: [research/vector-search.md](research/vector-search.md). V1 to V15 there are the traps that each part has to pass.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| N1 | Exact distance functions with SIMD, by DuckDB's names and rules (DuckDB) | Different lengths and nulls inside a vector are errors | Built: `vector/distance.blood`. Where nothing else is asked of the column, the scan sums the elements as they lie in the Parquet page (`scan/vectors.blood`, `parquet/vectors.blood`, `engine/near.blood`), without a list for each row, as DuckDB does for its arrays: 200,000 vectors of 768 floats take 0.4 s against DuckDB's 1.55 s, on 4 cores and a local disk, with the same bytes read. Differs on purpose: columns of floats are summed as doubles, which DuckDB does in 32 bits, and there is no array type, so `FLOAT[3]` is a list whose length is checked |
| N2 | Exact top-k that reads the vector column first and the rest for the winners (DuckDB, CH) | V6 | Built: a distance is a sort key like any other, so `engine/winners.blood` finds the rows by it and reads the rest for them alone |
| N3 | One cluster index over many files (turbopuffer, CH 134719, open) | V5, V10 | **Missing** |
| N4 | A second copy of each row, placed by SOAR (ScaNN, Elasticsearch) | V2 | **Missing** |
| N5 | 1-bit RaBitQ codes choose candidates, exact distances rank them (turbopuffer, Lance, Elasticsearch) | V1, V7, V12 | **Missing** |
| N6 | Codes of a list in one request; raw vectors apart, at a fixed stride (Lance 12147) | V15 | **Missing** |
| N7 | Separate `approx_*` functions, so that an index never changes an exact answer (SR) | V3, V11 | **Missing** |
| N8 | Uncovered files scanned and merged with what the index finds (turbopuffer, Lance) | V8, V13 | **Missing** |
| N9 | Filter first, and an exact search when few rows are left (SR, SIEVE, Lance 12696) | V4 | **Missing** |
| N10 | More lists probed for narrow filters, until k are found (Lance, DuckIR) | V4 | **Missing** |
| N11 | Small indexes with shared centroids for appends, joined later (ours; Lance is the nearest) | V9 | **Missing** |
| N12 | Lists probed until a recall estimate is met (Quake, Lance) | V14; calibrated by metric and k | **Missing** |
| N13 | Lists without a match for the filter skipped, by an index of the filter's column by list (turbopuffer, Curator) | None named in what we read | **Missing** |
| N14 | Lists split, merged and rows reassigned as data changes (SPFresh, Quake) | Quake keeps a change only if it pays: recall fell from 90.5 to 66.2% without that; SPFresh numbers row versions | **Missing** |
| N15 | 8-bit centroids, kept whole in memory (Elasticsearch, which also has a tree of up to two levels) | Ours at 4 bits lost 3 to 8 points of recall | **Missing** |
| N16 | Joining text and vector results: rank fusion, weighted sums, exact re-ranking (arXiv 2508.01405) | Fusion can fall below its better input | **Missing** as a function; plain SQL can express it |
| N17 | Graphs: HNSW, DiskANN (CH, SR, Lucene, DuckDB vss) | V4, V5 | **Missing**, not planned: 7 to 43 rounds that wait for each other |
| N18 | Product quantization (SR's IVFPQ, arXiv 2606.04196) | Needs a trained codebook | **Missing**, not planned: N5 instead |
| N19 | A vector index per file or row group (DuckIR, arXiv 2608.05441) | Uncovered files are scanned | **Missing**, not planned: ours read 2.4 times more rows with 10 indexes |
| N20 | Lists pruned by their distance from the nearest one (SPANN) | | **Missing**, not planned: worse than a fixed number in our test |
| T11 | A document's exact length beside each posting (ParadeDB) | F3 | **Differs:** exact lengths, but once for each row, in pieces of 65,536 rows, as Lucene's norms lie. Beside each posting they took 190 of 712 MB for 4 million comments of 60 words, against 4 MB so, which one request for each piece reads. Scores use them |
| T12 | Bitmaps for dense blocks or terms (Lucene, ParadeDB, Quickwit's Tantivy 3119) | | Built in `pkg/fts`: a block of rows is a bitmap where that is shorter |
| T13 | `LIKE '%word%'` by scanning the dictionary (CH) | CH: only where it should leave under 20% of the rows, 4 characters or more, at most 50 large posting lists | **Missing** |
| T14 | A filter for absent terms, read in blocks (Doris) | CH dropped its own, so measure first | **Missing** |
| T15 | Keep a search's raw hits apart from the time range asked for, so that a moving range reuses them (Quickwit 6760, design 6) | Files never change; deletes are applied afterwards | **Missing** |
| T16 | A layer above the indexes that says which of them have a rare term (design 6) | A missing entry means unknown, unless coverage is whole (F6) | **Missing** |

## Writing files

Nothing on main writes data files yet. These hold for what will.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| W1 | End a page at 20,000 rows as well as by size (CH 132180) | A sorted column otherwise makes one page a row group, and its page index skips nothing | Built: a page of `pkg/pqwrite` ends at 16,384 rows, or before that at 1 MB of text, and every file has page indexes with exact bounds |
| W2 | One writer a stream, never streams mixed in one file (CH 138821) | Keeps each file's bounds narrow | Built: `INSERT` writes the query's rows in their order, partition by partition, each file from one stretch of them (`pkg/engine/fill.blood`). Workers encode row groups, never files |
| W3 | One delete file a data file, not one a partition (Iceberg's `write.delete.granularity`, DuckDB's Iceberg writer) | A scan then reads only the deletes of files that it reads; compaction has to join them | Built: `pkg/engine/erase.blood`, with whole paths as bounds. Files whose last row goes are removed instead |
| W4 | A new deletion vector takes in all earlier position deletes of its file (Iceberg v3) | Readers skip a file's position deletes once it has a vector | Built: earlier vectors and position deletes are read through the scan's own planning and joined; the old vector is removed in the same snapshot |
| W5 | Updated rows keep `_row_id` (Iceberg v3) | A row's id is its file's first id plus its position unless the file has the column | Built: `row_ids` in `pkg/engine/amend.blood` |
| W6 | Row changes conflict with any commit in between (Iceberg's serializable isolation) | Iceberg fails and leaves the retry to the engine | **Differs:** the statement runs again from the new snapshot, up to 30 times |
| W7 | A table made from a query comes to be with its first snapshot (Iceberg's staged create, `assert-create`) | Nobody sees it empty, and a failed query leaves nothing | Built: `pkg/engine/create.blood`, `new_named` in `pkg/ledger/schema.blood`. A directory's first metadata file already has the snapshot |
| W8 | Replacing a table keeps its history and never reuses column ids (Iceberg's replace transaction) | An old snapshot read with new columns of the same ids would show wrong values | Built: `replacing` in `pkg/ledger/schema.blood`. **Differs:** Iceberg keeps the ids of columns whose names stay; all are new here |
| W9 | Columns are changed by their ids, and only widened (Iceberg's schema evolution) | Data files stay as they are | Built: `pkg/ledger/evolve.blood`. A column that the partitions, the order or the row's identity depend on can't be dropped. `SET NOT NULL` checks the rows first, and holds only for the snapshot that it checked |
| W10 | Views keep the schema that their names are in, and are bound apart from the query around them (Iceberg's view specification, DuckDB's binder) | Otherwise a `WITH` query of the same name would get into the view | Built: `bind_view` in `pkg/engine/bind.blood`, `pkg/ledger/view.blood`. Looked for only once a name turns out not to be a table |
| W11 | Encoding and codec per column, by what a core needs to fetch and undo it ([Zeng et al.](https://arxiv.org/abs/2304.05028)) | Ours: decided on a sample of each chunk; a codec that the table names is kept; a page without a value stays plain, since Iceberg's Java reader failed on such pages of lengths ([17017](https://github.com/apache/iceberg/pull/17017)) | Built: `pkg/pqwrite/choose.blood`, with a fetch of 0.3 GB a second and zstd at 1 GB a second for each core. TPC-H SF1 as we write it, local: 1.10 s for the 22 queries instead of 1.87 s, 211 MB instead of 226; TPC-DS SF1: 3.48 s for the 99 instead of 4.58 s, 267 MB instead of 282; writing takes a fifth less time (`tests/writes/encodings_speed.py`). Not tried: `BYTE_STREAM_SPLIT` for doubles, `DELTA_BYTE_ARRAY` for sorted text |

## Bugs the sources fixed, as fixtures

| # | Trap | What must hold | iceblood |
|---|---|---|---|
| B1 | A lower bound above its upper bound (CH 116604) | Ignore the pair | Right, tested |
| B2 | The same on a delete file's `file_path` (CH 118181) | Read the file, or deleted rows return | Right, tested |
| B3 | A column name reused (CH 128679) | Go by field id | Right |
| B4 | A null among a manifest's partitions (CH 129929) | Check the flag | Right: no filter that prunes matches nulls |
| B5 | Offset index not from row 0 (CH 114530) | Refuse it | Right, tested |
| B6 | Unknown column order, or UUIDs (D 30382, CH 118387) | Ignore bounds | Right, tested: `bounds_usable`. Decimals count, stored as integers or, where the file says how it ordered them, at a fixed length; until PR 49 all bounds of decimals were ignored, which no source asks for. UUIDs, and other values of a fixed length, are read as bytes and their bounds are ignored in manifests, row groups and pages; Bloom filters, dictionaries and partitions still rule files out for them |
| B7 | Old parquet-mr undercounts nulls (SR 78329) | A null count alone proves nothing: SR ignores those of parquet-mr before 1.10 and parquet-cpp before 1.3 | Right, tested: `counts_nulls`, for row groups and pages, as SR. `IS NULL` skips by a count of none (`Column.only_null`), and only where there are bounds beside it. The counts in Iceberg's manifests are trusted, as D and Iceberg's own library do: they don't say who wrote the file |
| B8 | A row group without bounds (SR 86277) | Its bounds are unknown | Right: groups are judged one by one |
| B9 | Partitions read with today's spec (SR 81789) | The file's own spec | Right |
| B10 | Equality delete reaching other partitions (SR 81139) | Same partition unless unpartitioned | Right: `other_partition` |
| B11 | Position delete from another spec (DI 1863) | Doesn't apply | Right: `part_key` |
| B12 | Dropped partition field and source (DI 1885) | Old deletes still apply | Right by reading |
| B13 | Widened columns (DI 1711, 1839) | Compare in the new type | Right by reading |
| B14 | Several vectors in one Puffin file (DI 1450) | The offset names the vector | Right |
| B15 | Partitions +0.0 and -0.0, NaN (DI 1819, 1715) | Different partitions; keep the manifest | Right by reading: compared as bytes, never pruned |
| B16 | Integer truncate at the type's minimum (DI 1916) | No wraparound | Right: `truncated` |
| B17 | Text bounds cut inside a character (DI 1418) | Compare as bytes | Right |
| B18 | Manifest without a content header (DI 1892) | The list's value | Right |
| B19 | Delete files without field ids (DI 1896) | Name mapping | Not checked |
| B20 | Row ids (DI 1765, SR 83903) | | Not supported yet |
| B21 | Doubles as join keys: NaN, 0.0 and -0.0 (CH 119720) | The filter's equality is the join's | Right, checked with a join: doubles have one NaN and one zero from the moment they are read. So a stored -0.0 is shown as 0.0, where D shows -0.0 |
| B22 | Scan and join pick different parts of a partitioned filter (SR 77467) | One function for both | Doesn't arise: filters aren't partitioned |
| B23 | A local time within a clock change (SR 82628) | The earlier instant below, the later above | Doesn't arise: timestamps with a zone are UTC |

"By reading" means no test covers it yet.

## Academic papers

The whole write-up, with what was measured, what was set aside and why: [research/academic.md](research/academic.md). Its other ideas have rows above: L14 (tables that grow), J14 (totals before joins), P15 (remembered filters), J3, J9 and J21 (filters that don't pay, Bloom filters, the pass back), J11 (late materialization).

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| K1 | Encoding and codec per column, by what a core needs to fetch and undo it ([Zeng et al.](https://arxiv.org/abs/2304.05028)) | Ours: decided on a sample; decimals stored as integers | Built, see W11: `pkg/pqwrite/choose.blood`. **Tried** first on rewritten files: TPC-H SF10 38% faster locally, 24% cold, 26% fewer bytes |
| K2 | Distinct counts from the size of dictionaries in footers ([Zero-Cost NDV](https://arxiv.org/abs/2603.24606)) | A lower bound when a dictionary overflowed; capped by rows and bounds. Ours: numbers in runs come out far too low, so prefer tight bounds; never proof of uniqueness | **Missing.** **Tried** outside the engine: text columns 1.3 times off at the median, against 143 today |
| K3 | Predicate cache that includes join filters (Redshift, [Predicate Caching](https://www.db.in.tum.de/~schmidt/papers/predicate-caching-slides.pdf)) | The build side is part of the key | **Missing**, extends P15. **Tried** with a bit a row and join keys hashed by value: repeated queries 5% to 7% faster, Q96 twice, first runs 2% to 3% slower ([write-up](research/academic.md#remembered-filters)) |
| K4 | Grouping keys dropped, joins made semi joins or ranges, from [data dependencies](https://arxiv.org/abs/2406.06886) | Proven on the data, not taken from sketches or Iceberg's identifier fields | **Missing** |
| K5 | Windows over whole partitions as groupings, filters on their results pushed below, related windows together ([Window Function Optimization](https://www.vldb.org/pvldb/vol19/p3525-lindner.pdf)) | | **Partly:** filters on partition columns go below the window, and those on a rank through L13. Windows with different partitions run in one step; what they share inside isn't checked. **Missing:** a window over whole partitions as a grouping, so `select distinct k, sum(x) over (partition by k)` carries every row through the window |
| K6 | Join estimates clipped to what is possible ([Out-of-Bounds](https://www.vldb.org/pvldb/vol19/p4510-stoian.pdf)) | | **Missing** |
| K7 | True sizes of past runs kept by plan ([Ultron](https://www.vldb.org/pvldb/vol19/p4358-marcus.pdf)) | Keyed by the logarithm of the input sizes too; ours: by snapshot | **Missing** |
| K8 | Row groups where every row matches give LIMIT its rows and top-N its bar ([Snowflake](https://arxiv.org/abs/2504.11540)) | Ours: only without deletes | **Partly:** top-N reads its most promising page first and has its bar after that, so metadata would save one page. A plain LIMIT without a filter lists only as many manifests as hold its rows by their counts (`engine/stats.blood`), if the table has no deletes. **Missing:** a LIMIT starts with groups in file order, not with those that P7 proves to match in full |
| K9 | Cache eviction by size and latency ([cloud OLAP caches](https://arxiv.org/abs/2611.33977)) | | **Missing:** C1 and C2 go by use alone |
| K10 | Totals per data file kept in Puffin (after [JetStream](https://arxiv.org/abs/2610.20527)) | Ours: ignored for files with deletes; made only on request | **Missing** |
| K11 | Sparse batches merged before the next operator ([Data Chunk Compaction](https://yimingqiao.github.io/files/data-chunk-compaction-sigmod25.pdf)) | Only when small enough to pay | **Missing.** Measure first how sparse batches get |

## Table maintenance

The whole write-up, with a list of every operation (O1 to O28) and who has it: [research/table-maintenance.md](research/table-maintenance.md). G1 to G18 there are the traps that each part has to pass.

| # | Technique and source | Safeguards in the source | Status |
|---|---|---|---|
| U1 | Files to rewrite chosen by size and deletes, in groups by partition (Iceberg `SizeBasedFileRewritePlanner`) | The last file is spread over the others when it would be small; a file of an old spec counts as unpartitioned (G13) | Built, `CALL system.rewrite_data_files`, with Iceberg's options, names and defaults. Rows of files of an old spec are sorted by the new partitions first |
| U2 | Replaced files' successors keep the sequence number the rewrite started from (Iceberg) | G2 | Built. `use-starting-sequence-number` = false is refused, as deletes could get lost |
| U3 | Deletes that land on a replaced file during the rewrite are carried over to the new one (Commutative Compaction) | G1; Iceberg fails instead | Built. The old place of each new row is kept until the commit, on disk past 64 MiB, and deletes by position since the start are written again for the new files. Deletes by equality apply by themselves (U2), but not to files that move to another partition spec, as they go by spec and partition: then the rewrite fails and leaves nothing behind (`strays`) |
| U4 | Each group is planned on the newest snapshot and commits by itself (Iceberg's mailing list, `partial-progress`) | At most 10 commits; what is done stays done | **Differs**: with `partial-progress.enabled` parts are committed one by one, but all are planned on the snapshot that the call started from, which U3 makes safe. A part that another writer got in the way of counts as failed, and the rest goes on |
| U5 | Sorted rewrites (Iceberg, Trino) | `sort_order_id` only for the table's own order (G16) | Built, by `sort_order` or the table's order, across all files of a group and with spilling. Keys may be Iceberg's transforms |
| U6 | Values ranked by quantiles, then mixed by z-order or Hilbert (Delta) | One column is sorted plainly | Built. **Differs** from Delta: ranks have 10 bits and come from about 200,000 sampled rows per group, and are stretched over all their bits when a column has few values, as such a column would otherwise only reach the curve's low bits. In a test of about 75 files, a range of 5% on each of two columns meets 2.8 files along Hilbert's curve, 4.5 in z-order, and 4.2 of 64 sorted by the first column, which leaves a filter on the second one with all 64 |
| U7 | Files of a large finished cluster are left alone (Databricks) | A changed set of keys starts over | **Missing** |
| U8 | Row ids and their sequence numbers kept through a rewrite (Iceberg v3) | G11 | Built: rows carry `_row_id` and `_last_updated_sequence_number` into the new files |
| U9 | Position deletes merged, and turned into deletion vectors in v3 (Iceberg, DI 1871) | Positions of files that are gone are dropped | Built, `CALL system.rewrite_position_delete_files`. **Differs**: all deletes of a partition are merged once enough are small, into one file for each data file. On version 3 any deletes that aren't vectors are turned into them. A data file without rows left goes |
| U10 | Equality deletes turned into deletion vectors or position deletes (Iceberg's Flink module) | Only rows with a lower sequence number | Built, `CALL system.convert_equality_deletes`. The rows are found by reading the files' keys, not from an index |
| U11 | Deletes that no longer apply dropped (Iceberg 17205) | G14 | Built, `remove-dangling-deletes`, in a commit of its own after the rewrite |
| U12 | Manifests rewritten by partition (Iceberg) | As many live files as before; numbers kept (G12) | Built, `CALL system.rewrite_manifests`. Entries keep their numbers and row ids, manifests aim at `commit.manifest.target-size-bytes`, and other writers' appends meanwhile are kept. Where Iceberg caches the entries on disk or in memory, they are held in memory |
| U13 | Snapshots expired, then the files that only they reached (Iceberg) | G3 to G6, G10; DI 1745, 1764, 1965 | **Differs** on purpose, `CALL system.expire_snapshots`. Statistics entries with search indexes move to a snapshot that stays, on an empty one if none has room. Naming `snapshot_ids` expires only those, where Iceberg also takes old ones. One file under two names (`s3a://` and `s3://`, or through a link) counts as one. Files outside the table's own directories stay, as does everything in a table copied from elsewhere (G17). Metadata goes first, and if anything still needed can't be read, no file is removed |
| U14 | Orphan files removed (Iceberg, CH 114324) | An age of 3 days, never under 24 hours; dry run; G7 to G10 | **Differs** on purpose, `CALL system.remove_orphan_files`. The directory is listed before the metadata is read, so what is committed in between counts as used. Under 24 hours only a dry run is allowed. Refused: another table inside the directory, a copied table (G17), and a file whose age the store doesn't tell stays |
| U15 | Rollback, cherry-pick, fast-forward, branches and tags (Iceberg) | A rollback only to an ancestor; a fast-forward only along one line | Built: `CREATE`, `REPLACE` and `DROP BRANCH` or `TAG`, `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot`, `cherrypick_snapshot`, `publish_changes`, `fast_forward`, `ancestors_of`. Writing to a branch isn't there yet |
| U16 | Table and partition statistics written (Iceberg's `ComputeTableStatsSparkAction` and `PartitionStatsHandler`) | Entries of other blobs in the same snapshot are kept (G9) | Built: `CALL system.compute_table_stats` and `compute_partition_stats`, `pkg/engine/tally.blood`. Sketches are DataSketches' compact Theta ones (`pkg/puffin/theta.blood`) over the bytes that Iceberg hashes, checked hash by hash. **Differs**: columns named again replace only their own sketches. `total_record_count` is filled in where deletes don't leave it open. Partition statistics are always made from all manifests, not from the last ones onwards |
| U17 | Tables and partitions ranked by what a rewrite would save ([AutoComp](https://arxiv.org/abs/2504.04186), [Smart Compaction](https://arxiv.org/abs/2608.08639)) | Small gains aren't worth a rewrite; tables that were just made or are busy are passed over | Built, `CALL system.maintenance_report`, for one table: 0.7 times the files saved less 0.3 times the bytes to rewrite, each as a share of the largest. **Differs**: AutoComp counts all files under the target size and we what the rewrite would save; it scales from the smallest to the largest, which says nothing with one candidate. Only what the procedures would pick up by themselves is listed, which takes at least 5 small files and so matches Smart Compaction's rule of more than 4. **Missing**: ranking several tables, and running by itself |
| U18 | Files added where they lie, tables registered (Iceberg's `AddFilesProcedure` and `RegisterTableProcedure`) | Files that the table has already are refused (`check_duplicate_files`); without field ids, a name mapping has to say which column is which | Built: `CALL system.add_files` and `register_table`, `pkg/engine/adopt.blood`. **Differs**: Parquet only, and only from a file or a directory, not from a Hive table |
| U19 | Manifest entries corrected after the files' footers (Iceberg's `RepairTableSparkAction`) | A dry run | Built, `CALL system.repair_table`, for Parquet |
| U20 | Tables moved to another path (Iceberg's `RewriteTablePathSparkAction`) | Delete files by position are written again, as they name data files; statistics of partitions too; a path outside the source prefix fails | Built, `CALL system.rewrite_table_path`, `pkg/ledger/relocate.blood`. **Differs**: a delete file that a newer manifest names again is written again as well, so that its size there is right. Refused: version 1, and position deletes that aren't Parquet. Search indexes keep the old paths, so those files are scanned until a `REINDEX` |
| U21 | Tables read as of a snapshot, a time, a branch or a tag (Iceberg's `SnapshotUtil`, Spark's `SparkCatalog`; the `AT` clause of DuckDB) | The columns of then, but a branch has those of now (`SnapshotUtil.schemaFor`); a time goes by the snapshot log, not by when snapshots were made, so that a rollback counts | Built, `pkg/ledger/moment.blood` and `pkg/engine/past.blood`. A name such as `t.branch_x` means a real table first |
| U22 | Metadata tables (Iceberg's `MetadataTableType`) | `all_` tables read each manifest once; `readable_metrics` are sorted by name and leave out bounds that a type doesn't have | Built but for `position_deletes`, `pkg/engine/sheets.blood`. **Differs**: rows are made whole in memory when the query opens them, 20,000 files in 0.3 s, where Iceberg reads manifests as a scan does and only the columns asked for; `metadata_log_entries` lacks `properties`, which takes reading every old metadata file |
| U23 | Changes between snapshots (Iceberg's `BaseIncrementalChangelogScan`, `CreateChangelogViewProcedure` and `ChangelogIterator`) | Rewrites are passed over; rows only copied to a new file are taken out; a row's last run of changes gives its net change | Built, `table_changes` and `CALL system.create_changelog_view`, `pkg/ledger/changes.blood` and `pkg/engine/changelog.blood`. Only a snapshot's own manifests are read, and all files without deletes are one scan. **Differs**: tables with delete files work, which Iceberg refuses; copied rows are found by grouping, not sorting; a net change isn't dated by a mere copy of its row; rows whose update can't be told apart stay a delete and an insert, where Iceberg fails; the view stays |
| U24 | Writes to branches, and maintenance of them (Iceberg's `toBranch`) | A commit requires that very branch to be where it was | Built, for every change of rows, compaction, delete files and manifests, as `t.branch_x` or `branch => 'x'`. A table that is really called `t.branch_x` comes first |
| U25 | Partition fields added, dropped and replaced one at a time (Iceberg's `BaseUpdatePartitionSpec`, Spark's `ALTER TABLE .. PARTITION FIELD`) | A field that comes back keeps its id and its name; adding one twice fails | Built, `parts_after` in `pkg/ledger/evolve.blood`. Refused on version 1, which would need void fields |
