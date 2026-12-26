# Checks of SQL functions

These compare iceblood's functions with DuckDB 2.0.1's. They need Python with `duckdb==2.0.1`, `pyarrow` and
`pyiceberg[sql-sqlite]`, and a build of iceblood (`blood build iceblood.main --release -o BINARY`). Everything they make goes
under `iceblood-functions` in the temporary directory.

| Script | What it does |
|---|---|
| `make_tables.py [ROWS]` | Makes the table of random values that the next two read, 300 rows unless told otherwise. Run it first. |
| `compare.py BINARY SEED N [SETS]` | Runs `N` random calls, nested ones included, through both and compares every row, nulls and errors too. `SETS` names files of [`sets/`](sets), such as `text`, `casts`, `dates`, `numbers`, `odds`, `bits` and `lines`. Prints `BAD` with the first row that differs for each kind of call, then a count, and the calls that never worked in either. |
| `aggregates.py BINARY SEED N [big]` | The same for aggregates and windows: random groups, filters, `DISTINCT` and frames. `big` reads the 3 million rows of `speed.py`, which has to have run, so that workers merge their groups, half of the time with 60 MB of memory so that they go to disk. |
| `geometry_nan.py BINARY SEED N` | `&&` of random geometries, `NaN` coordinates and empty ones among them, by row and as a filter over Parquet files and an Iceberg table. Then random GeoJSON texts, some of them broken, cast to `GEOMETRY`. |
| `nested_casts.py BIN SEED N [OLDER]` | `CAST` and `TRY_CAST` between all types, plain and inside lists, structs, maps, `JSON` and `VARIANT`, in several session time zones, compared with DuckDB row by row. With `OLDER`, an earlier build, only what that one had right counts as bad: some casts are known to differ. |
| `nested_text.py BIN SEED N` | Text, JSON, comparisons and aggregates of 23 types, plain and inside lists, structs, maps, unions, `JSON` and `VARIANT`, in sessions with time zones, compared with DuckDB. Left on purpose: digits of decimals in variants, spaces of `JSON[]`, `INT64` as the type of integers in variants, rows as JSON in the session's zone. |
| `every_function.py BIN SEED ROUNDS [REGEX]` | Calls every scalar function, operator, macro and aggregate in DuckDB's own catalog, in every overload, with random arguments of its parameter types, against DuckDB: about 1,900 calls a round, a minute. It needs no list of calls, so no function is left out. Prints one call for each function that differs, crashes or is refused by one engine, then the functions that never worked. |
| `infinite_dates.py BIN SEED N`, `infinite_tables.py BIN` | Infinite dates and timestamps, compared with DuckDB row by row: random expressions over all date and timestamp types and over constants, filters, groupings, sorts and frames over Parquet files, and Iceberg tables partitioned by each transform. |
| `session_zones.py BIN SEED N [--refused]` | Queries under a session time zone, compared with DuckDB row by row: casts, texts, parts, truncation, interval arithmetic, `RANGE` frames, groupings and joins over moments near changes of the clocks |
| `type_edges.py BIN SEED N` | Values at the edges of their types, compared with DuckDB: decimals of up to 38 decimal places that are rounded or cast, `HUGEINT` cast to decimals, `BIGNUM`, both ends of `TIMESTAMP_NS`, `NaN`, `-0.0` and equal intervals inside lists, structs and map keys, and texts that are almost a time. |
| `second_words.py BIN SEED N` | Arithmetic on `HUGEINT`, `UBIGINT` and wide `DECIMAL` columns of which only a few values need more than 64 bits, compared with DuckDB row by row, and grouped, joined and partitioned by with little memory. |
| `variances.py BIN SEED N` | Variances, covariances, correlations and regressions of hundreds of thousands of rows against DuckDB, with few and many groups, nulls and values far from 0. |
| `statistics.py BINARY SEED N` | The same for medians, quantiles, modes, histograms and the like over groups, windows and lists. The approximate ones are compared with exact answers. |
| `quantile_shares.py BIN SEED N` | Quantiles and `WITHIN GROUP` with one share or a list, up and down, by group and over partitions, against DuckDB, with every spelling of a share of 0. A scalar share `-0.0::double` with `DESC` is known to differ. |
| `approximate.py BIN SEED N` | `approx_count_distinct`, `approx_quantile`, `approx_top_k` and `reservoir_quantile` over 1M rows, by group, with filters, joins and little memory, against exact answers: counts and shares within the documented error, top values and their order as they are. |
| `intervals.py BINARY SEED N` | The same for intervals as values: arithmetic, parts and comparing, and tables that group, join, sort and list them. |
| `text_search.py BINARY SEED N` | Random regular expressions, `LIKE` and `ILIKE` over a text column, its lower case and `coalesce` of it, whose literals are searched for first: near misses, letters outside ASCII that fold into it, nulls and dictionaries. |
| `moments.py BINARY SEED ROUNDS` | `STRFTIME`, `STRPTIME` with random formats, and casts between text and dates or timestamps, damaged text too, over 4,000 random values a round. |
| `column_parts.py BINARY SEED ROUNDS` | Rounding of decimals and parts of dates over whole columns, with batches that vector loops take and others with far values, nulls and infinities. |
| `type_pairs.py BINARY [N] [--duckdb]` | 17 operators and functions between values of all 39 types and 22 functions of each, over a row of a table and over constants of a subquery, which have to agree; `--duckdb` also lists DuckDB's other answers. All 26,715 take 90 seconds, every `N`-th of them less. |
| `nested_calls.py BINARY [SEED] [N] [--refused]` | `N` random calls of the functions and operators of lists, maps and structs over elements of 13 types, compared with DuckDB. `--refused` also prints what only one of both refuses. 3,000 take 20 seconds. |
| `remap_struct.py BINARY [SEED] [N]` | `N` random calls of `remap_struct` over structs, lists and maps in each other, compared with DuckDB. 1,000 take 10 seconds. |
| `speed.py BINARY [REGEX] [FILE]` | Times one function at a time over 3 million rows, 4 threads each, best of 3: ours, DuckDB's, and the ratio. Also says when the answers differ. `REGEX` picks expressions, and `FILE` adds more, one a line, such as `statistics.txt`, `intervals.txt` and `moments.txt`. |
| `json_random.py BINARY SEED N [REGEX]` | The same for JSON: random documents, broken ones too, through every JSON function, operator and cast, the aggregates, `json_each` and `json_tree`. It makes its own table. `known` counts the calls where DuckDB is the odd one, listed in `known()` in the script. |
| `json_paths.py BINARY SEED N` | Random queries that look several paths up in one JSON column, which one walk finds together: chains of `->`, conditions, `CASE`, `TRY`, documents from a dictionary and malformed ones. |
| `json_speed.py BINARY [REGEX]` | Times JSON functions over 300,000 documents of about 300 bytes. |
| `json_files.py BINARY SEED N [REGEX]` | Random JSON files, broken and packed ones too, read by `read_json` and its kin with random options: columns, types, values and errors. `known` in it says where DuckDB is the odd one. `KEEP=DIR` keeps the files of calls that differ. |
| `json_files_speed.py BINARY [REGEX]` | Times reading JSON files of 100 to 430 MB, which it makes with DuckDB. |
| `csv_files.py BINARY SEED N [REGEX]` | Random CSV files read by `read_csv` with random options: columns, types, values and errors. About 2 in 100 calls on faulty files still differ, so it exits with 1 when one does. |
| `csv_cases.py` | The CSV files of DuckDB's own tests, with the calls made of them there. Needs a checkout of DuckDB. |
| `csv_files_speed.py BINARY [REGEX]` | Times reading CSV files of 100 to 550 MB. |
| `copy_text.py BINARY [REGEX]` | `COPY .. TO` for CSV and JSON: the files of both, byte for byte. |
| `copy_from.py BINARY` | `COPY .. FROM` for CSV and JSON into a table: the rows of both, or whether it fails. |
| `csv_rejects.py BINARY SEED N` | `read_csv` with `store_rejects` on random faulty files: the rows, and both tables of errors. |
| `misfits.py BINARY SEED N` | `read_csv` and `read_json` on values that don't fit: numbers at the limits of their type, dates and timestamps in other formats, keys with escapes, with and without `ignore_errors`. |
| `json_given_types.py BINARY SEED N` | `read_json` with given types, nested ones too, over values that often don't fit, cast to text and written back as JSON, with and without `ignore_errors`. |
| `given_schema.py BINARY SEED N` | `read_parquet`, `read_csv` and `read_json` with the option `schema`, by field id and by name, over files whose columns differ. |
| `written_types.py BINARY [--seed N] [--files N]` | Whole numbers of every width, `TIMETZ` and `TIME_NS` that `COPY` writes to Parquet, read back by both engines: types, rows, directories, and counts for filters at the types' limits. |
| `csv_copies.py BINARY [--seed N] [--rounds N]` | `COPY FROM` random CSV files, with and without a header, into tables of given types, among them UUID, INTERVAL, ENUM, lists and structs: the same rows as in DuckDB. |
| `hive_folders.py BINARY` | Filters, groups and joins by the keys of random `key=value` directories of Parquet, CSV and JSON files, with escaped, padded, null and mixed values, against DuckDB |
| `hive_joins.py BINARY [--seed N] [--rounds N]` | Joins, windows, groupings, set operations and subqueries by the keys of partitioned Parquet, CSV and JSON files: the same rows as in DuckDB. |
| `mixed_types.py BINARY [--seed N] [--rounds N] [--refused]` | `CASE`, `COALESCE`, `BETWEEN`, operators, lists, joins and set operations over operands of different types: the same rows as in DuckDB. |
| `type_grid.py BINARY [--seed N] [--part I/N] [--only TEXT] [--refused] [--types]` | Every pair of 26 column types and 15 kinds of untyped literals through about 140 operators, functions, set operations, joins and subqueries: value and result type have to be DuckDB's. All 265,000 take 6 minutes on 4 cores with `--part 0/40` to `39/40`. |
| `aggregate_grid.py BINARY [groups or frames] [--rows N] [--memory MB] [--workers N] [--seed N] [--part I/N] [--only TEXT] [--type NAME] [--refused] [--types]` | About 110 aggregates and window functions over 38 column types with NULLs, NaN and infinities, plain and with `DISTINCT`, `FILTER` and `ORDER BY` inside: over all rows, none, few groups, many and nearly unique ones, or over `ROWS`, `RANGE` and `GROUPS` frames with every `EXCLUDE`. The answers have to be DuckDB's but for what `kept` lists. `--part 0/76` to `75/76` go through all; run it also with `--rows 60000 --memory 20`, where groups go to disk, and with `--rows 5000` on a build of `tests/sql-compare/tiny.sh`. |
| `csv_inserts.py BINARY [--seed N] [--rounds N]` | `INSERT INTO .. SELECT` from random CSV files into columns of other types than are found in them, with and without `ignore_errors`: the same rows as in DuckDB. |
| `geojson_files.py BINARY [--seed N] [--files N]` | Random GeoJSON files, some not quite GeoJSON: types, rows, `COPY .. FROM`, and the bytes of `COPY .. TO`, against DuckDB. |
| `parquet_intervals.py BINARY [--seed N] [--files N]` | `INTERVAL` columns, also in lists, structs and maps, through Parquet files in both directions: each engine reads what the other wrote, with filters and groups too. |
| `copy_stats.py BINARY [--seed N] [--files N]` | What `COPY` with `RETURN_STATS` says of files of random nested rows with nulls and NaNs, also in directories: DuckDB says the same, and sizes are those of the files. |
| `copy_options.py BINARY [--seed N] [--files N]` | `COPY` with random limits on row groups, pages and dictionaries, `PARQUET_VERSION`, `ORDER_BY`, `PARTITION_BY`, as Parquet, CSV and JSON: rows, order in each file and the size of row groups, checked by DuckDB. |
| `repeated_names.py BINARY [--seed N] [--files N]` | Parquet files in which columns share a name, or are called like another's field: names, rows, filters and pairs of files. Needs `pyarrow`. |
| `row_order.py BINARY [--seed N] [--rounds N]` | Rows that `LIMIT` and `OFFSET` select and numbers that windows give without `ORDER BY`, over Parquet, CSV and JSON files and tables with several inserts and deletes, with 1 and 4 workers. |
| `exports.py BINARY SEED N` | Random databases, with schemas, types, sequences, nested columns, macros and views, exported by both engines as CSV, Parquet and JSON and imported by both. Counts apart what DuckDB can't import again itself. |
| `copy_text_speed.py BINARY` | Times writing CSV and JSON files of 4 million rows. |
| `catalog_rows.py BINARY` | Writes `pkg/sql/function_rows.blood`, the rows of `duckdb_functions()`, from DuckDB's own table without the functions that iceblood lacks. |
| `list.py BINARY` | Asks iceblood for each of DuckDB's functions and rewrites the names that Tab completion offers, `pkg/engine/function_names.blood`. Run it on main after functions have merged, not in the pull request that adds them. [`tests/docs/functions.py`](../docs/functions.py) then reports those without documentation. |
| `real_tables.py` | Writes the tables of `pkg/reals` and the answers that its tests compare with, worked out in 200 bits. Needs `mpmath`. |
| `accent_tables.py` | Writes the tables of letters and accents of `pkg/exec/accents_table.blood`, from Python 3.13's Unicode 15.1, which is what DuckDB has. |
| `ask.py < FILE` | Prints DuckDB's answer, types or error for each line of expressions. |

A new function gets a line in its set in [`sets/`](sets), and a new family a set of its own: a file with `TEMPLATES`, the calls
by the kind of their result, and `FILLS`, what its own letters stand for. One difference is known: `repeat(null, 2)` has another type.
