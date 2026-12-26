# Rewrites and plan shapes

A rewrite that matches the shape of a plan, or decides by an estimate, stops firing without an error when
another change alters that shape. Rows stay right and only the time tells, so this check records what each
query does and fails when it changes.

```sh
tests/rewrites/rewrites.py ./iceblood                    # against expected/; tests/quick.sh runs it on every pull request
tests/rewrites/rewrites.py ./iceblood --accept           # writes the changed queries to expected/
tests/rewrites/rewrites.py ./iceblood-old ./iceblood     # two builds against each other
tests/rewrites/rewrites.py ./iceblood --only tpcds:78 --show
```

175 queries: TPC-H, TPC-DS, ClickBench and [`tests/events`](../events/README.md). `expected/` has for each of them

- the rewrites named by `--stats` (`*`), with numbers replaced by `N`,
- the steps of `EXPLAIN ANALYZE` with join keys and group keys, without filters and computed expressions,
- the rows each step gives, and those each scan read. A count differs when it changed by more than a factor of two.

## When it fails

`BAD tpcds 78, no more rewrites: input N only where it has a match among the rows below N groupings` means
that this query lost that rewrite. If nothing in the change is about it, the rewrite's pattern no longer
matches: fix that. If the new plan is meant, run `--accept` on a release build, read `git diff tests/rewrites`, and
commit it with the change. After a merge conflict in `expected/`, take either side and run `--accept` again.

## How it stays the same on every machine

- The queries run, because join order, build sides and reads of dimensions are decided from rows counted during
  the query. `EXPLAIN` alone shows none of that.
- TPC-H and TPC-DS are at scale factor 1. At 0.1, 41 of the 99 TPC-DS queries fire other rewrites, and Q78 with its
  rewrite lost looks the same as with it.
- `data.py SUITE FOLDER [--scale 10] [--rows 50000] [--codec zstd]` makes others for `tests/benchmark/builds.py`. For this check it makes the tables with DuckDB on four threads, always the same bytes: 2 million rows for ClickBench's
  table, and smaller event tables, with random values from hashes. DuckDB's sources, which `tests/logic` fetches at a pinned version, have the
  ClickBench queries.
- Steps come from a run with one worker, rewrites from one with two, both with 4 GB of memory. With two workers a few top-N and
  distinct counts take other steps from run to run.

What it can't see: CPU time within a step, and decisions that depend on the latency of a remote store.
[`tests/benchmark/builds.py`](../benchmark/README.md) compares times.
