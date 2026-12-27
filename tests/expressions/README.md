# Expressions over text, JSON and times

The measurements behind [the research](../../docs/research/expressions-strings-json.md). They need Python with `duckdb==2.0.1` and a build of iceblood. The tables are made on first use in the temporary directory.

| Script | What it does |
|---|---|
| `speed.py BINARY [REGEX]` | Times 60 queries over 1.5 million events, 4 threads each, best of 4: iceblood, DuckDB, and the ratio. About two minutes; `REGEX` picks queries by name. |
| `calls.py BINARY [REGEX]` | Nanoseconds per row of 135 functions and casts over 10 million generated rows whose values mostly differ, 4 threads each: iceblood, DuckDB, and the ratio, worst first. About three minutes. Its table of 1.3 GB stays in the temp folder. |
| `windows.py BINARY [REGEX]` | Milliseconds of 28 window functions with four partitionings and without one over 2 million generated rows, 4 threads each: iceblood, DuckDB, and the ratio, worst first. A minute and a half. Its table stays in the temp folder. |
| `filters.py BINARY [REGEX]` | Milliseconds of 120 filters below `count(*)` and `sum`, over 2 million generated rows, 4 threads each: iceblood, DuckDB, and the ratio, worst first, and `DIFFERS` where the answers do. About a minute. |
| `date_spans.py BINARY [SEED [N]]` | Random comparisons of `date_trunc`, `year` and casts of a `DATE` or `TIMESTAMP` column with constants, against DuckDB, with infinities, years before 1 and after 9999 and the ends of months among the values. |
| `split_items.py BINARY SEED N` | Elements of `string_split` against DuckDB: positions from both ends and past them, and separators that are empty, null or computed. |
| `unrolled.py BINARY SEED N` | Hashes and loops as SQL macros write them, against DuckDB: the lowest 64 bits of UHUGEINT arithmetic, lambdas over lists of a known length, and `array_to_string` of those. |
| `macro_hash.py BINARY [SEED N]` | XXHash64 written as SQL macros: nanoseconds a row for all of it and for its parts, with one worker and four. With a seed, random `HUGEINT` arithmetic, characters by their number and repeated lambdas against DuckDB. |
| `replaced.py BINARY SEED N` | `regexp_replace` with constant patterns and replacements against DuckDB, over pages with and without a dictionary, printed, grouped, filtered and nested. |
| `anchored.py BINARY SEED N` | `regexp_replace`, `regexp_extract` and `regexp_matches` against DuckDB with random patterns that mostly are matched without an automaton, over 3,000 texts like URLs. |
| `long_regex.py BINARY SEED N` | Random patterns with anchors, alternations, classes, trailing `.*` and flags over texts of 0 to 3,000 bytes with line breaks and letters of several bytes: matches, captures, replacements and lists of matches, against DuckDB. 400 take 30 s. |
| `unreached.py BINARY SEED N` | Constants that a cast, an operator or a function refuses, in branches, lambdas, filters and joins that all, some or no rows reach, against DuckDB. |
| `prune.py BINARY [REGEX]` | Row groups that each predicate leaves to read, of 30, and the bytes read for all columns, in both, and `DIFFER` when the counts of rows do. |
| `ranges.py BINARY SEED N` | Random filters and joins on functions of times and texts, near changes of clocks and in several session zones, against DuckDB, over Iceberg tables of small files. Then how many files such filters open. Also needs `pyiceberg[sql-sqlite,pyiceberg-core]`. |
| `json_bytes.py` | Size of a JSON column, of a few of its paths as columns, and as a shredded `VARIANT`. |
| `prototype/run.sh` | Builds and runs the prototype matchers (literals first, bit streams) and the one-pass JSON extraction against `pkg/regex` and `pkg/json`, in a worktree of its own. Needs Blood, and GNU `sed`. |
| `events.py` | Makes the events. |
