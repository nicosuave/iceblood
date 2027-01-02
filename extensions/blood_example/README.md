# Writing an Iceblood extension in Blood

From the repository root with the [pinned Blood toolchain](../../docs/getting-started.md) and
an Iceblood executable built from this checkout, build the extension as a shared library and load it at startup.

```sh
blood build extensions/blood_example --emit cdylib -o blood_example.so
./iceblood --no-init --extension './blood_example.so=Hi, ' \
  "select blood_square(3::bigint), blood_greet('Nico')"
./iceblood --no-init --extension ./blood_example.so \
  "select blood_sum_squares(i) from range(4) t(i)"
```

The first query returns `9` and `Hi, Nico`. The second returns `14`. The text after `=` is the
configuration passed to the extension, empty by default. Load only trusted libraries. They run
inside the database process.

## Add a function

- [package.blood](package.blood) depends on [extsdk](../../pkg/extsdk) with `allow_ffi: true`.
  Its FFI symbol list covers the entry point and the example's callback names.
- [functions.blood](functions.blood) implements `extsdk.Scalar` on a type per scalar and
  `extsdk.Aggregate` on the state of one group. Arguments and results use `extsdk.Value`.
  Match the declared [SQL type](../../docs/extensions.md#native-types) or `.Null`.
  Return `.Ok(.Null)` for SQL NULL and `.Err("reason")` for a query error.
- [export.blood](export.blood) declares each SQL signature in `extsdk.Function`. Pair each
  `@c_fn` with a matching `@c_symbol` to supply the callback address. Keep the single
  `@export("iceblood_extension_init_v1")` entry point. The SDK copies the configuration
  and descriptors and manages result buffers through the host's release callback.

By default a NULL argument produces a NULL scalar result or skips an aggregate update.
Set `called_on_null: true` to receive those rows. Set `volatile: true` for a scalar whose
result can change between calls with the same arguments.

An aggregate starts with `extsdk.initialize` and receives one `update` per input row. In `combine`, merge
the other state into the first and leave the other valid. In `finalize`, handle a group that
received no rows. The SDK owns destruction. Use a portable, storable Blood state, which can
include strings and vectors. Report arithmetic errors explicitly, as in `SumSquares`, so
the caller gets a diagnostic. Use `.Err(message)` for recoverable failures. A trap ends the
callback and the SDK can still retire the state handle, but the runtime can skip cleanup
of values the callback owned when it trapped.

## Return a table or a decimal

```sh
./iceblood --no-init --extension ./blood_example.so=row- \
  "select * from blood_labels(3)"
./iceblood --no-init --extension ./blood_example.so \
  "select blood_absolute('-12345678901234567890.12'::decimal(38,2))"
```

[Labels](labels.blood) implements `extsdk.Table`. Its constructor receives the arguments and configuration
once per scan. Return `.Ok(.Some(values))` in declared column order from `next`, `.Ok(.None)` at EOF or
`.Err(message)` on failure. [The registration](export.blood) pairs the column list with init, next and
destroy callbacks. The SDK batches the rows and owns the output buffers. The example permits concurrent
scans with `parallel: true` because each cursor keeps its own state.

[Absolute](types.blood) shows how `DECIMAL(38,2)` preserves the scale and both words of the signed
unscaled integer. It returns `12345678901234567890.12` for the second query.

## Pass lists, structs and maps

```sql
select label, items[1], len(items)
from blood_items(blood_item_map({'label': 'a', 'items': [7::bigint, null]}));

select blood_list_stats(items)
from blood_items(map(['a', 'b', 'c'], [[7::bigint, null], [], null]));
```

The first query returns `a`, `7` and `2`. The second counts two non-NULL lists with two items
between them. A NULL element counts as an item. An empty list counts as a list.

[The nested example](nested.blood) declares each shape once in `Extension.types`. Use
`.Nested(i)` with a zero-based index in function signatures, table columns and child types.
For example, `.List(.Bigint)` at index zero lets `.Map(.Varchar, .Nested(0))` describe
`MAP(VARCHAR, BIGINT[])`. At run time match `.List(values)`, `.Struct(fields)` in declaration
order, or `.Map(pairs)` in entry order. Keys must be unique and non-NULL. Use `.Null` for a
missing value at any other level. The SDK allows 512 MiB per input row for variable-length
data and decoded nested `Value` slots combined. Variable-length results share a 512 MiB limit
across all rows and columns of each output batch.
