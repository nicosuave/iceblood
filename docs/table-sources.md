# Writing a table source

A table source adds a table format to the engine: it opens a table and lists its files. Planning, pruning, runtime join filters, request scheduling, delete handling, and execution are shared by all formats and need no change. Sources are written in Blood and compiled in. Their tables are read with a table function such as `read_listing('s3://bucket/table.json')`, or by name after [`ATTACH`](#attach) of a table or of a directory of tables.

The example is [pkg/listing](../pkg/listing/listing.blood), a complete format in about 100 lines of code: a JSON document that lists Parquet files with partition values, statistics, and deletes. Its tests are in [sources_tests.blood](../pkg/engine/sources_tests.blood), and its syntax is [described below](#the-read_listing-format).

## Quick start

These steps add a format `mine`, which starts as a copy of the example. Install Blood and fetch the dependencies as in [Getting started](getting-started.md) first. [Writing Blood](writing-blood.md) covers the language's pitfalls.

**1. Copy the example**

```bash
cp -r pkg/listing pkg/mine
mv pkg/mine/listing.blood pkg/mine/mine.blood
perl -pi -e 's/^namespace listing$/namespace mine/; s/\bListing\b/Mine/g' pkg/mine/mine.blood
perl -pi -e 's/name: "listing"/name: "mine"/' pkg/mine/package.blood
```

**2. Add the package**

| File | Line |
|---|---|
| `workspace.blood` | `"pkg/mine",` next to `"pkg/listing",` |
| `pkg/engine/package.blood` | `Dep { name: "mine", source: .Path { path: "../mine" } }` in `deps` |

**3. Register the format** in [pkg/engine/sources.blood](../pkg/engine/sources.blood), with one line in each place:

| Place | Line |
|---|---|
| `enum Source` | `Mine(mine.Mine)` |
| `enum SourceKind` | `Mine` |
| `has_folders` | `.Mine => true,` (or `false` if schemas and tables come from a catalog API rather than folders) |
| `source_called` | `"read_mine" => .Some(.Mine),` |
| `open_kind` | The line of `.Listing`, with `listing.Listing` replaced by `mine.Mine` and `.Listing` by `.Mine` |
| `Source.list` | `.Mine(m) => m.list(t, want, pool)?,` |
| `locate_in` | `.Mine => mine.locate(at, paths),` |
| `browse_in` | `.Mine => mine.browse(at, schemas, pool)?,` |
| `views_in` | `.Mine => [.None for _ in paths],` (or look up views from the catalog) |

**4. Compile and run**

```bash
blood check                                        # types, effects, and exhaustive matches, in seconds
blood build iceblood.main --release -o iceblood    # minutes the first time
./iceblood --no-init "SELECT * FROM read_mine('table.json')"
./iceblood --no-init "EXPLAIN ANALYZE SELECT count(*) FROM read_mine('table.json') WHERE id < 5"
./iceblood --no-init "ATTACH 's3://bucket/tables' AS lake (TYPE mine); USE lake; SHOW TABLES"
```

`EXPLAIN ANALYZE` shows how many files and row groups were pruned, and the requests and bytes read. For a table in S3, pass its URL; credentials come from the environment or a secret, see [Storage](storage.md).

**5. Test**

| Level | Location | Command |
|---|---|---|
| Metadata parsing, without the engine | `pkg/mine/*_tests.blood` | `blood test pkg/mine` |
| SQL on tables of the format | `pkg/engine/mine_tests.blood` | `blood test 'engine.a table of mine is read with its deletes'` |

`blood test pkg/mine` also runs the tests of the packages that depend on it, `pkg/engine` included, which takes minutes.

```blood
/// Tables of the format `mine`.
namespace engine

test "a table of mine is read with its deletes" {
    provide { objstore.Host, std.sys.SystemFs, std.sys.SystemEnv, std.tasks.PoolTasks } {
        let d: str = files_dir()
        std.sys.Fs.make_dir_all(d)?
        let _ = told_in(d, "copy (select i as id from range(10) t(i)) to '$d/a.parquet'")?
        let size: u64 = std.sys.Fs.read("$d/a.parquet")?.len()
        let gone: str = std.enc.base64_str(tabular.write_deletion_vector([0, 9]), .Standard)
        std.sys.Fs.write("$d/t.json", std.bytes.of_str("{\"schema\":{\"fields\":[{\"id\":1,\"name\":\"id\",\"type\":\"long\"}]},\"files\":[{\"path\":\"a.parquet\",\"size\":$size,\"deleted\":{\"rows\":2,\"inline\":\"$gone\"}}]}"))?
        // With shortcuts on and off: the second run doesn't trust statistics.
        for off in [0u64, std.u64.MAX] {
            assert told_in(d, "select count(*), min(id), max(id) from read_mine('$d/t.json')", off)? == ["8|1|8"]
        }
        std.sys.Fs.remove_tree(d)?
    }
}
```

The run with all shortcuts off answers from the data alone. If the two runs differ, the source passes a statistic that isn't true, which no other check finds. Test counts, minimums, maximums, and filters on every type with statistics this way.

## Structure

| Part | Location | Content |
|---|---|---|
| Format | `pkg/NAME`, depends on `tabular`, `objstore`, and `scan`, never on `engine` | Parsing the format's metadata, `open`, and `list` |
| Contract | [pkg/scan/source.blood](../pkg/scan/source.blood) | `SourceCall`, `OpenTable`, `Demand`, and constructors for tables, files, and deletion vectors |
| Registration | [pkg/engine/sources.blood](../pkg/engine/sources.blood) | A member of `Source` and of `SourceKind`, and one line each in `has_folders`, `source_called`, `open_kind`, `Source.list`, `locate_in`, `browse_in`, and `views_in` |

Blood has neither trait objects nor stored closures with I/O, so sources are dispatched by a `match` over an enum. It runs once per table and phase, never per file, batch, or row.

## Contract

```blood
pub fn open(move calls: Vec<(scan.SourceCall, Option<scan.OpenTable<MyTable>>)>, pool: objstore.Pool) -> Vec<scan.OpenTable<MyTable>>
    needs { std.sys.Fs, std.tasks.Tasks, objstore.Host } fails { scan.ScanError }

pub fn MyTable.list(m: MyTable, t: tabular.Table, want: scan.Demand, pool: objstore.Pool) -> Vec<tabular.Entry>
    needs { std.sys.Fs, std.tasks.Tasks, objstore.Host } fails { scan.ScanError }
```

| Phase | Called | Returns |
|---|---|---|
| `open` | Before binding, with all calls of the format that the engine knows at that point, so that their requests share round trips. Tables inside views and those read with `AT` are separate calls | For each call an `OpenTable`: the schema and partitioning of one pinned snapshot, the source's own state, and its version |
| `list` | After optimization, once per table, with the predicates and columns of all its scans. Not called if the files are kept from an earlier statement | Every live data file, and the deletion vectors |

- **Services**: Declare only the services in `needs` that the source uses, as Blood's linter reports unused ones. `scan.read_rows` and `pool.read_and_list` need `std.tasks.Tasks`.
- **Options**: `read_x('url', version => 3)` arrives as `("version", "3")` in `SourceCall.options`. A source has to refuse options that it doesn't know.
- **State**: `MyTable` is moved, never copied, so it can hold the parsed metadata of a large table.
- **Early requests**: `list` runs before any footer is read. If `open` already needs part of the file metadata, keep the parsed result in the state instead of reading it again.

### State between statements

A session keeps what `open` returned. The next statement with the same URL and options gets it back beside the call:

| The table | `open` returns |
|---|---|
| Is unchanged | The `OpenTable` it was given |
| Has changed | A new one with another `version`, built on the old state where possible: for a log, only the entries after the last one read |
| Is opened for the first time, or was dropped from memory | A new one, from the start |

| Field | Content |
|---|---|
| `table` | The schema and partitioning |
| `state` | The source's own state |
| `version` | Names the content of the table: a log version, a snapshot ID, or a checksum of the metadata. Two results for one call with the same `version` have the same schema, files, and deletes. If a table can be dropped and created again at its URL, its ID has to be part of it (see [Recreated tables](#recreated-tables)). Empty if the format has no such name; the session then keeps nothing |
| `bytes` | Approximate memory of `state` |

- **Freshness**: `open` runs for every statement and has to find the newest snapshot, unless an option names an older one. The check should take one request, such as a listing of the end of the log. A pinned version isn't exempt if the table can be dropped and created again: compare the tag of that version's log entry, also with one request. Only a URL that never names anything else, such as one with a snapshot's UUID, needs none.
- **File lists**: While `version` stays the same, a statement with the same filters and columns reuses the list, row estimates, and other planning results of an earlier one. Lists under 256 files are requested from `list` again, so it should answer from the state.
- **Transactions**: Between `BEGIN` and `COMMIT`, a table that was opened once isn't opened again, so all statements see one snapshot.
- **Memory**: States and file lists are each limited to a part of the cache size. The least recently used are dropped.

### Names a source may use

The table model that all formats share is [pkg/tabular](../pkg/tabular/table.blood). It follows Iceberg's types, statistics, and partitioning. A source needs only these names:

| Kind | Names |
|---|---|
| Types | `tabular.Table`, `Entry`, `Field`, `Type`, `Datum`, `Bounds`, `ParquetType` |
| Values and schemas | `tabular.encode_value`, `parse_fields`, `parse_names`, `parse_default`, `parse_text`, `framed_vector`, `deletion_vector_of`, `PLAIN_ID` |
| Contract | `scan.SourceCall`, `OpenTable`, `Contents`, `SourceView`, `Demand`, `ROOT_SCHEMA`, `locate_in_folder`, `browse_folders`, `folder_in`, `is_hidden`, `source_table`, `exact_names`, `source_file`, `inline_file`, `stored_vector`, `inline_vector`, `check_named`, `read_rows`, `no_table`, `no_version`, `Cell`, `ScanError` |

`Entry` has two more fields for sources that know more of a file. `footer_size` is the exact size of a Parquet footer, which is then read with one request. `by_name` says that the file was made elsewhere: its columns are found by name even if it has field ids. `scan.inline_file` makes an entry of a Parquet file in memory, for rows that a format keeps in its metadata.

`pkg/iceberg`, which reads Iceberg's own metadata, isn't needed for another format.

## ATTACH

`TYPE x` is valid in `ATTACH` if the table function `read_x` exists. The place is one table, or a directory of tables:

```sql
ATTACH 's3://bucket/orders.json' AS orders (TYPE listing);
SELECT count(*) FROM orders;

ATTACH 's3://bucket/tables' AS lake (TYPE listing);
SELECT * FROM lake.sales.orders AT (VERSION => 3);      -- if the source has the option version
SHOW TABLES FROM lake.sales;
```

[Storage and catalogs](storage.md#other-table-formats) describes names and statements for users. The engine implements them for all formats, and turns each name into a `SourceCall`, so an attached table is planned like the same call of `read_x`, with the same requests. A source answers two questions:

```blood
pub fn locate(at: scan.SourceCall, paths: Vec<Vec<str>>) -> Vec<Option<scan.SourceCall>>

pub fn browse(at: scan.SourceCall, schemas: Vec<Vec<str>>, pool: objstore.Pool) -> Vec<scan.Contents>
    needs { std.sys.Fs, objstore.Host } fails { scan.ScanError }
```

| Function | Called | Returns |
|---|---|---|
| `locate` | For every statement that names an attached table | The call that opens each table, or `.None` if it can't exist. `["sales", "orders"]` is table `orders` of schema `sales`; `[]` is the place itself. No requests: whether the table exists shows in `open`, see [Missing tables](#missing-tables) |
| `browse` | For `SHOW`, `information_schema`, and other lists, and to tell whether a place is itself a table when that decides what a name means | The schemas and tables right in each schema. `[]` asks for the top-level schemas, or `alone: true` if the place is one table |

### Directory layouts

For a format whose tables are directories, both are one line. This one treats every directory that contains `_log/` as a table and any other as a schema:

```blood
pub fn locate(at: scan.SourceCall, paths: Vec<Vec<str>>) -> Vec<Option<scan.SourceCall>> { scan.locate_in_folder(at, paths) }

pub fn browse(at: scan.SourceCall, schemas: Vec<Vec<str>>, pool: objstore.Pool) -> Vec<scan.Contents> needs { std.sys.Fs, objstore.Host } fails { scan.ScanError } {
    scan.browse_folders(at, schemas, "_log", pool)?
}
```

- **Schemas**: `lake.sales.orders` is `<place>/sales/orders`. Tables right in the place are in schema `main` (`scan.ROOT_SCHEMA`), so a top-level directory `main` can't be reached as a schema.
- **Requests**: `browse_folders` lists each directory once, then looks for the marker in all its subdirectories concurrently, with one request each.
- **Hidden names**: Names that start with `.` or `_` are left out of lists, but can be queried.
- **Tables as files**: `locate_in_folder(at, paths, ".json")` appends an extension. `pkg/listing` does this.

### Missing tables

`open` fails with `scan.no_table(call.url)` if there is no table at the URL of a call. The engine reports it as `there is no table lake.sales.orders`. If the URL is a file, the error of `pool.read_all` for it does the same and can be passed on. If it is a directory, the source has to check: a directory that doesn't exist in an object store is an empty list, not an error. Any other error is reported as it is.

### Options and versions

Options of `ATTACH` other than `TYPE`, `READ_ONLY`, `READ_WRITE`, `DEFAULT_SCHEMA`, and `SECRET` are passed on in `SourceCall.options` of every table, with names in lowercase. `AT` arrives the same way, and replaces any version given in `ATTACH`:

| SQL | Option |
|---|---|
| `AT (VERSION => 3)` | `("version", "3")` |
| `AT (TIMESTAMP => ...)` | `("timestamp", "2026-01-31 12:00:00.123")`, in UTC |
| `AT (BRANCH => 'dev')`, `AT (TAG => 'v1')` | `("branch", "dev")`, `("tag", "v1")` |

`tabular.parse_text(text, .Timestamp)` gives the microseconds of `timestamp`. The version to read is the last one committed at or before it, as for Iceberg tables. `read_x(url, version => 3)` gives the same option. Since a source refuses options it doesn't know, a format without versions fails instead of returning the current one.

### Catalog services

`at.url` doesn't have to be a directory: a source can take it for the name of a catalog, list schemas and tables from its API in `browse`, and return calls in `locate` whose URL `open` resolves with the API (as DuckLake does, with `has_folders` returning `false`).

## Tables

`scan.source_table(location, fields, aliases, partitioned_by)` makes the table.

| Fact | Representation |
|---|---|
| Columns | `tabular.Field` with an ID, name, and type. A struct is followed by its fields, named `struct.field`, with `inside` set. `tabular.parse_fields` reads them from an Iceberg schema in JSON. For a format with its own schema language, translate it to that JSON, nested types included, and number the fields if the format doesn't |
| Data files with Parquet field IDs | Columns are matched by `Field.id` |
| Data files without field IDs | Columns are matched by name, then by `aliases`, a list of names in files per field ID. Use aliases for additional spellings. `.` leads into a struct in them, so names with dots go through `tabular.path_name`; `tabular.parse_names` reads them from an Iceberg name mapping |
| Matching by name only | With IDs from `tabular.PLAIN_ID` (-1001) down, columns are matched by name and `aliases` even if files have field IDs, and by name in any case if that finds none. Use them if the format doesn't define what field IDs in its files mean |
| Partition columns | Field IDs in `partitioned_by`. Data files don't have to contain them |
| Columns added later | Read as `NULL` from files that lack them, or as `Field.initial` |
| Columns whose type was widened | `Field.typ` is the current type. Files with an older one are converted, see below |

### Restricting Parquet types

For plain fields matched by name, set `table.strict_roots = true` to require each requested field with a type rule to be a single primitive directly under the file root. A missing field still uses its default. Exact spelling takes precedence, then a unique case-insensitive match. Duplicate matches, groups and repeated fields fail before footer statistics are used. This option is for plain top-level columns without aliases or ID mapping.

Set `table.parquet_types` in `open` after calling `scan.source_table`. Each entry pairs a primitive field ID with the representations the source accepts. Use the same ID for a struct field read alone or through its parent. For a list element, map key or map value use its `tabular.Part.id`. Give each primitive a distinct ID.

```blood
table.parquet_types = [
    (1, [tabular.ParquetType { physical: .Int64, logical: .Decimal, precision: 18, scale: 2 }]),
    (2, [tabular.ParquetType { physical: .Int64, logical: .Timestamp { utc: true }, unit: .Micros }]),
    (3, [tabular.ParquetType { physical: .Int64, logical: .Timestamp { utc: false }, unit: .Micros }]),
    (4, [tabular.ParquetType { physical: .ByteArray }]),
    (5, [tabular.ParquetType { physical: .Int64 }, tabular.ParquetType { physical: .Int32 }]),
]
```

Field 5 can be a `long` widened from an unannotated `INT32`. Each listed representation still has to pass the reader's checks. An unlisted ID keeps the usual conversions. An empty list for an ID refuses every resolved leaf. Binding rejects duplicate IDs in the rule list. Include every permitted representation for a field in one entry.

- `physical` and `logical` match the decoded Parquet schema. Omitting `logical` requires both LogicalType and ConvertedType to be absent. For integers, `unsigned` defaults to false. For fixed-length bytes, set `length: .Some(n)` to require a width.
- Decimals match both precision and scale. Times and timestamps match the unit. Timestamps require a TIMESTAMP LogicalType with the specified `isAdjustedToUTC` flag. An omitted flag and a legacy TIMESTAMP_MICROS ConvertedType alone both fail this check, even for local time.
- The scan checks resolved leaves before row group pruning. Footer measurement checks the requested fields before using counts or bounds, including when the footer is cached. A mismatch raises `ScanError.Column`. Tables with rules bypass the separate cache of computed bounds for all fields. Files with source-provided row counts may consequently have fewer bounds available for pruning.
- With `table.mapped`, a field without a matching ID or physical alias cannot fall back to its logical name, even by case-insensitive lookup. This also applies to nested fields.
- Footer measurement uses the scan’s defaults and identity partitions. It omits physical bounds for a partition constant and never infers all nulls for an absent field with a non-null default. Source tables with mappings, defaults or partitions also bypass cached bounds.
- Missing fields, Parquet NULL leaves treated as absent, and leaves borrowed only for a missing field's levels keep their existing semantics. The rules do not force a footer read for pruned files, partition constants or queries answered entirely from source metadata. Supply only statistics the source can vouch for, and change the snapshot version if its rules change.

### Exact Parquet names

A source-supplied identity partition takes precedence over a file column of the same name, even with counts disabled. The scan does not require the shadowed column to have the partition field's type.

When a format identifies a column by its physical name, pass the result of `scan.exact_names` to `source_table` in `open`. The schema keeps its logical names and IDs for SQL, predicates, partition values and source statistics.

```blood
let fields: Vec<tabular.Field> = tabular.parse_fields(schema)?
let bound: Vec<tabular.Field> = scan.exact_names(move fields, [(1, "col-abc"), (2, "col-def"), (3, "a.b")])?
let t: tabular.Table = scan.source_table(location, bound, [], [])
```

Here field 1 is `customer_id`, field 2 is a struct, and field 3 is a child of that struct. Only `col-abc` supplies `customer_id`, even if the file has a column named `customer_id` with ID 1. A file with only `COL-ABC` lacks the field. Field 3 is the literal name `a.b` directly inside `col-def`.

- `exact_names` requires a complete mapping. Supply one `(field ID, raw name)` per top-level column and per struct field, including partition columns and fields of structs in lists and maps. List elements, map keys and map values are positional. Missing mappings and duplicate IDs in the mapping fail in `exact_names`.
- Matching is case-sensitive at each level. File IDs, aliases and logical names cannot supply a missing field. A known identity partition value takes precedence over file values and footer bounds. Otherwise a missing field reads as its initial default or `NULL`. A present Parquet `UNKNOWN` (null) field reads as `NULL` even with an initial default.
- Projection, filters and footer bounds use the same paths. Scanning a field with duplicate physical matches or an incompatible stored type raises `ScanError.Column`. Exact scans decode full Parquet footers to verify chunk paths and physical types.
- A declared `fixed[n]` requires `FIXED_LEN_BYTE_ARRAY(n)`. Unsigned integers can widen to a decimal of sufficient precision only at scale zero. The decoder cannot rescale them while restoring the unsigned value.
- Leave `fields` unchanged for the default ID and name lookup above.

### Type widening

Values, filters, and join keys of an older file are converted to the type in the schema. Its footer statistics and Bloom filters are not used where the stored representation differs. The bounds that a source passes have to be encoded in the current type.

| Stored | Read as |
|---|---|
| 8-, 16-, and 32-bit integers | `int`, `long`, `double`, `decimal` |
| 64-bit integers | `long`, `decimal` |
| `float` | `double` |
| `decimal(p, s)` | `decimal(p2, s2)` with `s2 >= s` and `p2 - s2 >= p - s` |
| `date` | `timestamp` without a time zone |
| Timestamps in milliseconds, microseconds, or nanoseconds, and `INT96` | Any timestamp |

A decimal's scale can grow by up to 18 digits. Smaller scales, 64-bit integers as `double`, and integers as strings fail with a `ScanError` that names the column.

## Files

`scan.source_file(url, size, rows, partition)` makes a data file. URLs are absolute and decoded; `objstore.decode_part` undoes percent-encoding. `rows` counts physical rows, including deleted ones. If the format doesn't record the count, pass `.None`: the engine then reads the footers of the files that a scan wants before it plans, if there are at most 64 of them. Of more files it reads one footer and estimates the rows of the others from their sizes, which can cost a query its best join order.

| Field | Content |
|---|---|
| `partition` | One `Datum` per partition column: `Int` for integers, booleans (0 or 1), dates (days), timestamps (µs), and decimals (unscaled) that fit 64 bits; `Text` for strings; `Raw` for bytes, for larger decimals as 9 to 16 bytes, big-endian, and for floating-point values as 8 bytes, little-endian; `Null` |
| `bounds` | `tabular.Bounds` per column, encoded with `tabular.encode_value(type, datum)`. `lo` and `hi` are `.None` if unknown, `nulls` is -1 if unknown, `values` is the row count including nulls |
| `sizes` | Compressed bytes per field ID, if known. Used to size requests and to estimate distinct strings |
| `unwanted` | Whether no scan can use the file, see below |

`tabular.parse_text(text, type)` makes a `Datum` from text such as a partition value or a statistic: `-14.2` for `decimal(12, 2)`, `2024-01-31 12:00:00.123`, `2024-01-31T12:00:00.123-08:00`. It returns `.None` for text that isn't a value of the type. Leave a bound out then, and refuse the table if it is a partition value.

### Statistics

Statistics prune files, and equal bounds or exact null counts also replace reading a column. They have to be conservative:

- **Bounds** may be wider than the data, never narrower. If a format truncates values, round the upper bound up: a maximum timestamp cut to milliseconds needs 999 µs added.
- **Null counts** have to be exact for the physical rows. Pass -1 for a count that a deletion vector has made approximate.
- **Equal bounds** of strings under 16 bytes count as the exact value. Leave them out if the writer truncates strings to fewer than 16 bytes.

### Pruning in the source

`Demand.filters` has the predicates of each scan and `Demand.columns` the fields whose statistics the planner uses. `Demand.allows(t, e)` tests a file by its partition and bounds.

- A file that no scan wants has to stay in the list, with `unwanted` set. A later stage may scan with fewer predicates, and the engine then needs the file. Its statistics can be left out.
- Test the partition first, and parse the statistics of the remaining files only for `Demand.columns`.
- A source that doesn't look at `Demand` is correct. The engine tests all files itself, and again when join keys are known.

## Deletion vectors

| Location | Constructor |
|---|---|
| A range of a file | `scan.stored_vector(data, url, offset, length, deleted)`. Fetched together with the footers, and only for data files that survive pruning |
| In the metadata | `scan.inline_vector(data, base64, deleted)` |

The bytes are those of Iceberg's `deletion-vector-v1` blob: length (4 bytes, big-endian), magic number `D1 D3 39 64`, a portable 64-bit Roaring bitmap, and CRC-32 (4 bytes, big-endian). `offset` and `length` include all of them. Length, magic number, and checksum are verified. `tabular.framed_vector(bytes)` adds length and checksum to a magic number and bitmap that a format stores without them, and `tabular.deletion_vector_of(bitmap)` encodes a bitmap.

List at most one deletion vector per data file URL. The engine rejects duplicate descriptors before pruning, including a mix of inline and stored vectors.

By default the source guarantees that `deleted` is exact. The scan can subtract it for `count(*)` or skip a fully deleted file without reading the vector.

For an untrusted count, pass `true` as the last argument (`validate`, default `false`) for that vector:

```blood
scan.inline_vector(data, base64, deleted, true)
scan.stored_vector(data, url, offset, length, deleted, true)
```

The scan decodes the bitmap and requires exactly `deleted` positions. Before reading row groups it checks that the largest position, if any, is less than the physical row count in the Parquet footer. Either mismatch fails the query. Even `count(*)` and files declared fully deleted take this path. Counts, filters, aggregates and `LIMIT` use the same bitmap. Nearest-neighbor queries scan distances without the vector index when a surviving file requires validation. Files pruned independently of the vector need no validation. Pass `.None` to `source_file` if the physical row count is unknown.

## Reading metadata

| Need | Function |
|---|---|
| Small files, several at once | `pool.read_all(urls)` |
| Small files of which some may be missing, such as a pointer to the last checkpoint | `pool.read_each(urls)`: a `Result` for each. A missing one is `objstore.StoreError.Http` with status 404, or `Local` |
| Files that never change, from the metadata cache if possible | `pool.read_frozen(urls)` |
| A range of each file | `pool.read_frozen_ranges(urls, ranges)` |
| A directory | `pool.list(url)` for names, `pool.list_files(url)` for sizes too, `pool.list_tree(url)` with the directories inside it |
| The end of a log | `pool.list(url, after)` or `pool.list_files(url, after)` for the names that sort after `after` |
| The ends of several logs | `pool.list_files_each([(url, after), ..])`, one round trip for up to 1,000 new names in each |
| The directories and files right in each of several directories | `pool.folders(dirs)`, paged; `pool.occupied(dirs)` tells only whether there is anything in them |
| Files and directories of several tables at once | `pool.read_and_list(urls, dirs)`. A directory gives `.None` if it is local or takes more than one page of 1,000 names: list it with `pool.list` then |
| Parquet metadata | `scan.read_rows(files, fields, pool)`, see below |

Pass every URL of a round trip in one call. Requests in one call run concurrently, calls run one after the other. Listings are complete, however many pages they take. `list_files`, `list_files_each`, and `list_tree` return `objstore.Found`:

| Field | Content |
|---|---|
| `url` | Absolute, under the directory's URL |
| `size` | Bytes |
| `changed` | Last modification in milliseconds since 1970. `.None` if the store's answer has none that can be read |
| `tag` | Differs between versions of a file: the ETag in a store, modification time and size for a local file (`list_files` and `list_files_each`). Empty if the store gives none |

### Recreated tables

The files of a log are immutable only as long as the table exists. One that is dropped and created again reuses the names, so:

- Read log entries with `pool.read_all`, not with `pool.read_frozen`, which would return the old table's from the cache. The state keeps them between statements anyway.
- List from just before the last entry that the state has. The name `after` itself is left out, but it doesn't have to exist, so to see `0041.json` again pass the start of its name: `pool.list_files_each([("$url/_log", "0041.")])`. Compare the `Found.tag` of the entry with the one seen before. If it differs or the entry is gone, start over. This takes no extra request.
- Check a pinned version in the same way, by the tag of its own log entry.
- `Found.version_url()` pins the listed version of a file, such as a checkpoint, for `scan.read_rows`: if it has been replaced, the read fails instead of returning other content. `pool.read_all` doesn't accept these URLs.

### Parquet metadata

`scan.read_rows` takes URLs with sizes, and `fields` from `tabular.parse_fields`. It returns the rows of each file in file order, as one `scan.Cell` per top-level column:

| `Cell` | Content |
|---|---|
| `One(Datum)` | A single value, encoded as in `partition`, or `Null` for a null of any type |
| `List`, `Map`, `Struct` | Elements, pairs, and fields in schema order |

- **Projection**: Only the declared columns and struct fields are fetched. Those that a file lacks read as null, so one schema can cover all versions of a format.
- **Matching**: By name. Field IDs in `fields` are ignored, but have to be there.
- **Access**: `cell.field(i)`, `int()`, `text()`, and `is_null()`. A field of a null struct is null.
- **Memory**: All rows are materialized. For metadata too large for that, or to push predicates down, call `scan.run` with a `Sink`, the scan that queries use.

## Formats with a transaction log

For a format that keeps checkpoints and a log of commits in a directory such as `_log/`, instead of one document:

| Step | Phase | With |
|---|---|---|
| Find the last checkpoint and the commits after it | `open` | `pool.read_and_list` for the pointer to the checkpoint and the log directory of all calls in one round trip, `pool.list(dir, after)` for a long log |
| Look for new commits in a table that is still in the state | `open` | `pool.list_files_each` with the start of the last commit's name for each call, see [Recreated tables](#recreated-tables): one round trip, and no reads if nothing has changed |
| Resolve `version` or `timestamp` | `open` | The names in the log directory, and commit times from the commits or from `Found.changed`. Pin the version in the state. If the table is there but the version isn't, or the time is before the first commit, fail with `scan.no_version(call.url, "version 7")`, not with `no_table` |
| No commits and no checkpoint | `open` | `scan.no_table(call.url)` |
| Protocol and table features | `open` | A `ScanError.Table` with `tabular.Error.Unsupported` for each feature that changes how data is read and that the source doesn't implement |
| Schema | `open` | [Iceberg's JSON](https://iceberg.apache.org/spec/#appendix-c-json-serialization) for `tabular.parse_fields`. Use [exact names](#exact-parquet-names) for physical column names that identify fields |
| Commits after the checkpoint | `open`, as they may change the schema | `pool.read_all`, all in one call (see [Recreated tables](#recreated-tables)). Keep the parsed actions in the state for `list` and for later statements |
| Checkpoints in Parquet, with all their parts | `open` | `scan.read_rows` with a schema of only the fields needed |
| Replay | `open` | The last action wins for each pair of data file and deletion vector. Keep the live files in the state, and apply later commits to them. `list` can't change the state and also runs for repeated statements on fewer than 256 files, so a replay there would be repeated |
| Files | `list` | One entry per live file of the state |
| Partition values as text | `list` | `tabular.parse_text`, with `Null` for a missing or null value |
| Statistics | `list` | `Demand.columns` and `Demand.allows` first, then [the rules above](#statistics) |
| Deletion vectors without length and checksum, or in another text encoding than base64 | `list` | `tabular.framed_vector` on the decoded bytes, then `std.enc.base64_str` for `scan.inline_vector` |

## Guarantees

| The engine | The source |
|---|---|
| Calls `open` at most once per table and statement, for one or more tables at a time, and `list` at most once per table and statement, after `open` | Pins one snapshot in `open`. `list` describes the same one |
| Returns every row of the listed files that no deletion vector has, exactly once | Lists each live file once, with at most one deletion vector naming that URL |
| Treats data files, deletion vectors, and files read with `read_frozen` as immutable, and may cache them by URL | Never lists a URL whose content can change |
| Applies all predicates to the rows again, however the source pruned | May list more than needed, but marks a file `unwanted` only if `Demand.allows` is false |
| Uses exact statistics instead of data | Leaves out what it doesn't know: no bounds, `nulls` of -1, `rows` of `.None` |
| Never writes to the table | Writes nothing either: `open` and `list` also run for `EXPLAIN` |
| Reports a `ScanError` with the statement, and runs nothing after it | Fails for a feature of the format that it doesn't know, instead of ignoring it |

Changes to the names in [Names a source may use](#names-a-source-may-use) are made in one pull request with this page. Anything else in these packages can change without notice.

## Checks by the engine

- **Local files**: A table in an object store can't name files of the machine (`scan.check_source`).
- **Partition values**: The number of values has to match the partition columns.
- **Access**: Table functions need `--allow-paths` in `iceblood serve`.

## Iceberg

Iceberg tables implement the same two phases without the `Demand` and `Vec<Entry>` in between: [session.blood](../pkg/engine/session.blood) opens them, from a catalog or a path, and `read_stats` in [stats.blood](../pkg/engine/stats.blood) lists them. This path keeps what a list of files can't express: manifests requested by the event loop that receives their list, manifests left unread by partition summaries, `count(*)` from the manifest list, packed manifests in the cache, and speculative execution. The only cost of other sources for an Iceberg table is one test of an enum tag per statement.

## Current limitations

- The generic table-source contract is read-only (DuckLake implements its own write path in [pkg/ducklake/write.blood](../pkg/ducklake/write.blood) and [pkg/engine/ducklake_write.blood](../pkg/engine/ducklake_write.blood)).
- `locate` can't send requests, so a [catalog service](#catalog-services) has to be asked in `open`. Sources have no secrets of their own; storage secrets apply by `SCOPE`.
- Opening isn't speculative: planning waits for the check of `open`.
- Sources of one statement list their files one table after the other, before the Iceberg manifests are read.
- Equality deletes and `_row_id`, and so row tracking in other formats, need Iceberg's sequence numbers and format version 3, which `source_table` doesn't set.

## The `read_listing` format

The path of a JSON document. Schema, name mapping, and values are written as in Iceberg's table metadata.

```json
{
  "schema": {"fields": [
    {"id": 1, "name": "id", "type": "long", "required": false},
    {"id": 2, "name": "day", "type": "date", "required": false}
  ]},
  "names": [{"field-id": 1, "names": ["col-1"]}],
  "partitioned_by": ["day"],
  "files": [{
    "path": "a.parquet", "size": 1000, "rows": 10,
    "partition": {"day": "2024-01-31"},
    "stats": {"id": {"min": 1, "max": 9, "nulls": 0}},
    "deleted": {"rows": 2, "path": "d.bin", "offset": 1, "length": 48}
  }]
}
```

| Member | Required | Description |
|---|---|---|
| `schema` | Yes | Iceberg schema |
| `names` | No | Iceberg name mapping, for files without field IDs |
| `partitioned_by` | No | Names of partition columns |
| `files` | Yes | The files, or the path of a second document with the array. The second document is immutable: a new list needs a new path |
| `files[].path` | Yes | Absolute, or relative to the document's directory |
| `files[].size` | Yes | Bytes |
| `files[].rows` | No | Physical rows |
| `files[].partition` | If partitioned | Value of each partition column |
| `files[].stats` | No | `min`, `max`, and `nulls` by column |
| `files[].deleted` | No | Deletion vector: `rows`, and `path`, `offset`, `length`, or `inline` with base64 |
| `files[].deleted.validate` | No | Set to `true` to [validate the vector](#deletion-vectors) against its declared count and the Parquet footer |

## Row-producing sources

Formats that do not store Parquet files can supply decoded rows directly through the native extension ABI (`IB_ROW_SOURCE = 10` in [iceblood_extension.h](../include/iceblood_extension.h)). Libraries are loaded at startup with `--extension PATH[=CONFIG]` in the local CLI, shell, and pipe; `--safe-mode`, `serve`, `mcp`, `notebook`, `tables`, and `fetch` refuse `--extension`. Registering `ib_function.name = "NAME"` exposes `read_NAME(path_or_list, option := constant, ...)`. Names that collide with any built-in function (including `read_parquet`, `read_csv`, `read_json`, `read_xlsx`, `read_xml`, `read_files`, `read_listing`, `read_ducklake`, `read_text`, and `read_blob`) or with another loaded extension fail at startup.

### Descriptor, struct sizing, and callbacks

Set `ib_function.kind = IB_ROW_SOURCE`, leave `argc`, `args`, `result`, `state_size`, and scalar/aggregate/table callbacks zeroed, set `flags` to `0` (single worker, `worker == 0` only) or `IB_PARALLEL` (multi-worker), and point `user` at an `ib_row_source` starting with `size = sizeof(ib_row_source)` and `abilities` (`IB_RS_FILTERS`, `IB_RS_LIMIT`, `IB_RS_FLAT_BATCH`, `IB_RS_ORDER_LIMIT`). All nine callbacks are required and report failures through NUL-terminated UTF-8 in `char error[IB_ERROR_SIZE]`.

Every host-allocated parameter struct (`ib_rs_host`, `ib_rs_estimate`, `ib_rs_read_req`, `ib_rs_scan_request`, `ib_rs_scan_reply`, `ib_rs_batch`) starts with `uint64_t size`, initialized by the host to its own `sizeof(...)`. A library must read or write a field only when `size` covers that field's offset and width. For struct arrays, the host supplies element strides alongside the pointer (`request.filter_size`, `filter_spec.value_size`, `request.order_size`, `batch.col_size`); libraries must step through arrays by the reported stride rather than by `sizeof(...)`. `ib_rs_scan_request.flags` and `ib_rs_estimate.flags` are `0` in this version.

| Callback | Purpose |
|---|---|
| `open(user, host, url_count, urls, opt_count, options, &job, error)` | Starts an open job; copies any needed `urls`/`options` bytes before returning |
| `step_open(job, error)` | Advances metadata/footer I/O without blocking; returns `MORE`, `WAIT`, `DONE`, or `ERROR` |
| `describe(job, &schema, &est, error)` | Populates a root struct `ArrowSchema` (`format = "+s"`) and a costing-only `ib_rs_estimate` (`estimated_rows` reaches scan costing and `EXPLAIN ANALYZE`, never answers `COUNT(*)`) |
| `scan(table_job, req, &scan_job, reply, error)` | Starts a scan job with projected column indices, offered filters, optional unordered `LIMIT` or ordered `LIMIT` (top-N), and `batch_rows` hint (default 65,536; larger or smaller batches are valid); writes `reply->filter_status[i]` and `reply->limit_applied` |
| `step_scan(job, worker, allow_flat, batch, error)` | Produces rows (`ROWS`), requests another turn (`MORE`), waits on pending I/O or peers (`WAIT`), finishes this worker (`DONE`), or fails (`ERROR`) |
| `next_read(job, &req, error)` | Pulls one pending object-store read (`RANGE`, `SUFFIX`, `SIZE`, `WHOLE`), optionally supplying a caller buffer `into`/`into_size`; `1` = filled, `0` = none, `-1` = error |
| `read_done(job, id, data, size, status)` | Delivers completed read bytes and `IB_RS_IO_*` status; called exactly once per pulled read, including after `cancel` and on errors, always before `close` |
| `cancel(job)` | Signals early stop (`LIMIT`, error, or cancellation); idempotent |
| `close(job)` | Frees an open job or scan job; called once after all other calls on that job return |

### Threading, I/O, and ownership

- **Direct worker execution**: `step_scan` runs directly on the scan's own worker threads (never across a request channel). At most one call per `(scan_job, worker)` is active at a time; distinct `worker` indices (`0..max_workers-1`) overlap concurrently when `IB_PARALLEL` is set.
- **Waiting and wakeups**: There is no wake callback. Whenever a worker is parked in `IB_RS_STEP_WAIT`, the host wakes waiting workers after any peer worker's `step_scan` or `read_done` returns, with a 2 ms timeout only as a safety net. Returning `WAIT` with no pending reads across all workers fails the query.
- **Pull-based I/O and caller buffers**: `step_open` and `step_scan` must not block on I/O. Queue reads for `next_read` and return `IB_RS_STEP_WAIT` (or `IB_RS_STEP_MORE` while CPU work or prefetching remains). The host executes every read through its object store, enforcing `enable_external_access`, `disabled_filesystems`, and the rule that a table opened from a remote URL cannot request local files. Local files stay open per worker for the duration of the scan.
  - `IB_RS_READ_SIZE` delivers an 8-byte little-endian `uint64_t` file size.
  - Setting `req->into != NULL` with `req->into_size` lets the host write directly into caller-owned memory (for local files via `pread`, with zero userspace copies). The caller must keep `into` live until `read_done` runs for that `id`. The host never writes past `into_size`, returns `IB_RS_IO_ERROR` if the read exceeds `into_size`, and passes the same `into` pointer to `read_done`. Leaving `req->into == NULL` passes a host buffer borrowed only for the duration of `read_done`.
  - Every read pulled from `next_read` receives `read_done` **exactly once**—including on error or after `cancel` (`IB_RS_IO_CANCELLED`)—and strictly before `close(job)`.
- **Cross-worker completions and overlap**: `next_read` and `read_done` may run from any scan worker, and `read_done` for a given `id` may arrive on a different worker than the one that pulled that request. `cancel` may overlap `step_open`, `step_scan`, `next_read`, and `read_done`. Multiple `scan` jobs may share one opened `table_job`; `close(table_job)` runs strictly after all `scan` jobs created from it are closed.
- **Statement lifetime and signals**: In `execute()` and `EXPLAIN`, a table is opened once per statement and closed via `defer` on completion, error, or cancellation. Standalone `PREPARE` closes its open job before returning. On `SIGINT` outside the shell, the process exits as with other native extension kinds.

### Batch formats and validation

`step_scan` writes `batch->n_rows` and populates each projected entry in the host-allocated, zeroed `batch->cols` array (stepping by `batch->col_size`). `req->batch_rows` (65,536 by default) is a sizing hint; the host slices or combines batches as needed.

- **Arrow C Data Interface (`IB_RS_COL_ARROW`)**: Populate `cols[c].arrow` (and optionally `cols[c].schema` when sending a compatible representation such as a `DictionaryArray` for a `Utf8` column; leave `schema.format == NULL` to use the `describe()` column schema). The host imports via `pkg/arrow_c` and calls `arrow.release(&arrow)` (and `schema.release(&schema)` when non-NULL) **exactly once**, including on validation errors.
- **Flat primitive columns (`allow_flat == 1` only)**: `IB_RS_COL_BOOL` (1 byte per row, `0`/`1`), `IB_RS_COL_INT8`, `IB_RS_COL_INT16`, `IB_RS_COL_INT32`, `IB_RS_COL_INT64`, `IB_RS_COL_UINT8`, `IB_RS_COL_UINT16`, `IB_RS_COL_UINT32`, `IB_RS_COL_UINT64`, `IB_RS_COL_FLOAT32`, and `IB_RS_COL_DOUBLE` (`IB_RS_COL_FLOAT64`) pass dense little-endian values in `values`/`values_len` with an optional Arrow LSB-first validity bitmap (`valid == NULL` means all valid). Temporal columns use `IB_RS_COL_INT32` (`Date32`, `Time32` in seconds or milliseconds) or `IB_RS_COL_INT64` (`Date64`, `Time64`, `Timestamp`, `TimestampTz` in the unit from `describe()`), scaled with the same overflow checks as the Arrow path.
- **Flat string, dictionary, and view columns (`allow_flat == 1` only)**:
  - `IB_RS_COL_STRING`: 32-bit offsets (`offsets`, `n_rows + 1` entries) into `bytes`/`bytes_len`.
  - `IB_RS_COL_DICT_STRING`: 32-bit `codes`, dictionary `offsets`/`bytes`, and `dict_id`. Sending a nonzero `dict_id` with `offsets == NULL` reuses the dictionary that **the same worker** most recently sent for that projected column; referencing any other `dict_id` fails the query. With `dict_id == 0`, the host keeps nothing after the batch. Codes are bounds-checked on every batch. Within one scan job, equal nonzero `dict_id`s from one worker and column must mean equal dictionaries.
  - `IB_RS_COL_STRING_VIEW`: 16-byte Arrow string views in `values`/`values_len` (`int32_t len`, 4-byte prefix, `int32_t buf_index`, `int32_t offset`; lengths `<= 12` inline) backed by `data_buffers`/`data_buffer_lens`/`n_data_buffers`.
  - `IB_RS_COL_DICT_STRING_VIEW`: 32-bit `codes` (`codes_len >= n_rows`) indexing `values_len` 16-byte Arrow string views in `values` backed by `data_buffers`/`data_buffer_lens`/`n_data_buffers`, with the same worker-local reuse contract (`dict_id != 0 && values == NULL`, sharing the worker's per-column dictionary slot with `IB_RS_COL_DICT_STRING`; `dict_id == 0` retains nothing).
- **Direct consumption and release**: The host validates bounds once and consumes flat and Arrow buffers directly into the worker's batch and text tables before calling `batch->release(batch->owner)` (if non-NULL) **exactly once**, even on error.

Text must be valid UTF-8: the host trusts the library here and doesn't check it.

Before ingesting a batch, the host validates column counts, row lengths, `null_count` agreement, missing buffer/child pointers, monotonic offsets within buffer bounds, dictionary codes in range, and string-view lengths, buffer indices, and offsets within each data buffer.

### Filter and `LIMIT` contract

The engine offers conjunctive predicates (`EQ`, `NE`, `LT`, `LE`, `GT`, `GE`, `IN`, `IS_NULL`, `IS_NOT_NULL`, `PREFIX`, `SUBSTRING`) on binary-collated columns. A source marks each filter `REFUSED`, `MAY_KEEP_MORE`, or `EXACT`, and must return `IB_RS_FILTER_REFUSED` for any operator or `ib_rs_filter_value.kind` it does not recognize. Every ordering and NULL rule applies to **both `EXACT` and `MAY_KEEP_MORE`**, because Iceblood's residual filter cannot restore rows dropped by the source:

- **NULLs**: Only `IS_NULL` matches `NULL`; `IS_NOT_NULL` matches non-`NULL`; all other operators never match `NULL`.
- **Floating-point order**: Total order with `NaN > +Inf`, `NaN == NaN`, and `-0.0 == +0.0`. A source comparing by IEEE-754 rules must return `IB_RS_FILTER_REFUSED` for float comparisons.
- **Text and temporals**: Text comparisons, `IN`, `PREFIX`, and `SUBSTRING` use unsigned UTF-8 byte order (`memcmp`). Constant values always use Iceblood's canonical units (`Date32` days since 1970-01-01, `Timestamp` microseconds since UTC epoch, `TimestampNs` nanoseconds since UTC epoch, `Time64` microseconds since midnight, `Decimal128` signed two's-complement unscaled integer at column scale) regardless of Arrow physical unit.
- **Unordered `LIMIT`**: `reply->limit_applied = 1` is legal only when `req->has_limit == 1` (and `order_count == 0`) and every offered filter is marked `IB_RS_FILTER_EXACT`. The host verifies at execution time that any filter reported `EXACT` during planning is still confirmed `EXACT` when the scan runs.

### Ordered `LIMIT` (top-N) pushdown

When a source sets `IB_RS_ORDER_LIMIT` in `abilities`, the host may populate the trailing fields of `ib_rs_scan_request` (`order_count`, `order_size`, `order_keys`, `order_limit`, `order_flags`, present whenever `req->size` covers them) for `ORDER BY k1, ... LIMIT n [OFFSET m]` queries. Ordered `LIMIT` is mutually exclusive with unordered `LIMIT`: when `order_count > 0`, `has_limit == 0`, `limit == 0`, `order_limit == n + m` (`> 0`, never passed for `LIMIT 0`, `u64` overflow, or dynamic/`PERCENT` limits), and `reply->limit_applied` must stay `0`.

- **Permission, not a duty**: The host always retains `Plan.Sort` above the scan to sort and slice `LIMIT n OFFSET m` itself, and host late-materialization passes (`winners`, `joined_winners`, `late_extremes`, `with_last_rows`) stay disabled for row sources. A library may ignore `order_keys`, emit rows in any order, or emit more than `order_limit` rows. If `order_flags` contains any unrecognized bit, the library must ignore `order_keys` and `order_limit`.
- **Keys**: Each `ib_rs_order_key` identifies a column by its **0-based index into `describe()`'s schema** (matching `ib_rs_filter_spec.column`, not a projected position in `req->columns`), plus `descending` (`0` = `ASC`, `1` = `DESC`) and `nulls_first` (`0` = `NULLS LAST`, `1` = `NULLS FIRST`). Expression keys, collated text, `Null`, and nested columns are never passed. If an `ORDER BY` starts with eligible table columns followed by an ineligible key (such as an expression), the host passes only the leading eligible prefix and sets `IB_RS_ORDER_PREFIX` (`1`) in `order_flags`.
- **Filters and plan barriers**: The host offers `order_keys` only when nothing above the scan drops or multiplies rows (`Filter`, `Join`, `Aggregate`/`DISTINCT`, `Window`/`QUALIFY`, `Set`, `Unnest`, `Sample`, `Cut`) and every scan predicate is exact-eligible. During planning, if any filter is answered anything other than `IB_RS_FILTER_EXACT`, the host clears `order_keys` before execution; at execution time, if `order_count > 0`, the host cancels and fails the scan if any filter is not confirmed `EXACT`. Inside `scan()`, the library must ignore `order_keys` and `order_limit` unless it marks every offered filter `IB_RS_FILTER_EXACT`.
- **Ties and pruning scope**:
  - **Full key list (`(order_flags & IB_RS_ORDER_PREFIX) == 0`)**: A matching row `r` may be dropped only if at least `order_limit` other rows in the same scan—all passing every filter and guaranteed to be emitted (never themselves dropped)—sort `<= r` by the full `order_keys` list. Pruning is valid per worker, per split (each keeping its own top `order_limit`), or scan-wide. For scan-wide pruning across concurrent workers, a shared cutoff may advance only from rows already emitted or irrevocably committed for emission (e.g. held in a synchronized top-N reservoir); concurrent workers must not independently drop ties relying on each other to emit them.
  - **Prefix key list (`(order_flags & IB_RS_ORDER_PREFIX) != 0`)**: `order_keys` is only a prefix of SQL's `ORDER BY`, so later keys break ties. A matching row `r` may be dropped only if at least `order_limit` committed matching rows sort **strictly before** `r` (`<`, never `==`); all ties on the prefix must be kept. A library that does not track prefix ties may ignore `order_keys` whenever `IB_RS_ORDER_PREFIX` is set.
- **Comparison semantics** (a source whose ordering differs for a key's type must ignore `order_keys`):
  - `NULL`s follow `nulls_first` regardless of `descending`.
  - `Boolean`: `false < true`.
  - Integers (`Int8..64`, `UInt8..64`): exact signed or unsigned order (`UInt64` is unsigned `0..2^64-1`).
  - `Float32` / `Float64`: total order `-Inf < finite < -0.0 == +0.0 < +Inf < NaN == NaN`.
  - `Utf8` / `LargeUtf8` / `Binary` / `LargeBinary` / `FixedSizeBinary`: raw unsigned byte order (`memcmp`); collated text is never passed. `Dictionary` columns compare by dictionary value order, not raw codes.
  - `Date32`: signed days since `1970-01-01`; `Date64`: floored calendar days `floor(ms / 86400000)` (timestamps on the same day tie).
  - `Time32` / `Time64` / `Timestamp` (any unit or timezone): exact instant in the described unit.
  - `Decimal128`: signed 128-bit two's-complement unscaled integer.
  - `IntervalMonthDayNano`: signed 128-bit total microseconds `(months * 30 + days) * 86400000000 + (nanos / 1000)`, with `nanos / 1000` truncated toward zero.
- **Undetectable under-emission**: Because ordered `LIMIT` allows dropping non-winning rows, the host cannot detect a buggy source that drops rows belonging in the top `order_limit` (for instance, returning fewer than `order_limit` rows when more matching rows exist).

See [tests/row-sources/reader.c](../tests/row-sources/reader.c) for a standalone C11 reference implementation covering all bound Arrow types, both batch forms, filters, unordered and ordered `LIMIT` (per-worker and scan-wide pruning), and release counting.
