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

`pairs_first_speed.py BIN LAKE [OPTIONS...]` times `count(DISTINCT v) GROUP BY k` with and without `pairs-first`, and in DuckDB,
with the peak memory of iceblood's process.

`word_joins_speed.py [BIN...]` times joins of 2.5M by 1.25M rows on short texts and UUIDs, and casts between UUID and text, in several builds and in DuckDB in turns.

`called_texts_speed.py [BIN...]` times `GROUP BY` of `split_part`, `regexp_extract`, `upper` and `reverse` of 10M URLs in several builds and in DuckDB in turns.

`lists_beside_speed.py [BIN...]` times quantiles, medians and lists of 10M rows by group beside other aggregates in several builds and in DuckDB in turns.

`rare_rows_speed.py [BIN...]` times groupings of 10M rows that are joined to the few rows of a range filter on a `DOUBLE`, in several builds and in DuckDB in turns.

`asof_few_speed.py [BIN...]` times ASOF joins of some or all of 10M rows to 2M rows in several builds and in DuckDB in turns.

`filters_below_speed.py [BIN...]` times `LATERAL` queries and FULL joins over 10M rows of which `WHERE` keeps few, in several builds and in DuckDB in turns.

`uuid_texts_speed.py BIN [OPTIONS...]` times `count(DISTINCT id)` and `GROUP BY id` over UUIDs stored as text with and without `id-texts` and `id-keys`, and in DuckDB.

`window_speed.py BIN [--rows N] [--only NAME ...]` times 16 window functions over 10 million rows against DuckDB, half a minute, and compares the results.

`survey.py DATA BIN [NAME...]` times 104 joins, groupings, sorts, windows and set operations over 16 million sales, in a build and in DuckDB. `top_groups_speed.py DATA BIN...` times groupings with a top 10 by an aggregate in several builds. `set_groups_speed.py DATA BIN...` times `GROUPING SETS` and several groupings of the table that `survey.py` leaves in DATA.

`unordered_keys_speed.py BIN...` times `INTERSECT`, `EXCEPT`, joins on two keys in random order and a full sort over 16 million rows, with 4 and 18 workers, in each build and in DuckDB.

`sparse_keys_speed.py BIN...` times a semi join and an inner join of 60 million rows with 5.7 and 13.5 million sparse keys, with 1 and 4 workers, in each build and in DuckDB.

`short_texts_speed.py BIN [OPTIONS...]` times `count(DISTINCT t)`, `GROUP BY t` and joins on `t` for texts of up to 15 bytes, with and without `id-texts` and `id-keys`, and in DuckDB.

`repeated_values_speed.py BIN...` times `count(DISTINCT)` over integers and texts that repeat 5 to 8 times, far apart, without and with 200 groups, with peak RSS, in each build and in DuckDB.

`distinct_texts_speed.py BIN...` times count(DISTINCT text) without GROUP BY, over mostly empty texts in plain and in dictionary pages, repeated and unique texts, in each build and in DuckDB.

`distinct_numbers_speed.py BIN...` times count(DISTINCT) of integers in runs, of repeated integers and of unique UUIDs, in each build and in DuckDB.

`heavy_first_speed.py BIN... [--workers N]` times distinct aggregates of many small groups after a few heavy ones, in each build and in DuckDB.

`stored_results_speed.py BIN...` times `CREATE TEMP TABLE AS` and `COPY` of millions of rows, in each build and in DuckDB, and compares what was stored.

`fan_out_speed.py BIN...` times a join that turns each row of one row group into 200, as a branch of `UNION ALL`, in each build and in DuckDB.

`distinct_merge_speed.py BIN [OTHER_BIN]` times count(distinct) over 20 values a group, one heavy group and ROLLUP, with 4
and 32 workers.

`range_speed.py BIN [RANGES..]` measures inequality joins against DuckDB by build side size: point in range with and
without an equality key, overlap with and without one, ASOF, and nine `TIMESTAMPTZ` ranges over 3.9 million rows.

`text_extremes_speed.py BIN..` measures `MIN` and `MAX` of strings on one thread against DuckDB, for each build given.

`probe_speed.py BIN DIR [OTHER_BIN]` times `LEFT JOIN`, `ASOF JOIN`, `EXISTS` with `OR`, a semi join with many rows a key and `length`
of texts with nulls, for one or two builds and DuckDB.

`exists_speed.py BIN DIR [CASE..]` measures `EXISTS`, `NOT EXISTS`, `IN`, `ANY` and `LEFT JOIN .. IS NULL` with residual conditions
against DuckDB, at 10, 1,000 and 10,000 matches per row and with either side as the build side.

The checks of the answers are in [sql-compare](../sql-compare/README.md). Build with its `tiny.sh` for them:
tables large enough for every core's paths would take too long to compare.

`late_keys.sql`, over TPC-DS, is a grouping whose keys come back only after 510,000 other rows, so that a worker's
table is always full before anything repeats. Pass this folder as `QUERIES` to time it.
`sums_by_order.sql`, over TPC-H, groups by a column that the table is sorted by; `sums_by_line.sql` and `sums_by_supplier.sql` add a second, unsorted key.
`items_by_day.sql` and `items_by_customer.sql`, over TPC-DS, have nearly as many groups as rows.

`skewed_mk.py FROM TO` makes a TPC-H lake with a few very common customers and parts out of a plain one, such as
that of `tests/sql-compare/tpch_sf10_mk.py`. TPC data has no such keys of its own.
