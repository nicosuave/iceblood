# Iceberg metadata, commits and compaction

What Iceberg's four implementations, Trino, Delta, Hudi, Paimon and DuckLake do for manifest planning, commit validation, deletes, compaction and layout in December 2026, and where iceblood is behind. It continues [table maintenance](table-maintenance.md), which covers the maintenance procedures and isn't repeated here. The state of each technique is tracked in [research.md](../research.md#commits-and-metadata-layout).

- [Ranking](#ranking)
- [What was measured](#what-was-measured)
- [Commit validation](#commit-validation)
- [Manifests on commit](#manifests-on-commit)
- [Manifest layout and planning](#manifest-layout-and-planning)
- [REST scan planning](#rest-scan-planning)
- [Deletes](#deletes)
- [Format version 4](#format-version-4)
- [Compaction and clustering](#compaction-and-clustering)
- [Small writes](#small-writes)
- [Managed services](#managed-services)
- [Existing rows checked](#existing-rows-checked)
- [Read and set aside](#read-and-set-aside)
- [Limits and sources](#limits-and-sources)

**Evidence.** *Measured* and *reproduced* mean runs of iceblood at `fee043c`, a release build on 4 cores with tables in a local directory, by the scripts named. *Read* means source code at the commits under [Sources](#limits-and-sources). *Authors* marks figures from papers, pull requests and vendors that were not reproduced.

## Ranking

By expected gain for remote Iceberg tables. The first two rows are correctness defects and come first regardless of speed.

| | Gap | Effect today | Source to follow | Evidence |
|---:|---|---|---|---|
| 1 | `expire_snapshots` with `clean_expired_metadata` removes schemas that live equality deletes need | Every later scan of the table fails | Iceberg PR [19457](https://github.com/apache/iceberg/pull/19457) (open) | Reproduced |
| 2 | `rewrite_data_files` doesn't converge for groups between one and about 1.5 times the target size | The same files are rewritten on every run | Iceberg issue [19142](https://github.com/apache/iceberg/issues/19142), PR [19163](https://github.com/apache/iceberg/pull/19163) | Reproduced |
| 3 | Any concurrent commit restarts `UPDATE`, `DELETE` and `MERGE` | A 0.7 s `UPDATE` takes 3 to 23 s, or fails after 30, while another writer appends to a different partition | `CommitValidator` (Iceberg Java) | Measured |
| 4 | Manifests of 8 MB can't be pruned within, and are decoded by one worker | A query on one partition: 90 ms with one 0.9 MB manifest, 17 ms with ten clustered ones | Paimon's manifest sort and block sidecars; Delta's 50,000 entries a leaf | Measured |
| 5 | A commit that removes a file reads and decodes every live manifest | One-row `DELETE`: 41 manifests read, where the matching `SELECT` reads one | `ManifestFilterManager` (Iceberg Java) | Measured |
| 6 | Merging on commit joins manifests in arrival order and ignores `commit.manifest.*` | Undoes `rewrite_manifests`; an outlier partition value makes a manifest unprunable | `ManifestMergeManager`; Paimon `ManifestFileSorter` | Read |
| 7 | Concurrent deletion vectors for one data file always conflict | Statements on different rows of one file run again | Iceberg PR [17754](https://github.com/apache/iceberg/pull/17754) (open), issue [18020](https://github.com/apache/iceberg/issues/18020) | Read |
| 8 | A retried commit writes all its manifests again | More bytes and time inside the window in which others can commit | Sequence number inheritance, manifests cached across attempts | Read |
| 9 | Clustering starts over or not at all: no record of which files belong to a finished cluster | Repeated `rewrite-all`, or unclustered large files are left | Delta `ZCube`; WAIR ([2602.23289](https://arxiv.org/abs/2602.23289)) | Read |
| 10 | Compaction of files that are already sorted sorts them again | CPU, memory and spilling that a k-way merge avoids | Iceberg PR [16305](https://github.com/apache/iceberg/pull/16305) (open) | Read |
| 11 | Format version 4 can't be read | None yet: no engine writes it by default | Iceberg's specification, now merged | Read |

## What was measured

`tests/writes/metadata_costs.py` measures the first three tables, `tests/nested/keydrop.py` reproduces the lost schema.

**Row changes under concurrent appends.** `UPDATE t SET v = sqrt(v) + 1 WHERE p = 1 AND id % 3 = 0` over 6 million rows of partition 1, format version 3, while another process inserts one row at a time into partition 2:

| Pause between appends | Result of the `UPDATE` | Appends meanwhile |
|---|---|---:|
| No appends | Done in 0.8 s | 0 |
| 0.5 s | Failed after 30.0 s; done in 8.1 s; done in 22.6 s | 59, 16, 44 |
| 0.2 s | Failed after 34.7 s | 164 |

Whether an attempt fits between two appends is chance, so the runs vary: an earlier one with a pause of 0.5 s was done in 3.0 s. Every attempt scans, joins and writes its data files again, and removes those of the attempt before. On object storage an attempt takes longer, so the interval between appends that starves a statement grows with it.

**Manifests read by a delete.** 40,000 files in 40 manifests, one per 1,000 partitions, version 3. Manifests counted by `strace`:

| Statement on one row of one partition | Median | Manifests read |
|---|---:|---:|
| `SELECT count(*)` | 9 ms | 1 |
| `DELETE` | 167 ms | 41 |

The `DELETE` also writes a deletion vector, a manifest, a list and the metadata, so not all of the difference is reading. When the manifests of the other partitions are moved away, the `SELECT` still works and the `DELETE` fails.

**Manifest size and clustering.** 120 appends, each to 400 random partitions of 1,000 and to one outlier, about 48,000 files. The query counts the rows of one partition:

| `commit.manifest.target-size-bytes` | State | Manifests | Bytes | Manifests read | Median |
|---|---|---:|---:|---:|---:|
| 8 MB (default) | As appended | 21 | 0.63 MB | 21 | 113 ms |
| 8 MB (default) | After `rewrite_manifests` | 1 | 0.94 MB | 1 | 90 ms |
| 64 kB | As appended | 21 | 0.63 MB | 21 | 97 ms |
| 64 kB | After `rewrite_manifests` | 10 | 1.00 MB | 1 | 17 ms |

The entries have few statistics, as the tables have two columns. With 100 columns a manifest of 8 MB holds fewer entries. The property that matters is entries a manifest, not bytes.

## Commit validation

`commit_work` in `pkg/ledger/snapshot.blood` lets only pure appends move onto a new parent. For anything else a changed parent snapshot is a conflict, and `amend` runs the statement again, up to 30 times.

Iceberg Java, PyIceberg 0.12 and iceberg-go validate against history instead. When the branch has moved, they walk the snapshots between the base and the new head and look only at the manifests that those snapshots added (`CommitValidator`, `validate.py`, `conflict_validation.go`):

| Check | Looks at | Conflict when | Skipped when |
|---|---|---|---|
| Added data files | Snapshots that append or overwrite | A new file may match the statement's filter, by partition and bounds | Isolation level `snapshot` |
| Added deletes for replaced files | Snapshots that overwrite or delete | A new position delete, equality delete or vector applies to a file this commit removes | The commit removes no data file |
| Added vectors | Same | A new vector is for a data file that this commit has a vector for | See [concurrent vectors](#deletes) |
| Referenced data files | Snapshots that overwrite, replace or delete | A file that this commit's position deletes name is gone | The commit adds no position deletes |

If all pass, the data files, delete files and vectors already written are kept and only manifests, list and metadata are produced again.

Safeguards, all of them in at least one source:

- The base snapshot must still be an ancestor of the head. After a rollback or an expiry the history can't be enumerated and the statement has to run again (`ErrCommitDiverged` in Go).
- The conflict filter is the whole condition under which a row is read, partition values included. A `MERGE` with `WHEN NOT MATCHED` reads the keys of the entire target, so without a filter on the target any append conflicts under `serializable`.
- Snapshots with `replace` add no rows, but they move them. A commit that deletes rows by position from a replaced file still conflicts.
- Copy-on-write must also look for concurrent *equality* deletes whose keys lie outside the filter. Otherwise the rewritten file gets a newer sequence number and the deleted rows come back (Iceberg PR [18846](https://github.com/apache/iceberg/pull/18846), open). iceblood is safe from it today, because it runs again; the check has to come with validation.
- A changed schema or partition spec means running again.
- `write.delete.isolation-level`, `write.update.isolation-level` and `write.merge.isolation-level` default to `serializable`. iceblood ignores them.
- Other tables that the statement reads are read as of the first attempt. That is snapshot isolation for them, as in Iceberg.

What the others do:

- **Delta** (`ConflictChecker.scala`, open source): files added by the winner are matched against the read predicates, files removed against the files read and removed. Its default, `WriteSerializable`, ignores blind appends entirely. Databricks' row-level concurrency, where only changes to the same row conflict, is documented but closed source.
- **Hudi** (`SimpleConcurrentFileWritesConflictResolutionStrategy`): two commits conflict when the sets of file groups they change intersect. There is no predicate check.
- **DuckLake** (`CheckChangeConflicts`): coarser than Iceberg. A delete conflicts with any insert into the same table, though deletes from different files don't conflict with each other.
- **Paimon** (`ConflictDetection.java`): merges the entries of the changed partitions with the commit's own and fails when a file to be deleted is gone. A retry reads only the changes since the previous attempt. That is worth copying: the snapshots an attempt has validated need no second look.

Expected effect: a statement whose filter is disjoint from the concurrent commits costs one execution and one extra commit. Statements that truly conflict cost what they cost now.

## Manifests on commit

**Finding the entries to remove.** `draft` calls `read_all_records` on every live manifest when a commit removes anything, data and delete manifests alike. In format version 3 a second `DELETE` on a data file replaces its vector, so nearly every row-level change on a mature table takes this path. `ManifestFilterManager` in Iceberg:

1. If the location of the manifest is known for every file to remove, only those manifests are opened (`trustManifestReferences`).
2. Otherwise a manifest is skipped when its partition summary excludes all partitions of the removed files, or its content type is wrong.
3. The rest are streamed until the first hit, and only then rewritten.
4. Filtered manifests are kept across attempts, by the manifest they came from.

The scan knows the manifest of each file it lists, so the first rule covers nearly all of iceblood's changes. The safeguard is a manifest that has been merged away since: its files are then looked for by the second rule, never assumed to be gone. iceberg-rust identifies a vector by path, offset *and* length, since one Puffin file holds many (`RemovedFileIdentity`). iceblood uses path and offset, which is enough.

**Reusing manifests across attempts.** `stamped` writes the snapshot id into each new entry, and a new attempt takes a new id, so all new manifests are encoded and uploaded again. Iceberg leaves snapshot id and sequence number null in added entries and lets readers inherit them from the manifest list, so added manifests are written once. iceberg-rust and PyIceberg keep the snapshot id for all attempts; PyIceberg uses it as the idempotency key when an answer is lost. Two safeguards: entries of *existing* and *deleted* status can't inherit and must carry their numbers; and Iceberg PR [19187](https://github.com/apache/iceberg/pull/19187) fixes a staged manifest whose inherited fields were changed by a failed attempt.

**Many files in one commit.** All added files of a commit go to a single manifest per spec. Iceberg splits them into groups of at least 10,000 files and writes the groups in parallel. A large partitioned load therefore creates one large manifest in iceblood, which later queries can neither prune nor decode in parallel.

**Merging.** `join_small` starts at 100 manifests smaller than 8 MB, like Iceberg, but differs in four ways:

| | Iceberg | iceblood |
|---|---|---|
| Limits | `commit.manifest.target-size-bytes`, `min-count-to-merge`, `commit.manifest-merge.enabled` | Constants. The size property applies to `rewrite_manifests` only |
| Bins | Packed from the oldest, order kept; a bin below the count is left only if it holds the new manifest | All small manifests at once |
| Parallelism | One task a bin; PR [18076](https://github.com/apache/iceberg/pull/18076) (open) also reads a bin's manifests concurrently | Read together, encoded one after another |
| Retries | Merged manifests cached by their inputs | Merged again |

Because the limits are constants, 100 small clustered manifests are joined into 8 MB ones again, in the order in which they were listed.

## Manifest layout and planning

A manifest is skipped by the partition summary in the manifest list, which is one range per partition field. Two things defeat it: entries of many partitions in one manifest, and a single outlier, such as a row dated 1970, which widens the range to cover everything. Once a manifest is opened, all of it is fetched and decoded.

**Paimon** has gone furthest here (`paimon-core`, `operation/ManifestFileSorter.java`, `manifest/ManifestSidecar.java`):

- `manifest-sort.enabled` (off by default) treats manifests as sorted runs of an LSM tree, keyed by partition. A commit rewrites only runs that overlap, up to `manifest-sort.max-rewrite-size` (256 MB), so the cost of one commit is bounded.
- `manifest.sidecar.enabled` writes a second file for each manifest with offset, length, record range, distinct partitions, buckets and row id ranges of each Avro block. A reader fetches only matching blocks. The sidecar has a checksum, and any part of it may be missing, in which case the block is read.
- `manifest.merge-optimize.enabled` (on by default) copies compressed Avro blocks into the new manifest where no entry in them was deleted.

For Iceberg tables the first idea applies as it is: manifests may hold entries in any order. The second needs a file of our own that other writers don't maintain; the footer of a Puffin statistics file could carry it. Before that, smaller clustered manifests give most of the effect with nothing but standard files, as measured above.

**Recommendation.** In `rewrite_manifests` and in the merge on commit:

1. Sort entries by partition and cut manifests by entry count as well as by size. About 5,000 entries is a starting point: the measured case has 48,000 entries in ten manifests. Below that the requests for an unfiltered scan dominate: at 50,000 files, 10 manifests are one round trip of parallel reads.
2. Cut at large gaps between neighbouring partition values, so that outliers get manifests of their own.
3. On commit, rewrite only manifests whose ranges overlap, with a limit on bytes.

Delta's implementation of the version 4 tree limits a leaf manifest to 50,000 entries (`amt.entriesPerLeaf`). Its leaves are Parquet and can be read by column, so they tolerate more entries than Avro.

**Decoding.** An Avro manifest is a sequence of independently compressed blocks, so one large manifest can be decoded by several workers. iceblood decodes a manifest in one task. Parallel decoding helps tables that other engines wrote and that nobody maintains, and is independent of the layout changes.

**Pruning.** Rules of Trino's `IcebergSplitSource`:

- A range on the source column of a `bucket` transform is expanded into its discrete values, if there are at most `max(4 × buckets, 1000)`. iceblood does this too: `id BETWEEN 100 AND 102` on 32 buckets opened two of 32 files.
- `LIMIT` without a filter stops listing once the files *without deletes* hold enough rows. Iceberg PRs [18715](https://github.com/apache/iceberg/pull/18715) and [19104](https://github.com/apache/iceberg/pull/19104) (open) bring that to Java. iceblood does it in turns (I17), but not when the table has deletes.

Iceberg PR [18604](https://github.com/apache/iceberg/pull/18604) derives bounds of a source column from a monotonic partition transform when the entry has no bounds of its own. `day(ts) = 2026-12-24` bounds `ts`, which helps files written without statistics.

**Metadata JSON.** iceberg-go parses each snapshot only when it is asked for: `deferred_snapshots.go` keeps the raw array and an index of ids. iceblood asks the catalog for referenced snapshots only (I7), which avoids the transfer as well, but a table in a directory, or a catalog without that option, still has all snapshots parsed.

**Position deletes in memory.** Iceberg [18359](https://github.com/apache/iceberg/pull/18359) cut the delete index from 1,908 to 596 bytes per position delete file, after 4.3 million of them held 9.7 GB on a Trino coordinator (authors). iceberg-go builds an interval tree over the key bounds of equality deletes once a partition has 256 of them, instead of testing each delete file against each data file. iceblood tests them pairwise.

## REST scan planning

I14 dropped catalog-side planning after measuring that 50,000 files are planned here in 104 ms. That still holds for speed. What changed in 2026:

- Iceberg Java, PyIceberg (`catalog/rest/scan_planning.py`) and iceberg-go (`scan_planning_remote.go`) have clients. DuckDB Iceberg has one too.
- Governed catalogs use it to enforce row filters and column masks. For such a table it is the only way in.
- iceberg-go's automatic mode uses remote planning only if *all* its endpoints are advertised (`plan`, fetching a result, fetching tasks): once a server answers `submitted`, there is no safe way back to local planning. Which catalogs really serve the endpoint wasn't tested here.

So it is worth building for access, not for speed. Rules from the specification: a `plan-id` may expire; results come in `plan-tasks` that can be fetched in parallel; an unfinished plan should be cancelled; residual filters still have to be applied; storage credentials in the answer replace those of the table.

**Idempotency-Key.** The REST specification has the header on all changing requests, with `idempotency-key-lifetime` in the catalog's configuration. A retry with the same key gets the first answer. iceblood settles lost answers by looking whether the commit was made (W14), which works with every catalog. The key would shorten that path where it is advertised. Iceberg [18070](https://github.com/apache/iceberg/pull/18070) stops retrying when the advertised lifetime is over, since a later retry could apply the change twice.

## Deletes

**Concurrent vectors.** Version 3 allows one vector per data file, so two statements that delete *different* rows of one file conflict in every Iceberg engine today. PR [17754](https://github.com/apache/iceberg/pull/17754) merges the concurrent vector into the new one at commit, if all of these hold:

- The commit adds and removes no data files, and the caller did not ask for `validateNoConflictingDeleteFiles`.
- The concurrent snapshot is a delete, not an overwrite.
- No data file that matches the filter was added meanwhile.
- On another retry the merged Puffin file is dropped and made again.

Issue [18020](https://github.com/apache/iceberg/issues/18020) extends it to `UPDATE` and `MERGE`. With *base*, *ours* and *theirs* as sets of deleted positions, the statements touch different rows if `(ours ∩ theirs) − base` is empty, and then the union is right for snapshot isolation. For serializable isolation the rows *read* count too. A row that an `UPDATE` or a `DELETE` read but left alone doesn't matter, since its removal changes nothing in what the statement does; for a `MERGE` that inserts what it didn't find it does. iceblood merges by these rules (MW10).

**Equality deletes.** Version 4 forbids new ones. Flink's conversion task (`EqualityConvertPlanner`, `EqualityConvertPKIndex`) keeps an index from key to position in its state and writes vectors. iceblood's `convert_equality_deletes` (U10) finds rows by reading the keys. An index only pays for a process that keeps running.

**Expiry and equality deletes.** An equality delete names field ids, and their types come from the schemas in `metadata.json`. After `DROP COLUMN k` and an expiry that keeps one snapshot, `unused_parts` in `pkg/ledger/expire.blood` counts only the `schema-id` of kept snapshots, removes the older schema, and no reader can decode the delete any more. The delete itself is still live. Iceberg Java has the same defect. PR 19457 keeps, for each field id in `equality_ids` of a live equality delete in any kept snapshot, a schema that has the field. Delete manifests need reading only when a schema is about to be removed.

## Format version 4

The adaptive metadata tree is no longer only a proposal. Its text was merged into Iceberg's specification between October and December 2026 ([16025](https://github.com/apache/iceberg/pull/16025), [16425](https://github.com/apache/iceberg/pull/16425), [17783](https://github.com/apache/iceberg/pull/17783), [18585](https://github.com/apache/iceberg/pull/18585)), though the specification still calls version 4 under development and not adopted. Java's main branch reads it, plans over it, and writes appends only. Delta adopts the same tree as its `adaptiveMetadata` feature ([RFC](https://github.com/delta-io/delta/blob/master/protocol_rfcs/iceberg-v4-metadata.md)), with a reader and an incremental writer as a preview feature.

| Part | What it changes for a reader | What we should prepare |
|---|---|---|
| Root manifest in Parquet instead of the manifest list; may hold data files itself | One round trip less for small tables | The reader of metadata must accept both |
| Leaf manifests in Parquet, `content_stats` as typed structs for each column | Planning reads only the statistics of the filtered columns | Pruning over column vectors, not over an `Entry` for each file (I3, I5) |
| Vector as a struct within the data file's entry | No join of deletes with data files | A file's deletes as part of its record |
| Manifest vector: a bitmap of entries that no longer count | A delete doesn't rewrite the leaf | Positions of entries kept from planning to commit; the same thing gap 5 needs |
| `tight_stats` | Exact `MIN` and `MAX` from metadata, where bounds were allowed to be loose before | Never trust version 3 bounds in that way |
| Column files | New values of some columns beside the old data file, joined by position | A scan unit made of several files |
| Relative paths | Tables can be moved | Paths resolved in one place |

Recommendation: change I16 from "until the format settles" to building the *reader* on top of the Parquet scanner once Iceberg's reference tests are published, and the writer after adoption. Delta's rules contain safeguards that the specification leaves implicit: a leaf's aggregated statistics are stale once it has a manifest vector, so `tight_stats` must become false; and positions remembered from planning are valid only for the tree they were read from.

## Compaction and clustering

**Convergence.** `worth` takes a group when its bytes exceed the target, and `outputs` then makes two files of it. Two files of 60% of the target give two files of 60%. At the default target of 512 MB, two files of 322 MB in a partition are rewritten by every scheduled call. The files are candidates because they are below 75% of the target. A group chosen for size alone should be rewritten only if it ends up with fewer files. Groups with files that are too large, or with worn files (delete thresholds), or under `rewrite-all`, are exempt.

**Merging sorted files.** When all inputs of a group carry the table's `sort_order_id`, PR [16305](https://github.com/apache/iceberg/pull/16305) (open) merges them k ways: no shuffle, no spilling, memory of one batch per input. Files are ordered by the lower bound of the first key, so that a file is opened only when the merge reaches it. Safeguards: every input must have been written in exactly that order, else the group is sorted; deletes only drop rows and keep the order; the number of open inputs is limited. DuckLake makes a related saving without an order: files adjacent in row ids are concatenated and keep their implicit ids, so none are stored.

**Which files to cluster.** Delta's `OPTIMIZE` on a clustered table tags each output with a cluster id (`ZCube`). Clusters below the target size are taken up again together with new files; larger ones, and a cluster that is alone, are left. The tag also records the columns, so changed keys start over. Iceberg has no such field, but a snapshot property or a Puffin blob could name the finished files. That resolves the difference noted in U7.

**Workload-aware reclustering.** WAIR ([2602.23289](https://arxiv.org/abs/2602.23289)) observes that only files *partially* covered by a query's range can be pruned better. It counts for each file how often it was at a boundary and how much of it the query needed, and reclusters only files whose saved reading exceeds the cost within a window, with a limit on the debt. Authors, on a DuckDB prototype: 61% less time on TPC-H and 60% on DSB than without reclustering, for 13% of the cost of a full sort. It needs counters for each file that outlive a query, which iceblood doesn't keep; `maintenance_report` would be their consumer.

**Smaller items.**

- `max-file-group-input-files` ([17544](https://github.com/apache/iceberg/pull/17544)) limits the *number* of files in a group. A group of 100 GB in files of 100 kB has a million inputs.
- Groups of a partial rewrite committed under one lock lost work to each other in 54 of 75 runs in Iceberg PR [17986](https://github.com/apache/iceberg/pull/17986) (authors), which now prepares manifests concurrently and serialises only the commit.

## Small writes

| System | Technique | Limits in the source |
|---|---|---|
| DuckLake | Inserts of at most 10 rows (`data_inlining_row_limit`) are stored in the catalog database and flushed to Parquet later; so are deletes | Not on branches; not for types the catalog database can't hold |
| Hudi | Metadata table: a merge-on-read table with file listings, and optionally column statistics, record and secondary indexes | The defaults of the column statistics depend on the engine; at most 32 columns |
| Raven ([2611.15975](https://arxiv.org/abs/2611.15975)) | File lists in PostgreSQL, statistics in the lake | Authors: from 87 to 140 transactions a minute on Iceberg |
| Iceberg version 4 | Files listed directly in the root manifest | A single metadata file a commit |

None of the first three can be applied to a table that other Iceberg engines read. The remedy within the format is fewer commits: group concurrent `INSERT`s of one `iceblood serve` process into one snapshot, as ClickHouse's asynchronous inserts do for parts. Each statement is answered only once the joint commit is made. That needs care with transactions and with `RETURNING`, and is not ranked, since we have no workload that asks for it.

## Managed services

From documentation; all closed source.

| Service | What it does | Consequence for us |
|---|---|---|
| S3 Tables | Compacts to 512 MB by default (64 to 512), by sort when the table has an order; expires after 120 hours with one snapshot kept; removes unreferenced files after 3 days | Its compaction conflicts with row changes, so gap 3 shows on every such table. No rewriting of manifests is documented, so `rewrite_manifests` stays the user's task. Snapshot management stops for a table that has branches, tags or `history.expire.*` properties |
| Databricks | Liquid clustering, row-level concurrency, predictive optimization | `OPTIMIZE` and row changes don't conflict there, which U3 matches from one side |

## Existing rows checked

| Row | Finding |
|---|---|
| I14 | The conclusion on speed stands. Restricted tables are the reason to build it |
| I15 | Stale: U23 built it |
| I16 | The specification's text has settled enough to read; see above |
| W6 | The row names Iceberg's serializable isolation as the source of conflicts with *any* commit. Iceberg conflicts only with matching files. The difference is larger than the row says |
| U1 | Follows `SizeBasedFileRewritePlanner`, its convergence defect included |
| U4 | A failed part is counted, not retried. Unchanged |
| U12, `join_small` | Built, but the merge on commit ignores the property that `rewrite_manifests` honours |
| U13, O14 | `clean_expired_metadata` lacks the equality delete safeguard |
| U15 | "Writing to a branch isn't there yet" is stale: U24 built it |

`id BETWEEN` on a `bucket` partition was expected to be a gap and isn't one. Three defects fixed or open in other implementations were looked for and not found here: bounds of equality deletes compared on columns other than their keys ([18338](https://github.com/apache/iceberg/pull/18338)); dangling deletes judged without the files that the same rewrite adds ([19586](https://github.com/apache/iceberg/pull/19586)), as iceblood removes them in a later commit; and expiry removing a Puffin file of which one vector is still live ([18408](https://github.com/apache/iceberg/pull/18408)), as it computes what is reachable by file. This is from reading, not from tests.

## Read and set aside

- **A persisted compaction map** (Iceberg development list, November 2026): replaced files keep a note of where their rows went, so that a *later* row change can follow them. Valuable when another engine compacts, but it needs a field in the format. Our own compaction needs none.
- **Secondary indexes in the catalog** ([16961](https://github.com/apache/iceberg/pull/16961), open): a specification without an implementation.
- **HyperLogLog blobs** ([18513](https://github.com/apache/iceberg/pull/18513), open): theta sketches already serve (I11, U16).
- **Hudi's record index**: finds a key's file without a scan. Only for tables with a key and many point updates.
- **Paimon's block-copying merge**: saves CPU at commit, while decoding for the partition sort needs the entries anyway.

## Limits and sources

- Measurements used local files, so they show CPU and the number of files, not round trips. The table sizes are ours. One machine, few repetitions, as given.
- Nothing recommended here was built or tried. The gain from commit validation follows from the measured cost of an attempt.
- The paper on Commutative Compaction couldn't be opened, so it isn't cited for figures. Mailing-list posts were read in the archive.
- Spark's planner, Snowflake, BigQuery and Unity Catalog were not read in source, the last three because it isn't public.

| Source | Commit |
|---|---|
| [apache/iceberg](https://github.com/apache/iceberg) | `9b1c132691bd` |
| [apache/iceberg-rust](https://github.com/apache/iceberg-rust) | `892e78ad1e3d` |
| [apache/iceberg-python](https://github.com/apache/iceberg-python) | `ee2dbd1ef9ec` |
| [apache/iceberg-go](https://github.com/apache/iceberg-go) | `9aaf0b92b738` |
| [apache/paimon](https://github.com/apache/paimon) | `12d1e29825b2` |
| [apache/hudi](https://github.com/apache/hudi) | `0c99962b352f` |
| [duckdb/ducklake](https://github.com/duckdb/ducklake) | `f2a9041bd808` |
| [delta-io/delta](https://github.com/delta-io/delta) | `23b60cca4848` |
| [trinodb/trino](https://github.com/trinodb/trino) | `cd897675c25a` |
