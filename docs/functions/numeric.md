# Numeric functions

Transcendental functions take and return `DOUBLE` and are correctly rounded, with the exceptions in [Functions](../functions.md#intentional-differences-from-duckdb). Unless noted, a `NULL` argument gives `NULL`. The operators are `+`, `-`, `*`, `/` (floating-point division), `//` (integer division), `%`, `**` or `^` (power), `&`, `|`, `~`, `<<`, `>>`, `@` (absolute value) and postfix `!` (factorial). Integer overflow and integer division by zero are errors; [`try`](utility.md#try) turns them into `NULL`. Floating-point functions outside of their domain return `NaN` or an infinity instead of failing.

## Rounding

### round

`round(x NUMERIC [, digits INTEGER]) → type of x`

Rounds to `digits` decimal places, 0 by default, with halves away from zero. Negative `digits` round to tens, hundreds and so on.

```sql
SELECT round(2.5);           -- 3
SELECT round(1234.5678, 2);  -- 1234.57
SELECT round(1234, -2);      -- 1200
```

### round_even

`round_even(x NUMERIC, digits INTEGER) → type of x`

**Aliases**: `roundbankers`

Rounds with halves to the nearest even digit.

```sql
SELECT round_even(2.5, 0);  -- 2
SELECT round_even(3.5, 0);  -- 4
```

### decimal_division

`decimal_division(x DECIMAL, y DECIMAL [, scale INTEGER]) → DECIMAL`

The quotient as an exact decimal instead of a `DOUBLE`, with halves to the nearest even digit. `scale` is the number of decimal places, by default at least 6 and enough for the digits of `y`. An error if the result can need more than 38 digits, or for a division by zero.

```sql
SELECT decimal_division(2.00, 3.00);      -- 0.666667
SELECT decimal_division(1.00, 3.00, 20);  -- 0.33333333333333333333
```

### trunc

`trunc(x NUMERIC [, digits INTEGER]) → type of x`

Drops the decimal places after `digits`, rounding towards zero.

```sql
SELECT trunc(-2.7);          -- -2
SELECT trunc(1234.5678, 2);  -- 1234.56
```

### ceil

`ceil(x NUMERIC) → type of x`

**Aliases**: `ceiling`

Smallest integer that isn't less than `x`.

```sql
SELECT ceil(2.1);   -- 3
SELECT ceil(-2.1);  -- -2
```

### floor

`floor(x NUMERIC) → type of x`

Largest integer that isn't greater than `x`.

```sql
SELECT floor(2.9);   -- 2
SELECT floor(-2.1);  -- -3
```

### even

`even(x DOUBLE) → DOUBLE`

Rounds away from zero to the next even integer.

```sql
SELECT even(2.1);  -- 4.0
SELECT even(-3);   -- -4.0
```

## Arithmetic

### abs

`abs(x NUMERIC) → type of x`

Absolute value. The operator form is `@x`.

```sql
SELECT abs(-17.4);  -- 17.4
```

### sign

`sign(x NUMERIC) → TINYINT`

-1, 0 or 1 by the sign of `x`.

```sql
SELECT sign(-349);  -- -1
```

### add

`add(x, y) → numeric or temporal type`

Function form of `x + y`.

```sql
SELECT add(2, 3);  -- 5
```

### subtract

`subtract(x, y) → numeric or temporal type`

Function form of `x - y`.

```sql
SELECT subtract(2, 3);  -- -1
```

### multiply

`multiply(x, y) → numeric type`

Function form of `x * y`.

```sql
SELECT multiply(2, 3);  -- 6
```

### divide

`divide(x, y) → integer type`

Integer division that truncates towards zero, the function form of `x // y`. Fails if `y` is 0, whereas `x / y` always divides as `DOUBLE`.

```sql
SELECT divide(7, 2);  -- 3
SELECT 7 / 2;         -- 3.5
```

### fdiv

`fdiv(x DOUBLE, y DOUBLE) → DOUBLE`

Floored division: `floor(x / y)`.

```sql
SELECT fdiv(-7, 2);  -- -4.0
```

### mod

`mod(x, y) → numeric type`

Remainder of the division that truncates towards zero, with the sign of `x`. The function form of `x % y`. Fails if `y` is 0.

```sql
SELECT mod(7, 3);   -- 1
SELECT mod(-7, 3);  -- -1
```

### fmod

`fmod(x DOUBLE, y DOUBLE) → DOUBLE`

Floating-point remainder.

```sql
SELECT fmod(5.5, 2);  -- 1.5
```

### greatest

`greatest(value T, ...) → T`

Largest argument. `NULL` arguments are ignored; the result is `NULL` only if all are. Works on any comparable type.

```sql
SELECT greatest(3, 7, NULL);  -- 7
SELECT greatest('a', 'b');    -- 'b'
```

### least

`least(value T, ...) → T`

Smallest argument. `NULL` arguments are ignored.

```sql
SELECT least(3, 7, NULL);                            -- 3
SELECT least(DATE '2026-01-01', DATE '2025-01-01');  -- 2025-01-01
```

### greatest_common_divisor

`greatest_common_divisor(x BIGINT, y BIGINT) → BIGINT`

**Aliases**: `gcd`

Greatest common divisor. `HUGEINT` arguments give a `HUGEINT`.

```sql
SELECT gcd(42, 56);  -- 14
```

### least_common_multiple

`least_common_multiple(x BIGINT, y BIGINT) → BIGINT`

**Aliases**: `lcm`

Least common multiple. `HUGEINT` arguments give a `HUGEINT`.

```sql
SELECT lcm(4, 6);  -- 12
```

### factorial

`factorial(n BIGINT) → HUGEINT`

The product of the integers from 1 to `n`. The operator form is `n!`. Fails for negative numbers and above 33, where the result exceeds `HUGEINT`.

```sql
SELECT factorial(5);  -- 120
```

### binom

`binom(n BIGINT, k BIGINT) → HUGEINT`

Binomial coefficient: the number of ways to choose `k` of `n` items.

```sql
SELECT binom(5, 2);  -- 10
```

## Powers and logarithms

### sqrt

`sqrt(x DOUBLE) → DOUBLE`

Square root, `NaN` for negative numbers.

```sql
SELECT sqrt(2);  -- 1.4142135623730951
```

### cbrt

`cbrt(x DOUBLE) → DOUBLE`

Cube root.

```sql
SELECT cbrt(-27);  -- -3.0
```

### pow

`pow(x DOUBLE, y DOUBLE) → DOUBLE`

**Aliases**: `power`

`x` to the power of `y`. The operator forms are `x ** y` and `x ^ y`.

```sql
SELECT pow(2, 10);  -- 1024.0
SELECT 2 ** -1;     -- 0.5
```

### exp

`exp(x DOUBLE) → DOUBLE`

*e* to the power of `x`.

```sql
SELECT exp(1);  -- 2.718281828459045
```

### ln

`ln(x DOUBLE) → DOUBLE`

Natural logarithm. All logarithms return `-inf` for 0 and `NaN` for negative numbers.

```sql
SELECT ln(10);  -- 2.302585092994046
```

### log

`log(x DOUBLE) → DOUBLE`<br>
`log(base DOUBLE, x DOUBLE) → DOUBLE`

Logarithm to base 10, or to `base`.

```sql
SELECT log(1000);     -- 3.0
SELECT log(2, 1024);  -- 10.0
```

### log10

`log10(x DOUBLE) → DOUBLE`

Logarithm to base 10.

```sql
SELECT log10(0.01);  -- -2.0
```

### log2

`log2(x DOUBLE) → DOUBLE`

Logarithm to base 2.

```sql
SELECT log2(8);  -- 3.0
```

### gamma

`gamma(x DOUBLE) → DOUBLE`

Gamma function: for a positive integer, the factorial of `x - 1`.

```sql
SELECT gamma(5.5);  -- 52.34277778455352
```

### lgamma

`lgamma(x DOUBLE) → DOUBLE`

Natural logarithm of the absolute value of the gamma function, which doesn't overflow for large `x`.

```sql
SELECT lgamma(200);  -- 857.9336698258575
```

## Trigonometry

Angles are in radians. All take and return `DOUBLE`. `asin` and `acos` return `NaN` outside of -1 to 1, and `sin`, `cos` and `tan` for infinities.

| Function | Description | Example |
|---|---|---|
| `pi()` | The constant π | `pi()` → `3.141592653589793` |
| `degrees(x)` | Radians to degrees | `degrees(pi())` → `180.0` |
| `radians(x)` | Degrees to radians | `radians(180)` → `3.141592653589793` |
| `sin(x)` | Sine | `sin(1)` → `0.8414709848078965` |
| `cos(x)` | Cosine | `cos(1)` → `0.5403023058681398` |
| `tan(x)` | Tangent | `tan(1)` → `1.5574077246549023` |
| `cot(x)` | Cotangent | `cot(1)` → `0.6420926159343306` |
| `asin(x)` | Arc sine | `asin(0.5)` → `0.5235987755982989` |
| `acos(x)` | Arc cosine | `acos(0.5)` → `1.0471975511965979` |
| `atan(x)` | Arc tangent | `atan(0.5)` → `0.4636476090008061` |
| `atan2(y, x)` | Angle of the point (`x`, `y`), from -π to π | `atan2(1, -1)` → `2.356194490192345` |
| `sinh(x)` | Hyperbolic sine | `sinh(1)` → `1.1752011936438014` |
| `cosh(x)` | Hyperbolic cosine | `cosh(1)` → `1.5430806348152437` |
| `tanh(x)` | Hyperbolic tangent | `tanh(1)` → `0.7615941559557649` |
| `asinh(x)` | Inverse hyperbolic sine | `asinh(1)` → `0.881373587019543` |
| `acosh(x)` | Inverse hyperbolic cosine | `acosh(2)` → `1.3169578969248168` |
| `atanh(x)` | Inverse hyperbolic tangent | `atanh(0.5)` → `0.5493061443340549` |

## Bits and floating-point values

### xor

`xor(x, y) → integer type or BIT`

Bitwise exclusive or of integers or [bit strings](blob.md#bit-strings). `^` is the power operator, not `xor`.

```sql
SELECT xor(17, 5);                     -- 20
SELECT xor('1010'::BIT, '0110'::BIT);  -- 1100
```

### isnan

`isnan(x DOUBLE) → BOOLEAN`

Whether `x` is `NaN`. `NaN` equals itself and sorts above all other numbers.

```sql
SELECT isnan('NaN'::DOUBLE);  -- true
```

### isinf

`isinf(x DOUBLE | DATE | TIMESTAMP) → BOOLEAN`

Whether `x` is positive or negative infinity. Dates and timestamps can be [infinite](datetime.md#infinite-dates-and-timestamps) too.

```sql
SELECT isinf('-Infinity'::DOUBLE);  -- true
```

### isfinite

`isfinite(x DOUBLE | DATE | TIMESTAMP) → BOOLEAN`

Whether `x` is neither infinite nor `NaN`.

```sql
SELECT isfinite(5.5);  -- true
```

### signbit

`signbit(x DOUBLE) → BOOLEAN`

Whether the sign bit is set. iceblood has no negative zero, so this is `x < 0`.

```sql
SELECT signbit(-1.5);  -- true
```

### nextafter

`nextafter(x DOUBLE, y DOUBLE) → DOUBLE`<br>
`nextafter(x FLOAT, y FLOAT) → FLOAT`

The next representable number after `x` in the direction of `y`.

```sql
SELECT nextafter(1, 2);                -- 1.0000000000000002
SELECT nextafter(1::FLOAT, 2::FLOAT);  -- 1.0000001
```

## Random numbers

### random

`random() → DOUBLE`

A pseudorandom number from 0 (inclusive) to 1 (exclusive), drawn for each row. See [UUIDs](utility.md#uuid) for random identifiers.

```sql
SELECT random();
SELECT 1 + floor(random() * 6) AS die;
```

### setseed

`setseed(seed DOUBLE) → NULL`

Seeds `random` and `uuid`, with a number from -1 to 1. Results repeat across runs only with `--workers 1`, since with more the rows are distributed by scheduling. The HTTP server keeps the seed to the statement.

```sql
SELECT setseed(0.5), random();
```

## Binning and bases

### equi_width_bins

`equi_width_bins(min, max, bin_count BIGINT, nice BOOLEAN) → BIGINT[], DOUBLE[], or the type of max[]`

Upper bounds of `bin_count` bins of equal width between two numbers, dates or timestamps. With `nice`, bounds are rounded to readable numbers, and there can be more or fewer bins. For use with [`histogram`](aggregate.md#histogram).

```sql
SELECT equi_width_bins(0, 10, 5, false);     -- [2, 4, 6, 8, 10]
SELECT equi_width_bins(0.0, 97.0, 4, true);  -- [20.0, 40.0, 60.0, 80.0, 100.0]
```

### to_base

`to_base(number BIGINT, radix INTEGER [, min_length INTEGER]) → VARCHAR`

Writes a non-negative integer in a base from 2 to 36, padded with zeros to `min_length` (at most 64).

```sql
SELECT to_base(255, 16);  -- 'FF'
SELECT to_base(5, 2, 8);  -- '00000101'
```
