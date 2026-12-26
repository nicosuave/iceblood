# Lists, structs, maps, lambdas and correlated subqueries

These scripts compare iceblood with DuckDB 2.0.1, or with what PyIceberg reads. Needs
`pip install -r ../requirements.txt`. `BIN` is an iceblood binary, `SEED` makes a run repeatable, and tables are made in
`$ICEBLOOD_TESTS`, or `iceblood-tests` in the temporary directory. The scripts that read through a store start the simulated one:
build it with `blood build s3sim_app.main --release -o s3sim` and name it in `$S3SIM`. Options after the listed arguments, such as `--memory 1`, go to iceblood where
it says `[options]`. Each prints the queries that differ, and a count at the end,
and ends with an error when more differ than the known ones below.

## Queries

- `lambdas.py BIN N SEED [options]`: random lambdas, list functions and comprehensions, nested and with captures. Reads the tables that `../sql-compare/mk.py` makes.
- `gathers.py BIN N SEED [options]`: random aggregates and windows that put values together (`list`, `string_agg`, `arg_max`, `max(x, n)`). Same tables.
- `grouped.py BIN N SEED [options]`: random queries that take apart the lists a grouping makes, or need them whole: elements, lambdas, UNNEST, joins, beside other aggregates. Same tables.
- `unordered.py BIN N SEED [options]`: random `list` and `string_agg` without an order, over keys that are close together, far apart or uneven, and DISTINCT, joins and grouping over the strings they make. Same tables.
- `grouped_speed.py BIN.. [--memory MB..]`: times `list` and `string_agg` over 28.8 million rows it makes, against DuckDB, with CPU time and peak memory.
- `by_fields.py BIN N SEED [options]`: random queries that group by structs, or want the greatest or least one. Same tables.
- `corr.py BIN N SEED [options]`: random correlated subqueries, up to three levels deep. Needs no tables.
- `inner.py BIN N SEED`: random filters on what is in lists and maps, over files that it makes with several page and row group sizes. Compares the bytes read with those of `--without skip` too, as a skip that never happens gives right answers.
- `ask.py BIN < lists.sql`: queries written by hand, one a line, on slices, lambdas, list aggregates and list functions. 13 of the 225 lines differ, all known: `list(DISTINCT x)` is sorted here and in hash order in DuckDB, `list_distinct` of variants tells `1::INT` from `1::BIGINT` in DuckDB only, and constant errors in a lambda fail even over an empty list. The rest are things one of the two refuses.
- `speed.py BIN LAKE LINEITEM.parquet`: times of queries that build lists, over TPC-H.
- `collated.py BIN SEED N [options]`: texts with a collation inside lists and structs in comparisons, `IN`, joins, groupings, DISTINCT, windows, sorts, extrema, set operations and list functions, against DuckDB. Needs no tables.
- `lits.py BIN [options]`: list, struct and map literals, slices, and their order. Two lines differ, both from how DuckDB prints.
- `made.py BIN SEED N`: random expressions that make texts, lists and structs over several batches, for reading parts of them, groups, joins, DISTINCT, set operations, windows and COPY. Needs no tables.
- `short_lists.py BIN SEED N`: counts, lambdas and list functions over up to 250,000 lists, most of them short, empty or null, some long, also inside structs, against DuckDB. Needs no tables.
- `apart.py BIN SEED N`: random lists and structs put together from columns and each other, then taken apart: fields, elements, UNNEST of up to three lists, lambdas that give or filter structs, groups, joins and text. Needs no tables.
- `ordered.py BIN SEED N`: `list_sort`, `list_distinct`, `list_min`, `list_max`, `list_sum` and comparisons of elements, and `max`, `min` and ORDER BY of lists and structs, on random lists of twelve types, read from files or made in the query. Needs no tables.
- `struct_pages.py BIN SEED N`: random filters, UNNESTs and joins over lists of structs, in files that it makes with small pages and a page index, whose fields have pages that end at different rows. Prints how many queries skipped pages.
- `struct_keys.py BIN SEED N`: GROUP BY, DISTINCT, `count(DISTINCT)`, `max` and `min` of struct columns whose rows and fields can be null, read from files. Needs no tables. `SHOW=1` prints the queries that both refuse.
- `shown.py BIN SEED N [OTHER BIN]`: random lists, maps and structs as text, in order, and the least and greatest. With another build, both must give the same answers. Needs no tables.
- `u.py`, `hand.py BIN`: UNNEST by hand. `u.py` prints DuckDB's answers, `hand.py` compares the same queries. Both use `nf.py`, which makes a small table with a list `l`, a map `m` and a struct `s`. Four differ, all known: two lists in one UNNEST, which DuckDB refuses; `WITH ORDINALITY` without an order; a null in a list, which Python prints as `None`; and `LATERAL (SELECT ...)`, which iceblood does not have.

## Tables

- `nests.py BIN TABLES QUERIES SEED [options]`: random tables of nested columns, and queries on them. `UN` in the environment asks for more of one kind: 1 for UNNEST, 2 for subqueries, 3 for lists that the query makes, and 4 for lambdas over stored lists. `S3=1` reads through a store.
- `nestarrow.py BIN SEED..`: the tables of `nests.py` with those seeds, read through the server and the ADBC driver. Run `nests.py` with them first. `$ICEBLOOD_ADBC` names the driver, built with `blood build pkg/adbc --emit cdylib`.
- `arrowlits.py BIN`: nested literals as Arrow from the server. Run `dflt.py` first.
- `nestdel.py BIN`: nested columns with delete files.
- `evo.py BIN SEED`: nested types whose schema changed between files, against PyIceberg.
- `dflt.py BIN`: default values of columns added later.
- `promo.py BIN`: dates promoted to timestamps.
- `nano.py BIN N SEED`: timestamps in nanoseconds.
- `units.py BIN SEED N`: files whose times are in other units than the table's.
- `reals.py BIN SEED N`: filters on doubles and floats with NaN, infinities, both zeros and nulls.
- `known.py BIN SEED N`: columns with one value in a file, and counts from metadata.
- `nc.py`: which row groups and pages filters on doubles skip, by who wrote the file. Prints them, compares nothing.
- `keydrop.py BIN`: an equality delete by a column that is dropped later, then an expiry with `clean_expired_metadata`. Fails until the expiry keeps the schema that the delete needs.
- `keydel.py BIN SEED TABLES`: random tables whose data and equality deletes come in turns, against DuckDB over the rows that are left.
- `key_deletes.py NAME=BIN..`: repeated queries of tables with keys deleted by equality, which it makes. Runs over the store that `tests/remote/up.sh` starts.
- `many_files.py NAME=BIN..`: a table of 20,000 files and 2,000 equality delete files, with bounds of 300 columns, of which one day is read, and one of 4,000 files in a single day that differ in the bounds of a filter. The time goes to metadata and planning. Runs over the store that `tests/remote/up.sh` starts.
- `upserts.py NAME=BIN..`: repeated queries of tables that an upserting writer fills, 10,000 data files and as many equality deletes, and of tables whose deletes hit nearly no row, and the first query after a commit. Makes them too, for the same store.
- `few_groups.py NAME=BIN..`: repeated queries of tables with hardly more row groups than workers, which it makes, with the time that workers were idle. Same store; `CORES=0-3` for four cores.
- `fan_out.py NAME=BIN..`: a join that makes many rows of each of few, read from 3 row groups, with 4 and 64 workers. It makes the tables and prints idle time too. Same store.
- `eqwide.py BIN SEED`: equality deletes on wide decimals, over the simulated store.
- `dns.py BIN`: a store that moves to another address while the server runs. It changes `/etc/hosts` for the run, so it needs root; use a container.
- `fx.py`: helpers that write tables with delete files, for `nestdel.py` and `eqwide.py`. `mapio.py` maps `s3://wh` to a folder.
