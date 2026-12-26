# Oracles

Random databases and queries, checked by [SQLancer](https://github.com/sqlancer/sqlancer)'s oracles: properties that a
right answer has, whatever the query. No other engine is needed, so queries are free to use what DuckDB lacks, answers
otherwise or gets wrong, such as equality deletes.

```sh
python tests/oracles/check.py ./iceblood 1 50 [./iceblood-tiny]
```

runs seed 1 on 50 databases and ends with 1 if anything is wrong. A finding is shrunk to a small query and printed with
the folder of its tables, which stays. `AT=17` runs database 17 of a seed alone; `QUERIES`, `JOBS`, `ONLY`, `SHOW` and
`REFUSED` are described in `check.py`. `iceblood-tiny` is a build of `../sql-compare/tiny.sh`: its limits are so small
that a few thousand rows take the code paths of large tables.

| Oracle | Property |
|---|---|
| `tlp` | The rows where a predicate is true, false and null make up all rows, also under `DISTINCT` and aggregates (ternary logic partitioning) |
| `having` | The same for groups and a predicate on aggregates |
| `norec` | As many rows pass a filter as those for which the predicate is true in the select list, where nothing pushes it down (NoREC) |
| `pqs` | Python evaluates predicate and select list, over all rows of one table, or on one pivot row of each side of a join, which must be in the result (pivoted query synthesis) |
| `plans` | One answer, and one order, from six sessions: default, all shortcuts off (`--without`), a random set of them off, `--memory 1`, and two of the tiny build |
| `slices` | `ORDER BY .. LIMIT n OFFSET m` equals that range of the whole order |
| `joins` | An outer join is the inner join and the anti join padded with nulls; semi and anti join make up the left side |
| `unionjoins` | Each constant projected by `UNION ALL` appears as often as the joined rows Python finds for that branch |
| `rewritten` | Wrapping expressions in equivalent ones that no rule removes changes nothing |
| `windows` | A filter on the partition key gives the same above and below a window, and `QUALIFY` the same as a filter above the query |
| `repeats` | `DISTINCT` and `GROUP BY` with `count(*)` equal what Python makes of the rows below them |
| `recursive` | A recursive CTE along two columns of a table, with `UNION` or `UNION ALL`, gives what the same walk in Python does, also below a filter, a grouping and `IN` |
| `lateral` | A scalar subquery equals a `LEFT JOIN LATERAL` of it |
| `unnest` | `UNNEST` beside its table gives the elements that Python takes out of the lists |

## Generators

- **Tables** (`tables.py`): temporary, Iceberg, plain Parquet and views, of 0, 1 or up to 700 rows, and sometimes one of
  100,000; several files, small row groups, partitions, Bloom filters, position and equality deletes, deletion vectors,
  updates, columns added and renamed between files. Python keeps the rows of the small ones and compares them first, so
  a fault of a writer isn't taken for one of a query. Half of the databases have a theme, such as wide decimals or nested
  types, so that a query meets several of its columns. Sessions run with one to seven workers.
- **Values** (`values.py`): all integer widths, decimals, doubles with NaN, infinities and both zeros, texts outside
  ASCII, dates, timestamps, times, UUIDs, blobs, lists, structs, maps, intervals, lists of lists and of structs; few distinct ones, so
  that keys meet; nulls. Among the widest numbers are some that differ only above 64 bits. `TIMESTAMPTZ` lies around
  the changes of clocks, and all sessions of a database run in one of six time zones.
- **Expressions** (`exprs.py`): SQL and Python for each, by the semantics of DuckDB. What Python can't tell, such as
  the case of letters outside ASCII, counts as "Python has no answer". Lambdas, `COLLATE NOCASE`, correlated subqueries.
- **Queries** (`queries.py`): all joins, nested queries, CTEs, grouping sets, `FILTER`, windows, set operations,
  pairs of `EXISTS` of which one implies the other, several groupings of one table under a `UNION ALL`. Sums of
  doubles are left out unless exact, and orders of windows name all columns, since both would depend on the order of rows.

## Reading the totals

The last line counts checks by oracle. Beside them: `with rows`, how many of the checks saw a row at all; `no case`, no
such query for these tables; `unsupported`, `rejected` and `value`, queries that iceblood refused by feature, by
analysis or for a value such as an overflow; and `Python has no answer`. None of these counts as a check. An internal
error, a crash and a query over 20 s are findings like a wrong answer.

## Do they find anything?

`python3 tests/oracles/mutants.py --check` verifies that every mutation still matches exactly one place in the source.
Compare runs this check before building. Without `--check`, `mutants.py` builds the engine with one wrong rewrite at a time, in a throwaway worktree, and tells which of them
`check.py` finds and by which oracle. The results are in [docs/verification.md](../../docs/verification.md#wrong-rewrites).
A new rewrite with a condition that is easy to forget belongs in its list.
