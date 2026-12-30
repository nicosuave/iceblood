# Checks of data types

Every type of DuckDB 2.0.1, those that iceblood hasn't too, in every kind of use. [Data types](../../docs/sql.md#data-types)
says what becomes of each. They need Python with `duckdb==2.0.1` and a build of iceblood.

| Script | What it does |
|---|---|
| `nested_mix.py BINARY SEED N` | Random queries that mix ENUMs, `INT[3]`, structs, maps and lists of them with joins, groups, windows, sorts, set operations and `UNNEST`, over Parquet files: values and types. |
| `compare.py BINARY [-v] [--write] [TYPE ...]` | Runs 16,664 queries through both: literals, casts between all types, what two types become together, arithmetic, comparisons, order, groups, joins, aggregates, functions, JSON, text read as lists and structs, and what the answer looks like. Compares values, types and whether there is an error, and prints how many are alike for each type and use (a minute). It fails when a query that isn't in `known.txt` differs, or when any crashes. `-v` shows those that differ, `--write` makes `known.txt` anew. |
| `speed.py BINARY [REGEX] [DIR]` | Times arithmetic, sums, comparisons, groups, joins and order over 3 million rows for each type: ours, DuckDB's and the ratio, 4 threads each, best of 5. |

What `known.txt` holds, most frequent first: `BIGNUM`, which isn't built (399 queries); constants of type `VARCHAR` beside other types,
which we cast and DuckDB refuses (92); an `ENUM` inside a list, which is text here; functions that take more types here, such as
`factorial(BIGINT)`; the length of `INTEGER[2]`, which isn't part of a result's type here; sums of decimals past their digits;
and `infinity` as a date.
