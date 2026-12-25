# CSV files

iceblood can query and write standalone CSV files on local disk, in any [supported object store](storage.md#object-stores), or over HTTP/HTTPS (read-only), following DuckDB's `read_csv` and `COPY` interfaces. This page also covers [writing JSON files with `COPY`](#writing-csv-and-json-files-copy).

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
| `delim` (`sep`), `quote`, `escape`, `comment`, `new_line` | Dialect characters. `delim` may have up to 4 bytes |
| `header`, `skip` | Whether the first row holds column names, and lines to skip before it |
| `columns` | Explicit column name-to-type map for the whole file |
| `names`, `types` (`dtypes`, `column_types`) | Column names, and types by position or by name |
| `auto_detect`, `all_varchar`, `auto_type_candidates` | Disable detection, read all columns as `VARCHAR`, or restrict the inferred types. Without detection, date and timestamp formats are not detected either |
| `sample_size`, `files_to_sniff` | Rows sampled per file (default: `20480`, `-1` for a full scan) and maximum files sampled (default: `10`, `-1` for all) |
| `nullstr`, `allow_quoted_nulls`, `force_not_null` | Strings read as `NULL`, whether they count inside quotes, and columns that are never `NULL` |
| `dateformat`, `timestampformat` | Explicit `strptime` format strings |
| `decimal_separator`, `thousands` | Number formatting characters |
| `null_padding`, `strict_mode` | Fill missing trailing columns with `NULL`, and accept files that break the quoting rules |
| `ignore_errors` | Skip rows that cannot be parsed or converted |
| `normalize_names` | Turn column names into identifiers |
| `max_line_size` | Maximum bytes per row (default: 2,000,000) |
| `compression`, `encoding` | `'auto'`, `'none'`, `'gzip'`, or `'zstd'`, and `'utf-8'` (default), `'utf-16'`, or `'latin-1'` |
| `parallel` | Set `false` to read each file on one worker |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty` | Same semantics as [`read_parquet`](parquet.md#read_parquet-options) |

## Writing CSV and JSON files (`COPY`)

```sql
COPY sales.orders TO 'orders.csv';
COPY (SELECT * FROM 'big/*.parquet' ORDER BY id) TO 's3://bucket/sorted.csv.gz' (DELIMITER '|', NULLSTR 'NA');
COPY sales.orders TO 'gs://bucket/orders' (FORMAT json, PARTITION_BY (year), OVERWRITE_OR_IGNORE);
COPY sales.orders FROM 'orders.csv' (HEADER);
```

The format comes from the `format` option or the file name: `.json`, `.jsonl`, and `.ndjson` are JSON, `.parquet` is Parquet, and everything else is CSV. A trailing `.gz` or `.zst` compresses the file.

| Option | Format | Description |
|---|---|---|
| `delim` (`sep`, `delimiter`), `quote`, `escape`, `comment` | CSV | Dialect characters (defaults: `,`, `"`, `"`, `#`) |
| `header` | CSV | Write column names in the first row (default: `true`) |
| `nullstr` (`null`) | CSV | Text for `NULL` (default: empty) |
| `force_quote` | CSV | Columns that are always quoted, or `*` |
| `new_line`, `prefix`, `suffix` | CSV | Line ending, and text before and after the rows |
| `array` | JSON | Write one JSON array instead of one object per line |
| `dateformat`, `timestampformat` | Both | `strftime` format strings |
| `compression` | Both | `auto` (by file name), `none`, `gzip`, or `zstd` |
| `partition_by`, `file_size_bytes`, `per_thread_output`, `overwrite`, `append`, `filename_pattern`, `return_files`, … | Both | Same semantics as [Parquet](parquet.md#copy--to-options) |

**`COPY ... FROM`** loads CSV files by column position and JSON files by key, using the table's column types instead of inferred ones. It takes the options of `read_csv` and `read_json`, except those that rename, retype, or add columns. For those, use `INSERT INTO ... SELECT ... FROM read_csv(...)`.

## Differences from DuckDB

- **Numeric types**: Integers beyond 64 bits are `DECIMAL(38, 0)` instead of `HUGEINT`, and those beyond 38 digits stay `VARCHAR`. `FLOAT` is read as `DOUBLE`, and `DECIMAL(p, s)` is not accepted in `auto_type_candidates`.
- **Dates and times**: `epoch`, BC dates, `24:00:00`, and times with zone names (`Europe/Berlin`) are not inferred and stay `VARCHAR`.
- **`union_by_name`**: Columns whose types have no common supertype become `VARCHAR`, where DuckDB picks one that can fail on conversion.
- **`ignore_errors`**: A row is skipped if any typed column fails to convert, including columns the query does not select. Rejected rows cannot be stored (`store_rejects`).
- **Buffers**: Rows do not have to fit in `buffer_size`, which is accepted and otherwise ignored.
- **Row order**: Parallel scans do not preserve input order unless `ORDER BY` is specified.
- **`COPY ... TO`**: Columns created without quotes have lowercase names. Unnamed expressions are named by their text, `AB+1`, where DuckDB writes `(AB + 1)`. In JSON, `dateformat` and `timestampformat` apply inside nested columns too, except in unions.

## Performance notes

- Uncompressed files are split into chunks and parsed in parallel, including files with quoted line breaks. Compressed files are read on a single worker.
- Only projected columns are converted. With 4 threads on local files of 100 to 550 MB, most queries take 0.4x to 1.4x DuckDB's time, `gzip` files 1.4x to 1.6x, and `ignore_errors` 2.2x. Writing takes 0.8x to 1.4x, and 1.9x for long text. Benchmarks: [`csv_files_speed.py`](../tests/functions/csv_files_speed.py), [`copy_text_speed.py`](../tests/functions/copy_text_speed.py).
