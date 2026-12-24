# Speed of joins, grouping, sorting and windows

`two_builds.py A B LAKE QUERIES NAME...` compares wall and CPU time of two iceblood builds, taking turns. CPU is
the steadier number on a shared machine.

```sh
python tests/exec/two_builds.py ./before ./after /data/tpcds_sf10 /data/queries d51 d97
```

`against_duckdb.py BIN LAKE TABLES QUERIES` times a folder of queries in iceblood and DuckDB. `first/` holds
queries over TPC-H's `lineitem` that want the first rows, groups or values of something:

```sh
python tests/exec/against_duckdb.py ./iceblood /data/tpch_sf1 lineitem tests/exec/first
```

`spilled_joins.py BIN [ROUNDS [SEED]]` compares random joins that don't fit in 2 to 64 MB with DuckDB: every kind of join, on numbers
and texts, ending in rows, totals, groups or first rows.

`large_pages.py BIN LAKE QUERIES` adds up what a folder of queries takes with and without large memory pages.

The checks of the answers are in [sql-compare](../sql-compare/README.md). Build with its `tiny.sh` for them:
tables large enough for every core's paths would take too long to compare.

`late_keys.sql`, over TPC-DS, is a grouping whose keys come back only after 510,000 other rows, so that a worker's
table is always full before anything repeats. Pass this folder as `QUERIES` to time it.
`sums_by_order.sql`, over TPC-H, groups by a column that the table is sorted by; `sums_by_line.sql` and `sums_by_supplier.sql` add a second, unsorted key.
`items_by_day.sql` and `items_by_customer.sql`, over TPC-DS, have nearly as many groups as rows.

`skewed_mk.py FROM TO` makes a TPC-H lake with a few very common customers and parts out of a plain one, such as
that of `tests/sql-compare/tpch_sf10_mk.py`. TPC data has no such keys of its own.
