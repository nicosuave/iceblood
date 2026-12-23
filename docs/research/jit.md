# JIT and SQL functions: assessment

As of 23 December 2026, measured at commit `beb8fc2`. What is built is tracked in [research.md](../research.md#expressions-and-functions), not here.

**In short.** Pure Blood can generate and run machine code, but a JIT isn't worth building yet. Even an infinitely fast one for number and date expressions would save 0.6% of CPU on TPC-H and 1.9% on TPC-DS. New functions don't need one either.

- [Recommendation](#recommendation)
- [Feasibility](#feasibility)
- [Where the CPU goes](#where-the-cpu-goes)
- [What other engines decided](#what-other-engines-decided)
- [Function gap](#function-gap)
- [Limits](#limits)

## Recommendation

1. **Add the missing functions in the present design, most used first.** They are ordinary compiled Blood loops. Describe each one once, in a table with its name, arguments, types and loop, instead of touching several places per function.
2. **Fix the slow loops found here:** year and month extraction, decimal-to-double conversion, and text functions over mostly unique strings.
3. **Add a few combined loops** for common shapes, such as `sum(a * (1 - b))` and conditional sums.
4. **Revisit a JIT when expressions take 20% to 30% of CPU in real queries.** That threshold is a judgement, not a measured break-even point. Expression-heavy queries already get there, but cheaper fixes come first.

## Feasibility

It works on Linux x86-64. A throwaway compiler of about 290 lines of Blood turned small expressions into AVX2 or AVX-512 loops, ran them, and got the same sums as the engine. Each loop was 336 to 592 bytes and took 2.2 to 2.7 microseconds to make, including `mmap` and `mprotect`. Memory was never writable and executable at once. Blood calls the code through an `extern service` with the symbol `@indirect`, which the package must list under `ffi`.

Picoseconds per row on one thread, with inputs in cache, batches of 4,096 rows and no nulls:

| Expression | Engine today | Combined loop, compiled ahead | Generated, AVX2 | Generated, AVX-512 |
|---|---:|---:|---:|---:|
| `sum(p*(100-d)), sum(p*(100-d)*(100+t))` | 1,480 to 2,000 | 890 (524 built for AVX-512) | 885 | 603 |
| A 10-step arithmetic expression | 2,900 to 3,600 | not tried | ran out of registers | 1,250 |
| Conditional sum with three comparisons | 2,450 to 2,580 | not tried | ran out of registers | 537 |

Generated code is 2 to 5 times faster on the arithmetic itself. Most of that comes from doing several steps in one loop, which a loop compiled ahead can also do when the shape is known.

**Platforms.** Only Linux x86-64 was run.

| Platform | What it takes |
|---|---|
| Mac, Apple silicon | `MAP_JIT`, write protection switched per thread, an instruction cache flush. Under Hardened Runtime also the `allow-jit` entitlement ([Apple](https://developer.apple.com/documentation/apple-silicon/porting-just-in-time-compilers-to-apple-silicon)). Blood's compiler does this in Blood: `compiler/dev/wx.blood` |
| Linux arm64 | A second code generator. Blood's compiler has an assembler: `compiler/asm/arm64.blood`. Its x86-64 one has no AVX |
| Windows | `VirtualAlloc`, `VirtualProtect`, `FlushInstructionCache`. Fails if the process forbids dynamic code ([Microsoft](https://learn.microsoft.com/en-us/windows/win32/api/winnt/ns-winnt-process_mitigation_dynamic_code_policy)). No ready-made Blood code was found |
| Locked-down Linux | Executable memory may be refused, so today's loops must stay |

**Smallest useful version.** Number arithmetic, comparisons, CASE and sums within one pipeline, on x86-64 with AVX2 and on arm64. It also needs spilling, nulls, today's slower path on overflow, a cache of generated code, a switch between batches once a query proves long enough ([HyPer](https://db.in.tum.de/~leis/papers/adaptiveexecution.pdf)), and random tests of both paths. Probably a few thousand lines. This is an estimate: Umbra's own generators are 5,300 lines for x86-64 and 8,000 for arm64, and cover far more ([LingoDB paper](https://www.vldb.org/2026/Workshops/VLDB-Workshops-2026/ADMS/ADMS26_2.pdf)).

## Where the CPU goes

`perf` over all queries at SF10, warm local files, 4 threads:

| Work | TPC-H (22) | TPC-DS (99) |
|---|---:|---:|
| Decompression | 52.0% | 16.8% |
| Decoding and scan filters | 21.0% | 29.6% |
| Joins, grouping, sorting, moving rows | 13.6% | 28.8% |
| System calls and libc | 9.0% | 15.3% |
| Updating sums, counts and averages | 1.5% | 4.3% |
| Text expressions | 1.6% | 1.1% |
| Number and date expressions | 0.6% | 1.9% |
| Other | 0.7% | 2.2% |

Compiling the sums as well would raise the ceiling to 2.1% and 6.2%. Compiling whole queries, as Umbra does, could also touch joins, grouping and filters, but that is a different engine. The highest shares of number and date expressions in one query are 5.3% in TPC-H (Q1) and 19.1% in TPC-DS (Q99).

The benchmarks use few functions, so five queries over TPC-H `lineitem` at SF10 were run too, best of 3, against DuckDB 2.0.1:

| Query | iceblood | DuckDB | Share in expressions | Main cost |
|---|---:|---:|---:|---|
| TPC-H Q1 | 446 to 626 ms | 826 to 1,024 ms | 5% | |
| Business metrics by month | 900 to 1,316 ms | 1,087 ms | 50% | `date_part`, 26% |
| Arithmetic on doubles | 945 ms | 622 ms | 52% | Decimal to double in `Reg.convert`, 35% |
| Text functions on comments | 12.8 to 18.9 s | 5.4 s | 46% | Storing each new string (`grow_to`), a further 29% |
| Long calculations | 720 to 816 ms | 1,096 ms | 44% | |

The two losses come from slow loops, not from the lack of a JIT.

**A cheaper fix, tried, not merged.** `date_part` finds year and month with divisions that don't vectorize. The formula of Neri and Schneider without them took the metrics query from 900 to 664 ms, and `sum(year * month)` from 285 to 56 ms. It was right for every day from year 0 to 9999. Its multiply-and-shift steps are `* 963315390 >> 47` for the century, `* 2939745 >> 32` for the year in it, and `* 382995695 >> 52`.

## What other engines decided

| Engine | Decision | What it teaches |
|---|---|---|
| DuckDB | No JIT: queries are [still interpreted](https://duckdb.org/why_duckdb), and main at 5b661ff has none | Fast batch loops are enough to compete, without depending on a compiler |
| ClickHouse | LLVM for expressions, aggregates and sorting, [on by default](https://clickhouse.com/docs/reference/settings/session-settings/compile) after 3 uses; regular expressions since 26.7 | A steady stream of fixes: wrong results (CH 132041, 129166, 123186, 114168, 118363), unbounded memory (CH 129529), 0.75 s of compiling in a query that takes 8 ms (CH 134673) |
| DataFusion | Built one with Cranelift in 2022, [removed it in 2023](https://github.com/apache/datafusion/pull/6164) | Rarely used, and slower because generated code couldn't inline the engine's own functions |
| Umbra | Compiles whole queries with its own generator | TPC-DS SF10: its own generator took 0.06 s to compile and 4.83 s to run, optimized LLVM 11.36 s and 4.12 s, its interpreter 0.03 s and 15.40 s ([paper](https://home.cit.tum.de/~engelke/pubs/2403-cgo.pdf)) |
| LingoDB | Added a [fast generator](https://www.vldb.org/2026/Workshops/VLDB-Workshops-2026/ADMS/ADMS26_2.pdf) beside LLVM | Generates code 16 to 19 times faster than unoptimized LLVM, for up to 26% slower code |
| Redshift | [FastCompose](https://www.vldb.org/pvldb/vol19/p3996-govindaraju.pdf) starts on operators compiled ahead, and compiles in the background | Compiled-ahead pieces alone were 12% to 63% slower. Nested expressions are their main weakness |

A [study of both styles](https://ir.cwi.nl/pub/28470/28470.pdf) in one test system found them quite close overall: compiled code won by up to 74% on TPC-H Q1, batch loops by up to 32% on joins. [Copy-and-patch](https://arxiv.org/pdf/2011.13127) needs Clang when the engine is built, which conflicts with this repository being pure Blood.

## Function gap

iceblood has 71 of DuckDB 2.0.1's 527 functions: 9 of 64 aggregates, 54 of 389 scalar functions and 8 of 78 macros. Aliases count once; collations and Postgres catalog functions are left out. Each was checked by calling it.

The order below weighs how often names appear in public SQL files on GitHub against how common the need is in analytics. The counts lean towards Postgres and MySQL scripts, and are left out for names that are ordinary words (left, right, position, now, log).

| Order | Group | Missing | SQL files on GitHub |
|---:|---|---|---|
| 1 | Everyday text | left, right, position, strpos, split_part, reverse, repeat, lpad, rpad, concat_ws, chr, ascii, translate, two-argument trim | reverse 148,480; lpad 52,928; split_part 33,673; concat_ws 31,424 |
| 2 | Everyday dates | current_date, now, date_diff, date_add, date_trunc by hour, week parts, make_date, to_timestamp, strftime, strptime | current_date 194,048; datediff 84,480; strftime 74,752; to_timestamp 66,816 |
| 3 | Collecting aggregates | string_agg, array_agg, bool_or, bool_and, count_if, arg_max, arg_min, last | array_agg 68,352; string_agg 54,080; arg_max 19,520; bool_or 15,424 |
| 4 | Regular expressions | regexp_replace, regexp_extract, regexp_matches, `~`, SIMILAR TO | regexp_replace 77,010; regexp_extract 10,288; regexp_matches 7,216 |
| 5 | Safe casts and series | TRY_CAST, generate_series, round to a computed number of digits | generate_series 69,248; try_cast 21,312 |
| 6 | JSON | json_extract, `->`, `->>` and the rest | json_extract 46,912 |
| 7 | Statistics | median, quantiles, mode, approx_count_distinct, stddev_pop, var_pop, corr | percentile_cont 19,072; stddev_pop 2,780; approx_count_distinct 720 |
| 8 | Hashes, logs and the rest | md5, sha256, hash, log10, log2, trigonometry, bit operations, nth_value | md5 95,360; nth_value 2,864 |

**How they fit each design.** Text, dates, JSON and hashes are one compiled loop each; generated code would call the same loop. Aggregates are one state and one update loop, and only simple sums and counts would gain. A JIT helps chains of cheap arithmetic, where today each step is its own loop. Regular expressions are a separate project. Every function a JIT covers needs a normal version too, with identical answers, so it adds work per function.

## Limits

- Generated code was never run on arm64, Mac or Windows.
- The experiment had no nulls and no spilling, so a real JIT would gain somewhat less than its best numbers.
- CPU shares come from warm local files. Reading from S3 adds network and TLS work, which makes the share of expressions smaller still.
- The machine was a shared 4-core cloud VM whose timings drift.
- Results of other engines are their authors' own.
- GitHub counts are search estimates and say nothing about how often a query runs.
