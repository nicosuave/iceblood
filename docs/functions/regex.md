# Regular expressions

Patterns have [RE2 syntax](https://github.com/google/re2/wiki/Syntax), which has no backreferences or lookaround, and match in time linear in the input. Invalid patterns fail. A constant pattern is compiled once per query.

The `options` argument is a string of letters:

| Option | Effect |
|---|---|
| `c` | Case-sensitive matching (default) |
| `i` | Case-insensitive matching |
| `l` | Match the pattern as literal text |
| `m`, `n`, `p` | `.` doesn't match a newline (default) |
| `s` | `.` matches a newline |
| `g` | Replace all occurrences, `regexp_replace` only |

## Matching

### regexp_matches

`regexp_matches(string VARCHAR, pattern VARCHAR [, options VARCHAR]) → BOOLEAN`

Whether any part of the string matches.

```sql
SELECT regexp_matches('part-0001.parquet', '\d{4}');    -- true
SELECT regexp_matches('ERROR: timeout', 'error', 'i');  -- true
```

### regexp_full_match

`regexp_full_match(string VARCHAR, pattern VARCHAR [, options VARCHAR]) → BOOLEAN`

Whether the whole string matches. `string ~ pattern` is the operator form, and `string SIMILAR TO pattern` is equivalent.

```sql
SELECT regexp_full_match('part-0001', '\d{4}');  -- false
SELECT '0001' ~ '\d{4}';                         -- true
```

## Extraction

### regexp_extract

`regexp_extract(string VARCHAR, pattern VARCHAR [, group INTEGER] [, options VARCHAR]) → VARCHAR`<br>
`regexp_extract(string VARCHAR, pattern VARCHAR, names VARCHAR[] [, options VARCHAR]) → STRUCT`

Returns the first match, or its capture group `group` (0 is the whole match). Without a match, it returns an empty string. A list of names returns the capture groups as a struct with those fields, and fails if the pattern has fewer groups.

```sql
SELECT regexp_extract('2026-12-25', '(\d+)-(\d+)');     -- '2026-12'
SELECT regexp_extract('2026-12-25', '(\d+)-(\d+)', 2);  -- '12'
SELECT regexp_extract('2026-12-25', '(\d+)-(\d+)', ['y', 'm']);
-- {'y': 2026, 'm': 12}
SELECT regexp_extract('none', '\d+');                   -- ''
```

### regexp_extract_all

`regexp_extract_all(string VARCHAR, pattern VARCHAR [, group INTEGER] [, options VARCHAR]) → VARCHAR[]`<br>
`regexp_extract_all(string VARCHAR, pattern VARCHAR, names VARCHAR[] [, options VARCHAR]) → STRUCT[]`

Returns all non-overlapping matches, or capture group `group` of each. A list of names returns a list of structs.

```sql
SELECT regexp_extract_all('a=1, b=22', '\d+');            -- [1, 22]
SELECT regexp_extract_all('a=1, b=22', '(\w)=(\d+)', 1);  -- [a, b]
```

## Replacement and splitting

### regexp_replace

`regexp_replace(string VARCHAR, pattern VARCHAR, replacement VARCHAR [, options VARCHAR]) → VARCHAR`

Replaces the first match, or every match with option `g`. `\1` to `\9` in the replacement stand for capture groups and `\0` for the whole match.

```sql
SELECT regexp_replace('a1b22', '\d+', '#');                   -- 'a#b22'
SELECT regexp_replace('a1b22', '\d+', '#', 'g');              -- 'a#b#'
SELECT regexp_replace('Doe, Jane', '(\w+), (\w+)', '\2 \1');  -- 'Jane Doe'
```

### string_split_regex

`string_split_regex(string VARCHAR, pattern VARCHAR [, options VARCHAR]) → VARCHAR[]`

**Aliases**: `str_split_regex`, `regexp_split_to_array`

Splits at every match.

```sql
SELECT string_split_regex('a, b;c', '[,;]\s*');  -- [a, b, c]
```

### regexp_split_to_table

`regexp_split_to_table(string VARCHAR, pattern VARCHAR) → VARCHAR`

Splits at every match and returns one row per part, like `unnest(string_split_regex(..))`.

```sql
SELECT regexp_split_to_table('a, b;c', '[,;]\s*') AS part;
```

```text
┌─────────┐
│  part   │
│ varchar │
├─────────┤
│ a       │
│ b       │
│ c       │
└─────────┘
```

### regexp_escape

`regexp_escape(string VARCHAR) → VARCHAR`

Escapes the characters that have a meaning in patterns, so that the result matches the string literally.

```sql
SELECT regexp_escape('a.b*c');  -- 'a\.b\*c'
```

## LIKE with an escape character

Function forms of `LIKE` and `ILIKE` with an `ESCAPE` clause. In the pattern, `%` matches any sequence and `_` one character, unless preceded by the escape character. All return `BOOLEAN`.

| Function | Description | Example |
|---|---|---|
| `like_escape(string, pattern, escape)` | `string LIKE pattern ESCAPE escape` | `like_escape('100%', '100$%', '$')` → `true` |
| `not_like_escape(string, pattern, escape)` | `string NOT LIKE pattern ESCAPE escape` | `not_like_escape('1000', '100$%', '$')` → `true` |
| `ilike_escape(string, pattern, escape)` | `string ILIKE pattern ESCAPE escape` | `ilike_escape('A%', 'a$%', '$')` → `true` |
| `not_ilike_escape(string, pattern, escape)` | `string NOT ILIKE pattern ESCAPE escape` | `not_ilike_escape('A%', 'a$%', '$')` → `false` |
