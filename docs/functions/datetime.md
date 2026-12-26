# Date and time functions

Functions over `DATE`, `TIME`, `TIMESTAMP`, `TIMESTAMPTZ` and `INTERVAL`. Functions of a `TIMESTAMPTZ` work in the [session time zone](../sql.md#data-types), UTC by default. `date + INTERVAL 1 DAY`, `timestamp - timestamp` and `interval * 2` are written with operators.

Functions that take a `part` accept these names, plurals included: `microsecond`, `millisecond`, `second`, `minute`, `hour`, `day`, `week`, `month`, `quarter`, `year`, `decade`, `century`, `millennium`. `date_part` also takes the names of the [extraction functions](#extraction-functions).

## Infinite dates and timestamps

`DATE` and every `TIMESTAMP` type have `'infinity'` and `'-infinity'` (also `'inf'`, in any case), after and before all other values. They are stored as DuckDB stores them: ±2,147,483,647 days, or ±(2^63 - 1) in the unit of the timestamp.

- Casts between dates and timestamps, `date_trunc`, `time_bucket`, time zone conversions and adding or subtracting intervals or days leave them unchanged.
- `date_part`, `year` and the other parts, `epoch` and its variants, `last_day`, `dayname`, `date_diff`, `date_sub` and `age` return `NULL`.
- Subtracting an infinite timestamp, casting one to `TIME` and series with an infinite end are errors.
- `avg` returns the infinity in its input, or `NULL` if both are there. [`isfinite`](numeric.md#isfinite) and [`isinf`](numeric.md#isinf) test for them.

```sql
SELECT DATE 'infinity' + INTERVAL 1 DAY;  -- infinity
SELECT year(DATE 'infinity');  -- NULL
```

## Current time

All calls within a statement return the same time, the start of the query.

### now

`now() → TIMESTAMP WITH TIME ZONE`

**Aliases**: `transaction_timestamp`, `get_current_timestamp`, `current_timestamp`

Current time. `current_timestamp` is written without parentheses.

```sql
SELECT now();
```

### current_date

`current_date → DATE`

**Aliases**: `today`

Current date in the session time zone, written with or without parentheses.

```sql
SELECT current_date, today();
```

### current_localtime

`current_localtime() → TIME`

**Aliases**: `localtime`

Current local time in the session time zone. `localtime` is written without parentheses.

```sql
SELECT current_localtime();
```

### current_localtimestamp

`current_localtimestamp() → TIMESTAMP`

**Aliases**: `localtimestamp`

Current local date and time in the session time zone. `localtimestamp` is written without parentheses.

```sql
SELECT current_localtimestamp();
```

### ago

`ago(i INTERVAL) → TIMESTAMP WITH TIME ZONE`

Current time minus an interval.

```sql
SELECT ago(INTERVAL 7 DAYS);
```

## Truncation and bucketing

### date_trunc

`date_trunc(part VARCHAR, value DATE | TIMESTAMP | TIMESTAMPTZ | INTERVAL) → TIMESTAMP, TIMESTAMPTZ or INTERVAL`

**Aliases**: `datetrunc`

Truncates to the start of `part`. Weeks start on Monday. A comparison of `date_trunc` on a column with a constant [prunes](../performance.md) files and row groups.

```sql
SELECT date_trunc('month', TIMESTAMP '2026-12-25 14:30:00');
-- 2026-12-01 00:00:00
SELECT date_trunc('week', DATE '2026-12-25');           -- 2026-12-21 00:00:00
SELECT date_trunc('hour', INTERVAL '3 days 04:05:06');  -- 3 days 04:00:00
```

### time_bucket

`time_bucket(width INTERVAL, value T [, offset INTERVAL]) → T`<br>
`time_bucket(width INTERVAL, value T, origin T) → T`<br>
`time_bucket(width INTERVAL, value TIMESTAMPTZ, zone VARCHAR) → TIMESTAMPTZ`

Start of the bucket of `width` that contains a `DATE`, `TIMESTAMP` or `TIMESTAMPTZ`. Buckets are aligned to 2000-01-03, a Monday, or to 2000-01-01 for widths in months or years; `offset` shifts them and `origin` replaces the alignment. `width` must be constant and can't mix months with days. Buckets of a `TIMESTAMPTZ` are aligned in UTC, or in `zone`.

```sql
SELECT time_bucket(INTERVAL 15 MINUTES, TIMESTAMP '2026-12-25 14:38:00');
-- 2026-12-25 14:30:00
SELECT time_bucket(INTERVAL 2 WEEKS, DATE '2026-12-25');  -- 2026-12-14
SELECT time_bucket(INTERVAL 1 DAY, TIMESTAMP '2026-12-25 03:00:00', INTERVAL 6 HOURS);
-- 2026-12-24 06:00:00
SELECT time_bucket(INTERVAL 1 DAY, TIMESTAMPTZ '2026-12-25 03:00:00+00', 'Asia/Tokyo');
-- 2026-12-24 15:00:00+00
```

### last_day

`last_day(value DATE | TIMESTAMP) → DATE`

Last day of the month.

```sql
SELECT last_day(DATE '2028-02-10');  -- 2028-02-29
```

### days_in_month

`days_in_month(value DATE | TIMESTAMP) → BIGINT`

Number of days in the month.

```sql
SELECT days_in_month(DATE '2028-02-10');  -- 29
```

## Differences and arithmetic

### date_diff

`date_diff(part VARCHAR, start T, end T) → BIGINT`

**Aliases**: `datediff`

Number of boundaries of `part` between two dates, times or timestamps. From 23:59 to 00:01 the next day is one `day`.

```sql
SELECT date_diff('day', TIMESTAMP '2026-12-24 23:59:00', TIMESTAMP '2026-12-25 00:01:00');
-- 1
SELECT date_diff('month', DATE '2026-01-31', DATE '2026-03-01');  -- 2
```

### date_sub

`date_sub(part VARCHAR, start T, end T) → BIGINT`

**Aliases**: `datesub`

Number of complete `part`s between two dates, times or timestamps. Not the `DATE_SUB` of MySQL, which subtracts an interval.

```sql
SELECT date_sub('day', TIMESTAMP '2026-12-24 23:59:00', TIMESTAMP '2026-12-25 00:01:00');
-- 0
SELECT date_sub('month', DATE '2026-01-31', DATE '2026-03-01');  -- 1
```

### date_add

`date_add(value DATE | TIMESTAMP, i INTERVAL) → TIMESTAMP`

Function form of `value + i`. Adding months clamps to the last day of the month.

```sql
SELECT date_add(DATE '2026-01-31', INTERVAL 1 MONTH);  -- 2026-02-28 00:00:00
```

### age

`age(end TIMESTAMP, start TIMESTAMP) → INTERVAL`<br>
`age(start TIMESTAMP) → INTERVAL`

Difference in years, months, days and time. With one argument, it counts up to midnight of the current date. `end - start` gives days and time only.

```sql
SELECT age(TIMESTAMP '2026-12-25', TIMESTAMP '2024-10-20');
-- 2 years 2 months 5 days
SELECT TIMESTAMP '2026-12-25' - TIMESTAMP '2024-10-20';  -- 796 days
```

## Extraction

### date_part

`date_part(part VARCHAR, value T) → BIGINT or DOUBLE`<br>
`date_part(parts VARCHAR[], value T) → STRUCT`

**Aliases**: `datepart`, `extract`

Extracts one part, or a struct with several. `extract(part FROM value)` is the same call. `epoch` and `julian` are `DOUBLE`, all others `BIGINT`.

```sql
SELECT date_part('year', DATE '2026-12-25');                -- 2026
SELECT extract(hour FROM TIMESTAMP '2026-12-25 14:30:00');  -- 14
SELECT date_part(['year', 'month'], DATE '2026-12-25');
-- {'year': 2026, 'month': 12}
```

### Extraction functions

Each extracts one part of a `DATE`, `TIMESTAMP`, `TIMESTAMPTZ` or, where it has that part, `TIME` or `INTERVAL`. The names are also parts for `date_part`.

| Function | Returns | Description | Example |
|---|---|---|---|
| `year(value)` | BIGINT | Year | `year(DATE '2026-12-25')` → `2026` |
| `quarter(value)` | BIGINT | Quarter, 1 to 4 | `quarter(DATE '2026-12-25')` → `4` |
| `month(value)` | BIGINT | Month, 1 to 12 | `month(DATE '2026-12-25')` → `12` |
| `day(value)` | BIGINT | Day of the month | `day(DATE '2026-12-25')` → `25` |
| `dayofmonth(value)` | BIGINT | Same as `day` | `dayofmonth(DATE '2026-12-25')` → `25` |
| `dayofyear(value)` | BIGINT | Day of the year, from 1 | `dayofyear(DATE '2026-12-25')` → `359` |
| `dayofweek(value)` | BIGINT | Day of the week, 0 (Sunday) to 6 | `dayofweek(DATE '2026-12-27')` → `0` |
| `weekday(value)` | BIGINT | Same as `dayofweek` | `weekday(DATE '2026-12-27')` → `0` |
| `isodow(value)` | BIGINT | ISO day of the week, 1 (Monday) to 7 | `isodow(DATE '2026-12-27')` → `7` |
| `week(value)` | BIGINT | ISO week number, 1 to 53 | `week(DATE '2027-01-01')` → `53` |
| `weekofyear(value)` | BIGINT | Same as `week` | `weekofyear(DATE '2027-01-01')` → `53` |
| `isoyear(value)` | BIGINT | Year that the ISO week belongs to | `isoyear(DATE '2027-01-01')` → `2026` |
| `yearweek(value)` | BIGINT | `isoyear * 100 + week` | `yearweek(DATE '2027-01-01')` → `202653` |
| `hour(value)` | BIGINT | Hour, 0 to 23 | `hour(TIME '14:30:05')` → `14` |
| `minute(value)` | BIGINT | Minute | `minute(TIME '14:30:05')` → `30` |
| `second(value)` | BIGINT | Second, without its fraction | `second(TIME '14:30:05.25')` → `5` |
| `millisecond(value)` | BIGINT | Milliseconds, seconds included | `millisecond(TIME '14:30:05.25')` → `5250` |
| `microsecond(value)` | BIGINT | Microseconds, seconds included | `microsecond(TIME '14:30:05.25')` → `5250000` |
| `nanosecond(value)` | BIGINT | Nanoseconds, seconds included | `nanosecond(TIME '14:30:05.25')` → `5250000000` |
| `decade(value)` | BIGINT | Year divided by 10 | `decade(DATE '2026-12-25')` → `202` |
| `century(value)` | BIGINT | Century | `century(DATE '2026-12-25')` → `21` |
| `millennium(value)` | BIGINT | Millennium | `millennium(DATE '2026-12-25')` → `3` |
| `era(value)` | BIGINT | 0 for BC, 1 for AD | `era(DATE '2026-12-25')` → `1` |
| `julian(value)` | DOUBLE | Julian day number | `julian(DATE '2026-12-25')` → `2461400.0` |
| `timezone_hour(value)` | BIGINT | Hours of the UTC offset | `timezone_hour(TIMESTAMPTZ '2026-12-25 00:00:00+00')` → `0` |
| `timezone_minute(value)` | BIGINT | Minutes of the UTC offset | `timezone_minute(TIMESTAMPTZ '2026-12-25 00:00:00+00')` → `0` |

### dayname

`dayname(value DATE | TIMESTAMP) → VARCHAR`

English name of the day of the week.

```sql
SELECT dayname(DATE '2026-12-25');  -- 'Friday'
```

### monthname

`monthname(value DATE | TIMESTAMP) → VARCHAR`

English name of the month.

```sql
SELECT monthname(DATE '2026-12-25');  -- 'December'
```

## Epochs

Conversions to and from the time since 1970-01-01 00:00:00 UTC. An `INTERVAL` or `TIME` gives its length.

### epoch

`epoch(value T) → DOUBLE`

Seconds, with fraction.

```sql
SELECT epoch(TIMESTAMP '2026-12-25 14:30:00.5');  -- 1798209000.5
SELECT epoch(INTERVAL 2 HOURS);                   -- 7200.0
```

### epoch_ms

`epoch_ms(value T) → BIGINT`<br>
`epoch_ms(ms BIGINT) → TIMESTAMP`

Milliseconds of a temporal value, or the `TIMESTAMP` of a number of milliseconds.

```sql
SELECT epoch_ms(TIMESTAMP '2026-12-25 14:30:00.5');  -- 1798209000500
SELECT epoch_ms(1798209000500);                      -- 2026-12-25 14:30:00.5
```

| Function | Returns | Description | Example |
|---|---|---|---|
| `epoch_us(value)` | BIGINT | Microseconds | `epoch_us(TIMESTAMP '2026-12-25 14:30:00.5')` → `1798209000500000` |
| `epoch_ns(value)` | BIGINT | Nanoseconds | `epoch_ns(TIMESTAMP '2026-12-25 14:30:00.5')` → `1798209000500000000` |

### to_timestamp

`to_timestamp(seconds DOUBLE) → TIMESTAMP WITH TIME ZONE`

The time a number of seconds after the epoch.

```sql
SELECT to_timestamp(1798209000.5);  -- 2026-12-25 14:30:00.5+00
```

## Construction

### make_date

`make_date(year BIGINT, month BIGINT, day BIGINT) → DATE`<br>
`make_date(date STRUCT(year BIGINT, month BIGINT, day BIGINT)) → DATE`<br>
`make_date(days INTEGER) → DATE`

A date from its parts, or from the days since 1970-01-01. Fails for a date that doesn't exist, such as February 30.

```sql
SELECT make_date(2026, 12, 25);  -- 2026-12-25
SELECT make_date(20812);         -- 2026-12-25
SELECT make_date({'year': 2026, 'month': 12, 'day': 25});  -- 2026-12-25
```

### make_time

`make_time(hour BIGINT, minute BIGINT, seconds DOUBLE) → TIME`

A time of day from its parts.

```sql
SELECT make_time(14, 30, 5.25);  -- 14:30:05.25
```

### make_timestamp

`make_timestamp(year BIGINT, month BIGINT, day BIGINT, hour BIGINT, minute BIGINT, seconds DOUBLE) → TIMESTAMP`<br>
`make_timestamp(micros BIGINT) → TIMESTAMP`

A timestamp from its parts, or from microseconds since the epoch.

```sql
SELECT make_timestamp(2026, 12, 25, 14, 30, 5.25);  -- 2026-12-25 14:30:05.25
SELECT make_timestamp(1798209000000000);            -- 2026-12-25 14:30:00
```

### make_timestamp_ms

`make_timestamp_ms(ms BIGINT) → TIMESTAMP`

A timestamp from milliseconds since the epoch.

```sql
SELECT make_timestamp_ms(1798209000000);  -- 2026-12-25 14:30:00
```

### make_timestamp_ns

`make_timestamp_ns(ns BIGINT) → TIMESTAMP_NS`

A timestamp with nanoseconds from nanoseconds since the epoch.

```sql
SELECT make_timestamp_ns(1798209000000000001);  -- 2026-12-25 14:30:00.000000001
```

### make_timestamptz

`make_timestamptz(year BIGINT, month BIGINT, day BIGINT, hour BIGINT, minute BIGINT, seconds DOUBLE [, zone VARCHAR]) → TIMESTAMP WITH TIME ZONE`<br>
`make_timestamptz(micros BIGINT) → TIMESTAMP WITH TIME ZONE`

A point in time from local parts in `zone` or else in the session time zone, or from microseconds since the epoch.

```sql
SELECT make_timestamptz(2026, 12, 25, 14, 30, 0);  -- 2026-12-25 14:30:00+00
SELECT make_timestamptz(2026, 12, 25, 14, 30, 0, 'Europe/Berlin');
-- 2026-12-25 13:30:00+00
```

### Interval constructors

Intervals store months, days and microseconds separately. `INTERVAL 3 DAYS` is the literal form. All return `INTERVAL`.

| Function | Description | Example |
|---|---|---|
| `to_millennia(n)` | `n` × 1000 years | `to_millennia(1)` → `1000 years` |
| `to_centuries(n)` | `n` × 100 years | `to_centuries(1)` → `100 years` |
| `to_decades(n)` | `n` × 10 years | `to_decades(1)` → `10 years` |
| `to_years(n)` | `n` years | `to_years(2)` → `2 years` |
| `to_quarters(n)` | `n` × 3 months | `to_quarters(3)` → `9 months` |
| `to_months(n)` | `n` months | `to_months(14)` → `1 year 2 months` |
| `to_weeks(n)` | `n` × 7 days | `to_weeks(2)` → `14 days` |
| `to_days(n)` | `n` days | `to_days(40)` → `40 days` |
| `to_hours(n)` | `n` hours | `to_hours(30)` → `30:00:00` |
| `to_minutes(n)` | `n` minutes | `to_minutes(90)` → `01:30:00` |
| `to_seconds(x)` | `x` seconds, with fraction | `to_seconds(1.5)` → `00:00:01.5` |
| `to_milliseconds(x)` | `x` milliseconds, with fraction | `to_milliseconds(1500)` → `00:00:01.5` |
| `to_microseconds(n)` | `n` microseconds | `to_microseconds(1500)` → `00:00:00.0015` |

### normalized_interval

`normalized_interval(i INTERVAL) → INTERVAL`

Carries every 24 hours into days and every 30 days into months, which is how intervals compare.

```sql
SELECT normalized_interval(INTERVAL '40 days 30:00:00');
-- 1 month 11 days 06:00:00
```

## Formatting and parsing

### strftime

`strftime(value DATE | TIMESTAMP | TIMESTAMPTZ, format VARCHAR) → VARCHAR`

Formats a date or time by the [specifiers](#format-specifiers) below. The arguments can come in either order; the format must be constant.

```sql
SELECT strftime(TIMESTAMP '2026-12-25 14:30:05', '%d.%m.%Y %H:%M');
-- '25.12.2026 14:30'
SELECT strftime(DATE '2026-12-25', '%A, %-d %B %Y');
-- 'Friday, 25 December 2026'
```

### strptime

`strptime(string VARCHAR, format VARCHAR | VARCHAR[]) → TIMESTAMP`

Parses a string by a format, or by the first that fits of a list. The result is a `TIMESTAMPTZ` if the format has `%z`. The format must be constant. Fails if the string doesn't match.

```sql
SELECT strptime('25.12.2026 14:30', '%d.%m.%Y %H:%M');  -- 2026-12-25 14:30:00
SELECT strptime('12/25/26', ['%Y-%m-%d', '%m/%d/%y']);  -- 2026-12-25 00:00:00
```

### try_strptime

`try_strptime(string VARCHAR, format VARCHAR | VARCHAR[]) → TIMESTAMP`

Like `strptime`, but gives `NULL` if the string doesn't match.

```sql
SELECT try_strptime('soon', '%Y-%m-%d');  -- NULL
```

### Format specifiers

The examples show Thursday, 2026-03-05 07:04:09.012345.

| Specifier | Meaning | Example |
|---|---|---|
| `%Y`, `%y` | Year with four or two digits | `2026`, `26` |
| `%m`, `%-m` | Month, with or without a leading zero | `03`, `3` |
| `%B`, `%b` | Month name, full or short | `March`, `Mar` |
| `%d`, `%-d` | Day of the month | `05`, `5` |
| `%j`, `%-j` | Day of the year | `064`, `64` |
| `%A`, `%a` | Name of the weekday, full or short | `Thursday`, `Thu` |
| `%w`, `%u` | Weekday from 0 (Sunday), or ISO from 1 (Monday) | `4`, `4` |
| `%G`, `%V` | ISO year and week | `2026`, `10` |
| `%U`, `%W` | Week of the year, starting on Sunday or Monday | `09`, `09` |
| `%H`, `%-H` | Hour of 24 | `07`, `7` |
| `%I`, `%-I`, `%p` | Hour of 12, `AM` or `PM` | `07`, `7`, `AM` |
| `%M`, `%-M` | Minute | `04`, `4` |
| `%S`, `%-S` | Second | `09`, `9` |
| `%g`, `%f`, `%n` | Milliseconds, microseconds, nanoseconds | `012`, `012345`, `012345000` |
| `%z` | UTC offset, for a `TIMESTAMPTZ` in the session time zone | `+00` |
| `%Z` | Name of the session time zone, empty for types without a zone. Not in `strptime` | `UTC` |
| `%x`, `%X`, `%c` | ISO date, ISO time, both | `2026-03-05`, `07:04:09`, `2026-03-05 07:04:09` |
| `%%` | A percent sign | `%` |

## Time zones

### timezone

`timezone(zone VARCHAR, value TIMESTAMP) → TIMESTAMPTZ`<br>
`timezone(zone VARCHAR, value TIMESTAMPTZ) → TIMESTAMP`<br>
`timezone(value TIMESTAMPTZ) → BIGINT`

Function form of `value AT TIME ZONE zone`. A `TIMESTAMP` is read as local time in the zone and becomes a point in time; a `TIMESTAMPTZ` becomes the local time there. With one argument, it returns the UTC offset in seconds.

```sql
SELECT timezone('America/New_York', TIMESTAMP '2026-12-25 09:00:00');
-- 2026-12-25 14:00:00+00
SELECT timezone('America/New_York', TIMESTAMPTZ '2026-12-25 14:00:00+00');
-- 2026-12-25 09:00:00
SELECT TIMESTAMPTZ '2026-12-25 14:00:00+00' AT TIME ZONE 'Asia/Tokyo';
-- 2026-12-25 23:00:00
```
