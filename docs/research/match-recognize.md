# MATCH_RECOGNIZE: research

As of 23 December 2026. What is built is tracked in [research.md](../research.md#row-patterns), not here.

**In short.** `MATCH_RECOGNIZE` (SQL:2016) finds rows in an ordered partition that match a regular expression over conditions. Most engines run it as a backtracking matcher or an NFA, one row at a time, after a sort. The fastest published ways all do the same three things: evaluate each condition that doesn't depend on the match once for every row and in batches, never try the same place twice, and drop partitions that can't match before sorting them. We take those from DuckDB 2.1, DataFusion and a paper from Microsoft, and add a fourth from regular expressions: one pass from the back first finds from which places a match can still be completed, so the pass from the front never has to go back.

- [Semantics worth getting right](#semantics-worth-getting-right)
- [What engines do](#what-engines-do)
- [Papers](#papers)
- [What we build](#what-we-build)
- [Measured](#measured)
- [Not built](#not-built)
- [Limits](#limits)

## Semantics worth getting right

- **Preference.** Which match is taken follows the pattern as Perl's regular expressions do: the first alternative that leads to a match, greedy unless marked with `?`. It isn't the longest match, so an ordinary DFA gives wrong answers.
- **A round that takes no row ends the repetition.** `(A? | B)*` over the rows A, B matches one row: the second round tries `A?`, takes nothing, and that ends it. PostgreSQL's patch and Perl agree; Trino and DuckDB go on to `B`, and Oracle refuses such patterns (ORA-62513). `(A{2,3}){1,2}` isn't `A{2,6}` either: of four rows that fit it takes three, as a second round needs two.
- **What a condition sees.** `B.x` in the condition of `B` is the row being tried, `A.x` is the last row of `A` so far. `PREV` and `NEXT` move in the partition, not in the match, and may leave the match. Aggregates include the row being tried.
- **Running and final.** Measures see the match up to their row with `ALL ROWS PER MATCH`, unless `FINAL` is written. With `ONE ROW PER MATCH` they see all of it.
- **Empty matches** count in `MATCH_NUMBER()`, and give a row with `ONE ROW PER MATCH` and `SHOW EMPTY MATCHES`. Rows outside of matches have no measures at all, not even constant ones.
- **Skipping to the first row of a match** would find it again, and is an error, as is skipping to a variable that took no row.
- **PERMUTE** prefers the order written: `PERMUTE(A, B, C)` tries ABC, ACB, BAC, and so on.

The rules above come from Trino's [documentation](https://trino.io/docs/current/sql/match-recognize.html), which follows the standard closely, from the PostgreSQL patch's discussion, and from asking DuckDB.

## What engines do

**DuckDB 2.1** ([PR 25255](https://github.com/duckdb/duckdb/pull/25255), read from source; not released yet). The pattern becomes a small program of symbols, splits, jumps and anchors, with counted repetitions written out, up to 2²⁰ instructions. A depth-first walk runs it for each start, with one byte per instruction and row to remember what failed. How long that memory lasts depends on the conditions: for the partition if none depends on the match, for one start if some depend on the start, and not at all if they depend on more, where a limit on states ends the query with an error. Conditions that don't depend on the match are evaluated for all rows in vectors. The others are evaluated a row at a time, and aggregates in them are computed again after going back. Measures become window functions over the matches. Its author's benchmarks have it fastest in most of 13 queries against Trino 476 and a commercial engine.

**DataFusion** (the crate `datafusion-match-recognize` 0.56.2, read from source). An ordered Pike machine: all ways to match advance together, in order of preference, and ways that reach the same place are merged. Before that it simplifies: a repetition becomes possessive when what follows can't begin with the same rows, variables that no row fits are cut from the pattern, and patterns that are a plain sequence are scanned directly. It classifies rows into bit masks. Before the sort it drops partitions that lack a row for a variable that every match needs.

**Trino** ([documentation](https://trino.io/docs/current/sql/match-recognize.html)). The most complete semantics, and the reference for most others. Its matcher wasn't read.

**PostgreSQL** (a patch under review on pgsql-hackers in 2026, row patterns in windows). An NFA whose contexts, one per start, are absorbed by an earlier one that must do at least as well, which makes `A+ B` linear. Conditions are evaluated once a row.

**Oracle** says `DETERMINISTIC FINITE AUTO` in its plans when conditions and pattern allow running without going back. **Snowflake**'s documentation warns that patterns can take exponentially long. **Databricks** has had it in beta since June 2026.

## Papers

| Paper | Idea | Result, by its authors |
|---|---|---|
| [High-Performance Row Pattern Recognition Using Joins](https://www.vldb.org/pvldb/vol16/p1181-zhu.pdf) (PVLDB 16) | A filter before the matcher: joins of at most three of the pattern's variables, bucketed by the time window, find the stretches that can hold a match | Median speedup of 5.4 over Trino and 57.5 over SQL Server's column store, at worst 1.3 times slower |
| Democratize MATCH_RECOGNIZE! (PVLDB 18, Tübingen) | Compiled to recursive CTEs, so that any engine can run it | 71 million rows in 40 s on DuckDB against 426 s on Trino 433 |
| Greedy regular expression matching (Frisch and Cardelli, ICALP 2004) | One pass from the back marks where each part can match, then one from the front takes the preferred way and never goes back | Linear in the input, whatever the pattern |
| [RE2](https://swtch.com/~rsc/regexp/regexp3.html) | Automaton states are made when first met, and kept | Linear, with small constants |
| [Sharp](https://arxiv.org/abs/2507.04872) | Matches shared between patterns, some left out under load | Approximate, so not for SQL answers |
| [TSSEEK](https://arxiv.org/abs/2606.09824), [SeQL](https://arxiv.org/abs/2612.24317) | Indexes on series and on sequences rule out stretches | Needs an index |

## What we build

**Two passes.** The pattern becomes an automaton with one place for each variable in it (Glushkov's), whose links are in order of preference. When no condition depends on the match:

1. Every condition is evaluated for all rows by the engine's vectorised programs, on all cores. Each row gets a word with a bit per variable, so a pattern can have 64. `PREV(x)` and `NEXT(x)` in conditions are columns made by shifting `x` within the partition.
2. From a partition's last row to its first, a deterministic automaton keeps the set of places from which a match can still be completed. Its states are made when first met. That is one table lookup a row.
3. From the front, each start takes the first link that leads into that set. Whether there is a match is known at its first row, and no row is looked at twice for one match.

So the work is linear for each match, whatever the pattern. DuckDB and DataFusion remember what failed or carry all ways along, for the same answer. With `AFTER MATCH SKIP TO NEXT ROW`, starts without a match cost one step each, where a forward matcher may read to the end of the partition for every one.

**Conditions that depend on the match,** such as `price < A.price` or `sum(x) < 100`, can't be known before. The first pass runs as if they were true and still rules places out. The search then goes forward and back:

- Only the part of a condition that depends on the match is evaluated in the search. `AND` is split, and the rest goes to the first step.
- Aggregates are kept as running states and restored from a stack when the search goes back, not computed again.
- After it has gone back over 64 rows it remembers what failed, by place, row, and what the later conditions can see of the way there: for `LAST(A.x)` that is a row number, for a sum its value. Different ways that look alike to them are tried once. DuckDB remembers failures only while nothing but the start matters to the conditions, and none otherwise.
- If fewer than one in 16 of those entries helps, as when conditions see the first row and no two starts are alike, it stops remembering, until one search has gone back over more rows than there are at each place. That bounds what forgetting can cost.

**Single rows.** These conditions run on one row at a time. The vectorised programs spend more on getting to an instruction than on a comparison, so `pkg/exec/single.blood` runs the same instructions on single numbers where they are simple: comparisons, `+`, `-`, `*`, `/`, truth values and shifts of dates. Anything that 64 bits may not hold goes back to the vectorised program.

**Leaps over long runs.** In `(a b* c)` with `b AS ts < a.ts + INTERVAL 1 HOUR`, every start goes through its run of `b` and then back over it for a `c`. The bound is the same for the whole run. So the least and greatest `ts` of 64 rows, computed when first needed, tell whether all of them belong to the run, and those of what `c` reads tell whether one of them could end it. This is what zone maps do for a scan. We know of no other engine that does it here. Rows are looked at one by one only where that settles nothing. It begins after 32 rows of a run and applies when:

- the variable is greedy and follows itself,
- its condition and those of what may follow are joined by `AND`, and each part compares one column, perhaps after arithmetic with constants, with a value that stays the same in the run: from another variable, or from the match's first row,
- no aggregate that the conditions read counts the run's rows.

`OR`, `<>`, equality of text and `x - a.x < INTERVAL ..` don't qualify. `--without leaps` turns it off.

**One long partition on several cores.** From 262,144 rows on, a partition is cut into stretches, four for each core. Each is searched from its first row, though a match that began before may cover that row. Afterwards the stretches are joined from the front: the search goes on from where it really arrives until it tries a row that the stretch's own search tried as well, and from there on both are the same. Match numbers are added then. The pass from the back stays on one core. The search is not split when conditions read `MATCH_NUMBER()`, or with unmatched rows unless `AFTER MATCH SKIP PAST LAST ROW`. An error in a stretch may come from a match that isn't one, so the partition is then searched again on one core.

**Partitions left out before the sort** (DataFusion, and the join paper's filter in its simplest form). If every match needs a row of `A`, and the condition of `A` can be evaluated on unsorted rows and holds for fewer than one in 64, only partitions with such a row are sorted. `--without parts` turns it off.

**Measures** are read from the found matches. Navigation and simple aggregates are computed while results are written. Any other aggregate, such as `median` or `list`, becomes a window over the matches, as in DuckDB. Filters on partition columns go below the match, and only columns that are needed are read.

**Row patterns in windows** (`OVER (.. PATTERN ..)`, SQL:2016's other half) use the same matcher. It gives one row for each row of the input, with what the functions and measures say of the match that begins there, or nothing. So `sum(x) OVER w` is `sum(x)` over the whole match, `nth_value(x, 2)` is `FIRST(x, 1)`, and calls over the same window share one search. A frame that ends `n` rows on becomes the condition `count(*) <= n + 1` on every variable. The rules are those of the patch for PostgreSQL (its documentation as of 2026) and of Trino's manual. They differ in how far `PREV` and `NEXT` reach: we follow the patch, to the partition's ends. With `AFTER MATCH SKIP TO NEXT ROW` each match is added up by itself, so long overlapping matches cost their total length.

**A JIT later:** conditions are ordinary programs of the engine, typed and self-contained, and the automaton's tables hold no pointers, so both could be compiled without other changes.

## Measured

5 million rows, 5,000 partitions, one Parquet file, 4 cores, best of 3, on 23 December 2026, with `tests/match/speed.py`. Times are seconds and include reading and sorting; for iceblood they also include starting the process.

| Query | iceblood | DuckDB 2.1 dev | Ratio |
|---|---:|---:|---:|
| A sort alone | 0.15 | 0.15 | 1.01 |
| V shape: falls, then rises | 0.21 | 0.78 | 0.28 |
| The same, all rows with a running sum | 0.22 | 0.50 | 0.45 |
| Five rises or more | 0.18 | 0.46 | 0.39 |
| Funnel: view, cart, buy with anything between | 0.20 | 0.62 | 0.33 |
| Funnel from every row | 0.24 | 1.63 | 0.15 |
| `(a \| b)* c` without a `c` | 0.07 | 0.38 | 0.18 |
| V shape over one partition | 0.27 | 0.92 | 0.30 |
| Below the first price, then above | 0.33 | 0.93 | 0.36 |
| Until the sum reaches 500 | 0.27 | 1.04 | 0.26 |
| Below the least so far (100,000 rows) | 0.31 | 1.83 | 0.17 |
| Begins with a rare row | 0.11 | 0.48 | 0.23 |
| Median of each match | 0.37 | 0.52 | 0.72 |

Leaving out partitions took the rare row from 0.34 s to 0.14 s in a run with and without it. Ceasing to remember took a five times larger version of the query on the least so far from 4.1 s to 1.8 s.

One partition of 5 million rows before and after its search was split, 4 cores, best of 3, two runs of each. The machine was shared and the runs differ by up to 40%, so only the second and third rows show a clear gain:

| Query | One core searches | All cores search |
|---|---:|---:|
| V shape | 0.57 to 0.60 | 0.38 to 0.54 |
| Below the first price, then above | 0.95 to 1.01 | 0.68 to 0.71 |
| Until the sum reaches 500 | 0.90 to 0.95 | 0.54 to 0.64 |
| V shape, all rows with a median | 1.98 to 2.23 | 1.74 to 1.89 |
| `SKIP TO LAST` | 0.61 to 0.64 | 0.59 to 0.62 |

Long runs, seconds, best of 2 for iceblood and one run for DuckDB 2.1 dev:

| Query | Before | With both | DuckDB 2.1 dev |
|---|---:|---:|---:|
| A rise of 5% within an hour, from each of 200,000 rows in 200 partitions | 4.72 | 0.44 | 24.1 |
| 20,000 falling rows, below the first and then above it | 5.35 | 0.055 | not run (1.38 for 5,000 rows) |
| 20,000 rows, until a sum that is never reached | 35.9 | 30.8 | not run (26.1 for 2,000 rows) |

2,400 random queries over runs like these (`compare.py .. runs`) gave the same with leaps and without.

Answers: 9,000 random queries (`tests/match/compare.py`) gave no wrong one against a plain matcher written from the rules above, and none against DuckDB other than repetitions that take no row.

## Not built

- **Joins before the matcher** (PVLDB 16). They pay when conditions are selective and a time window bounds the match. Our first pass already takes one lookup a row, so what is left to save is the sort and reading. A filter by partition gets part of that.
- **Conditions pushed to the scan.** The partitions found by the rare condition could filter the scan of the other columns, as keys of a join do, and save reading them from a remote store.
- **Long runs with aggregates over them.** `a+ b` with `a AS sum(x) < 1000` is still quadratic in the length of a run when nothing matches. Sums from the partition's start would let the leaps cover sums and counts of integers.
- **`SEEK` in windows**, and aggregates such as `median` over them. PostgreSQL's patch has no `SEEK` either.

## Limits

- Trino couldn't be run here, so what is said of its speed is from others' papers.
- Of the newest papers (Sharp, TSSEEK, SeQL) only abstracts were read. The Tübingen paper and theses were read in part.
- DuckDB 2.1 is a development version of 21 December 2026 and may get faster before it is released.
- Only one machine, one table and a warm file were measured, and the data is made up.
