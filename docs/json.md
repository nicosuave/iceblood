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
- **Explicit table functions**: Use `read_json` (`read_json_auto`) for auto-detected JSON files, `read_ndjson` (`read_ndjson_auto`) for newline-delimited JSON, `read_geojson` (`read_geojson_auto`) / `read_geojsonl` (`read_geojsonl_auto`) for GeoJSON files, and `read_json_objects` / `read_ndjson_objects` to return each record raw in a single `json` column.
- **Globs, file lists, and Hive partitioning**: Wildcards, path lists, and Hive partition directories (`year=2026/...`) behave the same as in [Parquet files](parquet.md#reading-parquet-files).

## Format detection and schema inference

By default, iceblood inspects the beginning of the file to detect whether it is newline-delimited JSON, a top-level JSON array, or concatenated JSON values.

- When records are JSON objects, keys observed in the sample become columns whose types are the narrowest common supertype across sampled values (falling back to `JSON` when values have incompatible types).
- When records are non-object JSON values, the result has a single `json` column.

## Options

| Option | Description |
|---|---|
| `columns` | Explicit column name-to-type map (disables schema inference for those columns) |
| `format` | `'auto'`, `'newline_delimited'`, `'array'`, `'unstructured'`, `'geojson'`, or `'geojsonl'` |
| `records` | `'true'` (expand object keys into columns), `'false'` (single value column per record), or `'auto'` |
| `ignore_errors` | Substitute `NULL` for type-conversion mismatches and skip malformed JSON lines |
| `compression` | `'auto'` (detect from extension), `'none'`, `'gzip'`, or `'zstd'` |
| `sample_size`, `maximum_sample_files` | Rows sampled per file (default: `20480`, `-1` for full scan) and maximum files sampled (default: `32`) |
| `maximum_depth` | Maximum nesting depth for struct/list type inference; deeper subtrees remain `JSON` |
| `field_appearance_threshold`, `map_inference_threshold` | Convert a struct to a `MAP` when keys appear in fewer than this fraction of rows (default: `0.1`) or when an object exceeds this key count (default: `200`) |
| `dateformat`, `timestampformat` | Explicit `strptime` format strings for parsing dates and timestamps |
| `convert_strings_to_integers` | Allow numeric strings like `"12"` to be inferred/parsed as `BIGINT` |
| `case_insensitive_keys` | Match JSON object keys case-insensitively |
| `geometry_column`, `id_column` | Column names for a GeoJSON Feature's `"geometry"` (default: `geometry`) and top-level `"id"` |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty`, [`schema`](parquet.md#given-schemas) | Same semantics as [`read_parquet`](parquet.md#read_parquet-options) |

## GeoJSON and GeoJSONL

```sql
FROM 'places.geojson';
SELECT name, st_x(geometry), st_y(geometry) FROM 'places/*.geojsonl.gz' WHERE st_intersects_extent(geometry, st_geomfromtext('POLYGON ((0 0, 10 0, 10 10, 0 10, 0 0))'));
SELECT * FROM read_geojson('data.json', geometry_column = 'geom', id_column = 'fid');
COPY places TO 'out.geojson' (FORMAT geojson, GEOMETRY_COLUMN 'geom', ID_COLUMN 'id');
COPY places FROM 'out.geojsonl';
```

- **Input shapes**: Top-level `FeatureCollection` objects unpack each element of `"features"` as one row; single top-level `Feature` objects unpack as one row; newline-delimited `Feature`s (`.geojsonl` or `format = 'geojsonl'`) unpack one feature per line (and split across workers in parallel when uncompressed).
- **Columns**: As in DuckDB, `geometry` comes first, then `id` when any sampled feature has a top-level `"id"`, then the keys of `"properties"`, where one with a taken name gets a number (`geometry_1`, `id_1`). Each feature produces a `GEOMETRY` column (parsed from `"geometry"`, `NULL` when null or missing, supporting all 7 WKB types in 2D/3D and empty geometries), flattened columns for all keys in `"properties"` with full schema inference.
- **Writing**: `COPY ... TO 'out.geojson'` writes a `FeatureCollection`, and `COPY ... TO 'out.geojsonl'` writes newline-delimited `Feature`s (also selectable via `FORMAT geojson` / `FORMAT geojsonl`, with `.gz`/`.zst` compression). `GEOMETRY_COLUMN` defaults to the first `GEOMETRY` or `GEOGRAPHY` column (`null` if none exists), `ID_COLUMN` places a column in the top-level Feature `"id"`, and all remaining columns serialize into `"properties"`. The output is strict JSON: `NaN` and infinities in properties become `null`, and a geometry with such a coordinate is an error.
- **Errors**: A row that is no Feature (a bare geometry, a `FeatureCollection` on a line of a `.geojsonl` file), a repeated `"geometry"`, `"id"`, `"properties"`, or `"features"` member, a truncated file, and, in a single file, a property that the sample lacks are errors. `ignore_errors` and `sample_size = -1` work as for JSON.

## Differences from DuckDB

- **All-null columns**: Columns that contain only `null` in the sample are typed as `JSON` (rather than DuckDB's `"NULL"` type), allowing non-null values later in the file to be read cleanly.
- **Consistent date/time inference**: Date and timestamp format strings must match all sampled strings in a column and are reused across the entire scan (DuckDB re-infers per 2,048-row chunk, which can flip ambiguous formats like `01-02-2024`).
- **Integer widening**: Integers are inferred as `BIGINT` while in range and widen to `DECIMAL(38, 0)` beyond 64 bits (DuckDB widens to `HUGEINT` when signed and unsigned values mix).
- **Object size limits**: Record size is unbounded; `maximum_object_size` is accepted for compatibility and ignored.
- **Unstructured values & BOM**: Scalar JSON values (`numbers`, `true`, `false`, `null`) can be concatenated without newlines, and a UTF-8 BOM before a top-level array is accepted.
- **GeoJSON**: DuckDB keeps `type`, `properties`, and the foreign members as columns when a Feature has any, and shows a file with other rows than Features as JSON. Here properties are always unpacked, foreign members are left out, and such a file is an error. `read_json_objects` returns a `FeatureCollection` as one row, not its features. `format = 'unstructured'` reads any of these files as plain JSON.
- **Row order**: Multi-file and parallel large-file scans do not preserve input order unless `ORDER BY` is specified.

## Writing JSON files

`COPY ... TO 'x.json'` writes newline-delimited JSON, or an array with the `array` option, `COPY ... TO 'x.geojson'` / `'x.geojsonl'` writes GeoJSON, and `COPY table FROM 'x.json'` / `'x.geojson'` loads JSON and GeoJSON files into a table. See [Writing CSV and JSON files](csv.md#writing-csv-and-json-files-copy).

## Performance notes

- Uncompressed newline-delimited JSON and GeoJSONL files are split into chunks and parsed in parallel across worker threads. Compressed files (`.gz`, `.zst`) and array/unstructured/FeatureCollection files are parsed on a single worker.
- Scalar values with standard JSON formatting are decoded directly into typed columns, and only projected keys are extracted (while still validating full JSON syntax per row). Benchmarks against DuckDB live in [`tests/functions/json_files_speed.py`](../tests/functions/json_files_speed.py).
