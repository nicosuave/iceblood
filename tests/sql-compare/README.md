# Queries against DuckDB

Random queries, whole suites and timings. Tables are kept in `$ICEBLOOD_TESTS`, or in `iceblood-tests` in the temporary
directory (`place.py`). The scripts that compare answers end with an error when one differs. `BIN` below is the path of the iceblood binary, and `../requirements.txt` has what to install.

```sh
python3 tests/sql-compare/mk.py
python3 tests/sql-compare/fuzz.py ./iceblood 1 300
```

## Random queries and suites

- `mk.py` makes the lake, `fuzz.py BIN SEED N` compares random queries (`OPTS="--memory 1 --temp DIR"` adds options; without a memory limit huge cross joins can use all RAM). The queries that differ go to fuzz/out<SEED>.txt.
- `q.py BIN` compares queries from stdin, `red.py` shrinks a query that fails, `redd.py` one with a wrong answer.
- `text_mk.py`, `text_cmp.py BIN SEED N`: text filters over sorted and partitioned tables. `parts_cmp.py`: joins, unions and limits over a table with one manifest a partition.
- `deletes_mk.py`, `deletes_cmp.py`: a table with position and equality deletes.
- `repeats.py`: many queries of a session about tables with hundreds of files, compared with DuckDB and with a process for each, for what is kept of manifests.
- `relisted.py BIN SEED N`: a session repeats queries about a table of 600 files and writes to it in between, against DuckDB, for file lists that one statement hands on to the next.
- `many_files_mk.py`: 20,000 files (one is real) to time planning.
- `logs.py BIN`: DuckDB's settings, procedures and views for logs and profiles, and the fields of a profile's JSON.
- `suite_cmp.py BIN QUERIES LAKE PARQUET`, `suite_ab.py QUERIES LAKE BIN_A BIN_B`: TPC-H and TPC-DS answers and times.
- `left_out.py BIN SEED N`: `<>` on whole numbers, dates and decimals, which the scan applies itself, beside ranges, sets and join keys. Makes its own file.
- `passed_bounds.py BIN SEED N`: filters and join keys on columns equal to a window's partition key, `MIN` and `MAX` over joins and unions, and the first groups of a `UNION ALL`, against DuckDB. Makes its own files.
- `sorted_keys.py BIN SEED N`: joins with few and many keys far apart, and sums, extremes and filtered counts by key with nulls that start late, on tables in and out of the key's order. Makes its own files.
- `twin_texts.py BIN SEED N`: `regexp_replace`, `MIN` and `MAX` over texts that often repeat one of the rows before or its host, some of them long, broken over lines or past ASCII. Makes its own file.
- `text_looks.py BIN SEED N`: conditions over several text columns of which one drops nearly all rows, equality, `IN`, prefixes and ranges with texts of the table, counts of a column, and `length`, `strlen`, `=` and `<>` of texts without a dictionary. Makes its own file.
- `patterns_by_row.py BIN SEED N`: `LIKE`, `ILIKE`, `GLOB` and `~ ANY(..)` with constants and with patterns and escape characters from columns.
- `collated_values.py BIN SEED N [stored]`: comparisons, lookups, orders, groups and joins of texts with a collation, alone and inside lists and structs. Makes its own file.
- `declared_types.py BIN SEED N`: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CREATE TABLE AS` and compaction, and queries between them, of a table with columns of every type that Iceberg lacks, alone and nested, against DuckDB. Makes its own tables.
- `every_type.py BIN`: every operator over the smallest and largest value of each type, from a CTE, a Parquet file and a table, against DuckDB. Takes 20 s.
- `computed_prefixes.py BIN SEED N`: prefixes of computed texts, lists of prefixes and ranges of stored ones, and the place of a constant in them, in filters, groups and results; `speed` for `SEED` times five of them on `N` million rows.
- `late_joins.py BIN SEED N`: top-N queries over joins that only add columns, with and without groupings, whose keys are unique, repeat, are null or lack a match, and whose sort keys tie often or never, against DuckDB. On a build of tiny.sh, or on a normal one with `SCALE=60`.
- late_mk.py, late_cmp.py (`BIN SEED N`): top-N queries over joins and groups whose text is read last, with keys that are almost unique.
- leftg.py (`BIN SEED N`): grouped left joins, over the tables of mk.py. Seed 1 has the known difference below.
- anymatch.py (`BIN SEED N`): groups with two or three left joins, one of which has to have a match, over the tables of mk.py. Best on a build of tiny.sh.
- onegroup.py (`BIN SEED N`): one big row group without a page index, in both page formats and without dictionaries. Makes its own table.

- `vs3.py QDIR LAKE BIN [q1,q2]`: iceblood against DuckDB over the simulated S3, both cold: time, requests, bytes. Source simenv.sh first; `S3_DIR` is the folder that s3sim serves. Sets the store to 30 ms.
- `text_speed.py BIN...`: time and memory of filters and totals over functions of 5 million texts, for each binary and DuckDB.
- `abs3.py QDIR LAKE A B [N] [q1,q2]`: two iceblood builds over the simulated S3, and whether their answers are equal.
- `logproxy.py`: proxy on port 9101 in front of the store that logs each request to reqs.txt; run with `AWS_ENDPOINT_URL=http://127.0.0.1:9101`.
- `tl.py BIN LAKE QUERY.sql`: timeline of busy workers and the top functions.
- `tpch_sf10_mk.py`: TPC-H at SF10 as Iceberg tables in lake/h10, a tenth at a time (2 minutes).
- `suite_vs_duckdb.py QUERIES LAKE BIN`: times against DuckDB on the lake's own data files, 4 threads, best of 3, and where we are furthest behind.
- `pair_joins.py ICEBLOOD QUERIES TABLES`: what joins on several keys cost over a set of queries, and how many rows they drop.
- `chained.py BIN SEED N`: random filters that compare columns with each other and with constants, against DuckDB. `chained.py BIN --bytes` shows what two of them read.
- `intervals.py BIN SEED N`: random filters that compute with several columns, with nulls, infinite dates, casts, `CASE`, `NOT`, `OR` and joins, over eight small files under one of six partition specs, against DuckDB. `--errors` shows those that only one of them refuses, mostly overflows that depend on the order of evaluation.
- `regrouped.py BIN SEED N`: aggregates over a table joined to a grouping of itself (TPC-H Q18), with repeated and null keys, against DuckDB and `--without early-groups`.
- `nearly_whole.py BIN SEED N`: groupings under filters that nearly all rows pass, where the rows left out hold keys of their own, numbers that overflow or divide by zero, and nulls, against DuckDB.
- `unique_keys.py BIN SEED N`: groupings by a column with another value in every row, or in all but one or two, over tables sorted by it, mixed or with row groups that enclose others, joined to groupings and other tables, against DuckDB and `--without unique-keys`, and how many grouped nothing.
- `one_scan.py BIN SEED N`: tables joined to a grouping of themselves that leaves one value of a column per key (TPC-H Q21), with repeated and null keys, other filters and other joins, against DuckDB, and how many plans had a scan less than `--without one-scan`.
- `two_exists.py BIN SEED N`: pairs of `EXISTS` and `NOT EXISTS` over one table that differ in their filters (TPC-H Q21), with repeated and null keys, against DuckDB and `--without fuse`.
- `grouping_levels.py BIN SEED N`: a `WITH` query that two to five groupings read, by keys that include each other, are the same or unrelated, against DuckDB, with and without `--without fuse`.
- `early_values.py BIN SEED N`: joins with sums, filters and groups that compute from columns of several tables, against DuckDB, with and without `--without early-values`, and with 4 MB of memory.
- `equal_columns.py BIN SEED N`: three to five tables joined by keys that several of them share, with repeated and null keys, outer, semi and anti joins, reading any of the equal columns, against DuckDB. Run it on a build of tiny.sh too.
- `averages.py BIN SEED N`: averages beside counts, sums and extremes of the same columns in any order, over left joins and beside distinct counts, with filters, nulls, decimals and `HAVING`, against DuckDB. Run it on a build of tiny.sh too.
- `group_totals.py BIN SEED N`: groupings compared with a subquery's total over the same rows, or nearly the same, against DuckDB, with and without `--without fuse`.
- `groups_of_groups.py BIN SEED [N]`: groupings of the many groups of another grouping, which stay in the partitions they were merged in, against DuckDB, also with one worker, with 200 MB of memory and `--without pieces`.
- `groupings_joined.py BIN SEED N [-v]`: two to four groupings or totals of one table joined on keys and aggregates, beside other tables, `EXISTS` and `IN`. Says of a wrong answer whether it is right with `--without fuse`
- `groups_fused.py BIN SEED N`: groupings of a table by the same keys with different filters, joined on the keys or as correlated subqueries, with empty sides, null keys and HAVING, against DuckDB, with and without `--without fuse`.
- `level_types.py BIN SEED N [BIN2..]`: the same over keys and aggregates of many types, with unions, windows and `DISTINCT` as the shared query, readers in scalar subqueries, `IN` and `EXISTS`, and some runs with little memory.
- `few_rows.py BIN SEED N`: joins with a table of up to 90 rows, or a query over one, on `LIKE`, `contains`, ranges, `OR` and computed conditions, and filters of many `LIKE`s, against DuckDB, with and without `--without few-rows`.
- `streamed_left.py BIN SEED N`: `COPY` of a table left joined to a grouping of itself, whose filters are the same, wider or narrower, against DuckDB, with `--without turned` and under a memory limit that the left side exceeds.
- `repeated.py BIN SEED N`: random queries that write the same grouping out twice, or almost, against DuckDB. Needs the tables of mk.py.
- `alike_joins.py BIN SEED N`: random queries with subqueries that join the same files in ways that differ in little, `ASOF` ones included, and filters with `random()` on join keys, against DuckDB.
- `twins.py BIN SEED N`: random queries that compare rows with an aggregate over like rows, against DuckDB. Needs the tables of mk.py. A build of `tiny.sh` looks kept rows up in sets of more than two keys.

- `fulltop.py BIN SEED N`: random full joins and top-N lists by text, against DuckDB.
- `tpcds_sf10_mk.py`: TPC-DS at SF10, in lake/ds10.
- `rounding.py BIN SEED N`: round() of doubles against DuckDB, on and near midpoints. 
- `window_limit.py BIN SEED N`: limit pushdown into windows (`ORDER BY` a partition key `LIMIT n`) under filters of varying selectivity, against DuckDB and `--without window-limit`. Needs a build of tiny.sh to reach the pushdown.
- `plain_keys.py BIN SEED N`: `DISTINCT ON` and windows whose order repeats partition keys, with filters on either copy, against DuckDB. Run it on a build of tiny.sh too.
- `sliding.py BIN SEED N`: window calls over frames that move along with the row, short and long, in one and in many partitions, against DuckDB. Run it on a build of tiny.sh too.
- `unordered_deep.py BIN SEED N`: windows without `ORDER BY` below joins, aggregates, `UNION ALL` and other windows, against DuckDB with the order of the table spelled out.
- `frozen_groups.py BIN SEED N`: grouping by many keys of which few repeat, so that workers freeze their tables and ask Bloom filters, with little memory too, against DuckDB.
- `nearly_sorted.py BIN SEED [ROUNDS]`: `ORDER BY` and windows by integers that are nearly sorted (swapped neighbors, late rows, short stretches in another order, repeats, NULLs), against DuckDB. Such columns are merged from their runs, not sorted, so a run that is missed gives rows out of order.
- `fixed_keys.py BIN SEED [N] [--fused]`: joins of groupings by keys of which some are constants, as in TPC-DS 78, and groupings of one table that become one scan and have more to be equal in than their keys, beside another join, `EXISTS` or `IN`, against DuckDB.
- `toprank.py BIN SEED N`: windows of which only low ranks are kept, against DuckDB. `leaders.py BIN SEED N`: the first row of each partition, where any of those that tie will do. Its tables are small, so run it with a build of tiny.sh.
- `windows.py BIN SEED N`: window calls of all kinds, against DuckDB. For the parallel sort, build with a small SPLIT_ROWS in pkg/exec/sort.blood.
- `branches.py BIN SEED N`: `CASE`, `COALESCE`, `AND`, `OR` and `IN` lists nested in each other, with constant arms and texts of several columns, as results, filters, group keys and inputs of aggregates by few groups, and `DISTINCT` aggregates and extrema over frames with `EXCLUDE`, against DuckDB.
- `frames.py BIN SEED N`: quantiles, `mode`, `DISTINCT` lists and other aggregates over random `ROWS`, `RANGE` and `GROUPS` frames, with constant offsets, offsets from columns, `EXCLUDE` and `FILTER`, against DuckDB. `mode` is checked against the frame's list, as DuckDB doesn't settle ties. Run it on a build of tiny.sh too.
- `laid_windows.py BIN SEED N`: windows over narrow rows that an earlier window has put in order, whose own partitions and orders can or cannot use that, against DuckDB.
- `stacked_windows.py BIN SEED N`: chains of windows over wide rows that read few of the columns, with memory limits and `COPY`, against DuckDB and `--without narrow-windows`. Run it on a build of tiny.sh too. `stacked_windows_speed.py BIN [MEMORY_MB [ROWS]]` times three of them where the rows spill.
- `window_keys.py BIN SEED N`: windows joined to a few keys of their partitions, by joins, `IN` and `IS NOT DISTINCT FROM`, against DuckDB and `--without keys`. Run it on a build of tiny.sh too.
- `unused_joins.py BIN SEED N`: left joins whose columns nothing reads, over inputs that are unique on the join key or not, and `DISTINCT` over both, against DuckDB.
- `unread_values.py BIN SEED N`: counts of columns with and without nulls, also under outer joins, and `NOT LIKE` and `contains` over columns that nothing else reads, over Parquet files with and without dictionaries, against DuckDB.
- `whole_quantiles.py BIN SEED N`: medians and quantiles over all rows, of sorted, skewed, repeated and missing values.
- `counted_quantiles.py BIN SEED N`: medians and quantiles by group, of columns with few and many values, beside other aggregates and in `HAVING`, with and without `--without gather`.
- `quantile_digits.py BIN SEED N`: `quantile_cont`, `median` and `mad` over many equal values, by groups, over all rows and over windows, which must equal DuckDB's to the last bit.
- `near_shares.py BIN SEED N`: `approx_quantile`, which is exact by group, against its definition written out in DuckDB.
- `wholes.py BIN SEED N`: totals over whole partitions below DISTINCT and groupings, against DuckDB. Says how many were computed as groupings.
- `small_steps.py BIN SEED N`: chains of three to nine CTEs over at most 40 rows, with expressions of eight types, `NULL` constants, `TRY`, groupings, windows and joins at each step. Pipelines hand their registers on and must not see what the last one left there.
- `recursion.py BIN SEED N`: recursive queries of up to 150 small steps, over numbers, texts, nulls, joins and aggregates.
- `joined_totals.py BIN SEED N`: rows with totals over their whole partitions, below filters, joins, unions and more windows, against DuckDB. Says for how many the totals were joined to a second scan.
- `late_texts.py BIN SEED N`: joins on a nearly unique number and a text, and joins that compare texts of both sides in other ways, against DuckDB. Says how many compared the text only once the number had found the row.

## Large-data paths on small tables

- `tiny.sh OUT`: builds iceblood as OUT from the working tree with tiny size limits, so that split merges, parallel sorts and packed keys run on the small random tables.
- `chains.py BIN SEED N`: chains of two to five steps that multiply rows (joins of every kind by `<`, `BETWEEN` and few keys, ASOF, cross joins, `unnest`) mixed with `EXISTS`, SEMI and ANTI joins. Many make over a million pairs per batch, which workers share. `SMALL=1` takes tables of a few rows, for a build of tiny.sh or one with even lower limits.
- `joins.py BIN SEED N`: chains of joins of every kind, SEMI, ANTI and NATURAL ones too, with ON and USING.
- `sides_fused.py BIN SEED N`: UNIONs of filters and projections over the same tables, with and without `--without fuse`, and how many scans some have.
- `outer.py BIN SEED N`: trees of outer joins below filters, joins, `IN` and `EXISTS` that reject the nulls of either side, both or neither.
- `best_groups.py BIN SEED N [OPTIONS]`: random `GROUP BY .. ORDER BY aggregate LIMIT n`, against DuckDB. Run it on a build of tiny.sh, and with `--memory 1`.
- `complete_groups.py BIN SEED N [OPTIONS]`: random `GROUP BY .. HAVING` over files whose row groups have keys that touch, overlap, or lie around each other, as workers drop groups before the merge there, against DuckDB.
- `unions.py BIN SEED N`: a WITH query, often a UNION ALL with a constant for each side, joined to itself by numbers and texts.
- `ordered_unions.py BIN SEED N`: `ORDER BY .. LIMIT` over `UNION ALL`, of tables split by the key or overlapping, against DuckDB and `--without bar`.
- `sides.py BIN SEED N`: aggregates that can be computed at the same time, with and without `--without together`: sides of a UNION ALL, joined and outer-joined aggregates, scalar subqueries, and joins without an aggregate below UNION ALL. Needs the tables of mk.py.
- `steps_mk.py BUCKET QUERIES`: 30M rows in six fact tables partitioned by day, in a bucket of s3sim, and twelve queries with independent aggregates over them.
- `latest_mk.py BUCKET QUERIES`: two event tables in a bucket of s3sim, and queries for the latest of two timestamps of each.
- `latest_deletes_mk.py ICEBLOOD BUCKET QUERIES`: three event tables with deletion vectors in a bucket of s3sim, and queries for the latest row of each, below UNION ALL.
- `empties.py BIN SEED N`: nested queries with relations that are empty by definition (`LIMIT 0`, `WHERE false`) under joins, set operations, grouping sets, CTEs, recursion and subqueries, with and without `--without empty`. Needs the tables of mk.py.
- `range_joins.py BIN SEED N`: inequality joins between a clustered table and a small one whose bounds are columns, expressions, constants or aggregates, with every kind of join, and how many files they open.
- `scanned_once.py BIN SEED N`: queries that read a table of 1.2 million rows two to four times with equal filters or filters that imply each other, in joins, windows, groupings, `EXISTS` and scalar subqueries, with and without `--without share`, and how many share a scan
- `pivots.py BIN SEED N [-v]`: random `PIVOT` and `UNPIVOT`, as statements and in `FROM`, with several `ON` columns, `IN` lists, aliases, `GROUP BY` and nulls, also prepared, with the names of the columns, against DuckDB
- `columns.py BIN SEED N [-v]`: `COLUMNS` by pattern, list, lambda and star, in expressions, aggregates, windows and every clause, as `*COLUMNS(..)` and with `EXCLUDE`, `REPLACE`, `RENAME` and aliases that take from the name, with column names and order, against DuckDB
- `clauses.py BIN SEED N [-v]`: the clauses of one `SELECT` against each other: `GROUP BY` of positions, aliases, `ALL`, constants and grouping sets, `HAVING` and `QUALIFY` of aliases, `DISTINCT ON`, `ORDER BY`, with expressions that fold to a constant and inputs without rows, with column names and order, against DuckDB
- `prepared.py BIN SEED N [-v]`: random prepared statements with `?`, `$1` and `$name` in every clause, each executed with several lists of values of other types and nulls, with the names of the columns, against DuckDB
- `scopes.py BIN SEED N [-v]`: what names mean in random queries of tables, aliases and `WITH` queries that hide one another: stars with `EXCLUDE`, `REPLACE` and `RENAME` over `USING`, `ORDER BY` of nested set operations, repeated aliases, correlated subqueries, `LATERAL`, `PIVOT` and `UNPIVOT`, and the same over views, temporary tables and macros. `-v` prints the queries that only DuckDB refuses
- `equal_names.py BIN SEED N [-v]`: which of several equal names a clause takes. Three names stand for columns, aliases, columns of an outer query, fields of structs and what `* RENAME`, `* REPLACE` and `COLUMNS(..) AS` make, in every clause. All values differ, so that another column gives another answer. 6,000 queries take 20 seconds
- `far_join_keys.py BIN SEED N`: joins, `IN`, SEMI and ANTI joins with a few `BIGINT` keys at the ends of the type, past 2^53 and around 0, where neighboring keys are the same double
- `bignum.py BIN SEED N [-v]`: arithmetic, comparisons, joins, groupings, set operations, windows and casts of `BIGNUM`, around the ends of the integer types and up to 2^2040
- `deleted_limits.py BIN SEED N [ROWS] [MEMORY]`: Iceberg tables of several files with deleted rows and nearly sorted columns: `LIMIT` that takes row
  counts from metadata, sorts, windows, `arg_min` below groupings, joins on several keys
- `id_keys.py BIN SEED N [ROWS] [-v]`: tables keyed by short texts, UUIDs and UUIDs as text in every clause that reads a key: all kinds of joins, `IN`, `EXISTS`, functions and casts, groupings, windows, set operations and `ORDER BY`. `word_joins.py` has more ways to store such keys
- `same_build_sides.py BIN SEED N`: queries whose branches, joined groupings and scalar subqueries filter with the same or nearly the same `IN`, `NOT IN` and `EXISTS` subqueries over nullable keys, with and without `--without share`, and how many ran one once
- `kept_tables.py BIN SEED N`: groupings that join different fact tables to the same small tables, some of them filtered or only filters themselves, joined to each other or in a `UNION ALL`, with and without `--without share`, and how often a join read a small table from memory
- `computed_keys.py BIN SEED N`: joins and correlated subqueries whose keys one side computes (casts to text and back, arithmetic), with large, small and empty outer sides, with and without `--without keys`, and how many rows they read.
- `shared_keys.py BIN SEED N`: joins, `EXISTS` and correlated subqueries that read one grouping two or three times by different keys, as a CTE or repeated, against DuckDB, with and without `--without split-unions`, and how many groups are made for a few outer rows
- `key_sets.py BIN SEED N [BIN2..]`: random joins, `IN` and `EXISTS`, several on one column, whose keys filter the scan of a large Parquet table as bitmaps, lists or Bloom filters, also through CTEs, unions, groupings and recursive queries, with and without `--memory 600`, against DuckDB. It makes its own tables; 300 queries take about 20 s.
- `some_groups.py BIN SEED N`: `GROUP BY` and `DISTINCT` with a limit and no order over 1.5 million rows, joined to small tables or not: every row must be one of DuckDB's groups, none twice
- `first_joined.py BIN SEED N`: `GROUP BY` with `ORDER BY` a key of a small table and a limit, over inner and outer joins that leave some keys without rows, against DuckDB. It prints how many were answered from the first keys, and how many had too few groups there.
- `leading_keys.py BIN SEED N`: the same with keys of the big table, sorted, clustered or scattered, numbers, texts and dates with nulls, over inner, left, semi, anti, right and full joins, with 1 to 4 workers. It prints how many had a running bound.
- `sorted_files.py BIN SEED N`: random `ORDER BY` and `LIMIT` over files sorted by one or two keys of twelve types, forwards and backwards, with nulls, NaN, deleted rows and at times a declared order that the rows don't have, as plain files and as an Iceberg table. It fails too when hardly any query leaves out the sort.
- `late_limits.py BIN SEED N`: `LIMIT` without an order over files and row groups of which some hold only rows that pass and others few, with 25 kinds of filters and deleted rows.
- `outer_subqueries.py BIN SEED N`: scalar, `EXISTS`, `IN`, `ANY` and `ALL` subqueries in the conditions of all joins, correlated with either side, both or neither, and above such joins, under lateral joins and in recursive CTEs, over small tables with NULLs, against DuckDB. 500 queries take 15 seconds.
- `in_values.py BIN SEED N`: `IN` and `NOT IN` over a subquery as a value, in `WHERE`, `CASE` and `FILTER`, with nulls on either side, by one or two columns, correlated or not, against DuckDB.
- `in_lists.py BIN [--seed N] [--rounds N]`: `IN` and `NOT IN` over lists that mix number types, dates, moments, quoted texts, nulls and a column, against DuckDB.
- `days_mk.py OUT`: 6M rows over 98 days in three layouts, for timing scans that a small relation of dates bounds.
- `scattered.py BIN SEED N`: joins on keys far apart, such as random numbers, times and texts. A build of `tiny.sh` filters by them with a Bloom filter from 17 keys on.
- `apart.py BIN SEED N`: WITH queries that are nearly a table, each read in several places, with and without `--without apart`.
- `readers_first.py BIN SEED N`: queries below `UNION ALL`, `FULL JOIN` or a limit that each join one CTE's grouping to filtered facts of their own, against DuckDB, with and without `--without split-unions`.
- `matches_first.py BIN SEED N`: a large grouping left joined to two others of which a filter needs a match in one or either, with anti joins, `HAVING`, null and text keys, against DuckDB, and how many looked up matches among ungrouped rows
- `asof.py BIN SEED N`: ASOF joins of every kind over numbers, dates and times. DuckDB 2.0.1 loses rows in some RIGHT and FULL ones and sometimes hangs; the script allows for both.
- `asof_files.py BIN SEED N`: ASOF joins of files of up to 60,000 rows with filters on either side in `WHERE`. RIGHT and FULL ones are compared with an inner join and the rows missing from it, as DuckDB 2.0.1 loses some.
- `filtered_joins.py BIN [SEED [N]]`: conditions on one side, both, the keys or nulls, also with OR, over ASOF, LATERAL and chains of FULL joins with null keys, NaN and infinite order columns, joined and grouped again, against DuckDB.
- `filters_below.py BIN SEED N`: conditions in `WHERE` over `LATERAL` queries and chains of FULL joins, on either side and on the columns that `USING` unites, against DuckDB.
- `chains.py BIN SEED N`: two to four steps in a row that give more rows than they got (joins by `<`, `BETWEEN`, few keys, ASOF, cross joins, `unnest`), and `EXISTS`. The first makes many times the 65,536 pairs after which a join passes them on, so what follows runs before it is done. Six sessions with other numbers of workers, little memory and shortcuts off, against DuckDB. 70 queries take a minute.
- `resumes.py BIN SEED N`: random chains of joins of every kind (keys, NULLs that are equal, inequalities, `OR`, ASOF, cross), `unnest`, `EXISTS`, `IN` and scalar subqueries over tables of 0 to 40 rows, all rows compared. Meant for a build of `resumes.sh OUT LIMIT [ROWS]`, whose joins hand on, share and put aside their pairs after 1 to 3 of them, so that small tables stop and resume every operator within a batch.
- `text_order.py BIN SEED N`: ORDER BY and windows over text with shared starts, zero bytes and nulls.
- `shared_starts.py BIN SEED N`: the same over 400,000 texts that start alike, under a `--memory` that makes them spill, against DuckDB. A query that runs out of memory counts as bad; on a build of tiny.sh a few do, as its small stretches take more room.
- `text_groups.py BIN SEED N`: GROUP BY, DISTINCT and grouping sets on string keys that nearly all differ, repeat far apart or start to repeat, ordered, joined or grouped again.
- `rare_firsts.py BIN SEED N`: `ORDER BY` one or two keys with small limits over filters that few rows pass, with ties, nulls, unions, joins and groupings, against DuckDB.
- `large_limits.py BIN SEED N`: `ORDER BY` one to three keys with limits of 65,000 to 700,000 rows, ties and nulls, over joins and unions.
- `group_lists.py BIN SEED N`: lists, medians and quantiles by group under memory limits that the rows take a good part of.
- `positional.py BIN SEED N`: POSITIONAL joins of tables, ordered queries, WITH queries and lists.
- `asof_speed.py BIN LAKE`: large ASOF and POSITIONAL joins over a TPC-H lake, beside DuckDB.
- `plain_queries.py QDIR LAKE OUT` and `plain_vs_duckdb.py QDIR PLAIN LAKE BIN`: the suites over a lake's Parquet files, named in a WITH, and their times beside DuckDB's.
- `words.py BIN`: every word of DuckDB's grammar in every place where a name may stand. Fails when we read a query that DuckDB refuses, or read it differently.
- `sets.py BIN SEED N`: random chains of INTERSECT, EXCEPT and UNION. `roll.py BIN SEED N`: random ROLLUP, CUBE and GROUPING SETS. `OPTS="--memory 1 --temp DIR"` adds options.
- `one_group.py BIN [SEED [N]]`: `count(DISTINCT)` of integers, `HUGEINT`, `DECIMAL`, UUIDs and texts without `GROUP BY`, with runs of equal values, zeros, empty texts and NULLs, in pages with and without a dictionary.
- `uuid_keys.py BIN [SEED [N]]`: `GROUP BY` UUIDs stored as text or as 16 bytes, also where some texts of the column are none, alone and below joins and groupings, a part under a memory limit. Run it with a build of `tiny.sh` too.
- `filter_pairs.py BIN [OPTION...]`: every pair of 54 filters side by side under a `UNION ALL` and as two subqueries, which may share a scan. 15 s.
- `set_groups.py BIN [SEED [N [OPTION...]]]`: `GROUPING SETS` whose keys together are nearly unique, and groupings of the same rows by different keys under a `UNION ALL` or a join, over 1.2 million rows.
- `unordered_keys.py BIN [SEED [N]]`: `INTERSECT`, `EXCEPT` and joins on two integer keys in random order, and sorts by keys of more than 64 bits with ties, with 1 and 4 workers, repeats and NULLs.
- `sparse_keys.py BIN [SEED [N]]`: semi, anti, mark and inner joins on integer keys that fill a hundredth of their range, with 1 and 4 workers, repeats, NULLs and probed keys outside the range.
- `carried_texts.py BIN SEED [N]`: texts that a join carries along from its build side, some of them repeated, then grouped, sorted, joined or compared above it, against DuckDB, also with one worker and with 64 MB of memory.
- `hashed_joins.py BIN [SEED [N [KEYS]]]`: joins of every kind on keys that take a hash table (sparse 64-bit numbers, `DECIMAL(38, 0)`, doubles, UUIDs, ids as text), one or two of them, with build sides that every worker helps to index. `KEYS` limits them, as in `u,d`.
- `word_joins.py BIN [SEED [N [ROWS]]]`: joins on text columns that scans read as 128-bit numbers: short texts with and without a common prefix, UUIDs as text, few or many other texts between them, from Parquet files in every encoding and Iceberg tables with deletes. With under 65,536 `ROWS` only a build by `tiny.sh` takes this way.
- `uuid_casts.py BIN [SEED [N]]`: texts cast to UUIDs and back, in every spelling that DuckDB takes and some that it doesn't.
- `uuid_tables.py BIN [SEED [N]]`: joins on the UUID columns of Iceberg tables, partitioned by them or not, with deletes, NULLs and rows older than the column.
- `text_joins.py BIN [SEED [N]]`: joins of every kind on text keys that 64-bit numbers stand for, and on UUIDs and longer texts, with keys of another kind on either side, NULLs, repeats and a second key.
- `late_extremes.py BIN [SEED [N]]`: `arg_min`, `arg_max`, `first` and `last` of long texts by group, with FILTER, NULLs, several of them side by side, joins and limits above, and a memory limit. Fails too if fewer than a fifth of the queries read the texts last.
- `large_keys.py BIN [SEED [N]]`: groupings over a join by keys of which some are past 64 bits, on either side, in all rows or only in the last ones.
- `short_texts.py BIN [SEED [N]]`: `count(DISTINCT)` of texts that 64- or 128-bit numbers stand for, with others among them, with FILTERs, over joins and beside other groupings, a part under a memory limit. Run it with a build of `tiny.sh` too.
- `distincts.py BIN SEED N`: `count(DISTINCT)` over numbers and texts and other aggregates of distinct numbers, with few and many groups, over joins and `UNION ALL`, a third under a memory limit. Run it with a build of `tiny.sh` too.
- `heavy_first.py BIN SEED N [TABLES]`: several distinct aggregates by many groups of few rows, after a few groups with very many, so that values are moved to the shared tables and given back. Prints how often they were. With a build of `tiny.sh`, only the tables `ab`.
- `fan_out.py BIN SEED N`: joins that give many rows for each row of a scan, alone and in `UNION ALL`, with texts, wide numbers and nulls that pass the join. With a build of `tiny.sh`, two matches a row are many.

## Speed and shared paths

- `distinct_memory.py BIN...`: time, peak RSS and spilled bytes of two large `count(DISTINCT)` over strings (few groups over a `UNION ALL`, and nearly unique values), beside DuckDB. `LIMITS="0 2000 1000"` are the memory limits in MB.
- `abn.py QDIR LAKE BIN...`: times of several builds, best of 9, taken in turns.
- `cores.py BIN LAKE QDIR`: how many cores each query keeps busy. `profall.sh BIN LAKE QDIR [PERF]`: profiles all queries and adds the time up by function.
- `fuse.py BIN SEED N`: several totals over the same tables that differ in their filters. `texts.py BIN SEED N`: functions of text, dates and numbers. `truths.py BIN SEED N`: AND, OR and NOT with nulls, as filters, in CASE and as values. `argmax.py BIN SEED N`: `arg_min` and `arg_max` by numbers, dates, times and texts. `firstgroups.py BIN SEED N`: the first groups by one of their keys. All against DuckDB, over the tables of mk.py.
- `mark_screen.py BIN SEED N`: late materialization for filters on mark joins (`OR` of `EXISTS` and `IN`) of varying selectivity, against DuckDB and `--without screen`.
- `spilled_groups.py BIN SEED N`: random groupings with every kind of aggregate state under `--memory 1`, against DuckDB. It prints how many spilled.
- `inequality_joins.py BIN SEED N`: random inequality joins of every type, with and without equality keys, against DuckDB. It prints how many probed a sorted build side.
- `few_spans.py BIN SEED N`: joins of at most 17 rows by inequalities, over every ordered type with nulls, NaN and infinities, below `UNNEST` and filters or another such join, and `EXISTS` by `<>`, against DuckDB.
- `text_bars.py BIN SEED N`: ORDER BY text with a LIMIT, `MIN` and `MAX` where many files, row groups and pages start with the same string, and over long URLs with little memory.
- `rows_counted.py BIN SEED N`: aggregates over all rows that nearly all have a `FILTER` or a `CASE`, against DuckDB.
- `lists_apart.py BIN SEED N`: lists and quantiles with a `FILTER` or without beside other aggregates, by up to two keys, against DuckDB. Counts the queries with a scan of their own for the lists.
- `latest.py BIN SEED N`: `max(b.t)`, `arg_max(b.v, (b.t, b.v))` and the like of a join on keys and `b.t <= a.t`, with ties, nulls, filters and aggregates that need all pairs, against DuckDB and `--without latest`. It prints how many ran as a latest join.
- `approx_counts.py BIN SEED N`: `approx_count_distinct` by group with nulls, filters, `ROLLUP`, `HAVING` and small memory, against DuckDB's exact count: equal up to 512 values, within 10% above
- `hashes.py BIN SEED N`: `hash` of one to three columns of 12 types with and without nulls, its remainder and quotient, filtered, grouped, and with MIN and MAX, against DuckDB
- `any_texts.py BIN SEED N`: `any_value` and `first` of strings, with nulls, filters, other aggregates on the same column and results grouped or joined again, against DuckDB where the row taken doesn't matter, else that the group has the value
- `totals.py BIN SEED N`: `SUM`, `AVG` and `COUNT` without `GROUP BY` over whole numbers, decimals and floats in long and short runs, with nulls, extreme values, unsigned types, plain and delta pages, and over an Iceberg table with deleted rows, an added column and one that became wider. Each query also runs with `--without totals`. Makes its own files.
- `far_keys.py BIN SEED N`: quantiles and lists by keys that are few and far apart (days as timestamps, ids, both ends of `BIGINT`, nulls), or one more than are numbered, against DuckDB
- `early_unnest.py BIN SEED N`: groupings over `UNPIVOT` and over rows that a constant list repeats, with `LATERAL`, `VALUES`, series and lists side by side, nulls, equal names, conditions that read the element, casts that fail for rows that a filter drops, and keys of the table, against DuckDB. Errors are compared with `--without early-groups`.
- `early_ranges.py BIN SEED N`: aggregates over joins by ranges that read one table: running and rolling totals over dates, months, hours and numbers by self joins, outer joins and correlated subqueries, with nulls, equalities and conditions beside the ranges, keys of both tables, filters and `HAVING`, against DuckDB. It prints how many group a table before the join.
- `early_distinct.py BIN SEED N`: joins of tables with about a million rows, most of them repeated, under aggregates that ignore repeats and some that don't: self joins by user and day, outer, semi and anti joins, ranges beside the keys, filters, against DuckDB. It prints how many take repeated rows once. 90 queries take 3 minutes.
- `first_rows.py BIN SEED N`: the first rows of each partition by `row_number`, `rank`, `QUALIFY`, `DISTINCT ON` and `LATERAL`, through subqueries that rename columns or compute them, with nulls and filters, against DuckDB.
- `lateral_limits.py BIN SEED N`: `LATERAL` and scalar subqueries with `ORDER BY .. LIMIT`, tied to the outer row by one or two keys of different types, by ranges and expressions, with nulls and `OFFSET`, against DuckDB.
- `linear_sums.py BIN SEED N`: sums of `x + 1`, `3 - 2 * x` and the like in one grouping, near the limits of their types, against DuckDB. Errors are compared with `--without linear-sums`.
- `unread_keys.py BIN SEED N`: `GROUP BY` and `DISTINCT` over text keys that the query doesn't show, or only in part, with few or nearly unique texts, `HAVING`, joins, windows and little memory, against DuckDB.
- `batches.py BIN SEED N`: what runs a batch at a time or rules out row groups by computed bounds: pairs of text columns compared in joins and filters, `date_trunc` and `date_diff` by every unit, and keys and `MIN`/`MAX` bounds of other tables as filters, against DuckDB.
- `determined.py BIN SEED N`: GROUP BY, window and ORDER BY keys that are constant, equal to or determined by others, through filters, joins, set operations and windows, over sorted files, in order where the query has one.
- `fewer_keys.py BIN SEED N`: group keys computed from other keys, constants and repeats, against DuckDB and `--without fewer-keys`, errors included.
- `made_texts.py BIN SEED N`: `GROUP BY` of texts made from one to five columns, beside other keys, with counts, sums, averages and extremes, below `HAVING`, `LIMIT`, joins and unions, against DuckDB. Says for how many the columns were grouped first.
- `called_texts.py BIN SEED N`: results of text functions of one column as group, join and `DISTINCT` keys, over plain and dictionary pages, with NULLs, empty results and results longer than 64 KB, against DuckDB.
- `many_texts.py BIN`: groupings, distinct counts and joins of 3M rows by over a million texts, with and without little memory, against DuckDB.
- `made_extremes.py BIN SEED N`: `MIN`, `MAX`, `ARG_MIN` and `ARG_MAX` of texts that functions make, beside counts, lists and groups of the same texts. Run it on a build of tiny.sh too.
- `file_totals.py BIN SEED N`: `COUNT`, `MIN` and `MAX` over whole folders of plain files, with nulls, empty files and missing columns, and filters, orders and joins on unsigned columns, against DuckDB.
- `gaps.py BIN SEED N`: intervals between moments: gaps by `LAG`, spans of groups, their least and greatest, order, groups and comparisons.
- `huge_partitions.py BIN SEED N`: random windows whose partitions are larger than `--memory`, without `PARTITION BY`, with few partitions or with one that has most rows, against DuckDB. Run it on a build of tiny.sh too.
- `window_carries.py BIN SEED N [MEMORY_MB]`: the same for calls that need rows of the ranges before: `ROWS` and `RANGE` frames, `lag` and `lead` of any distance and type, growing `min`, `max`, `first_value` and `last_value`. Says how many queries carried rows between ranges.
- `window_calls.py BIN SEED N`: window calls with an `ORDER BY`, `DISTINCT`, `IGNORE NULLS` or `FILTER` of their own, offsets, counts and defaults from columns, and frames over keys of all types, against DuckDB.
- `month_frames.py BIN SEED N`: calls over `RANGE` frames with offsets in months over timestamps, whose ends may go back from row to row, against DuckDB.
- `join_forms.py BIN SEED N`: joins by every spelling, against DuckDB: `JOIN BY`, `USING`, `NATURAL`, ASOF by every type that sorts, conditions that name an earlier `FROM` item, a text beside a unique number, and subqueries with an `ORDER BY` below a `LIMIT` or `row_number()`.
- `wide_sides.py BIN SEED N`: joins, `IN`, `EXISTS`, windows, set operations, groupings and functions where one side has numbers past 64 bits with small low words and the other doesn't, against DuckDB. A register or column is only read in two words if it says that it is wide.
- `json_values.py BIN`: `json_transform` and `json_transform_strict` of 40 values into 25 types, as constants and as rows, against DuckDB.
- `hidden_columns.py BIN SEED N`: filters, groupings, joins, windows and set operations by `filename`, `file_row_number`, `_row_id` and `_last_updated_sequence_number` of Iceberg tables after random writes, against DuckDB tables that hold a copy of them as ordinary columns.
- `lookups.py BIN SEED N`: `list_contains`, `list_position`, `list_has_any`, `IN`, `= ANY`, map subscripts and `map_contains` with values of another type than the elements or keys: fractions among whole numbers, DOUBLE among FLOATs, numbers past the elements' range, times among dates. Needs no tables.
- `unordered_windows.py BIN SEED N`: windows without an `ORDER BY` over Iceberg tables of several inserts and deletes, Parquet and CSV files, against DuckDB with the order of the rows written out.
- `ordered_below.py BIN SEED N`: aggregates with and without an order of their own, groupings, windows, `UNNEST`, `DISTINCT`, `PIVOT` and subqueries over a subquery or CTE that ends in `ORDER BY`, with or without `LIMIT`, against DuckDB.
- `having.py BIN SEED N`: `HAVING` and outer filters over distinct counts, and groupings by sums that may be NaN, over up to 400,000 rows, against DuckDB. Counts of distinct texts are split by how the texts are stored, so no limit may be asked of a part.
- `having_floors.py BIN SEED N`: `GROUP BY` one to three keys with a floor in `HAVING` for a count or a sum, taken from the quantiles of its values, over even, skewed and clustered groups in files of up to 1.5M rows, against DuckDB. The merge drops groups early only for some floors, and both ways have to agree.
- `aggregate_types.py BIN SEED N [--refused]`: random aggregates over columns of 37 types with edge values, with `DISTINCT`, `FILTER` and `ORDER BY`, over groups, grouping sets and frames, against DuckDB. With `--refused` it prints what only iceblood refuses. Known noise: `avg` of intervals, to which DuckDB adds up to a few microseconds, and groups by `entropy`, whose last digits depend on the order of the values.
- `set_shapes.py BIN SEED N [--refused] [--times T]`: random `GROUPING SETS`, `ROLLUP`, `CUBE` and products of them over files with many row groups and over Iceberg tables with deleted and updated rows, by sorted, clustered and scattered keys, with `HAVING`, `FILTER`, ordered and `DISTINCT` aggregates, and joins, unions, windows, top-N, `PIVOT` and aggregates over the groups, against DuckDB. `--times 20` takes 1.2 million rows.
- `few_valid.py BIN SEED N`: random aggregates that take few, most or none of the rows, by `FILTER`, `CASE` or nulls, of all numeric types with their edge values, over no to many groups, against DuckDB.
- `text_extremes.py BIN SEED N`: random `MIN` and `MAX` of strings, and `arg_min` and the like by numbers, strings and structs of up to five fields, with and without groups, filters, joins and unions, against DuckDB.
- `text_pairs.py BIN SEED N`: comparisons of two text columns in filters, results and the conditions of joins, with nulls and empty strings, against DuckDB.
- `ranked_texts.py BIN SEED N`: random windows over joins and unions with texts that nearly all differ, which are then grouped, joined, compared or ranked again, against DuckDB.
- `in_nulls.py BIN SEED N [WORKERS]`: random `IN` and `NOT IN` over queries, in `WHERE` and as values, of one to four columns with nulls on both sides, correlated or not, with empty groups and groups of only nulls, against DuckDB.
- `by_several.py BIN SEED N`: random `arg_min`, `arg_max`, `first` and `last` by one to seven values of any type, of values and of structs of up to eight fields, with filters, groups, `ROLLUP`, joins, unions and little memory, against DuckDB.
- `witness.py BIN SEED N`: random joins that only ask whether a match exists (`EXISTS`, `IN`, `ANY`, `ALL`, `SEMI`, `ANTI`, `LEFT JOIN .. IS NULL`, negated and as values) with residual conditions. Run it on a build of `tiny.sh` too. Some join near-unique texts by `<>` for each pair instead.
- `kept_sides.py BIN SEED N`: random `ORDER BY .. LIMIT` over left joins and others, against DuckDB. It fails too when few plans have the rewrite.
- `turned.py BIN SEED N`: random left and right joins of a small side with a larger one, on keys, ranges and `OR`, below and above other joins, aggregates, windows and limits, against DuckDB. It fails too when hardly any plan builds the kept side.
- `listed_once.py BIN SEED N`: `list` and `string_agg` of different values, with filters and orders, beside other aggregates, against DuckDB. It fails too when hardly any plan groups by the values first.
- `dimensions.py BIN SEED N`: random joins of a table with two to five small ones in Parquet files, inner, left, semi and anti (`NOT IN` over NULLs too), some of them tied to each other, against DuckDB. It fails too when fewer than a fifth of the plans read small inputs together.
- `planning.py BIN [ROUNDS]`: 15 kinds of statement (scans in a `UNION ALL`, joins, CTEs, subqueries, columns, conditions, `IN` values) over 330 small files, each at one size and at four times that. It fails when the larger one takes over eight times as long, or for rows other than DuckDB's.
- `either_keys.py BIN SEED N`: random joins of every type on an `OR` of equalities, over keys of six types with nulls, some of grouped rows, against DuckDB. It fails too when hardly any join takes the new way. Run it on a build of `tiny.sh` too.
- `mixed.py BIN SEED N [BIN2..]`: random queries that mix join conditions (`=`, `IS NOT DISTINCT FROM`, `OR`, ranges), `ANY`/`ALL`/`IN`/`EXISTS`, `count(DISTINCT)`, `ROLLUP`, windows, `LIMIT`s, quantiles and set operations over tables with position deletes, deletion vectors and equality deletes, against DuckDB. `ORDER BY` results are compared in order, and one local query in five is written by `COPY` to Parquet, which DuckDB reads back, or into a table that may be partitioned and sorted. `mixed_mk.py ICEBLOOD` makes the tables. Each query draws its workers and `--memory`; with `S3SIM` set to a build of `s3sim_app.main` half of them read a store that is slow, stalls and fails requests. Queries over 60 s count as hung. Give a build of `tiny.sh` as one of the binaries. 1,500 queries take about 6 minutes on 4 cores: run them on a PR that touches joins, grouping, sorting or spilling.
- `stored_nulls.py BIN SEED N [BIN2..]`: random expressions over nullable columns, computed below outer joins, `DISTINCT`, groupings, sorts, windows and `LIMIT`, against DuckDB. A null's value has to be 0 in every batch; a kernel that leaves something else there gives a value for the null once its row is stored. `tiny.sh` builds check that after every instruction, in every other script here as well. 400 queries take about 15 s.
- `aggregate_pairs.py BIN SEED N`: every ordered pair of about 50 aggregates of one table as two scalar subqueries (values, lengths in characters and bytes, parts of lists, structs, maps and JSON, distinct counts), then N random sets of groupings by different keys under `UNION ALL` or a full join, against DuckDB. Pipelines that share a scan (`pkg/exec/crew.blood`) must each get every column as they read it. 20 seconds. `TABLE=2` or `3` reads an Iceberg table of that format after `DELETE`s and an `UPDATE` instead of a file.
- `switches.py BIN SEED N`: random queries over 2 million rows whose columns are nearly unique with some values that come back, turn from few to new values or back halfway, are skewed, sorted for a while, or change every stretch, against DuckDB. Operators switch strategies by such ratios and by row counts that small tables never reach, so run it on a normal build. 50 queries take about 90 s.
- `zeros.py BIN [BIN2..]`: comparisons, joins, groupings, sets, windows and list functions over zeros of both signs and NaNs inside the lists, structs and maps of a Parquet file that DuckDB writes, against DuckDB.
- `odd_ids.py SEED N BIN [BIN2..]`: random groupings, `DISTINCT`, rollups, joins, set operations and windows over text columns whose bounds in every file are UUIDs, while a file, a row group or single rows have upper case, no hyphens, cut or longer texts or nulls, against DuckDB. It checks everything that infers UUIDs from statistics. Some queries run with little memory.
- `filtered_keys.py BIN SEED N`: `GROUP BY` and `DISTINCT` over computed texts that the filter reads too, from up to a million rows in which texts come in runs, come back later or are new, with 1 to 4 workers. It checks that a worker's tables of groups are merged whichever way they end.
- `strays.py BIN SEED N [BIN2..]`: random queries that compute texts from 1 or 2 million rows, most of which a filter or join then drops, with `--memory` from 100 to 800, against DuckDB. It checks the renumbering of computed strings and rows encoded at the end of a step. 30 queries take about 60 s.
- `edge_keys.py BIN SEED N`: joins, `IN`, `NOT IN` and `EXISTS` on keys far from 0, on Iceberg tables and Parquet files: `BIGINT` near its ends and past 2^53,
  snowflake IDs, moments, `DECIMAL` and `HUGEINT`, with 1 to 70,000 built keys that fill their range or almost do.
- `key_shapes.py BIN SEED N`: joins whose build sides are unique, repeat keys a little or a lot, or have keys of two columns or 128 bits, with NULLs: all kinds, `ASOF`, ranges, `EXISTS`, `IN` and `NOT IN` as filters and as values, and the first groups by key above joins, against DuckDB, with one to four workers and little memory. 250 queries take 30 s.
- `stacked_frames.py BIN SEED N`: windows over the results of windows with `RANGE` frames of numbers, dates, timestamps and decimals, `GROUPS` and `ROWS` frames, `EXCLUDE`, `DISTINCT`, `FILTER` and `IGNORE NULLS`, nulls at either end, ties, NaN and descending keys, against DuckDB, half of them with 2 to 40 MB of `--memory`. 60 queries take 1 to 3 minutes.
- `layouts.py BIN SEED ROUNDS [LAYOUT]`: the same rows in ten layouts, which have to give DuckDB's answers: files of pyarrow, Polars and DuckDB with every encoding, dictionaries that overflow, small pages, cut or missing statistics, local and by HTTP ranges, and Iceberg tables that got the rows by inserts, deletes, updates, `MERGE`, `add_files`, column changes with defaults, partitions that change, sort orders, text indexes, compaction beside another writer, two writers at once and files listed twice, some with ORC and Avro files; types up to the ends of timestamps, nanoseconds, `VARIANT` and `GEOMETRY`. 60 queries for each table, two seconds a round. Run it on a build of tiny.sh too.
- `odd_footers.py BIN SEED N`: totals, bounds, filters and top rows of Parquet files whose footers it rewrites: without statistics, null counts, one of the bounds, page indexes or column orders, with bounds that are only near and marked so, or under their older names. DuckDB reads the files as they were. Then files are cut short, which must be an error. 700 queries take a minute.
- `memory_random.py BIN SEED N`: results of 1 to 35 columns that are collected, sorted, joined, grouped into lists and windowed with 2 to 16 workers and 1 to 1,500 MB of `--memory`, against DuckDB. 70 queries take 1 to 2 minutes.
- `json_lists.py BIN SEED N`: random casts of JSON at a path to lists and structs, on their own, beside other paths, through `UNNEST` and in groupings, over documents with escapes, blanks, nulls, wrong types and equal keys, and over text that isn't JSON, against DuckDB.
- `outer_values.py BIN SEED N`: `min(x, n)`, `max(x, n)` and `list(DISTINCT x)` by group over rising, falling and shuffled values up to the ends of 64 bits, infinities, NaN and nulls, with `FILTER`, `HAVING`, `ROLLUP` and joins, against DuckDB. 100 queries take a minute.
- `outer_rows.py BIN SEED N`: `arg_min(x, y, n)`, `arg_max(x, y, n)`, `list(x ORDER BY y)[1:n]`, several in different orders, and `row_number()` or `rank()` up to `n`, over 2 million rows in and against the order asked for, with nulls, `FILTER` and partitions of few values, against DuckDB. 100 queries take 90 seconds.
- `struct_fields.py BIN SEED N`: `count(DISTINCT s)`, `GROUP BY s`, `max(s)` and `min(s)` of structs and rows with integers of every width, floats, decimals, timestamps and texts, made by the query or stored, with nulls, `FILTER` and other aggregates, against DuckDB. 200 queries take 20 seconds.
- `kept_values.py BIN SEED N`: random quantiles, medians, `mad`, `max(x, n)` and `min(x, n)` by one to three keys beside other aggregates, with nulls, filters, `HAVING`, joins and memory limits, against DuckDB. 150 queries take 10 seconds.
- `counted_values.py BIN SEED N`: `mode`, `entropy` and `histogram` of one to four columns in one query, by group and over all rows, beside counts, sums, averages and extremes, against DuckDB. 150 queries take 15 seconds.
- `kinds_apart.py BIN SEED N`: statistics from counts, quantiles, distinct lists and distinct aggregates in one query, by group and over all rows, with nulls, `FILTER`, `HAVING`, grouping sets, windows and joins over them, against DuckDB. 200 queries take 40 seconds.
- `wide_limits.py BIN SEED N`: `ORDER BY` with a `LIMIT` by `UBIGINT`, `HUGEINT`, `UUID` and long decimals and by hashes, with nulls, ties and further keys, against DuckDB. 100 queries take 15 seconds.
- `firsts.py BIN SEED N [BIN2..]`: random queries for the first rows of 70,000 to 1.5 million partitions, by `rank`, `dense_rank` and `row_number`, and for the first groups of as many, by one or several aggregates with `HAVING` and `OFFSET`, against DuckDB. Some keys are in half of the rows while most are rare, and order keys have ties, NaN, infinities and nulls. `GROUPS=1` asks only for groups. Run it on a normal build: on one of `tiny.sh` a query takes 10 s. 100 queries take about 60 s.
- `either_speed.py BIN`: times left joins on an `OR` of equalities with different left keys, 4 million rows against 2 to 100,000, with and without the rewrite and in DuckDB (which takes minutes for the last).
- `settings.py BIN SEED ROUNDS [BIN2]`: random queries over random tables, on disk and in the store of apps/s3sim (`S3SIM=its binary`), under many settings: workers, memory, caches, fetch buffers, `--without`. iceblood is compared with itself, so row patterns, text and vector search, triggers, `table_changes` and time travel take part. `BIN2` is a build of tiny.sh.
- `sorted_groups.py BIN SEED N`: `GROUP BY` over input sorted by the key or by one of several, with `HAVING`, against DuckDB. Run it on a build of tiny.sh as well, which partitions and merges small tables.
- `shared_groups.py BIN SEED N`: `GROUP BY` a dense whole number whose rows lie far apart, which workers add up in one array (`exec/ledger.blood`), against DuckDB. `shared` counts the queries that did. Run it on a build of tiny.sh as well.
- `wide_order.py BIN SEED N`: windows and `ORDER BY` over numbers past 64 bits and UUIDs, in tables that all workers rank, against DuckDB.
- `ordered_texts.py BIN SEED N`: comparisons, groupings and joins of nearly unique texts and UUIDs that an ordered subquery gives, against DuckDB.
- `pivoted.py BIN SEED N`: conditional aggregates over one column (`CASE`, `FILTER`, `ELSE 0`) computed as a pivot, against DuckDB and `--without pivot`. A build of tiny.sh takes the pivot for every query it applies to.
- `groups.py BIN SEED N`: joins grouped by keys computed from one table, with HAVING of all kinds.
- `stars.py BIN SEED N`: GROUP BY ALL, ORDER BY ALL, and `*` with EXCLUDE, REPLACE and RENAME. Run it and `texts.py` on a build of `tiny.sh` too, or small tables never take the new ways.
- `new_texts.py BIN SEED N`: text columns whose row groups have the same strings, new ones or some of both, against DuckDB, also with one worker and with 4 MB of memory.
- `near_unique.py BIN SEED N`: groups by texts of which nearly all are new and a few repeat an earlier row, up to 4M rows, against DuckDB.
- `seen.py BIN SEED N`: texts made of several columns and of numbers whose values repeat, are all new, or change from one to the other, against DuckDB. Run it on a build of tiny.sh too.
- `real_keys.py BIN SEED N`: `DOUBLE` keys in `GROUP BY`, joins and `DISTINCT`, and casts from `DOUBLE` to integers and decimals, against DuckDB. Run it on a build of tiny.sh too.
- `unnests.py BIN SEED N`: `UNNEST` of lists made from texts and numbers that repeat or are all new, alone, side by side and with ordinality, against DuckDB. Run it on a build of tiny.sh too.
- `extracts.py BIN SEED N`: JSON extractions above joins, `UNION ALL` and groupings, some from malformed documents that a join drops or keeps, against DuckDB and `--without extracts`. Run it on a build of tiny.sh too.
- `events_mk.py OUT`: a wide events table partitioned by hour, in time order and sorted by event. `events_distinct.sql` groups it by event with two `count(distinct)` of strings.
- `events_small_mk.py OUT`: one hour of the events table of `events_mk.py` as 40 files. `events_by_screen.sql` filters it by hour and event, and groups by two JSON fields.
- `lake_mk.py SRC NAME`: a folder of Parquet files as Iceberg tables in lake/NAME. `lake_s3_mk.py SRC NAME`: the same with s3:// paths, in the folder that apps/s3sim serves (`S3_DIR`, else ./s3).
- `simenv.sh`: environment for the simulated S3 on port 9100. Its keys are made up.
- `rest_stub.py LAKE`: the smallest REST catalog that serves a lake, on port 8181.
- `events_day_mk.py OUT`: a wide events table partitioned by day and sorted by event, with the rows of an event in arbitrary or in time order.
- `events_keys_mk.py LAKE [SHARE]`: adds an equality delete file on the text column `event_id` to `day_any` of `events_day_mk.py`, 1.4 million keys by default. Shows what a scan costs per worker.
- `written_keys.py BIN [SEED [N]]`: grouping sets over keys that say the same in other words, and recursive queries that start from no rows with aggregates in the step.
  `events_day.sql` filters it by hour and event, and groups by two JSON fields.

The TPC-H and TPC-DS queries come from DuckDB: `from tpch_queries()` and `from tpcds_queries()`, one file each, after `load tpch`
or `load tpcds`.

## Known differences

- An `avg` of decimals without `GROUP BY` can differ in the last bit. DuckDB 2.0.1 then computes `sum(x)::DOUBLE / count(*)`, which
  rounds twice. With `GROUP BY` it divides once, as iceblood always does.
