# JSON files

Files of JSON can be queried where they are, on disk, in any [store](storage.md#stores) or on a web server, as in DuckDB:

```sql
from 'events.json';
select user.name, count(*) from 's3://bucket/events/*/*.ndjson.gz' where year = 2026 group by all;
select * from read_json('events.json', columns = {'id': 'BIGINT', 'at': 'TIMESTAMP', 'tags': 'VARCHAR[]'});
select * from read_ndjson(['a.log', 'b.log'], ignore_errors = true);
select json->>'$.user.name' from read_json_objects('events.json');
```

A path that ends in `.json`, `.jsonl` or `.ndjson`, or in one of these and `.gz` or `.zst`, stands anywhere a table can. Other
names need a function: `read_json` (also `read_json_auto`), `read_ndjson` (`read_ndjson_auto`) for files with a row on each line, and
`read_json_objects` and `read_ndjson_objects`, which give each row as one column `json`. Patterns, lists, and directories such as
`year=2026` work as for [Parquet files](parquet.md#reading).

A file has a row on each line, or an array of rows, or rows one after another. Which one is seen from its beginning. Columns are the
keys of the objects in the first rows, and their types are what all values there have in common. Where they have nothing in common the
type is `JSON`. If rows aren't objects there is one column, `json`.

| Option | |
|---|---|
| `columns` | names and types, which are then not looked for |
| `format` | `'auto'`, `'newline_delimited'`, `'array'` or `'unstructured'` |
| `records` | `'true'` if rows are objects whose keys are columns, `'false'` if each row is one value, `'auto'` |
| `ignore_errors` | null for values that don't fit, and for lines that aren't JSON |
| `compression` | `'none'`, `'gzip'`, `'zstd'` or `'auto'`, which goes by the name |
| `sample_size`, `maximum_sample_files` | how many rows of each file are looked at, 20,480 at first and -1 for all, and how many files, 32 at first |
| `maximum_depth` | how many levels get types. What is below is `JSON` |
| `field_appearance_threshold`, `map_inference_threshold` | when an object becomes a `MAP`: if its keys are in fewer than this share of rows (0.1), or if it has this many alike (200) |
| `dateformat`, `timestampformat` | how dates and timestamps are written, as for `strptime` |
| `convert_strings_to_integers` | whether text such as `"12"` can be a `BIGINT` |
| `case_insensitive_keys` | whether keys are the same in any case |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty` | as for Parquet files |

## Differences from DuckDB

- A column with nothing but nulls in the sample is `JSON`. In DuckDB it has the type `"NULL"` and can't take what comes later.
- A type of date or time has to fit every text of the sample, and values are read by the formats that did. DuckDB decides that anew for
  every 2,048 rows, so that `01-02-2024` can be January in some and February in others.
- Whole numbers are `BIGINT` as long as they fit, and `DECIMAL(38,0)` past that. DuckDB takes `HUGEINT` as soon as some are below 0 and some aren't.
- Rows can be of any size: `maximum_object_size` is taken and has no effect.
- Numbers, `true`, `false` and `null` can follow each other in a file without lines, and a byte order mark can stand before an array.
- Rows of several files, and of large ones, come in no particular order without `ORDER BY`.
- `.geojson` files aren't read as features.

## Speed

A large file with a row on each line is read in parts by all workers. A packed file, or one whose rows aren't on lines, is read by one
worker. Values that are written the usual way go straight into columns; only the keys that a query asks for are taken out, though every row is
checked in full. Times against DuckDB are what `tests/functions/json_files_speed.py` measures.
