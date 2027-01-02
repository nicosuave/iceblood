# CSV files

iceblood can query and write standalone CSV files on local disk, in any [supported object store](storage.md#object-stores), or over HTTP/HTTPS (read-only), following DuckDB's `read_csv` and `COPY` interfaces. This page also covers writing [JSON](#writing-csv-and-json-files-copy) and [Arrow](#arrow-files) files with `COPY`.

```sql
FROM 'orders.csv';
SELECT region, sum(total) FROM 's3://bucket/orders/*/*.csv.gz' WHERE year = 2026 GROUP BY ALL;
SELECT * FROM read_csv('orders.txt', delim = '|', header = true, types = {'zip': 'VARCHAR'});
SELECT * FROM read_csv(['a.csv', 'b.csv'], union_by_name = true, filename = true);
SELECT * FROM sniff_csv('orders.csv');
```

## File detection and table functions

- **Direct paths in `FROM`**: Paths or globs ending in `.csv` or `.tsv` (optionally followed by `.gz` or `.zst`) can be queried directly as tables.
- **Explicit table functions**: `read_csv` (`read_csv_auto`) reads files with any name. `sniff_csv` returns the detected dialect, column types, and an equivalent `read_csv` call.
- **Globs, file lists, and Hive partitioning**: Same behavior as in [Parquet files](parquet.md#path-patterns-and-hive-partitioning).

## Dialect detection and type inference

Detection follows DuckDB's sniffer on a sample from the start of the file:

- **Dialect**: The delimiter, quote, escape, comment character, line ending, and number of leading lines to skip are chosen as the combination that yields the most consistent column count across the sample. One that reads every row by the rules comes before one that needs `strict_mode = false`.
- **Types**: Each column gets the first of `BOOLEAN`, `BIGINT`, `DOUBLE`, `TIME`, `DATE`, `TIMESTAMP`, `TIMESTAMPTZ`, and `VARCHAR` that accepts every sampled value. Date and timestamp formats are detected as well.
- **Header**: The first row is a header when its values do not fit the types of the rows below it.

## `read_csv` options

| Option | Description |
|---|---|
| `delim` (`sep`), `quote`, `escape`, `comment`, `new_line` | Dialect characters. `delim` may have up to 4 bytes. For `delim`, `quote` and `escape`, `''` or `NULL` means none, and none is detected |
| `header`, `skip` | Whether the first row holds column names, and lines to skip before it |
| `columns` | Explicit column name-to-type schema for the whole file: a `STRUCT`, a `MAP(VARCHAR, VARCHAR)` in entry order, or a `LIST` of two-text-field structs or rows (`name`, `type`). Types can be those of `CREATE TYPE`, as in `types` |
| `names`, `types` (`dtypes`, `column_types`) | Column names, and types by position or by name (accepts the same schema forms as `columns` in addition to a list of types) |
| `auto_detect`, `all_varchar`, `auto_type_candidates` | Disable detection, read all columns as `VARCHAR`, or restrict the inferred types. Without detection, date and timestamp formats are not detected either |
| `sample_size`, `files_to_sniff` | Rows sampled per file (default: `20480`, `-1` for a full scan) and maximum files sampled (default: `10`, `-1` for all) |
| `nullstr`, `allow_quoted_nulls`, `force_not_null` | Strings read as `NULL`, whether they count inside quotes, and columns that are never `NULL` |
| `dateformat`, `timestampformat` | Explicit `strptime` format strings |
| `decimal_separator`, `thousands` | Number formatting characters |
| `null_padding`, `strict_mode` | Fill missing trailing columns with `NULL`, and accept files that break the quoting rules |
| `ignore_errors` | Skip rows that cannot be parsed or converted |
| `store_rejects`, `rejects_table`, `rejects_scan`, `rejects_limit`, `rejects_line_size_limit` | Skip them and [record why](#rejected-rows) |
| `normalize_names` | Turn column names into identifiers |
| `max_line_size` | Maximum bytes per row (default: 2,000,000) |
| `compression`, `encoding` | `'auto'`, `'none'`, `'gzip'`, or `'zstd'`, and `'utf-8'` (default), `'utf-16'`, or `'latin-1'` |
| `parallel` | Set `false` to read each file on one worker |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty`, [`schema`](parquet.md#given-schemas) | Same semantics as [`read_parquet`](parquet.md#read_parquet-options) |

## Rejected rows

```sql
SELECT * FROM read_csv('orders.csv', store_rejects = true);
SELECT line, column_name, error_type, csv_line, error_message FROM reject_errors;
```

`store_rejects = true` skips the rows that `ignore_errors` skips and writes one row per error to the temporary table `reject_errors`, and one row per file with errors to `reject_scans`. Both share `scan_id` and `file_id`. A row of the file can have several errors.

| Column of `reject_errors` | Description |
|---|---|
| `line` | Row number in the file, counting the header, blank lines, and comments. A row with line breaks in quotes counts once |
| `line_byte_position`, `byte_position` | Where the row and the error start, from 1 |
| `column_idx`, `column_name` | Column of the error. For missing columns, `column_idx` is the number of columns found |
| `error_type` | `CAST`, `MISSING COLUMNS`, `TOO MANY COLUMNS`, `UNQUOTED VALUE`, `LINE SIZE OVER MAXIMUM`, or `INVALID ENCODING` |
| `csv_line`, `error_message` | The row as written, cut to `rejects_line_size_limit` bytes, and the error |

`reject_scans` holds the path, dialect, column types, and options of each file. `rejects_table` and `rejects_scan` rename the tables, and `rejects_limit` caps the errors per scan. Later statements with the same two names append to them, with a new `scan_id`. Servers do not support these options.

The errors are found by a second scan after the query, and a file that has some is then read a third time on one worker, held in memory.

## Writing CSV and JSON files (`COPY`)

```sql
COPY sales.orders TO 'orders.csv';
COPY (SELECT * FROM 'big/*.parquet' ORDER BY id) TO 's3://bucket/sorted.csv.gz' (DELIMITER '|', NULLSTR 'NA');
COPY sales.orders TO 'gs://bucket/orders' (FORMAT json, PARTITION_BY (year), OVERWRITE_OR_IGNORE);
COPY sales.orders FROM 'orders.csv' (HEADER);
```

The format comes from the `format` option or the file name: `.json`, `.jsonl`, and `.ndjson` are JSON, `.geojson` and `.geojsonl` are [GeoJSON](json.md#geojson), `.parquet` is Parquet, `.arrow`, `.feather`, `.ipc`, and `.arrows` are [Arrow](#arrow-files), and everything else is CSV. Names of other data formats (`.orc`, `.avro`, `.xlsx`, `.xls`, `.xml`) are refused by `COPY ... TO` unless a `format` is given. A trailing `.gz` or `.zst` compresses the file. `FORMAT blob` writes the bytes of a single `BLOB` column, one value after the other. The file name can be an expression in parentheses over literals and session variables: `COPY t TO (getvariable('dir') || '/t.csv')`. Options can also be written without parentheses, as in Postgres: `COPY t FROM 'x.csv' CSV HEADER DELIMITER '|' NULL AS 'NA'`.

| Option | Format | Description |
|---|---|---|
| `delim` (`sep`, `delimiter`), `quote`, `escape`, `comment` | CSV | Dialect characters (defaults: `,`, `"`, `"`, `#`) |
| `header` | CSV | Write column names in the first row (default: `true`) |
| `nullstr` (`null`) | CSV | Text for `NULL` (default: empty) |
| `force_quote` | CSV | Columns that are always quoted, or `*` |
| `new_line`, `prefix`, `suffix` | CSV | Line ending, and text before and after the rows |
| `array` | JSON | Write one JSON array instead of one object per line. With `geojson`, a `FeatureCollection` |
| `geometry_column`, `id_column`, `bbox` | GeoJSON | See [GeoJSON](json.md#geojson) |
| `dateformat`, `timestampformat` | Both | `strftime` format strings (`TIMESTAMPTZ` uses the session time zone; in CSV applies to `TIMESTAMP` and `TIMESTAMPTZ`, in JSON also to nanosecond timestamps and nested values) |
| `compression` | Both | `auto` (by file name), `none`, `gzip`, or `zstd` |
| `row_groups_per_file`, `row_group_size` | Both | Start the next file after so many batches, of so many rows each (default: `122880`). `row_group_size_bytes` is refused beside `row_groups_per_file`: use `file_size_bytes` |
| `partition_by`, `partition_path`, `order_by`, `file_size_bytes`, `per_thread_output`, `overwrite`, `append`, `filename_pattern`, `return_files`, … | Both | Same semantics as [Parquet](parquet.md#copy--to-options) |

**`COPY ... FROM`** loads CSV files by column position and JSON files by key, using the table's column types instead of inferred ones. It takes the options of `read_csv` and `read_json`, except those that rename, retype, or add columns. For those, use `INSERT INTO ... SELECT ... FROM read_csv(...)`.

**`INSERT INTO ... SELECT`** of bare columns of one CSV file (or `*`) reads the values that go into `VARCHAR` columns as they are written: `1.50` stays `1.50` and `007` stays `007`, whatever type was inferred. Integer columns are read from the text too, so `0.5` becomes `1` as with `CAST('0.5' AS INTEGER)`. With `ignore_errors`, rows with a value that does not fit the type of the table's column are skipped. A query with an expression, a filter, a join, or an `ORDER BY` converts the inferred types.

### Arrow files

```sql
COPY sales.orders TO 'orders.arrow';
COPY (SELECT * FROM 'big/*.parquet') TO 's3://bucket/big.feather' (COMPRESSION lz4, ROW_GROUP_SIZE 1000000);
COPY sales.orders TO 'orders.arrows';
```

`FORMAT arrow` (`.arrow`, `.feather`, `.ipc`) writes the Arrow IPC file format, which is Feather V2, and `FORMAT arrows` (`.arrows`) the IPC stream format, which has no footer and can be read from a pipe. The names are those of DuckDB's `nanoarrow` extension. iceblood doesn't read either: `COPY ... FROM` refuses these files.

| Option | Description |
|---|---|
| `compression` | Codec of the buffers inside record batches: `none` (default), `lz4`, or `zstd`. Uncompressed files can be memory-mapped without a copy, and every reader takes them. Names ending in `.gz` or `.zst` are refused, since Arrow readers don't decompress whole files |
| `row_group_size` (`batch_size`, `chunk_size`) | Maximum rows per record batch (default: `122880`). Batches end earlier at 256 MB of values in memory, and at 64 MB where a few long strings repeat |
| `row_groups_per_file` (`batches_per_file`) | Record batches per file, after which the next one begins |
| `kv_metadata` | Key-value metadata of the schema: `{source: 'crm'}` |
| `partition_by`, `partition_path`, `order_by`, `file_size_bytes`, `per_thread_output`, `overwrite`, `append`, `filename_pattern`, `return_files`, … | Same semantics as [Parquet](parquet.md#copy--to-options) |

- **Types**: as in [results over HTTP](protocol.md#types), with `iceblood:type` metadata on fields whose SQL type Arrow doesn't tell, and narrow integers, `FLOAT`, `TIMESTAMP_S` and `TIMESTAMP_MS` as Arrow's own. Inside lists, structs and maps these four are `Int64` (`UBIGINT` is `Decimal128(20, 0)`), `Float64` and microseconds. `HUGEINT` is `Decimal128(38, 0)`, and a value of more than 38 digits fails the statement. `UUID` is `FixedSizeBinary(16)`. `JSON`, `ENUM`, `BIT`, `TIMETZ`, `TIME_NS`, `UHUGEINT`, and `BIGNUM` are `Utf8`, fixed-size arrays are `List`, geometries are WKB with the extension `geoarrow.wkb`, and variants are `arrow.parquet.variant`.
- **Dictionaries**: none are written. The file format allows one dictionary per column, which would have to be known before the first batch.
- **Streaming**: batches are written while the query runs, under the same conditions as [Parquet row groups](parquet.md#write-behavior-and-memory-limits), except that `per_thread_output` collects the result first. So does a number that outgrows its column's type.

## Exporting a database (`EXPORT DATABASE`)

<!-- not run: the import is for another database -->
```sql
EXPORT DATABASE 'backup' (FORMAT parquet, COMPRESSION zstd);
IMPORT DATABASE 'backup';
```

`EXPORT DATABASE` writes the current database to a directory or an object store prefix in DuckDB's layout, so either engine can import the other's export: one file per table, `schema.sql` with the `CREATE` statements, and `load.sql` with one `COPY ... FROM` per table with rows. All tables are read at one snapshot. The format is CSV unless `FORMAT` says otherwise, and the other options are those of `COPY ... TO`, except the ones that split a table into several files. Arrow files can't be imported, so they are refused.

`IMPORT DATABASE` runs both scripts in the current database and looks for the files in the given directory, so an export can be moved. It is not atomic: a failed import leaves what was created before the error.

- **Exported**: schemas, sequences at their current position, types, tables with `NOT NULL` and defaults, macros, views, and comments. DuckDB does not export comments.
- **Not exported**: temporary tables, partitioning, table properties, snapshots, and search indexes.
- **Defaults**: tables with `DEFAULT` values are imported with Iceberg format version 3, which they require.

To copy a database into another catalog without files in between, use [`COPY FROM DATABASE`](storage.md#copying-a-database-copy-from-database).

## Differences from DuckDB

- **Numeric types**: Integers beyond 64 bits are `DECIMAL(38, 0)` instead of `HUGEINT`, and those beyond 38 digits stay `VARCHAR`. `FLOAT` is read as `DOUBLE`, and `DECIMAL(p, s)` is not accepted in `auto_type_candidates`.
- **Dates and times**: `epoch`, BC dates, `24:00:00`, and times with zone names (`Europe/Berlin`) are not inferred and stay `VARCHAR`.
- **`INSERT`**: Where the text is not read as the column's type to begin with, `true` can go into a numeric column and `1.0` into a `BOOLEAN` one, which are errors in DuckDB.
- **`union_by_name`**: Columns whose types have no common supertype become `VARCHAR`, where DuckDB picks one that can fail on conversion.
- **`ignore_errors`**: A row is skipped if any typed column fails to convert, including columns the query does not select.
- **`store_rejects`**: Errors are recorded for every row of the files, also with `LIMIT` and for columns the query does not select. `byte_position` is set for every type, `error_type` is `VARCHAR` instead of an `ENUM`, and ids are `BIGINT`.
- **Buffers**: Rows do not have to fit in `buffer_size`, which is accepted and otherwise ignored.
- **Row order**: Parallel scans do not preserve input order unless `ORDER BY` is specified.
- **`COPY ... TO`**: Columns created without quotes have lowercase names. Unnamed expressions are named by their text, `AB+1`, where DuckDB writes `(AB + 1)`. In JSON, `dateformat` and `timestampformat` apply inside nested columns too, except in unions.

## Performance notes

- Uncompressed files are split into chunks and parsed in parallel, including files with quoted line breaks. Compressed files are read on a single worker.
- `WHERE` conditions of the form `=`, `IN`, `BETWEEN`, `<`, `>` and `LIKE 'prefix%'` on `VARCHAR` columns are tested on the bytes of the file as each value is read. The remaining values of a row that fails are neither unquoted nor copied, only counted.
- Filters on Hive partition columns, `filename`, or other per-file constants, including expressions over them such as `substr(filename, -14, 10) = '2026-01-02'`, prune excluded files before opening, sniffing, or decompressing them when `columns` is given or on [external tables](tables.md#tables-over-existing-files). Without `columns`, the files sampled for type inference (`files_to_sniff`, default 10) stay unchanged and excluded files beyond the sample are skipped.
- With `auto_detect = false` and `columns`, only the first 64 KB of each selected file are read before the scan, for many files concurrently. `CREATE TABLE ... AS SELECT` detects the files' format once.
- Only projected columns are converted. `COPY` writes rows while the query runs. Benchmarks: [`csv_files_speed.py`](../tests/functions/csv_files_speed.py), [`copy_text_speed.py`](../tests/functions/copy_text_speed.py).
