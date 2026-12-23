# Keeping Iceberg tables in shape

What compaction, delete-file merging, snapshot expiry and the rest of table maintenance look like in Iceberg's own procedures and in the engines that have their own, what recent papers add, and what iceblood builds.

Read on 23 December 2026. Iceberg's code was read at `d9be96706`, Delta's skipping and optimize code on its main branch. For the other engines we read documentation and pull requests, not every line. Speedups and sizes are the authors' own; nothing here was measured by us unless it says so. The paper on Commutative Compaction and one on maintenance by reinforcement learning could not be fetched, so what is said of the first comes from its abstract and from others' descriptions.

## In short

1. **Iceberg's own planner is a good base.** Which files to rewrite is a question of sizes and deletes per partition, with well-tested defaults. We keep its rules, names and defaults, so that a call written for Spark does the same here.
2. **The weak spot is conflict handling.** In Iceberg Java a rewrite fails when somebody deletes rows from a file it is replacing, and all of the group's work is lost. The research answer is to carry those deletes over to the new files, since the rewrite knows where every old row went. That needs no change to the format.
3. **Clustering should rank values before it mixes their bits.** Iceberg's z-order interleaves raw bytes, so a column with a narrow range contributes nothing. Delta ranks by quantiles first. Hilbert keeps neighbours closer than z-order; for one column a plain sort is best.
4. **Cleaning up is where data is lost.** Every engine that wrote its own expiry or orphan removal has had a bug that deleted live files. The safeguards below are not optional.
5. **An index in a Puffin file is a live file.** Expiry and orphan removal must count statistics files as referenced, and a rewrite drops index coverage for the files it replaces, which the index's owner has to refresh.

## Every operation

"Here" is what iceblood has. The names are those of Iceberg's Spark procedures where there is one.

| # | Operation | Who has it | Here |
|---|---|---|---|
| O1 | Compact small files, `rewrite_data_files` with `binpack` | Iceberg, Trino, StarRocks, DuckDB, Snowflake, Databricks, S3 Tables | Built |
| O2 | Compact and sort, by the table's order or a given one | Iceberg, Trino (`sorted_by`), S3 Tables | Built |
| O3 | Cluster by z-order | Iceberg, Databricks, S3 Tables | Built (`sort_order => 'zorder(a, b)'`) |
| O4 | Cluster by a Hilbert curve | Iceberg (new), Databricks | Built (`hilbert(a, b)`) |
| O5 | Only the files that match a filter | Iceberg, Trino, StarRocks, Databricks | Built (`where`) |
| O6 | Commit in parts and go on where it stopped | Iceberg (`partial-progress`) | Built |
| O7 | Apply deletes by rewriting the files that have many (`delete-file-threshold`, `delete-ratio-threshold`) | Iceberg, DuckDB, Snowflake | Built |
| O8 | Merge position delete files, `rewrite_position_delete_files` | Iceberg, DuckDB | Built |
| O9 | Turn position delete files into deletion vectors | Iceberg (on a v3 table), DuckDB (open) | Built, by the same call |
| O10 | Turn equality deletes into deletion vectors or position deletes | Iceberg's Flink module; Spark's was closed | Built (`convert_equality_deletes`) |
| O11 | Drop deletes that no longer apply to anything | Iceberg (`remove-dangling-deletes`) | Built |
| O12 | `rewrite_manifests`, clustered by partition | Iceberg, Trino, StarRocks | Built |
| O13 | `expire_snapshots` | Iceberg, Trino, StarRocks, DuckDB, S3 Tables | Built |
| O14 | Remove unused schemas and partition specs | Iceberg, Trino (`clean_expired_metadata`) | Built (`clean_expired_metadata`) |
| O15 | `remove_orphan_files` | Iceberg, Trino, StarRocks | Built |
| O16 | `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot` | Iceberg, Trino, StarRocks | Built |
| O17 | `cherrypick_snapshot`, `publish_changes`, `fast_forward` | Iceberg, StarRocks (first and last) | Built |
| O18 | Create, replace and drop branches and tags, with retention | Iceberg, StarRocks, DuckDB (open) | Built |
| O19 | `compute_table_stats`: distinct counts in Puffin | Iceberg, Trino (`ANALYZE`) | Built |
| O20 | `compute_partition_stats` | Iceberg | Built |
| O21 | Move to a newer format version | Iceberg (table property) | Built (`ALTER TABLE .. SET ('format-version' = '3')`) |
| O22 | Move old files to the current partition spec | Iceberg (`output-spec-id`, and compaction by default) | Built, by compaction, with `output-spec-id` |
| O23 | `add_files`, `register_table`, `snapshot`, `migrate` | Iceberg; StarRocks has the first two | The first two built, for Parquet |
| O24 | `ancestors_of` | Iceberg | Built |
| O25 | `create_changelog_view` | Iceberg | Built, also as a function, `table_changes` |
| O26 | `rewrite_table_path` | Iceberg | Built, for versions 2 and 3 |
| O27 | `repair_table`: entries whose sizes, counts or bounds aren't those of the file | Iceberg (new) | Built |
| O28 | Report how much a table needs maintenance | LinkedIn's AutoComp, ClickHouse (proposed) | Built |

`snapshot` and `migrate` take over Hive tables in place and need Spark's catalog, so they have no meaning here.

## Iceberg

Sources: `core/src/main/java/org/apache/iceberg/actions` (planners), `spark/v4.0` (procedures), `RemoveSnapshots`, `ReachableFileCleanup`, `BaseRewriteManifests`, [the procedures' documentation](https://iceberg.apache.org/docs/latest/spark-procedures/) and [the specification](https://iceberg.apache.org/spec/).

### Choosing files

`SizeBasedFileRewritePlanner` and its child for data files:

| Option | Default |
|---|---|
| `target-file-size-bytes` | the table's `write.target-file-size-bytes`, 512 MB |
| `min-file-size-bytes`, `max-file-size-bytes` | 75% and 180% of the target |
| `min-input-files` | 5 |
| `max-file-group-size-bytes` | 100 GB |
| `delete-file-threshold` | none |
| `delete-ratio-threshold` | 0.3, counting only deletes that belong to one file |
| `rewrite-all` | false |
| `max-concurrent-file-group-rewrites` | 5 |
| `partial-progress.enabled`, `.max-commits` | false, 10 |
| `use-starting-sequence-number` | true |
| `remove-dangling-deletes` | false |
| `rewrite-job-order` | none; by bytes or files, up or down |

A file is a candidate when its size is outside the bounds or it has too many deletes. Candidates of a partition are packed into groups. A group is rewritten when it has at least `min-input-files` files, or more than one and over a target's worth of data, or more than `max` bytes, or a file with too many deletes. Files of an older partition spec are grouped as if they had no partition, because their rows may go to several of the new ones.

How many files come out (`expectedOutputFiles`): the remainder becomes a file of its own if it is larger than the minimum, and is otherwise spread over the others if they stay under 110% of the target. A writer may go past the target by half of the way to the maximum, so that a small misjudgement doesn't leave a tiny last file.

### Committing

- The snapshot's operation is `replace`: readers of changes may skip it.
- **The new files get the data sequence number that the table had when the rewrite started.** Equality deletes that others commit meanwhile have a higher number and so still apply to the new files.
- New position deletes or deletion vectors for a replaced file are a conflict, and the group fails. A position in the old file means nothing in the new one.
- The deletion vectors of replaced files go in the same commit.
- When the answer to a commit is lost, nothing is cleaned up, since it may have gone through.
- If the snapshot that the rewrite started from has been expired, it fails with a clear message ([17204](https://github.com/apache/iceberg/pull/17204)).
- In a v3 table each row keeps its `_row_id` and `_last_updated_sequence_number`: a rewrite has to write them into the new files as columns, because it moves rows. Where a file has no such columns, a row's id is the file's `first_row_id` plus its position, and its sequence number is the file's.

### Order

A sort by the table's own order records its `sort_order_id` in the files; any other order records none. When files move to another spec, the sort starts with the partition's transforms. Z-order takes 8 bytes of each column, text included, and interleaves them without looking at the range of values. The Hilbert strategy also uses raw values. Neither can be combined with a sort.

### Delete files

`rewrite_position_delete_files` groups delete files by size like data files, reads them, drops the positions that point at files no longer in the table, and writes them out sorted by path and position. On a v3 table the results are deletion vectors, at most one per data file.

Equality deletes are rewritten only by applying them. Flink has a maintenance task that turns them into deletion vectors: an index from key to position, looked up only for rows with a lower sequence number. v4 no longer allows new equality deletes.

A delete is dangling when no data file it could apply to is left. [17205](https://github.com/apache/iceberg/pull/17205) finds the position deletes among them by comparing what a plan of the table still uses with what the manifests list.

### Manifests

`rewrite_manifests` writes the live entries again, sorted by partition, into manifests of 8 MB (`commit.manifest.target-size-bytes`). Every entry becomes `existing` and keeps its snapshot, its sequence numbers and its `first_row_id`. The commit checks that as many files are live as before.

### Expiring snapshots

- Refused when the property `gc.enabled` is false: another table may share the files.
- Age: 5 days (`history.expire.max-snapshot-age-ms`), and at least one snapshot is kept (`history.expire.min-snapshots-to-keep`). A branch or tag can have its own age and count, and may itself expire (`max-ref-age-ms`); `main` never does.
- What any branch or tag still keeps can't be expired, not even by id.
- The metadata is committed first. Only then are files removed: those reachable from the expired snapshots and from none that is left. If a manifest of a snapshot that is left can't be read, nothing is removed.
- With `clean_expired_metadata`, schemas and specs that no snapshot uses go too.

### Orphan files

- Refused when `gc.enabled` is false.
- Only files older than 3 days, since a running job's files aren't in any snapshot yet. The procedure refuses less than 24 hours.
- `dry_run` lists them only.
- Referenced are: data and delete files, manifests, manifest lists, all metadata files in the log, the version hint and statistics files, of every snapshot.
- The same file may be named in two ways (`s3a://` and `s3://`, another host). By default a mismatch is an error rather than a reason to delete.

## The other engines

**Trino** has `optimize` (files under 100 MB, `sorted_by`, a `WHERE` on partitions), `optimize_manifests`, `expire_snapshots`, `remove_orphan_files` and `drop_extended_stats`. The two that delete files refuse a retention under 7 days unless the administrator lowers it.

**StarRocks** has the same set as `ALTER TABLE … EXECUTE`, and also `fast_forward`, `cherrypick_snapshot`, `add_files` and `register_table`. It works in batches of 10 GB and takes files under 256 MB. Orphans have to be 24 hours old.

**DuckDB Iceberg** has `iceberg_rewrite_data_files`, which can choose files by their deletes ([1816](https://github.com/duckdb/duckdb-iceberg/pull/1816)), expiry ([1341](https://github.com/duckdb/duckdb-iceberg/pull/1341), [1753](https://github.com/duckdb/duckdb-iceberg/pull/1753)) and merging of position deletes ([1871](https://github.com/duckdb/duckdb-iceberg/pull/1871)). What is still open says what went wrong: expiry that ignores branches and tags ([1745](https://github.com/duckdb/duckdb-iceberg/pull/1745)), that doesn't try again after a conflict ([1764](https://github.com/duckdb/duckdb-iceberg/pull/1764)), and that deletes files outside the table's own directories ([1965](https://github.com/duckdb/duckdb-iceberg/pull/1965)).

**ClickHouse** switched its compaction off for a while ([114437](https://github.com/ClickHouse/ClickHouse/pull/114437)): it deleted files that older snapshots still referenced, and it published its result in several steps. Its orphan removal must not start from an old version hint ([114324](https://github.com/ClickHouse/ClickHouse/pull/114324)): files newer than the hint's metadata would all look like orphans. It also has to respect `gc.enabled` ([120306](https://github.com/ClickHouse/ClickHouse/pull/120306)).

**Snowflake** compacts in the background and can apply position deletes as it does.

**S3 Tables** chooses among bin-pack, sort and z-order by itself, for targets of 64 to 512 MB. It keeps at least one snapshot and 120 hours by default, and stops managing snapshots of a table with branches or tags of the user's.

**Databricks** clusters by up to four keys along a Hilbert curve, and does it step by step: files that already belong to a large, finished cluster are left alone, so most runs touch only what is new. Delta's code ranks each column by sampled quantiles (`range_partition_id`) before it mixes bits, so that skewed or narrow columns count as much as others. For one column it sorts plainly.

## Papers and write-ups

**Commutative Compaction** (Douglas and Hellerstein, FORMATS 2026). Deletes that land on the old files during a rewrite can be translated, because the rewrite knows the new place of every old row. A rewrite and a delete then commute, and neither fails. Its cost is a map from old to new positions, needed only when such deletes did land.

**Validating by group.** The other proposal from Iceberg's mailing list, described [here](https://datalakehousehub.com/blog/iceberg-compaction-concurrent-deletion-vectors/), is to plan each group on the newest snapshot just before it runs and to check conflicts for that group alone. The window for conflicts then is one group's run, not the whole job's.

**AutoComp** ([arXiv 2504.04186](https://arxiv.org/abs/2504.04186), LinkedIn). Which tables and partitions to compact first: rank them by the files saved less the cost of the rewrite. With partitions as the unit, they saw no conflicts on the cluster's side.

**Smart compaction** ([arXiv 2608.08639](https://arxiv.org/abs/2608.08639)). Compact a partition when it has more than 4 files at a target of 128 MB and more than 30% fewer files are expected. Larger files aren't always better: a scan of everything can lose parallelism.

**Hilbert or z-order.** A comparison on OLake's blog (olake.io) finds a plain sort best where one column dominates the filters, and Hilbert ahead of z-order where several matter.

## What we build, and where we differ

1. **Iceberg's planner as it is**: its options, defaults and rules for groups and output files.
2. **Statements in Spark's form**, `CALL system.rewrite_data_files(table => 'db.t', …)`, so that existing calls work unchanged.
3. **Each group is planned on the newest snapshot, and deletes that land meanwhile are carried over.** If position deletes or deletion vectors arrive for a file we are replacing, their positions are translated and written as a deletion vector (v3) or a position delete file (v2) for the new file in the same commit. Iceberg Java fails instead. A replaced file that is no longer live is still a conflict, and that group alone is given up.
4. **The starting sequence number**, so that equality deletes that land meanwhile apply by themselves.
5. **Ranks before curves.** Values are ranked by quantiles of the group, then mixed by Hilbert or z-order. The plain sort is used for one column.
6. **Bounded memory.** Bin-pack streams row groups into the output. Sorts spill.
7. **Row lineage kept** in v3 tables.

## Traps

Each comes from a bug or a safeguard above, and each has to have a test.

| # | Trap |
|---|---|
| G1 | A rewrite replaces a file that gained deletes meanwhile, and deleted rows come back |
| G2 | New files get a new sequence number, and equality deletes that landed meanwhile stop applying |
| G3 | Files are deleted before the metadata that drops them is committed |
| G4 | The answer to a commit is lost, and the files of a commit that went through are cleaned up |
| G5 | Expiry ignores branches and tags |
| G6 | A manifest of a kept snapshot can't be read, and its files count as unreferenced |
| G7 | Orphan removal starts from old metadata, or runs beside a writer, and takes files that are about to be committed |
| G8 | The same file under two names counts as an orphan |
| G9 | Statistics files, search indexes among them, count as orphans, or the entry that names one is dropped with an expired snapshot although the index still serves |
| G10 | `gc.enabled=false` is ignored |
| G11 | Row ids change in a v3 table |
| G12 | A rewritten manifest renumbers rows, or gives entries new sequence numbers |
| G13 | Rows of an old partition spec land in a file of the wrong partition |
| G14 | An equality delete is dropped while an older file it applies to is still live, in another partition when the delete's spec has none |
| G15 | Files outside the table's own directories are removed |
| G16 | `sort_order_id` claims an order that the file doesn't have |
| G17 | A copy of a table, whose metadata still names the original: removing "its" files damages the original |
| G18 | A REST catalog that is asked for `snapshots=refs` leaves snapshots out, and their files then look unused |
