# Differences from DuckDB

iceblood implements 573 functions of DuckDB 2.0.1: all but internal ones, `json_serialize_sql`, `json_serialize_plan`, `json_deserialize_sql`, `create_sort_key`, `sleep_ms`, and `write_log`. Collations, settings, and Postgres catalog functions aren't counted. The [function index](functions-list.md) links to the signature and examples of each. This page lists what behaves differently. Return values, `NULL` propagation, and error behavior are verified against DuckDB using randomized differential tests in [tests/functions](../tests/functions).

## Intentional differences from DuckDB

### Different results

- **Floating-point math**: `sin`, `ln`, `exp`, `pow`, and the like are correctly rounded (`lgamma`, and `pow` for about 1 in 5,000 inputs, within 1 ULP). DuckDB uses the platform's C library, so the last digits can differ.
- **NaN normalization**: `NaN` has one canonical bit pattern with no sign bit (`signbit('nan'::DOUBLE)` is `false`).
- **Approximate aggregates**: `approx_count_distinct` is exact up to 512 distinct values, with about 1.6% standard error beyond (DuckDB about 13%). `approx_quantile` stays within about 0.1% rank error. `approx_top_k` and `reservoir_quantile` are exact.
- **Intervals**: `greatest` and `least` compare the total duration, where DuckDB compares months first. `avg` is exact to the microsecond.
- **Order in lists**: `list_distinct` keeps the order of the input. DuckDB's is arbitrary.
- **Struct casts**: Fields take the case of the target type, where DuckDB keeps that of the source.
- **`random` and `uuid`**: `setseed` gives DuckDB's numbers with `--workers 1`. With more workers, the row that gets a number depends on scheduling.
- **`COLLATE`**: `histogram` orders its keys by their bytes, where DuckDB follows the collation. `list_contains`, `list_position`, and `list_has_any` follow the collation of a language, where DuckDB compares bytes.
- **Iceberg extension functions**: `iceberg_column_stats` formats `partition` with the partition spec's field names (`{'k': 1}`) instead of DuckDB 2.0.1's positional `r0`, `r1` names. `iceberg_rewrite_data_files` keeps iceblood's compaction defaults (supporting v1–v3 tables and historical `output_spec_id`). Maintenance procedures (`iceberg_expire_snapshots`, `iceberg_rewrite_data_files`, `iceberg_rollback_to_snapshot`) must be invoked with `CALL`, not `FROM`.
- **`version()`**: See [below](#version).

### Not supported

- `rowid` of `json_each`

### Accepted here, refused by DuckDB

- `BIGINT` arguments where DuckDB takes only `INTEGER` (`chr`, `lpad`, `factorial`)
- `FILTER`, `DISTINCT`, and `ORDER BY` in `geomean`, `wavg`, and the `json_group_` aggregates
- `element_at` on lists
- `bitstring_agg` without `min` and `max` over any input
- `left`, `right`, and `substring` with lengths above 4,294,967,295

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
