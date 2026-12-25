# Window functions

Window functions compute a value for each row from the rows of its partition. Every [aggregate](aggregate.md) can be used as one, too.

```text
function(arguments [ORDER BY ..] [IGNORE NULLS]) [FILTER (WHERE condition)]
  OVER ([PARTITION BY key, ..] [ORDER BY key, ..]
        [ROWS | RANGE | GROUPS frame [EXCLUDE ..]])
```

Ranking functions, `lag`, `lead` and `fill` look at the whole partition; `first_value`, `last_value` and `nth_value` at the frame, which by default ends at the current row and its peers. An `ORDER BY` inside the call orders rows for that call alone; rows it leaves equal follow the window's order. Offsets and counts, such as those of `lag`, `nth_value`, `ntile` and `max(x, n)`, can be expressions of the row. `QUALIFY` filters by window results. See [queries](../queries.md) for frames and named windows.

The examples use this table:

```sql
CREATE TABLE results (team VARCHAR, day INTEGER, score INTEGER);
INSERT INTO results VALUES
  ('a', 1, 10), ('a', 2, NULL), ('a', 3, 30),
  ('b', 1, 20), ('b', 2, 20), ('b', 3, 50);
```

## Ranking

### row_number

`row_number() → BIGINT`

Number of the row in its partition, from 1. Tied rows get different numbers in an arbitrary order.

```sql
SELECT team, day, row_number() OVER (PARTITION BY team ORDER BY day DESC) AS n
FROM results ORDER BY ALL;
```

```text
┌─────────┬───────┬───────┐
│  team   │  day  │   n   │
│ varchar │ int32 │ int64 │
├─────────┼───────┼───────┤
│ a       │     1 │     3 │
│ a       │     2 │     2 │
│ a       │     3 │     1 │
│ b       │     1 │     3 │
│ b       │     2 │     2 │
│ b       │     3 │     1 │
└─────────┴───────┴───────┘
```

### rank

`rank() → BIGINT`

Rank with gaps: one more than the number of rows before the first of its peers.

The best results of each team, ties included:

```sql
SELECT team, day, score FROM results WHERE score IS NOT NULL
QUALIFY rank() OVER (PARTITION BY team ORDER BY score DESC) = 1
ORDER BY ALL;
```

```text
┌─────────┬───────┬───────┐
│  team   │  day  │ score │
│ varchar │ int32 │ int32 │
├─────────┼───────┼───────┤
│ a       │     3 │    30 │
│ b       │     3 │    50 │
└─────────┴───────┴───────┘
```

### dense_rank

`dense_rank() → BIGINT`

**Aliases**: `rank_dense`

Rank without gaps: the number of distinct sort keys up to the current row.

The rows with the three highest scores, however many rows share them:

```sql
SELECT score, dense_rank() OVER (ORDER BY score DESC) AS place
FROM results WHERE score IS NOT NULL QUALIFY place <= 3 ORDER BY ALL;
```

```text
┌───────┬───────┐
│ score │ place │
│ int32 │ int64 │
├───────┼───────┤
│    20 │     3 │
│    20 │     3 │
│    30 │     2 │
│    50 │     1 │
└───────┴───────┘
```

### percent_rank

`percent_rank() → DOUBLE`

Relative rank from 0 to 1: `(rank() - 1) / (rows - 1)`.

```sql
SELECT score, percent_rank() OVER (ORDER BY score) AS r
FROM results WHERE score IS NOT NULL ORDER BY ALL;
```

```text
┌───────┬────────┐
│ score │   r    │
│ int32 │ double │
├───────┼────────┤
│    10 │    0.0 │
│    20 │   0.25 │
│    20 │   0.25 │
│    30 │   0.75 │
│    50 │    1.0 │
└───────┴────────┘
```

### cume_dist

`cume_dist() → DOUBLE`

Fraction of the rows of the partition that come before the current row or are its peers.

The fraction of results at or below each score:

```sql
SELECT DISTINCT score, cume_dist() OVER (ORDER BY score) AS fraction
FROM results WHERE score IS NOT NULL ORDER BY ALL;
```

```text
┌───────┬──────────┐
│ score │ fraction │
│ int32 │  double  │
├───────┼──────────┤
│    10 │      0.2 │
│    20 │      0.6 │
│    30 │      0.8 │
│    50 │      1.0 │
└───────┴──────────┘
```

### ntile

`ntile(n BIGINT) → BIGINT`

Splits the partition into `n` buckets whose sizes differ by at most one, and returns the number of the bucket from 1.

The five ranking functions compared:

```sql
SELECT score, rank() OVER w AS rank, dense_rank() OVER w AS dense,
  percent_rank() OVER w AS percent, cume_dist() OVER w AS cume, ntile(2) OVER w AS half
FROM results WHERE score IS NOT NULL
WINDOW w AS (ORDER BY score) ORDER BY score;
```

```text
┌───────┬───────┬───────┬─────────┬────────┬───────┐
│ score │ rank  │ dense │ percent │  cume  │ half  │
│ int32 │ int64 │ int64 │ double  │ double │ int64 │
├───────┼───────┼───────┼─────────┼────────┼───────┤
│    10 │     1 │     1 │     0.0 │    0.2 │     1 │
│    20 │     2 │     2 │    0.25 │    0.6 │     1 │
│    20 │     2 │     2 │    0.25 │    0.6 │     1 │
│    30 │     4 │     3 │    0.75 │    0.8 │     2 │
│    50 │     5 │     4 │     1.0 │    1.0 │     2 │
└───────┴───────┴───────┴─────────┴────────┴───────┘
```

## Offsets

### lag

`lag(value T [, offset BIGINT [, default T]] [IGNORE NULLS]) → T`

Value of the row `offset` rows (1 by default) before the current one in the partition, or `default` (`NULL`) if there is none. With `IGNORE NULLS`, only values that aren't `NULL` count.

```sql
SELECT team, day, score, lag(score) OVER w AS previous,
  lag(score IGNORE NULLS) OVER w AS known, score - lag(score, 1, 0) OVER w AS change
FROM results
WINDOW w AS (PARTITION BY team ORDER BY day)
ORDER BY team, day;
```

```text
┌─────────┬───────┬───────┬──────────┬───────┬────────┐
│  team   │  day  │ score │ previous │ known │ change │
│ varchar │ int32 │ int32 │  int32   │ int32 │ int32  │
├─────────┼───────┼───────┼──────────┼───────┼────────┤
│ a       │     1 │    10 │     NULL │  NULL │     10 │
│ a       │     2 │  NULL │       10 │    10 │   NULL │
│ a       │     3 │    30 │     NULL │    10 │   NULL │
│ b       │     1 │    20 │     NULL │  NULL │     20 │
│ b       │     2 │    20 │       20 │    20 │      0 │
│ b       │     3 │    50 │       20 │    20 │     30 │
└─────────┴───────┴───────┴──────────┴───────┴────────┘
```

### lead

`lead(value T [, offset BIGINT [, default T]] [IGNORE NULLS]) → T`

Value of the row `offset` rows after the current one, or `default`.

```sql
SELECT team, day, lead(day, 1, 99) OVER (PARTITION BY team ORDER BY day) AS next
FROM results
ORDER BY team, day;
```

```text
┌─────────┬───────┬───────┐
│  team   │  day  │ next  │
│ varchar │ int32 │ int32 │
├─────────┼───────┼───────┤
│ a       │     1 │     2 │
│ a       │     2 │     3 │
│ a       │     3 │    99 │
│ b       │     1 │     2 │
│ b       │     2 │     3 │
│ b       │     3 │    99 │
└─────────┴───────┴───────┘
```

## Values of the frame

### first_value

`first_value(value T [IGNORE NULLS]) → T`

Value of the first row of the frame.

The change since the first day:

```sql
SELECT day, score, score - first_value(score) OVER (ORDER BY day) AS change
FROM results WHERE team = 'b' ORDER BY day;
```

```text
┌───────┬───────┬────────┐
│  day  │ score │ change │
│ int32 │ int32 │ int32  │
├───────┼───────┼────────┤
│     1 │    20 │      0 │
│     2 │    20 │      0 │
│     3 │    50 │     30 │
└───────┴───────┴────────┘
```

### last_value

`last_value(value T [IGNORE NULLS]) → T`

Value of the last row of the frame. With the default frame that is the current row or its last peer; for the last row of the partition, use `ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING`.

The default frame against the whole partition:

```sql
SELECT day, last_value(score) OVER (ORDER BY day) AS so_far,
  last_value(score) OVER (ORDER BY day ROWS BETWEEN UNBOUNDED PRECEDING
    AND UNBOUNDED FOLLOWING) AS final
FROM results WHERE team = 'b' ORDER BY day;
```

```text
┌───────┬────────┬───────┐
│  day  │ so_far │ final │
│ int32 │ int32  │ int32 │
├───────┼────────┼───────┤
│     1 │     20 │    50 │
│     2 │     20 │    50 │
│     3 │     50 │    50 │
└───────┴────────┴───────┘
```

### nth_value

`nth_value(value T, n BIGINT [IGNORE NULLS]) → T`

Value of the `n`th row of the frame, from 1, or `NULL` if the frame has fewer.

The three compared:

```sql
SELECT team, day, first_value(day) OVER w AS first,
  last_value(day) OVER w AS last, nth_value(day, 2) OVER w AS second
FROM results
WINDOW w AS (PARTITION BY team ORDER BY day
  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING)
ORDER BY team, day;
```

```text
┌─────────┬───────┬───────┬───────┬────────┐
│  team   │  day  │ first │ last  │ second │
│ varchar │ int32 │ int32 │ int32 │ int32  │
├─────────┼───────┼───────┼───────┼────────┤
│ a       │     1 │     1 │     3 │      2 │
│ a       │     2 │     1 │     3 │      2 │
│ a       │     3 │     1 │     3 │      2 │
│ b       │     1 │     1 │     3 │      2 │
│ b       │     2 │     1 │     3 │      2 │
│ b       │     3 │     1 │     3 │      2 │
└─────────┴───────┴───────┴───────┴────────┘
```

## Interpolation

### fill

`fill(value T) → T`

Replaces `NULL` by linear interpolation between the nearest values before and after, by distance in the `ORDER BY` key, which must be numeric or temporal. Outside of the known values, it extrapolates.

```sql
SELECT day, score, fill(score) OVER (ORDER BY day) AS filled
FROM results WHERE team = 'a' ORDER BY day;
```

```text
┌───────┬───────┬────────┐
│  day  │ score │ filled │
│ int32 │ int32 │ int32  │
├───────┼───────┼────────┤
│     1 │    10 │     10 │
│     2 │  NULL │     20 │
│     3 │    30 │     30 │
└───────┴───────┴────────┘
```
