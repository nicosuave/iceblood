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
| `plans` | One answer, column types and order across the default and three alternatives drawn from six sessions, including default, all shortcuts off (`--without`), a random set of them off, `--memory 1`, and two of the tiny build |
| `slices` | `ORDER BY .. LIMIT n OFFSET m` equals that range of the whole order |
| `joins` | An outer join is the inner join and the anti join padded with nulls; semi and anti join make up the left side |
| `unionjoins` | Each constant projected by `UNION ALL` appears as often as the joined rows Python finds for that branch |
| `rewritten` | Wrapping expressions in equivalent ones that no rule removes changes nothing |
| `windows` | A filter on the partition key gives the same above and below a window, and `QUALIFY` the same as a filter above the query |
| `repeats` | `DISTINCT` and `GROUP BY` with `count(*)` equal what Python makes of the rows below them |
| `recursive` | A recursive CTE along two columns of a table, with `UNION` or `UNION ALL`, gives what the same walk in Python does, also below a filter, a grouping and `IN` |
| `lateral` | A scalar subquery equals a `LEFT JOIN LATERAL` of it |
| `unnest` | `UNNEST` beside its table gives the elements that Python takes out of the lists |
| `constants` | Python checks projected and filtered `IN` and `NOT IN` against a subquery and its literal expansion, including duplicates, nulls and an empty right side |
| `joinbag` | Python enumerates matching triples and null padding for three-way inner and left joins, including the multiplicity of a projection which omits keys |

The default keeps the original 14 oracles and seed sequence. Use `ONLY=constants,joinbag` to run the two additional
oracles on their own. Both use the model's live rows. The first adapts [CODDTest](https://arxiv.org/abs/2501.11252).
The second uses repeated keys derived from row IDs, inspired by [TQS](https://doi.org/10.1145/3588909), with at most
4,096 expected rows.

`test_history.py` replays a short merge-on-read history on Iceberg v2 and v3. It rereads all five snapshots
after compaction and a final delete, checks `NOT IN` before and after the only null disappears, and compares
cross-snapshot join multiplicities and net changes for all ten ancestor pairs with an independent row model.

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

`attempted` counts generator draws. `compared` and the per-oracle counts include successful comparisons, even
when all answers are empty. `no SQL` counts early returns such as PQS on a table above its 400-row evaluation limit.
`with rows` counts comparisons that saw at least one row. Skips include `no case` for unsuitable tables,
`unsupported`, `rejected` and `value` for queries the engine refused, and `Python has no answer`.
Internal errors, crashes and hangs count as `BROKEN`. A wrong answer counts as `WRONG`.

## Profiled campaigns

```sh
CAMPAIGN=random ORACLE_REPORT=random.json python3 tests/oracles/check.py ./iceblood 1 12
CAMPAIGN=guided ORACLE_REPORT=guided.json python3 tests/oracles/check.py ./iceblood 1 12
AT=2 REPLAY=guided.json python3 tests/oracles/check.py ./iceblood 1 12
```

Both campaigns add the two oracles above with weight two each and profile the same executions that supply the
answers. `random` keeps the weights fixed. In `guided`, each even-numbered attempt uses the same draw as `random`.
On odd attempts four weighted draws compete by the fraction `(1 + hits) / (1 + attempts)` for each oracle in this
database. An attempt earns one hit when a successful comparison observes a feature for the first time for this
oracle, or first sees it on some but not all sides of the comparison. The generator has a separate seed for each
attempt. A skipped or refused case costs an attempt and earns no hit.

`observed` counts cases with each execution step, adjacent step pair, spill, file, row group or page pruning,
and delete bitmap use. `contrasts` counts cases where a feature appears on only some sides. A single SQL statement
checked against Python contributes only to `observed`. `plans differed` counts successful `plans` cases with a
contrast. These are sets of profile features. They omit order beyond adjacent pairs, row counts and rewrite IDs.
Worker scheduling can change them. They measure neither code coverage nor correctness.

`ORACLE_REPORT` records the schedule per database, outcome counts, findings, feature counts and CPU seconds.
`passed` lists the zero-based attempts that completed a comparison in each database. For a guided finding,
replay the saved schedule against the unchanged engine and check that the same attempt is in `passed`.
Feedback from a mutation can change which queries run later.
`REPLAY` uses its sequence of oracle names, including skipped attempts, with the recorded campaign and `ONLY`
selection. Supply the same seed, code, binaries and database indices. A finding also leaves a single-database
`replay.json` beside `setup.sql` and `findings.txt` for profiled runs. Use `AT` to select that database. Replay fixes the generator
choices even when the profiles change. The pipe rewrites its cumulative profile file for each statement, so prefer
more databases to very long sessions.

## Do they find anything?

`python3 tests/oracles/mutants.py --check` verifies that every mutation still matches exactly one place in the source.
Compare runs this check before building. Without `--check`, `mutants.py` builds the engine with one wrong rewrite at a time, in a throwaway worktree, and tells which of them
`check.py` finds and by which oracle. The results are in [docs/verification.md](../../docs/verification.md#wrong-rewrites).
A new rewrite with a condition that is easy to forget belongs in its list.

```sh
ROUNDS=2 DATABASES=4 QUERIES=100 python3 tests/oracles/mutants.py --paired --cpu-seconds 10 --report pairs.json not-in-null
```

The runner creates a fresh `BLOOD_DB` for its throwaway worktree and shares it across the control and mutation
builds. This prevents a store bound to a different checkout from silently compiling the wrong source.
`--dev` selects `blood build --dev` for every build in the run.

`--paired` runs both profiled campaigns on the same builds and seeds, including unchanged controls. Only a
wrong query answer counts as a detection. Setup failures, timeouts, other engine failures and build failures
are reported separately. A finding on a control invalidates the run. The exit status is nonzero if either
campaign misses any requested mutation. Without `--paired`, the original generator mix runs by default and
stops testing a mutation after its first round with a wrong query answer.

`--cpu-seconds` (or `CPU_SECONDS` in `check.py`) sets a Linux CPU budget per database including setup and live
engine processes. It is checked between attempts, so one attempt can overrun it. `QUERIES` is still an upper
bound. The reported CPU time includes Python and its workers and engines. The mutation totals exclude control
runs and builds. Use the actual CPU totals when comparing detections per CPU-hour.

Run the unit, pipe and Iceberg history tests with `ICEBLOOD_BINARY=./iceblood python3 -m unittest discover -s tests/oracles`.
