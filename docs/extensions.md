# Native extensions

The local command, shell and pipe can load scalar, aggregate and table functions from a shared library at startup.
Pass `--extension PATH[=CONFIG]` once per library. The first `=` separates the path from an optional string.
Use an explicit path with a directory, or an absolute drive path on Windows. The process passes the string to the
library during initialization. Keep credentials out of command-line arguments.

**The interface is experimental.** Kinds, layouts and flags can change in any release. An incompatible change raises
`IB_ABI_V1`, and the loader refuses a library compiled with another number. Build libraries against the header
of the release that loads them.

**Load only trusted code.** A library runs in the process with the permissions of the user running Iceblood.
The loader checks compatibility and does not verify signatures. Safe mode refuses the option before opening a
library. SQL cannot load native code, and the server and MCP commands do not accept this option.

## Write a function

- [Blood SDK and example](../extensions/blood_example/README.md) covers scalar functions, variable-length results,
  an aggregate with portable state, decimals, table cursors and nested values.
- [C header](../include/iceblood_extension.h) and [C test extension](../tests/extensions/native.c) show the
  descriptors, batch layout, output ownership and aggregate lifecycle. Export `iceblood_extension_init_v1` with
  C linkage and default visibility. Keep the descriptors and callback data live until shutdown.

Functions take up to 16 positional arguments. Names are case-insensitive ASCII identifiers. Overloads may differ by argument type or arity.
Duplicate signatures, overloads of different function kinds and built-in name collisions fail at startup.
Use explicit casts to resolve ambiguous calls.

By default, a NULL argument gives a NULL result or skips the aggregate update. Use `IB_CALLED_ON_NULL` to handle
NULLs inside the function. Mark a scalar `IB_VOLATILE` if calls with identical inputs can give different results.
Aggregates support GROUP BY, grouping sets and FILTER. DISTINCT, ORDER BY within the aggregate and OVER are rejected.
Empty groups receive an initialized state to finalize. Grouped aggregation can sort and spill the input rows.
Live callback states remain in memory.

## Native types

| SQL types | C vector slots |
| --- | --- |
| BOOLEAN, TINYINT, SMALLINT, INTEGER, BIGINT | Signed 64-bit, with 0 or 1 for BOOLEAN |
| UTINYINT, USMALLINT, UINTEGER, UBIGINT | Unsigned 64-bit |
| FLOAT, DOUBLE | `double`, rounded to single precision for FLOAT |
| HUGEINT, UHUGEINT, DECIMAL(p,s) | `ib_wide` in low, high word order. Signed values use two's complement. DECIMAL holds the integer scaled by 10 to the power s |
| DATE, TIME | Signed 64-bit days from 1970-01-01 or microseconds from midnight, respectively |
| TIMESTAMP, TIMESTAMPTZ, TIMESTAMP_NS, TIMESTAMPTZ_NS | Signed 64-bit microseconds or nanoseconds from the Unix epoch. Zoned timestamps use UTC |
| INTERVAL | `ib_interval` with independent microseconds, days and months |
| VARCHAR, BLOB, UUID | `ib_string` with an explicit byte count. Use UTF-8 for VARCHAR and 16 bytes in RFC order for UUID |

Use `IB_DECIMAL(p, s)` for precision 1 through 38 and scale 0 through p. Use a validity byte of 0 for SQL NULL
and 1 for a value, including an empty string or zero-length BLOB. A result outside the declared range fails the call.
The original seven type codes and v1 descriptor sizes are unchanged.

## Lists, structs and maps

In Blood, declare shapes in `Extension.types` and use `.Nested(i)` in the signature.
The [nested example](../extensions/blood_example/nested.blood) passes a struct to a scalar,
returns a map, scans its entries and aggregates lists into a struct.

In C, return the base of an `ib_extension_with_types` and set `base.size` to the size of the whole descriptor.
Use `IB_NESTED(i)` for a constant zero-based index or `ib_nested_type_id(i)` for a computed one.
An `ib_nested_type` has one field for a list, key then value for a map, or named fields in order
for a struct. Fields may refer to other entries in either direction. Overloads compare the complete
types across libraries. Struct names match by position, ignoring ASCII case. Cast explicitly to reorder fields.

A library may declare 1 to 1,024 shapes. No cycles are allowed. Each expanded shape has at most
32 container levels and 4,096 nodes including leaves. A 64 MiB schema budget covers descriptors
and expanded signatures, including repeated references and table columns.

Each non-NULL nested slot holds an `ib_string` of packed little-endian bytes without padding.
The vector carries the root validity. Each child has a one-byte tag, 0 for NULL or 1 followed by the value.
Lists and maps start with a four-byte unsigned count of elements or pairs. Alternate keys and values in a map.
Keys must be present and unique. A struct contains its fields in order with no count.
See [the C fixture](../tests/extensions/nested.c) for examples.

- VARCHAR, BLOB and UUID start with a four-byte unsigned byte count. UUID has 16 bytes.
- UBIGINT, HUGEINT and UHUGEINT use 16 bytes, low word first. Zero-extend UBIGINT and flip the high
  word's sign bit for UHUGEINT.
- DECIMAL stores the signed unscaled integer in 8 bytes through precision 18 and 16 bytes above it.
- INTERVAL stores microseconds in the low word. The high word is `months * 2^32 + days` minus one
  if microseconds are negative, modulo 2^64.
- Other leaves use the same eight bytes as flat slots, including double precision for FLOAT.

A single packed value can occupy up to 512 MiB. The host checks the whole batch, including repeated
values and space to validate map keys. Scalar and aggregate result batches have a 1 GiB ceiling.
The query memory budget can impose a smaller limit.

## Table functions

A table function declares a fixed schema for each overload. Each scan owns a separate cursor.
Pass positional expressions, including typed NULLs and columns from earlier tables. A table reference can have its own table and column aliases. For example, the Blood example
loaded with `--extension ./blood_example.so=row-` supplies this query.

```sql
select i, label, previous_label
from blood_labels(10000)
where i > 10
limit 3
```

The first row is `(11, 'row-11', 'row-10')`. The binder reads column names and types without opening a
cursor. Dynamic PIVOT discovery requires explicit IN values for native sources, and snapshot selectors cannot
scan them.

A correlated call opens a new cursor for each outer row it reaches, even for repeated arguments.
`LATERAL` is optional. Comma, CROSS, INNER and LEFT joins support correlated calls.
LEFT JOIN emits a NULL-extended row when no row satisfies ON. For example, this returns
`(0, NULL)`, `(1, 0)`, `(2, 0)` and `(2, 1)`.

```sql
select n, i
from range(3) t(n)
left join lateral blood_labels(n) r on true
order by n, i
```

Direct table arguments cannot contain subqueries or volatile expressions. Correlated RIGHT and FULL
joins are unsupported. A correlated CTE runs per reference even with a materialization hint.

For C, see [the table fixture](../tests/extensions/tables.c). Set `kind = IB_TABLE`, set `result` to the number
of columns (1 through 1,024) and point `user` at an `ib_table` with an array of named fields. The callbacks
receive the table's own user pointer. Column names are unique case-insensitive ASCII identifiers.

1. `init` gets one row of arguments, including NULLs, and zeroed state. Clean up partial initialization on failure.
2. `update` reads capacity from `count`, writes all declared vectors in schema order and sets `count` to the
   rows produced. A short batch continues the scan. Zero ends it. The host copies variable-length results
   before invoking the optional per-call release hook.
3. After successful initialization, `destroy` runs once, including on errors, cancellation and early LIMIT.

## Row-producing sources

For table readers that scan external files through Iceblood's object store and emit Arrow, narrow flat primitive, dictionary (offsets or string-view values, with worker-local reuse), or string-view batches across scan workers, register `kind = IB_ROW_SOURCE` (10) pointing `user` at an `ib_row_source` descriptor. Function name `NAME` exposes `read_NAME(path_or_list, option := constant, ...)`. Unlike scalar, aggregate, and cursor table functions, `step_scan` runs directly on the scan's own worker threads (multi-worker when `IB_PARALLEL` is set, single-worker otherwise) without passing through the extension request channel, and reads can land directly in caller-supplied buffers. Built-in `read_*` names and duplicate row-source names fail at startup; `SIGINT` outside the shell exits the process as with other native extension kinds. See [Row-producing sources in table-sources.md](table-sources.md#row-producing-sources) for the full struct-sizing, callback, ownership, batch validation, filter, and ordered `LIMIT` (top-N) contract.

## Parallel callbacks

Callbacks are serialized by default. Set `IB_PARALLEL` in C or `parallel: true` in Blood for each function
that can run concurrently. The host can split scalar batches and reassemble results in input order.
Each parallel aggregate update gets a distinct state. The host combines partial states in input order.
Table calls on a single cursor stay sequential. Independent cursors may overlap.

The process limits callback concurrency by `--workers` and available runtime threads. Use `--workers 1`
for serial operation. There is no thread affinity. An opted-in callback can overlap a serialized callback,
including one from the same library. Synchronize shared data and release hooks accordingly. Cancellation
waits for in-flight native callbacks to return.

## Verification

Test the native ABI and SQL execution with Python 3, a C11 compiler and the local CLI. Add `--blood`
to exercise the [compiled Blood example](../extensions/blood_example/README.md) and call both libraries
in the same query.

```sh
blood test pkg/extsdk pkg/extension
python3 tests/extensions/check.py ./iceblood --blood ./blood_example.so
```
