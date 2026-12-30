# Excel files

iceblood can query `.xlsx` workbooks directly on local disk, in any [supported object store](storage.md#object-stores), or over HTTP/HTTPS—following DuckDB's `read_xlsx` interface.

```sql
FROM 'statement.xlsx';
SELECT id, v FROM read_xlsx('statement.xlsx', range = 'A8:B10', header = true) ORDER BY id;
SELECT * FROM read_xlsx('s3://bucket/reports/*.xlsx', sheet = 'Summary', filename = true);
```

## File detection and table functions

- **Direct paths in `FROM`**: Paths or globs ending in `.xlsx` can be queried directly as tables.
- **Explicit table function**: `read_xlsx` accepts a single path, a glob pattern, or a list of paths/structs, plus named options.
- **Supported workbooks**: Standard and strict OOXML `.xlsx` archives (including ZIP64, shared strings, inline strings, rich text, 1900 and 1904 date systems). Legacy binary `.xls` files and encrypted workbooks are rejected with a format-specific error. Formula cells return their cached value (or `NULL` when none is stored); formulas are not evaluated and writing `.xlsx` is not supported.

## Range, headers, and type inference

- Without `range`, iceblood starts at the first non-empty row, spans its used columns, and stops at the first empty row (`stop_at_empty = true` by default). With `range`, `stop_at_empty` defaults to `false`.
- Without `header`, a first row whose cells in the selected column span are all text is treated as the header row. Without a header, columns are named `A1`, `B1`, ... (letter plus first row number) when `range` is omitted, or `C`, `D`, ... (column letter only) when `range` is given. Duplicate header names get a numeric suffix (`id_1`); empty header cells get names such as `C1`.
- Column types are inferred from the first data row (`DOUBLE`, `VARCHAR`, `BOOLEAN`, `DATE`, `TIME`, `TIMESTAMP`; empty cells infer `DOUBLE`, or `VARCHAR` with `empty_as_varchar = true`). Cells in later rows that cannot be converted fail with the cell coordinate (`B8`), or yield `NULL` with `ignore_errors = true`.

## Options

| Option | Description |
|---|---|
| `sheet` | Worksheet name (case-sensitive; hidden sheets can be read by name; omitted reads the first sheet) |
| `range` | Cell range such as `'A8:B10'`, `'$A$8:$B$10'`, `'a8:b10'`, or open ranges `'A:B'`, `'8:10'`, `'A8:B'` |
| `header` | `true`, `false`, or omitted to auto-detect |
| `all_varchar` | Read every column as `VARCHAR` (dates and times appear as raw serial numbers such as `'46024'`) |
| `ignore_errors` | Substitute `NULL` for cells that fail type conversion instead of failing the query |
| `stop_at_empty` | Stop reading at the first completely empty row (default `true` without `range`, `false` with `range`) |
| `empty_as_varchar` | Infer `VARCHAR` instead of `DOUBLE` for columns whose first data cell is empty |
| `normalize_names` | Lowercase and normalize header names to unquoted SQL identifiers |
| `columns` | Explicit column name-to-type schema (same forms as [`read_json`](json.md#options)) |
| `filename`, `hive_partitioning`, `hive_types`, `hive_types_autocast`, `union_by_name`, `allow_empty` | Same semantics as [`read_parquet`](parquet.md#read_parquet-options) |

## Differences from DuckDB

- **Anchored and lowercase ranges**: `$A$8:$B$10` and lowercase ranges such as `a8:b10` are accepted (DuckDB rejects both as invalid ranges).
- **Open ranges**: Open ranges such as `A:B`, `8:10`, and `A8:B` stop at the sheet's last used row and column rather than emitting 1,048,576 rows or 16,384 columns of empty cells.
- **OOXML text and 1904 dates**: `_xHHHH_` escapes (such as `_x000D_`) are decoded, phonetic `<rPh>` runs are omitted, strict OOXML namespaces are supported, and workbooks using the 1904 date system (`date1904="1"`) convert serial dates from `1904-01-01`.
- **File sets and pruning**: `read_xlsx` accepts file lists, globs, `filename`, `hive_partitioning`, `hive_types`, `union_by_name`, `allow_empty`, and `columns`. Filters on `filename` or Hive partition columns prune excluded files before opening or unpacking them when `columns` is given.
- **Gaps in the first row**: Without `range`, DuckDB may end the table at an empty cell in the first row; iceblood reads up to that row's last used cell.
- **Dates out of range**: A serial number outside the range of dates is an error, or `NULL` with `ignore_errors = true`, where DuckDB returns `infinity`. Text such as `nan` in a column of numbers is an error too.
- **`empty_as_varchar` with absent cells**: Applies to every column without a value in the first data row; DuckDB leaves columns whose cell the file omits as `DOUBLE`.
- **The texts `true` and `false`**: Always `VARCHAR`; DuckDB infers `BOOLEAN` where the file holds them as inline strings, but not as shared ones.
