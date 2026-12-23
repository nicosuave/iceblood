# TPC queries with other values, and without shortcuts

Compares answers with DuckDB. Needs `pip install duckdb pyiceberg[sql-sqlite,pyarrow] pyiceberg-core`.

```sh
python tests/wide/mk.py tpch /tmp/wide                # /tmp/wide/lake/tpch, SF1
python tests/wide/mk.py tpcds /tmp/wide
python tests/wide/gen.py KITS /tmp/wide/subst 1 2 3   # queries, with values from seeds 1, 2 and 3
python tests/wide/cmp.py ./iceblood /tmp/wide/lake/tpch /tmp/wide/subst/tpch
python tests/wide/without.py ./iceblood /tmp/wide/lake/tpch 1 /tmp/wide/subst/tpch/*.sql
```

- `KITS` holds `tpch-kit` and `tpcds-kit` from github.com/gregrahn, built. Their license keeps them, and the queries they make, out of this repository. Spark has versions of the TPC-DS queries that `cmp.py` reads too, in `sql/core/src/test/resources/tpcds` and `tpcds-v2.7.0`; replace their backticks with double quotes first.
- `cmp.py` passes further options on to iceblood. A query without an answer that only one order allows counts as `tie`, if it is right without its LIMIT.
- `without.py` runs each query with every shortcut (`iceblood --without NAME`) off by itself, with two random sets off and with all off. It ends with the number of queries that each switch changed: one that changed none wasn't tested.
- `some_off.py` takes the place of the binary in the other scripts under `tests/`: `ICEBLOOD=./iceblood` tells it what to run.
- `explain.py BIN LAKE FILES...` checks that `EXPLAIN ANALYZE` works for each query, also with little memory, and counts the rows that the query gives.
- `filters.py BIN LAKE SEED COUNT [same] [OPTIONS]` makes random filters that aren't ranges, compares the answers with DuckDB's, and counts the bytes read with and without the shortcut `screen`. `same` compares with `--without screen` instead, for `s3://` paths and tables with deletes.
