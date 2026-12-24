# Tables and maintenance

iceblood reads and writes standard Apache Iceberg tables (format versions 2 and 3), either through a REST catalog or in directory-backed `--folder` storage. Catalog-managed tables must be modified through their catalog.

## Statement overview

| Task | Statement |
|---|---|
| Append rows | `INSERT`, or `COPY table FROM 'files.parquet'` |
| Modify or remove rows | `UPDATE`, `DELETE` |
| Upsert / sync by key | `MERGE` |
| Delete all rows | `TRUNCATE` |
| Rebuild table from a query | `CREATE OR REPLACE TABLE ... AS` |
| Evolve schema or partitioning (metadata-only) | `ALTER TABLE` |
| Compact small files or re-sort data | `CALL system.rewrite_data_files(...)` |
| Roll back to a previous snapshot | `CALL system.rollback_to_snapshot(...)` |

Every write statement commits atomically as a single Iceberg snapshot.

## Creating tables and inserting data

```sql
CREATE TABLE sales.orders (
    id BIGINT NOT NULL,
    placed_at TIMESTAMP,
    region VARCHAR DEFAULT 'eu',
    items STRUCT(sku VARCHAR, n INT)[]
)
PARTITIONED BY (day(placed_at), bucket(16, id))
WITH ('write.metadata.previous-versions-max' = '20');

INSERT INTO sales.orders (id, placed_at) VALUES (1, TIMESTAMP '2026-01-01 10:00:00'), (2, DEFAULT);
INSERT INTO sales.orders BY NAME SELECT 3 AS id, 'us' AS region;
```

- **Format version**: Tables default to Iceberg v2, automatically upgrading to v3 when using column defaults, `TIMESTAMP_NS`, `VARIANT`, `GEOMETRY`, or `GEOGRAPHY`. Set explicitly with `WITH ('format-version' = '3')`.
- **Properties & location**: `WITH ('location' = '...')` sets a catalog table's storage root; all other `WITH` entries become Iceberg table properties.
- **Partition transforms**: Identity columns, `year`, `month`, `day`, `hour`, `bucket(n, col)`, and `truncate(n, col)`.
- **Sort preservation**: `INSERT ... ORDER BY ...` preserves row ordering within each partition, improving Parquet min/max pruning for subsequent queries.
- **Concurrency**: Multiple concurrent writers are supported. In `--folder` mode, commits rely on conditional object creation (`PutIfAbsent`) for `vN.metadata.json` (supported by S3, GCS, and Azure). Writing directly to a catalog-managed directory is rejected.
- **Bloom filters**: `'write.parquet.bloom-filter-enabled.column.<name>' = 'true'` gives a column's row groups Bloom filters, which prune `=` and `IN` predicates on unordered high-cardinality columns such as ids. `write.parquet.bloom-filter-fpp.column.<name>` (default `0.01`) and `write.parquet.bloom-filter-max-bytes` (default 1 MiB per row group and column) limit their size.
- **Ambiguous commits**: If the catalog fails or the commit response is lost, iceblood checks whether the commit was applied and retries if not, for about ten seconds. If the state is still unknown, the statement fails with "may or may not have been changed" and keeps the files it wrote. If the commit was not applied, those files are orphans, as are files left by a killed process; `CALL system.remove_orphan_files(table => '...')` removes them once they are three days old.
- **Manifest merging**: A commit that finds 100 small manifests (`commit.manifest.min-count-to-merge`) of one partition spec merges them, ordered by partition, into manifests of up to 5,000 files and 8 MiB (`commit.manifest.target-size-bytes`). `commit.manifest-merge.enabled` = `false` turns this off.
- **Adaptive Parquet encoding**: Per row group and column, iceblood samples data to pick the cheapest encoding (`RLE_DICTIONARY`, `DELTA_BINARY_PACKED`, `DELTA_LENGTH_BYTE_ARRAY`, or `PLAIN`) and applies Zstd only when compression pays off. Set `write.parquet.compression-codec` (`zstd`, `gzip`, `snappy`, `lz4`, or `none`) to force a uniform codec (tables requesting `brotli` fall back to `zstd`). For compatibility with older Spark vectorized readers (before Iceberg 1.10 for delta integers or 1.11 for delta strings), set `'iceblood.parquet.delta-encodings' = 'false'`.
- **Fixed-length vector columns**: `FLOAT[N]` enforces length `N` on writes via the table property `iceblood.list-length.<field_id>` (other engines read it as a regular `LIST<FLOAT>`).
- **Streaming inserts**: `INSERT ... SELECT` and `CREATE TABLE AS` write row groups while the query still reads, and large files go to the store in parts as they grow, so memory use doesn't depend on how many rows there are. Blocking operators (aggregation, `ORDER BY`) spill past `--memory` and write in chunks. A sorted insert that spills partitions its runs by the first sort key and encodes row groups from one key range at a time, so rows are spilled once. With `RETURNING` the rows must fit in memory.
- **Partitioned writes**: Rows are buffered per partition, shared by all workers, and encoded as full row groups of 262,144 rows. Past a quarter of `--memory` the largest buffer becomes a smaller row group. Each partition has one file open, uploaded in 8 MiB parts, so a statement writes one file per partition up to the target size; if unsent data exceeds an eighth of `--memory` (at most 1 GiB), the largest files are closed early.

## `UPDATE`, `DELETE`, `MERGE`, and `TRUNCATE`

```sql
UPDATE sales.orders SET region = 'uk', placed_at = DEFAULT WHERE id = 2;
DELETE FROM sales.orders WHERE id IN (SELECT id FROM returns);

MERGE INTO sales.orders o USING changes c ON o.id = c.id
  WHEN MATCHED AND c.gone THEN DELETE
  WHEN MATCHED THEN UPDATE SET region = c.region
  WHEN NOT MATCHED THEN INSERT (id, region) VALUES (id, region);

TRUNCATE sales.orders;
```

- **Merge-on-read deletes**: Existing data files are not rewritten; deleted rows are recorded as position delete files (v2) or deletion vectors (v3). Updated rows are written to new data files (preserving v3 row IDs). Files with all rows deleted are dropped entirely, without reading them where partitions or column bounds show that the filter holds for every row.
- **Memory**: Deleted positions are kept as Roaring bitmaps, and new row versions are encoded into row groups while the query runs. `MERGE` with an `ERROR` branch collects the new versions first, spilling past `--memory`. With `RETURNING` the changed rows must fit in memory.
- **Commit retries**: A commit that loses to another writer is retried with a random pause, at least 20 times and for up to `commit.retry.total-timeout-ms` (default 2 minutes). While other writers commit to the same table, a session waits for up to one and a half statement lengths after its own commit, so that it can't starve them; a session that commits without a gap does so once every 20 commits.
- **Optimistic concurrency**: If another writer commits first, `INSERT` commits on top. `DELETE`, `UPDATE`, and `MERGE` check the new snapshots as Iceberg's `RowDelta` validation does: without a conflict only the manifests are rewritten, otherwise the statement runs again on the new snapshot, at least 30 times and for up to 2 minutes.

| Concurrent change | Conflicts with `DELETE`, `UPDATE`, `MERGE` |
|---|---|
| New data file whose partition and column bounds may match the statement's filter on the table (`ON` for `MERGE`) | Yes. No if `write.{delete,update,merge}.isolation-level` = `snapshot` |
| Position deletes or deletion vectors for a data file that the statement changes | Only if a row was changed by both. Otherwise the deletes are merged, unless running the statement again is as fast |
| Removal of a data file that the statement changes (compaction included) | Yes |
| Deletes in other files | Only for `MERGE` with `WHEN NOT MATCHED`, under `serializable` |
| Equality deletes, schema or partition spec changes, rollback | Yes |
| Any, if the statement also reads the table in a subquery | Yes |

- **`MERGE` features & semantics**: Supports `WHEN NOT MATCHED BY SOURCE`, `DO NOTHING`, `ERROR`, `UPDATE SET *`, `INSERT *`, and `BY NAME` (matching DuckDB). Unlike DuckDB, `MERGE` errors if multiple source rows match the same target row, and `UPDATE ... FROM` / `DELETE ... USING` modify each target row at most once.
- **CTEs and `RETURNING`**: `INSERT`, `UPDATE`, `DELETE`, and `MERGE` support leading `WITH` CTEs and `RETURNING` clauses (returning post-change rows, or pre-delete rows for deletions; `MERGE` exposes `merge_action`).

```sql
WITH old AS (SELECT id FROM archive.orders)
DELETE FROM sales.orders o USING old WHERE o.id = old.id;

UPDATE sales.orders SET region = 'us' WHERE id = 3 RETURNING id, upper(region) AS region;
```

## Transactions

```sql
BEGIN;
UPDATE bank.accounts SET balance = balance - 10 WHERE id = 1;
UPDATE bank.accounts SET balance = balance + 10 WHERE id = 2;
INSERT INTO bank.transfers VALUES (1, 2, 10);
COMMIT;
```

`COMMIT` makes all changes in one step, and `ROLLBACK` removes the files that were written for them. A CLI invocation that ends without `COMMIT`, or fails, rolls back. Over HTTP and ADBC, transactions are [separate requests](protocol.md#transactions) and [`commit()` / `rollback()`](server.md#transactions).

- **Isolation**: Snapshot isolation per table. Each table keeps the snapshot that the transaction first read, plus the transaction's own changes. Other sessions see nothing before `COMMIT`. `SHOW TABLES`, `information_schema`, and `duckdb_tables()` include tables that the transaction created.
- **Conflicts**: New rows, and row changes that don't conflict by the rules [above](#update-delete-merge-and-truncate), are committed on top of what other writers did. After a conflict, or if another writer changed a table that the transaction altered, `COMMIT` fails, nothing is changed, and the transaction has to be run again.
- **History**: Each statement adds a snapshot, as it does outside a transaction.
- **Errors**: After a failed statement, only `ROLLBACK` is possible.

| Tables | Changes to several tables |
|---|---|
| REST catalog with `POST /v1/{prefix}/transactions/commit` | Atomic, within one catalog |
| REST catalog without it, or `--folder` | One table per transaction; changing a second one is an error |

Transactions support `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE TABLE`, and `ALTER TABLE` (except `RENAME TO`). Not supported inside a transaction: `DROP`, schemas, views, indexes, maintenance procedures, branches, and time travel on a table that the transaction changed.

> [!NOTE]
> Apache Polaris 1.7 can't create a table and change others in one commit. A transaction that only creates and fills one table works.

## Schema, partition, and catalog DDL

```sql
CREATE OR REPLACE TABLE sales.top PARTITIONED BY (region) AS
  SELECT region, count(*) AS n FROM sales.orders GROUP BY region;

ALTER TABLE sales.orders ADD COLUMN note VARCHAR;
ALTER TABLE sales.orders ADD COLUMN items.element.price DECIMAL(9, 2);
ALTER TABLE sales.orders RENAME COLUMN placed TO placed_at;
ALTER TABLE sales.orders ALTER COLUMN note SET NOT NULL;
ALTER TABLE sales.orders SET PARTITIONED BY (month(placed_at));
ALTER TABLE sales.orders ADD PARTITION FIELD bucket(16, id) AS shard;
ALTER TABLE sales.orders REPLACE PARTITION FIELD shard WITH bucket(32, id);
ALTER TABLE sales.orders DROP PARTITION FIELD bucket(32, id);
ALTER TABLE sales.orders SET ('format-version' = '3', 'write.metadata.previous-versions-max' = '20');

DROP TABLE IF EXISTS sales.top;
CREATE SCHEMA archive;
DROP SCHEMA archive CASCADE;
```

- **CTAS (`CREATE TABLE AS`)**: Pass-through columns from a table or file preserve their original types (including list element types). Computed columns are stored as listed in [Data types](sql.md#data-types); types without an Iceberg equivalent (`UHUGEINT`, `TIME_NS`, `TIMETZ`, `BIT`, `INTERVAL`) raise an error. `VARIANT` and `GEOMETRY`/`GEOGRAPHY` columns retain their types and CRS metadata. `CREATE OR REPLACE TABLE` preserves prior snapshots for time travel while replacing the schema with new field IDs.
- **`ALTER TABLE`**: Metadata-only operation. Type widening supports `INT -> BIGINT`, `FLOAT -> DOUBLE`, increasing `DECIMAL` precision, and (v3) `DATE -> TIMESTAMP`. Existing data files keep their original partition spec when partitioning evolves. Adding a column with a `DEFAULT` (backfilled on read for existing rows) requires Iceberg v3.
- **`DROP TABLE` / `RENAME`**: In a catalog, `DROP TABLE` unregisters the table (file deletion depends on the catalog and `PURGE_REQUESTED`). In `--folder` mode, `DROP TABLE` removes the table directory on local disk or object storage (renaming tables without a catalog is not supported).

## Views

```sql
CREATE VIEW sales.recent (id, region) AS
  SELECT id, region FROM sales.orders WHERE placed_at > TIMESTAMP '2026-01-01';
CREATE OR REPLACE VIEW sales.recent AS
  SELECT * FROM sales.orders WHERE region = 'eu';
ALTER VIEW sales.recent RENAME TO european;   -- catalog only
DROP VIEW sales.european;
```

Views follow the Apache Iceberg View specification with dialect set to `duckdb` (interoperable with catalogs that support Iceberg views). In `--folder` mode, view metadata is stored under `<view>/view/metadata` (iceblood-specific). Unqualified table references inside a view resolve against the catalog and namespace active at view creation time.

## Introspection

```sql
SHOW DATABASES;
SHOW SCHEMAS;
SHOW SCHEMAS FROM prod;
SHOW TABLES;
SHOW TABLES FROM sales;
SHOW ALL TABLES;
SHOW INDEXES FROM sales.orders;                -- search indexes and their coverage
DESCRIBE sales.orders;
DESCRIBE SELECT region, count(*) FROM sales.orders GROUP BY region;
SUMMARIZE sales.orders;
SUMMARIZE SELECT * FROM sales.orders WHERE region = 'eu';

SELECT table_schema, table_name FROM information_schema.tables;       -- names only, no metadata loads
SELECT column_name, data_type FROM information_schema.columns WHERE table_name = 'orders';
SELECT table_name, estimated_size, column_count FROM duckdb_tables();
```

`iceberg_scan('t')` and `iceberg_snapshots('t')` take a table name or location as in DuckDB's Iceberg extension. `iceberg_scan` accepts `snapshot_from_id` and `snapshot_from_timestamp`; `allow_moved_paths` has no effect.

Output schemas match DuckDB. `DESCRIBE <table>` reports stored column types; `DESCRIBE <query>` reports execution types (for example, `ENUM('a')` where the table stores `VARCHAR`). `SHOW INDEXES FROM` is iceblood's own: see [Index introspection](search.md#index-introspection).

`SUMMARIZE` computes per-column statistics in a single pass: min, max, approximate distinct count (exact up to 512 distinct values, ~2% standard error beyond), average, standard deviation, approximate quartiles, row count, and null percentage.

## Time travel and branching

Query historical snapshots, tags, or branches using Spark, Trino, or DuckDB syntax:

```sql
SELECT * FROM orders VERSION AS OF 5781947118336215154;        -- snapshot ID, branch, or tag
SELECT * FROM orders TIMESTAMP AS OF '2026-12-01 09:00:00';    -- snapshot current at timestamp (UTC)
SELECT * FROM orders AT (TAG => 'audit');                      -- VERSION, TIMESTAMP, BRANCH, or TAG
SELECT * FROM orders AS o AT (VERSION => 5781947118336215154); -- alias before AT, as in DuckDB, or after
SELECT * FROM orders.branch_dev;                               -- also .tag_<name>, .snapshot_id_<id>, .at_timestamp_ms_<ms>
```

- `FOR` before `VERSION AS OF` / `TIMESTAMP AS OF` is optional. Numeric timestamps are interpreted as Unix seconds; string timestamps without a zone default to UTC.
- Queries against a snapshot ID, tag, or timestamp use the schema active at that snapshot; branch queries use the table's current schema. Expired snapshots cannot be read.
- **Write-Audit-Publish (WAP) branching**: Any DML statement can target a branch directly without affecting `main`, then promote changes with `fast_forward`:

```sql
ALTER TABLE orders CREATE BRANCH dev;
INSERT INTO orders.branch_dev SELECT * FROM incoming;
UPDATE orders.branch_dev SET region = 'eu' WHERE region = 'EU';
CALL system.fast_forward('orders', 'main', 'dev');
```

## Incremental changelogs (CDC)

Read row-level changes between snapshots using `table_changes` or a persistent changelog view:

```sql
SELECT * FROM table_changes('orders', start_snapshot_id => 5781947118336215154);
SELECT * FROM table_changes('orders', start_timestamp => TIMESTAMP '2026-12-01', net_changes => true);
SELECT * FROM table_changes('orders.branch_dev', identifier_columns => ['id']);
CALL system.create_changelog_view(table => 'orders', options => map('start-snapshot-id', '5781947118336215154'));
```

- Returns table columns plus `_change_type` (`INSERT`, `DELETE`, or `UPDATE_BEFORE`/`UPDATE_AFTER`), `_change_ordinal` (0-based snapshot step), and `_commit_snapshot_id`.
- Ranges are half-open: `(start_snapshot_id, end_snapshot_id]` (defaulting to current snapshot if end is omitted). Compaction and file-rewrite snapshots are skipped.
- `net_changes => true` cancels out rows inserted and deleted within the range.
- `identifier_columns => [...]` pairs a single `DELETE` and `INSERT` with matching key values in the same snapshot into `UPDATE_BEFORE` / `UPDATE_AFTER` (ambiguous multi-row matches remain `DELETE`/`INSERT`).
- `create_changelog_view` (Iceberg Spark procedure) creates a persistent view (`<table>_changes` by default, or `changelog_view => '...'`). Without an end snapshot, the view tracks new commits automatically.
- Works on tables with delete files; requires all snapshots in the range to remain unexpired.

## Metadata tables

Inspect Iceberg table metadata using dot syntax (`orders.<meta>`) or Trino dollar syntax (`"orders$<meta>"`):

- **Current snapshot**: `snapshots`, `history`, `refs`, `metadata_log_entries`, `manifests`, `partitions`, `files`, `data_files`, `delete_files`, `entries`, `position_deletes`
- **All snapshots**: `all_files`, `all_data_files`, `all_delete_files`, `all_entries`, `all_manifests`

Columns match the Apache Iceberg metadata table specification (including `readable_metrics` for per-column bounds):

```sql
SELECT partition, count(*) AS files, sum(file_size_in_bytes) AS bytes
FROM orders.data_files GROUP BY ALL ORDER BY files DESC;

SELECT file_path, readable_metrics.placed_at.lower_bound
FROM orders.files WHERE record_count < 1000;

SELECT * FROM orders.partitions VERSION AS OF 5781947118336215154;
```

If an actual table exists with the same qualified name (e.g. schema `orders`, table `files`), the real table takes precedence.

## Table maintenance procedures

Maintenance procedures follow Iceberg's Spark `CALL system.<procedure>(...)` syntax with positional or named (`arg => value`) arguments:

```sql
CALL system.rewrite_data_files('sales.orders');
CALL system.rewrite_data_files(
    table => 'sales.orders',
    sort_order => 'hilbert(region, customer)',
    where => 'day >= ''2026-12-01''',
    options => map('rewrite-all', 'true', 'partial-progress.enabled', 'true')
);
CALL system.rewrite_position_delete_files('sales.orders');
CALL system.expire_snapshots(table => 'sales.orders', older_than => TIMESTAMP '2026-12-01', retain_last => 5);
CALL system.remove_orphan_files(table => 'sales.orders', dry_run => true);
CALL system.rewrite_manifests('sales.orders');
CALL system.rollback_to_snapshot('sales.orders', 5781947118336215154);

ALTER TABLE sales.orders CREATE TAG audit AS OF VERSION 5781947118336215154 RETAIN 180 DAYS;
ALTER TABLE sales.orders CREATE BRANCH IF NOT EXISTS dev;
ALTER TABLE sales.orders WRITE ORDERED BY region, placed_at DESC;
```

| Procedure | Description |
|---|---|
| `rewrite_data_files` | Compacts small files, splits oversized files, applies deletes, and optionally sorts rows (see [Compaction](#compaction)) |
| `rewrite_position_delete_files` | Consolidates position delete files per partition (or upgrades them to deletion vectors on v3) |
| `convert_equality_deletes` | Converts equality delete files into position deletes to avoid key-lookup overhead at read time (iceblood extension) |
| `expire_snapshots` | Expires old snapshots and deletes unreferenced files (default: older than 5 days; preserves current snapshot and all branch/tag targets). `clean_expired_metadata` also prunes schemas and partition specs that no kept snapshot, equality delete or partition field needs |
| `remove_orphan_files` | Deletes files under the table root unreferenced by any snapshot and older than 3 days (intervals <24h are rejected to protect in-flight writers). Pass `dry_run => true` to preview |
| `rewrite_manifests` | Rewrites manifest files grouped/sorted by partition (or `sort_by`) to minimize manifest reads during planning |
| `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot` | Reset the table's current snapshot to an earlier state |
| `cherrypick_snapshot`, `publish_changes`, `fast_forward` | Promote staged snapshots or advance branches |
| `compute_table_stats` | Computes approximate distinct counts (NDV) for all columns (or `columns => [...]`) as Puffin statistics for query planning |
| `compute_partition_stats` | Computes per-partition row counts, file counts, delete counts, and last-modified timestamps |
| `add_files` | In-place registration of existing Parquet files (`source_table => '`parquet`.`s3://bucket/dir`'`). Infers partitions from Hive directories or footers; matches columns by Iceberg field ID or name |
| `register_table` | Registers an existing table metadata JSON file in the catalog. Sets `gc.enabled = 'false'` on the new table, since the source may still reference the same files; set it to `'true'` once the source is dropped |
| `repair_table` | Fixes mismatched file sizes/row counts in metadata (`repair_column_metrics` repairs column counts/bounds; `dry_run` reports issues only) |
| `rewrite_table_path` | Rewrites metadata paths from `source_prefix` to `target_prefix` and outputs a `from,to` copy list without modifying the source table (follow with copy + `register_table`; supports `start_version` for incremental migration; run `REINDEX` afterward for search indexes) |
| `maintenance_report` | Read-only diagnostic recommending prioritized maintenance actions with ready-to-run `CALL` statements |
| `ancestors_of` | Lists ancestor snapshots of the current snapshot |

Safety guards: File deletion is strictly restricted to the table's `location` (files under an external `write.data.path` are kept, since other tables may share it) and requires a catalog table's current metadata file to be inside that location. Tables with `gc.enabled = 'false'` and shallow copies are refused, including by `DROP TABLE` where it removes files. It also preserves active search index Puffin files when their originating snapshots expire.

### Compaction

Default strategy is `binpack` (preserves row order). Use `strategy => 'sort'` to apply the table's `WRITE ORDERED BY` spec, or pass an explicit `sort_order`:

| `sort_order` | Best for |
|---|---|
| `a, day(b) DESC NULLS LAST` | Range/equality filters on leading column(s) |
| `hilbert(a, b)` | Multi-dimensional filters across up to 16 columns (effectiveness decreases with higher dimensionality) |
| `zorder(a, b)` | Multi-dimensional clustering (slightly less locality than Hilbert) |

- **Options** (standard Iceberg defaults): `target-file-size-bytes`, `min-file-size-bytes`, `max-file-size-bytes`, `min-input-files`, `max-file-group-size-bytes`, `delete-file-threshold`, `delete-ratio-threshold`, `rewrite-all`, `remove-dangling-deletes`, `partial-progress.enabled`, `partial-progress.max-commits`, and `output-spec-id`.
- **Selection**: Per partition, files outside the size bounds are rewritten if there are at least `min-input-files` of them or they exceed the target size together, and only if fewer files result, so repeated calls converge. Oversized files and files past a delete threshold are always rewritten.
- **Filtering & partition evolution**: `where` restricts compaction to matching files. Files written under older partition specs are migrated to the current spec (or `output-spec-id`).
- **Branches**: Pass `branch => 'dev'` (or target `orders.branch_dev`) for `rewrite_data_files`, `rewrite_position_delete_files`, and `rewrite_manifests`.
- **Concurrent writers**: Safe alongside active writers—concurrent row deletes against a file being compacted are re-applied to the compacted output (and v3 row IDs are preserved). If a concurrent commit replaces a target file or introduces equality deletes during a partition-spec migration, compaction aborts cleanly without corrupting the table.
- **Search indexes**: Text and IVF indexes are updated to cover the compacted files after the commit, which adds the time of indexing them. Set the table property `iceblood.index.follow = 'false'` to skip this (see [Inverted text indexes](search.md#inverted-text-indexes)).

### Recommended maintenance schedule

For frequently updated tables:

```sql
CALL system.rewrite_data_files('sales.orders');
CALL system.expire_snapshots(table => 'sales.orders', retain_last => 10);
CALL system.remove_orphan_files(table => 'sales.orders', dry_run => true);
CALL system.rewrite_manifests('sales.orders');
```

Re-run `remove_orphan_files` without `dry_run` after reviewing the preview output. Note that compaction alone does not reclaim object storage until old snapshots are expired, and expired snapshots can no longer be queried via time travel or rolled back to.
