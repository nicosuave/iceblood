# Table maintenance

Iceberg tables accumulate small files, delete files, manifests, and snapshots with every write. Nothing cleans them up in the background: iceblood runs maintenance only when it is called, with the procedures of Iceberg's Spark extension (`CALL system.<procedure>(...)`) or DuckDB's Iceberg extension (`CALL iceberg_expire_snapshots(...)`, `CALL iceberg_rewrite_data_files(...)`, `CALL iceberg_rollback_to_snapshot(...)`), using positional or named arguments (`=>` or `:=`). The table argument accepts either a string (`'sales.orders'`) or an identifier (`sales.orders`, `"My Schema"."My Table"`).

## Maintenance schedule

`maintenance_report` reads only metadata and returns what a table needs, most urgent first, with the statement to run:

```sql
CALL system.maintenance_report('sales.orders');
```

| `step` | `files` | `files_after` | `score` | `why` | `call` |
|---|---:|---:|---:|---|---|
| `rewrite_manifests` | 100 | 1 | 0.696 | small manifests, which planning reads one by one | `call system.rewrite_manifests(table => 'sales.orders')` |
| `rewrite_data_files` | 100 | 1 | 0.429 | data files: 100 small | `call system.rewrite_data_files(table => 'sales.orders')` |

(Abridged; `partition` and `rewritten_bytes` are omitted.) For a table with frequent writes, run these daily from cron or a scheduler:

```sql
CALL system.rewrite_data_files('sales.orders');
CALL system.expire_snapshots(table => 'sales.orders', retain_last => 10);
CALL system.rewrite_manifests('sales.orders');
CALL system.remove_orphan_files(table => 'sales.orders', dry_run => true);
```

The order matters: compaction leaves the replaced files to the old snapshots, so storage is only reclaimed once these expire. Run `remove_orphan_files` weekly, and without `dry_run` after reviewing its output. All procedures can run while other sessions write.

## Compaction

`rewrite_data_files` merges small files, splits oversized ones, applies delete files, and optionally sorts the rows:

```sql
CALL system.rewrite_data_files('sales.orders');                    -- only files that need it, order preserved
CALL system.rewrite_data_files(                                    -- everything since December, clustered by two columns
    table => 'sales.orders',
    sort_order => 'hilbert(region, id)',
    where => 'placed_at >= ''2026-12-01''',
    options => map('rewrite-all', 'true', 'partial-progress.enabled', 'true')
);
```

The default strategy, `binpack`, preserves the row order. `strategy => 'sort'` applies the table's own order, set with `ALTER TABLE sales.orders WRITE ORDERED BY region, placed_at DESC`. `sort_order` gives one for this call:

| `sort_order` | Best for |
|---|---|
| `a, day(b) DESC NULLS LAST` | Range/equality filters on leading column(s) |
| `hilbert(a, b)` | Multi-dimensional filters across up to 16 columns (effectiveness decreases with higher dimensionality) |
| `zorder(a, b)` | Multi-dimensional clustering (slightly less locality than Hilbert) |

| Option | Default | Description |
|---|---|---|
| `target-file-size-bytes` | `write.target-file-size-bytes` (512 MiB) | Size of the files written |
| `min-file-size-bytes`, `max-file-size-bytes` | 75% and 180% of the target | Files outside these bounds are candidates |
| `min-input-files` | `5` | Small files per partition that make a rewrite worthwhile |
| `max-file-group-size-bytes` | 100 GiB | Data rewritten together. Sorting is within a group |
| `delete-file-threshold` | none | Rewrite files with at least this many delete files |
| `delete-ratio-threshold` | `0.3` | Rewrite files with at least this share of deleted rows |
| `rewrite-all` | `false` | Rewrite every file, for example to apply a new sort order |
| `remove-dangling-deletes` | `false` | Also drop delete files that apply to no data file |
| `partial-progress.enabled`, `partial-progress.max-commits` | `false`, `10` | Commit in several steps, so that a failure keeps the finished ones |
| `output-spec-id` | current spec | Partition spec of the files written |

- **Selection**: Per partition, files outside the size bounds are rewritten if there are at least `min-input-files` of them or they exceed the target size together, and only if fewer files result, so repeated calls converge. Oversized files and files past a delete threshold are always rewritten.
- **Filtering & partition evolution**: `where` restricts compaction to matching files. Files written under older partition specs are migrated to the current spec (or `output-spec-id`).
- **Order & memory**: `binpack` encodes row groups while it reads and keeps the rows of each partition in table order, so it holds about as much as an `INSERT` of the same rows. `sort`, and files that move to another partitioned spec, sort all rows of a rewrite first, on disk past `--memory`.
- **Column chunk reuse**: Unsorted `binpack` compaction copies eligible flat column chunks whole from delete-free files whose row groups fit the target row-group size limits, rebasing Parquet footer, page-index, and Bloom-filter offsets without decoding; incompatible columns and files with deletes or undersized row groups fall back to ordinary encoding in table order. A table with `write.parquet.row-group-limit`, `row-group-size` or `dict-size-bytes` is encoded again in full, so that its files get those sizes. `EXPLAIN ANALYZE` reports the count of reused chunks.
- **DuckDB spelling**: `CALL iceberg_rewrite_data_files(table_name, ...)` shares the same compaction engine and defaults, taking top-level named arguments (`target_file_size_bytes`, `min_file_size_bytes`, `max_file_size_bytes`, `min_input_files`, `max_files_to_rewrite`, `rewrite_all`, `output_spec_id`). Byte sizes accept integers or DuckDB byte strings (`'128MB'`, `'1 GiB'`). `max_files_to_rewrite` limits the input files of one call; the next call goes on with the rest.
- **Branches**: Pass `branch => 'dev'` (or target `orders.branch_dev`) for `rewrite_data_files`, `rewrite_position_delete_files`, and `rewrite_manifests`.
- **Concurrent writers**: Safe alongside active writers—concurrent row deletes against a file being compacted are re-applied to the compacted output (and v3 row IDs are preserved). If a concurrent commit replaces a target file or introduces equality deletes during a partition-spec migration, compaction aborts cleanly without corrupting the table.
- **Search indexes**: Text and IVF indexes are updated to cover the compacted files after the commit, which adds the time of indexing them. Set the table property `iceblood.index.follow = 'false'` to skip this (see [Inverted text indexes](search.md#inverted-text-indexes)).

### Delete files

`DELETE`, `UPDATE`, and `MERGE` leave position delete files or deletion vectors, which every scan of the affected data files has to apply. Compaction removes them once a file passes `delete-ratio-threshold`. Two procedures work on delete files alone, which is cheaper than rewriting data:

- **`rewrite_position_delete_files`** merges those of a partition into one, or into deletion vectors on v3 tables.
- **`convert_equality_deletes`** turns equality deletes, which streaming writers such as Flink produce, into position deletes. Applying an equality delete requires reading and comparing the key columns of every older file. This procedure is an iceblood extension.

## Expiring snapshots

Every snapshot keeps the files that it refers to. `expire_snapshots` removes old snapshots and deletes the files that no remaining one needs:

```sql
CALL system.expire_snapshots(table => 'sales.orders', older_than => TIMESTAMP '2026-12-01', retain_last => 5);
```

- **Defaults**: Snapshots older than 5 days expire. The current snapshot, those of branches and tags, and the last `retain_last` (default: 1) are kept. Table properties `history.expire.*` [change the defaults](tables.md#table-properties).
- **`older_than`** takes a constant. For a sliding window, set `history.expire.max-snapshot-age-ms` on the table and omit it.
- **Effect**: Expired snapshots can't be read, rolled back to, or used as the start of a changelog. Tag a snapshot to keep it: `ALTER TABLE sales.orders CREATE TAG audit AS OF VERSION <id> RETAIN 180 DAYS`.
- **`clean_expired_metadata => true`** also prunes schemas and partition specs that no kept snapshot, equality delete or partition field needs.
- **DuckDB spelling**: `CALL iceberg_expire_snapshots(table_name, older_than => ..., retain_last => ..., snapshot_ids => ...)` returns `(deleted_snapshots, retained_snapshots)`.
- Active search index files are kept when the snapshots that created them expire. In a catalog they then move to a new snapshot without file changes, which counts as retained.

## Removing orphan files

Statements that fail or are killed can leave files that no snapshot refers to. `remove_orphan_files` lists the table's directory and deletes those older than three days:

```sql
CALL system.remove_orphan_files(table => 'sales.orders', dry_run => true);    -- only list them
CALL system.remove_orphan_files(table => 'sales.orders');
```

> [!WARNING]
> Files that are newer than 24 hours can belong to a running statement, so `older_than` must lie further back. Don't store anything else under a table's location: this procedure deletes every file there that the table's metadata doesn't name.

In a [SQL catalog](storage.md#iceberg-sql-catalogs-postgresql) the procedure fails if the metadata of another table or view of the database is in the table's directory. PyIceberg and Spark put tables there when a name is used again after a rename, and so did iceblood up to 0.5.1 if two sessions created the same name at once. `CREATE TABLE ... AS SELECT` from one of the two gives its rows a directory of their own. Files of tables that were dropped count as orphans.

## Rolling back

```sql
SELECT committed_at, snapshot_id, operation FROM sales.orders.snapshots ORDER BY committed_at DESC;
CALL system.rollback_to_timestamp('sales.orders', TIMESTAMP '2026-12-01 09:00:00');
```

`rollback_to_snapshot('sales.orders', <id>)` (or `iceberg_rollback_to_snapshot(sales.orders, <id>)`) does the same by id. Both accept only ancestors of the current snapshot, while `set_current_snapshot` accepts any. A rollback changes a pointer: no data is written or deleted, and the snapshots that were rolled back can be made current again until they expire.

The table keeps its present columns. One that was added since is its default or `NULL` in the old rows, and so is one whose type an `ALTER COLUMN ... TYPE` changed by rewriting it, as that makes a new column. A snapshot with nulls in a column that is `NOT NULL` by now is refused, also as the place for a branch: `ALTER TABLE ... ALTER COLUMN c DROP NOT NULL` comes first.

To check first, read the old state with [`VERSION AS OF`](tables.md#time-travel-and-branching).

## Importing and moving tables

<!-- not run: needs files in a bucket and a catalog -->
```sql
CALL system.add_files(table => 'sales.orders', source_table => '`parquet`.`s3://bucket/orders`');
CALL system.register_table('sales.orders', 's3://bucket/orders/metadata/00012-1f0c.metadata.json');
CALL system.rewrite_table_path(table => 'sales.orders', source_prefix => 's3://old/orders', target_prefix => 's3://new/orders');
```

- **`add_files`** makes existing Parquet files part of a table without copying them. Partitions come from Hive directories or footers, columns are matched by Iceberg field ID or name. A file whose stored types don't read as the table's, such as a `DECIMAL(18,2)` for a `BIGINT`, is refused. For files without field IDs the table gets a name mapping (`schema.name-mapping.default`), which `ALTER TABLE` keeps in step with added and renamed columns. Where a table has one, a column that it leaves out reads as its default or `NULL` in such files. A table partitioned by a `FLOAT` or `DOUBLE` only takes files whose footer says that the column has no `NaN` (`nan_count`), since minimum and maximum leave `NaN` out. With `check_duplicate_files => false` a file can be listed twice: a `DELETE`, `UPDATE` or `MERGE` that would have to change one entry and not the other is refused until `rewrite_data_files` has run. Compaction replaces these files, but only deletes those under the table's location.
- **`register_table`** attaches an existing table to the catalog by its metadata file. It sets `gc.enabled = 'false'`, since the source may still refer to the same files; set it to `'true'` once the source is dropped.
- **`rewrite_table_path`** prepares copying a table to another location: it writes metadata with the new paths and a `from,to` list of files, without modifying the source. Copy the files, then call `register_table`. `start_version` limits it to later changes, for incremental migration. Run `REINDEX` afterwards for search indexes.

## Statistics

`compute_table_stats` counts the distinct values of each column (or of `columns => [...]`) into a Puffin file. The planner uses them to estimate joins and groupings. Without them it assumes defaults, such as 1,000 distinct values of a text column. Counts serve all later snapshots until they are computed again. A count above a tenth of the rows is scaled with the table's row count.

> [!NOTE]
> The counts apply only to the snapshot for which they were computed, so the next write to the table disables them until the procedure runs again. They pay off for tables that are loaded in batches: run it as the last step of a load.

## Procedure reference

| Procedure | Description |
|---|---|
| [`rewrite_data_files`](#compaction) | Compacts, splits, and sorts data files, and applies deletes |
| [`rewrite_position_delete_files`](#delete-files) | Consolidates position delete files per partition, or upgrades them to deletion vectors on v3 |
| [`convert_equality_deletes`](#delete-files) | Converts equality deletes into position deletes |
| [`expire_snapshots`](#expiring-snapshots) | Expires old snapshots and deletes their files |
| [`remove_orphan_files`](#removing-orphan-files) | Deletes files that no snapshot refers to |
| `rewrite_manifests` | Rewrites manifest files grouped/sorted by partition (or `sort_by`) to minimize manifest reads during planning |
| `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot` | Reset the table's current snapshot to an earlier state |
| `cherrypick_snapshot`, `publish_changes`, `fast_forward` | Promote staged snapshots or advance branches |
| `compute_table_stats` | Computes approximate distinct counts (NDV) for all columns (or `columns => [...]`) as Puffin statistics for query planning |
| `compute_partition_stats` | Computes per-partition row counts, file counts, delete counts, and last-modified timestamps |
| [`add_files`, `register_table`, `rewrite_table_path`](#importing-and-moving-tables) | Import and move tables |
| `repair_table` | Fixes mismatched file sizes/row counts in metadata (`repair_column_metrics` repairs column counts/bounds; `dry_run` reports issues only) |
| `maintenance_report` | Read-only diagnostic recommending prioritized maintenance actions with ready-to-run `CALL` statements |
| `ancestors_of` | Lists ancestor snapshots of the current snapshot |
| `create_changelog_view` | Creates a view of a table's [row-level changes](tables.md#incremental-changelogs-cdc) |

**Safety guards**: Files are deleted only under the table's `location`. Files under an external `write.data.path` are kept, since other tables may share it, and a catalog table's current metadata file has to be inside the location. Tables with `gc.enabled = 'false'` and shallow copies are refused, including by `DROP TABLE` where it removes files.
