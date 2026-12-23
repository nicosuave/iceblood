# Parquet files

Files without a table can be read and written where they are.

## Reading

Files that no table knows can be queried where they are, on disk, in any [store](storage.md#stores) or on a web server, as in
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

A path or pattern that ends in `.parquet` stands anywhere a table can, and reads as `read_parquet` does. A directory, or
a pattern that ends otherwise, needs `read_parquet`. A list of paths, and options in parentheses after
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

## Writing

`COPY` writes a table or the rows of a query as Parquet files, to disk or to any [store](storage.md#stores), as in DuckDB:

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
`DECIMAL(38, 0)`.

Rows that don't fit in `--memory` wait in temporary files and are read back in pieces. Then each piece starts a row group of
its own for every directory, so a small `--memory` with many directories makes small row groups. A single file, or one for
each directory, grows on disk as it is written. To S3, Google Cloud and Azure it is sent in parts of 32 MB, up to 320 GB
in all; for more, write several files. With many directories in a store, one may get several files.

`COPY .. FROM` fills a table's columns by place, like `insert into .. from read_parquet(..)`, which has more options.

## What isn't read

Pages compressed with Brotli, LZO or the older `LZ4`, and encrypted files. [JSON files](json.md) have a page of their own, and CSV files
aren't read at all.
