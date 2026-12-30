# JSON files

iceblood can query standalone JSON and newline-delimited JSON (NDJSON) files directly on local disk, in any [supported object store](storage.md#object-stores), or over HTTP/HTTPS—following DuckDB's `read_json` interface.

```sql
FROM 'events.json';
SELECT user.name, count(*) FROM 's3://bucket/events/*/*.ndjson.gz' WHERE year = 2026 GROUP BY ALL;
SELECT * FROM read_json('events.json', columns = {'id': 'BIGINT', 'at': 'TIMESTAMP', 'tags': 'VARCHAR[]'});
SELECT * FROM read_ndjson(['a.log', 'b.log'], ignore_errors = true);
SELECT json->>'$.user.name' FROM read_json_objects('events.json');
```

## File detection and table functions

- **Direct paths in `FROM`**: Paths or globs ending in `.json`, `.jsonl`, `.ndjson`, `.geojson`, or `.geojsonl` (optionally followed by `.gz` or `.zst`) can be queried directly as tables.
- **Explicit table functions**: Use `read_json` (`read_json_auto`) for auto-detected JSON files, `read_ndjson` (`read_ndjson_auto`) for newline-delimited JSON, and `read_json_objects` / `read_ndjson_objects` to return each record raw in a single `json` column.
- **Globs, file lists, and Hive partitioning**: Wildcards, path lists, and Hive partition directories (`year=2026/...`) behave the same as in [Parquet files](parquet.md#reading-parquet-files).

## Format detection and schema inference

By default, iceblood inspects the beginning of the file to detect whether it is newline-delimited JSON, a top-level JSON array, or concatenated JSON values.

- When records are JSON objects, keys observed in the sample become columns whose types are the narrowest common supertype across sampled values (falling back to `JSON` when values have incompatible types).
- When records are non-object JSON values, the result has a single `json` column.

## Options

| Option | Description |
|---|---|
| `columns` | Explicit column name-to-type schema (disables schema inference for those columns): a `STRUCT`, a `MAP(VARCHAR, VARCHAR)` in entry order, or a `LIST` of two-text-field structs or rows (`name`, `type`) |
| `format` | `'auto'`, `'newline_delimited'`, `'array'`, or `'unstructured'` |
| `records` | `'true'` (expand object keys into columns), `'false'` (single value column per record), or `'auto'` |
| `ignore_errors` | Substitute `NULL` for type-conversion mismatches and skip malformed JSON lines |
| `compression` | `'auto'` (detect from extension), `'none'`, `'gzip'`, or `'zstd'` |
| `sample_size`, `maximum_sample_files` | Rows sampled per file (default: `20480`, `-1` for full scan) and maximum files sampled (default: `32`) |
| `maximum_depth` | Maximum nesting depth for struct/list type inference; deeper subtrees remain `JSON` |
| `field_appearance_threshold`, `map_inference_threshold` | Convert a struct to a `MAP` when keys appear in fewer than this fraction of rows (default: `0.1`) or when an object exceeds this key count (default: `200`) |
| `dateformat`, `timestampformat` | Explicit `strptime` format strings for parsing dates and timestamps |
| `convert_strings_to_integers` | Allow numeric strings like `"12"` to be inferred/parsed as `BIGINT` |
| `geojson` | Read [GeoJSON](#geojson) (default: if the first file is called `.geojson` or `.geojsonl`) |
| `case_insensitive_keys` | Match JSON object keys case-insensitively |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty`, [`schema`](parquet.md#given-schemas) | Same semantics as [`read_parquet`](parquet.md#read_parquet-options) |

## GeoJSON

```sql
SELECT name, ST_AsText(geometry) FROM 'places.geojson';
COPY places FROM 'places.geojson';
COPY (SELECT id, name, geom FROM places) TO 'places.geojson' (BBOX true);
```

- **Rows**: The `features` array of a `FeatureCollection` holds the rows. Members after it are not read. Files with one feature per line, or a plain array of them, work too.
- **Columns**: Features become the columns `geometry`, `id` and `bbox`, as far as they have these, and one column per key of `properties`. A property with a name that is taken gets a number (`id_1`). If features have other members, their top-level keys are the columns.
- **Geometries**: Objects with the `type` and the `coordinates` or `geometries` of a GeoJSON geometry are typed `GEOMETRY` wherever they are, also inside lists and structs. Columns declared as `GEOMETRY` in `columns` accept GeoJSON and WKT without the `geojson` option.
- **`COPY ... TO`**: `FORMAT geojson` writes a `FeatureCollection`, and `geojsonl` one feature per line. The first `GEOMETRY` column is the feature's geometry and a column `id` its id, unless `geometry_column` and `id_column` name others or are `NULL`. All other columns are properties. `bbox` adds the bounding box of each geometry that has one.

## Differences from DuckDB

- **All-null columns**: Columns that contain only `null` in the sample are typed as `JSON` (rather than DuckDB's `"NULL"` type), allowing non-null values later in the file to be read cleanly.
- **Consistent date/time inference**: Date and timestamp format strings must match all sampled strings in a column and are reused across the entire scan (DuckDB re-infers per 2,048-row chunk, which can flip ambiguous formats like `01-02-2024`).
- **Integer widening**: Integers are inferred as `BIGINT` while in range and widen to `DECIMAL(38, 0)` beyond 64 bits (DuckDB widens to `HUGEINT` when signed and unsigned values mix).
- **Object size limits**: Record size is unbounded; `maximum_object_size` is accepted for compatibility and ignored.
- **Unstructured values & BOM**: Scalar JSON values (`numbers`, `true`, `false`, `null`) can be concatenated without newlines, and a UTF-8 BOM before a top-level array is accepted.
- **Row order**: Multi-file and parallel large-file scans do not preserve input order unless `ORDER BY` is specified.

## Writing JSON files

`COPY ... TO 'x.json'` writes newline-delimited JSON, or an array with the `array` option, and `COPY table FROM 'x.json'` loads JSON files into a table. See [Writing CSV and JSON files](csv.md#writing-csv-and-json-files-copy).

## Performance notes

- Uncompressed newline-delimited JSON files are split into chunks and parsed in parallel across worker threads. Compressed files (`.gz`, `.zst`) and array/unstructured JSON files are parsed on a single worker.
- Filters on Hive partition columns, `filename`, or other per-file constants, including expressions over them, prune excluded files before opening, sniffing, or decompressing them when `columns` is given, with `read_json_objects` / `read_ndjson_objects`, or on [external tables](tables.md#tables-over-existing-files).
- Scalar values with standard JSON formatting are decoded directly into typed columns, and only projected keys are extracted (while still validating full JSON syntax per row). Benchmarks against DuckDB live in [`tests/functions/json_files_speed.py`](../tests/functions/json_files_speed.py).
