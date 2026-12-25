# Differences from DuckDB

iceblood implements all 572 functions of DuckDB 2.0.1. The [function index](functions-list.md) links to the signature and examples of each. This page lists what behaves differently. Return values, `NULL` propagation, and error behavior are verified against DuckDB using randomized differential tests in [tests/functions](../tests/functions).

## Intentional differences from DuckDB

- **Integer arguments**: Functions that only take `INTEGER` or `HUGEINT` in DuckDB (`chr`, `lpad`, `to_base`, `factorial`) accept integers of any width.
- **Floating-point math precision**: `sin`, `ln`, `exp`, `pow`, and related transcendental functions return the correctly rounded `DOUBLE` (within 0.5 ULP, except `lgamma` and ~1 in 5,000 inputs to `pow`, which may be within 1 ULP). DuckDB delegates to the platform C math library (`glibc` matches on most `sin`/`cos`/`exp`/`ln` inputs but can differ by 3–5 ULP on `sinh`, `cbrt`, `gamma`, etc.).
- **Zero and NaN normalization**: Negative zero is canonicalized to `0.0` (`signbit(-0.0)` is `false`), and `NaN` has no sign bit.
- **Decimal rounding**: `trunc` and `round_even` on `DECIMAL` values require a constant scale argument.
- **String slicing bounds**: `left`, `right`, and `substring` accept lengths greater than `4,294,967,295` without failing (unlike DuckDB), allowing safe predicate pushdown.
- **Enums and unions**: `union_tag` returns `VARCHAR` instead of `ENUM`.
- **String-to-nested casts**: Strings cast to lists, structs, and maps follow DuckDB's parser (including quotes, escapes, and tuple-style struct syntax `(1, 'a')`). Casting strings into a list of `UNION` requires a `VARCHAR` union member.
- **Lists and structs**: `element_at` accepts both lists and maps. Casting to a `STRUCT` preserves the field casing declared in the target type. `list_distinct` and `list_intersect` preserve input order (DuckDB returns hash-table order).
- **Bitwise aggregates & `FILTER`**: `bit_and`, `bit_or`, and `bit_xor` accept integers up to 64 bits and reject wider values. `geomean`, `wavg`, and `regr_*` aggregates support `FILTER`, and `wavg` also works as a window function.
- **`BIT` strings**: `BIT` values support up to 100,000,000 bits, are query-only (not storable in tables, lists, or structs), and are written as `VARCHAR` by `COPY`. `bitstring_agg` requires explicit `min` and `max` arguments.
- **`lttb`**: `lttb` always returns `DOUBLE` for the y-coordinate.
- **Temporal clamping**: `date_trunc`, `date_diff`, `date_sub`, and `time_bucket` clamp out-of-range timestamps (beyond year 294,000) to the `TIMESTAMP` boundary instead of throwing an error, keeping them non-failing for pushdown.
- **Intervals**: [`INTERVAL`](../pkg/exec/intervals.blood) stores `(months, days, microseconds)` with 30-day-month equality matching DuckDB (an arbitrary representative is returned among equal intervals in groups, `min`, or `greatest`). `avg` is accurate to the microsecond (where DuckDB can drift by up to $N$ microseconds), and `greatest`/`least` compare total duration rather than months-first. Intervals cannot be stored in tables or Parquet files, serialize as strings in JSON and `VARIANT`, cannot be hashed, and map to Arrow `month_day_nano`.
- **Time zones**: A `strptime` format cannot have both `%Z` and `%n`. See [Time zone](sql.md#data-types) for the session time zone, UTC by default.
- **JSON**: Matches DuckDB's JSON extension (key ordering, duplicate keys, and error messages) with a few exceptions: `json_pretty` indents >64-bit integers consistently; lists containing nulls serialize as `[null]` (DuckDB writes unparseable `[NULL]`); `json_group_array` and related aggregates support `ORDER BY`, `DISTINCT`, and `FILTER`; invalid constant JSON paths fail even on empty inputs; full-document operations reject nesting deeper than 1,000 levels; unsigned and 128-bit target types in `from_json` map to `DECIMAL`; `FLOAT` is formatted as `DOUBLE`; and `json_each` omits `rowid`. For `read_json` and related table functions, see [JSON files](json.md).
- **`->` operator precedence**: `j -> 'a' = 1` parses as `j -> ('a' = 1)` (matching DuckDB's historical lambda precedence); `->>` binds tighter.
- **Regular expressions**: Implemented in [`pkg/regex`](../pkg/regex) following RE2 semantics (matching DuckDB). `\C` is not supported. Invalid patterns always error, and a leading `(?:)` does not anchor the match to the start of the string (fixing a DuckDB quirk).
- **Order-statistic & frequency aggregates**: `median`, `quantile`, and `mad` materialize per-group lists ([`pkg/exec/statistics.blood`](../pkg/exec/statistics.blood)). `mode`, `entropy`, `histogram`, and `approx_top_k` pre-aggregate value frequencies ([`pkg/engine/counts.blood`](../pkg/engine/counts.blood)) when compatible with other aggregates in the query (falling back to slower list materialization alongside `avg`, `stddev`, or `DISTINCT`). Quantile fractions must be constants. `mode` breaks ties arbitrarily (matching DuckDB) unless inputs are ordered, and `entropy` may differ in the last ULP due to hash-table summation order.
- **Approximate sketches**: [`approx_count_distinct` and `approx_quantile`](../pkg/exec/sketch.blood) have tighter error bounds than DuckDB: `approx_count_distinct` is exact up to 512 distinct values and ~1.6% standard error thereafter (vs. DuckDB's ~13%), and exact with `GROUP BY` where more than about 1,000 groups are expected; `approx_quantile` stays within ~0.1% rank error, and is exact with `GROUP BY`. `approx_top_k` and `reservoir_quantile` are exact.
- **Series generators**: `range` and `generate_series` produce lists up to 50M elements and tables up to 200 billion rows. A step of `0` returns zero rows (DuckDB raises an error for table functions). Temporal steps must be constant intervals.
- **Value size limits**: A function or aggregate that would produce a string or list larger than 512 MB fails, as do `format` and `printf` with a width or precision above 1,000,000. Function output per batch is limited to the larger of `--memory / --workers` and 256 MB.
- **Hashing**: `hash` uses DuckDB's hash algorithm. Unions, variants and geometries are not hashable, and an `ENUM` in a list or struct hashes as its text. `xxhash64(value)` gives the XXH64 of a `BLOB` or text as 8 bytes, the highest first, and `from_big_endian_64(blob)` reads such bytes as a `BIGINT`, both as in Trino; DuckDB has neither. `from_big_endian_64(xxhash64(x))` hashes straight to a number. A macro of the same name takes precedence.
- **PRNG and UUIDs**: `random`, `uuid`, and `uuidv7` use the same PRNG as DuckDB with per-worker streams. `setseed` applies to subsequent calls in the statement and the session; the HTTP server, whose clients share one, keeps it to the statement. With `--workers 1`, output matches single-threaded DuckDB; with multiple workers, row assignment depends on scheduling. Without `setseed`, seeds come from OS entropy. `uuidv7` embeds the query start timestamp.
- **Formatting**: `format` and `printf` output exact decimal digits (fixing DuckDB's `{:f}` digit artifacts above `1e45` and duplicate decimal points with `#`). Non-numeric types format via their string representation.
- **Out-of-range parts**: `make_timestamptz` with a time zone rejects parts out of range, such as minute -5, which DuckDB carries over. `time_bucket` with a time zone accepts any width but one of both days and hours.
- **Infinite dates**: `'infinity'` and `'-infinity'` work as in DuckDB (see [Date and time functions](functions/datetime.md#infinite-dates-and-timestamps)). `mad` over them returns the greatest interval of 64 bits for a deviation that DuckDB refuses as an overflow.
- **Other**: `switch` accepts column-valued maps.

## Version

`version()` returns iceblood's own version and the commit that it was built from, `iceblood 0.1.0 (15bc42b0)`, where DuckDB returns `v2.0.1`. `iceblood --version`, the shell, and `PRAGMA version` (`library_version`; `source_id` has the commit alone) show the same. A client that parses DuckDB's `v2.x` form has to handle this one; the [ADBC driver](server.md#adbc-driver) reports the number, `0.1.0`, as `vendor_version`.

The commit comes from [`pkg/version/stamp.sh`](../pkg/version/stamp.sh), which wraps the build command. If tracked files differ from the commit, the text ends in `(15bc42b0, modified)`. A plain `blood build` gives `(unknown commit)`.

The SQL dialect and the functions follow DuckDB 2.0.1 whatever the version of iceblood is.

<!-- the site ends here -->

## Adding a function (contributors)

- **Fixed-signature scalar functions**: Add an entry in [`pkg/engine/functions.blood`](../pkg/engine/functions.blood) specifying aliases, argument type codes, return type, and implementation.
- **String functions**: Add a `Word` variant in [`pkg/exec/functions.blood`](../pkg/exec/functions.blood) and handle it in `word_call`. Single-argument string calls are automatically dictionary-deduplicated per batch.
- **Keep each function family in its own files**: To avoid merge conflicts across concurrent PRs, give each family its own `Word` variant (such as `.Bit(BitCall)`), with execution and error checks in [`pkg/exec/bits.blood`](../pkg/exec/bits.blood), binding in [`pkg/engine/bits.blood`](../pkg/engine/bits.blood), randomized DuckDB comparisons in [`tests/functions/sets`](../tests/functions/sets), and unit tests alongside the implementation.
- **Variadic functions** (like `format`): Implement as a `Word` with `gathers = true`.
- **Purity & pushdown metadata**: Set `Func.traits` (null propagation, fallibility, and cost). The optimizer checks fallibility before pushing predicates across joins so invalid rows are not evaluated early; cost traits support future codegen ([X1](research.md)).
- **Composite / rewrite functions**: Expand into existing expressions in `bind_call`.
- **Numeric vectorized math** (up to 3 numeric args): Add a [`Maths`](../pkg/exec/numbers.blood) batch kernel and register its names in [`pkg/engine/numbers.blood`](../pkg/engine/numbers.blood). Transcendental lookup tables live in [`pkg/reals`](../pkg/reals) (generated by [`real_tables.py`](../tests/functions/real_tables.py)).
- **Temporal vectorized math** (up to 3 args): Add a [`Moment`](../pkg/exec/moments.blood) batch kernel.
- **JSON functions**: Add a `JsonOp` in [`pkg/exec/json.blood`](../pkg/exec/json.blood) and register names in [`pkg/engine/json.blood`](../pkg/engine/json.blood). Core JSON parsing/serialization lives in [`pkg/json`](../pkg/json).
- **Volatile / non-deterministic functions**: Add a [`Draw`](../pkg/exec/chance.blood) variant. Volatile expressions are never CSE-merged and are pinned in the plan ([`chance.blood`](../pkg/engine/chance.blood)) so downstream references see consistent values.
- **Aggregates and window functions**: Derived aggregates (arithmetic over existing aggregates) go in [`pkg/engine/mixes.blood`](../pkg/engine/mixes.blood). Stateful aggregates require an `AggKind` with group state in [`pkg/exec/state.blood`](../pkg/exec/state.blood) (and window state in `Running`); state merges must be associative and match single-pass results.
- **Documentation**: Add the function to its page in [`docs/functions`](functions/text.md): signature, one sentence, `NULL` and error behavior where it isn't obvious, and an example. [`tests/docs/functions.py`](../tests/docs/functions.py) runs the examples, reports functions without an entry, and with `--write` regenerates the [index](functions-list.md). Leave the index itself out of code PRs, since it conflicts with others.
