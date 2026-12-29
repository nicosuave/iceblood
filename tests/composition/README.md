# Features in combination

Deterministic checks of statements that combine features: readers, views, macros, variables, `COLUMNS`, `LATERAL`,
schemas and attached databases. Each takes the path of an `iceblood` binary, makes its own data in a temporary
directory and exits with 1 when it finds something. All four together take about a minute.

```bash
python3 tests/composition/matrix_vs_duckdb.py ICEBLOOD --workers 2    # needs the duckdb package
python3 tests/composition/metamorphic.py ICEBLOOD --oracle all --json-report report.json
python3 tests/composition/negative_options.py ICEBLOOD
python3 tests/composition/no_internal_leaks.py ICEBLOOD
```

- `matrix_vs_duckdb.py` compares 1,595 combinations of a session context, a source and a way to pass a value with
  DuckDB. It reports different rows, crashes, statements that only DuckDB refuses and statements that only iceblood
  refuses.
- `metamorphic.py` compares a query with an equivalent one, without DuckDB:
  - `literal`: a literal against a variable, a scalar subquery and a macro that holds it.
  - `view`: a query against a view over it, a view over that view, and both read from another attached database. A
    temporary view is read from another database only if its query has no tables, because its names are bound at each use,
    as in DuckDB.
  - `external`: rows that `COPY` writes against what the reader of the format returns, and
    `CREATE TABLE .. WITH (format = .., location = ..)`, which has to return those rows or an error and leave the files as
    they were.
- `negative_options.py` passes unknown, misspelled and invalid options to every statement that takes options, and
  reports those that are accepted without an error.
- `no_internal_leaks.py` looks for internal names, which start with a NUL byte, in column names, catalogs, plans and
  errors. `tests/logic/engines.py` and `tests/oracles/engines.py` check the same of every statement they run.

They aren't part of `tests/quick.sh`, because they still report known differences: macros belong to the session rather
than to a schema, and some options are accepted without effect.

`tests/lint/ast_consumed.py` is their static counterpart: it fails when the engine never reads a field or variant that
the parser fills in.
