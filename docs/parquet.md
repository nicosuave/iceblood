# Parquet files

iceblood can query and write standalone Parquet files directly on local disk, in any [supported object store](storage.md#object-stores), or over HTTP/HTTPS—without an Iceberg table or catalog.

## Reading Parquet files

Use a path, URL, glob pattern, or `read_parquet` directly in `FROM` (following DuckDB syntax):

```sql
FROM 'orders.parquet';
SELECT year, sum(total) FROM 's3://bucket/orders/*/*.parquet' WHERE year = 2026 GROUP BY year;
SELECT * FROM read_parquet(['a.parquet', 'gs://bucket/b/**/*.parquet'], union_by_name = true, filename = true);
SELECT * FROM ['a.parquet', 'gs://bucket/b/**/*.parquet'] (union_by_name = true, filename = true);
SELECT * FROM glob('data/*');
```

### Path patterns and Hive partitioning

- **Built names**: The path or list can be any constant expression, such as `read_parquet(list_transform(range(3), lambda i: 'part' || i || '.parquet'))`. This holds for `read_csv`, `read_json` and `glob` too.
- **Globs**: `*` matches any characters within a path segment, `?` matches a single character, `[a-z]` / `[!a-z]` match character classes, and `**` matches across any number of directories. Globbing is not available over plain HTTP/HTTPS (web servers cannot list directories).
- **Direct paths vs. `read_parquet`**: Any path or glob ending in `.parquet` can appear directly in `FROM` (behaving like `read_parquet`). Directories (which read all `.parquet` files inside) and patterns without a `.parquet` suffix require `read_parquet(...)`. As an extension beyond DuckDB, iceblood also accepts a path list and parenthesized options directly after `FROM`.
- **Round trips**: All remote files named by path are opened with one request each for the end, 256 KiB if they are few. A file that is a table by itself is also asked for its first 1 MiB at the same time, up to 16 of these per query. Such files up to 1.25 MiB are then in memory after one round trip. Longer files' first request is cancelled when the ends have arrived. A list of several files gets no such request.
- **File structs**: `read_parquet`, `read_csv` and `read_json` also take a file, or list elements, as a struct with a `filename`, such as `[{'filename': 'a.parquet', 'etag': '..'}]`. The name can't be a glob. Other fields are accepted and unused: `file_size` and `footer_size` have to be unsigned integers, `footer_size` from 1 to 2147483647, but aren't compared with the file.
- **Single files**: `read_single_parquet_file`, `read_single_csv_file` and `read_single_json_file` have the options of the functions above, and refuse globs and lists.
- **Hive partitioning**: Directory segments like `year=2026` are exposed as virtual columns. Predicates on partition columns prune non-matching files before opening them. A key replaces a column of the same name in the files.

### `read_parquet` options

| Option | Description |
|---|---|
| `filename` | Adds a string column with each row's file path (`filename = 'source'` customizes the column name). Virtual columns `filename`, `file_row_number`, `file_row_group_number`, and `file_index` can also be selected directly by name. A filter on `file_row_group_number`, the 0-based number of the row group in its file, skips other row groups |
| `file_row_number` | Adds a column with each row's 0-based index within its file |
| `union_by_name` | Merges files with differing schemas: missing columns produce `NULL`, and differing types widen to a common supertype, also inside lists, maps and structs, whose fields are matched by name. Reads footers from all matching files upfront |
| `schema` | Names, types and defaults of the columns, found by field id or by name ([below](#given-schemas)) |
| `hive_partitioning` | Explicitly enable/disable Hive partition columns (default: enabled automatically if all files share the same partition keys) |
| `hive_types`, `hive_types_autocast` | Specify explicit Hive partition column types (e.g. `{'year': INTEGER}`): whole numbers of up to 64 bits, `VARCHAR`, `DATE`, `TIMESTAMP`, `TIMESTAMPTZ`, `BOOLEAN` and control automatic type inference for unspecified partition columns |
| `binary_as_string` | Treat untyped Parquet `BYTE_ARRAY` columns as `VARCHAR` instead of `BLOB` |
| `int96_as` | `'timestamp_ns'` reads `INT96` columns as `TIMESTAMP_NS`; `'timestamp'` (default) truncates them to microseconds. `INT96` inside nested values and `'struct'` are unsupported |
| `can_have_nan` | Accepted for compatibility: files whose statistics leave out `NaN` counts are never pruned wrongly, with or without it |
| `allow_empty` | Return zero rows instead of an error when a glob matches no files |

Without `union_by_name`, the schema of the first file governs the query, and a later file that lacks a referenced column fails it. Values of other types are cast to those of the first file, as in DuckDB, if there are at most 64 files. With more, or with types that have no cast or nested ones that differ, queries that read the column fail. A column whose type in the first file is Arrow's null type, as pyarrow and pandas write one without any value, takes its type from the first file that has another, where DuckDB refuses the later file. If a file is modified in place mid-scan, the query fails rather than returning inconsistent data.

As in DuckDB, a column whose name an earlier one has in any case gets a number: `a`, `A`, `a` are read as `a`, `A_1`, `a_2`. So do the fields of a struct. `"a.b"` is the column of that name, and `a.b` the field `b` of the struct `a`.

### Given schemas

`schema` maps field ids, or column names, of the files to the columns of the result:

```sql
SELECT * FROM read_parquet('events/*.parquet', schema = MAP {
    1: {name: 'id', type: 'BIGINT', default_value: NULL},
    2: {name: 'source', type: 'VARCHAR', default_value: 'web'}
});
```

- Values are cast to `type`. A file without the column yields `default_value`. Other columns of the files are left out.
- Keys are all integers (field ids) or all strings (names, in any case).
- A struct's fields are matched by name, and missing ones are `NULL`. A fourth field, `children`, holds such a map for the parts of a nested type instead: the fields of a struct, `element` of a list, or `key` and `value` of a map.
- Directories such as `year=2024` add columns only with `hive_partitioning = true` or `hive_types`.
- `union_by_name` cannot be combined with it. `read_csv` and `read_json` take the same option and match by name.

The footers of all files are read. A struct that has no field in common with its `type` fails the query even if the query does not read it, where DuckDB fails only when it reads the whole struct.

### File metadata

Each function takes a path, a glob, or a list, and returns DuckDB's columns. Only footers are read, and by the page index and Bloom filter functions these structures.

| Function | One row per |
|---|---|
| `parquet_schema(...)` | Schema element: physical, converted, and logical type, repetition, field id, and the resulting SQL type (`duckdb_type`) |
| `parquet_metadata(...)` | Column chunk: row group, statistics, codec, encodings, sizes, and offsets of pages, page indexes, and Bloom filters. `encoding_stats`, `geo_types`, and `key_value_metadata` are missing |
| `parquet_page_index(...)` | Data page of the page index: offset, compressed size, first row, row count, `NULL` count, bounds, and boundary order |
| `parquet_bloom_probe(files, column, value)` | Row group: whether its Bloom filter excludes `value`. Row groups without a filter return `false` |
| `parquet_full_metadata(...)` | File: the rows of the four other metadata functions as lists of structs |
| `parquet_file_metadata(...)` | File: writer, row and row group counts, file and footer size |
| `parquet_kv_metadata(...)` | Key-value pair of the footer (`BLOB`; `decode(value)` for text) |

`read_text('notes/*.md')` and `read_blob(...)` return whole files of any format, one per row, as `filename`, `content`, `size`, and `last_modified`.

## Writing Parquet files (`COPY`)

`COPY ... TO` exports a table or query result to Parquet on local disk or in any writable [object store](storage.md#object-stores):

```sql
COPY sales.orders TO 'orders.parquet';
COPY (SELECT * FROM 'big/*.parquet' ORDER BY id) TO 's3://bucket/sorted.parquet' (COMPRESSION zstd, ROW_GROUP_SIZE 500000);
COPY sales.orders TO 'gs://bucket/orders' (FORMAT parquet, PARTITION_BY (year, month), OVERWRITE_OR_IGNORE);
COPY sales.orders FROM 'orders.parquet';
```

### `COPY ... TO` options

| Option | Description |
|---|---|
| `compression`, `codec` | `snappy` (default), `zstd`, `gzip`, `lz4_raw`, or `uncompressed`. Brotli is only read |
| `row_group_size` | Maximum rows per row group (default: `122880`). Streamed row groups of wide rows end earlier, at 256 MB of uncompressed values |
| `row_group_size_bytes` | Maximum bytes per row group, encoded but not compressed (`'64MB'`, at most 4 GB). The row count adapts to the bytes of the rows before. A row above the limit gets a row group of its own. DuckDB counts the bytes of values in memory, so the same limit gives other row groups there |
| `parquet_version` | `V1` (default) writes plain and dictionary pages, which every reader takes. `V2` also uses `DELTA_BINARY_PACKED` and `DELTA_LENGTH_BYTE_ARRAY` where they are smaller |
| `data_page_size_limit`, `string_dictionary_page_size_limit`, `dictionary_size_limit` | Maximum bytes of a page before compression (default 1 MiB, and never more than 16,384 rows), bytes of a dictionary (default 1 MiB), and values of a dictionary (default 65,536; `0` for no dictionaries). Setting `dictionary_size_limit` without `string_dictionary_page_size_limit` lifts the 1 MiB default for fixed-width columns while keeping it for text; an explicit byte limit applies to all columns |
| `order_by` | Columns or expressions over the output columns to sort each file by, `ORDER_BY (day DESC, id NULLS LAST)`. The target is a directory. Unlike in DuckDB, whose files are sorted runs, rows without `partition_by` are also in order from one file to the next |
| `partition_path` | Expression over the `partition_by` columns that names the directory of each partition, relative to the target, in place of `key=value`: `PARTITION_PATH format('{}/{:02d}', year, month)`. Fails if two partitions share a directory, or if a path is null, empty, absolute, or contains `..`. Not with `hive_file_pattern false` |
| `partition_by` | Columns used to create Hive partition directories (`year=2026/...`). Partition columns are omitted from the data files unless `write_partition_columns` is set. On file systems that ignore case, as on macOS and Windows, a value that differs only in case from that of a directory there gets one with its letters percent-encoded (`c=DE`, `c=%64%65`) |
| `file_size_bytes`, `row_groups_per_file`, `per_thread_output` | File-splitting controls: rotate after a target size (e.g. `'500MB'`), after a row-group count, or write several files side by side: `min(workers, 16, ceil(rows / row_group_size))` files (one for empty output), determined by rows, `row_group_size` and workers rather than timing. A fast local disk takes several files faster than one, since the kernel serializes buffered writes to a file |
| `overwrite`, `overwrite_or_ignore`, `append` | Directory conflict modes (non-empty target directories error by default): replace **all** files in the directory, replace only colliding filenames, or add uniquely named files |
| `filename_pattern`, `file_extension`, `hive_file_pattern` | Customize output filenames (`{i}` = sequence number, `{uuid}` = random UUID). Set `hive_file_pattern false` to write flat files without partition directories |
| `write_bloom_filter`, `bloom_filter_false_positive_ratio` | Dictionary-encoded columns get Bloom filters by default, all columns if either option is given, and none with `false`; share of absent values a filter may let through (default `0.01`) |
| `field_ids` | Field ids of the columns: `'auto'` numbers them from 0, `{id: 1, s: {__duckdb_field_id: 2, x: 3}}` sets those of `id`, `s` and its field `x` |
| `shredding` | Columns that a `VARIANT` is split into, by name: `{v: 'STRUCT(a BIGINT, b VARCHAR[])'}`. A value that doesn't fit its column stays in the binary `value` beside it. `'NULL'` splits nothing. By default the columns are chosen from up to 4,096 rows spread over the first ones written |
| `compression_level` | Accepted with `zstd` for compatibility, from -131072 to 22. Files are written at one level whatever it says |
| `kv_metadata` | Custom Parquet footer key-value metadata (e.g. `{source: 'crm'}`). A value can be a blob, `'\xC3\xB6'::BLOB`, whose bytes have to be UTF-8 |
| `return_files` | Include written file paths in the statement result |
| `return_stats` | Return a row for each file: `filename`, `count`, `file_size_bytes`, `footer_size_bytes`, `column_statistics` (for each column, list, map and struct a map of `num_values`, `null_count`, `min`, `max`, …), `partition_keys` and `extra_info` with `row_group_count`. Not for CSV, JSON or Arrow |
| `return_column_types` | Add a column `columns` with the name and type of each column of the query |
| `write_empty_file` | Set `false` to skip writing a file when the query produces zero rows |

### Write behavior and memory limits

- **Format**: Without a `format` option, targets ending in `.parquet` are written as Parquet, `.json`/`.jsonl`/`.ndjson` as JSON, `.geojson`/`.geojsonl` as GeoJSON, `.arrow`/`.feather`/`.ipc`/`.arrows` as [Arrow](csv.md#arrow-files), and everything else as [CSV](csv.md#writing-csv-and-json-files-copy), except `.orc`, `.avro`, `.xlsx`, `.xls`, and `.xml`, which are refused without an explicit `FORMAT`. Directories of Parquet files therefore need `FORMAT parquet`.
- **Target semantics & atomicity**: When `partition_by` or a multi-file option is specified, the target is treated as a directory; otherwise it is a single file (overwritten if present). Files are written atomically. Output files whose URLs already exist in the target directory are held back until the query completes without error—local files under temporary names (closing file descriptors between writes), and remote objects with all parts uploaded and completion deferred (small held objects past a share of `--memory` upload as one-part multipart uploads)—then published together. New-named files are published as they finish. On failure or cancellation, existing files stay untouched, new-named and temporary files are removed, and unfinished multipart uploads are aborted. `overwrite` deletes unrewritten old files last and refuses to target an Iceberg table directory. `SIGINT`, `SIGTERM` and `SIGHUP` clean up local temporary and new-named files, spilled files included, leaving existing files intact and unfinished remote multipart uploads to the store's rule for incomplete ones.
- **Computed file names**: an expression in parentheses names the target, such as `COPY t TO (getvariable('dir') || '/t.parquet')`.
- **Inside `WITH`**: `WITH stats AS (COPY t TO 'f.parquet' (RETURN_STATS)) SELECT filename, count FROM stats` runs the `COPY` once, whether or not the query reads it. The clause has to come first in a statement or in the query of another `COPY`, and copies run in the order in which they are written.
- **Ordering and types**: Without `ORDER BY`, one output file has its rows in the [order of the source](tables.md#order-of-rows), unless `preserve_insertion_order` is `false`. Below window functions without one, rows are written in the order of the window (`PARTITION BY`, then `ORDER BY`) when a sample of 16,384 neighboring rows repeats more bytes that way, which dictionary pages and compression turn into smaller files. See [Data types](sql.md#data-types) for how each type is written.
- **Integer columns of different widths**: Without `union_by_name`, every file is read with the types of the first one, and a later file with a value outside that range raises an error.
- **GeoParquet**: Top-level `BYTE_ARRAY` columns that the file's `geo` metadata names are read as [`GEOMETRY`](sql.md#geometry-and-geography), as in DuckDB, which writes such files by default. Their CRS is the `id` of the column's PROJJSON (`GEOMETRY('EPSG:3857')`, where DuckDB shows the whole definition), `OGC:CRS84` if the metadata has no `crs`, and unset if that is `null` or has no `id`. Metadata that isn't JSON is ignored; JSON that lacks a required member, names an unknown encoding or is of version 3 fails the query, unless `SET enable_geoparquet_conversion = false` leaves the columns `BLOB`. Files with different CRSs can't be read together. [Filters by place](sql.md#geometry-and-geography) skip row groups by the least and greatest values of the covering columns of GeoParquet 1.1 (`covering.bbox`), beside Parquet's geospatial statistics if the file has them, and whole files by the column's `bbox`. Covering columns count only where their statistics have both ends and no more nulls than the geometries; those of `FLOAT` are taken one step wider. Statistics can't show a row whose own box goes over the antimeridian unless the box is under 180° wide. Formats leave `NaN` coordinates out of boxes, so where a writer gives a box to geometries that have some, `&&` can miss them. GeoArrow encodings (`point`, `polygon`, ...) are read as the nested columns that they are.
- **Older timestamps**: `INT64` columns that have only the converted type `TIMESTAMP_MILLIS` or `TIMESTAMP_MICROS`, which doesn't say what they are relative to, are read as `TIMESTAMP`, as in DuckDB.
- **Types that don't fit their storage**: A column whose annotation the format doesn't allow for its physical type, such as `TIMESTAMP_MICROS` on `INT32`, can't be read. The other columns of the file can.
- **Times of day**: `TIME` columns adjusted to UTC are read as `TIMETZ` at `+00` and those in nanoseconds as `TIME_NS`. A value before 00:00:00 or after 24:00:00 fails the query. `COPY` writes both back as such columns; Parquet has no place for the zone, so a `TIMETZ` is written as the time that it is in UTC.
- **Decimals**: Those with more than 38 digits are read as `DOUBLE`. A column whose scale is negative or above its precision can't be read.
- **Intervals**: `INTERVAL` columns are stored as Parquet's 12 bytes of months, days, and milliseconds, as in DuckDB. Microseconds below a millisecond are cut off, and a negative interval fails the statement. DuckDB adds a hash of its own to their Bloom filters; iceblood writes none for them. parquet-java marks these columns with the converted type `INTERVAL` and the logical type `UNKNOWN`: iceblood reads their values, DuckDB and PyArrow `NULL`.
- **Streaming**: Row groups are encoded and written while the query runs, so a scan, filter, join or `UNION ALL` of these holds at most one row group per thread in memory, of up to 256 MB before encoding. Top-level groupings (with or without `HAVING` and computed columns, and without `ORDER BY`, `LIMIT`, `DISTINCT ON`, or windows above them) stream row groups into the same writer during partition merge, spilled-partition merge, and per-row-group completion on sorted inputs; lane remainders are combined into full row groups so file and row-group counts stay deterministic, while small groupings below one row group keep the collected path. Encoded row groups waiting for the disk or the store take up to an eighth of `--memory`; workers pause beyond that. With `partition_by`, rows wait per partition until they fill a row group, in up to a quarter of `--memory`; past 32 partitions, short runs stay in partition-sorted worker lots and spill when that budget fills, and at drain time all workers gather, encode, and write whole partitions (those that emitted no row group early) in parallel instead of through 8 tasks, while still staging existing files until the query succeeds and batching small remote objects. `overwrite` and `overwrite_or_ignore` into a non-empty directory stream as well, holding back colliding files until the query ends. `partition_by` on a nested, `BLOB`, `BIT`, `ENUM`, `INTERVAL` or `TIMETZ` column or together with `ORDER BY`, `per_thread_output` with `ORDER BY`, `variant` columns without explicit `shredding`, and `partition_by` with `file_size_bytes` or `row_groups_per_file` and `overwrite_or_ignore` (so that a repeated statement writes the same files) collect the result first. So does a result with a number that outgrows its column's 64 bits or decimal precision: the query drops held-back and newly written files and runs a second time to find the wider type.
- **Page size**: A page holds whole rows and at most 2³¹ − 1 bytes, the format's maximum. A row with more text or list elements than that in one column fails the statement.
- **Nested columns**: Lists, maps and structs read from files or built with `[...]`, `{...}`, `list_transform`, `list_filter`, `list_sort` or `list_distinct`, and `list(...)` per group, stay columnar up to the encoder, which derives repetition and definition levels from list lengths and validity bits. After `order by`, with `partition_by`, and for `variant` or `hugeint` elements, they are serialized per row and shredded again.
- **Large writes & multipart uploads**: Collected rows exceeding `--memory` spill to temporary files and are flushed in chunks (each chunk starts a new row group per partition, so very low `--memory` with many partitions produces small row groups). On S3, GCS, and Azure, large files upload via 32 MB multipart uploads up to 320 GB per file (use multi-file options for larger exports; high-cardinality partitioned writes to object storage may emit multiple files per partition).
- **`COPY ... FROM`**: Loads Parquet files into a table by column position (equivalent to `INSERT INTO ... SELECT * FROM read_parquet(...)`, which offers more options), with the options of `read_parquet` that keep the columns, such as `binary_as_string`.

### Verifying files

`SET verify_files = true` or `--verify-files` fails a query that reads a damaged value which would otherwise pass:

- **Checksums**: each page is compared with the CRC-32 in its header, if the writer left one (parquet-java does by default). Pages of Iceberg data files from the data cache or a store are compared once, then their place is remembered.
- **Text**: `VARCHAR` columns have to be UTF-8, in ORC and Avro files too.
- **Decimals**: values of Parquet files have to fit the precision of their column, if that is at most 18 digits. In dictionaries they always have to.

It is off by default. On warm TPC-H and ClickBench queries checksums add 3% CPU time over Snappy files on average, up to 17% for some, and 0.4% over Zstandard. The check for UTF-8 adds 7 to 30% to scans of text, that of decimals up to 20% to scans of uncompressed pages without a dictionary. DuckDB and Arrow don't verify checksums by default either, but DuckDB always refuses text that isn't UTF-8.

### Reader limits

| Limit | Value |
|---|---|
| Page or dictionary size, values per page | 2³¹ − 1, the format's maximum |
| Rows per row group | 2³¹ − 1 |
| Rows per file | 2³⁰ + 16,384 per byte of the file |
| Memory for pages over 64 MiB, over all threads | `--memory`, at least 1 GiB. Exceeding it raises `PageMemory` with the column, the page's offset, its decoded size and the limit |

## Unsupported formats and codecs

- **Parquet**: Pages compressed with LZO and Parquet Modular Encryption are not supported. A map without values is read as a list of its keys. `FLOAT16` is read as `FLOAT`, and a repeated field without a `LIST` or `MAP` group around it as a list, whatever its own annotation. `MAP_KEY_VALUE` stands for `MAP` where old writers put it instead. An unknown encoding or codec raises `UnsupportedEncoding` or `UnsupportedCodec` only in queries that read a column using it.
- **Other file formats**: For JSON/NDJSON files, see [JSON files](json.md). For XML files, see [XML files](xml.md). For CSV files, see [CSV files](csv.md). For Excel workbooks, see [Excel files](xlsx.md).
