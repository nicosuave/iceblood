# Writing a table source

A table source adds a table format to the engine: it opens a table and lists its files. Planning, pruning, runtime join filters, request scheduling, delete handling, and execution are shared by all formats and need no change. Sources are written in Blood, compiled in, and called as a table function such as `read_listing('s3://bucket/table.json')`.

The example is [pkg/listing](../pkg/listing/listing.blood), a complete format in about 100 lines of code: a JSON document that lists Parquet files with partition values, statistics, and deletes. Its tests are in [sources_tests.blood](../pkg/engine/sources_tests.blood), and its syntax is [described below](#the-read_listing-format).

## Quick start

These steps add a format `mine`, which starts as a copy of the example. Install Blood and fetch the dependencies as in [Getting started](getting-started.md) first.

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
| `source_called` | `"read_mine" => .Some(.Mine),` |
| `open_kind` | `.Mine => [(t.clone(), .Mine(m.clone())) for (t, m) in mine.open(calls, pool)?],` |
| `Source.list` | `.Mine(m) => m.list(t, want, pool)?,` |

**4. Compile and run**

```bash
blood check                                        # types, effects, and exhaustive matches, in seconds
blood build iceblood.main --release -o iceblood    # minutes the first time
./iceblood --no-init "SELECT * FROM read_mine('table.json')"
./iceblood --no-init "EXPLAIN ANALYZE SELECT count(*) FROM read_mine('table.json') WHERE id < 5"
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
        let gone: str = std.enc.base64_str(iceberg.write_deletion_vector([0, 9]), .Standard)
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
| Format | `pkg/NAME`, depends on `iceberg`, `objstore`, and `scan`, never on `engine` | Parsing the format's metadata, `open`, and `list` |
| Contract | [pkg/scan/source.blood](../pkg/scan/source.blood) | `SourceCall`, `Demand`, and constructors for tables, files, and deletion vectors |
| Registration | [pkg/engine/sources.blood](../pkg/engine/sources.blood) | A member of `Source` and of `SourceKind`, and one line each in `source_called`, `open_kind`, and `Source.list` |

Blood has neither trait objects nor stored closures with I/O, so sources are dispatched by a `match` over an enum. It runs once per table and phase, never per file, batch, or row.

## Contract

```blood
pub fn open(calls: Vec<scan.SourceCall>, pool: objstore.Pool) -> Vec<(iceberg.Table, MyTable)>
    needs { std.sys.Fs, std.tasks.Tasks, objstore.Host } fails { scan.ScanError }

pub fn MyTable.list(m: MyTable, t: iceberg.Table, want: scan.Demand, pool: objstore.Pool) -> Vec<iceberg.Entry>
    needs { std.sys.Fs, std.tasks.Tasks, objstore.Host } fails { scan.ScanError }
```

| Phase | Called | Returns |
|---|---|---|
| `open` | Before binding, once per statement with all calls of the format, so that their requests share round trips | The schema and partitioning of one pinned snapshot, and the source's own state |
| `list` | After optimization, once per table, with the predicates and columns of all its scans | Every live data file, and the deletion vectors |

- **Services**: Declare only the services in `needs` that the source uses, as Blood's linter reports unused ones. An `open` that scans Parquet needs `std.tasks.Tasks`: add it to `open_kind` and `open_sources` too.
- **Options**: `read_x('url', version => 3)` arrives as `("version", "3")` in `SourceCall.options`. A source has to refuse options that it doesn't know.
- **State**: `MyTable` is copied with the table's description. Put anything large behind `std.sync.Shared`.
- **Early requests**: `list` runs before any footer is read. If `open` already needs part of the file metadata, keep the parsed result in the state instead of reading it again.

### Names a source may use

The engine's table model is Iceberg's, so the shared types live in `pkg/iceberg`. A source for another format uses them without having Iceberg metadata, and needs only these names:

| Kind | Names |
|---|---|
| Types | `iceberg.Table`, `Entry`, `Field`, `Type`, `Datum`, `Bounds` |
| Values and schemas | `iceberg.encode_value`, `parse_fields`, `parse_names`, `parse_default`, `parse_text`, `framed_vector`, `deletion_vector_of`, `PLAIN_ID` |
| Contract | `scan.SourceCall`, `Demand`, `source_table`, `source_file`, `stored_vector`, `inline_vector`, `check_named`, `read_rows`, `Cell`, `ScanError` |

Everything else in `pkg/iceberg` is specific to Iceberg. Blood has no type aliases or re-exports, so if the shared types move to a package of their own, a source has to change the prefix `iceberg.` and its dependency; the names stay.

## Tables

`scan.source_table(location, fields, aliases, partitioned_by)` makes the table.

| Fact | Representation |
|---|---|
| Columns | `iceberg.Field` with an ID, name, and type. A struct is followed by its fields, named `struct.field`, with `inside` set. `iceberg.parse_fields` reads them from an Iceberg schema in JSON. For a format with its own schema language, translate it to that JSON, nested types included, and number the fields if the format doesn't |
| Data files with Parquet field IDs | Columns are matched by `Field.id` |
| Data files without field IDs | Columns are matched by name, then by `aliases`, a list of names in files per field ID. This covers physical column names |
| Matching by name only | With IDs from `iceberg.PLAIN_ID` (-1001) down, columns are matched by name and `aliases` even if files have field IDs, and by name in any case if that finds none. Use them if the format doesn't define what field IDs in its files mean |
| Partition columns | Field IDs in `partitioned_by`. Data files don't have to contain them |
| Columns added later | Read as `NULL` from files that lack them, or as `Field.initial` |

## Files

`scan.source_file(url, size, rows, partition)` makes a data file. URLs are absolute and decoded; `objstore.decode_part` undoes percent-encoding. `rows` counts physical rows, including deleted ones. If the format doesn't record the count, pass `.None`: the engine then reads the footers of the files that a scan wants before it plans, if there are at most 64 of them. Of more files it reads one footer and estimates the rows of the others from their sizes, which can cost a query its best join order.

| Field | Content |
|---|---|
| `partition` | One `Datum` per partition column: `Int` for integers, booleans (0 or 1), dates (days), timestamps (µs), and decimals (unscaled) that fit 64 bits; `Text` for strings; `Raw` for bytes, for larger decimals as 9 to 16 bytes, big-endian, and for floating-point values as 8 bytes, little-endian; `Null` |
| `bounds` | `iceberg.Bounds` per column, encoded with `iceberg.encode_value(type, datum)`. `lo` and `hi` are `.None` if unknown, `nulls` is -1 if unknown, `values` is the row count including nulls |
| `sizes` | Compressed bytes per field ID, if known. Used to size requests and to estimate distinct strings |
| `unwanted` | Whether no scan can use the file, see below |

`iceberg.parse_text(text, type)` makes a `Datum` from text such as a partition value or a statistic: `-14.2` for `decimal(12, 2)`, `2024-01-31 12:00:00.123`, `2024-01-31T12:00:00.123-08:00`. It returns `.None` for text that isn't a value of the type. Leave a bound out then, and refuse the table if it is a partition value.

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

The bytes are those of Iceberg's `deletion-vector-v1` blob: length (4 bytes, big-endian), magic number `D1 D3 39 64`, a portable 64-bit Roaring bitmap, and CRC-32 (4 bytes, big-endian). `offset` and `length` include all of them. Length, magic number, and checksum are verified. `iceberg.framed_vector(bytes)` adds length and checksum to a magic number and bitmap that a format stores without them, and `iceberg.deletion_vector_of(bitmap)` encodes a bitmap.

`deleted` is the exact cardinality: `count(*)` subtracts it without reading the vector.

## Reading metadata

| Need | Function |
|---|---|
| Small files, several at once | `pool.read_all(urls)` |
| Files that never change, from the metadata cache if possible | `pool.read_frozen(urls)` |
| A range of each file | `pool.read_frozen_ranges(urls, ranges)` |
| A directory | `pool.list(url)` for names, `pool.list_files(url)` for sizes too, `pool.list_tree(url)` with the directories inside it |
| The end of a log | `pool.list(url, after)` or `pool.list_files(url, after)` for the names that sort after `after` |
| Files and directories of several tables at once | `pool.read_and_list(urls, dirs)`. A directory gives `.None` if it is local or takes more than one page of 1,000 names: list it with `pool.list` then |
| Parquet metadata | `scan.read_rows(files, fields, pool)`, see below |

Pass every URL of a round trip in one call. Requests in one call run concurrently, calls run one after the other.

### Parquet metadata

`scan.read_rows` takes URLs with sizes, and `fields` from `iceberg.parse_fields`. It returns the rows of each file in file order, as one `scan.Cell` per top-level column:

| `Cell` | Content |
|---|---|
| `One(Datum)` | A single value, encoded as in `partition`, or `Null` for a null of any type |
| `List`, `Map`, `Struct` | Elements, pairs, and fields in schema order |

- **Projection**: Only the declared columns and struct fields are fetched. Those that a file lacks read as null, so one schema can cover all versions of a format.
- **Matching**: By name. Field IDs in `fields` are ignored, but have to be there.
- **Access**: `cell.field(i)`, `int()`, `text()`, and `is_null()`. A field of a null struct is null.
- **Memory**: All rows are materialized. For metadata too large for that, or to push predicates down, call `scan.run` with a `Sink`, the scan that queries use.

## Guarantees

| The engine | The source |
|---|---|
| Calls `open` once per statement and format, and `list` at most once per table and statement, after `open` | Pins one snapshot in `open`. `list` describes the same one |
| Returns every row of the listed files that no deletion vector has, exactly once | Lists each live file once, by the same URL that its deletion vectors name |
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

- Sources are read-only, and are opened by table function, not by `ATTACH` or by directory.
- Opening isn't speculative: `open` runs again for each statement, although unchanged files can come from the cache.
- Sources of one statement list their files one table after the other, before the Iceberg manifests are read.
- Equality deletes and `_row_id` need Iceberg's sequence numbers and format version 3, which `source_table` doesn't set.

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
| `files` | Yes | The files, or the path of a second document with the array |
| `files[].path` | Yes | Absolute, or relative to the document's directory |
| `files[].size` | Yes | Bytes |
| `files[].rows` | No | Physical rows |
| `files[].partition` | If partitioned | Value of each partition column |
| `files[].stats` | No | `min`, `max`, and `nulls` by column |
| `files[].deleted` | No | Deletion vector: `rows`, and `path`, `offset`, `length`, or `inline` with base64 |
