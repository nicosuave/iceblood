# Using iceblood

`iceblood` runs SQL and prints the result as CSV. `iceblood --help` lists every option.

```sh
iceblood [options] "select ..."
iceblood [options] --file query.sql
iceblood --explain --file query.sql   # print the plan without running it
iceblood --stats --file query.sql     # steps taken, and what each scan read and skipped
iceblood tables [NAMESPACE]           # list a catalog's namespaces or tables
```

## Tables

With `ICEBERG_CATALOG_URI` set and no `--warehouse`, names are looked up in that [catalog](#iceberg-rest-catalogs).
Otherwise a table is a directory under `--warehouse` (the current directory by default): `orders`, or
`sales.orders` for `sales/orders`. In quotes a name can also be a path or a URL, of a table's directory or of
[Parquet files](#parquet-files).

The directory's `metadata/version-hint.text` tells the table's version. Without one, the newest metadata
file in it counts, which in a store takes a listing.

## Parquet files

Files that no table knows can be queried where they are, on disk, in any [store](#storage) or on a web server, as in
DuckDB:

```sql
from 'orders.parquet';
select year, sum(total) from 's3://bucket/orders/*/*.parquet' where year = 2026 group by year;
select * from read_parquet(['a.parquet', 'gs://bucket/b/**/*.parquet'], union_by_name = true, filename = true);
select * from ['a.parquet', 'gs://bucket/b/**/*.parquet'] (union_by_name = true, filename = true);
select * from glob('data/*');
```

In a pattern `*` stands for any part of a name, `?` for one character, `[a-z]` and `[!a-z]` for one of these or none of
them, and `**` for any number of directories. A web server can't list its files, so patterns don't work there. A
directory stands for every `.parquet` file in it. Directories such as `year=2026` become columns, and a filter on one
leaves out its files before they are opened.

A path stands anywhere a table can, and reads as `read_parquet` does. A list of paths, and options in parentheses after
either, can also follow `FROM` directly, as in the fourth query. DuckDB has only `read_parquet` for those two.

The options are:

| Option | |
|---|---|
| `filename` | adds a column with each row's file. `filename = 'source'` names it. The column can also just be asked for by name, like `file_row_number` and `file_index` |
| `file_row_number` | adds the row's number in its file |
| `union_by_name` | reads files with different columns: what a file lacks is null, and types that differ meet in a wider one. It opens every file first |
| `hive_partitioning` | whether directories make columns. Without it, they do if all files have the same |
| `hive_types`, `hive_types_autocast` | their types, as in `{'year': INTEGER}`, and whether to guess those of the others |
| `binary_as_string` | takes bytes for text where the file doesn't say what they are |
| `allow_empty` | gives no rows where no file matches, which otherwise is an error |

Without `union_by_name` the first file says which columns there are. A later one that lacks a column of the query, or has
another type for it, is an error. If a file is replaced while a query reads it, the query fails rather than mix the two.

## Writing Parquet files

`COPY` writes a table or the rows of a query as Parquet files, to disk or to any [store](#storage), as in DuckDB:

```sql
copy sales.orders to 'orders.parquet';
copy (select * from 'big/*.parquet' order by id) to 's3://bucket/sorted.parquet' (compression zstd, row_group_size 500000);
copy sales.orders to 'gs://bucket/orders' (format parquet, partition_by (year, month), overwrite_or_ignore);
copy sales.orders from 'orders.parquet';
```

| Option | |
|---|---|
| `compression`, `codec` | `snappy`, which is the default, `zstd`, `gzip`, `lz4_raw` or `uncompressed` |
| `row_group_size` | rows in a row group, 122,880 at most by default |
| `partition_by` | columns that make directories such as `year=2026`. They are left out of the files, unless `write_partition_columns` is given |
| `file_size_bytes`, `row_groups_per_file`, `per_thread_output` | when to start another file: past a size (`'500MB'`), after so many row groups, or so that each worker has one |
| `overwrite`, `overwrite_or_ignore`, `append` | what to do if the directory isn't empty, which otherwise is an error: replace **everything** in it, replace files of the same names, or add files under new names |
| `filename_pattern`, `file_extension`, `hive_file_pattern` | names of files: `{i}` counts and `{uuid}` is new each time. `hive_file_pattern false` makes no directories |
| `kv_metadata` | adds to the footer, as in `{source: 'crm'}` |
| `return_files` | answers with the names of the files too |
| `write_empty_file` | `false` writes no file if there are no rows |

With `partition_by` or an option for several files, the target is a directory. Otherwise it is a file, which is
replaced if it is there. Files appear whole or not at all. If `COPY` fails midway, the files that it added are removed;
those that it had replaced already stay replaced. `overwrite` removes the old files last, and refuses a directory with
an Iceberg table in it.

Only `order by` in the query gives the rows an order. Columns that come from a table or a file as they are keep their
type. Whole numbers that a query computes are `BIGINT`, unsigned ones of 64 bits `DECIMAL(20, 0)`, and sums past 64 bits
`DECIMAL(38, 0)`. The rows have to fit in memory.

`COPY .. FROM` fills a table's columns by place, like `insert into .. from read_parquet(..)`, which has more options.

## Where the time goes

`EXPLAIN query` prints the plan. `EXPLAIN ANALYZE query` runs the query and prints what each step did instead of the answer:

```
7 rows in 131.79 ms, of which planning 41.68 ms, 2.14 MB in 9 requests

2. scan lineitem: 7 rows in 48.35 ms, 2.09 MB in 7 requests
   read 1,469,317 rows of 2 of 84 files, 2 of 2 row groups, 5 pages with 1.65 MB
   step                                            expected            rows   all workers       elapsed
   scan lineitem                                     46,730          46,068      74.35 ms
   into groups by l_shipmode, aggregates: 1           1,000               7       0.42 ms
   merge                                                                                        0.05 ms
```

- Parts are listed in the order they ran. Small inputs come first, and what they turn out to be decides the rest of the plan.
- `rows` is what a step let through, and `expected` what the planner thought. For a scan that counts the scan's own filters, not the keys that earlier tables left for it, which often keep far less. A step without a number wasn't estimated.
- `all workers` is the time that the workers spent in a step, added up, so it can be more than the part took. For a scan it includes waiting for the network. `elapsed` is for work before and after the workers run.
- The bytes in a heading came over the network, those of pages are compressed and may come from memory.

`EXPLAIN (ANALYZE, FORMAT JSON) query` gives the same as JSON. Over the server and ADBC the answer has DuckDB's columns `explain_key` and `explain_value`. Only queries can be explained so far.

## Making and filling tables

```sql
create table sales.orders (id bigint not null, at timestamp, region varchar default 'eu', items struct(sku varchar, n int)[])
  partitioned by (day(at), bucket(16, id)) with ('write.metadata.previous-versions-max' = '20');
insert into sales.orders (id, at) values (1, timestamp '2026-01-01 10:00:00'), (2, default);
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
update sales.orders set region = 'uk', at = default where id = 2;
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
alter table sales.orders rename column at to placed_at;
alter table sales.orders alter column note set not null;
alter table sales.orders set partitioned by (month(placed_at));
alter table sales.orders add partition field bucket(16, id) as shard;
alter table sales.orders replace partition field shard with bucket(32, id);
alter table sales.orders drop partition field bucket(32, id);
alter table sales.orders set ('format-version' = '3', 'write.metadata.previous-versions-max' = '20');
drop table if exists sales.top;
create schema archive;
drop schema archive cascade;
```

A table made from a query gets its columns' types from it: every whole number is stored as a `bigint`, and every fraction
that isn't a decimal as a `double`. The table is there with its rows or not at all. A replaced table keeps its history, so
its older snapshots stay readable, but its columns are new ones.

`alter table` writes only metadata. A column can become wider (`int` to `bigint`, `float` to `double`, more digits before a
decimal's point, and in version 3 `date` to `timestamp`), and nothing else. Data that is there keeps its partitions when
those of the table change. A default for a new column, which older rows then have too, takes version 3.

`drop table` removes a table's directory. A catalog only forgets the table, and decides by itself about the files.
Outside a catalog tables can't be renamed, and those in a store can't be dropped yet.

```sql
create view sales.recent (id, region) as select id, region from sales.orders where placed_at > timestamp '2026-01-01';
create or replace view sales.recent as select * from sales.orders where region = 'eu';
alter view sales.recent rename to european;
drop view sales.european;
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

## Earlier states of a table

```sql
select * from orders version as of 5781947118336215154;      -- a snapshot, or the name of a branch or a tag
select * from orders timestamp as of '2026-12-01 09:00:00';  -- what was current then
select * from orders at (tag => 'audit');                    -- or version, timestamp, branch
select * from orders.branch_dev;                             -- or tag_x, snapshot_id_n, at_timestamp_ms
```

The first two are Spark's and Trino's, with or without `FOR` in front, the third is DuckDB's, and the last is Spark's too. A
snapshot, a tag or a time is read with the columns that the table had then, a branch with those it has now. Times
without a zone are in UTC. A number after `TIMESTAMP AS OF` counts seconds. Snapshots that have expired are gone.

A branch can be written to like a table, with every statement that changes rows, and the rest of the table doesn't notice:

```sql
alter table orders create branch dev;
insert into orders.branch_dev select * from incoming;
update orders.branch_dev set region = 'eu' where region = 'EU';
call system.fast_forward('orders', 'main', 'dev');           -- now the table has it too
```

## What changed between snapshots

```sql
select * from table_changes('orders', start_snapshot_id => 5781947118336215154);
select * from table_changes('orders', start_timestamp => timestamp '2026-12-01', net_changes => true);
select * from table_changes('orders.branch_dev', identifier_columns => ['id']);
call system.create_changelog_view(table => 'orders', options => map('start-snapshot-id', '5781947118336215154'));
```

These give every row that a snapshot added or removed, with three more columns: `_change_type` is `INSERT` or `DELETE`,
`_change_ordinal` counts the snapshots from 0, and `_commit_snapshot_id` says which it was. The start is left out and
`end_snapshot_id` or `end_timestamp` is included. Without them it is everything until now. Rows that a change only copied to
another file don't show, and neither does compaction.

- `net_changes` leaves out rows that came and went in between.
- With `identifier_columns`, a row removed and one added with the same values there are an update, `UPDATE_BEFORE` and
  `UPDATE_AFTER`. If a snapshot has several of either with those values, they stay as they are.
- `create_changelog_view` is Iceberg's procedure for Spark. It makes a view, called `orders_changes` unless `changelog_view`
  says otherwise. The view stays, and without an end it shows later changes too.

Tables with delete files work as well. All of it needs the snapshots to be there still: what an expired one had can't be told.

## What a table says of itself

`orders.snapshots` is a table with a row for each snapshot. The others are `history`, `refs`, `metadata_log_entries`,
`manifests`, `partitions`, `files`, `data_files`, `delete_files` and `entries`, and for every snapshot at once
`all_files`, `all_data_files`, `all_delete_files`, `all_entries` and `all_manifests`. Trino's `"orders$files"` works too.
Columns are those of Iceberg, so that `readable_metrics` has the least and the greatest value of each column in a file:

```sql
select partition, count(*) files, sum(file_size_in_bytes) bytes from orders.data_files group by all order by files desc;
select file_path, readable_metrics.at.lower_bound from orders.files where record_count < 1000;
select * from orders.partitions version as of 5781947118336215154;
```

If there is a table that is really called `orders.files`, that is what the name means. `position_deletes` isn't there yet.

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
alter table sales.orders write ordered by region, at desc;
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
| `maintenance_report` | Changes nothing. Lists what is worth doing, best first, with the reason and the call that does it |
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
what it did. `where` limits it to files that may have matching rows. Files of an older partition spec move to the newest, or
to the one that `output-spec-id` says.

With `branch => 'dev'`, or as `orders.branch_dev`, this and the procedures for delete files and manifests work on a branch.

Others can go on writing meanwhile. Rows that they delete from a file being rewritten are deleted from its successor. If
they replace such a file themselves, the call gives way and leaves nothing behind. It also does if somebody deletes rows by
value, as Flink does, while files move to another partition spec. Row ids stay as they are.

## Geometries

Columns of the types geometry and geography hold well-known binary. They print as text (`POINT (1 2)`), become text and
bytes and come from them by a cast, and can be compared, sorted, grouped and joined on as bytes, as in DuckDB. There are
`st_astext`, `st_aswkb`, `st_asgeojson`, `st_geomfromtext`, `st_geomfromwkb`, `st_geomfromgeojson`, `st_point`, `st_x` to
`st_m`, `st_xmin` to `st_mmax`, `st_geometrytype`, `st_crs`, `st_setcrs`, `vertex_extract` and `&&`
(`st_intersects_extent`). In Arrow they are GeoArrow's `geoarrow.wkb` with the column's reference system.

In `CREATE TABLE` the types are `geometry`, `geometry('EPSG:3857')`, `geography` and `geography('OGC:CRS84', 'karney')`,
the last saying how edges run. Without a reference system they have Iceberg's own, longitude and latitude. Files and
manifests get the box around all geometries; for geographies only when they are points, since an edge on the globe can
leave the box around its ends. `&&` with a constant skips files and row groups by those boxes.

Geometric computation, such as distances and areas, isn't there.

## Variants

A variant holds a value of any type, and is written as in Parquet and Iceberg. It comes from a cast of anything
(`{'a': 1}::variant`) or from JSON (`'{"a": 1}'::json::variant`, `parse_json(..)`), and is taken apart by field (`v.a.b`,
`v['a']`, in the case that the data has) and by element (`v[1]`). What isn't there is null. A cast gives a value back as a
type: `v.a::bigint`, `v.l::varchar[]`. `v::json` and `to_json(v)` write JSON.

Variants of different kinds are never equal, and sort by kind: truth values, whole numbers with decimals, doubles, text,
bytes, UUIDs, moments, times, arrays and objects. `GROUP BY` and `DISTINCT` show equal values in their shortest form, so
`1.50` as `1.5`. Beside a number in a calculation, a variant is taken as that number's type, and `sum` takes whole numbers,
all as in DuckDB: write the cast where it matters.

There are `variant_extract`, `variant_extract_string`, `variant_exists`, `variant_contains`, `variant_keys`,
`variant_array_length`, `variant_type` and `variant_typeof`.

Variant columns are read from Parquet, ORC and Avro, inside structs, lists and maps too. A shredded one is put together
from whatever columns each file has for it. A query that takes only fields of it (`v.a`, `v.b.c::date`, `v.l[1].x`) reads
only the columns those are in, and a filter on such a field skips what the bounds of its column rule out.
In Arrow they are the extension type `arrow.parquet.variant`: a struct of `metadata` and `value`.

A variant column that is written is shredded by what the rows hold, chosen anew for each insert: a field that a tenth of
the objects have gets a column of the type that most of its values have, up to 300 columns. Those get bounds, in the
manifest too where all values are of that type. Whole numbers of several sizes in one field then come back in the
widest. Variants inside lists and structs are written whole.

## Storage

Tables can be in any of these stores. All but web servers can be written to:

| Store | URLs | Credentials, the first that is there |
|---|---|---|
| S3 and compatible stores | `s3://bucket/key` | the ones that AWS's own tools would find, see [below](#credentials-for-aws) |
| Google Cloud Storage | `gs://bucket/key` | `CLOUDSDK_AUTH_ACCESS_TOKEN`; a service account's or gcloud user's file, named by `GOOGLE_APPLICATION_CREDENTIALS` or where gcloud keeps it; the machine's service account at Google |
| Azure Blob Storage and Data Lake Storage Gen2 | `abfss://container@account.dfs.core.windows.net/key`, `az://container/key` | `AZURE_STORAGE_CONNECTION_STRING`; `AZURE_STORAGE_ACCOUNT` with `AZURE_STORAGE_SAS_TOKEN` or `AZURE_STORAGE_KEY`; `AZURE_STORAGE_TOKEN`; `AZURE_TENANT_ID` and `AZURE_CLIENT_ID` with `AZURE_CLIENT_SECRET` or `AZURE_FEDERATED_TOKEN_FILE`; the machine's managed identity at Azure |
| Any web server that serves ranges | `https://host/path` | none. Redirects are followed |

Without credentials, public buckets and containers still work. `AWS_ENDPOINT_URL` selects R2 or another
S3-compatible store, `STORAGE_EMULATOR_HOST` and `AZURE_STORAGE_ENDPOINT` select an emulator, and
`AWS_CA_BUNDLE` another set of certificates, for every store. Tokens that run out are renewed during a scan.

Google and Azure were run against the emulators fake-gcs-server (reads only, since it lacks the XML API's uploads) and Azurite, and against a stand-in that checks
signatures, tokens and their ends, all in [tests/cloud-stores](../tests/cloud-stores). They have yet to run against the real services. Google's workload
identity federation (`external_account` files) isn't supported.

### Credentials for AWS

They are looked for where the AWS CLI and boto3 look, in the same order. The first that is there is used, and if it
fails, so does the query: nothing further down is tried, so a query never runs as somebody else.

1. `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` and `AWS_SESSION_TOKEN`
2. The profile's `role_arn` with `source_profile` or `credential_source`, also when that profile assumes a role itself
3. A web identity, as on EKS: `AWS_WEB_IDENTITY_TOKEN_FILE` and `AWS_ROLE_ARN`, or the same in the profile
4. The profile's SSO account and role, with the token that `aws sso login` left behind, which is refreshed as long as it can be
5. Keys in `~/.aws/credentials`
6. The profile's `credential_process`
7. Keys in `~/.aws/config`
8. A container's credentials, as on ECS and with EKS Pod Identity
9. The role of the EC2 machine, by IMDSv2 only

`AWS_PROFILE` chooses the profile, `AWS_CONFIG_FILE` and `AWS_SHARED_CREDENTIALS_FILE` the files. The region comes from
`AWS_REGION`, `AWS_DEFAULT_REGION`, the profile or the EC2 machine, in this order, and a bucket elsewhere is still found.
Addresses can be set as for AWS's tools, with `AWS_ENDPOINT_URL_S3`, `endpoint_url` or a `services` section. All of it
goes for the catalogs of Glue and S3 Tables too. Credentials that end are renewed during a query, and an error
says where they were looked for.

Profiles that ask for an MFA code, and those of `aws login`, need `credential_process = aws configure
export-credentials --profile NAME` in a profile of their own.

[tests/cloud-stores](../tests/cloud-stores) compares this with boto3 for over 1,000 mixtures of settings, against a
stand-in for S3, STS, SSO, containers and EC2 that checks signatures and the ends of keys. It has yet to run against AWS itself.

## Cache

What a query reads of data files stays in memory, up to a quarter of the machine's (`--cache-memory MB`), so
`--repeat` runs and later queries on a server don't download it again. `--cold` turns that off between runs.
Pages that queries read again are also kept decompressed, in what that leaves of the same memory.

## Vector search

Vectors are columns of `list<float>` or `list<double>`. The nearest ones are found by sorting:

```sql
SELECT id, title FROM docs ORDER BY embedding <=> [0.12, -0.5, 0.33] LIMIT 10
```

| Function | Operator | |
|---|---|---|
| `array_distance` | `<->` | straight-line distance |
| `array_cosine_distance` | `<=>` | 1 less the cosine of the angle |
| `array_cosine_similarity` | | the cosine |
| `array_inner_product`, `array_dot_product` | | |
| `array_negative_inner_product`, `array_negative_dot_product` | | least for the best match, so it can be sorted by |

All of them also exist as `list_…`. They follow DuckDB: both vectors must have the same length and no nulls in them, and a
null vector has a null distance. `FLOAT[3]` is a list that must have 3 elements. Answers are always exact, by reading every
vector. An index is being built.

## Memory

`--memory 2000` keeps a query near 2,000 MB by moving what it gathers to temporary files, in the
system's temporary directory or the one that `--temp` names. By default the limit is 80% of the machine's memory less the cache. The
scan's buffers, the cache and the answer come on top, so allow about 100 MB more for wide text columns.
Joins without an equality and windows without `PARTITION BY` still need their input in memory.

## Searching text

```sql
select id, body from tickets where hasAllTokens(body, 'disk failure')   -- both words, anywhere
select id, body from tickets where hasAnyTokens(body, 'disk ssd nvme')  -- one of them
select id, body from tickets where hasPhrase(body, 'disk failure')      -- one right after the other
select count(*) from tickets where not hasToken(body, 'disk')           -- takes a single word
```

A word is a run of letters and digits, whatever their case. Everything else parts words, so
`node-7` is two. Chinese characters and hiragana count as a word each. The words to look for must be
constant. A null text is neither found nor not found.

`bm25` ranks. It takes a text column of a table and the words to look for, and gives more to texts that have
them often, are short, or have the rarer ones:

```sql
select id, bm25(body, 'disk failure') as score from tickets where hasAnyTokens(body, 'disk failure')
order by score desc, id limit 10
```

The formula is Lucene's, with k1 = 1.2 and b = 0.75. How rare a word is, and how long texts are on average, is
taken from the whole table, whatever else the query asks for. A text without the words has 0, a null has null.
Without an index it reads every text of the table for that. With one it reads the index, and the texts only of files
that the index doesn't cover.

A search or a ranking reads the text of every row, unless the column has an index:

```sql
create index on tickets using text (body)                              -- `with (positions = false)` makes it smaller
reindex tickets                                                        -- after new data came in
```

An index is optional and never changes an answer. It is a Puffin file beside the table's metadata, named in
its `statistics`, which other engines ignore. Data files that it doesn't cover are read as before. A text
that is only searched, and not shown, isn't read at all where the index can tell. `not` still reads the text.
On 4 million comments of Hacker News (586 MB compressed) an index took 12 seconds and 1.5 GB of memory to make
with 4 cores, and is 521 MB, of which positions are 280.

## Iceberg REST catalogs

```sh
export ICEBERG_CATALOG_URI=https://catalog.example.com/api/catalog
export ICEBERG_CATALOG_WAREHOUSE=sales
export ICEBERG_CATALOG_CREDENTIAL=client_id:client_secret   # or ICEBERG_CATALOG_TOKEN
iceblood "select count(*) from sales.lineitem"
iceblood tables
```

`ICEBERG_CATALOG_SCOPE` and `ICEBERG_CATALOG_OAUTH2_SERVER_URI` adjust how the credential is traded
for a token. For AWS, set `ICEBERG_CATALOG_AWS_SERVICE` to `glue` or `s3tables` instead, and
`ICEBERG_CATALOG_AWS_REGION` if it differs from `AWS_REGION`. Storage credentials that the catalog
hands out, for S3, Google or Azure, are used for that table's objects only and renewed before they run out.

A catalog that hands out none but offers remote signing signs each storage request instead, which costs a
round trip to it. Both ways were run against Lakekeeper, with and without OAuth, and 32 queries gave the same
answers as DuckDB.

## Server

`iceblood serve` answers SQL over HTTP with Apache Arrow streams, which any Arrow library reads:

```sh
iceblood serve --listen 127.0.0.1:8123 --warehouse s3://bucket/warehouse
curl -s --data 'select count(*) from lineitem' http://127.0.0.1:8123/v1/query > result.arrows
```

A client can read a large result as several streams at once, compressed with LZ4 or Zstandard.
Values for `?` or `$1` in a query travel beside it as Arrow, never as part of its text.
[protocol.md](protocol.md) describes it all. It only reads, unless it is started with
`--allow-writes`. To listen where other machines can connect, set
`ICEBLOOD_TOKEN`, which clients then send as a bearer token, and give `--cert` and `--key` for HTTPS.
Queries can name only the tables of its warehouse or catalog. `--allow-paths` lets them name any path or URL that the
server itself can read, [Parquet files](#parquet-files) included. `COPY .. TO` needs both options.
A result is held in memory until it is read.

Queries run in engine processes, which the server starts from its own program as it needs them, at most
two for each query that may run at once (`--queries`) and two more. A query that crashes takes its engine
with it, and the unread results of any others that shared it, but not the server, which starts a new one.

`--memory` and `--temp` work as for `iceblood`, for each query that runs, and the default is shared
by the queries that may run at once. Only the user who runs the server
can read the files. They go away with the query, and if an engine crashes or the server is killed, with
that.

Each engine keeps its own share of `--cache-memory`.
