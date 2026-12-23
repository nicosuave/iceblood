# Functions

iceblood has nearly all of DuckDB 2.0.1's functions: [the list](functions-list.md) names them, and those still missing.
Answers follow DuckDB's to the last digit, nulls and errors included, and are
[compared with it on random calls](../tests/functions).

## Adding one

- A function of one row whose types are fixed is a line in [`pkg/engine/functions.blood`](../pkg/engine/functions.blood): its names, a
  letter per argument, its result and what runs it.
- If it works on strings it is a `Word` in [`pkg/exec/functions.blood`](../pkg/exec/functions.blood), with a case in `word_call`.
  Calls with one varying string run once per distinct string.
- **A family of functions gets files of its own**, so that two people adding functions don't meet in the same ones. `Word` has one
  member for each family, such as `.Bit(BitCall)`: the calls, why they refuse and what runs them are in
  [`pkg/exec/bits.blood`](../pkg/exec/bits.blood), and what binds them is in [`pkg/engine/bits.blood`](../pkg/engine/bits.blood).
  Its random calls are a file in [`tests/functions/sets`](../tests/functions/sets), and its tests a file beside the code.
- `Func.traits` says whether it is null for a null, whether it can fail, and whether it is a few instructions on numbers or a call
  of a routine. The planner asks it before it moves a filter past a join, since a function that fails must not see rows that
  the query would have dropped. The rest is there so that compiled code can use the same table later ([X1](research.md)).
- A function that is a mix of others becomes that mix in `bind_call`.
- An aggregate that is arithmetic on others is a line of SQL in [`pkg/engine/mixes.blood`](../pkg/engine/mixes.blood). One that needs
  something of its own per group is an `AggKind`, with what it keeps in [`pkg/exec/state.blood`](../pkg/exec/state.blood) and the
  same for windows in `Running`. Merging two states must give what one pass gives.
- One on JSON is a `JsonOp` in [`pkg/exec/json.blood`](../pkg/exec/json.blood), with its names in [`pkg/engine/json.blood`](../pkg/engine/json.blood).
  Reading, paths and writing are in [`pkg/json`](../pkg/json).
- One that is arithmetic on up to three numbers is a [`Maths`](../pkg/exec/numbers.blood), which runs a batch at a time, with its names in
  [`pkg/engine/numbers.blood`](../pkg/engine/numbers.blood). Sines, logarithms and the like are in [`pkg/reals`](../pkg/reals), whose tables
  [`real_tables.py`](../tests/functions/real_tables.py) writes.
- One of dates and times that is arithmetic on up to three numbers is a [`Moment`](../pkg/exec/moments.blood), which runs a batch at a time.

- One that gives something else each time is a [`Draw`](../pkg/exec/chance.blood). Two calls are never taken for one, and the planner keeps their
  column where it is ([`chance.blood`](../pkg/engine/chance.blood)), so that everything that reads it sees the same values.
- One that takes any number of arguments of any type, as `format` does, is a `Word` for which `gathers` is true.

## Where we differ on purpose

- Whole numbers are BIGINT throughout, so functions that take an INTEGER in DuckDB (`chr`, `lpad`, `to_base`) take a BIGINT column too, and
  `typeof(1)` is `BIGINT`. Results that need more than 64 bits have up to 128, so `<<`, `lcm`, `gcd`, `@` and `round_even` give the number where
  DuckDB reports that it doesn't fit a BIGINT. `bit_count` of a negative number counts 64 bits, whatever its size.
- `sin`, `ln`, `exp`, `pow` and their kin give the double nearest to the true answer (all but `lgamma` and, about once in 5,000 times, `pow`, which
  can be the one next to it). DuckDB gives what the system's C library does. With glibc that is the same for nearly all `sin`, `cos`,
  `exp` and `ln`, and 3 to 5 units off in the last place for some `sinh`, `cbrt`, `gamma` and others.
- There is one zero and one NaN: `-0.0` shows as `0.0`, `signbit(-0.0)` is false, and NaN never has a sign.
- `trunc` and `round_even` of a decimal need a constant number of places.
- `left`, `right` and `substring` take lengths past 4,294,967,295, which DuckDB refuses. They can't fail, so filters with them can
  be moved freely.
- A bare `x::ENUM(..)` is refused, since no table has enums; functions of enums take it. `union_tag` gives text.
- Text is cast to a list, a struct or a map as DuckDB reads it, quotes, backslashes and `(1, 'a')` for a struct included. Text in a list of
  unions has to have a member that is text.
- `element_at` takes lists as well as maps, and a cast to a STRUCT gives the fields the case that the type has them in.
- `list_distinct` and `list_intersect` keep the order of the list, where DuckDB has that of its hash table.
- `bit_and`, `bit_or` and `bit_xor` take numbers of up to 64 bits and refuse longer ones. `geomean`, `wavg` and the `regr_` aggregates
  also take `FILTER`, and `wavg` works over windows.
- A BIT value made from an INTEGER column has the 64 digits of a BIGINT, and one made from a FLOAT those of a DOUBLE. A BIT of 32 digits becomes a number
  from 0 up, as it does for DuckDB's `::BIGINT`. BIT values have up to 100,000,000 digits, and are only for queries: tables, lists and structs
  can't hold them, and `COPY` writes them as text. `bitstring_agg` needs the least and the greatest number, which DuckDB can also take from statistics.
- `fill` of whole numbers gives the number where DuckDB leaves a null because it leaves the column's type. `lttb` always gives DOUBLE for y.
- Moments that leave the range of a TIMESTAMP in `date_trunc`, `date_diff`, `date_sub` or `time_bucket` stay at its end, where DuckDB
  gives an error. That is past the year 294,000. It leaves these unable to fail.
- [Intervals](../pkg/exec/intervals.blood) are months, days and microseconds, and equal when they are as long with months of 30 days, as in
  DuckDB. Of equal ones in a group, or for `min` and `greatest`, any may be shown. `avg` of them is right to the microsecond,
  where DuckDB can be off by as many as there are values, and `greatest` and `least` are right where DuckDB compares months before days. They
  can't be written to tables or Parquet files, and in JSON and variants they are text. `hash` doesn't take them. In Arrow they are `month_day_nano`.
- `strptime` can't read names of time zones. The session's time zone is always UTC.
- JSON follows DuckDB's own extension, its order of keys, its repeated keys and its error messages included. Where we differ:
  `json_pretty` indents numbers past 64 bits like the rest, a list with nulls becomes `[null]` where DuckDB writes `[NULL]` and can't read it
  back, `json_group_array` and its kin take `ORDER BY`, `DISTINCT` and `FILTER`, a wrong constant path is an error even when no row
  is read, functions that look at a whole document refuse one that is over 1,000 levels deep, and unsigned and 128-bit types in a structure given to
  `from_json` are decimals. FLOAT is a double here and so has fewer digits,
  and `json_each` has no `rowid`. `read_json` and its kin are described in [JSON files](json.md).
- `j -> 'a' = 1` means `j -> ('a' = 1)`, as in DuckDB, since `->` was once its sign for lambdas. `->>` binds closer.
- Regular expressions are [our own](../pkg/regex), written after RE2, which DuckDB uses, and find the same matches. `\C` isn't there.
  A pattern that is wrong always fails, and `(?:)` before a text in a pattern changes nothing, where DuckDB then only finds it at the start.
- `median`, `quantile` and `mad` over groups gather a group's values and work on [the list](../pkg/exec/statistics.blood). `mode`, `entropy`,
  `histogram` and `approx_top_k` [count each value first](../pkg/engine/counts.blood) where the other aggregates of the query allow it, and are
  slower beside `avg`, `stddev` or a DISTINCT. Shares have to be constants. Of values with equal counts `mode` gives any, as DuckDB does, or the
  first if the rows are in order. `entropy` can differ in its last digit, since it adds up in the order of a hash table.
- `is_histogram_other_bin(2147483647)` is false, as INTEGERs are BIGINTs here.
- `histogram` with bins counts what is above them under 9223372036854775807 for an INTEGER too.
- [`approx_count_distinct` and `approx_quantile`](../pkg/exec/sketch.blood) are nearer to the truth than DuckDB's: exact up to 512 different
  values and then off by about 1.6% (DuckDB: 13%), and within about 0.1% of the rows. `approx_top_k` and `reservoir_quantile` are exact.
- `TRY_CAST` knows how much an INTEGER, SMALLINT or TINYINT holds, though what it gives is a BIGINT as everywhere. `CAST` doesn't check it.
- `range` and `generate_series` give lists of up to 400 million elements, and tables of up to a trillion rows. A step of 0 gives no rows,
  where DuckDB refuses it for a table. Steps in time are constant intervals.
- `hash` gives DuckDB's numbers, but a column of INTEGER is hashed as the BIGINT it is here, which is another number below 0. Lists, structs,
  maps and intervals can't be hashed. `md5_number` needs 128 bits without a sign, so there are only its two halves.
- `random`, `uuid` and `uuidv7` draw from the same generator as DuckDB, each worker a sequence of its own. `setseed` holds for the calls after it in
  its own statement, as in `select setseed(0.5), random()`, since a statement is all there is here. With one worker the numbers are then those that
  DuckDB gives with one thread after a statement with `setseed`. With more, which rows get which numbers depends on timing. Without `setseed`
  the seed comes from the operating system. The time in a `uuidv7` is when the query began.
- `format` and `printf` write the digits that a number has. DuckDB's `{:f}` can make up those after about the 20th from 1e45 up, and with `#` it
  writes the point twice when there is nothing after it. Dates, lists and the like are written as text.
- `switch` takes maps whose values are columns too. `equi_width_bins` takes constant numbers, not dates or times.
- [The list](functions-list.md) isn't part of the change. It is written again from main afterwards.
