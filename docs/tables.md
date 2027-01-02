# Tables

iceblood reads and writes standard Apache Iceberg tables (format versions 2 and 3), either through a catalog or in directory-backed `--folder` storage. Catalog-managed tables must be modified through their catalog. This page covers creating, loading, changing, and inspecting tables; [Table maintenance](maintenance.md) covers compaction, snapshot expiration, and the other `CALL` procedures.

Tables of format version 1 can be read; changing them needs `ALTER TABLE t SET ('format-version' = '2')`. Metadata without a member that its version requires, encrypted tables, deletion vectors whose cardinality differs from the manifest's record count, and files whose nested columns have another shape than the schema's are errors, not empty or `NULL` results.

| Task | Statement |
|---|---|
| Append rows | [`INSERT`](#loading-data), or `COPY table FROM 'files.parquet'` |
| Modify or remove rows | [`UPDATE`, `DELETE`](#update-delete-merge-and-truncate) |
| Upsert or sync by key | [`MERGE`](#upserts-with-merge) |
| Replace a table or partitions | [`INSERT OVERWRITE`](#overwriting-data), or [`DELETE` and `INSERT` in a transaction](#replacing-a-partition) |
| Delete all rows | `TRUNCATE` |
| Rebuild a table from a query | `CREATE OR REPLACE TABLE ... AS` |
| Change columns or partitioning (metadata only) | [`ALTER TABLE`](#schema-and-partition-evolution) |
| Read an earlier state | [`VERSION AS OF`, `TIMESTAMP AS OF`](#time-travel-and-branching) |
| Read what changed | [`table_changes`](#incremental-changelogs-cdc) |

## How writes work

An Iceberg table is a set of immutable files. Each commit writes a new metadata file that names the current snapshot; a snapshot lists manifests, and manifests list data and delete files with their row counts and column bounds. No statement changes an existing data file:

| Statement | Data files | Delete files | Snapshot operation |
|---|---|---|---|
| `INSERT`, `COPY ... FROM` | Adds files | | `append` |
| `INSERT OVERWRITE` | Drops replaced files, adds new ones | Drops those that only apply to replaced files | `overwrite` |
| `DELETE` | Drops files whose rows are all deleted | Marks the other deleted rows | `delete` |
| `UPDATE`, `MERGE` | Adds files with the new row versions | Marks the old row versions | `overwrite` |
| `rewrite_data_files` | Replaces files, applying deletes | Drops those that no longer apply | `replace` |
| `ALTER TABLE` | | | None (metadata only) |

Every write statement commits atomically as a single snapshot, and readers see either all or none of it. A query keeps the snapshot that it started with. The history is a table itself:

```sql
CREATE TABLE demo.accounts (id BIGINT, balance DECIMAL(12, 2));
INSERT INTO demo.accounts VALUES (1, 100.00), (2, 50.00), (3, 0.00);
UPDATE demo.accounts SET balance = 75.00 WHERE id = 2;
DELETE FROM demo.accounts WHERE id = 3;

SELECT operation, summary['added-data-files'] AS files, summary['added-delete-files'] AS deletes, summary['total-records'] AS stored_rows
FROM demo.accounts.snapshots ORDER BY committed_at;
```

```text
┌───────────┬─────────┬─────────┬─────────────┐
│ operation │  files  │ deletes │ stored_rows │
│  varchar  │ varchar │ varchar │   varchar   │
├───────────┼─────────┼─────────┼─────────────┤
│ append    │ 1       │ NULL    │ 3           │
│ overwrite │ 1       │ 1       │ 4           │
│ delete    │ NULL    │ 1       │ 4           │
└───────────┴─────────┴─────────┴─────────────┘
```

Consequences:

- **Writes are cheap, reads pay later**: Every statement adds at least one file per partition it touches, and each scan has to apply the delete files. [Compaction](maintenance.md#compaction) restores the read speed. Batch small changes where you can.
- **Deleted data remains in storage**: `total-records` counts rows that are stored, deleted ones included. Files are removed when the snapshots that refer to them [expire](maintenance.md#expiring-snapshots).
- **Everything is reversible until then**: [Time travel](#time-travel-and-branching) reads any snapshot, and [`rollback_to_snapshot`](maintenance.md#rolling-back) makes one current again.

## Creating tables

```sql
CREATE TABLE sales.orders (
    id BIGINT NOT NULL,
    placed_at TIMESTAMP,
    region VARCHAR DEFAULT 'eu',
    total DECIMAL(12, 2),
    items STRUCT(sku VARCHAR, n INT)[]
)
PARTITIONED BY (month(placed_at))
WITH ('write.metadata.previous-versions-max' = '20');

CREATE OR REPLACE TABLE sales.regions PARTITIONED BY (region) AS
  SELECT region, count(*) AS n FROM sales.orders GROUP BY region;
```

- **Format version**: Tables default to Iceberg v2, automatically upgrading to v3 when using constant column defaults, `TIMESTAMP_NS`, `TIMESTAMPTZ_NS`, `VARIANT`, `GEOMETRY`, or `GEOGRAPHY`. Set explicitly with `WITH ('format-version' = '3')`.
- **Location**: `WITH ('location' = '...')` sets a catalog table's storage root. All other `WITH` entries become [table properties](#table-properties).
- **CTAS (`CREATE TABLE AS`)**: Pass-through columns from a table or file preserve their original types (including list element types). Computed columns are stored as listed in [Data types](sql.md#data-types). `VARIANT` and `GEOMETRY`/`GEOGRAPHY` columns retain their types and CRS metadata. `CREATE OR REPLACE TABLE` preserves prior snapshots for time travel while replacing the schema with new field IDs.
- **Fixed-length vector columns**: `FLOAT[N]` enforces length `N` on writes via the table property `iceblood.list-length.<field_id>` (other engines read it as a regular `LIST<FLOAT>`). Lists of such lists (`FLOAT[N][]`, up to three deep) have the property for each list.
- **Collations**: `name VARCHAR COLLATE NOCASE` in `CREATE TABLE`, `ADD COLUMN`, or `ALTER COLUMN ... TYPE` applies a [collation](queries.md#text-time-zones-and-collations) wherever the column is compared. `CREATE TABLE AS` keeps those of its query, also inside lists, maps, and structs. They are stored in the table property `iceblood.collation.<field_id>`, which other engines ignore; the values are stored as written.

### Constraints

```sql
CREATE TABLE sales.customers (
    id BIGINT PRIMARY KEY,
    email VARCHAR UNIQUE,
    age INT CHECK (age >= 0),
    first_order DATE,
    last_order DATE,
    CONSTRAINT order_dates CHECK (first_order <= last_order)
);
```

- **Enforcement**: Every `INSERT`, `UPDATE`, `MERGE`, and `COPY ... FROM` of iceblood fails, and writes nothing, if a row violates a `CHECK` or if two rows of the resulting table have the same key. `NULL` never violates a `CHECK` or `UNIQUE`; `PRIMARY KEY` columns are `NOT NULL`. A statement is checked as a whole, so `UPDATE t SET id = id + 1` succeeds, and so does deleting and reinserting a key in one transaction.
- **Concurrent writers**: A commit that loses to another one checks its keys again against the new snapshot, so two iceblood sessions can't both insert a key. In a catalog, `ADD CONSTRAINT` also adds a snapshot without changes, so that writers that began before it start over and obey it.
- **Other engines don't enforce them**: Iceberg has no constraints. They are kept in the table properties `iceblood.constraint.<name>`, and a `PRIMARY KEY` also as the schema's `identifier-field-ids`, which Flink uses for upserts. Spark or Trino can write rows that violate them. iceblood never relies on them to plan a query, so results stay correct then. A later iceblood write only fails if its own rows are part of a violation. `add_files` is refused on tables with constraints. `cherrypick_snapshot` and `publish_changes` check all rows, while a rollback or `fast_forward` to a snapshot that breaks a key or a `CHECK` is let through.
- **Cost**: A `CHECK` is evaluated with the rows. For a key, the statement looks up its new keys in the key columns of the table, so `INSERT` of a few rows into a large table reads those columns, pruned by the file and page statistics. `UPDATE` and `MERGE` that don't set a key column skip this.
- **Unique indexes**: `CREATE UNIQUE INDEX [IF NOT EXISTS] name ON t (id, region)` adds a `UNIQUE` constraint of that name, and `DROP INDEX name [ON t]` removes it. Without `ON`, every table of the schema is opened to find it. `CREATE INDEX` without `UNIQUE` is for [lookups by value](performance.md#bloom-filters).
  - Expressions can be part of it: `CREATE UNIQUE INDEX i ON t (lower(name), (a + b))`. They have to give the same value in every session, so functions such as `now()`, casts that depend on the time zone, macros, and variables are refused, as are generated columns. Versions of iceblood that lack them (0.2.0 and older) refuse to write to a table with such an index. `ON CONFLICT` without columns, `INSERT OR REPLACE`, and `INSERT OR IGNORE` aren't supported on it. Columns that an index over expressions reads can be renamed, but not dropped or changed in type.
- **Limits**: Keys can't have nested, `VARIANT`, or spatial columns. A `CHECK` can't contain subqueries or aggregates. `ADD COLUMN` can declare `UNIQUE`; add others with `ADD CONSTRAINT` afterwards. `FOREIGN KEY` and `REFERENCES` are refused.

### Generated columns

```sql
CREATE TABLE sales.lines (
    price DECIMAL(9, 2),
    amount INT,
    total DECIMAL(18, 2) GENERATED ALWAYS AS (price * amount) VIRTUAL,
    large AS (total > 1000)
);
```

- **Evaluation**: As in DuckDB they are virtual: a query evaluates the expression for the columns that it reads, and nothing is stored. `STORED` is refused. The type is that of the expression if none is given, and one generated column can use another.
- **Writes**: `INSERT`, `COPY ... FROM`, and `MERGE` skip them, `UPDATE` can't set them, and `RETURNING` has them. A statement fails if the expression fails for one of its rows, so that the table stays readable.
- **Other engines don't see them**: They are kept in the table properties `iceblood.generated.<name>`, with the field ids of the columns they use, and not in the Iceberg schema. Other engines can write to the table without making them stale, and can rename columns. A generated column disappears if another engine drops a column that it needs. `CREATE TABLE ... AS SELECT` stores their values.
- **Schema changes**: `RENAME COLUMN` works for them and for the columns that they use. A column that one uses can't change its type, and is only dropped with `DROP COLUMN ... CASCADE`, which drops both. `ADD COLUMN` can't add a generated column.
- **Limits**: The expression can't contain subqueries, aggregates, window functions, sequences, or macros. Generated columns can't have constraints, defaults, or comments, and can't be partition or sort columns.

### Types that Iceberg lacks

```sql
CREATE TABLE sales.tickets (
    id BIGINT,
    state ENUM('new', 'open', 'done'),
    open_for INTERVAL,
    details JSON
);
```

Columns of type `INTERVAL`, `UHUGEINT`, `HUGEINT`, `BIGNUM`, `TIMETZ`, `TIME_NS`, `BIT`, `JSON`, `ENUM`, and `UNION` are stored as the Iceberg type that comes closest, and the table property `iceblood.type.<field_id>` keeps the declared type. DuckDB's Iceberg extension rejects such columns. `TINYINT`, `SMALLINT`, `UTINYINT`, and `USMALLINT` columns are stored as `int`, `UINTEGER` as `long`, and `UBIGINT` as `decimal(20, 0)`, with the same property.

- **Other engines** ignore the property and see valid Iceberg columns: `string`, `decimal(38, 0)` for `HUGEINT`, and for `UNION` a struct of `_member`, the position of the member from 0, and all members, of which the others are null.
- **Values are checked when they are read**, as another engine may have written them. Text that is not of the declared type (`'later'` for an `INTERVAL`, a name the `ENUM` does not have), a number outside the range of the declared type, and a union with no or several members fail the query that reads them. Filters on an `ENUM` or a number compare the stored value, so a query that does not return the value counts such rows.
- **Pruning**: Filters on numbers, and those that compare an `ENUM` with text, use file and page statistics. Filters on the other types stored as text are evaluated for each row.
- **Nested types**: The types also work inside lists, maps, and structs.
- **Schema changes**: `ALTER COLUMN ... TYPE` to or from these types rewrites the column, except from a whole number to a wider one that Iceberg can promote the stored type to, such as `UTINYINT` to `INTEGER` or `BIGINT`. Members cannot be added to a `UNION` or dropped from it. If another engine adds, drops, or moves its fields, the column reads as the stored struct. `CREATE OR REPLACE TABLE` in Spark and Trino keeps field ids and properties, so a new column with the name of an old one also keeps its declared type.
- **`HUGEINT`** is limited to 38 digits.

### Partition transforms

| Transform | Partition value | Use for |
|---|---|---|
| `column` | The value itself | Low-cardinality columns, such as a region or tenant |
| `year(ts)`, `month(ts)`, `day(ts)`, `hour(ts)` | Unit of time since 1970 | Event times. Predicates on `ts` prune partitions |
| `bucket(n, column)` | Hash modulo `n` | Lookups by a high-cardinality id |
| `truncate(n, column)` | Prefix of `n` characters, or multiple of `n` | Ranges of codes or numbers |

See [Table layout](performance.md#table-layout) for how to choose a partitioning and sort order, with measurements.

### Tables over existing files

`format` and `location` make a table that reads the CSV, TSV, Parquet, JSON or NDJSON files under a path, local or in object storage:

```sql
CREATE TABLE events (id BIGINT, v DOUBLE, dt DATE)
PARTITIONED BY (dt)
WITH (format = 'csv', location = 's3://bucket/events', header = 'true');
```

The files are listed at each query. `PARTITIONED BY` names the columns that come from `key=value` directories, and filters on them prune non-matching files before opening, sniffing, or decompressing them. A column that isn't named there but is a key of every file's directories is read from the path as well, as in the readers. CSV columns are read by position, those of Parquet and JSON by name. The other options are those of [`read_csv`](csv.md), `read_json` and `read_parquet`, except those that declare columns, partitions or rejected rows.

`input_format = 'symlink'` (or `'org.apache.hadoop.hive.ql.io.SymlinkTextInputFormat'`, case-insensitive) treats every file under `location` whose name does not start with `_` or `.` as a newline-delimited list of absolute data-file paths or store URLs (`file:/`, `file://localhost/`, `file:///`, `s3://`, `s3a://`, `s3n://`, `r2://`, `gs://`, `gcs://`, `abfss://`, `abfs://`, `wasbs://`, `wasb://`, `az://`, `azure://`, `http(s)://`). Paths are literal (not globs); relative or missing targets fail with the manifest path and line number. Partition values come from the manifest's `key=value` folders, never from the data file's path; partition predicates skip non-matching folders without reading their manifests. The same data file listed in multiple partitions or multiple times in one partition contributes its rows once per listing. Lists are re-read at each query and every listed path is checked against the active access and lockdown rules (`--allow-paths`, `enable_external_access`, `allowed_directories`, `allowed_paths`, `disabled_filesystems`).

Such a table is read-only: only `DROP TABLE`, which leaves the files alone, `RENAME TO` and `COMMENT ON COLUMN` change it. Constraints aren't checked against the files. It has no snapshots, so there is no time travel. It can be in a folder, an attached `:memory:` database or a session's temporary tables, not in an Iceberg catalog.

### Table properties

Set them with `WITH (...)` in `CREATE TABLE` or `ALTER TABLE ... SET (...)`. Properties that iceblood does not use are stored for other engines. That includes `write.parquet.compression-level` (Zstd has one level here) and `write.parquet.page-version` (pages are v1). Sizes must be positive integers, at most 2147483647 except for file sizes, as Iceberg's Java library requires.

| Property | Default | Effect |
|---|---|---|
| `format-version` | `2` | Iceberg format version. Can only be raised |
| `write.target-file-size-bytes` | `536870912` | Target size of data files |
| `write.parquet.row-group-size-bytes` | none | Maximum encoded size of a row group. None is cut below 100 rows. With `write.parquet.row-group-size-track-uncompressed`, the size before compression counts |
| `write.parquet.row-group-limit`, `write.parquet.row-group-size` | `262144` | Maximum rows per row group (smaller holds when both are set). Ends earlier on `row-group-size-bytes`, file target size, or memory |
| `write.parquet.page-size-bytes`, `write.parquet.page-row-limit` | `1048576`, `16384` | Maximum size of a data page before compression, and its maximum rows |
| `write.parquet.dict-size-bytes` | `1048576` | Maximum size of a dictionary. When set, only bytes limit a dictionary (within memory); by default, dictionaries also stop at 65,536 values |
| `write.parquet.compression-codec` | adaptive | `zstd`, `gzip`, `snappy`, `lz4`, or `none` for all columns. `lz4` is Parquet's `LZ4_RAW`, which Trino 484 can't read. `brotli` falls back to `zstd` |
| `write.delete.parquet.*` | those of data files | The codec and the sizes above for position delete files |
| `write.parquet.bloom-filter-enabled.column.<name>` | `false` | [Bloom filter](performance.md#bloom-filters) for a column. Also `write.parquet.bloom-filter-fpp.column.<name>` (`0.01`) and `write.parquet.bloom-filter-max-bytes` (1 MiB per row group and column) |
| `write.parquet.shred-variants` | `true` for tables created with a `VARIANT` column | [Shredding](sql.md#storage-shredding-and-arrow) |
| `iceblood.parquet.delta-encodings` | `true` | `false` for Spark's vectorized reader before Iceberg 1.10 (integers) or 1.11 (strings) |
| `write.delete.isolation-level`, `write.update.isolation-level`, `write.merge.isolation-level` | `serializable` | `snapshot` ignores concurrently added rows, see [Concurrent writers](#concurrent-writers) |
| `commit.retry.total-timeout-ms` | `120000` | How long a commit is retried after losing to other writers |
| `commit.manifest-merge.enabled`, `commit.manifest.min-count-to-merge`, `commit.manifest.target-size-bytes` | `true`, `100`, `8388608` | Merging of small manifests at commit |
| `write.metadata.previous-versions-max` | `100` | Metadata files kept in the log |
| `history.expire.max-snapshot-age-ms`, `history.expire.min-snapshots-to-keep`, `history.expire.max-ref-age-ms` | 5 days, `1`, none | Defaults of [`expire_snapshots`](maintenance.md#expiring-snapshots) |
| `iceblood.index.lookup.<name>` | | The columns of an [index for lookups](performance.md#bloom-filters), by field ID |
| `gc.enabled` | `true` | `false` refuses statements that delete the table's files |
| `iceblood.index.follow` | `true` | `false` stops writes from [updating search indexes](search.md#inverted-text-indexes) |

## Loading data

```sql
INSERT INTO sales.orders (id, placed_at, total) VALUES (1, '2026-01-05 10:00:00', 40.00), (2, DEFAULT, 12.50);
INSERT INTO sales.orders BY NAME SELECT 3 AS id, 'us' AS region, 99.00 AS total, TIMESTAMP '2026-02-09 09:30:00' AS placed_at;
INSERT INTO sales.orders BY NAME SELECT * FROM read_parquet('incoming/*.parquet') ORDER BY id;
COPY sales.archive FROM 'incoming/orders.parquet';
```

- **`BY NAME`** matches columns by name and fills missing ones with their default. Without it, columns are matched by position, as in `COPY ... FROM`.
- **`ORDER BY`** in an `INSERT` is preserved within each partition and lets later queries [skip row groups and pages](performance.md#sorting). The files declare it, as `sorting_columns` in the Parquet footer and, if it covers the table's own order, as `sort_order_id`, so that an `ORDER BY` by the same columns can do [without a sort](performance.md#optimizations-for---without). `COPY` writes `sorting_columns` too.
- **Batch size**: One `INSERT` of a million rows writes one file per partition; a thousand of 1,000 rows write a thousand files per partition, commit a thousand times, and need [compaction](maintenance.md#compaction).
- **Existing Parquet files** can be added without copying them, with [`add_files`](maintenance.md#importing-and-moving-tables).
- **Write options**: Attach custom entries to the snapshot summary or commit empty snapshots with [`WITH (...)`](#write-options).

### Order of rows

`INSERT ... SELECT` and `CREATE TABLE AS` into an unpartitioned table without a sort order, and `COPY` to a Parquet, CSV or JSON file, keep the order of their source: files are read in the order in which the query lists them, those of a table by their sequence number, and each file's rows in the order that they have there. A source that is clustered by a column, such as a log by time, gives a table with row groups and files that [can be skipped](performance.md#table-layout) by that column. A month of 60 million TPC-H `lineitem` rows, made with `CREATE TABLE AS` from a file sorted by `l_shipdate`, takes 69 `GET` requests and 22 MB to read, and 627 requests and 52 MB if the table was made with `SET preserve_insertion_order = false`.

- **Queries** keep it through filters, expressions, `UNION ALL`, and the larger side of a join. Groups have no order, nor do rows that have to be collected before the last step, such as those of a CTE that is read twice. Use `ORDER BY` where the order matters.
- **`UNION ALL`** into files that reach their target size: a file of twice its size takes no more rows of an earlier branch, and those go to a later file.
- **CSV and JSON**: Text that a thread has formatted before the rows ahead of it are written waits in up to an eighth of `--memory`, and past that in temporary files. With `file_size_bytes` the files follow the order too.
- **`partition_by` and `per_thread_output`** in `COPY` don't keep it, nor do partitioned tables between row groups of a partition.

`SET preserve_insertion_order = false` turns this off. It costs little: with 4 cores, writing all rows, half of them, or a join of them takes the same time within a few percent, and a small result up to 0.1 s more.

### Idempotent loads

A load that may run twice needs a key to recognize rows that it has already loaded. A `MERGE` with only a `NOT MATCHED` branch skips them:

```sql
MERGE INTO sales.orders o
USING (SELECT * FROM read_parquet('incoming/*.parquet')) n ON o.id = n.id AND o.placed_at = n.placed_at
WHEN NOT MATCHED THEN INSERT BY NAME;
```

Partition columns in the `ON` condition, such as `placed_at` here, prune the target table to the partitions that the source touches. Rows that occur twice within the source are inserted twice; remove those in the `USING` subquery.

### Write performance

- **Adaptive Parquet encoding**: Per row group and column, iceblood samples data to pick the cheapest encoding (`RLE_DICTIONARY`, `DELTA_BINARY_PACKED`, `DELTA_LENGTH_BYTE_ARRAY`, or `PLAIN`) and applies Zstd only when compression pays off. `write.parquet.compression-codec` forces a uniform codec.
- **Streaming inserts**: `INSERT ... SELECT` and `CREATE TABLE AS` write row groups while the query still reads, and large files go to the store in parts as they grow, so memory use doesn't depend on how many rows there are. An unsorted insert into an unpartitioned table fills one file after the other in the [order of its source](#order-of-rows), with up to 8 tasks that send parts of it. With `preserve_insertion_order = false` it writes several files at once, one more for each `write.target-file-size-bytes` of output, up to 8 and at most one per worker. Small inserts write one file either way. Inserts into partitioned tables divide the partitions among as many tasks, without more files. Sorted ones cut the rows into ranges of about nine tenths of the target file size, several of which are encoded and written at once; file names and manifests follow the order of the rows. Top-level groupings (with or without `HAVING` and computed columns, and without `ORDER BY`, `LIMIT`, `DISTINCT ON`, or windows above them) stream row groups while partitions are merged — and while per-row-group complete groups finish on sorted inputs, or while spilled partitions are merged without writing merged chunks back to temporary files; lane remainders are packed into full row groups so file and row-group counts stay deterministic, and full files in lined writes close as soon as the next file opens. Other blocking operators (`ORDER BY`, windows) spill past `--memory` and write in chunks. A sorted insert that spills partitions its runs by the first sort key and encodes row groups from one key range at a time, so rows are spilled once. With `RETURNING` the rows must fit in memory.
- **Partitioned writes**: Rows are buffered per partition and encoded as full row groups of 262,144 rows. Past 32 partitions, short runs stay in partition-sorted worker lots instead of copying into per-partition buffers, keeping one mutex acquisition per batch; past a quarter of `--memory`, the largest partitions flush early and small ones spill to disk. At drain time, partitions that emitted no row group early are gathered from runs, encoded, and written as whole files directly across all workers rather than through up to 8 streaming tasks. Partitions that stream early keep one open file uploaded in 8 MiB parts, up to `write.target-file-size-bytes`; if unsent data exceeds an eighth of `--memory` (at most 1 GiB), the largest files close early.

## `UPDATE`, `DELETE`, `MERGE`, and `TRUNCATE`

```sql
UPDATE sales.orders SET region = 'uk', placed_at = DEFAULT WHERE id = 2;
UPDATE sales.orders SET region = 'us' WHERE id = 3 RETURNING id, upper(region) AS region;
DELETE FROM sales.orders WHERE id IN (SELECT id FROM sales.returns);

WITH old AS (SELECT id FROM sales.archive)
DELETE FROM sales.orders o USING old WHERE o.id = old.id;

TRUNCATE sales.regions;
```

- **Several columns at once**: `SET (region, total) = ('uk', 0)` pairs columns with values, and `SET (a, b) = 0` gives one value to all of them.
- **Merge-on-read deletes**: Existing data files are not rewritten; deleted rows are recorded as position delete files (v2) or deletion vectors (v3). A new deletion vector replaces the earlier deletes of its data file. A new position delete file does so while they have at most 65,536 rows, and otherwise once there are 16 of them, so that the cost of a scan doesn't grow with the number of `DELETE`s. Updated rows are written to new data files (preserving v3 row IDs). Files with all rows deleted are dropped entirely, without reading them where partitions or column bounds show that the filter holds for every row.
- **Column chunk reuse**: When an `UPDATE` has no `FROM`, `RETURNING`, trigger transition tables, or volatile functions (`random()`, UUIDs, sequences), leaves partition columns unchanged, and every row of a delete-free row group is proven to match `WHERE` by footer statistics (or there is no `WHERE`), eligible flat unchanged columns are copied as raw compressed Parquet chunks with rebased footer, page-index, and Bloom-filter offsets rather than decoded and re-encoded. Columns with changed types, codecs, encoding/dictionary options, missing exact bounds or NaN counts, nested/variant/geometry types, or row groups outside the target size limits fall back to ordinary encoding beside reused chunks; `EXPLAIN ANALYZE` reports the count of reused chunks.
- **Memory**: Deleted positions are kept as Roaring bitmaps, and new row versions are encoded into row groups while the query runs. `MERGE` with an `ERROR` branch collects the new versions first, spilling past `--memory`. With `RETURNING` the changed rows must fit in memory.
- **CTEs and `RETURNING`**: `INSERT`, `UPDATE`, `DELETE`, and `MERGE` support leading `WITH` CTEs, [per-statement write options](#write-options) right after the target table name (before any alias), and `RETURNING` clauses (returning post-change rows, or pre-delete rows for deletions, whose `rowid` it can return too; `MERGE` exposes `merge_action`).
- **Changes inside `WITH`**: `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, and `COPY` can stand in the `WITH` clause that a statement begins with, and what follows reads the rows of their `RETURNING`, or else one row with a `Count`:

  <!-- not run: changes two tables, which needs a catalog -->
  ```sql
  WITH moved AS (DELETE FROM sales.orders WHERE placed_at < DATE '2024-01-01' RETURNING *)
  INSERT INTO sales.archive SELECT * FROM moved;
  ```

  As in DuckDB, they run one after another in the order of the clause, each once, even if nothing reads it, and each sees the changes of those before it; PostgreSQL gives all of them the same snapshot. A plain query of the clause that something reads after a later change has the rows from before that change. All of it is one [transaction](#transactions), with the same limit on several tables: either everything is committed or nothing. Like other transactions it isn't run again after a conflict, but fails with `40001`. Returned rows are kept in a temporary table until the statement ends. A `MERGE` can't stand there, nor can any change in `WITH RECURSIVE`, a subquery, or a view.

### Upserts with `ON CONFLICT`

On a table with a [`PRIMARY KEY` or `UNIQUE` constraint](#constraints), `INSERT` can update the rows whose keys exist, or skip the new ones:

```sql
INSERT INTO sales.customers (id, email) VALUES (1, 'a@example.com')
ON CONFLICT (id) DO UPDATE SET email = excluded.email WHERE customers.email IS NULL;

INSERT INTO sales.customers SELECT * FROM sales.new_customers ON CONFLICT DO NOTHING;
INSERT OR IGNORE INTO sales.customers (id) VALUES (1);
INSERT OR REPLACE INTO sales.quotas (region, n) VALUES ('eu', 5);
```

- **`excluded`** is the row that was to be inserted, with defaults filled in. Names without a table mean the existing row.
- **`OVERRIDING SYSTEM VALUE`** and **`OVERRIDING USER VALUE`**, which `pg_dump --inserts` writes, are read and change nothing, as there are no identity columns.
- **`INSERT OR REPLACE`** sets the columns that the statement gives, and leaves the others.
- **Conflict target**: `DO UPDATE` and `OR REPLACE` need one if the table has several keys. A violation of another key is still an error. `DO NOTHING` without a target skips conflicts with any key.
- **Repeated keys in one statement**: The first row counts. With several keys and `DO NOTHING`, only rows that are inserted reserve their keys. For example, with a unique constraint on each column, `(1, 1), (2, 1), (2, 2)` inserts the first and last rows into an empty table. Use `ORDER BY` on an input query to choose which rows come first.
- **Execution**: `DO NOTHING` runs as an `INSERT` with an anti join against the key columns, `DO UPDATE` as a `MERGE`. Without a constraint, use `MERGE`.

### Upserts with `MERGE`

`MERGE` compares a source with the table by key and applies the first `WHEN` branch that fits each row. This one applies a change feed in which a key can occur several times and `op = 'D'` marks deletions:

```sql
MERGE INTO sales.orders o
USING (
    SELECT * FROM sales.changes
    QUALIFY row_number() OVER (PARTITION BY id ORDER BY seq DESC) = 1    -- latest change per key
) c ON o.id = c.id
WHEN MATCHED AND c.op = 'D' THEN DELETE
WHEN MATCHED THEN UPDATE SET placed_at = c.placed_at, region = c.region, total = c.total
WHEN NOT MATCHED AND c.op <> 'D' THEN INSERT (id, placed_at, region, total) VALUES (c.id, c.placed_at, c.region, c.total);
```

- **Duplicate source rows**: `MERGE` fails if several source rows match the same target row, hence the `QUALIFY`. DuckDB doesn't check this.
- **Branches**: `WHEN MATCHED`, `WHEN NOT MATCHED [BY TARGET]`, and `WHEN NOT MATCHED BY SOURCE`, each with an optional condition. Actions are `UPDATE SET ...`, `UPDATE SET *`, `INSERT`, `INSERT *`, `INSERT BY NAME`, `INSERT DEFAULT VALUES`, `DELETE`, `DO NOTHING`, and `ERROR`.
- **Full sync**: `WHEN NOT MATCHED BY SOURCE THEN DELETE` removes rows that the source no longer has. The source must then be complete.
- **`UPDATE ... FROM` and `DELETE ... USING`** modify each target row at most once, whichever source row matches.

### Removing duplicates

```sql
DELETE FROM sales.orders WHERE rowid NOT IN (SELECT min(rowid) FROM sales.orders GROUP BY id);
```

### Replacing a partition

A [transaction](#transactions) replaces a day or month in one step, for example when a source is reprocessed:

```sql
BEGIN;
DELETE FROM sales.orders WHERE placed_at >= '2026-02-01' AND placed_at < '2026-03-01';
INSERT INTO sales.orders BY NAME SELECT * FROM staging.orders_february;
COMMIT;
```

If the filter covers whole partitions, the `DELETE` drops their files from the metadata without reading them.

### Overwriting data

`INSERT OVERWRITE` atomically replaces rows in one `overwrite` snapshot, preserving table UUID, schema, partition spec, properties, and snapshot history for time travel:

```sql
INSERT OVERWRITE sales.regions SELECT region, count(*) FROM sales.orders GROUP BY region;

SET iceberg_partition_overwrite_mode = 'dynamic';
INSERT OVERWRITE TABLE sales.orders BY NAME SELECT * FROM staging.orders_february;
```

- **Syntax**: `INSERT OVERWRITE [INTO | TABLE] name [WITH (...)] [(columns)] [BY NAME | BY POSITION] query [RETURNING ...]`, with optional leading `WITH`, [write options](#write-options), in prepared statements, on branches (`t.branch_dev`), and in `EXPLAIN`. `OVERWRITE` is not a reserved keyword. `ON CONFLICT`, `OR REPLACE`, `OR IGNORE`, `DEFAULT VALUES`, and `PARTITION (...)` clauses are refused.
- **Overwrite mode (`iceberg_partition_overwrite_mode`)**:
  - `static` (default) replaces every live data and delete file in the table. An empty query leaves an empty table.
  - `dynamic` replaces only the partitions of the current default spec that receive at least one row (an unpartitioned table is treated as one partition), dropping delete files that only apply to the replaced files. An empty query changes nothing. If live data files of an older partition spec remain, or a manifest leaves out partition values, the statement fails until `CALL rewrite_data_files(...)` with `rewrite-all` moves the rows to files of the current spec.
- **Self-reads and concurrency**: A query reading the target table sees the snapshot before the overwrite; old files remain in storage. Commits are pinned to the snapshot read and retry from the new snapshot on conflict.
- **Constraints and triggers**: `NOT NULL`, `CHECK`, defaults, and generated columns work as in `INSERT`; `PRIMARY KEY` and `UNIQUE` are checked among new rows and surviving rows. `INSERT` triggers fire; tables with `DELETE` triggers are refused.

### Write options

`INSERT`, `INSERT OVERWRITE`, `UPDATE`, `DELETE`, and `MERGE` accept `WITH ('key' = value, ...)` immediately after the target table name and before any target alias:

```sql
INSERT INTO sales.orders WITH ('snapshot-property.run-id' = '2026-03-01', 'commit-empty' = true)
SELECT * FROM sales.orders WHERE false;

UPDATE sales.orders WITH ('snapshot-property.source' = 'backfill', 'commit-empty' = true) o
SET region = 'uk' WHERE o.id = -1;

SELECT operation, summary['run-id'] AS run_id, summary['source'] AS source
FROM sales.orders.snapshots
WHERE summary['run-id'] IS NOT NULL OR summary['source'] IS NOT NULL
ORDER BY committed_at;
```

| Option | Default | Effect |
|---|---|---|
| `snapshot-property.<name>` | | Adds `<name>` (case preserved after the prefix) to the committed snapshot's `summary` map. Non-string values are cast to text; `NULL`, empty `<name>`, and reserved summary keys fail |
| `commit-empty` | `false` | When `true`, commits a snapshot with the parent's manifests (or an empty manifest list when the table has no snapshot yet) and `0` affected rows even when no rows are written or matched (`operation = 'append'`, or `'overwrite'` for `INSERT OVERWRITE`), without writing empty data files |

- **Evaluation and validation**: Option values are scalar expressions evaluated once before the statement reads or writes (literals, bound parameters, `PREPARE`/`EXECUTE` arguments, session variables, and deterministic scalar functions). Subqueries, column references, aggregates, window functions, sequences, and volatile functions (`random()`, `uuid()`) are refused, as are unknown or duplicate option names. `EXPLAIN` validates options without committing.
- **Reserved summary keys**: Keys owned by Iceberg or iceblood (`operation`, `engine-name`, `added-*`, `deleted-*`, `removed-*`, `total-*`, `manifests-*`, `entries-processed`, `replace-partitions`, `source-snapshot-id`, `wap.id`, `published-wap-id`, `refresh-state`, and `iceblood.refresh-*`) are refused, case-insensitively.
- **Scope**: Supported on Iceberg tables (including branches, `ON CONFLICT`, and writes inside `WITH`); refused on `TRUNCATE`, `COPY`, `CREATE TABLE AS`, DuckLake mounts, external file tables, and upload-routed remote writes. Properties apply only to the statement's own snapshot — not to triggers, search-index updates, or other steps in a `WITH` clause — and are preserved across commit retries and transaction rebases at `COMMIT`.
- **Empty snapshots**: An empty `UPDATE`, `DELETE`, or `MERGE` with `commit-empty = true` still validates against concurrent writers as described in [Concurrent writers](#concurrent-writers). Empty snapshots count as no change for `table_changes`, incremental materialized view refreshes, search indexes, and `expire_snapshots`.

## Concurrent writers

Any number of sessions and engines can write to a table at once. A commit succeeds only if the table hasn't changed since the statement read it; otherwise iceblood checks what changed:

- `INSERT` commits on top of the other change.
- `DELETE`, `UPDATE`, and `MERGE` check the new snapshots as Iceberg's `RowDelta` validation does — including zero-row commits requested with [`commit-empty = true`](#write-options). Without a conflict only the manifests are rewritten, otherwise the statement runs again on the new snapshot, at least 30 times and for up to 2 minutes.

| Concurrent change | Conflicts with `DELETE`, `UPDATE`, `MERGE` |
|---|---|
| New data file whose partition and column bounds may match the statement's filter on the table (`ON` for `MERGE`) | Yes. No if `write.{delete,update,merge}.isolation-level` = `snapshot` |
| Position deletes or deletion vectors for a data file that the statement changes | Only if a row was changed by both. Otherwise the deletes are merged, unless running the statement again is as fast |
| Removal of a data file that the statement changes (compaction included) | Yes |
| Deletes in other files | Only for `MERGE` with `WHEN NOT MATCHED`, under `serializable` |
| Equality deletes, schema or partition spec changes, rollback | Yes |
| Any, if the statement also reads the table in a subquery | Yes |

- **Commit retries**: A commit that loses to another writer is retried with a random pause, at least 20 times and for up to `commit.retry.total-timeout-ms` (default 2 minutes). While other writers commit to the same table, a session waits for up to one and a half statement lengths after its own commit, so that it can't starve them; a session that commits without a gap does so once every 20 commits.
- **Ambiguous commits**: If the catalog fails or the commit response is lost, iceblood checks whether the commit was applied and retries if not, for about ten seconds. It also checks after a conflict, since a proxy may have delivered the request twice. If the state is still unknown, the statement fails with "may or may not have been changed" and keeps the files it wrote. So do `DROP` and `RENAME`, and `CREATE` says that the change may have been made. If the answer of a REST catalog to `DROP` or `RENAME` is lost, iceblood compares UUIDs before it asks again, so that a table that another client has created under the name since is left alone. `DROP` then succeeds if its table no longer has the name, also if another client renamed it, and `RENAME` if the new name is its table's. REST catalogs have no conditional `DROP` or `RENAME`: a table created between that look and the next request is still hit. If the commit was not applied, those files are orphans, as are files left by a killed process; [`remove_orphan_files`](maintenance.md#removing-orphan-files) removes them once they are three days old.
- **`--folder` mode**: Commits rely on conditional object creation (`PutIfAbsent`) for `vN.metadata.json`, which S3, GCS, and Azure support. Writing directly to a catalog-managed directory is rejected.
- **Manifest merging**: A commit that finds 100 small manifests (`commit.manifest.min-count-to-merge`) of one partition spec merges them, ordered by partition, into manifests of up to 5,000 files and 8 MiB (`commit.manifest.target-size-bytes`). `commit.manifest-merge.enabled` = `false` turns this off.

## Transactions

<!-- not run: changes two tables, which needs a catalog -->
```sql
BEGIN;
UPDATE bank.accounts SET balance = balance - 10 WHERE id = 1;
UPDATE bank.accounts SET balance = balance + 10 WHERE id = 2;
INSERT INTO bank.transfers VALUES (1, 2, 10);
COMMIT;
```

`COMMIT` makes all changes in one step, and `ROLLBACK` removes the files that were written for them. A CLI invocation that ends without `COMMIT`, or fails, rolls back. Over HTTP and ADBC, transactions are [separate requests](protocol.md#transactions) and [`commit()` / `rollback()`](server.md#transactions).

- **Isolation**: Snapshot isolation per table. Each table keeps the snapshot that the transaction first read, plus the transaction's own changes. An attached DuckLake catalog keeps one snapshot for all its tables. With `SET immediate_transaction_mode = true`, `BEGIN` reads the metadata of all tables in the current schema, so that they keep the snapshots of that moment. Other sessions see nothing before `COMMIT`. `SHOW TABLES`, `information_schema`, and `duckdb_tables()` include tables that the transaction created.
- **Conflicts**: New rows, and row changes that don't conflict by the rules [above](#concurrent-writers), are committed on top of what other writers did. After a conflict, if another writer changed a table that the transaction altered, or if another writer added rows to a format version 3 table and the transaction updated rows that it had inserted itself (their `_row_id`s are taken), `COMMIT` fails, nothing is changed, and the transaction has to be run again. Changing a table that the transaction has read fails at once if another writer has changed its columns or partitioning since.
- **History**: Each statement adds a snapshot, as it does outside a transaction. In DuckLake, the whole transaction is one snapshot.
- **Errors**: After a failed statement, only `ROLLBACK` is possible.

| Tables | Changes to several tables |
|---|---|
| REST catalog with `POST /v1/{prefix}/transactions/commit` | Atomic, within one catalog |
| [SQL catalog](storage.md#iceberg-sql-catalogs-postgresql) in PostgreSQL | Atomic, within one catalog |
| [DuckLake catalog](storage.md#ducklake) | Atomic, within one catalog; only changes of rows |
| REST catalog without it, or `--folder` | One table per transaction; changing a second one is an error, except by [triggers](sql.md#triggers) in a folder, where the tables are committed one after another |

Transactions support `INSERT`, `INSERT OVERWRITE`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE TABLE`, `DROP TABLE`, and `ALTER TABLE` (except `RENAME TO`). `COMMIT` can't drop a table and change others in one step, so `DROP TABLE` of a table that the transaction didn't make has to be its only change, or be followed by a `CREATE TABLE` of the same name. A statement that can't be part of a transaction is refused, and `COMMIT` then fails, as after any other error. Only a refused index leaves the transaction as it was. Not supported inside a transaction: new schemas, views, indexes, maintenance procedures, branches, and time travel on a table that the transaction changed.

> [!NOTE]
> Apache Polaris 1.7 can't create a table and change others in one commit. A transaction that only creates and fills one table works.

## Schema and partition evolution

```sql
ALTER TABLE sales.orders ADD COLUMN note VARCHAR;
ALTER TABLE sales.orders ADD COLUMN items.element.price DECIMAL(9, 2);
ALTER TABLE sales.orders RENAME COLUMN note TO remark;
ALTER TABLE sales.orders DROP COLUMN remark;
ALTER TABLE sales.orders SET PARTITIONED BY (day(placed_at));
ALTER TABLE sales.orders ADD PARTITION FIELD bucket(16, id) AS shard;
ALTER TABLE sales.orders REPLACE PARTITION FIELD shard WITH bucket(32, id);
ALTER TABLE sales.orders DROP PARTITION FIELD bucket(32, id);
ALTER TABLE sales.orders SET ('format-version' = '3', 'write.metadata.previous-versions-max' = '20');

CREATE SCHEMA archive;
DROP TABLE IF EXISTS sales.top;
DROP SCHEMA archive CASCADE;
```

`COMMENT ON TABLE sales.orders IS 'text'`, `COMMENT ON COLUMN sales.orders.total IS 'text'`, and `COMMENT ON VIEW v IS 'text'` store descriptions where Spark and Trino do: the property `comment` of a table or view, and a column's `doc` in the schema. A column of a view can have one too. A stored sequence keeps its comment too. `COMMENT ON TYPE`, `MACRO`, `MACRO TABLE`, and a temporary sequence last as long as what they describe, the session. `NULL` removes one. `duckdb_tables()`, `duckdb_columns()`, and `duckdb_views()` show them; `information_schema.tables` loads no metadata, so its `TABLE_COMMENT` is always `NULL`.

- **Columns are identified by id, not name**: Renaming or reordering columns needs no rewrite, and a column that is added under the name of a dropped one starts out empty.
- **Type widening**: `INT -> BIGINT`, `FLOAT -> DOUBLE`, increasing `DECIMAL` precision, and (v3) `DATE -> TIMESTAMP`, unless a partition spec, current or old, has the date itself or a bucket of it. These change metadata alone.
- **Other type changes**: `ALTER TABLE t ALTER COLUMN c TYPE VARCHAR`, or `TYPE INT USING length(c)` to compute the new values (`TYPE USING length(c)` takes the type of the expression), rewrites the table: it adds a column, fills it like an `UPDATE`, and puts it in the place of the old one, in one commit. It fails if a value can't be cast, if the table is partitioned or sorted by the column, or if another writer changes the table meanwhile. Earlier snapshots keep the old column. Fields of a struct, elements of a list, and values of a map can only change with the whole column.
- **Defaults** can be any expression without columns, subqueries, and aggregates: `DEFAULT 0`, `DEFAULT now()`, `DEFAULT uuid()`, `DEFAULT nextval('ids')`.
  - Constants are part of the Iceberg v3 schema, which other engines apply too. Existing rows get the default of a new column when they are read.
  - A field of a struct can have one too, also inside lists and maps: `ALTER TABLE t ADD COLUMN items.element.unit VARCHAR DEFAULT 'kg'`. Structs that are written without the field get its default; a struct that is `NULL` stays so. In format version 2, and for a default that isn't part of the schema, `ADD COLUMN` rewrites the rows, and structs written later without the field have `NULL` there.
  - Other expressions, and constants in tables of format version 2, are kept as SQL in the table property `iceblood.default-sql.<field id>` and evaluated for each row that iceblood writes. Constant lists, maps, and structs written out as `[1, 2]`, `MAP {'k': 1}`, and `{'a': 1}` are kept in `iceblood.default.<field id>`, because Iceberg Java and PyIceberg reject a schema with a nested default. `ADD COLUMN` with one of these updates the existing rows. Other engines ignore the properties and write `NULL`.
  - `DEFAULT nextval('ids')` is kept with the schema of a [stored sequence](#sequences), as `nextval('main.ids')`, and looked up in the table's own database first. With a temporary sequence, inserting fails in sessions that have none called so.
- **Constraints**: `ALTER TABLE t ADD CONSTRAINT positive CHECK (total > 0)`, `ADD PRIMARY KEY (id)`, and `ADD UNIQUE (id, region)` check the existing rows first; `DROP CONSTRAINT positive` removes one. Before changing the type or collation of a column used in a `CHECK`, drop the constraint and add it back afterwards in the same transaction. See [Constraints](#constraints).
- **Partitioning**: A new spec applies to new files. Existing files keep theirs, and queries prune both. `rewrite_data_files` moves old files to the current spec.
- **`CREATE OR REPLACE TABLE`** keeps the old snapshots for time travel, unlike `DROP TABLE` followed by `CREATE TABLE`.
- **`DROP TABLE` / `RENAME`**: In a catalog, `DROP TABLE` unregisters the table (file deletion depends on the catalog and `PURGE_REQUESTED`). In `--folder` mode, `DROP TABLE` removes the table directory on local disk or object storage. Table `a` and schema `a` are the same directory there, so dropping a table or view `a` is refused while there is a table or view such as `a.b`; `DROP SCHEMA .. CASCADE` of the schema that `a` is in drops both. `CASCADE` also drops materialized views with their storage, and checks first whether everything in the schema can be dropped. On local disk the directory of a table or view first gets a name that starts with `.dropped-`; if the process is killed while it removes the files, the next `DROP TABLE` in that schema or `DROP SCHEMA` of it removes the rest (without directory locks, as on Windows, only `DROP SCHEMA` does). Of two sessions that drop the same table, one is told that there is no such table. `RENAME TO` for a table on local disk moves its directory; since Iceberg metadata has absolute paths, the manifests, manifest lists, and position delete files of all snapshots are written again, while data files stay as they are. A rename that is interrupted is finished by the next statement that opens the table. Snapshots and time travel are kept, the metadata log starts anew. Tables in object storage without a catalog, tables of format version 1, and tables with a search index can't be renamed that way. Triggers and indexes go with the table, which DuckDB refuses to rename then; a trigger that writes into the table by name has to be made again.

## Sequences

```sql
CREATE SEQUENCE item_ids START 1000;
CREATE TABLE items (id BIGINT DEFAULT nextval('item_ids'), name VARCHAR);
INSERT INTO items (name) VALUES ('tea'), ('cups') RETURNING id;
SELECT setval('item_ids', 5000);
ALTER SEQUENCE item_ids OWNED BY items;   -- DROP TABLE items drops it too
```

`CREATE SEQUENCE` keeps the sequence for all sessions, in the current schema of the catalog or folder. Iceberg has no sequences, so it is an empty table called `iceblood_sequence_<name>`, whose properties say where the sequence is. iceblood doesn't list these tables; other engines do, and neither appending to one nor compacting it changes the sequence.

- **Uniqueness**: A statement takes its numbers in memory and then moves the sequence on with one compare-and-swap commit, before anything else that it did can be seen. If another session was faster, the statement runs again with numbers that it reserves first, so no number is given twice, whichever sessions, servers, and machines share the sequence. Under contention some numbers stay unused.
- **`setval`**: A statement with `setval` doesn't run again once that is committed. Sequences from which it only takes numbers are moved first. If another session then changes a table that the statement changes, it fails with SQLSTATE `08007` and says that `setval` has changed the sequence and nothing else was changed. If the catalog's answer to `setval` is lost and the table doesn't tell, the statement fails with `08007` too and isn't sent again. Numbers after a `setval` to an earlier value come again, as in Postgres.
- **Cost**: One small commit for each statement that takes numbers, however many it takes. A sequence that many short statements share limits them to the rate at which the catalog commits.
- **Transactions**: Numbers are taken at once and `ROLLBACK` doesn't return them, as in DuckDB and Postgres. A statement in a transaction can't run again, so it reserves 1,000 numbers. It fails, and the transaction with it, if it needs more while other sessions take some. `CREATE SEQUENCE` in a transaction is visible to others before `COMMIT`; `ROLLBACK` removes the sequence, unless another session has replaced it since. It stays if the outcome of `COMMIT` is unknown. `DROP SEQUENCE` takes effect with `COMMIT`, which fails and changes nothing if another session has dropped or replaced the sequence since. Numbers that others took from it are no conflict. The sequence is dropped after the tables are committed: if only that fails, the error (`08007`) says that the transaction is committed and which sequence is left.
- **`currval`** is the last number that any session took, as in DuckDB.
- **`DROP SEQUENCE`** fails while the default of a table uses the sequence or a table owns it. `CASCADE` drops it alone and leaves the default, so that inserts without a value fail. Tables that were renamed since, or got their default from another program, aren't found.
- **`COMMENT ON SEQUENCE`** is stored with it.
- **Session only**: `CREATE TEMP SEQUENCE`, `CREATE SEQUENCE` in `init.sql`, and sessions without a catalog or folder for Iceberg tables keep the sequence in memory.

## Views

```sql
CREATE VIEW sales.recent (id, region) AS
  SELECT id, region FROM sales.orders WHERE placed_at > TIMESTAMP '2026-01-01';
CREATE OR REPLACE VIEW sales.recent AS
  SELECT * FROM sales.orders WHERE region = 'eu';
ALTER VIEW sales.recent RENAME TO european;
DROP VIEW sales.european;
```

Views follow the Apache Iceberg View specification with dialect set to `duckdb` (interoperable with catalogs that support Iceberg views). In `--folder` mode, view metadata is stored under `<view>/view/metadata` (iceblood-specific). An unqualified table name inside a view means a table or view in the schema of the view itself if there is one, as in DuckDB; `CREATE VIEW` writes that schema into the stored text, so that other engines read the same table. Any other unqualified name resolves against the catalog and namespace active at view creation time, whichever is current for a reader. A name that the view itself has or takes over is looked up there too: `CREATE VIEW sales.orders AS SELECT * FROM orders`.

## Materialized views

```sql
CREATE MATERIALIZED VIEW sales.daily (day, revenue)
  GRACE PERIOD INTERVAL '15 minutes'
  PARTITIONED BY (month(day))
  WITH ('write.parquet.compression-codec' = 'zstd')
AS
  SELECT date_trunc('day', placed_at) AS day, sum(total) AS revenue
  FROM sales.orders
  GROUP BY 1;

REFRESH MATERIALIZED VIEW sales.daily;                 -- incremental when supported, else full
REFRESH MATERIALIZED VIEW sales.daily FULL;            -- force a full rewrite
ALTER MATERIALIZED VIEW sales.daily RENAME TO daily_rev;
COMMENT ON MATERIALIZED VIEW sales.daily_rev IS 'Daily revenue totals';
SHOW CREATE MATERIALIZED VIEW sales.daily_rev;
DROP MATERIALIZED VIEW sales.daily_rev;
```

- **Current rows by default**: Queries always return current results unless `GRACE PERIOD` is set, with invoker rights enforced on every source table. `EXPLAIN` shows `<name>: storage table` or `<name>: query, <reason>`.
- **Live fallback**: The defining query runs live whenever a source table or nested view changed, a source or storage table was altered, result-affecting session settings differ from the refresh, the storage table was written directly or is missing, or the view was created `WITH NO DATA`.
- **Concurrent sessions**: If another session replaces the view before `CREATE MATERIALIZED VIEW` has filled it, the statement fails, or succeeds with `IF NOT EXISTS`, and the other session's view stays. `CREATE OR REPLACE` of an existing view starts over if the view changed before the switch, and fails if its definition is no longer in force right after it.
- **Grace period**: `GRACE PERIOD INTERVAL '...'` allows serving the storage table when sources changed or the query is non-deterministic (for example `now()` or `random()`) while the last refresh is within the interval. It never excuses direct writes to storage, schema changes, or different session settings, and `REFRESH` ignores it.
- **Refresh**: `REFRESH MATERIALIZED VIEW` pins each source once, after it has read the state of the storage table, so that it never undoes a later refresh by another session, commits one snapshot, and returns one row (`mode`, `reason`, `rows_added`, `rows_removed`), returning `none` when already fresh unless `FULL` is given. `INCREMENTAL` fails with `reason` instead of falling back to a full rewrite; if output column names, order, count, or types changed, `REFRESH` fails without committing and `CREATE OR REPLACE MATERIALIZED VIEW` replaces the view atomically.
- **Incremental refresh**: When the previous refresh snapshot and every source's Iceberg snapshot ancestry are intact (no rollback, expiry, table replacement, or schema change) and the cost estimate favors incremental over a full rewrite, `REFRESH` updates only changed rows or groups; otherwise it falls back to `full` with `reason`.

| Query shape | Refresh mode |
|---|---|
| Filters, projections, inner, cross, `LEFT`, `RIGHT`, `SEMI`, `ANTI` (`EXISTS`, `NOT EXISTS`, `IN`), `UNION ALL`, `UNNEST` (no groups) | Incremental (`rows`) |
| Single `GROUP BY` (or ungrouped) over any of the above (including nullable-side keys) with `count`, `sum`, `avg`, `min`, `max`, `bool_and`, `bool_or` (and `FILTER`) | Incremental (`merge`; groups with deleted extremes or float deletes `recompute` in the same commit as `merge, recompute`) |
| Other deterministic aggregates (`count(DISTINCT)`, `median`, `list`, `string_agg`, `stddev`, `arg_max`), `HAVING`, `DISTINCT`, `ROLLUP`/grouping sets with a common key, windows sharing a `PARTITION BY` (including nullable-side keys) | Incremental (`recompute`) |
| `LIMIT`/`OFFSET`, `FULL JOIN`, `NOT IN` with NULLs, windows without a common `PARTITION BY`, `ROLLUP` without a common key, `ASOF`/`POSITIONAL` joins, non-deterministic queries | Full (`ORDER BY` without `LIMIT` is ignored) |

- **Inspecting and compacting storage**: Snapshot summaries (`SELECT summary FROM "<name>__storage$snapshots"`) record `iceblood.refresh-mode`, `iceblood.refresh-strategy` (`merge`, `recompute`, `merge, recompute`, or `rows`), and `iceblood.refresh-reason`. Compact accumulated files with `CALL system.rewrite_data_files('<name>__storage')`; `replace` snapshots preserve freshness and incremental ancestry.
- **Refused**: `TEMP`, `SECURE`, and `RECURSIVE` materialized views; creating, refreshing, or dropping one inside `BEGIN ... COMMIT`; queries depending on the caller (`current_user`, `session_user`, `current_role`, `iceblood_principal_*`, `has_*_privilege`), temporary objects, session macros/types/variables, or parameters; and non-deterministic or non-Iceberg queries without `GRACE PERIOD`.
- **Format and other engines**: Stored using the draft Apache Iceberg Materialized View specification (an Iceberg view pointing to an Iceberg storage table). Other engines see a plain view and run its query, and Trino's Iceberg materialized views use a different format. `pg_matviews`, `duckdb_views()`, and `SHOW CREATE MATERIALIZED VIEW` list them.

## Introspection

```sql
SHOW DATABASES;
SHOW SCHEMAS;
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

`pg_catalog.pg_class`, `pg_attribute`, `pg_namespace`, `pg_type`, and the other views that DuckDB has there, `sqlite_master`, and `duckdb_tables` without parentheses read the same catalog. A table of that name comes first. Object ids are hashes of names, so they change when something is renamed. `estimated_size` is `total-records` of the snapshot summary.

DuckDB's Iceberg extension table functions accept a table identifier, table name string, or table location: `iceberg_scan`, `iceberg_snapshots`, `iceberg_column_stats`, `iceberg_metadata`, `iceberg_files`, `iceberg_manifests`, `iceberg_history`, `iceberg_refs`, `iceberg_schemas`, `iceberg_partition_specs`, `iceberg_partitions`, and `iceberg_partition_stats`. Functions that inspect a snapshot accept `snapshot_from_id` and `snapshot_from_timestamp`; `iceberg_metadata` also accepts `expected_table_uuid`. `allow_moved_paths` is accepted with no effect; `version`, `version_name_format`, and `metadata_compression_codec` are accepted when they match the opened table metadata and rejected otherwise. `iceberg_column_stats` formats `partition` using the spec's partition field names (`{'k': 1}`, `{}`). Maintenance procedures (`iceberg_expire_snapshots`, `iceberg_rewrite_data_files`, `iceberg_rollback_to_snapshot`) run via [`CALL`](maintenance.md) and are refused in `FROM`.

`SHOW SCHEMAS FROM <catalog>` lists the namespaces of another attached catalog. Output schemas match DuckDB. `DESCRIBE <table>` reports stored column types; `DESCRIBE <query>` reports execution types (for example, `ENUM('a')` where the table stores `VARCHAR`). `SHOW INDEXES FROM` is iceblood's own: see [Index introspection](search.md#index-introspection).

`SUMMARIZE` computes per-column statistics in a single pass: min, max, approximate distinct count (exact up to 512 distinct values, ~2% standard error beyond), average, standard deviation, approximate quartiles, row count, and null percentage.

## Time travel and branching

Query historical snapshots, tags, or branches using Spark, Trino, or DuckDB syntax:

```sql
SELECT * FROM orders VERSION AS OF 5781947118336215154;        -- snapshot ID, branch, or tag
SELECT * FROM orders TIMESTAMP AS OF '2026-12-01 09:00:00';    -- snapshot current at timestamp (UTC)
SELECT * FROM orders AT (TAG => 'audit');                      -- VERSION, TIMESTAMP, BRANCH, or TAG
SELECT * FROM orders AS o AT (VERSION => 5781947118336215154); -- alias before AT, as in DuckDB, or after
SELECT * FROM orders.branch_nightly;                           -- also .tag_<name>, .snapshot_id_<id>, .at_timestamp_ms_<ms>
```

- `FOR` before `VERSION AS OF` / `TIMESTAMP AS OF` is optional. Numeric timestamps are interpreted as Unix seconds; strings can end in an offset or a zone (`'2026-12-01 09:00:00+09:00'`), and are in UTC without one.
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

- Returns table columns plus `_change_type` (`INSERT`, `DELETE`, or `UPDATE_BEFORE`/`UPDATE_AFTER`), `_change_ordinal` (0-based snapshot step), and `_commit_snapshot_id`. A table column with any of these three names, ignoring case, makes `table_changes` fail.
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
