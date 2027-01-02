# Architecture

iceblood is a single-node, vectorized SQL engine for Iceberg tables on object storage. It is written entirely in [Blood](https://blood-lang.org): SQL parser, optimizer, execution engine, Parquet/ORC/Avro readers, Iceberg implementation, cloud storage clients, and TLS, with no C, C++, or Rust dependencies.

This page describes the design as implemented and links each mechanism to its source. For flags, counters, and tuning, see [Performance and tuning](performance.md); for the origin of each technique and the differences from other engines, see [Research](research.md).

## Design principles

A cold query over object storage is bounded by round trips and bytes before it is bounded by CPU. Most of the design follows from that:

- **Predicates drive I/O**: Filters, join keys, delete bitmaps, and top-N thresholds are inputs of the scan, evaluated before the remaining columns are requested. They are not operators above it.
- **Planning continues during execution**: Join order and scan ranges are decided from the actual sizes and keys of the inputs that have finished, not only from table statistics.
- **Round trips overlap**: Catalog responses, manifest lists, manifests, footers, page indexes, and delete files are requested as soon as their location is known, across all tables of a query.
- **One scan pipeline**: Parquet, ORC, Avro, CSV, JSON, XML, and XLSX share pruning, scheduling, filtering, and delete handling; native extension row sources plug into the same scan scheduler with capability-negotiated pushdown.
- **Exact results**: Pruning rules and rewrites are conservative. Most can be disabled with [`--without`](performance.md#cli-tuning-flags), and differential tests require identical results with and without them.

[TPC-H SF10](benchmarks/tpch-sf10.md) and [SF100](benchmarks/tpch-sf100.md), and [TPC-DS SF10](benchmarks/tpcds-sf10.md) and [SF100](benchmarks/tpcds-sf100.md), report the measured effect on Iceberg tables in R2 against DuckDB and others, with setup and caveats.

## Query path

```mermaid
flowchart TD
    SQL[SQL text] --> Parse["Parse<br/>pkg/sql"]
    Parse --> Open["Open tables<br/>pkg/catalog, pkg/scan"]
    Open --> Bind["Bind and rewrite<br/>pkg/engine"]
    Bind --> Next{"Next stage<br/>pkg/engine"}
    Next -->|pipeline and runtime filters| Prune["Prune files, row groups, pages<br/>pkg/scan"]
    Prune --> Sched["Schedule byte ranges<br/>pkg/scan, pkg/objstore"]
    Sched --> Decode["Decode, filter, materialize<br/>pkg/scan, pkg/parquet"]
    Decode --> Ops["Join, aggregate, sort<br/>pkg/exec"]
    Ops -->|actual row counts and join keys| Next
    Next -->|last stage done| Out["CSV, Arrow, Parquet files<br/>pkg/results, pkg/server, pkg/pqwrite"]
    Store[(Object store)] <--> IO["Event loops and caches<br/>pkg/objstore, pkg/pages"]
    IO <--> Open
    IO <--> Sched
```

| Phase | Input | Output |
|---|---|---|
| Parse | SQL text | AST |
| Open tables | Table names | Pinned snapshot, schema, and manifests of each table |
| Bind | AST, schemas | Logical plan with numbered, typed columns |
| Rewrite | Logical plan | Logical plan with predicates and projections in the scans and joins grouped into regions |
| Lower and run, repeated | Plan, finished stages | One pipeline at a time, or several independent ones; each leaves a table in memory or in spill files |
| Output | Last table | CSV, Arrow record batches, or data files and a commit |

### Example: TPC-H Q3

The sections below refer to this query:

```sql
SELECT l_orderkey, sum(l_extendedprice * (1 - l_discount)) AS revenue, o_orderdate, o_shippriority
FROM customer, orders, lineitem
WHERE c_mktsegment = 'BUILDING'
  AND c_custkey = o_custkey AND l_orderkey = o_orderkey
  AND o_orderdate < DATE '1995-03-15' AND l_shipdate > DATE '1995-03-15'
GROUP BY l_orderkey, o_orderdate, o_shippriority
ORDER BY revenue DESC, o_orderdate
LIMIT 10;
```

`EXPLAIN ANALYZE` at SF1, over one Parquet file per table, shows these stages:

| Stage | Expected rows | Actual rows | Runtime filter applied |
|---|---:|---:|---|
| 1. Read metadata for statistics | | | |
| 2. Scan `customer` | 15,000 | 30,142 | |
| 3. Scan `orders` | 728,798 | 147,126 | `o_custkey` in the keys of stage 2 |
| 4. Scan `lineitem` | 3,223,866 | 30,519 | `l_orderkey` in the keys of stage 3 |
| 5. Join and aggregate | 156,640 | 10 | |
| 6. Top 10 | | 10 | |

- **Expected rows** of a scan count only the predicates in the query, not the keys from earlier stages.
- **`customer`** runs first as the smallest input. No other column of it is needed and the scan of `orders` applies its unique keys exactly, so it is dropped from the join.
- **`orders`** runs next: its estimate, reduced by the customer keys, is well below that of `lineitem`.
- **`lineitem`** is filtered by `l_shipdate` and the order keys inside the scan. `l_extendedprice` and `l_discount` are payload, which the scheduler may defer until the filters have run.
- **Join**: Few `lineitem` rows are left, so they become the build side, and the `orders` rows from stage 3 probe them. The same pipeline aggregates into 11,620 groups. Each partition of the merge finalizes only its own ten groups with the greatest revenue, and the stage emits the ten best of these ([best_groups.blood](../pkg/exec/best_groups.blood)). Stage 6 orders them.

The keys prune no row groups here, because the order keys and customer keys that qualify are spread over the whole key range. On a layout clustered by the join key they also prune files, row groups, and pages.

> [!NOTE]
> Row counts are from data of DuckDB's `dbgen`. Iceberg tables take their statistics from manifests instead of footers. Other scale factors and layouts can change the order of stages.

## Table metadata

Opening a table takes up to four dependent reads: catalog response, manifest list, manifests, and data-file footers. iceblood shortens the chain and runs it for all tables at once.

- **Concurrent open**: Table names are collected from the AST before binding, so all tables load in parallel ([names.blood](../pkg/engine/names.blood)).
- **Connection warm-up**: The REST client parses `metadata-location` from the first 4 KiB of the `loadTable` response and opens connections to the bucket while the rest arrives ([rest.blood](../pkg/catalog/rest.blood), [warm.blood](../pkg/objstore/warm.blood)).
- **Catalog backends**: Alongside Iceberg REST catalogs, [pkg/catalog](../pkg/catalog) supports SQL/JDBC catalogs in PostgreSQL (`iceberg_tables` / `iceberg_namespace_properties`, [sql.blood](../pkg/catalog/sql.blood), [postgres.blood](../pkg/catalog/postgres.blood)), multi-catalog links ([links.blood](../pkg/catalog/links.blood)), and Amazon S3 Tables via `GetTableMetadataLocation` with two-ended reads of large metadata files that skip intermediate snapshot history ([places.blood](../pkg/catalog/places.blood)).
- **Chained reads**: The event loop that receives a manifest list requests its manifests directly, up to 16 MiB, without returning to the planner ([chain.blood](../pkg/objstore/chain.blood)).
- **Speculative reads**: For tables without a catalog, the newest manifest list and small manifests are read alongside the metadata file, and if there are few data files, their footers too ([table.blood](../pkg/scan/table.blood), [ends.blood](../pkg/scan/ends.blood)). For a table named by its metadata file, as in `iceberg_scan('.../v1.metadata.json')`, the data directory is listed alongside the manifest list, then manifests and footers are read together ([lists_and_ends.blood](../pkg/scan/lists_and_ends.blood)).
- **Projected manifest decoding**: Manifests are decoded in parallel, by field ID, materializing only the fields and column bounds that the query needs ([listing.blood](../pkg/scan/listing.blood), [avro.blood](../pkg/iceberg/avro.blood)).
- **Metadata cache**: Decoded manifests stay in memory in a compact columnar encoding ([packed.blood](../pkg/iceberg/packed.blood)). Manifests and data files are immutable, so only the table's current metadata location has to be revalidated.
- **Speculative execution on cached metadata**: A repeated query starts on the cached snapshot while a conditional `loadTable` request is in flight. The result is released only once the catalog confirms the snapshot; otherwise execution is cancelled and restarts on the new one. Tables that keep changing back off exponentially. In a server, a confirmation that another engine requested after the query arrived counts too ([vouched.blood](../pkg/objstore/vouched.blood)). Plain Parquet files work alike: a query starts on the last listing of its patterns and on footers kept by ETag, while the store or local filesystem lists the patterns again concurrently ([validate.blood](../pkg/objstore/validate.blood), [plain.blood](../pkg/scan/plain.blood)). Local patterns participate only once every matched file has settled past the 2 s modification window (`is_settled_tag` in [glob.blood](../pkg/objstore/glob.blood)). Transactions, statements that take numbers from a sequence, and plans with volatile extension calls don't use this ([speculate.blood](../pkg/engine/speculate.blood)).
- **Views made by a script**: The files of consecutive `CREATE VIEW` statements are listed and their footers read all at once, before the first of them runs (`foresee` in [files.blood](../pkg/engine/files.blood)).

Other table formats plug in as [table sources](table-sources.md), called as table functions or [attached](../pkg/engine/attached.blood) under a name, which give the scan the same tables and file entries ([sources.blood](../pkg/engine/sources.blood), [source.blood](../pkg/scan/source.blood)). A session keeps their parsed metadata and file lists between statements; the source revalidates them for each statement. Native [extensions](extensions.md) can also register external file-format row sources (`read_<name>(...)`) that feed the scan scheduler directly ([row_source.blood](../pkg/engine/row_source.blood)).

Each statement reads one snapshot per table. In a transaction, the snapshot is pinned until `COMMIT` or `ROLLBACK`.

## Planning

### Binding and rewriting

The binder resolves names and types and turns subqueries into joins; uncorrelated scalar subqueries run once, before their consumer ([bind.blood](../pkg/engine/bind.blood), [depend.blood](../pkg/engine/depend.blood), [subquery.blood](../pkg/engine/subquery.blood)). Inside a view, bare `SELECT *` over a single scan or held table (such as a view over a wide Parquet file set) emits the scan's visible columns directly without expanding stars or wrapping an identity projection. When table access rules apply, views that cross privilege boundaries are wrapped in `Plan.Secure` barriers so filters, projections, and join keys can't leak across them ([access.blood](../pkg/engine/access.blood), [secure.blood](../pkg/engine/secure.blood)). Before execution, eligible queries against materialized views resolve directly to their Iceberg `storage-table` when fresh ([matview.blood](../pkg/engine/matview.blood)). The logical plan is the `Plan` enum in [plan.blood](../pkg/engine/plan.blood).

The rewrites below span binding, [rewrite.blood](../pkg/engine/rewrite.blood), post-statistics planning in [session.blood](../pkg/engine/session.blood), scan planning, and lowering. For flat statements without CTEs, subqueries, or recursion, unused columns are pruned before the main rewrite passes, and general pruning runs after them. Most rewrites are rule-based; five use row/byte estimates (`groups_fused`, `built_once`, `early`, `scanned_once`, `narrow_windows`) and two inspect table/footer statistics (`converted`, `sort_elim`):

| Rewrite | Effect | Source |
|---|---|---|
| Predicate pushdown | Through projections, grouping and window partition keys, set operations, and `UNNEST`; anti-join inequalities become scalar bounds | [rewrite.blood](../pkg/engine/rewrite.blood), [anti_bounds.blood](../pkg/engine/anti_bounds.blood) |
| Joint bounds | Derives ranges of single columns from filters that compute with several, and drops queries whose filters contradict each other | [interval.blood](../pkg/engine/interval.blood) |
| Range derivation | `date_trunc(...)`, casts, time zones, `lower(s) = 'x'`, and `LIKE` become ranges of the stored column | [span.blood](../pkg/engine/span.blood), [clock_span.blood](../pkg/engine/clock_span.blood), [text_span.blood](../pkg/engine/text_span.blood) |
| Stored columns | Comparisons of a monotonic conversion of a stored integer with constants, and top-N keys that are strictly monotonic ones, are replaced by the stored column once statistics show that the conversion can't fail | [converted.blood](../pkg/engine/converted.blood) |
| Projection pushdown | Including JSON values at constant paths and single fields of `VARIANT` and nested columns | [rewrite.blood](../pkg/engine/rewrite.blood), [extracts.blood](../pkg/engine/extracts.blood), [paths.blood](../pkg/engine/paths.blood) |
| Struct keys | Groups by the fields of stored or query-constructed structs (and rewrites `min`/`max` over structs), rebuilding one struct per group | [struct_keys.blood](../pkg/engine/struct_keys.blood), [by_fields.blood](../pkg/engine/by_fields.blood) |
| Outer-join simplification | Outer joins whose unmatched rows are filtered later become inner joins, and full joins that lose those of one side become left joins | [outer.blood](../pkg/engine/outer.blood) |
| Semi-join and latest-match rewrites | Joins that only test existence become semi joins; correlated `MAX`/`MIN` subqueries become latest-match joins; self-joins to a table's own grouping collapse | [thin.blood](../pkg/engine/thin.blood), [latest.blood](../pkg/engine/latest.blood), [regrouped.blood](../pkg/engine/regrouped.blood) |
| Early aggregation | Groups the right side of a left join by the join key before joining, and aggregates below constant `UNNEST`/`UNPIVOT` | [early.blood](../pkg/engine/early.blood), [early_unnest.blood](../pkg/engine/early_unnest.blood) |
| Early arithmetic | Computes arithmetic over several columns of a join before an intermediate is stored, in place of the columns | [early_values.blood](../pkg/engine/early_values.blood) |
| Aggregate simplification and fusion | Rewrites `CASE` inside aggregates to `FILTER (WHERE ...)`, drops functionally dependent `GROUP BY` keys, factors linear sums, fuses scalar/grouped/multi-level aggregates and rollups into one scan, pre-cuts `arg_max`/`min(x, n)`, and picks exact vs. HLL sketches adaptively | [case_filter.blood](../pkg/engine/case_filter.blood), [fewer_keys.blood](../pkg/engine/fewer_keys.blood), [linear_sums.blood](../pkg/engine/linear_sums.blood), [fuse.blood](../pkg/engine/fuse.blood), [groups_fused.blood](../pkg/engine/groups_fused.blood), [levels_fused.blood](../pkg/engine/levels_fused.blood), [totals.blood](../pkg/engine/totals.blood), [cut.blood](../pkg/engine/cut.blood), [sketched_groups.blood](../pkg/engine/sketched_groups.blood) |
| Union fusion | Sides of a `UNION` that scan the same table become one scan with `DISTINCT` | [sides_fused.blood](../pkg/engine/sides_fused.blood) |
| Common subplans | Repeated groupings, scans whose filters are equal or imply each other, and equal build sides of semi and anti joins run once | [repeated.blood](../pkg/engine/repeated.blood), [twins.blood](../pkg/engine/twins.blood), [scanned_once.blood](../pkg/engine/scanned_once.blood), [built_once.blood](../pkg/engine/built_once.blood) |
| Window rewrites | Whole-partition windows become groupings; `ORDER BY k LIMIT n` over `PARTITION BY k` pushes down | [whole.blood](../pkg/engine/whole.blood), [window_limit.blood](../pkg/engine/window_limit.blood) |
| Unrolled lambdas | Lambdas over lists of a known length, up to 64 elements, become plain expressions, as do `array_to_string` of such lists and the lowest 64 bits of `UHUGEINT` products and sums | [unrolled.blood](../pkg/engine/unrolled.blood), [kinds.blood](../pkg/engine/kinds.blood) |
| Late materialization in windows | Stacked windows run on the columns they read and a row position; results are attached to the wide rows by position. Rows over the memory limit are split once, by the partition keys that all windows share, and each piece runs all of them | [narrow_windows.blood](../pkg/engine/narrow_windows.blood) |

Inner joins aren't ordered here. They are collected into a `Region`: a set of inputs and predicates, plus the outer, semi, and anti joins attached to it.

### Remote routing and fragments

Statements that touch only one attached `iceblood serve` catalog (`TYPE iceblood`) are routed whole by [server_route.blood](../pkg/engine/server_route.blood) via token-level SQL rewriting (with reverse error-position mapping), and local-to-remote writes stream Arrow IPC batches through `/v1/upload` ([server_upload.blood](../pkg/engine/server_upload.blood)).

For mixed queries that reference attached `iceblood serve` catalogs alongside local data, other servers, or local session state, [server_fragments.blood](../pkg/engine/server_fragments.blood) opens remote tables via `/v1/schema` (after checking local access rules) and runs a post-optimization pass replacing each maximal single-server translatable subplan with `Plan.Remote` via [to_sql.blood](../pkg/engine/to_sql.blood). Refused filters on a remote scan split into remote and local conjuncts (promoting any needed columns), `Plan.Secure` view barriers stop extraction and join keys, shared CTEs used exclusively within one fragment are bundled via `WITH ... AS MATERIALIZED`, and `grouped_early` aggregates push into remote leaves. In [order.blood](../pkg/engine/order.blood), remote fragments are billed at `REMOTE_ROW_COST = 4.0` per returned row (vs `READ_COST = 0.3` locally), encouraging local builds and key-filtered remote probes while still building small remote dimensions first.

Attached ADBC databases (`TYPE adbc`) reuse the same `Plan.Remote` and streaming `exec.Source.Remote` execution path without loading foreign driver code into the engine process ([adbc_attach.blood](../pkg/engine/adbc_attach.blood), [adbc_conn.blood](../pkg/engine/adbc_conn.blood), [adbc_catalog.blood](../pkg/engine/adbc_catalog.blood), [adbc_sql.blood](../pkg/engine/adbc_sql.blood), [server_dialect.blood](../pkg/engine/server_dialect.blood)). Each attachment spawns one `iceblood adbc-child` process ([pkg/adbc_host](../pkg/adbc_host)) bound to `127.0.0.1:0`, configured via stdin JSON with a random bearer token and tied to stdin EOF so the child exits automatically on `DETACH` or parent termination; a crashed child is detected on the next error and respawned lazily on subsequent queries. All driver error strings are scrubbed against every configured secret and URI password before surfacing. Unlike `TYPE iceblood`, ADBC fragments never translate joins, aggregates, casts, or subqueries: each scan emits a flat dialect-formatted `SELECT cols FROM path [WHERE conds] [LIMIT n]` (or validated `CAST("c" AS <type>)` for `iceblood:read` columns), keeps all local filter conjuncts above the `Plan.Remote` node so pushed predicates only narrow the stream, and sends a concrete `Iceblood-Column-Types` JSON array on every query whose returned Arrow schema is strictly verified against the planned types in [remote.blood](../pkg/exec/remote.blood).

### Statistics

Initial estimates come from manifests: row counts, null counts, and column bounds, with partition and file pruning already applied. Standalone Parquet files have no manifests, so up to 64 footers are read instead, or all if they answer the query, or part of it from local files ([stats.blood](../pkg/engine/stats.blood)). Distinct counts come from the table's Puffin statistics entry in its metadata where there is one; without them they are estimated. `LIKE` is taken to keep 10% of the rows, and half as many for each literal byte past the fifth, down to 1%. Estimates choose which input runs first; from there on, actual row counts replace them.

### Adaptive join ordering

[steps.blood](../pkg/engine/steps.blood) and [region.blood](../pkg/engine/region.blood) alternate between planning and execution:

```mermaid
flowchart LR
    Est["Estimate inputs<br/>of the region"] --> Pick{"Small or blocking<br/>input left?"}
    Pick -->|yes| Run["Run it into a table"]
    Run --> Keys["Derive runtime filters<br/>from its join keys"]
    Keys --> Est
    Pick -->|no| Order["Order remaining joins"]
    Order --> Probe["Build join indexes,<br/>run the probe pipeline"]
```

- **Selection**: An input runs early if at most 100,000 rows are expected, or a tenth of the largest input, or if it has to be materialized in any case, like an aggregate. The cheapest runs first.
- **Enumeration**: Dynamic programming over subsets, bushy trees included, up to 13 inputs; greedy above that. The cost model counts rows built, probed, and read, and charges more for hash tables that exceed the CPU caches ([order.blood](../pkg/engine/order.blood)).
- **Re-optimization**: After each materialized stage the remaining joins are ordered again with actual sizes. A new order replaces the current one only below 0.7 of its cost, since sizes beyond the next join are still estimates.
- **Join elimination**: An input whose keys the next scan applies exactly, and of which no other column is needed, is dropped from the join.
- **Short circuit**: If a finished inner-join input is empty, the remaining scans of its region are skipped.
- **Concurrent stages**: Independent aggregations and `UNION ALL` branches, which can't filter each other, run concurrently and share their I/O wait ([together.blood](../pkg/engine/together.blood), [branches.blood](../pkg/engine/branches.blood)).

### Runtime join filters

Finished inputs filter the scans that haven't started. The representation depends on the keys ([table.blood](../pkg/exec/table.blood), [members.blood](../pkg/scan/members.blood), [sieve.blood](../pkg/exec/sieve.blood)):

| Filter | Used for | Exact |
|---|---|---|
| Min/max range | Every orderable key, and inequality joins such as `s.day >= t.today - 16` | No |
| Several ranges | Clustered keys with large gaps | No |
| Bitmap | Integer keys: up to 8 MiB when sparse, 16 MiB normally, or up to `memory / 8` when dense (`<= 2` words per row) | Yes |
| Sorted integer list | Up to 65,536 integer keys that are far apart | Yes |
| String list | Up to 1,024 distinct strings (from `<= 65,536` rows) for scans of `>= 1,000,000` expected rows | No |
| Blocked Bloom filter | Up to 4,194,304 keys that fit neither (preceded by a coarse range-bucket bitmap for integer keys) | No |

The filters take effect before data is requested: on manifests and files, then row groups, pages, and finally rows. A worker stops probing a Bloom filter that rejects too few rows ([sieve.blood](../pkg/scan/sieve.blood)). For probe-side `Plan.Remote` fragments on inner, semi, and left-join right sides, [server_fragments.blood](../pkg/engine/server_fragments.blood) collects up to 10,000 distinct non-NULL keys from the finished build column (`Context.collect_join_keys`) and wraps the fragment in `IN (...)`, falling back to `BETWEEN min AND max` above 10,000 keys (or 512 KiB of SQL per column) and short-circuiting empty or NULL-only build sides to 0 rows locally. Floating-point, nested, `NULL`, collated, opaque wire-typed, mismatched-type columns, and preserved sides of outer/anti joins are skipped. For ADBC `Plan.Remote` scans, [adbc_sql.blood](../pkg/engine/adbc_sql.blood) folds the collected keys directly into the flat scan's `WHERE` clause using the vendor's quoting and parameter limits (also skipping `iceblood:converted`, `iceblood:read`, SQLite dynamic-affinity text, and Oracle `DATE` keys), while keeping the local join check intact.

### Top-N and sort elimination

- **Exact sort elimination**: When Iceberg `sort-orders` or Parquet `sorting_columns` together with non-overlapping exact bounds prove total order across files and row groups (inspecting up to 128 footers), `exec.sort` is eliminated for both ascending and descending orders, with linear-time runtime monotonicity verification and automatic fallback ([sort_elim.blood](../pkg/engine/sort_elim.blood)).
- **Late row fetch**: `ORDER BY ... LIMIT` over a wide table first scans only the sort and filter columns, then fetches the other columns of the winning rows by position. It applies to at most 1,024 rows, or 262,144 when a nested column or wide text (`>= 3` compressed bytes/row) is among the other columns, over one table or above joins ([winners.blood](../pkg/engine/winners.blood), [joined_winners.blood](../pkg/engine/joined_winners.blood)). Above joins, sort keys after the first wait too if few rows tie in the ones before.
- **Late joins**: A join on an apparent foreign key that only adds columns runs after the top-N, for the rows found and a few spare ones. If a key turns out to repeat, or too many rows have no match, the query runs as written ([late_joins.blood](../pkg/engine/late_joins.blood)).
- **Heavy-key and heavy-bucket Top-N**: Skewed `GROUP BY ... ORDER BY count(*) DESC LIMIT n` queries run in two passes—finding top keys before grouping all columns ([heavy_keys.blood](../pkg/engine/heavy_keys.blood)), or hashing a single text/binary key into fixed count buckets (`Finish.CountBuckets`) and filtering to the fullest buckets before copying strings ([heavy_buckets.blood](../pkg/engine/heavy_buckets.blood)).
- **Dynamic threshold**: Files are read in order of their best bound. The current n-th value is shared by all workers and prunes files, row groups, pages, and rows. Queued units are kept in a min-heap ordered by best bound and bulk-pruned in one pass when the bar tightens. Remote ordered scans start with few row groups and widen; local ordered scans lift the initial concurrency cap once a bar exists ([sched.blood](../pkg/scan/sched.blood), [outlook.blood](../pkg/scan/outlook.blood)).

In Q3 the order is on an aggregate, so none of these apply; the merge of the groups keeps the first ten instead.

## Scan

### Pruning

Each level sees only what the previous one kept, and the cheapest metadata is checked first:

| Level | Metadata | Eliminates | Source |
|---|---|---|---|
| Manifest | Partition summaries in the manifest list | Manifests | [table.blood](../pkg/scan/table.blood) |
| File | Partition values, column bounds, null counts | Data files and their delete files | [table.blood](../pkg/scan/table.blood) |
| Row group | Footer statistics | Row groups | [unit.blood](../pkg/scan/unit.blood) |
| Page | Column and offset indexes | Pages, as row ranges | [unit.blood](../pkg/scan/unit.blood) |
| Bloom filter | Parquet Bloom filters | Row groups, for equality, `IN`, and small sets of join keys | [bloom.blood](../pkg/scan/bloom.blood) |
| Dictionary | Dictionary pages | Row groups without a matching entry | [dictionary.blood](../pkg/scan/dictionary.blood) |
| Row | Decoded filter columns | Payload pages and values | [exec.blood](../pkg/scan/exec.blood) |

- **Row bitmap as the common coordinate**: Pages of different columns don't align. Page pruning clears rows in one bitmap per row group, and a page is requested only if it covers a live row.
- **Implied predicates**: A predicate that the bounds prove true for a whole row group isn't evaluated, and its column isn't read unless it is projected.
- **Dictionary-first pruning**: For local Parquet row groups whose footer `encoding_stats` prove every data page of a filtered column is dictionary-encoded, the worker checks that column's dictionary page first (from the page cache if resident, else a single read of the dictionary page alone), prioritized by prior pruning success and dictionary size, before reading data pages, neighbouring chunks, or mapping the file ([dictionary.blood](../pkg/scan/dictionary.blood), [sched.blood](../pkg/scan/sched.blood)). Split row-group pieces share decoded dictionaries and verdicts lock-free ([shared_dicts.blood](../pkg/scan/shared_dicts.blood)).
- **Long `IN` and filename pruning**: Large integer `IN` lists build bitmaps with coarse word summaries for file and row-group pruning ([members.blood](../pkg/scan/members.blood)); `IN` lists on `filename` or Hive partition columns prune by hash lookup or binary search and skip per-row checks when unprojected ([table.blood](../pkg/scan/table.blood)).
- **Bloom filters cost a round trip**: They are read only if the expected savings outweigh it.
- **Metadata-only results**: `count(*)`, `count(x)`, some `min`/`max`, and columns constant within a file are answered from metadata. Such aggregates over a whole table become literals before execution, and only the others scan ([file_totals.blood](../pkg/engine/file_totals.blood)). For whole Iceberg tables without deletes, manifest bounds answer `min` and `max` for integers, dates, times, timestamps, and decimals up to 18 digits, matching Iceberg's Java library (a table with wrong bounds is repaired with `repair_table(repair_column_metrics => true)`). Bare `min`/`max` on plain `VARCHAR` columns are answered from Parquet footers when the winning bound is marked exact (inspecting up to 64 candidate files); text expressions, collations, floats, wider decimals, and filtered or deleted scans read the files that can hold the ends.
- **Index access paths**: [Text and vector indexes](search.md) in Puffin files return candidate rows, which enter the scan as another row bitmap, and files without an index are scanned ([search.blood](../pkg/scan/search.blood), [nearest.blood](../pkg/scan/nearest.blood)). Where an index is exact and the column isn't otherwise projected—verified FTS matches (`Found.sure`) or IVF indexes that store vectors inline—the scan satisfies the predicate or distance directly from the index without reading that column from Parquet; for approximate vector queries unlike the data, a second exact-distance round verifies remaining candidates within the k-th bound.

### Scheduling

[sched.blood](../pkg/scan/sched.blood) moves each file through footer, page indexes, and scan units. A scan unit is a row group, or a page-aligned part of a large one, and is the morsel of the execution engine.

```mermaid
stateDiagram-v2
    direction LR
    state "Footer" as F
    state "Page indexes" as I
    state "Filter columns" as A
    state "Payload columns" as B
    state "Decode" as D
    [*] --> F
    F --> I: row groups left
    I --> A: pages left
    A --> B: rows left
    A --> D: everything in one round
    B --> D
    F --> [*]: pruned
    I --> [*]: pruned
    A --> [*]: no rows pass
    D --> [*]
```

- **Footer estimation**: The first read from the end of a file is sized from manifest metadata, so that one request usually covers the footer and page indexes ([foot.blood](../pkg/scan/foot.blood)). Up to 64 footers are read ahead over object storage; on cold local Linux disks, bounded pre-open and `fadvise(WILLNEED)` look ahead up to 32 footers ([footer_ahead.blood](../pkg/scan/footer_ahead.blood)). Page indexes of a column that is only filtered are left out where row group statistics prove the filter.
- **Columns read ahead**: Small tables of a join are scanned first, and the link is mostly idle meanwhile. The columns of a later scan are fetched then, two round trips' worth of any table, and per scan what all connections that the link serves bring in one, but at least 24 times what one brings, of a table that join keys won't spare ([rest_ahead.blood](../pkg/scan/rest_ahead.blood)): across multiple files, the average file spans at least 90% of the join column's range (with at most 1,000 rows per value), or the range covers at least 90% of the rows ([unspared.blood](../pkg/engine/unspared.blood)), unless a ranking of up to 1,024 rows is joined to it. What a joined grouping or left-joined table reads is fetched whole while the last scan of the other side runs, if that side has enough rows for its keys to be in every page ([grouped_ahead.blood](../pkg/engine/grouped_ahead.blood)). Join keys that are known by then rule out files, row groups and pages of what is fetched, and a first scan whose own bytes came with the footers leaves the guess to the next one, which has its keys ([known_keys.blood](../pkg/engine/known_keys.blood)). Of scans that run side by side, the last that has requests of its own starts these reads, so that none leaves before what the current step waits for. They outlive the scan that started them.
- **Request shaping**: A request is at most 8 MiB and is sized from the measured latency and bandwidth. Gaps between ranges are read through only if connections are scarce, up to 1 MiB and about a tenth of the request. Small neighboring units share a request.
- **Admission control**: Fetched but undecoded bytes are bounded by a memory budget. Units whose filters are done have priority for their payload, so that units in progress can always finish.
- **Work splitting and relay stealing**: Large row groups are split at page boundaries, so that the last row group of a scan occupies all workers. Units that run longer than 2 ms despite small byte size (such as high-fanout join probes) yield remaining rows to idle workers ([relay.blood](../pkg/scan/relay.blood)). Unordered `LIMIT` scans schedule files and row groups whose bounds guarantee 100% match first ([limit_order.blood](../pkg/scan/limit_order.blood)).
- **Parallel local planning**: When all files of an unordered scan are local Parquet files and there are fewer files than workers, the worker that opens a file filters row groups by footer bounds first; if more than `max(workers, 3)` survive, it shares the decoded footer and file-wide planning state (`Layout`, small value sets when a column has Bloom filters or dictionary-only chunks, variant `Inside` filters, limit mask, and partition rivals) once, queues guided ranges over the surviving row groups (up to 8 at the start, tapering to 1 toward the tail), and wakes idle workers so unit planning, page-index reads, and decoding run in parallel. Otherwise it falls back to standard unit planning and `cuts_of_few`.
- **Worker wake-ups**: Idle callers and helpers park on separate semaphores in [crew.blood](../pkg/objstore/crew.blood), with wake-up permits bounded to the number of waiting workers so neither polls nor builds surplus wake-ups across scans. Both roles and permit bounds are model-checked in [crew_model_tests.blood](../pkg/objstore/crew_model_tests.blood).
- **Verification**: The scheduler is checked by a state-exploring model test for deadlocks and lost units ([sched_model_tests.blood](../pkg/scan/sched_model_tests.blood)).

### Late materialization

For each unit the scheduler chooses between one round of requests (all columns) and two (filter columns, then the payload pages that contain surviving rows):

- **Decision**: Two rounds pay off if the time to transfer the skipped payload bytes exceeds the extra latency, which concurrent units share. Latency and bandwidth are measured. Skipped bytes are estimated from selectivity and page layout, then from the units already finished, whether they took one round or two. Until enough have finished, bytes that other scans of the same step have under way shorten the extra latency, as they use the link during it. If they do and the filter columns were already read ahead, the payload waits for these.
- **Within a unit**: Rows are processed in batches of up to 4,096 with a selection bitmap. Filter columns are decoded in order of measured cost and selectivity, which is re-evaluated during the scan ([order.blood](../pkg/scan/order.blood)). Numeric range filters expected to pass at least a quarter of the rows, as well as filters on columns at least 4x larger than a selective point/`IN`/join-key filter column, are deferred to a later pass ([unit.blood](../pkg/scan/unit.blood)).
- **Filters from above**: Join probes and other conditions that need only some of the columns can reject rows before the others are fetched or decoded. The operators do this through the `screen` method of the `Sink` trait ([spec.blood](../pkg/scan/spec.blood)). A screen over several text columns looks twice: conditions that few rows are likely to meet, such as `LIKE`, run first, and the columns that only the others read, such as `NOT LIKE` and `<>`, are decoded for the rows that are left. A worker stops applying a costly screen (such as a join probe) or two-pass text screen when more than a quarter of 65,536 rows survive.

`--payload early` and `--payload late` override the choice. The `early` and `late` counters of `--stats` show it.

### Delete handling

| Delete type | Representation | Applied |
|---|---|---|
| Position delete files (v2) | Roaring bitmap per data file | Before column data is requested |
| Deletion vectors (v3) | Roaring bitmap, decoded from Puffin | Before column data is requested |
| Equality delete files | Hash set per column set and partition, with sequence numbers | After the filters, on the surviving rows |

- **Positional deletes** clear bits of the row bitmap used for page pruning, so a page whose rows are all deleted is never fetched. Delete files and data-file footers are read in the same round trip.
- **Equality deletes** of all files with the same columns merge into one set that keeps the newest sequence number per key, so a row costs one lookup regardless of the number of delete files. A bitmap or Bloom filter in front of the set rejects most rows, and row groups outside its key range skip the check. Sets are kept between queries, with which rows of each data file they were asked about and which of those are deleted, so that a repeated query reads no key columns. After a commit, rows that were looked up before are looked up only among the keys added since, a small set with its own strings ([newer.blood](../pkg/scan/newer.blood), [marks.blood](../pkg/keyset/marks.blood), [keyset.blood](../pkg/keyset/keyset.blood), [keyed.blood](../pkg/scan/keyed.blood)).

### File formats

[pkg/parquet](../pkg/parquet) decodes Parquet directly into column vectors (including Parquet Modular Encryption `AES-GCM-V1` for DuckLake in [crypto.blood](../pkg/parquet/crypto.blood)). ORC stripes, Avro blocks, and CSV and JSON splits are transcoded into in-memory Parquet pages and then take the same path ([orc.blood](../pkg/scan/orc.blood), [avro.blood](../pkg/scan/avro.blood), [csv.blood](../pkg/scan/csv.blood), [json.blood](../pkg/scan/json.blood)); XML documents and Excel workbooks (`.xlsx`) convert to canonical NDJSON and enter the same JSON-to-Parquet path ([xml.blood](../pkg/scan/xml.blood), [pkg/xlsx](../pkg/xlsx)). Simple filters on CSV text columns are tested on the bytes of the file, and a row that fails isn't converted. ORC statistics map to row-group statistics. Native [extension](extensions.md) row sources (`IB_ROW_SOURCE`) do not transcode to Parquet pages: [pkg/scan/row_source.blood](../pkg/scan/row_source.blood) drives their multi-worker `step_scan`/`next_read` I/O directly, interning Arrow/flat-batch string dictionaries without copying and pushing down projections, filters, `LIMIT`, and `ORDER BY ... LIMIT`. Standalone files are modeled as a table with one snapshot, pinned by ETag, version, or local `fstat`, with weak-ETag/`Last-Modified`/`Content-Length` replacement checks ([plain.blood](../pkg/scan/plain.blood), [seen.blood](../pkg/objstore/seen.blood), [local_version.blood](../pkg/objstore/local_version.blood)).

## Object store client

### Event loops

Every worker that issues requests owns a non-blocking event loop with its own sockets, TLS sessions, and HTTP/1.1 state ([net.blood](../pkg/objstore/net.blood)). Responses are decrypted on the core that decodes them, without a shared I/O thread or a lock per read, and every `206` response's `Content-Range` is verified against the requested slice ([content_range.blood](../pkg/objstore/content_range.blood)). A scan starts with 4 requesting workers and grows to at most 16 while receiving saturates them; the other workers only decode ([crew.blood](../pkg/objstore/crew.blood)).

### Request concurrency

[gate.blood](../pkg/objstore/gate.blood) searches for the knee of the throughput curve, following Polars' controller:

- **Search**: The limit starts at 32 connections and at up to 96 where a round trip takes over 40 ms. It rises while throughput rises with it. A higher limit that lowers throughput is reverted, and the result is probed again every 3 to 60 s.
- **Latency-bound phases**: While requests mostly wait for the first byte, the limit doubles every round trip.
- **Weights**: A request counts in proportion to its size, up to one connection at 1 MiB. Requests up to 64 KiB are exempt, so footers and page indexes never queue behind column data.
- **Ceiling and cross-engine sharing**: 256 connections per process; in `iceblood serve`, engines coordinate through a shared-memory gate with max-min fair concurrency sharing ([hub.blood](../pkg/objstore/hub.blood)), and a token-bucket rate pacer activates when a store throttles requests ([pacer.blood](../pkg/objstore/pacer.blood)).

### Tail latency

| Mechanism | Condition | Source |
|---|---|---|
| Hedged requests | No first byte well after the usual latency; limited to about 5% of requests | [net.blood](../pkg/objstore/net.blood) |
| Late binding | A request uses whichever connection is ready first, not the one dialed for it | [late.blood](../pkg/objstore/late.blood) |
| Connection racing | TCP or TLS setup takes much longer than usual | [race.blood](../pkg/objstore/race.blood) |
| Range fan-out | A long range is split over idle connections, in pieces of at least 512 KiB, unless the link is full or enough bytes are on their way | [fanout.blood](../pkg/objstore/fanout.blood) |
| Connection lending | One loop has a backlog of small reads while others are idle. With more than 40 ms to a first byte, long reads too, unless the link is full or enough bytes are on their way | [borrow.blood](../pkg/objstore/borrow.blood) |
| Shorter requests | Fewer units wait than there are unused connections: a unit's columns are cut to spread over them, down to 512 KiB or a quarter of what a connection brings in a round trip | [cuts.blood](../pkg/scan/cuts.blood) |

### Caches

| Cache | Contents | Replacement | Default |
|---|---|---|---|
| Block cache ([cache.blood](../pkg/objstore/cache.blood)) | Byte ranges as fetched | Segmented LRU: ranges read once are evicted first | 25% of RAM, shared with pages |
| Page cache ([pages.blood](../pkg/pages/pages.blood)) | Decompressed Parquet pages across 32 hash-sharded segments under one global byte limit and shared byte clock, admitted on the second decompression. Up to 262,144 pages asked for before are remembered in a 4-way set-associative table | By the bytes asked for between two requests of a page (after LIRS), evicting across segments when full | Within the block cache's budget |
| Shared pages ([shared_pages.blood](../pkg/objstore/shared_pages.blood)) | Pages of 64 KiB and more that the page cache of a server's engine admitted and that another engine also asked for within 60 s, in shared memory (with `mmap`s retained across queries in [kept_maps.blood](../pkg/objstore/kept_maps.blood)) | No replacement while in use; evicted before byte ranges and after 60 s without a read | Within the block cache's budget |
| Join build cache ([join_cache.blood](../pkg/engine/join_cache.blood)) | Immutable hash-join build tables and equijoin indexes keyed by snapshot and deterministic build subplan (bypassed in transactions, secure views, and spilled builds; `--without join-cache`) | Evicted when exceeding budget | 64 MiB per catalog pool |
| Metadata | Table metadata, manifests, footers, equality-delete sets | See [Table metadata](#table-metadata) | On |
| Disk cache ([disk.blood](../pkg/objstore/disk.blood)) | Byte ranges, checksummed (with cross-process in-flight deduplication; in-process dedup in [beside.blood](../pkg/objstore/beside.blood)) | Ranges read once are evicted first; bypassed while the store is faster | Off |

Cached file contents aren't revalidated, because Iceberg files are immutable. Entries read through different catalogs are kept apart ([claims.blood](../pkg/objstore/claims.blood)). Query results aren't cached.

## Execution

### Pipelines and workers

A pipeline is a source (`Scan`, `Table`, `Missed` unmatched build rows, `One`, streaming `Remote` over an attached server, transactional Arrow IPC `Upload`, or native `Extension` table cursor), a list of steps (filter, compute, join probe, unnest, or lateral `Apply` for extension cursors), and a finish (`Collect`, `Heap`, `Aggregate`, `Top`, or `CountBuckets`; full sorts run post-pipeline via [sort.blood](../pkg/exec/sort.blood) unless bypassed by `OrderedEmit`) ([pipeline.blood](../pkg/exec/pipeline.blood), [remote.blood](../pkg/exec/remote.blood), [upload.blood](../pkg/exec/upload.blood)).

- **Parallelism**: Morsel-driven. Workers pull scan units, ranges of 65,536 rows of an in-memory table, uploaded Arrow IPC part files (`Source.Upload`), or parallel HTTP/Arrow IPC streams from `Source.Remote` (each worker decoding one batch at a time with wire string dictionaries intact and applying TCP backpressure) and run the whole pipeline on them (`Source.Extension` runs cursor chunks single-threaded). Independent remote fragments execute concurrently via `run_remotes`, while fragments sharing a `(server, transaction)` serialize. Registers, dictionaries, and aggregation state are private to a worker and merged at the end of the pipeline ([run.blood](../pkg/exec/run.blood)).
- **No exchange operators**: Rows aren't repartitioned between workers during a pipeline. Partitioning happens in the merge and when spilling.
- **Interpreter**: Each pipeline is compiled to straight-line instructions over registers, where a register is one column of the batch ([program.blood](../pkg/exec/program.blood), [worker.blood](../pkg/exec/worker.blood)). There is no JIT.
- **Native extensions**: Dynamically loaded extension libraries ([pkg/extension](../pkg/extension), [extensions.md](extensions.md)) plug into execution as scalar calls, grouped aggregates ([extension_groups.blood](../pkg/exec/extension_groups.blood)), `FROM` and lateral table cursors ([extension_tables.blood](../pkg/exec/extension_tables.blood)), and multi-worker scan row sources.
- **Decompression by idle workers**: A row group with one large page per column can't be split by rows, so idle workers decompress its columns ahead of the decoder ([ahead.blood](../pkg/scan/ahead.blood)).

### Vectors and dictionaries

- **Layout**: Up to 4,096 values of 64 bits, whatever the type, with a validity bitmap. Wider types such as large decimals add a second word, only where values need it ([vector.blood](../pkg/exec/vector.blood), [wide.blood](../pkg/exec/wide.blood)).
- **Strings**: A string value is an ID into the worker's dictionary for that column ([strings.blood](../pkg/parquet/strings.blood)). Grouping, joining, and comparing for equality work on integers. Dictionaries are unified when worker states merge.
- **Dictionary evaluation**: Predicates on dictionary-encoded columns are evaluated once per dictionary entry and applied to the codes. Functions of one string column cache their result per string. Ranges of text, such as what `x <> ''` leaves, are tested by the scan before codes become IDs ([dictionary.blood](../pkg/scan/dictionary.blood)).
- **Nested types**: Lists, structs, and maps use child vectors, and a scan reads only the referenced fields ([slots.blood](../pkg/exec/slots.blood), [apart.blood](../pkg/scan/apart.blood)). Shredded `VARIANT` fields are pruned like ordinary columns ([variant.blood](../pkg/scan/variant.blood)).

### Joins

The build side is an index from key to rows. Its structure depends on the keys:

| Index | Condition | Source |
|---|---|---|
| Direct array | Keys pack into a small range | [groups.blood](../pkg/exec/groups.blood) |
| Bitmap with rank counts | The range is too sparse for an array but fits a bitmap | [ranks.blood](../pkg/exec/ranks.blood) |
| Open-addressing hash table | All other keys, packed into one word where possible | [groups.blood](../pkg/exec/groups.blood) |

- **Parallel build**: From 65,536 rows, the build is partitioned so that each worker writes a disjoint part, without atomics ([build.blood](../pkg/exec/build.blood)).
- **Join types**: Inner, left, right, full, semi, anti, and mark joins; semi, anti, mark, and left joins can build on either side ([turned.blood](../pkg/engine/turned.blood)).
- **Inequality, range, and `ASOF` joins**: Build rows are sorted within each equality key. Binary search finds the candidates on the first inequality, and a 16-ary max tree skips blocks on the second. The probe side is neither sorted nor materialized ([spans.blood](../pkg/exec/spans.blood)).
- **`OR` of equalities**: One index per branch, with matches merged per probe row ([forks.blood](../pkg/exec/forks.blood)).
- **Residual hoisting and `OR` short-circuiting**: Maximal build-only subexpressions are hoisted into small builds (`<= 65,536` rows, or `<= 16,384` for text/nested) when probe-to-build fanout and expression cost justify the extra column (speculatively under `try` when potentially failing), and maximal probe-only subexpressions once per probe row before pairing while keeping per-row error bits deferred until gathered ([lower.blood](../pkg/engine/lower.blood), [program.blood](../pkg/exec/program.blood)). Semi, anti, and mark joins with top-level `OR` residuals evaluate arms sequentially, compacting matched probe rows between arms and keeping candidate rounds small while matches terminate early ([witness.blood](../pkg/exec/witness.blood)). Uncollated `substr(s, start[, len])` equality/inequality/`IS NOT DISTINCT FROM` comparisons evaluate in place without materializing substrings into a string table ([worker.blood](../pkg/exec/worker.blood)).

### Aggregation, sorting, and windows

- **Aggregation**: Each worker aggregates into its own table. For dense single-column integer/date/decimal/time count-only groupings and `DISTINCT`, workers count into private `u8` arrays with overflow side-lists and settle pages in parallel without locks ([direct_counts.blood](../pkg/exec/direct_counts.blood)). From 32,768 groups, the general merge is partitioned and runs in parallel ([merge.blood](../pkg/exec/merge.blood)); smaller merges stay on the calling thread, size the merge hash table and count-bin pruning ([count_bins.blood](../pkg/exec/count_bins.blood)) to the group count, and skip unnecessary string-dictionary hash indices during unite ([unite.blood](../pkg/parquet/unite.blood)). A grouping that alone reads the groups of another one takes them from those partitions ([pieces.blood](../pkg/exec/pieces.blood)). `count(DISTINCT)` deduplicates in one partitioned table shared by all workers. For `ROLLUP` and `CUBE`, coarser grouping sets are computed from finer ones ([distinct.blood](../pkg/exec/distinct.blood), [levels.blood](../pkg/exec/levels.blood)).
- **Quantiles by group**, `max(x, n)` and `min(x, n)`: Tables keep (group, value) pairs beside the other states. The merge scatters them by group and selects ranks in place ([kept_values.blood](../pkg/exec/kept_values.blood)). For `max(x, n)` and `min(x, n)` alone, values that can't be among a group's `n` are dropped on the way ([outer_values.blood](../pkg/exec/outer_values.blood)). Over half the memory limit, rows are sorted by group instead.
- **Approximate aggregates**: HyperLogLog with 4,096 registers and KLL quantile sketches ([sketch.blood](../pkg/exec/sketch.blood)).
- **Sort**: On normalized key words. Texts whose places after a shared start take few characters each, such as ids and dates, become order-preserving 63-bit codes and need no string comparison ([text_codes.blood](../pkg/exec/text_codes.blood)); others are ranked first ([text_order.blood](../pkg/exec/text_order.blood)). Small limits use a heap per worker; large ones derive a cutoff from a histogram of the keys and discard rows beyond it ([sort.blood](../pkg/exec/sort.blood), [cutoff.blood](../pkg/exec/cutoff.blood)).
- **Windows**: Partitions are evaluated in parallel, and sliding frames incrementally ([window.blood](../pkg/exec/window.blood), [sliding.blood](../pkg/exec/sliding.blood)). Quantiles pick the k-th rank of a frame from a wavelet matrix, and `mode` and `list(DISTINCT)` keep value counts from row to row ([frame_values.blood](../pkg/exec/frame_values.blood)). A partition larger than memory is split into ranges of its first sort key, evaluated one after the other with counts, sums and the last few values carried over ([window_ranges.blood](../pkg/exec/window_ranges.blood)). Without `PARTITION BY`, workers partition their runs by that key as they spill, as for a sort, and columns that nothing reads afterwards are dropped with each range. Over wide rows, a chain of windows runs on a narrow view, so spilled rows are written once and neither partitioned nor rewritten ([narrow.blood](../pkg/exec/narrow.blood)). `MATCH_RECOGNIZE` is an operator of its own ([match.blood](../pkg/exec/match.blood)).

## Memory and spilling

Two mechanisms enforce `--memory`:

- **Accounting**: Operators count their tables, hash tables, and strings, and spill when they exceed their budget.
- **Governor**: Accounting misses read buffers, decoded pages, and allocator overhead. A task samples the private memory of the process every 10 ms. Near the limit it shrinks the caches, returns freed memory to the system, and then makes workers spill early. They also do while less than a tenth of the memory of the machine or cgroup is available (Linux) and the query holds more than 256 MB beside the cache ([govern.blood](../pkg/objstore/govern.blood)).

| Operator | Under memory pressure | Source |
|---|---|---|
| Aggregation | Partial groups are flushed into 64 hash partitions, merged one at a time. Top-N groupings may first fill `3/4 * (limit - held - read_room)` across workers, where `read_room = min(workers * 256 MiB, limit / 8)` | [spill.blood](../pkg/exec/spill.blood) |
| Hash join | Both sides are partitioned; partitions that fit stay in memory and are probed directly (hybrid hash join). Probe rows with a null key match nothing and skip the partitioning, straight to any unordered non-streaming outlet (`COPY` or unordered `INSERT`). Oversized ones are repartitioned, up to 4 levels | [apart.blood](../pkg/exec/apart.blood), [beside.blood](../pkg/exec/beside.blood) |
| Sort | Runs are clustered by the first sort key and merged by key range | [sort_runs.blood](../pkg/exec/sort_runs.blood) |
| Scan | Fewer units are admitted | [sched.blood](../pkg/scan/sched.blood) |

Spilled rows, partial groups and merged groups are encoded in chunks of up to 65,536 rows and stay in memory in that form while there is room, so partitioning doesn't imply disk I/O ([held.blood](../pkg/exec/held.blood)). Once a pipeline that partitions its rows spills, each worker flushes every 262,144 rows and reuses the buffers. Text that goes to a file is compressed with LZ4 where that saves at least a third and the files are written slower than 500 MB/s by a worker, as each measures ([packed_texts.blood](../pkg/exec/packed_texts.blood)). Groups go out in partitions whose strings are copied in the order of the worker's table, not of the partitions, which avoids a cache miss for each. [Memory](performance.md#memory) lists the thresholds and the operators that can't spill.

## Writes and commits

```mermaid
sequenceDiagram
    participant W as Workers
    participant S as Object store
    participant L as pkg/ledger
    participant C as Catalog
    W->>S: Data files and deletes, while the query runs
    W->>L: File metadata and column bounds
    L->>S: Manifests and manifest list
    L->>C: Commit, requires the base snapshot
    alt Another writer committed first
        C-->>L: Conflict
        L->>C: Load the new snapshots
        L->>L: Validate against the new snapshots
        L->>S: New manifest list
        L->>C: Commit again
    end
    C-->>L: Committed
```

- **Streaming writes**: Each worker encodes a row group as soon as it has gathered one and streams it out as a multipart upload, so memory use doesn't grow with the result; rows that a window or join left on disk are read back and encoded by all workers too ([outlet.blood](../pkg/exec/outlet.blood), [sink.blood](../pkg/engine/sink.blood), [pkg/pqwrite](../pkg/pqwrite)). Large inserts write up to 8 files at once: of a partitioned table each task takes some of the partitions, and rows in an order are cut into stretches of a file each ([sinks.blood](../pkg/engine/sinks.blood)).
- **Source order**: Writes into unpartitioned tables keep the order of their source unless `preserve_insertion_order` is `false`. Workers tag rows with their place in the source and encode full row groups without waiting for earlier ones; the footer lists them in source order. Rows that don't fill a row group wait until nothing can come between them and their neighbors, then join these. Past a [memory bound](performance.md#memory), the largest are encoded as row groups of their own ([line_up.blood](../pkg/exec/line_up.blood)).
- **Row-level changes**: `UPDATE`, `DELETE`, and `MERGE` are merge-on-read. The statement runs as a query that yields row positions and new values. Positions are written as position delete files in v2 tables and deletion vectors in v3; files without remaining rows are dropped. iceblood reads equality deletes but doesn't write them ([amend.blood](../pkg/engine/amend.blood), [erase.blood](../pkg/engine/erase.blood)).
- **`INSERT OVERWRITE`**: One snapshot drops the files of the table, or in dynamic mode those of the partitions that receive rows, and adds the new ones. A conflict runs the statement again ([overwrite.blood](../pkg/engine/overwrite.blood)).
- **Constraints and upserts**: `NOT NULL`, `CHECK`, `PRIMARY KEY`, `UNIQUE`, and expression `CREATE UNIQUE INDEX` rules are persisted in Iceberg table properties and enforced on iceblood writes—`CHECK` per row and key uniqueness post-write inside a transaction with optimistic retry on concurrent conflicts ([constraints.blood](../pkg/engine/constraints.blood), [computed_keys.blood](../pkg/engine/computed_keys.blood)). `ON CONFLICT`, `INSERT OR IGNORE`, and `INSERT OR REPLACE` lower to deduplicated inserts or `MERGE` ([upsert.blood](../pkg/engine/upsert.blood)).
- **Triggers**: `CREATE TRIGGER` stores `BEFORE`/`AFTER` statement and set-wise `AFTER` row triggers (with `REFERENCING OLD/NEW TABLE` transition tables and a recursion cap of 32) in table properties; triggered writes execute inside a transaction ([triggers.blood](../pkg/engine/triggers.blood)).
- **Materialized views and IVM**: `REFRESH MATERIALIZED VIEW` classifies plans into incremental group-merge, group-recompute, or row-delta maintenance and applies snapshot deltas against the backing `storage-table`, honoring `write.delete.mode` / `write.update.mode = 'copy-on-write'` when configured ([matview_refresh.blood](../pkg/engine/matview_refresh.blood), [ivm_classify.blood](../pkg/engine/ivm_classify.blood), [ivm_apply.blood](../pkg/engine/ivm_apply.blood)).
- **Optimistic concurrency**: Appends are rebased onto the new snapshot. Row-level changes are validated by the rules of Iceberg's `RowDelta`, under snapshot or serializable isolation. Without a conflict only manifests are rewritten; otherwise the statement runs again ([concurrent.blood](../pkg/ledger/concurrent.blood)).
- **Concurrent deletes in one file**: If two writers deleted different rows of the same file, their deletes are merged instead of running the statement again ([joined.blood](../pkg/engine/joined.blood)).
- **Lost responses**: If the outcome of a commit is unknown, it is determined from the table's metadata. Files are removed only if the commit certainly failed, and a 409 alone doesn't prove that: the request may have been delivered twice. If the snapshot that took the sequence number has expired, the older files of the `metadata-log` tell whose it was. A model test covers the orderings of requests, other writers, and expiry ([settle.blood](../pkg/ledger/settle.blood), [commit_model_tests.blood](../pkg/ledger/commit_model_tests.blood)).
- **Transactions**: Statements stack their snapshots locally and `COMMIT` sends one request, for several tables if the catalog supports it ([turn.blood](../pkg/engine/turn.blood), [held.blood](../pkg/ledger/held.blood)). See [Transactions](tables.md#transactions).
- **DuckLake writes and transactions**: Attached DuckLake catalogs backed by SQLite (via a pure-Blood SQLite 3 B-tree writer in [sqlite_write.blood](../pkg/ducklake/sqlite_write.blood)), PostgreSQL, or MySQL/MariaDB support DDL, `INSERT`/`UPDATE`/`DELETE`/`MERGE`/`TRUNCATE`, encrypted Parquet data files, position deletes, inlined-row expiration, and multi-statement snapshot transactions with conflict detection over schema changes, data/delete files, and inlined-row versions ([write.blood](../pkg/ducklake/write.blood), [transaction.blood](../pkg/ducklake/transaction.blood), [ducklake_write.blood](../pkg/engine/ducklake_write.blood), [ducklake_turn.blood](../pkg/engine/ducklake_turn.blood)).
- **Tables without a catalog**: A commit creates the next `vN.metadata.json` only if it doesn't exist, by a conditional `PUT` in object stores and a hard link on local disks ([put.blood](../pkg/objstore/put.blood)). On a local disk `CREATE`, `DROP`, and `RENAME TO` lock the schema's directory exclusively for the last look at what is there and the one step that changes it; commits hold that lock shared for the same. Rows are written and dropped files removed without it. `RENAME TO` and `DROP` then lock the table's own directory, too, as it is the schema of tables inside ([renamed.blood](../pkg/objstore/renamed.blood), [gone.blood](../pkg/ledger/gone.blood), [rename.blood](../pkg/ledger/rename.blood)).
- **Sequences**: A stored sequence is an empty table whose properties hold the last value. A statement takes numbers in memory and advances the sequence with one compare-and-swap commit before its own effects are visible ([numbers.blood](../pkg/ledger/numbers.blood)).
- **Maintenance**: Compaction (binpack, sort, and space-filling curves), manifest rewriting, snapshot expiry, and orphan removal run through the same engine and commit path ([recast.blood](../pkg/engine/recast.blood), [expire.blood](../pkg/ledger/expire.blood), [orphans.blood](../pkg/ledger/orphans.blood)).

## Server

```mermaid
flowchart LR
    Clients["HTTP, ADBC, PostgreSQL,<br/>Flight SQL and MCP clients"] --> Front["Front process<br/>authentication, admission, routing"]
    Front --> E1["Engine process"]
    Front --> E2["Engine process"]
    Front --> E3["Engine process<br/>pinned to a transaction"]
    E1 <--> Shm[("Shared cache<br/>/dev/shm, Linux")]
    E2 <--> Shm
    E3 <--> Shm
```

- **Process isolation**: `iceblood serve` runs each query in an engine subprocess, so a crash or an out-of-memory failure ends that query and not the server. An engine runs one query at a time and listens only on loopback, with a secret of its own ([fleet.blood](../pkg/server/fleet.blood)).
- **Protocols and authentication**: Alongside the HTTP Arrow IPC API, the front process serves [PostgreSQL wire](postgresql.md) (`--pg-listen`, [pg.blood](../pkg/server/pg.blood)), [Arrow Flight SQL](flight.md) over HTTP/2 (`--flight-listen`, [flight.blood](../pkg/server/flight.blood)), and [MCP](mcp.md) (`/mcp` and `iceblood mcp` over stdio, [agent.blood](../pkg/server/agent.blood)). `--auth-config` enforces OIDC, API key, SCRAM-SHA-256, and capability-token authentication plus scopes and per-table access rules across all interfaces ([auth_http.blood](../pkg/server/auth_http.blood), [pkg/auth](../pkg/auth)), passing the authenticated principal and policy to engine subprocesses.
- **Routing**: The front process prefers the idle engine with the largest cache share, then the one used most recently. A query that isn't known to be long goes to an engine of low priority (below) only if no other can start. Spare engines beyond `--queries` exit after 60 s idle.
- **Turns**: At most `--queries` run at once, and the others wait. A free turn goes to the client with the fewest, then to the one whose turns took the least time, then to the oldest query. A waiting query holds no thread: its connection stays with the poller, which also notices a client that leaves, until a query that ends passes its turn on ([line.blood](../pkg/server/line.blood)).
- **Trials**: While all turns are taken, each waiting query runs once on one of `--trials` spare turns, for at most 500 ms and with the smallest memory grant, so a short query passes long ones. The engine stops it after that (`Limits.trial`), and the front process puts it back at its place in the line. The line knows long queries by a hash of their text without constants and doesn't try them, nor those that wait already when the first of their kind fails its trial. A credit that grows with time limits failed trials.
- **Quick queries**: A query whose text took at most 500 ms the last time gets one of further turns—`min(--queries, clamp(cores, 4, 16))` (disabled when `--trials 0`)—while the usual ones are taken, without a credit. The time limit is that of a trial.
- **Priority**: Threads get equal shares of the cores from the operating system, so eight long queries would leave a short one a few percent. The front process sets the threads of an engine whose query has run for 500 ms to nice 5 when quick queries arrive beside it ([priority.blood](../pkg/server/priority.blood)). Only a process with `CAP_SYS_NICE` can take that back; other engines stay low, run long queries from then on, and are reaped when idle only if they are spares beyond `--queries`. Not on Windows.
- **Shares**: With each query the front process grants its engine a part of `--cache-memory`, the part of `--total-memory` that came with its turn, and tells it how many queries run, which scales the query's worker count unless `--workers` is fixed ([fleet.blood](../pkg/server/fleet.blood)). Engines report what a query needed: peak private memory minus cached bytes, plus what it spilled ([answer.blood](../pkg/server/answer.blood)). [line.blood](../pkg/server/line.blood) records that for 1,024 texts that ran past 500 ms (or `2x` on a memory error) and has a matching query wait for 1.25x the recorded need (up to half of divided memory), granting more when spare memory is available. On Linux, [broker.blood](../pkg/server/broker.blood) changes it while the query runs, by the private memory of all engines: operators plan with the most that the query may come to have, and the engine's governor holds the process to its aim (`Pool.aim_at`), near which it evicts and has workers spill. Aims rise for the oldest first and fall for the youngest first.
- **Memory guard**: On Linux the front process compares what the machine or its cgroup has left with what queries may still take, and has the line hand out less, ends idle engines or a query before the kernel ends a process ([guard.blood](../pkg/server/guard.blood)).
- **Connections**: One poller waits on all idle connections and those of waiting queries, and a worker takes over once a request arrives ([serve.blood](../pkg/server/serve.blood)). A connection that waits gives back its empty buffers, and TCP keepalive finds clients that vanished ([peer.blood](../pkg/server/peer.blood)). At the limit on connections it stops accepting, unless one has been silent for a second, and workers close each connection after its answer, so the backlog moves in order of arrival. Each worker waits on a channel of its own, and the one that became idle last is called, so a request wakes one thread ([crew.blood](../pkg/server/crew.blood)). Workers start when none is idle, and how many may wait for slow clients follows the threads that the process may start ([threads.blood](../pkg/server/threads.blood)).
- **Shared cache**: On Linux, engines share fetched blocks and large decompressed pages through `/dev/shm` ([shared.blood](../pkg/server/shared.blood)). Each file counts for the memory pages that it and its inode take. An engine keeps at most 64 MiB of footer cache in its own heap beside that. The front process raises its limit by what running queries leave of `--total-memory`, and lowers it when they need more ([loan.blood](../pkg/objstore/loan.blood), [lending.blood](../pkg/server/lending.blood)).
- **Transactions and uploads**: A transaction is pinned to one engine. Its outcome is kept in the front process, so a client that loses the response to `COMMIT` can ask again ([transactions.blood](../pkg/server/transactions.blood)). Transactional Arrow IPC uploads (`/v1/upload`) stage part files under per-caller and server byte budgets ([uploads.blood](../pkg/server/uploads.blood)).
- **Query coalescing**: Identical concurrent read queries can share one in-flight execution without caching results after completion ([twins.blood](../pkg/server/twins.blood)).
- **Results**: Arrow record batches over one or several HTTP streams ([pkg/results](../pkg/results), [HTTP protocol](protocol.md)). The [ADBC driver](server.md) uses the same client for remote servers (and can also run in-process or spawn a child server locally).
- **Streamed results**: Workers encode their rows as record batches while the query runs and hand them to the streams round-robin ([flow.blood](../pkg/exec/flow.blood)), with at most 64 MiB waiting in memory. The schema goes out before any row, so this needs output types that no value can outgrow, which interval arithmetic over column types and filters proves, rows without an order, and no numbers from a stored sequence, as a conflict on it restarts the query ([streamed.blood](../pkg/engine/streamed.blood)). Batches of a speculative execution are held back until the catalog has confirmed the snapshot. Any other result is sent once the query is done, from spill files in pieces if it didn't fit in memory ([pour.blood](../pkg/results/pour.blood)). Results of fewer rows than a batch per worker take that path too, and their row count is known.
- **Slow readers**: Once clients have held up a query for 1 s in all, its waiting batches move to a file, so that it can finish and give back its engine, memory and turn. The front process asks the engine whether it is done ([flowing.blood](../pkg/server/flowing.blood)). An engine writes such a file only while the disk has more free than half of what it had at the server's start, checked via `statvfs` (`GetDiskFreeSpaceExA` on Windows) before each write, so engines need no common count. A query that is held up without room is ended when others wait for its turn. A query stops when all its readers have left.

## Current limitations

- **Single node by default**: A query runs in one process. [Distributed execution](distributed.md) is experimental and off unless workers are named.
- **No code generation**: Expressions and pipelines are interpreted over vectors.
- **No result cache**: Repeated queries reuse metadata, blocks, pages, and immutable join build tables, not query results.
- **HTTP/1.1 for object stores and the HTTP API**: Concurrency comes from connections, not multiplexing. Only the [Flight SQL](flight.md) port speaks HTTP/2.
- **Operators that can't spill**: Non-equi joins, NULL-aware `IN` anti-joins, `list()`, `string_agg()`, and extension aggregates without `GROUP BY`, exact quantiles, and window calls that need a whole partition at hand ([window_ranges.blood](../pkg/exec/window_ranges.blood) and [window_carries.blood](../pkg/exec/window_carries.blood) list those that don't).
- **No copy-on-write DML or equality-delete writes**: `UPDATE`, `DELETE`, and `MERGE` are always merge-on-read with positional deletes; `write.delete.mode`, `write.update.mode`, and `write.merge.mode` have no effect on regular DML (incremental materialized view refresh honors `write.delete.mode` / `write.update.mode = 'copy-on-write'`).
- **WebAssembly**: The [browser build](webassembly.md) is single-threaded and read-only.

Unsupported SQL and file-format features are listed in the [README](../README.md#current-limitations).

## Package map

### Applications

| Package | Responsibility |
|---|---|
| `apps/iceblood` | Main CLI binary (`iceblood`, `serve`, `mcp`, `tables`, `fetch`, `notebook`, `pipe`, `login`, `auth`, internal `adbc-child`) |
| `python`, `node` | Python and Node.js packages: run `iceblood pipe` as a subprocess and read Arrow from it ([protocol](pipe.md)) |
| `dbt` | The `dbt-iceblood` adapter, over the Python package (see [dbt](dbt.md)) |
| `pkg/shell` | Interactive shell: line editor, completion, dot commands, and output formats |
| `apps/web` | WebAssembly module and its JavaScript host for browsers (see [WebAssembly](webassembly.md)) |
| `wasm` | The `iceblood-wasm` npm package around that module |
| `apps/notebook`, `pkg/notebook` | The notebook's window, also for browsers (`web/`); its file format, text editing, and the messages between window and engine |
| `apps/site` | Generator of the documentation site, from `docs/` |

### SQL and execution

| Package | Responsibility |
|---|---|
| `pkg/sql` | SQL lexer, parser, AST, and session statement parser |
| `pkg/engine` | Binder, optimizer, adaptive join driver, session/catalog manager, file planners (`read_parquet`/`read_csv`/`read_json`/`read_xlsx`/`read_xml`), remote/ADBC routing, constraints, triggers, IVM, and extensions |
| `pkg/exec` | Vectorized expression evaluator, joins, aggregations, sorts, windows, `MATCH_RECOGNIZE`, streamed results, remote/extension operators, statistics, sketches, and spill operators |
| `pkg/extension` | Trusted native extension loader, ABI validation, and scalar/aggregate/table/row-source dispatch (C header in [include/iceblood_extension.h](../include/iceblood_extension.h)) |
| `pkg/extsdk` | Blood SDK and bindings for authoring native iceblood extensions |
| `extensions/blood_example` | Example native extension written in Blood against `pkg/extsdk` |
| `pkg/regex` | RE2-compatible regular expression engine |
| `pkg/reals` | Correctly rounded transcendental math lookup tables and kernels |
| `pkg/sequence` | Counters behind `CREATE SEQUENCE` and `NEXTVAL` (pure, no I/O) |
| `pkg/collation` | Unicode collation algorithm and the tables of CLDR, for `COLLATE de` |
| `pkg/zone` | IANA time zone rules built into the binary, for `AT TIME ZONE` |
| `pkg/time` | IANA time zone rules (from the Blood repository; used by ORC file time zones) |

### Scan and file formats

| Package | Responsibility |
|---|---|
| `pkg/scan` | Table/file/row-source scan planner and executor: pruning, delete application, prefetching, late materialization, 4,096-row batches |
| `pkg/rowsource`, `pkg/rowsource/mock` | Internal Blood interface for row-producing table sources, and an in-memory mock for scan and engine tests |
| `pkg/keyset` | Hash sets of equality-delete keys with sequence numbers, kept between queries |
| `pkg/pages` | Decompressed Parquet page cache, and pages that idle workers decompress ahead of a unit's decoder |
| `pkg/pgclient` | PostgreSQL client: wire protocol 3.0, TLS, and SCRAM-SHA-256 login, for catalogs kept in a PostgreSQL database |
| `pkg/mysqlclient` | MySQL 4.1+ wire protocol client with TLS, for DuckLake catalogs stored in MySQL or MariaDB |
| `pkg/parquet` | Parquet decoder: footers, page indexes, Bloom filters, value encodings, and `AES-GCM-V1` modular encryption |
| `pkg/pqwrite` | Parquet encoder: levels, adaptive encodings/dictionaries, page indexes, column bounds (pure, no I/O) |
| `pkg/orc` | ORC reader (maps stripes/statistics to the Parquet scan model and decodes projected stripes into Parquet pages) |
| `pkg/avro` | Avro data-file reader (transcodes into in-memory Parquet pages for the scan pipeline) |
| `pkg/csv` | CSV dialect detection, row splitter, and quoting rules |
| `pkg/json` | JSON/NDJSON parser, path evaluator, and serializer |
| `pkg/xlsx` | Streaming OOXML Excel (`.xlsx`) workbook reader emitting canonical NDJSON rows |
| `pkg/xml` | Non-recursive XML 1.0 pull tokenizer (`xmlread`) |
| `pkg/zip` | Read-only ZIP and ZIP64 archive reader (stored and deflated members) |
| `pkg/variant` | Parquet/Iceberg `VARIANT` binary encoding/decoding and shredding (pure, no I/O) |
| `pkg/wkb` | Well-Known Binary (`GEOMETRY`/`GEOGRAPHY`), WKT, GeoJSON, and bounding-box handling |
| `pkg/bitmap` | Roaring bitmaps from Blood 0.0.19, with a decoder that accepts every valid portable bitmap |

### Iceberg, catalogs, and indexes

| Package | Responsibility |
|---|---|
| `pkg/tabular` | Format-independent table model: schemas, partitioning, files with their statistics, deletion vectors, predicates, and file pruning (pure, no I/O) |
| `pkg/iceberg` | Iceberg metadata JSON, manifests, partition specs, and schema evolution (pure, no I/O) |
| `pkg/listing` | Reference table source: a table described by one JSON document |
| `pkg/ducklake` | DuckLake catalogs in SQLite (pure-Blood reader and B-tree writer), PostgreSQL, MySQL/MariaDB, and DuckDB files (with WAL replay), with DDL/DML writes and transactions |
| `pkg/ledger` | Table/view mutations, snapshot commits, compaction, and maintenance procedures |
| `pkg/catalog` | Iceberg REST catalog client (OAuth2, AWS SigV4, vended credentials, remote signing), SQL catalogs in PostgreSQL, S3 Tables, multi-catalog links |
| `pkg/puffin` | Iceberg Puffin file reader/writer for statistics and search indexes |
| `pkg/fts` | Full-text tokenization, phrase/token matching, and BM25 scoring |
| `pkg/vector` | Vector distance metrics, k-means clustering, 1-bit quantization, and IVF index structures (uses temporary files for out-of-core builds) |

### Storage and network

| Package | Responsibility |
|---|---|
| `pkg/objstore` | Non-blocking HTTP/S3/GCS/Azure client, per-worker event loop, request coalescing, retries, hedging, caching, and signing |
| `pkg/tls`, `pkg/tls/io` | TLS stack from Blood 0.0.19 with bulk-read optimizations and RS256 support |

### Server, clients, and tracing

| Package | Responsibility |
|---|---|
| `pkg/server` | HTTP, PostgreSQL, Flight SQL, and MCP server; worker-process pool, authentication, admission, memory broker/guard, transactions, uploads, and query coalescing |
| `pkg/auth` | Callers of the server: `--auth-config`, OIDC tokens, API keys, SCRAM passwords, scopes, and [rights on tables](authentication.md#table-access) |
| `pkg/pgwire` | Messages and values of [PostgreSQL's wire protocol](postgresql.md) |
| `pkg/flight` | [Arrow Flight SQL](flight.md) messages, gRPC, HTTP/2, and HPACK |
| `pkg/mcp` | Model Context Protocol without transports: messages, tools, resources, skills, and tasks (see [MCP server](mcp.md)) |
| `pkg/oauth` | OIDC JWS access-token validation and ES256 capability-token signing used by `pkg/auth` (pure, no I/O) |
| `pkg/version` | Version and commit of the build |
| `pkg/results` | Query result to Arrow record-batch conversion |
| `pkg/desk` | Results that the engine keeps for the notebook's window: blocks of rows as Arrow, arrangements, queries, copies |
| `pkg/arrow`, `pkg/lz4` | Arrow IPC and LZ4 from Blood 0.0.19 with direct columnar batch encoding |
| `pkg/arrow_c` | Shared Apache Arrow C Data Interface importer used by `pkg/adbc` and `pkg/adbc_host` |
| `pkg/zstd` | Zstandard decompression of Parquet pages, adapted from Blood's `std.compress.zstd` |
| `pkg/client` | Parallel HTTP Arrow stream client |
| `pkg/sqlwire` | JSON messages of the [HTTP protocol](protocol.md), shared by client, front process, and engines |
| `pkg/adbc` | Native C-ABI ADBC driver shared library |
| `pkg/adbc_host` | Out-of-process external ADBC driver host (`iceblood adbc-child`), serving the iceblood Arrow HTTP protocol on loopback |
| `pkg/trace` | Spans of a statement: recorder, text and JSON profiles, W3C trace context (pure, no I/O) |
| `pkg/otlp` | OpenTelemetry settings, OTLP protobuf encoding, and the background exporter |

### Benchmarks and fuzzing

| Package | Responsibility |
|---|---|
| `apps/bench`, `pkg/bench`, `pkg/lake` | Benchmark harness and synthetic Iceberg dataset generators |
| `apps/s3sim`, `pkg/s3sim` | Local simulated S3 server for repeatable benchmarking |
| `apps/fuzz`, `apps/fuzz_codecs`, `apps/fuzz_protocol` | Coverage-guided fuzz targets for file formats, metadata, SQL and requests; for decompressors alone; for MCP messages, notebook edits and access tokens (see [Verification](verification.md#fuzzing)) |

<!-- the site ends here -->

## Contributing and testing

Read [Writing Blood](writing-blood.md) before editing Blood code.

```sh
blood test $(find pkg -name package.blood -exec dirname {} \;)  # run all package unit tests (including nested packages)
blood test pkg/<name>                                           # run one package's tests
tests/quick.sh ./iceblood                                       # differential, rewrite, server, and integration checks
```

- Integration and differential test suites live under [tests/](../tests/README.md) (Python required). Query semantics follow DuckDB, so planner and operator changes should be validated against DuckDB.
- Before implementing an optimization or technique drawn from another engine, review [research.md](research.md) and update it in the same pull request.
- [design.md](design.md) preserves the original pre-implementation design document (the current implementation diverges in places).
