# Aggregate functions

Aggregates combine the rows of a group into one value. All of them ignore `NULL` inputs and return `NULL` for a group without any other, unless noted. The full syntax is

```text
aggregate([DISTINCT] arguments [ORDER BY key, ..])
  [FILTER (WHERE condition)] [OVER (window)]
```

Aggregates whose result depends on the order of the rows (`list`, `string_agg`, `first`, `last`, `arg_min` ties) need `ORDER BY` to be deterministic. With `OVER`, see [window functions](window.md); for the grouping clauses, see [queries](../queries.md).

The examples use this table:

```sql
CREATE TABLE sales (region VARCHAR, product VARCHAR, day DATE,
  units BIGINT, price DOUBLE);
INSERT INTO sales VALUES
  ('EU', 'pen',  '2026-01-01',   10, 1.5),
  ('EU', 'ink',  '2026-01-02',    4, 6.0),
  ('US', 'pen',  '2026-01-02',   20, 1.25),
  ('US', 'ink',  '2026-01-03', NULL, 5.5),
  ('US', 'book', '2026-01-04',    4, 12.0);
```

## Counting

### count

`count(*) → BIGINT`<br>
`count(value ANY) → BIGINT`<br>
`count(DISTINCT value ANY) → BIGINT`<br>
`count(table.*) → BIGINT`

**Aliases**: `count_star`

Number of rows, or of values that aren't `NULL`. `count_star()` and `count()` are `count(*)`. An empty group gives 0. `count(t.*)` counts the rows that come from `t`, without those that an outer join filled with `NULL`. Without filters, `count(*)` over an Iceberg table is answered from its manifests.

```sql
SELECT count(*) FROM sales;                -- 5
SELECT count(units) FROM sales;            -- 4
SELECT count(DISTINCT region) FROM sales;  -- 2
```

### count_if

`count_if(condition BOOLEAN) → HUGEINT`

**Aliases**: `countif`

Number of rows for which the condition is true. Unlike `count(*) FILTER (..)`, it gives `NULL` for an empty group.

```sql
SELECT count_if(units > 5) FROM sales;  -- 2
```

### approx_count_distinct

`approx_count_distinct(value ANY) → BIGINT`

Estimated number of distinct values by HyperLogLog. Exact up to 512 distinct values, with a standard error of about 1.6% above, in constant memory.

```sql
SELECT approx_count_distinct(product) FROM sales;  -- 3
```

## Sums and means

### sum

`sum(x NUMERIC) → HUGEINT, DECIMAL or DOUBLE`

Sum. Integers are summed as 128-bit integers and don't overflow at 64 bits. `BOOLEAN` counts as 0 or 1.

```sql
SELECT sum(units) FROM sales;          -- 38
SELECT sum(units * price) FROM sales;  -- 112.0
```

### avg

`avg(x NUMERIC | temporal) → DOUBLE, or the temporal type`

**Aliases**: `mean`

Arithmetic mean. Also defined for dates, times, timestamps and intervals.

```sql
SELECT avg(units) FROM sales;  -- 9.5
```

### decimal_average

`decimal_average(x DECIMAL) → type of x`

Arithmetic mean as an exact decimal with as many decimal places as `x`, with halves to the nearest even digit.

```sql
SELECT decimal_average(x) FROM (VALUES (1.25), (2.50)) t(x);  -- 1.88
```

### fsum

`fsum(x DOUBLE) → DOUBLE`

**Aliases**: `kahan_sum`, `sumkahan`

Sum with Kahan compensation, which bounds the rounding error independently of the number of rows.

```sql
SELECT fsum(price) FROM sales;  -- 26.25
```

### favg

`favg(x DOUBLE) → DOUBLE`

Mean with Kahan compensation.

```sql
SELECT favg(price) FROM sales;  -- 5.25
```

### wavg

`wavg(x, weight) → DOUBLE`

**Aliases**: `weighted_avg`

Weighted mean: `sum(x * weight) / sum(weight)`.

```sql
SELECT wavg(price, units) FROM sales;  -- 2.9473684210526314
```

### product

`product(x DOUBLE) → DOUBLE`

Product of all values.

```sql
SELECT product(units) FROM sales;  -- 3200.0
```

### geomean

`geomean(x DOUBLE) → DOUBLE`

**Aliases**: `geometric_mean`

Geometric mean: the exponential of the mean logarithm. It is 0 if a value is 0, and `NaN` if one is negative.

```sql
SELECT geomean(units) FROM sales;  -- 7.521206186172789
```

## Extremes and picks

### min

`min(value T) → T`<br>
`min(value T, n BIGINT) → T[]`

Smallest value, or a list of the `n` smallest in ascending order.

```sql
SELECT min(price) FROM sales;     -- 1.25
SELECT min(price, 2) FROM sales;  -- [1.25, 1.5]
```

### max

`max(value T) → T`<br>
`max(value T, n BIGINT) → T[]`

Largest value, or a list of the `n` largest in descending order.

```sql
SELECT max(price) FROM sales;     -- 12.0
SELECT max(price, 2) FROM sales;  -- [12.0, 6.0]
```

### arg_max

`arg_max(arg T, by U) → T`<br>
`arg_max(arg T, by U, n BIGINT) → T[]`

**Aliases**: `argmax`, `max_by`

`arg` of the row with the largest `by`, or of the `n` rows with the largest. Rows where either is `NULL` are ignored.

```sql
SELECT arg_max(product, price) FROM sales;     -- 'book'
SELECT arg_max(product, price, 2) FROM sales;  -- [book, ink]
```

### arg_min

`arg_min(arg T, by U) → T`<br>
`arg_min(arg T, by U, n BIGINT) → T[]`

**Aliases**: `argmin`, `min_by`

`arg` of the row with the smallest `by`, or of the `n` rows with the smallest.

```sql
SELECT arg_min(product, price) FROM sales;  -- 'pen'
```

### arg_max_null

`arg_max_null(arg T, by U) → T`

Like `arg_max`, but a `NULL` in `arg` can be the result. Rows with a `NULL` in `by` are ignored.

```sql
SELECT arg_max_null(units, day) FROM sales WHERE day <= '2026-01-03';  -- NULL
SELECT arg_max(units, day) FROM sales WHERE day <= '2026-01-03';       -- 4
```

### arg_min_null

`arg_min_null(arg T, by U) → T`

Like `arg_min`, but a `NULL` in `arg` can be the result.

```sql
SELECT arg_min_null(units, day) FROM sales WHERE day >= '2026-01-03';  -- NULL
```

### arg_max_nulls_last

`arg_max_nulls_last(arg T, by U) → T`<br>
`arg_max_nulls_last(arg T, by U, n BIGINT) → T[]`

Like `arg_max_null`, but a row with a `NULL` in `by` is used if there are no others.

```sql
SELECT arg_max_nulls_last(product, units) FROM sales;  -- 'pen'
```

### arg_min_nulls_last

`arg_min_nulls_last(arg T, by U) → T`<br>
`arg_min_nulls_last(arg T, by U, n BIGINT) → T[]`

Like `arg_min_null`, but a row with a `NULL` in `by` is used if there are no others.

```sql
SELECT arg_min_nulls_last(day, price) FROM sales;  -- 2026-01-02
```

### first

`first(value T) → T`

**Aliases**: `arbitrary`

Value of the first row, `NULL` included.

```sql
SELECT first(units ORDER BY day DESC) FROM sales;  -- 4
```

### last

`last(value T) → T`

Value of the last row, `NULL` included.

```sql
SELECT last(product ORDER BY day) FROM sales;  -- 'book'
```

### any_value

`any_value(value T) → T`

The first value that isn't `NULL`.

```sql
SELECT any_value(region ORDER BY day) FROM sales;  -- 'EU'
```

## Collections

### list

`list(value T) → T[]`

**Aliases**: `array_agg`

Collects the values into a list, `NULL` included.

```sql
SELECT list(units ORDER BY day, product) FROM sales;      -- [10, 4, 20, NULL, 4]
SELECT list(DISTINCT region ORDER BY region) FROM sales;  -- [EU, US]
```

### string_agg

`string_agg(value ANY [, separator VARCHAR]) → VARCHAR`

**Aliases**: `group_concat`, `listagg`

Joins the values as text with `separator`, a comma by default.

```sql
SELECT string_agg(product, ', ' ORDER BY price) FROM sales;
-- 'pen, pen, ink, ink, book'
```

### histogram

`histogram(value T [, bounds T[]]) → MAP(T, UBIGINT)`

Count of each value, or of the values up to each of `bounds` and above the previous one. Values above the last bound are counted under the largest value of the type. The key has the common type of values and bounds, so `histogram(units, [2.5])` compares decimals.

```sql
SELECT histogram(region) FROM sales;  -- {EU=2, US=3}
SELECT histogram(units, [5, 10, 15]) FROM sales;
-- {5=2, 10=1, 15=0, 9223372036854775807=1}
```

In `FROM`, `histogram_values(table, value, bin_count := 10, technique := 'auto')` makes the bins and returns a row for each, and `histogram(...)` with the same arguments adds a bar. `technique` is `'equi-width'`, `'equi-width-nice'` (round bounds), `'equi-height'` (quantiles), or `'sample'` (the most frequent values). `'auto'` is `'equi-width-nice'` for numbers, dates, and timestamps, and `'sample'` for other types.

```sql
SELECT * FROM histogram_values(sales, units, bin_count := 2);
```

```text
┌───────┬────────┐
│  bin  │ count  │
│ int64 │ uint64 │
├───────┼────────┤
│    10 │      3 │
│    20 │      1 │
└───────┴────────┘
```

### histogram_exact

`histogram_exact(value T, bounds T[]) → MAP(T, UBIGINT)`

Counts only values that equal one of `bounds`, and the others under the largest value of the type.

```sql
SELECT histogram_exact(units, [4, 10]) FROM sales;
-- {4=2, 10=1, 9223372036854775807=1}
```

## Quantiles and frequencies

### median

`median(x ORDERED) → DOUBLE, or the type of x`

Median, interpolated between the middle two values. Dates give a `TIMESTAMP`, and strings the lower of the two. The same as `quantile_cont(x, 0.5)`.

```sql
SELECT median(price) FROM sales;  -- 5.5
```

### quantile_cont

`quantile_cont(x ORDERED, fraction DOUBLE | DOUBLE[]) → DOUBLE, or the type of x`

Quantile with linear interpolation. A list of fractions returns a list. Fractions must be constants from 0 to 1. `percentile_cont(f) WITHIN GROUP (ORDER BY x)` is the same.

```sql
SELECT quantile_cont(price, 0.75) FROM sales;         -- 6.0
SELECT quantile_cont(price, [0.25, 0.5]) FROM sales;  -- [1.5, 5.5]
```

### quantile_disc

`quantile_disc(x ORDERED, fraction DOUBLE | DOUBLE[]) → type of x`

**Aliases**: `quantile`

Quantile that is one of the values, without interpolation. `percentile_disc(f) WITHIN GROUP (ORDER BY x)` is the same.

```sql
SELECT quantile_disc(price, 0.9) FROM sales;  -- 12.0
```

### approx_quantile

`approx_quantile(x NUMERIC, fraction FLOAT | FLOAT[]) → type of x`

Quantile from a sketch in bounded memory, with a rank error of about 0.1%. With `GROUP BY`, it is exact.

```sql
SELECT approx_quantile(price, 0.5) FROM sales;  -- 5.5
```

### reservoir_quantile

`reservoir_quantile(x NUMERIC, fraction DOUBLE | DOUBLE[] [, sample_size INTEGER]) → type of x`

In DuckDB, the quantile of a random sample. Here it is exact, and `sample_size` has no effect.

```sql
SELECT reservoir_quantile(price, 0.5) FROM sales;  -- 5.5
```

### mode

`mode(value T) → T`

Most frequent value. Ties are broken arbitrarily, unless the input is ordered.

```sql
SELECT mode(region) FROM sales;  -- 'US'
```

### approx_top_k

`approx_top_k(value T, k BIGINT) → T[]`

The `k` most frequent values, for a constant `k`. Exact here, despite its name.

```sql
SELECT approx_top_k(units, 1) FROM sales;  -- [4]
```

### entropy

`entropy(value ANY) → DOUBLE`

Entropy in bits of the distribution of values.

```sql
SELECT entropy(region) FROM sales;  -- 0.9709505944546686
```

### mad

`mad(x NUMERIC | temporal) → DOUBLE or INTERVAL`

Median absolute deviation: the median of `abs(x - median(x))`.

```sql
SELECT mad(price) FROM sales;  -- 4.0
```

## Statistics

### Variance and shape

All return `DOUBLE`.

| Function | Description | Example |
|---|---|---|
| `var_samp(x)`, `variance(x)` | Sample variance, with divisor n - 1. `NULL` for one value | `var_samp(price)` → `19.0625` |
| `var_pop(x)` | Population variance, with divisor n | `var_pop(price)` → `15.25` |
| `stddev_samp(x)`, `stddev(x)` | Square root of `var_samp` | `stddev_samp(price)` → `4.366062299143245` |
| `stddev_pop(x)` | Square root of `var_pop` | `stddev_pop(price)` → `3.905124837953327` |
| `sem(x)` | Standard error of the mean, `stddev_pop(x) / sqrt(count(x))` | `sem(price)` → `1.7464249196572978` |
| `skewness(x)` | Sample skewness. `NULL` below 3 values | `skewness(price)` → `0.9574595098363043` |
| `kurtosis(x)` | Excess kurtosis, bias-corrected. `NULL` below 4 values | `kurtosis(price)` → `0.7030905670518663` |
| `kurtosis_pop(x)` | Excess kurtosis without the correction | `kurtosis_pop(price)` → `-0.8242273582370334` |

### Correlation and linear regression

The dependent variable comes first. Rows where either argument is `NULL` are ignored.

| Function | Returns | Description | Example |
|---|---|---|---|
| `corr(y, x)` | DOUBLE | Pearson correlation coefficient. `NaN` for one row | `corr(units, price)` → `-0.7458676079097515` |
| `covar_samp(y, x)` | DOUBLE | Sample covariance | `covar_samp(units, price)` → `-28.375` |
| `covar_pop(y, x)` | DOUBLE | Population covariance | `covar_pop(units, price)` → `-21.28125` |
| `regr_slope(y, x)` | DOUBLE | Slope of the least-squares line | `regr_slope(units, price)` → `-1.1175384615384616` |
| `regr_intercept(y, x)` | DOUBLE | Intercept of the least-squares line | `regr_intercept(units, price)` → `15.297230769230769` |
| `regr_r2(y, x)` | DOUBLE | Coefficient of determination | `regr_r2(units, price)` → `0.5563184885290148` |
| `regr_count(y, x)` | BIGINT | Number of rows used | `regr_count(units, price)` → `4` |
| `regr_avgx(y, x)` | DOUBLE | Mean of `x` over those rows | `regr_avgx(units, price)` → `5.1875` |
| `regr_avgy(y, x)` | DOUBLE | Mean of `y` over those rows | `regr_avgy(units, price)` → `9.5` |
| `regr_sxx(y, x)` | DOUBLE | Sum of squared deviations of `x` | `regr_sxx(units, price)` → `76.171875` |
| `regr_syy(y, x)` | DOUBLE | Sum of squared deviations of `y` | `regr_syy(units, price)` → `171.0` |
| `regr_sxy(y, x)` | DOUBLE | Sum of products of the deviations | `regr_sxy(units, price)` → `-85.125` |

## Booleans and bits

### bool_and

`bool_and(condition BOOLEAN) → BOOLEAN`

Whether the condition is true for all rows.

```sql
SELECT bool_and(price > 1) FROM sales;  -- true
```

### bool_or

`bool_or(condition BOOLEAN) → BOOLEAN`

Whether the condition is true for any row.

```sql
SELECT bool_or(price > 10) FROM sales;  -- true
```

### bit_and

`bit_and(x INTEGER | BIT) → type of x`

Bitwise and of all values. For integers of up to 64 bits.

```sql
SELECT bit_and(units) FROM sales;  -- 0
```

### bit_or

`bit_or(x INTEGER | BIT) → type of x`

Bitwise or of all values.

```sql
SELECT bit_or(units) FROM sales;  -- 30
```

### bit_xor

`bit_xor(x INTEGER | BIT) → type of x`

Bitwise exclusive or of all values.

```sql
SELECT bit_xor(units) FROM sales;  -- 30
```

### bitstring_agg

`bitstring_agg(x INTEGER [, min, max]) → BIT`

A bit string with one position for each integer from `min` to `max`, set for those that occur. Without bounds, they are the smallest and largest `x` of all groups, before `FILTER`. DuckDB takes them from the table's statistics instead, so there `WHERE` doesn't narrow them. `bit_count` of the result counts distinct values.

```sql
SELECT bitstring_agg(units, 1, 20) FROM sales;  -- 00010000010000000001
```

## Downsampling

### lttb

`lttb(x, y, n BIGINT) → STRUCT(x, y)[]`

Reduces a series to `n` points that keep its visual shape, by the Largest-Triangle-Three-Buckets algorithm. Meant for charts.

```sql
SELECT lttb(x, x % 4, 4) FROM range(8) t(x);
-- [{'x': 0.0, 'y': 0.0}, {'x': 3.0, 'y': 3.0}, {'x': 4.0, 'y': 0.0}, {'x': 7.0, 'y': 3.0}]
```
