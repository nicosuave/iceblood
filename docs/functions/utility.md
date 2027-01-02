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

### alias

`alias(expression ANY) → VARCHAR`

Name of the column that the expression makes: its alias, the column's own name, or the expression [as text](../queries.md#select-list).

```sql
SELECT alias(n) FROM (SELECT 1 AS n);  -- 'n'
SELECT alias(1 + 2);                   -- '(1 + 2)'
SELECT alias(1 + 2) AS three;          -- 'three'
```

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

### cast_to_type

`cast_to_type(value, other T) → T`

`value` as the type of `other`, whose value doesn't matter.

```sql
SELECT cast_to_type(' 42', NULL::INTEGER);  -- 42
```

### replace_type

`replace_type(value, old T, new U)`

`value` with each part that has the type of `old` cast to the type of `new`, also inside lists, structs, maps and unions.

```sql
SELECT replace_type({'a': 3.14159::DOUBLE, 'b': 'x'}, NULL::DOUBLE, NULL::DECIMAL(15, 2));  -- {'a': 3.14, 'b': x}
```

### constant_or_null

`constant_or_null(value T, other, ...) → T`

`value`, or `NULL` if any of the others is `NULL`.

```sql
SELECT constant_or_null(1, 10);    -- 1
SELECT constant_or_null(1, NULL);  -- NULL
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

### current_database

`current_database() → VARCHAR`

Name of the current catalog.

```sql
SELECT current_database();  -- 'iceberg'
```

### current_schema

`current_schema() → VARCHAR`

Name of the current schema, as set by `USE`, `main` if none is set.

```sql
SELECT current_schema();  -- 'main'
```

### nextval

`nextval(sequence VARCHAR) → BIGINT`

Advances a sequence and returns its next value.

```sql
CREATE SEQUENCE steps START 100 INCREMENT 10;
SELECT nextval('steps') AS id, name
FROM (VALUES ('a'), ('b')) names(name) ORDER BY name;
```

```text
┌───────┬─────────┐
│  id   │  name   │
│ int64 │ varchar │
├───────┼─────────┤
│   100 │ a       │
│   110 │ b       │
└───────┴─────────┘
```

### currval

`currval(sequence VARCHAR) → BIGINT`

The value that `nextval` returned last. Fails before the first call of `nextval` in the session.

```sql
CREATE SEQUENCE ids START 10;
SELECT nextval('ids');
SELECT nextval('ids') AS next, currval('ids') AS current;
```

```text
┌───────┬─────────┐
│ next  │ current │
│ int64 │  int64  │
├───────┼─────────┤
│    11 │      11 │
└───────┴─────────┘
```

### version

`version() → VARCHAR`

Version of iceblood and the commit it was built from. See [version](../functions.md#version).

```sql
SELECT version();
```

## Full-text search

Described with their indexes on the page about [full-text search](../search.md#full-text-search). The query text must be constant, and an optional last argument names a stemmer.

| Function | Returns | Description | Example |
|---|---|---|---|
| `hasToken(column, token)` | BOOLEAN | Whether the text has the token | `hasToken('red green apple', 'green')` → `true` |
| `hasAllTokens(column, query)` | BOOLEAN | Whether it has all tokens of the query | `hasAllTokens('red green apple', 'apple red')` → `true` |
| `hasAnyTokens(column, query)` | BOOLEAN | Whether it has any token of the query | `hasAnyTokens('red green apple', 'blue red')` → `true` |
| `hasPhrase(column, query)` | BOOLEAN | Whether it has the tokens in that order, side by side | `hasPhrase('red green apple', 'green apple')` → `true` |
| `hasTokenPrefix(column, prefix)` | BOOLEAN | Whether a token starts with the prefix | `hasTokenPrefix('red green apple', 'gre')` → `true` |
| `hasTokenFuzzy(column, token [, distance])` | BOOLEAN | Whether a token is within an edit distance | `hasTokenFuzzy('red green apple', 'aple')` → `true` |

`bm25` and `bm25f` score the rows of a table, so that their results depend on all its rows:

| Function | Returns | Description |
|---|---|---|
| `bm25(column, query [, stemmer])` | DOUBLE | BM25 score of the row |
| `bm25f(columns, query [, weights] [, stemmer])` | DOUBLE | BM25F score over several columns |

```sql
CREATE TABLE notes (id INTEGER, title VARCHAR, body VARCHAR);
INSERT INTO notes VALUES
  (1, 'Apples', 'red green apple'), (2, 'Pears', 'green pear'), (3, 'Plums', 'blue plum');
SELECT id, round(bm25(body, 'green apple'), 3) AS score,
  round(bm25f([title, body], 'green pears'), 3) AS fielded
FROM notes ORDER BY score DESC;
```

```text
┌───────┬────────┬─────────┐
│  id   │ score  │ fielded │
│ int32 │ double │ double  │
├───────┼────────┼─────────┤
│     1 │   0.59 │   0.197 │
│     2 │  0.227 │   0.688 │
│     3 │    0.0 │     0.0 │
└───────┴────────┴─────────┘
```
