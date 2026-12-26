# The Iceberg specification and what tests it

Each requirement of [the table specification](https://github.com/apache/iceberg/blob/810f7d3acf6937e98ef406ea2845193fc19ca0c6/format/spec.md) for versions 1 to 3, in its order, and the test that fails if iceblood breaks it. **None** means that no test does. Version 4 isn't implemented and isn't listed.

*Write* is about tables that iceblood writes, *read* about tables of others. Tests, all in this folder unless a path says otherwise:

- `spec:name` is a check of `spec.py`, made on every table of `writes.py` (written by iceblood) and `foreign.py` (written by Spark, Trino, PyIceberg and Flink, then changed by iceblood).
- `change:name` is a check of `history.py`, made on every pair of successive metadata files of those tables.
- **mixed** is `mixed.py`: iceblood, Spark, Trino, PyIceberg and Flink change the same table in random turns, and all read it after each. It makes both kinds of checks too, and stands below only where the other two scripts don't reach.
- **forbidden** is `crafted.py forbidden`: what the specification forbids writers is refused and leaves the metadata as it was.
- **writes** and **foreign** are the rows: DuckDB, holding the same rows, says what each reader should have found.
- **metadata**, **vectors**, **variants** and **duckdb** are `metadata_files.py`, `vectors.py`, `variants.py` and `duckdb_iceberg.py`.

## Schemas and types

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Primitive types up to v2 | 1 2 3 | `spec:parquet.types`, writes | foreign, duckdb |
| `timestamp_ns`, `timestamptz_ns` | 3 | `spec:schema.v3-types`, `spec:parquet.types` | foreign, duckdb |
| `unknown` is optional and all null | 3 | `spec:schema.unknown-optional` | duckdb |
| `variant` | 3 | `../variant/write.py` | variants |
| `geometry`, `geography` with CRS and edges | 3 | `../variant/geo.py` | duckdb |
| Structs, lists and maps, with an id for each part | 1 2 3 | `spec:parquet.field-ids`, writes | foreign, `../nested` |
| Ids are unique in a schema; `last-column-id` is the highest | 1 2 3 | `spec:schema.unique-field-ids`, `spec:metadata.last-column-id` | not checked, first one wins |
| A new column gets an id that no schema had before | 1 2 3 | `change:new-field-ids` | does not apply |
| Schemas never change once written | 1 2 3 | `change:schemas-stay` | does not apply |
| `initial-default` and `write-default` | 3 | `spec:schema.v3-defaults`, writes, evolved | evolved, duckdb, `../nested/dflt.py` |
| `initial-default` never changes, `write-default` may | 3 | `change:initial-default-stays`, mixed | mixed |
| A new required column has both defaults, and neither is null | 3 | `change:new-required-has-default`, forbidden. Allowed without them while the table has no snapshot, so no row could miss the value | does not apply |
| Defaults of `variant`, `geometry`, `geography` and `unknown` are null; none before version 3 | 2 3 | forbidden | not checked |
| A required column may become optional; the reverse is not evolution | 1 2 3 | `change:required-only-relaxed`. `SET NOT NULL` is allowed after a scan that finds no null: `pkg/engine/alter_tests.blood` | read as optional |
| Types of version 3 only in version 3 | 2 | forbidden, `spec:schema.v3-types` | duckdb |
| Default of a struct's field where the struct is there | 3 | `pkg/scan` "a field added since has its default", evolved | evolved, duckdb |
| Promotions: int to long, float to double, wider decimal | 1 2 3 | writes, `change:promotion`; all others are refused or make a new column: forbidden | foreign, duckdb |
| Promotion of `date` to `timestamp` and `timestamp_ns` | 3 | `pkg/tabular` "bounds from before a column of dates" | the same |
| No promotion that changes a partition value | 1 2 3 | crafted, `pkg/engine/alter_tests.blood` | crafted: read all the same |
| Columns are found by id after rename, reorder, drop, add of the same name | 1 2 3 | writes | foreign, duckdb |
| Column projection: identity partition value, name mapping, default, null, in this order | 1 2 3 | does not apply | duckdb; all four at once: crafted |
| A file with another nested shape than the schema's is an error | 1 2 3 | does not apply | duckdb, `pkg/engine/alter_tests.blood` |
| Identifier fields are required, primitive, not float or double | 1 2 3 | `spec:schema.identifier-fields`, on tables that Flink made; iceblood sets none | not checked |
| Reserved ids of metadata columns | 1 2 3 | `spec:delete.position-columns` | foreign |

## Row lineage

| Requirement | Versions | Write | Read |
|---|---|---|---|
| `next-row-id`, `first-row-id`, `added-rows` of table and snapshot | 3 | `spec:metadata.required`, `spec:snapshot.added-rows` | metadata |
| `first_row_id` of data manifests, none for deletes | 3 | `spec:row-ids.manifests-have-one`, `spec:row-ids.no-deletes` | foreign |
| A snapshot's `first-row-id` is the table's `next-row-id`, which then grows by at least the rows added | 3 | `change:first-row-id`, `change:next-row-id` | does not apply |
| Existing files keep an explicit `first_row_id` | 3 | `spec:row-ids.existing-have-one` | foreign |
| A changed row keeps `_row_id` and gets a new `_last_updated_sequence_number` | 3 | writes, foreign: Spark reads both before and after each statement | foreign, writes: `virtual` compares both columns, `filename` and `file_row_number` with Spark's metadata columns; `pkg/engine/virtual_columns_tests.blood` |
| A row that is only moved, by compaction or beside a changed one, keeps both columns | 3 | `lineage` in `tables.py`: writes, foreign, mixed | foreign |
| `next-row-id` starts at 0 on upgrade | 3 | `change:row-ids-start-at-0` | does not apply |
| Upgraded tables: null until the first commit in version 3 | 3 | writes | foreign |

## Partitioning and sorting

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Identity, bucket, truncate, year, month, day, hour, void | 1 2 3 | `spec:partition.values` (PyIceberg's transforms), `spec:partition.void-null` | foreign with 400 filters a state |
| 32-bit hash of Appendix B | 1 2 3 | `pkg/tabular` "bucket hashes match the spec's examples" | the same, foreign |
| Truncate below the least number of the type | 1 2 3 | skipped by `spec:partition.values`: Java wraps round, the text doesn't say; crafted | crafted: wrapped round, stopped at the least number, or left as it is |
| Unknown transforms are ignored for filters | 1 2 3 | refused: crafted | crafted |
| Transforms with several sources (`source-ids`) | 3 | not implemented, refused: crafted | crafted |
| Partition fields have unique ids, at least 1000 | 2 3 | `spec:partition.field-ids`, `spec:partition.field-id-reuse` | foreign |
| An equal spec is used again, not written twice, and an equal field keeps its id | 2 3 | `change:no-equal-spec`, `change:partition-field-ids` | does not apply |
| Specs and sort orders never change once written | 1 2 3 | `change:specs-stay`, `change:orders-stay` | does not apply |
| Transforms only of the types that have them, sources that are primitive and not inside lists or maps | 1 2 3 | forbidden | not checked |
| Names are unique, in the whole history for Spark's sake | 1 2 3 | `spec:partition.unique-names`, `pkg/engine/alter_tests.blood` | does not apply |
| Evolution: old files keep their spec | 1 2 3 | writes | foreign, duckdb |
| Dropped source columns of old specs | 1 2 3 | writes | duckdb, metadata |
| Sort orders: direction, null order, order 0 is unsorted | 1 2 3 | `spec:sort.fields`, `spec:sort.order-zero-unsorted`, `spec:file.sort-order-id` | writes, foreign: `ORDER BY` |
| Rows of a file are in the order it claims | 1 2 3 | `spec:file.rows-in-order`, `../writes` | `ORDER BY` checks the rows it reads: writes and foreign compare 68 orders a state, crafted has a file in another order |

## Manifests and manifest lists

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Fields, their ids, required or optional by version | 1 2 3 | `spec:manifest.fields`, `spec:data-file.fields`, `spec:manifest-list.fields` | foreign |
| Key-value metadata of manifests | 1 2 3 | `spec:manifest.metadata` | foreign |
| Partition struct has the spec's field ids | 1 2 3 | `spec:manifest.partition-type` | duckdb |
| Status, and the snapshot that added or deleted | 1 2 3 | `spec:entry.added-by`, `spec:entry.deleted-by` | foreign |
| Sequence numbers are inherited by added entries only | 2 3 | `spec:entry.inherited-only-when-added`, `spec:entry.sequence-number` | foreign, duckdb |
| A file is live once in a snapshot | 2 3 | `spec:manifest.unique-files` | duckdb |
| Record count, size, format, split offsets | 1 2 3 | `spec:file.record-count`, `spec:file.size`, `spec:file.format`, `spec:file.split-offsets` | crafted: false ones never change rows, though counts answered from manifests believe the record count, as in Java |
| Value, null and NaN counts | 1 2 3 | `spec:metrics.value-counts`, `spec:metrics.null-counts`, `spec:metrics.nan-counts` | foreign: filters |
| Bounds hold all values, without NaN, `-0.0` below `0.0` | 1 2 3 | `spec:metrics.bounds`, `spec:metrics.bounds-no-nan`, `spec:metrics.bounds-form` | foreign: filters |
| No bounds inside lists and maps | 1 2 3 | `spec:metrics.no-bounds-in-lists` | duckdb |
| Bounds of `geometry`, `geography` | 3 | crafted: two to four dimensions, NaN, empty ones, only points on a globe | duckdb; crafted: a box over the meridian of 180 degrees |
| Bounds of `variant` | 3 | `pkg/tabular` "bounds of a variant's fields rule out files" | the same |
| Column sizes | 1 2 3 | counted, not compared | does not apply |
| `equality_ids`, no sort order for position deletes | 2 3 | `spec:file.equality-ids`, `spec:file.no-sort-order-of-deletes` | foreign |
| Lengths, counts, partition summaries, `min_sequence_number` of a manifest list | 1 2 3 | `spec:manifest-list.*` | foreign, duckdb |
| `key_metadata` | 1 2 3 | not implemented | encrypted tables are refused: metadata |

## Snapshots and metadata

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Members required by version | 1 2 3 | `spec:metadata.required`, `spec:snapshot.required` | metadata: each one left out |
| `schema`, `partition-spec` and `manifests` only in version 1 | 1 2 3 | `spec:metadata.dropped-in-v2`, `spec:snapshot.no-manifests-in-v2` | metadata, `pkg/iceberg` "may name its manifests in place" |
| Current schema, default spec, default order, current snapshot exist | 1 2 3 | `spec:metadata.current-schema`, `.default-spec`, `.default-sort-order`, `.current-snapshot`, `.unique-ids`, `spec:snapshot.schema-id` | metadata; crafted: without the default order rows can be read, but not sorted by it |
| `operation` fits what the snapshot did | 2 3 | `spec:snapshot.operation`, `-append`, `-delete` | does not apply |
| Optional counts of a summary are right | 1 2 3 | `spec:snapshot.summary-counts` | crafted: false, not numbers, or left out |
| Sequence numbers and times grow | 2 3 | `spec:snapshot.sequence-number-grows`, `spec:snapshot.time-grows` | does not apply |
| A new snapshot has the next sequence number and an id that no other had | 2 3 | `change:next-sequence-number`, `change:snapshot-ids` | does not apply |
| Snapshots never change once written; files of every one that is listed exist | 1 2 3 | `change:snapshots-stay`, `spec:snapshot.files-exist`, mixed: old snapshots are read again by iceblood and Spark until they expire | does not apply |
| `table-uuid` never changes, `last-*` never go back, `format-version` only grows | 1 2 3 | `change:uuid`, `change:never-back`, `change:format-version`, forbidden | does not apply |
| The snapshot log keeps its past, and loses what is before an expired snapshot | 1 2 3 | `change:snapshot-log`, `change:snapshot-log-kept` | does not apply |
| `snapshot-log`, `metadata-log` | 1 2 3 | `spec:metadata.snapshot-log`, `spec:metadata.metadata-log` | duckdb: time travel |
| Branches and tags, `main` is the current snapshot | 2 3 | `spec:refs.fields`, `spec:refs.tag-fields`, `spec:metadata.main-ref`, writes | duckdb, `../history` |
| Retention: `min-snapshots-to-keep`, ages, unreferenced snapshots | 2 3 | `pkg/ledger/upkeep_model_tests.blood`, `../maintenance` | does not apply |
| Statistics files | 2 3 | `spec:metadata.statistics`, `../spark/puffin.py` | `pkg/iceberg` "distinct counts" |
| Partition statistics files | 2 3 | `spec:metadata.partition-statistics` compares sizes only; contents: `../maintenance/stats.py` | not read |
| `encryption-keys` | 3 | not implemented | refused if the table uses them: metadata |
| Unknown versions are refused | 1 2 3 | does not apply | metadata |
| Commits are atomic, conflicts are found and retried | 1 2 3 | `pkg/ledger/commit_model_tests.blood`, `../writes/writers_random.py`, `../polaris` | does not apply |

## Deletes

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Position delete files: columns, sorted by path and position | 2 3 | `spec:delete.position-columns`, `spec:delete.position-order`, `spec:delete.referenced-file` | foreign, duckdb |
| New position deletes in version 3 are vectors | 3 | `spec:delete.v3-writes-vectors` | does not apply |
| Vector blob: framing, checksum, Roaring layout, properties | 3 | `spec:vector.*`, `spec:puffin.*` | vectors: whole, and damaged in six ways |
| One vector for a data file, of its partition, which replaces its delete files | 3 | `spec:delete.one-vector-per-file`, `spec:delete.vector-partition`, writes | foreign |
| A vector goes when its data file goes | 3 | `spec:delete.no-vector-left-behind` | ignored |
| Equality deletes apply to files with a lower sequence number, of the same partition or all | 2 3 | not written, compaction applies them: foreign; `spec:delete.equality-columns` | foreign (Flink), duckdb |
| Equality deletes on columns dropped or promoted since, null equals null | 2 3 | does not apply | foreign, duckdb |
| Equality deletes of a spec whose fields are all void apply to every partition | 2 3 | does not apply | crafted |
| Equality deletes on `float`, `double` | 2 3 | does not apply | not allowed, refused: crafted |
| Position deletes with the deleted row (`row`, id 2147483544) | 2 | not written | crafted |

## File formats and serialization

| Requirement | Versions | Write | Read |
|---|---|---|---|
| Parquet: physical types, decimals by precision | 1 2 3 | `spec:parquet.types`, `spec:parquet.decimal-physical` | foreign, `parquet_files.py` |
| A data file has all columns of the schema it is written with, nulls included | 1 2 3 | `spec:parquet.all-columns` | does not apply |
| Parquet: files without ids need a name mapping | 1 2 3 | `../maintenance/adopt.py`, names | duckdb, names |
| Tables of version 1 | 1 | changes are refused until the table is upgraded | foreign, mixed |
| Avro data files, with their logical types and maps as arrays | 1 2 3 | not written | foreign |
| ORC data files, `iceberg.id` and attributes | 1 2 3 | not written | foreign |
| ORC times before 1970 with a fraction | 1 2 3 | not written | skipped: the format is ambiguous |
| Binary single values (Appendix D) | 1 2 3 | `spec:metrics.bounds-form`, `spec:manifest-list.bounds` | foreign |
| JSON single values: defaults | 3 | writes | `pkg/tabular` "defaults as the spec writes them" |
| Name mapping JSON | 1 2 3 | `pkg/ledger` "a name mapping follows" | duckdb, names |
| Metadata compressed with gzip | 1 2 3 | not written | metadata |

## Tables in other engines

After each statement on iceblood's tables, and on others' tables that iceblood changed, Spark 4.1 with Iceberg 1.12, Trino 484, PyIceberg 0.12 and DuckDB 2.0.1 read them all. What one of them can't do is counted as `can't`, with its reason, never as right.
