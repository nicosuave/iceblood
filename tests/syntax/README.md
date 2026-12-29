# DuckDB's syntax

The scripts make their own small tables in the temporary directory.

- `forms.py BIN [REGEX]`: runs every form of a query in `forms.txt`, which goes through DuckDB's documentation, and prints what
  iceblood refuses or answers differently. Within a group the most used forms come first, so this is also the list of what to build next.
  A few always differ: DuckDB's types are narrower, and Python shows intervals its own way.
- `queries.py BIN SEED N`: random queries that mix `DISTINCT ON`, `COLUMNS`, names used in the same `SELECT`, `UNION BY NAME`, `WINDOW`, `LATERAL`, `LIMIT` with a percentage,
  `ANY` and `ALL`, `IS TRUE` and method calls, answers and column names, against DuckDB. "Only we take" counts those that DuckDB refuses.
- `samples.py BIN`: how many rows each form of a sample gives, and that every part of a table is drawn as often as the others.
- `frames.py BIN SEED N [ROWS]`: random window calls with `GROUPS`, `EXCLUDE`, `IGNORE NULLS`, `DISTINCT` and an order of their own.
- `collate.py BIN SEED N`: random filters, joins, groups, sorts and windows over text with `COLLATE` against DuckDB.
- `catalog.py BIN`: differential test of `information_schema`, `duckdb_tables()` and similar functions, and `PRAGMA table_info`.
- `coerce.py BIN [-v]`: implicit and explicit casts between all pairs of types, over constants and `VARCHAR` columns. `-v` lists what only iceblood accepts.
- `keyed.py BIN SEED N`: randomized differential test of recursive CTEs, most with `USING KEY`, over random graphs. `keyed.py BIN speed` times shortest paths and connected components on a wide graph and on a chain of 1,000 iterations.
- `expressions.py BIN`: PostgreSQL catalog functions, `OPERATOR()`, functions with a schema, casts to arrays of arrays, and between `UUID` and `BLOB`, over constants and a column.
- `file_views.py BIN [-v]`: `read_text`, `read_blob` and the `parquet_*` metadata functions against DuckDB, over files of DuckDB and pyarrow. `-v` lists the columns that iceblood lacks.
- `rowid.py BIN SEED N`: randomized differential test of `rowid` in `SELECT`, `DELETE`, `UPDATE`, and `MERGE` over a multi-file table with file pruning.
- `session.py BIN`: scripts with `SET`, variables, macros, types, sequences, prepared statements, temporary tables, and `DESCRIBE` or `query()` in `FROM` against DuckDB, and what has to be refused. `-v` shows the errors.
- `lambda_syntax.py BIN`: lambdas written `x -> body` and the `->` of JSON against DuckDB in each mode of `SET lambda_syntax`, with the setting's values and errors.
- `macro_names.py BIN SEED N`: random macros whose parameters, lambdas, subqueries and callers share four names. Each call has to give what lexical scoping gives, worked out in the script, because DuckDB 2.0.1 mixes up names in nested calls. 12 s per 150 (next seed 3).
