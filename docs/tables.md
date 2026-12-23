# Writing and maintaining tables

iceblood writes ordinary Iceberg tables, in directories or through a REST catalog. A catalog that manages a directory
must be used to change it.

## Which statement

| To | Use |
|---|---|
| Add rows | `insert`, or `copy table from 'files.parquet'` |
| Change or remove some rows | `update`, `delete` |
| Apply a batch of changes by key | `merge` |
| Remove every row | `truncate` |
| Rebuild a table from a query | `create or replace table .. as` |
| Change columns or partitioning without rewriting data | `alter table` |
| Join small files, or sort a table again | `call system.rewrite_data_files` |
| Undo | `call system.rollback_to_snapshot` |

Every statement is one snapshot: it happens whole or not at all.

## Making and changing

```sql
create table sales.orders (id bigint not null, placed timestamp, region varchar default 'eu', items struct(sku varchar, n int)[])
  partitioned by (day(placed), bucket(16, id)) with ('write.metadata.previous-versions-max' = '20');
insert into sales.orders (id, placed) values (1, timestamp '2026-01-01 10:00:00'), (2, default);
insert into sales.orders by name select 3 as id, 'us' as region;
```

A table gets format version 2, or 3 if it has defaults, times in nanoseconds, variants or geometries; `with ('format-version' = 3)` chooses.
`location` in the same place says where a catalog's table goes, and everything else there becomes a property of the
table. Partitions are columns, or `year`, `month`, `day`, `hour`, `bucket(n, ..)` and `truncate(n, ..)` of them.

An insert keeps its query's order within each partition, so `order by` in it gives files that filters skip well. It is
one snapshot: readers see all of it or nothing. Several writers can insert into a table at once. In a directory each
change is a new `vN.metadata.json`, which the store itself lets only one writer make, so the store has to support
writing only if there is no object yet, as S3, Google Cloud Storage and Azure do. A directory that a catalog manages is refused.

Each column of a row group gets the encoding that is cheapest to fetch and undo, judged on a sample: a dictionary,
differences (`DELTA_BINARY_PACKED`), lengths before text (`DELTA_LENGTH_BYTE_ARRAY`) or plain values, with zstd only
where it pays. The property `write.parquet.compression-codec` (`zstd`, `gzip`, `snappy`, `lz4` or `none`) sets one
codec for all. A table made elsewhere that asks for `brotli` gets `zstd`, which other engines read as well. Spark's
vectorized reader takes differences from Iceberg 1.10 on and such text from 1.11 on; for older ones, set
`'iceblood.parquet.delta-encodings' = 'false'`.

The rows of one insert have to fit in memory.

A column of the type `FLOAT[3]` takes only lists of 3 elements. Iceberg's lists have no fixed length, so it is a list of
floats to other engines, and the 3 is in the table property `iceblood.list-length.<column id>`, which only iceblood checks.

```sql
update sales.orders set region = 'uk', placed = default where id = 2;
delete from sales.orders where id in (select id from returns);
merge into sales.orders o using changes c on o.id = c.id
  when matched and c.gone then delete
  when matched then update set region = c.region
  when not matched then insert (id, region) values (id, region);
truncate sales.orders;
```

These leave data files as they are and write down which of their rows are gone: position delete files in version 2,
deletion vectors in version 3. Changed rows go into new files, where version 3 keeps their row ids. A file with no rows
left goes away whole. If another writer changes the table meanwhile, the statement runs again from the new state.

`merge` also has `when not matched by source`, `do nothing`, `error`, `update set *` and `insert *` (by place), and
`by name`, as in DuckDB. Unlike there, it is an error if several rows of the source update one row, and a row that
`update .. from` or `delete .. using` meets several times counts once.

```sql
with old as (select id from archive.orders) delete from sales.orders o using old where o.id = old.id;
update sales.orders set region = 'us' where id = 3 returning id, upper(region) as region;
```

`insert`, `update`, `delete` and `merge` can have queries named before them, and `returning` answers with the rows that
they changed: as they are now, or as they were if they were deleted. For `merge`, `merge_action` says which it was.

```sql
create or replace table sales.top partitioned by (region) as select region, count(*) n from sales.orders group by region;
alter table sales.orders add column note varchar;
alter table sales.orders add column items.element.price decimal(9, 2);
alter table sales.orders rename column placed to placed_at;
alter table sales.orders alter column note set not null;
alter table sales.orders set partitioned by (month(placed_at));
alter table sales.orders set ('format-version' = '3', 'write.metadata.previous-versions-max' = '20');
drop table if exists sales.top;
create schema archive;
drop schema archive cascade;
```

A table made from a query gets its columns' types from it: every whole number is stored as a `bigint`, and every fraction
that isn't a decimal as a `double`. Variants and geometries keep their types, reference systems included. The table is there with its rows or not at all. A replaced table keeps its history, so
its older snapshots stay readable, but its columns are new ones.

`alter table` writes only metadata. A column can become wider (`int` to `bigint`, `float` to `double`, more digits before a
decimal's point, and in version 3 `date` to `timestamp`), and nothing else. Data that is there keeps its partitions when
those of the table change. A default for a new column, which older rows then have too, takes version 3.

`drop table` removes a table's directory. A catalog only forgets the table, and decides by itself about the files.
Outside a catalog tables can't be renamed, and those in a store can't be dropped yet.

```sql
create view sales.recent (id, region) as select id, region from sales.orders where placed_at > timestamp '2026-01-01';
create or replace view sales.recent as select * from sales.orders where region = 'eu';
alter view sales.recent rename to european;      -- only in a catalog
drop view sales.recent;
```

Views are kept as the Iceberg view specification says, with their query's dialect given as `duckdb`. A catalog that knows
views gives them to its other clients too. Without a catalog a view is a directory with its metadata in `view/metadata`,
which only iceblood looks for. Names without a schema mean what they meant when the view was made.

```sql
show tables;  show tables from sales;  show all tables;  show schemas;
describe sales.orders;  describe select region, count(*) from sales.orders group by region;
```

These answer with DuckDB's columns. A table's columns are described as it stores them. Those of a query have the types that
iceblood computes with, so `bigint` for every whole number.

## Looking after tables

Statements and names are those of Iceberg's Spark procedures. Arguments go by name or by place.

```sql
call system.rewrite_data_files('sales.orders');
call system.rewrite_data_files(table => 'sales.orders', sort_order => 'hilbert(region, customer)', where => 'day >= ''2026-12-01''',
    options => map('rewrite-all', 'true', 'partial-progress.enabled', 'true'));
call system.rewrite_position_delete_files('sales.orders');
call system.expire_snapshots(table => 'sales.orders', older_than => timestamp '2026-12-01', retain_last => 5);
call system.remove_orphan_files(table => 'sales.orders', dry_run => true);
call system.rewrite_manifests('sales.orders');
call system.rollback_to_snapshot('sales.orders', 5781947118336215154);
alter table sales.orders create tag audit as of version 5781947118336215154 retain 180 days;
alter table sales.orders create branch if not exists dev;
alter table sales.orders write ordered by region, placed desc;
```

| Procedure | What it does |
|---|---|
| `rewrite_data_files` | Compaction: joins small files, splits large ones, and leaves deleted rows out. See [below](#compaction) |
| `rewrite_position_delete_files` | Merges the delete files of a partition into one for each data file, or on version 3 into deletion vectors |
| `convert_equality_deletes` | Turns deletes by equality into deletes by position, so that reads needn't compare keys. Not one of Spark's |
| `expire_snapshots` | Forgets old snapshots and removes the files that only they had. By default those older than 5 days, but never the newest, nor those that branches and tags are at. `clean_expired_metadata` also forgets schemas and partition specs that nothing uses |
| `remove_orphan_files` | Removes files in the table's directory that nothing in the table names, once they are 3 days old. Less than 24 hours is refused, because a writer may be about to commit them. `dry_run` only lists them |
| `rewrite_manifests` | Writes the manifests again in order of the partitions, or of those in `sort_by`, so that planning reads fewer of them |
| `rollback_to_snapshot`, `rollback_to_timestamp`, `set_current_snapshot` | Go back to an earlier state |
| `cherrypick_snapshot`, `publish_changes`, `fast_forward` | Bring a staged snapshot or a branch into another |
| `compute_table_stats` | Counts about how many different values each column has, or each of `columns`, for the planner here and in other engines. For the newest snapshot, or `snapshot_id` |
| `compute_partition_stats` | Writes how many rows, files and deletes each partition has, and when it last changed |
| `add_files` | Makes Parquet files part of the table where they lie: one file, or all in a directory, `source_table => '`parquet`.`s3://bucket/dir`'`. Partition values come from directories called `day=2026-12-01`, or else from the footers. Columns are matched by field id, or by name in files without ids |
| `register_table` | Gives a table that is there already, by its metadata file, a name in the catalog |
| `repair_table` | Corrects sizes and numbers of rows that aren't what the files have, and with `repair_column_metrics` counts and bounds of columns. `dry_run` only counts them |
| `rewrite_table_path` | Prepares a move: writes the metadata again with `target_prefix` for `source_prefix`, and a list of files to copy, one `from,to` on each line. The table stays as it is. After the copy, `register_table` gives the new one its name. With `start_version`, the name of a metadata file, only what came after it. Search indexes need a `REINDEX` afterwards |
| `ancestors_of` | Lists the snapshots that the current one came from |

Files are only ever removed from the table's own directories. A table that was copied from elsewhere, or one with
`gc.enabled` set to false, is refused. Search indexes stay with the table when their snapshot expires.

### Compaction

Without `strategy` or `sort_order`, rows keep the order they are in (`binpack`). `strategy => 'sort'` sorts by the table's
own order, set with `ALTER TABLE .. WRITE ORDERED BY`. `sort_order` says another:

| `sort_order` | Good for |
|---|---|
| `a, day(b) desc nulls last` | Filters on the first column |
| `hilbert(a, b)` | Filters on either column or both. Any number up to 16, though each more makes the others weaker |
| `zorder(a, b)` | The same, a little less close |

Which files are rewritten, and how large the new ones are, follows Iceberg's options and defaults:
`target-file-size-bytes`, `min-file-size-bytes`, `max-file-size-bytes`, `min-input-files`, `max-file-group-size-bytes`,
`delete-file-threshold`, `delete-ratio-threshold`, `rewrite-all`, `remove-dangling-deletes`, and
`partial-progress.enabled` with `partial-progress.max-commits`, which commits part by part so that a run that stops keeps
what it did. `where` limits it to files that may have matching rows. Files of an older partition spec move to the newest.

Others can go on writing meanwhile. Rows that they delete from a file being rewritten are deleted from its successor. If
they replace such a file themselves, the call gives way and leaves nothing behind. Row ids stay as they are.

Not there yet: a branch other than `main`, and `output-spec-id`.

## Routine upkeep

Each write adds a snapshot and files. A reasonable routine for a table that is written often:

```sql
call system.rewrite_data_files('sales.orders');
call system.expire_snapshots(table => 'sales.orders', retain_last => 10);
call system.remove_orphan_files(table => 'sales.orders', dry_run => true);
call system.rewrite_manifests('sales.orders');
```

Run `remove_orphan_files` again without `dry_run` once the list looks right. Expired snapshots can't be read or
rolled back to. Compaction alone frees no space: the old files go when their snapshots expire.

iceblood can't query an older snapshot, a tag or a branch yet (no `AT` or `VERSION AS OF`). It can roll the table back.
