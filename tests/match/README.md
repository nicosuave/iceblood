# MATCH_RECOGNIZE against DuckDB 2.1 and a plain matcher

```sh
python tests/match/compare.py ./iceblood [seed] [count]
python tests/match/compare.py ./iceblood [seed] [count] cores
python tests/match/compare.py ./iceblood [seed] [count] runs
python tests/match/compare.py ./iceblood [seed] [count] windows
python tests/match/speed.py ./iceblood [word ...]
```

`compare.py` writes random queries: patterns of up to three levels with every quantifier, `PERMUTE`, exclusions and
anchors, conditions over the row, its neighbours and the match so far, all output modes and all ways to skip, on small
tables with nulls. Two others answer them:

- a plain backtracking matcher in the script, written from the standard's rules and as simply as they allow;
- DuckDB, if the Python that runs it has 2.1 or later. That wasn't released in December 2026: install the development
  version in an environment of its own (`pip install --pre duckdb`), as the other scripts compare with 2.0.1. One in 50
  tables then has up to 100,000 rows and is asked with and without the shortcut `parts`.

It ends with 1 if iceblood differs from either. One difference from DuckDB is known and only counted: a repetition
whose round takes no row, as in `(a? | b)*`, ends there, as in Perl and PostgreSQL's patch. DuckDB goes on to `b`.

With `cores` it asks random patterns about one partition of 300,000 rows, on one core and on four. With `runs` it asks about rows that change slowly, with leaps over long runs and without. With `windows` the patterns are in window functions, against the plain matcher only, since DuckDB 2.1 has none.

`speed.py` needs DuckDB 2.1. It times 12 patterns, and a sort alone, over 5 million rows in a Parquet file, and compares
the answers too.
