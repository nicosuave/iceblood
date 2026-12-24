# Expressions, strings, JSON and times

*Written on 24 December 2026. [JIT and SQL functions](jit.md) covers compiled expressions and function coverage, [row patterns](match-recognize.md) covers `MATCH_RECOGNIZE`; this adds to both and doesn't repeat them. What iceblood does for each technique is in [the list](../research.md#expressions-strings-and-json).*

Sources: iceblood at `9c26148`, ClickHouse at `b011316`, DuckDB at `5b661ff` (development version) and 2.0.1 (measured), StarRocks at `eb49c8d`, Velox at `26ce8ec`, DataFusion at `536bc4a`, arrow-rs at `96f178a`, papers and engineering posts. Speedups under "Measured" and "Prototypes" are ours. **All others are the authors' own and weren't reproduced.** [What was checked](#what-was-checked) says what was read in source.

- [Ranking](#ranking)
- [Measured](#measured)
- [JSON](#json)
- [Pruning through functions](#pruning-through-functions)
- [Regular expressions and LIKE](#regular-expressions-and-like)
- [Case folding and UTF-8](#case-folding-and-utf-8)
- [Expression evaluation](#expression-evaluation)
- [Dates and time zones](#dates-and-time-zones)
- [Row patterns](#row-patterns)
- [Traps](#traps)
- [What was checked](#what-was-checked)

## Ranking

Ordered by expected gain on remote Iceberg tables: bytes and round trips avoided first, then CPU. The order is a judgement; the evidence column says what was measured.

| # | Technique | iceblood today | Evidence |
|---|---|---|---|
| 1 | [Path sidecar](#path-sidecar) for JSON text columns | Every query on one path fetches the whole document column | One path is 0.4 MB, the documents 74.1 MB |
| 2 | [Ranges through `AT TIME ZONE`](#pruning-through-functions) | No pruning at all, in DuckDB either | 30 of 30 row groups read where 2 hold matches |
| 3 | [Ranges through `time_bucket`, `to_timestamp`, `epoch_ms`, `date_diff`](#pruning-through-functions) | No pruning; DuckDB prunes most of these | 30 row groups against 1 or 6 |
| 4 | [Text predicates against bounds by automaton](#text-predicates-against-bounds): `lower`, `ILIKE`, alternations, full matches | No pruning; DuckDB prunes `lower(x) = c` by common prefix | 30 row groups against 11 |
| 5 | [One pass for all paths of a document](#one-pass-for-all-paths) | Each path checks the whole document and scans it again | Six paths: 1,470 ms, DuckDB 276 to 819. Prototype 5.4 times faster than now, 2.2 times by checking once alone |
| 6 | [Literal prefilter for regular expressions](#literals-first) over the whole column, in either case | Automaton on every byte unless the pattern starts with a case-sensitive literal | Five regexes over `lower(coalesce(x, ''))`: 1.9 times DuckDB's time. Prototype 2.7 to 12 times faster than the automaton |
| 7 | [Raw prefilter for JSON equality](#raw-prefilter) | Every document is checked and searched | Sparser: up to 22 times on parsing. Ours needs documents known to be valid |
| 8 | [Bit streams](#bit-streams) for patterns without a literal | Automaton | Prototype 7 to 11 times on patterns of few steps |
| 9 | [Compiled `strftime` and `strptime` formats](#dates-and-time-zones), one result per distinct day | Format interpreted per value | 1.4 to 1.9 times DuckDB's time |
| 10 | [Shredding policy by path cost](#shredding-policy) when writing `VARIANT` | Iceberg's frequency rule (C8c) | Shredding every field made the file a third larger than JSON text |

1 to 4 save requests and bytes. 5 to 9 save CPU, which matters once the column is cached or the link is fast.

## Measured

1.5 million made-up events in one Parquet file (zstd, 12 row groups), warm on local disk, 4 threads each, best of 4, milliseconds. One machine with 4 cores; runs differ by up to 15%. Scripts: [`tests/expressions`](../../tests/expressions/README.md).

**Behind DuckDB 2.0.1**

| Query | iceblood | DuckDB | Ratio |
|---|---:|---:|---:|
| `json_extract_string(js, [six paths])` | 1,490 | 276 | 5.39 |
| Five regexes over `lower(coalesce(msg, ''))` | 600 | 315 | 1.90 |
| `strptime(strftime(ts))` | 86 | 45 | 1.91 |
| `json_transform` to a struct of three | 532 | 287 | 1.85 |
| Six `->>` paths, grouped by two | 1,541 | 873 | 1.77 |
| Three `->>` paths | 723 | 411 | 1.76 |
| `strftime` to the minute | 71 | 40 | 1.76 |
| `(->> 'amount')::DOUBLE` | 337 | 231 | 1.46 |
| `->>` of the last key | 317 | 223 | 1.42 |
| `->>` of a key that isn't there | 300 | 218 | 1.38 |
| `ILIKE '%refused%'` | 119 | 104 | 1.15 |

**Case-insensitive regexes** (`regexp_matches(msg, p, 'i')`) take iceblood 130 to 150 ms whatever the pattern. DuckDB takes 72 to 95 ms where RE2 finds a literal prefix or a cheap start (`refused|reset`, `declin(e|ed)`, `time ?out`, `host-4[0-9]{3}`, `[0-9]+ ms$`, `warn.*[0-9]{3} ms`), and 173 to 191 ms on alternations without one.

**Ahead:** `LIKE '%x%'` 20 against 47, the same over `lower` 55 against 107, regexes with a case-sensitive prefix 39 against 73, `regexp_extract` 107 against 141, `regexp_replace` 396 against 679, reading JSON text whole 61 against 125, `json_valid` 174 against 217, `AT TIME ZONE` with `date_trunc` 13 against 40, `CASE` over `lower(..) LIKE` 100 against 141.

**Row groups read** of 30, on 300,000 rows sorted by time (`prune.py`):

| Predicate | iceblood | DuckDB 2.0.1 |
|---|---:|---:|
| `ts::DATE = d`, `date_trunc('day', ts) = d` | 1 | 1 |
| `time_bucket(INTERVAL 1 DAY, ts) = d` | 30 | 1 |
| `date_diff('day', ts, d) = 0` | 30 | 1 |
| `epoch_ms(ems)::DATE = d` | 30 | 1 |
| `to_timestamp(es) >= t` | 30 | 6 |
| `to_timestamp(es)::DATE = d` | 30 | 30 |
| `(tz AT TIME ZONE z)::DATE = d`, `date_trunc` of it, `tz AT TIME ZONE z < t` | 30 | 30 |
| `strftime(ts, '%Y-%m-%d') = s` | 1 | 30 |
| `strftime(ts, '%Y-%m') = s`, `ts::VARCHAR LIKE '2026-01-02%'` | 30 | 30 |
| `ds::DATE = d`, `iso::TIMESTAMP < t` on ISO texts | 30 | 30 |
| `lower(ev) = s`, `lower(coalesce(ev, '')) = s` | 30 | 11 |
| `upper(ev) IN (s, t)` | 30 | 20 |
| `regexp_matches(ev, '^evt_0001')` | 11 | 30 |
| `regexp_matches(lower(ev), '^evt_0001')`, `'^(a\|b)'`, `regexp_full_match(ev, 'a\|b')` | 30 | 30 |

### Prototypes

One core, the same 400,000 messages (39 MB) and 150,000 documents (49 MB), best of 3. Every way found the same number of rows, and the same total length of JSON values. The source is in [`tests/expressions/prototype`](../../tests/expressions/prototype); it isn't engine code.

| Pattern, case-insensitive | Automaton (today) | Literals first | Bit streams |
|---|---:|---:|---:|
| `refused\|reset` | 104.7 ms | 8.4 | 13.6 |
| `(refused\|exceeded\|aborted)` | 105.2 | 12.6 | 27.3 |
| Eight literals | 92.2 | 12.6 | 44.9 |
| `login.*fail\|failed` | 104.8 | 9.8 | 20.9 |
| `host-4[0-9][0-9][0-9]` (20% of rows hit) | 102.4 | 37.8 | 14.9 |
| `warn.*[0-9][0-9][0-9] ms` (12% hit) | 104.9 | 28.8 | 20.5 |
| `[0-9]+ ms` (98% match) | 126.4 | no literal to use | 12.0 |

| JSON | Time |
|---|---:|
| Checking that the documents are well formed | 46.2 ms |
| Six paths, each checking and searching (today) | 454.1 |
| Checked once, six paths searched one after the other | 204.3 |
| Checked once, six paths in one pass | 83.5 |
| The last key alone, unchecked | 40.4 |

## JSON

### Path sidecar

| Columns stored (1.5 million events, zstd) | MB |
|---|---:|
| Documents as JSON text | 74.1 |
| One path with few values | 0.4 |
| Three paths | 5.8 |
| Four paths, one a session id | 7.6 |
| Documents as `VARIANT`, every field shredded | 98.4 |

No faster parser gets near a factor of 10 to 185 in bytes. What others do:

- **[Maxson](https://www.comp.nus.edu.sg/~hebs/pub/icde20-maxson.pdf)** (ICDE 2020) caches parsed paths of JSON strings in columns beside the table. In its production trace 89% of the parsing went to 27% of the paths, and queries ran 1.5 to 6.5 times faster. A cache is dropped once its table changes, and predicates on cached columns skip row groups only while rows line up with the original file.
- **StarRocks Flat JSON** extracts frequent keys at load time and at compaction. Safeguards: a limit on the share of nulls, a limit on sparsity, a maximum number of columns, a rest column for everything else. Only keys of objects qualify.
- **JSON Tiles** (SIGMOD 2021) picks keys per block of 2¹⁰ rows where at least 60% have them, reorders rows across eight blocks so that alike documents meet, and falls back to the document when a type differs.
- **[jsono](https://duckdb.org/community_extensions/extensions/jsono)**, a DuckDB community extension, keeps a parsed document with chosen paths as typed columns. It publishes no numbers.
- **ClickHouse's `JSON` type** makes up to 1,024 paths real columns. The rest goes to shared data, whose newer layout has a path index for each granule.

All but Maxson change how the document is stored. Iceberg tables that others read can't be changed that way, which leaves a sidecar:

- **Content.** For chosen paths, one Parquet file for each data file with the text that `->>` returns, in the data file's row order. A typed column goes beside it only where every value converts there and back unchanged.
- **Naming.** By the table's `statistics` list, as the [text index](full-text-search.md) does it.
- **Validity.** Data files never change, so an entry is right as long as its data file is live. That is Maxson's weak point solved by the format. Position deletes and deletion vectors apply unchanged, as rows keep their places.
- **Reading.** `js ->> 'a'` becomes the sidecar's column, file by file: a data file without an entry is read the old way. Bounds, page index and dictionaries of the path then prune like those of any column. The document column is fetched only if the query needs something else from it, and then only for the rows left.
- **Failure.** A missing or stale entry costs speed only. A data file with a malformed document gets no entry, so that the error stays.
- **Choosing paths.** Named by the user first. Counting the paths of past queries, as Maxson does, needs a history that the engine doesn't keep.

**Against conversion to `VARIANT`:** needs format version 3, changes the column for every reader, and pays only where readers use the shredded columns. Published results disagree. [Snowflake](https://www.snowflake.com/en/blog/engineering/snowflake-iceberg-v3-variant-performance/) (closed source) says that shredded fields with statistics made it 1.48 times faster than Databricks. A [test on S3 Tables](https://iceberglakehouse.com/posts/iceberg-v3-variant-shredding-s3-tables/) with Spark found reads 34% faster, writes 2.7 times slower and files 20% larger. [Steve Loughran's benchmarks](https://steveloughran.github.io/benchmarking-variants/benchmarking-variants.html) of Iceberg and Parquet in Java found filters on shredded fields slower than on unshredded ones, because the whole value was rebuilt before one field was compared; skipping row groups helped later.

### One pass for all paths

A malformed document is an error, as in DuckDB, so every path call on text first checks the whole document (`Doc.check`) and then searches it (`json.seek`). `js ->> 'a'`, `js ->> 'b'` and `js -> 'c' ->> 'd'` do both three times. A column of type `JSON` was checked when it was made, so `js::JSON` in a subquery already takes six paths from 1,547 to 1,048 ms.

DuckDB parses once for a list of paths (`JSONExecutors::ExecuteMany`), but once for each when they are written apart. StarRocks rewrites them into one (`ShareJsonParseRule`):

- from two distinct paths over the same column on,
- not when errors may be thrown, because a path inside a `CASE` branch would then run for rows that never reach it.

For us, in two steps:

1. **Check once** for each batch and column, and keep which rows passed. Small, and it gives 2.2 times on six paths.
2. **Search once.** Collect the paths of one JSON expression when the program is compiled, build a tree of keys, walk once and stop when every path is found.

The second safeguard binds here too: a malformed document may fail the query only if a path is asked of that row. So the shared pass has to note the fault and leave raising it to the calls, or cover only the rows that some call wants. With duplicate keys the first one wins, as in `entry_named`. Paths with wildcards or indexes from the end stay apart. `json_extract(js, [..])` and `json_transform` take the same route.

Structural indexes in the style of simdjson and Mison pay when most of a document is visited. Our `skip` already jumps 32 bytes at a time, and the last key of a 326-byte document is found at 1.0 GB/s. A larger rewrite is worth it only for documents of several kilobytes, which weren't measured.

### Raw prefilter

[Sparser](https://people.eecs.berkeley.edu/~matei/papers/2018/vldb_sparser.pdf) (PVLDB 11) searches raw bytes for parts of the predicate's constants and parses only what passes. False positives are fine, false negatives aren't:

- `js ->> 'k' = 'click'` may search for `click`. The key can be searched too, not key and value together, since blanks may stand between them.
- Any character can be written as `\uXXXX`, so a document with a backslash is always parsed.
- No numbers, since `1.0` and `1` or `1e0` are different texts for one value.
- `OR` needs a filter for every branch. `NOT` has none.
- Sparser tries combinations on a sample and picks the cheapest cascade. It reports up to 22 times faster parsing.

**Errors.** A document that is skipped isn't checked, so a malformed one would no longer fail the query. Sparser accepts that; we match DuckDB's errors. The prefilter is therefore for columns of type `JSON`, or data files whose documents are known to be valid, which building a path sidecar would find out and can note.

`like_all` (C9) is the search we need. It should stop when more than a few percent of the rows pass, as for constants with few distinct values.

### Shredding policy

DuckDB's Parquet writer shreds every field that has one main type. The source says so itself: `TODO: implement some logic to determine which fields are worth shredding`. Iceberg, Spark and Paimon use a share of 0.1 of the rows, at most 300 columns and 50 levels, sampled from the first rows (Paimon: 4,096), which is what C8c does. [Databricks](https://docs.databricks.com/aws/en/tables/features/variant-shredding) applies it to new tables only and has `REORG TABLE .. APPLY (SHRED VARIANT)` for old data; how it chooses fields isn't published. None weighs what a field costs: a random 32-character id compresses as badly in a column as in the document. Two cheap additions: skip fields whose text is long and nearly always distinct unless a query asked for them, and shred when compacting, where the whole file is known instead of its first rows.

## Pruning through functions

P1 turns monotone functions of a column into ranges by bisection (`engine/span.blood`). The table above shows which are missing. DuckDB's `MonotonePreimageRule` does the same for any function whose argument is declared monotone, over dates, timestamps, integers up to 32 bits and decimals up to 64. Its safeguards: it gives up when a probe is null or fails; infinities are kept out of the bisection and get bounds of their own; floats aren't bisected, because functions on them are monotone only up to rounding; and only a bare column qualifies.

**`AT TIME ZONE` isn't monotone.** When clocks go back, local times repeat for an hour, so a range from bisection could miss rows. ClickHouse calls `toTimezone` always monotone, which holds for its type since only the display changes. For SQL's `TIMESTAMPTZ` to `TIMESTAMP`:

1. Turn the predicate on local time into a local range, as for `TIMESTAMP`.
2. Lower bound in UTC: the local bound less the greatest offset the zone has within two days of it. Upper bound: less the least offset.
3. Keep the filter on the rows. The range is at most an hour or two too wide, and only near a change.

Never under `NOT`, as in P1. Zones with a changed history (`Pacific/Apia` skipped a day in 2011) are covered as long as the offsets are looked up around the bound and not assumed to be within an hour of each other.

**Texts that hold times.** `ds::DATE = d` over `2026-01-02` can't be derived from the type: `2026-1-2` casts to the same date and sorts elsewhere. It is safe only if bounds and pattern prove the form, which min and max alone don't. Leave it. `strftime(ts, '%Y-%m')` has fields from the largest to the smallest with fixed width, so it is monotone for years 0001 to 9999, like the `'%Y-%m-%d'` we handle.

### Text predicates against bounds

DuckDB prunes `lower(x) = c` by the prefix that min and max share: every value between them has it, and case folding keeps it (`CaseConvertPropagateStats`). It cuts the prefix at a whole character and gives up when nothing is left. RE2's `PossibleMatchRange` turns a pattern into one range, which DuckDB uses for `regexp_full_match`; for `^(a|z)` the range covers everything.

One mechanism covers all of these: ask whether *any* text in `[min, max]` can match. Lucene does this for terms (`AutomatonTermsEnum` seeks the next text that an automaton accepts):

1. Build the automaton of the predicate over the raw column, with `lower`, `upper` and `coalesce` folded into its edges.
2. Find the smallest accepted text ≥ min: walk min through the automaton, go back to the last place where a greater byte leads to a state that can still accept, take the least such byte.
3. The block may match if that text is ≤ max. `IN` lists, `ILIKE`, `^(a|b)` and full matches need no special case.

Safeguards: a max that was cut short bounds only the texts that don't start with it; `min` and `max` compare as bytes; the states are limited, and past the limit nothing is pruned; a pattern that isn't anchored at the front accepts nearly every range, so don't try. Folding must include characters outside ASCII that fold into it (see [below](#case-folding-and-utf-8)). `coalesce(x, '')` matches null rows if the pattern accepts the empty text, so blocks with nulls stay then.

## Regular expressions and LIKE

### Literals first

`pkg/regex` runs one table lookup for each byte, 0.3 to 0.4 GB/s a core. It searches by SIMD only for a case-sensitive literal at the front of the pattern, once for each text. What others do before the automaton:

| Engine | Prefilter | Safeguards |
|---|---|---|
| ClickHouse `OptimizedRegularExpression`, `MatchImpl` | A substring every match must have, or a list with one for each alternative, searched over the whole column | Dropped under case-insensitive flags; hits over the end of a text don't count |
| RE2, so DuckDB and Velox | Up to 9 bytes of prefix, folded too, followed by shifts in one word (`ShiftDFA`); used again whenever the automaton is back at its start | Only while the state is the start state |
| Hyperscan, ripgrep's Teddy | Up to three first bytes of up to 64 literals, by nibble tables in SIMD | Few literals and long enough, else Aho-Corasick |
| [BLARE](https://www.microsoft.com/en-us/research/publication/exploiting-structure-in-regular-expression-queries/) (SIGMOD 2023) | Splits the pattern into literals and rest, and lets a bandit pick the order on the data | 1.6 to 3.7 times over RE2 |
| DataFusion | Up to four alternatives become an `OR` of `LIKE`s; `([^X]+)X` groups run by `memchr` (ClickBench Q28: 4.6 to 2.2 s) | Falls back unchanged |

For us, in order:

1. **Extract** the literals from the parse tree: the best literal of a concatenation, the union over an alternation, nothing if one branch has none. In a concatenation the literal needn't be at the front.
2. **Search** the column's bytes as `like_all` does, with Teddy for several literals and with both cases in the tables. Skip to the end of the row after a hit.
3. **Run** the automaton only on rows with a hit, or not at all when the pattern is just its literals.
4. **Stop** the prefilter when most rows of the first batches hit. In the table above it still wins at 20%.
5. **Fuse** `regexp(lower(coalesce(x, '')))` into one automaton over the raw column, so that no lowered copy is written. Five such regexes in one query share the search: one Teddy table takes the literals of all.

Texts from a dictionary are matched once for each distinct value already, and stay so.

### Bit streams

ClickHouse has compiled patterns to operations on bit streams since 26.12 (`compile_regular_expressions_to_bitstreams`, off by default, marked experimental). It follows Parabix (Cameron et al., PACT 2014): a stream has one bit for each byte of the text; classes, `AND`, `OR`, shifts and `MatchStar` by addition with carry then move all matches forward at once. No JIT is needed: over blocks of 4 KiB, interpreting an operation costs little next to its 64 words. The prototype does this at 0.9 to 3.3 GB/s.

ClickHouse's conditions for leaving it alone are worth copying: a required substring that leaves under 5% of the bytes; rows of 512 bytes or more that match early; patterns anchored at the front. It doesn't support `\b`, multiline mode and `\C`, and leaves out operations for non-ASCII in blocks that are ASCII. Cost grows with the pattern: eight literals took 97 operations and were 3.6 times slower than Teddy. Nested repetitions need a loop until nothing changes.

It answers only whether a row matches. Groups and replacements still need the automaton.

### LIKE

`like_all` holds up: twice as fast as DuckDB on one literal. Not worth more now:

- **Code generation** ([Riedl et al.](https://ceur-ws.org/Vol-3462/ADMS4.pdf), ADMS 2023, Umbra): up to 2.5 times over naive code, less over preprocessed code.
- **[LIKE on FSST-compressed text](https://db.in.tum.de/~pop/fsstlike.pdf)** (DaMoN 2026): 2.5 to 17 times. Parquet has no FSST encoding.
- **Joins on LIKE** ([2608.23307](https://arxiv.org/abs/2608.23307)): Aho-Corasick over all patterns wins from about 64 patterns on.
- **Several literals in order**, `'%a%b%'`: arrow-rs (`OrderedLiterals`) and ClickHouse search one after the other. `like_all` searches one and confirms with the general matcher. Small.

**Indexes for regexes.** REI ([2510.10348](https://arxiv.org/abs/2510.10348), SIGMOD 2025) keeps one bit for each of 64 frequent bigrams with each row. A pattern's literals give a mask, and rows without all its bits are skipped: up to 14 times faster than BLARE for 2.1% more space. [String fingerprints](https://arxiv.org/abs/2507.10391) do it with 16 bits of letters and gain at most 1.36 times. Per row these save CPU, not bytes, on a remote table. The same mask *per page* could skip pages, if rare bigrams cluster; that wasn't measured. The [text index](full-text-search.md) already answers whole words.

## Case folding and UTF-8

- **Don't stop at the first non-ASCII byte.** [GitHub's `casefold`](https://blog.github.com/engineering/architecture-optimization/dont-stop-early-case-folding-source-code-at-memory-speed/) ORs all bytes together, folds without branches and looks at the result afterwards: over 45 GiB/s against 3 with an early exit, on an Apple M4.
- **Fold outside ASCII without decoding.** The same crate keeps 1,776 bytes of tables: a bit for each character says whether its page folds, and folding adds to the UTF-8 bytes. 2.95 GiB/s on Chinese text, 0.87 where every character folds.
- **Folding into ASCII.** The Kelvin sign U+212A lowers to `k`, and `İ` U+0130 to `i` in simple folding. `ſ` U+017F *matches* `s` under `(?i)`, but `lower('ſ')` is `ſ`. So `(?i)s` and `lower(x) ~ 's'` differ, and an ASCII-only search has to hand rows with bytes ≥ 0x80 to the slow way. ClickHouse left words starting with `s` or `k` out of its index for this ([CH 123173](https://github.com/ClickHouse/ClickHouse/pull/123173), open).
- **Lengths change:** `Ⱥ` has two bytes, `ⱥ` three. Buffers of the input's size aren't enough.

## Expression evaluation

[The JIT assessment](jit.md) found that arithmetic is under 2% of CPU on TPC-H and TPC-DS. Nothing found here changes that: the time on text-heavy queries goes to scanning bytes, which compiled glue doesn't speed up. What engines without a JIT do:

| Technique | Source | Safeguards | iceblood |
|---|---|---|---|
| Work on a dictionary's values once | Velox `peelEncodings`, `evalWithMemo`; DuckDB dictionary expressions; DataFusion 55 (`initcap` 360 times faster with 10 values) | Velox flattens when the base is over 8 times the selected rows, and remembers only from the second batch over the same base; DuckDB only for functions that can't fail, dictionaries under 20,000, batches over half full | Built, one result for each distinct text |
| Common subexpressions once | All | Not across `CASE` branches unless safe; DataFusion stopped inlining them again later (67% on `power(a, 2)` twice) | Built, `Compiler.emit` |
| The right side of `AND` only on the rows left | DataFusion: from 20% of rows down | Never for volatile functions | Outermost `AND` only (X15) |
| Filter order learnt while running | Velox samples CPU time, DuckDB swaps and times | Goes on trying | By counts, not time (P14). A regex and an integer comparison need different weights: cost has to include the text's length |
| Narrow types by block bounds | ROVEC: 60% faster scans on average, most of it from narrowing | Not between two columns | Missing. CPU only |
| Loops chosen by constants (`IN` as a bitmap, `trunc` with a fixed scale) | DataFusion 55, 4 to 15 times in micro-benchmarks | | Not compared |

## Dates and time zones

Reading parts of times is on a par or ahead: `date_trunc`, `hour`, `year * month`, `time_bucket`, and three times faster with a time zone. Two gaps:

- **`strftime` and `strptime`** interpret the format for each value. DuckDB parses it once into literals and fields and computes the exact length first (`StrfTimeFormat`). Better: split the format at the day. Its date part is made once for each distinct day of the batch, its time part by two-digit tables. With `'%Y-%m-%d'` the result has few distinct values and belongs in a dictionary, which the grouping above can use.
- **Pruning**, [above](#pruning-through-functions).

## Row patterns

DuckDB's matcher was read again at `5b661ff`, now merged. It is still a depth-first walk with one byte for each instruction and row. New since our write-up: when conditions see the match's history, marks are kept for the current walk only and undone on the way back, and the limit on states never falls below what a walk without repeats needs. Neither beats Q2 and Q3.

What is left for remote tables is Q6. The rare condition of Q4 is evaluated on the filter columns alone; the partitions it leaves can then filter the scan of the other columns, as join keys do. For `PARTITION BY session` on data clustered by time that saves little, and on data sorted by the partition key most of the bytes.

## Traps

| Trap | Source |
|---|---|
| A constant pattern shortcut returned wrong rows for `regexp_matches` | DuckDB `782fbe7b43` |
| `ILIKE` with a non-ASCII pattern took the ASCII path | DuckDB `061dc6e576` |
| `DEFINE` conditions read freed memory | DuckDB `9d9dcbb119` |
| Bounds of a shredded field were used though some values lay in the rest | DuckDB [30478](https://github.com/duckdb/duckdb/pull/30478): the field's bounds are unknown then |
| An offset that ends in a colon was read past its end | DuckDB `48b9a76126` |

## What was checked

- **Run here:** iceblood `9c26148` and DuckDB 2.0.1, on made-up data, one machine, one local file. No remote runs: the gain in bytes of 1 to 4 is measured, the gain in time isn't.
- **Read in source at the commits above:** ClickHouse's literal extraction and bit streams; DuckDB's preimage rule, case statistics, JSON executors, variant writer and row patterns; StarRocks' `ShareJsonParseRule` and Flat JSON; Velox's peeling and memoization; DataFusion's short circuits and preimages; arrow-rs' `LIKE`.
- **Papers and posts, authors' numbers:** Maxson, JSON Tiles, Sparser, Parabix, BLARE, REI, string fingerprints, FSST `LIKE`, ROVEC, Riedl et al., GitHub's case folding, DataFusion 55's notes, Loughran, and the S3 Tables test. Some were read through summaries, not in full.
- **Closed source:** Snowflake, Databricks and Photon. Only their documentation and posts.
- **Not read:** Trino's matcher, the papers on simdjson's On-Demand mode and Mison in full.
- **Prototype limits:** literals and alternations were written by hand, not extracted from the pattern, and the bit streams don't handle non-ASCII letters. The path sidecar was measured only by size.
