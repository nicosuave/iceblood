# List functions

Functions over lists (`T[]`). Fixed-size arrays (`T[n]`) are accepted by all of them and behave as lists. Indexes start at 1, and negative ones count from the end. Most functions exist under a `list_` and an `array_` name that do the same. A `NULL` list gives `NULL`, except where noted.

Lambdas are written `lambda x: x + 1`, and with a second parameter for the 1-based index, `lambda x, i: x + i`. They can use columns of the query. A list comprehension, `[x * 2 for x in l if x > 1]`, combines `list_transform` and `list_filter`. `random()`, `uuid()`, and `nextval()` in a lambda give a new value for each element.

## Construction

### list_value

`list_value(value T, ...) → T[]`

**Aliases**: `list_pack`

Creates a list of its arguments, like `[a, b]`.

```sql
SELECT list_value(1, 2, 3);  -- [1, 2, 3]
```

### array_value

`array_value(value T, ...) → T[]`

Same as `list_value`. In DuckDB, it creates an array of fixed size.

```sql
SELECT array_value(1, 2);  -- [1, 2]
```

### range

`range([start BIGINT,] stop BIGINT [, step BIGINT]) → BIGINT[]`<br>
`range(start TIMESTAMP, stop TIMESTAMP, step INTERVAL) → TIMESTAMP[]`

List of numbers or times from `start` (0 by default) up to but not including `stop`. In `FROM`, it is a table with one column, `range`.

```sql
SELECT range(5);          -- [0, 1, 2, 3, 4]
SELECT range(10, 0, -3);  -- [10, 7, 4, 1]
```

```sql
SELECT * FROM range(DATE '2026-01-01', DATE '2026-04-01', INTERVAL 1 MONTH);
```

```text
┌─────────────────────┐
│        range        │
│      timestamp      │
├─────────────────────┤
│ 2026-01-01 00:00:00 │
│ 2026-02-01 00:00:00 │
│ 2026-03-01 00:00:00 │
└─────────────────────┘
```

### generate_series

`generate_series([start BIGINT,] stop BIGINT [, step BIGINT]) → BIGINT[]`<br>
`generate_series(start TIMESTAMP, stop TIMESTAMP, step INTERVAL) → TIMESTAMP[]`

Like `range`, but includes `stop`. In `FROM`, the column is `generate_series`.

```sql
SELECT generate_series(1, 5);      -- [1, 2, 3, 4, 5]
SELECT generate_series(0, 10, 5);  -- [0, 5, 10]
```

### generate_subscripts

`generate_subscripts(list T[], dimension BIGINT) → BIGINT`

One row for each index of the list. `dimension` must be 1.

```sql
SELECT unnest(['a', 'b']) AS value, generate_subscripts(['a', 'b'], 1) AS i;
```

```text
┌─────────┬───────┐
│  value  │   i   │
│ varchar │ int64 │
├─────────┼───────┤
│ a       │     1 │
│ b       │     2 │
└─────────┴───────┘
```

## Access and slicing

### list_extract

`list_extract(list T[], index BIGINT) → T`

**Aliases**: `list_element`, `array_extract`

The element at `index`, or `NULL` out of range. The operator form is `list[index]`. Strings and structs work too.

```sql
SELECT list_extract([10, 20, 30], 2);  -- 20
SELECT [10, 20, 30][-1];               -- 30
SELECT [10, 20, 30][7];                -- NULL
```

### list_slice

`list_slice(list T[], begin BIGINT, end BIGINT [, step BIGINT]) → T[]`

**Aliases**: `array_slice`

Elements `begin` to `end`, both inclusive. The operator form is `list[begin:end:step]`, where bounds can be left out (with a step, `-` stands for a missing end). A negative step reverses.

```sql
SELECT list_slice([1, 2, 3, 4, 5], 2, 4);  -- [2, 3, 4]
SELECT [1, 2, 3, 4, 5][:-2];               -- [1, 2, 3, 4]
SELECT [1, 2, 3, 4, 5][1:-:2];             -- [1, 3, 5]
```

### list_select

`list_select(list T[], indexes BIGINT[]) → T[]`

**Aliases**: `array_select`

The elements at `indexes`, in that order.

```sql
SELECT list_select(['a', 'b', 'c'], [3, 1]);  -- [c, a]
```

### list_where

`list_where(list T[], mask BOOLEAN[]) → T[]`

**Aliases**: `array_where`

The elements whose entry in `mask` is true.

```sql
SELECT list_where(['a', 'b', 'c'], [true, false, true]);  -- [a, c]
```

| Function | Returns | Description | Example |
|---|---|---|---|
| `list_first(list)` | T | First element | `list_first([10, 20, 30])` → `10` |
| `list_last(list)` | T | Last element | `list_last([10, 20, 30])` → `30` |
| `list_any_value(list)` | T | First element that isn't `NULL` | `list_any_value([NULL, 20, 30])` → `20` |

## Modification

### list_append

`list_append(list T[], value T) → T[]`

**Aliases**: `array_append`, `array_push_back`

Adds an element at the end. A `NULL` list counts as empty.

```sql
SELECT list_append([1, 2], 3);  -- [1, 2, 3]
```

### list_prepend

`list_prepend(value T, list T[]) → T[]`

**Aliases**: `array_prepend`

Adds an element at the start.

```sql
SELECT list_prepend(0, [1, 2]);  -- [0, 1, 2]
```

### array_push_front

`array_push_front(list T[], value T) → T[]`

Adds an element at the start, with the list as the first argument.

```sql
SELECT array_push_front([1, 2], 0);  -- [0, 1, 2]
```

### array_pop_back

`array_pop_back(list T[]) → T[]`

The list without its last element.

```sql
SELECT array_pop_back([1, 2, 3]);  -- [1, 2]
```

### array_pop_front

`array_pop_front(list T[]) → T[]`

The list without its first element.

```sql
SELECT array_pop_front([1, 2, 3]);  -- [2, 3]
```

### list_concat

`list_concat(list T[], ...) → T[]`

**Aliases**: `list_cat`, `array_concat`, `array_cat`

Concatenates lists. `NULL` lists are skipped; the operator `||` gives `NULL` for them.

```sql
SELECT list_concat([1, 2], [3], NULL);  -- [1, 2, 3]
```

### list_resize

`list_resize(list T[], size BIGINT [, value T]) → T[]`

**Aliases**: `array_resize`

Truncates or extends the list to `size` elements, filling with `value` or `NULL`.

```sql
SELECT list_resize([1, 2, 3], 5, 0);  -- [1, 2, 3, 0, 0]
SELECT list_resize([1, 2, 3], 2);     -- [1, 2]
```

### flatten

`flatten(lists T[][]) → T[]`

Concatenates the inner lists. Only one level is removed.

```sql
SELECT flatten([[1, 2], [3], []]);  -- [1, 2, 3]
```

### list_zip

`list_zip(list, ... [, truncate BOOLEAN]) → STRUCT[]`

**Aliases**: `array_zip`

Combines lists into a list of structs, position by position. The structs have unnamed fields. Shorter lists are filled with `NULL`, or longer ones cut if `truncate` is true.

```sql
SELECT list_zip([1, 2], ['a', 'b']);      -- [(1, a), (2, b)]
SELECT list_zip([1, 2, 3], ['a'], true);  -- [(1, a)]
```

## Search and set operations

### list_contains

`list_contains(list T[], value T) → BOOLEAN`

**Aliases**: `list_has`, `array_contains`, `array_has`

Whether the list has the value. Searching for `NULL` gives `NULL`; `list_position` can find it. `value IN list` is the operator form.

```sql
SELECT list_contains([1, 2, NULL], 2);  -- true
SELECT list_contains([1, 2, NULL], 3);  -- false
```

### list_position

`list_position(list T[], value T) → INTEGER`

**Aliases**: `list_indexof`, `array_position`, `array_indexof`

Index of the first occurrence, or `NULL` if there is none. Finds `NULL` too.

```sql
SELECT list_position(['a', 'b', 'b'], 'b');  -- 2
SELECT list_position(['a', 'b'], 'c');       -- NULL
```

### list_has_any

`list_has_any(a T[], b T[]) → BOOLEAN`

**Aliases**: `array_has_any`

Whether the lists have an element in common. The operator form is `a && b`. `NULL` elements are ignored.

```sql
SELECT list_has_any([1, 2, 3], [3, 4]);  -- true
```

### list_has_all

`list_has_all(a T[], b T[]) → BOOLEAN`

**Aliases**: `array_has_all`

Whether every element of `b` that isn't `NULL` is in `a`. The operator forms are `a @> b` and `b <@ a`.

```sql
SELECT list_has_all([1, 2, 3], [3, 1]);  -- true
SELECT list_has_all([1, 2, 3], [3, 4]);  -- false
```

### list_intersect

`list_intersect(a T[], b T[]) → T[]`

**Aliases**: `array_intersect`

Distinct elements that are in both lists, in the order of `a`.

```sql
SELECT list_intersect([3, 1, 2, 3], [3, 2, 5]);  -- [3, 2]
```

### list_distinct

`list_distinct(list T[]) → T[]`

**Aliases**: `array_distinct`

Distinct elements without `NULL`, in the order of their first occurrence.

```sql
SELECT list_distinct([2, 1, 2, NULL]);  -- [2, 1]
```

### list_unique

`list_unique(list T[]) → UBIGINT`

**Aliases**: `array_unique`

Number of distinct elements without `NULL`.

```sql
SELECT list_unique([2, 1, 2, NULL]);  -- 2
```

### array_length

`array_length(list T[] [, dimension BIGINT]) → BIGINT`

**Aliases**: `list_length`

Number of elements, `NULL` elements included. `dimension` can only be 1. [`len`](text.md#length) does the same.

```sql
SELECT array_length([1, NULL, 3]);  -- 3
```

## Sorting

### list_sort

`list_sort(list T[] [, order VARCHAR [, nulls VARCHAR]]) → T[]`

**Aliases**: `array_sort`

Sorts by `order` (`'ASC'` or `'DESC'`) and `nulls` (`'NULLS FIRST'` or `'NULLS LAST'`), which default to the session's settings. Both must be constants.

```sql
SELECT list_sort([3, NULL, 1, 2]);                         -- [1, 2, 3, NULL]
SELECT list_sort([3, NULL, 1, 2], 'DESC', 'NULLS FIRST');  -- [NULL, 3, 2, 1]
```

### list_reverse_sort

`list_reverse_sort(list T[] [, nulls VARCHAR]) → T[]`

**Aliases**: `array_reverse_sort`

Sorts in the reverse of the default order.

```sql
SELECT list_reverse_sort([3, 1, 2]);  -- [3, 2, 1]
```

### list_grade_up

`list_grade_up(list T[] [, order VARCHAR [, nulls VARCHAR]]) → BIGINT[]`

**Aliases**: `array_grade_up`, `grade_up`

The indexes that would sort the list.

```sql
SELECT list_grade_up([30, 10, 20]);  -- [2, 3, 1]
```

### list_reverse

`list_reverse(list T[]) → T[]`

**Aliases**: `array_reverse`

The elements in reverse order.

```sql
SELECT list_reverse([1, 2, 3]);  -- [3, 2, 1]
```

## Lambda functions

### list_transform

`list_transform(list T[], f LAMBDA) → U[]`

**Aliases**: `list_apply`, `apply`, `array_transform`, `array_apply`

Applies `f` to every element.

```sql
SELECT list_transform([1, 2, 3], lambda x: x * 10);      -- [10, 20, 30]
SELECT list_transform(['a', 'b'], lambda x, i: x || i);  -- [a1, b2]
```

### list_filter

`list_filter(list T[], f LAMBDA) → T[]`

**Aliases**: `filter`, `array_filter`

Keeps the elements for which `f` is true.

```sql
SELECT list_filter([1, 2, 3, 4], lambda x: x % 2 = 0);  -- [2, 4]
```

### list_reduce

`list_reduce(list T[], f LAMBDA [, initial T]) → T`

**Aliases**: `reduce`, `array_reduce`

Combines the elements from left to right with `f(accumulator, element)`, starting from `initial` or the first element. Fails for an empty list without `initial`.

```sql
SELECT list_reduce([1, 2, 3, 4], lambda acc, x: acc * x);      -- 24
SELECT list_reduce(['a', 'b'], lambda acc, x: acc || x, '>');  -- '>ab'
```

## Aggregates of a list

### list_aggregate

`list_aggregate(list T[], name VARCHAR, ...) → type of the aggregate`

**Aliases**: `list_aggr`, `aggregate`, `array_aggregate`, `array_aggr`

Runs the [aggregate function](aggregate.md) `name` over the elements. Further arguments go to the aggregate. The shorthands below exist for the common ones.

```sql
SELECT list_aggregate([1, 2, 4], 'avg');               -- 2.3333333333333335
SELECT list_aggregate(['a', 'b'], 'string_agg', '|');  -- 'a|b'
```

### Shorthands

Like the aggregates, these ignore `NULL` elements.

| Function | Returns | Description | Example |
|---|---|---|---|
| `list_sum(list)` | numeric | Sum | `list_sum([1, 2, NULL, 4])` → `7` |
| `list_product(list)` | DOUBLE | Product | `list_product([2, 3, 4])` → `24.0` |
| `list_avg(list)` | DOUBLE | Mean | `list_avg([1, 2, 6])` → `3.0` |
| `list_count(list)` | BIGINT | Number of elements that aren't `NULL` | `list_count([1, NULL, 4])` → `2` |
| `list_min(list)` | T | Smallest element | `list_min([3, 1, 2])` → `1` |
| `list_max(list)` | T | Largest element | `list_max([3, 1, 2])` → `3` |
| `list_median(list)` | DOUBLE | Median | `list_median([1, 2, 10])` → `2.0` |
| `list_mode(list)` | T | Most frequent element | `list_mode([1, 2, 2])` → `2` |
| `list_mad(list)` | DOUBLE | Median absolute deviation | `list_mad([1, 2, 10])` → `1.0` |
| `list_entropy(list)` | DOUBLE | Entropy in bits | `list_entropy([1, 1, 2, 2])` → `1.0` |
| `list_histogram(list)` | MAP | Count of each value | `list_histogram([1, 2, 2])` → `{1=1, 2=2}` |
| `list_approx_count_distinct(list)` | BIGINT | Approximate number of distinct values | `list_approx_count_distinct([1, 2, 2])` → `2` |
| `list_string_agg(list)` | VARCHAR | Elements joined with commas | `list_string_agg(['a', 'b'])` → `'a,b'` |
| `list_bool_and(list)` | BOOLEAN | Whether all are true | `list_bool_and([true, false])` → `false` |
| `list_bool_or(list)` | BOOLEAN | Whether any is true | `list_bool_or([true, false])` → `true` |
| `list_bit_and(list)` | BIGINT | Bitwise and | `list_bit_and([7, 5])` → `5` |
| `list_bit_or(list)` | BIGINT | Bitwise or | `list_bit_or([4, 1])` → `5` |
| `list_bit_xor(list)` | BIGINT | Bitwise exclusive or | `list_bit_xor([7, 5])` → `2` |
| `list_stddev_samp(list)` | DOUBLE | Sample standard deviation | `list_stddev_samp([1, 2, 3])` → `1.0` |
| `list_stddev_pop(list)` | DOUBLE | Population standard deviation | `list_stddev_pop([1, 3])` → `1.0` |
| `list_var_samp(list)` | DOUBLE | Sample variance | `list_var_samp([1, 2, 3])` → `1.0` |
| `list_var_pop(list)` | DOUBLE | Population variance | `list_var_pop([1, 3])` → `1.0` |
| `list_sem(list)` | DOUBLE | Standard error of the mean | `list_sem([1, 3])` → `0.7071067811865475` |
| `list_skewness(list)` | DOUBLE | Skewness | `list_skewness([1, 2, 10])` → `1.652316740332989` |
| `list_kurtosis(list)` | DOUBLE | Excess kurtosis, bias-corrected | `list_kurtosis([1, 2, 3, 10])` → `3.227999999999999` |
| `list_kurtosis_pop(list)` | DOUBLE | Excess kurtosis | `list_kurtosis_pop([1, 2, 3, 10])` → `-0.7696000000000001` |

### array_to_string

`array_to_string(list T[], separator VARCHAR) → VARCHAR`

Joins the elements into a string and skips `NULL`. The separator can't depend on columns.

```sql
SELECT array_to_string([1, NULL, 3], '-');  -- '1-3'
```

## Rows from lists

### unnest

`unnest(list T[] [, recursive := BOOLEAN] [, max_depth := BIGINT] [, keep_parent_names := BOOLEAN]) → T`

One row per element, in `SELECT` or `FROM`. An empty or `NULL` list gives no rows. A struct becomes one column per field. `recursive := true` unnests nested lists and structs completely, `max_depth` down to a level. `keep_parent_names := true` names the columns after their path, like `a.b`. Several `unnest` calls in one `SELECT` advance together. See [queries](../queries.md) for `WITH ORDINALITY` and lateral joins.

```sql
SELECT unnest([10, 20]) AS x, unnest(['a', 'b', 'c']) AS y;
```

```text
┌───────┬─────────┐
│   x   │    y    │
│ int32 │ varchar │
├───────┼─────────┤
│    10 │ a       │
│    20 │ b       │
│  NULL │ c       │
└───────┴─────────┘
```

```sql
SELECT unnest([[1, 2], [3]], recursive := true) AS x;
```

```text
┌───────┐
│   x   │
│ int32 │
├───────┤
│     1 │
│     2 │
│     3 │
└───────┘
```

## Vectors

Distances and similarities of two vectors of numbers, computed as `DOUBLE`. They fail if the lengths differ or an element is `NULL`. The `array_` and `list_` names do the same. See [vector search](../search.md#vector-search) for nearest-neighbor queries and the operators `<->` and `<=>`.

| Function | Returns | Description | Example |
|---|---|---|---|
| `array_distance(a, b)`, `list_distance(a, b)` | FLOAT of two `FLOAT[]`, else DOUBLE | Euclidean distance | `array_distance([1, 2]::FLOAT[2], [4, 6]::FLOAT[2])` → `5.0` |
| `array_cosine_distance(a, b)`, `list_cosine_distance(a, b)` | FLOAT of two `FLOAT[]`, else DOUBLE | 1 - cosine similarity | `array_cosine_distance([1, 0]::FLOAT[2], [0, 1]::FLOAT[2])` → `1.0` |
| `array_cosine_similarity(a, b)`, `list_cosine_similarity(a, b)` | FLOAT of two `FLOAT[]`, else DOUBLE | Cosine of the angle | `array_cosine_similarity([1, 0]::FLOAT[2], [2, 0]::FLOAT[2])` → `1.0` |
| `array_inner_product(a, b)`, `array_dot_product(a, b)`, `list_inner_product(a, b)`, `list_dot_product(a, b)` | DOUBLE | Inner product | `list_inner_product([1, 2], [3, 4])` → `11.0` |
| `array_negative_inner_product(a, b)`, `array_negative_dot_product(a, b)`, `list_negative_inner_product(a, b)`, `list_negative_dot_product(a, b)` | DOUBLE | Inner product times -1, for sorting in ascending order | `list_negative_inner_product([1, 2], [3, 4])` → `-11.0` |
| `array_cross_product(a, b)` | DOUBLE[] | Cross product of three-dimensional vectors | `array_cross_product([1, 0, 0]::FLOAT[3], [0, 1, 0]::FLOAT[3])` → `[0.0, 0.0, 1.0]` |
