# Conditional, session and other functions

## NULL and conditions

### coalesce

`coalesce(value T, ...) → T`

The first argument that isn't `NULL`. Later arguments aren't evaluated.

```sql
SELECT coalesce(NULL, 7, 8);  -- 7
```

### ifnull

`ifnull(value T, default T) → T`

**Aliases**: `nvl`

`coalesce` with two arguments.

```sql
SELECT ifnull(NULL, 7);  -- 7
```

### nullif

`nullif(value T, other T) → T`

`NULL` if both are equal, else `value`. Often used against division by zero.

```sql
SELECT nullif(0, 0);       -- NULL
SELECT 10 / nullif(0, 0);  -- NULL
```

### if

`if(condition BOOLEAN, then T, else T) → T`

**Aliases**: `iff`

`then` if the condition is true, else `else`, also for a condition that is `NULL`.

```sql
SELECT if(3 > 2, 'yes', 'no');  -- 'yes'
SELECT if(NULL, 'yes', 'no');   -- 'no'
```

## Errors

### try

`try(expression T) → T`

`NULL` if the expression fails for a row.

```sql
SELECT try(1 // 0);          -- NULL
SELECT try('abc'::INTEGER);  -- NULL
```

### error

`error(message VARCHAR) → NULL`

Makes the query fail with a message when it is evaluated, for instance in a `CASE`.

```sql
SELECT error('no such region');  -- error: no such region
```

### assert_true

`assert_true(condition BOOLEAN [, message VARCHAR]) → NULL`

Makes the query fail if the condition isn't true, else returns `NULL`.

```sql
SELECT assert_true(1 < 2);                  -- NULL
SELECT assert_true(1 > 2, 'out of order');  -- error: Assertion: out of order
```

## Types

### typeof

`typeof(value ANY) → VARCHAR`

Name of the type of an expression.

```sql
SELECT typeof(1 / 2);  -- 'DOUBLE'
SELECT typeof([1.5]);  -- 'DECIMAL(2,1)[]'
```

### try_cast

`try_cast(value AS type) → type`

Like `CAST`, but `NULL` if the value can't be converted. `CAST(value AS type)` and `value::type` fail.

```sql
SELECT try_cast('12' AS INTEGER);   -- 12
SELECT try_cast('abc' AS INTEGER);  -- NULL
```

## UUIDs

### uuid

`uuid() → UUID`

**Aliases**: `gen_random_uuid`, `uuidv4`

A random UUID (version 4), drawn for each row.

```sql
SELECT uuid();
```

### uuidv7

`uuidv7() → UUID`

A UUID of version 7, which starts with the time of the query and so sorts by it.

```sql
SELECT uuidv7();
```

### uuid_extract_version

`uuid_extract_version(id UUID) → UINTEGER`

The version of a UUID.

```sql
SELECT uuid_extract_version('019b5a6e-1c00-7000-8000-000000000000'::UUID);  -- 7
```

### uuid_extract_timestamp

`uuid_extract_timestamp(id UUID) → TIMESTAMP WITH TIME ZONE`

The time in a UUID of version 7. Fails for other versions.

```sql
SELECT uuid_extract_timestamp('019b5a6e-1c00-7000-8000-000000000000'::UUID);
-- 2025-12-26 11:32:04.224+00
```

## Session

### getvariable

`getvariable(name VARCHAR) → type of the variable`

Value of a variable that `SET VARIABLE` has set, or `NULL`. See [session state](../sql.md).

```sql
SET VARIABLE since = DATE '2026-01-01';
SELECT getvariable('since');
```

### current_setting

`current_setting(name VARCHAR) → type of the setting`

Value of a setting.

```sql
SELECT current_setting('TimeZone');  -- 'UTC'
```

| Function | Returns | Description |
|---|---|---|
| `current_database()` | VARCHAR | Current catalog |
| `current_schema()` | VARCHAR | Current schema |
| `nextval(sequence)` | BIGINT | Advances a sequence and returns its next value |
| `currval(sequence)` | BIGINT | The value that `nextval` returned last |

### version

`version() → VARCHAR`

Version of iceblood and the commit it was built from. See [version](../functions.md#version).

```sql
SELECT version();
```

## Full-text search

Described with their indexes on the page about [full-text search](../search.md#full-text-search). The query text must be constant, and an optional last argument names a stemmer.

| Function | Returns | Description |
|---|---|---|
| `hasToken(column, token)` | BOOLEAN | Whether the text has the token |
| `hasAllTokens(column, query)` | BOOLEAN | Whether it has all tokens of the query |
| `hasAnyTokens(column, query)` | BOOLEAN | Whether it has any token of the query |
| `hasPhrase(column, query)` | BOOLEAN | Whether it has the tokens in that order, side by side |
| `hasTokenPrefix(column, prefix)` | BOOLEAN | Whether a token starts with the prefix |
| `hasTokenFuzzy(column, token [, distance])` | BOOLEAN | Whether a token is within an edit distance |
| `bm25(column, query)` | DOUBLE | BM25 score of the row |
| `bm25f(columns, query [, weights])` | DOUBLE | BM25F score over several columns |
