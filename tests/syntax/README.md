# DuckDB's syntax

Both scripts make their own small tables in the temporary directory.

- `forms.py BIN [REGEX]`: runs every form of a query in `forms.txt`, which goes through DuckDB's documentation, and prints what
  iceblood refuses or answers differently. Within a group the most used forms come first, so this is also the list of what to build next.
  A few always differ: DuckDB's types are narrower, and Python shows intervals its own way.
- `queries.py BIN SEED N`: random queries that mix `DISTINCT ON`, `COLUMNS`, names used in the same `SELECT`, `UNION BY NAME`, `WINDOW`,
  `ANY` and `ALL`, `IS TRUE` and method calls, answers and column names, against DuckDB. "Only we take" counts those that DuckDB refuses.
