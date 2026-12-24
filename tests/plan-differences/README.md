# Plan differences

`plans.py FOLDER` reads a folder of `.sql` files with one `SELECT` each, gets `EXPLAIN` from iceblood and DuckDB, and prints where
iceblood's plan has a step that DuckDB's hasn't:

| Finding | Meaning |
|---|---|
| `window`, `sort` | a window or sort where DuckDB has only groupings |
| `scan` | a table scanned more often; scans with the same filter count once, since they usually share their rows at run time |
| `filter` | a condition on one table that isn't in its scan, or stays above a window or union |
| `loose join` | a join without equal keys, with the place DuckDB gives it |
| `join` | more joins |
| `collected` | a shared query without a grouping kept whole where DuckDB streams |

With `--all` it also prints findings that are often harmless, marked with `~`. No query runs. The output has no names and no constants of
the queries, so it can be passed on; `--names FILE` maps its numbers to the files, `--saved DIR` keeps the plans themselves.

```sh
python3 plans.py --iceblood "iceblood --init lake.sql" --duckdb-setup duckdb.sql --names names.txt queries/
python3 plans.py --iceblood "iceblood --init lake.sql" --duckdb-setup duckdb.sql --show 7 queries/
```

Limits: iceblood orders joins and picks the side to store while it runs, so those only show in `EXPLAIN ANALYZE`. A finding is a place to
look at, not a proof of a slower query.
