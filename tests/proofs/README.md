# Proofs

Proofs that hold for all values, not only for samples. [docs/verification.md](../../docs/verification.md#proofs) lists what is proved,
what is bounded and what isn't covered.

```sh
apt-get install llvm-18        # llvm-link and opt, on the PATH; only for prove.py
pip install -r tests/requirements.txt
tests/proofs/prove.py          # functions: pruning, deletes, sort keys, sums, hash tables, joins
tests/proofs/plans.py --random 16000 # the planner's rewrites of filters
tests/proofs/small.py          # whole queries over all small tables, compared with SQLite
tests/proofs/commits.py        # the commit protocol
```

Each takes `--breaks`, which puts known bugs into a copy of the production code, one at a time, and fails if one goes unnoticed.

## Functions: `prove.py`

| File | What it is |
|---|---|
| `theorems/NAME.blood` | Theorems about `pkg/NAME`. `prove_*` returns whether a property holds for its arguments. `check_*` runs through a finite domain itself |
| `prove.py` | Copies the package, adds the theorems, compiles both to LLVM IR and proves each theorem. `-k PART` selects, `--list` lists |
| `symbolic.py` | Executes LLVM IR on symbolic values: every path, with Z3 deciding which branches are possible. Traps, accesses out of bounds, use after free and violated `llvm.assume` are failures |
| `integers.py` | Restates questions about divisions by constants over the integers, where Z3 is much faster than on bit vectors |
| `breaks.txt` | Seeded bugs in the production code. `--breaks` fails if the theorems still hold with one of them |

A theorem is stated in terms of a row's value: if `v` satisfies the filter and lies within a file's bounds, `may_match` must be true. It
calls the production function itself, so a change of the code changes what is proved. A counterexample is replayed on the compiled program:
`false` there is a bug, `true` means that the executor or an abstraction is at fault.

`/// Cases: k 0 1 2` above a theorem proves it once for each value of `k` and once for all others, which is faster and leaves nothing out.

Some functions are replaced by what other theorems establish about them (`GROWING`, `ORDERED`, `ANY`, `UNDONE` and `EITHER` in `prove.py`):

- the partition value of a time never decreases,
- the hash of a key can be undone. What it is stays open, so theorems about hash tables hold for any collisions,
- the steps of a bucket's hash, and a heuristic that only chooses between two ways to do the same, may return anything.

What the proofs assume: `symbolic.py` and Z3 are right, the machine code does what the IR after `opt -O1` says, and allocations are fresh memory.
Signed and unsigned overflow wraps, `nsw` and `nuw` flags are ignored.

Z3 fails on some properties of 128-bit numbers as a whole. They are split into steps with a theorem for each, whose comments say which
part of the argument they are.

Whole joins and groupings have too many paths for that. Their `check_*` run the compiled operator over all tables of a few rows and compare with a
nested loop. `SMALLER` in `prove.py` has the constants that are made small in the copy, so that such tables grow, are built and probed by
two workers, and spill.

## Filters: `plans.py`

This is translation validation: it proves the results of the planner right, not the planner. The script writes conditions over eleven columns,
all comparisons of each type and random combinations of them. `plans/driver.blood` runs the engine's binder, optimizer and `draft_scan` on each
and prints the bound filter, what the scan takes over, what it skips files and row groups by, and the filter that is left. `plans.py` has its own semantics of SQL
conditions and proves for every row: the bound filter means what SQL says, scan and remaining filter together keep the same rows and add
no error, no row that they keep is skipped, and a condition stays the same when a column is replaced by its value and folded.

Rows are unbounded integers within the limits of their types, doubles by their place in SQL's order, texts by their place in any order that
has the constants of the condition. A false claim comes with a row, which `--iceblood BINARY` runs as a query. Expressions that the script
has no semantics for are counted as unsupported, never as proved.

## Whole queries: `small.py`

Exhaustive rather than symbolic: `small/driver.blood` answers each query of `small.py` over every table of up to 1, 2, 3 or 4 rows of NULL and two
or three values, and SQLite answers the same. For NaN and infinity SQLite has numbers above all others, and `reckon` calculates with them. For statements that write, the file or table is read afterwards. `changes.py` has the
statements that change rows, and what they mean as queries for SQLite. The engine is built eight
times: with its own limits, with those of [`tiny.sh`](../sql-compare/tiny.sh) and `FEW`, with those of `steps` at 1, 2 and 3 besides, for joins, with
those of `eager` at 1 and 2, for the planner's rewrites and for algorithms that are chosen by size, and with those of `SPILLING`, where tables of two rows go to disk with 100 or 400 bytes of memory. `--part joins|chains|cases|bounds|shared|windows|limits|writes|sets|rewrites|reals|nans|ways|files|changes|turns`, `--limits`, `-k TEXT` and
`--every N` select queries; a part and a build named together run even if the build doesn't get that part otherwise.
A wrong answer is printed with its tables. All of it takes about eight hours on 4 cores,
three of them for the rewrites, the other parts for one build and one amount of memory from 2 to 40 minutes, and `--breaks` about two hours. SQLite 3.55 is wrong about `FILTER` in frames
that start after the row, so it is asked with a `CASE`.

A new rewrite, a new way to spill or one for large inputs needs queries here that it applies to, and a bug in `small/breaks.txt` that they
find. A constant that isn't small enough keeps all tables off the way that is meant to be checked, and nothing else says so: the merge of
grouping sets began at 65 groups on the build of `tiny.sh`, and tables of four rows never came to the bug in it.

For joins the build looks after that itself. `steps` sets the pairs, rows, keys and partitions at which a join goes another way: how many pairs
it tests and hands on at a time, from how many on a batch is put off, shared or given to idle workers, how many rows a row group and a batch of a
table in memory have, and how keys are looked up. A size in the files of `JOINS` that no build changes has to be in `STAYS`, with the reason, or the
build fails.

`eager` does the same for the planner and the rest of the executor: `steps`, plus every threshold by which the planner takes or leaves a rewrite, set so
that it takes each one it may, plus about 80 sizes in groupings, windows, first rows and the scanner. `ALWAYS` has those that are part of an expression.
`--sizes` prints the numbers that no build changes. Most stand for encodings, bytes or caps, and a new one belongs in `eager` if it decides between two ways.
Three traps:

- A size can be invalid rather than small. `STRETCH_ROWS` must be a multiple of 64, and a window's `NEIGHBOURS` less than its rows: anything else
  hangs or stops the engine in ways that no real build does.
- A threshold may be what ends a recursion, as `EARLY_ROWS` does.
- A lower threshold isn't yet a way that is taken. Seeded bugs show that: one that nothing finds is either the same for every query, or in code that no query comes to.

## Commits: `commits.py`

An inductive invariant over any number of snapshots, requests, retries and other writers, unlike the bounded model in
`pkg/ledger/commit_model_tests.blood`. The invariant holds at the start, each step keeps it, and it implies that no referenced file is
deleted, no change is committed twice and every report to the client is true. `commits/driver.blood` runs `standing`, `verdict` and
`must_look` of `pkg/ledger/settle.blood` on all kinds of metadata they tell apart, and the steps use these answers.

It assumes that the catalog applies a request at once or not at all, for all tables of a transaction, refuses one whose requirements don't hold or
whose sequence number isn't new, and answers truthfully if it answers. Whether `standing` depends on more than these kinds of metadata
isn't proved.
