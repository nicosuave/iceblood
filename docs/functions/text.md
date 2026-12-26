# Text functions

Functions over `VARCHAR`. Positions start at 1, and lengths and positions count Unicode code points unless a function says otherwise. A function returns `NULL` when any argument is `NULL`, except where noted. For patterns, see [regular expressions](regex.md); for bytes and hashes, [blobs, encodings and hashes](blob.md).

## Concatenation and repetition

### concat

`concat(value ANY, ...) → VARCHAR`

Concatenates the text of all arguments. Unlike the `||` operator, `NULL` arguments are skipped. With lists as arguments, it returns the concatenated list.

```sql
SELECT concat('part-', 7, NULL, '.parquet');  -- 'part-7.parquet'
SELECT 'part-' || NULL;                       -- NULL
SELECT concat([1, 2], [3]);                   -- [1, 2, 3]
```

### concat_ws

`concat_ws(separator VARCHAR, value ANY, ...) → VARCHAR`

Concatenates the values with `separator` between them. `NULL` values are skipped along with their separator; a `NULL` separator gives `NULL`.

```sql
SELECT concat_ws('/', 'warehouse', NULL, 'db', 'orders');
-- 'warehouse/db/orders'
```

### repeat

`repeat(string VARCHAR, count BIGINT) → VARCHAR`<br>
`repeat(list T[], count BIGINT) → T[]`

Repeats a string, blob or list `count` times. A count of 0 or less gives an empty value.

```sql
SELECT repeat('ab', 3);    -- 'ababab'
SELECT repeat([0, 1], 2);  -- [0, 1, 0, 1]
SELECT repeat('ab', 0);    -- ''
```

### lpad

`lpad(string VARCHAR, length BIGINT, pad VARCHAR) → VARCHAR`

Pads on the left with `pad`, repeated and cut as needed, to `length` characters. A longer string is cut to its first `length` characters. Fails if `pad` is empty and needed.

```sql
SELECT lpad('42', 5, '0');      -- '00042'
SELECT lpad('123456', 3, '0');  -- '123'
```

### rpad

`rpad(string VARCHAR, length BIGINT, pad VARCHAR) → VARCHAR`

Pads on the right with `pad` to `length` characters, and truncates longer strings to `length`.

```sql
SELECT rpad('ab', 5, '.-');     -- 'ab.-.'
SELECT rpad('123456', 3, '0');  -- '123'
```

### format

`format(format VARCHAR, value ANY, ...) → VARCHAR`

Formats values with [fmt](https://fmt.dev) replacement fields: `{}` in argument order, `{0}` by index, and a specification after a colon for width, alignment, precision and base. `{:,}` groups thousands.

```sql
SELECT format('{}: {:.2f}', 'total', 1234.5678);   -- 'total: 1234.57'
SELECT format('{1}-{0}', 'a', 'b');                -- 'b-a'
SELECT format('{:,}', 1234567);                    -- '1,234,567'
SELECT format('{:>6}|{:<6}|{:x}', 'r', 'l', 255);  -- '     r|l     |ff'
```

### printf

`printf(format VARCHAR, value ANY, ...) → VARCHAR`

Formats values with C `printf` specifiers. `%,d` groups thousands.

```sql
SELECT printf('%s: %.2f', 'total', 1234.5678);  -- 'total: 1234.57'
SELECT printf('%05d %x %e', 42, 255, 0.00012);  -- '00042 ff 1.200000e-04'
SELECT printf('%,d', 1234567);                  -- '1,234,567'
```

### bar

`bar(x DOUBLE, min DOUBLE, max DOUBLE [, width DOUBLE]) → VARCHAR`

Draws a horizontal bar whose length is proportional to `x - min` and which is `width` characters long (80 by default) at `max`. Block characters give a resolution of 1/8 character.

```sql
SELECT bar(5, 0, 10, 8);    -- '████    '
SELECT bar(3.3, 0, 10, 8);  -- '██▋     '
```

## Case and whitespace

### upper

`upper(string VARCHAR) → VARCHAR`

**Aliases**: `ucase`

Converts to upper case with Unicode's one-to-one mappings.

```sql
SELECT upper('Überblick');  -- 'ÜBERBLICK'
```

### lower

`lower(string VARCHAR) → VARCHAR`

**Aliases**: `lcase`

Converts to lower case with Unicode's one-to-one mappings.

```sql
SELECT lower('ÅNGSTRÖM');  -- 'ångström'
```

### trim

`trim(string VARCHAR [, characters VARCHAR]) → VARCHAR`

Removes characters from both ends: spaces, or any character of the set `characters`.

```sql
SELECT trim('  iceberg  ');    -- 'iceberg'
SELECT trim('>>key<<', '<>');  -- 'key'
```

### ltrim

`ltrim(string VARCHAR [, characters VARCHAR]) → VARCHAR`

Removes spaces, or any character of the set `characters`, from the start.

```sql
SELECT ltrim('00042', '0');  -- '42'
```

### rtrim

`rtrim(string VARCHAR [, characters VARCHAR]) → VARCHAR`

Removes spaces, or any character of the set `characters`, from the end.

```sql
SELECT rtrim('1.500', '0');  -- '1.5'
```

## Substrings and splitting

### substring

`substring(string VARCHAR, start BIGINT [, length BIGINT]) → VARCHAR`

**Aliases**: `substr`

Returns `length` characters from position `start`, or everything from there on. A negative `start` counts from the end. `substring(s FROM a FOR b)` is the same call, and `s[a:b]` slices with both bounds inclusive.

```sql
SELECT substring('iceberg', 4);      -- 'berg'
SELECT substring('iceberg', 1, 3);   -- 'ice'
SELECT substring('iceberg', -4, 2);  -- 'be'
SELECT 'iceberg'[4:5];               -- 'be'
```

### left

`left(string VARCHAR, count BIGINT) → VARCHAR`

Returns the first `count` characters. A negative count returns all but the last `-count`.

```sql
SELECT left('iceberg', 3);   -- 'ice'
SELECT left('iceberg', -3);  -- 'iceb'
```

### right

`right(string VARCHAR, count BIGINT) → VARCHAR`

Returns the last `count` characters. A negative count returns all but the first `-count`.

```sql
SELECT right('iceberg', 4);   -- 'berg'
SELECT right('iceberg', -4);  -- 'erg'
```

### split_part

`split_part(string VARCHAR, separator VARCHAR, index BIGINT) → VARCHAR`

Splits at `separator` and returns the part at `index`. Negative indexes count from the end. An index out of range gives an empty string.

```sql
SELECT split_part('db.schema.table', '.', 2);   -- 'schema'
SELECT split_part('db.schema.table', '.', -1);  -- 'table'
SELECT split_part('db.schema.table', '.', 9);   -- ''
```

### string_split

`string_split(string VARCHAR, separator VARCHAR) → VARCHAR[]`

**Aliases**: `split`, `str_split`, `string_to_array`

Splits at every occurrence of `separator`. An empty separator splits into characters, and a `NULL` separator returns the whole string as the only part. See [`string_split_regex`](regex.md#string_split_regex) for patterns.

```sql
SELECT string_split('a,b,,c', ',');  -- [a, b, '', c]
SELECT string_split('abc', '');      -- [a, b, c]
```

### overlay

`overlay(string VARCHAR, replacement VARCHAR, start BIGINT [, count BIGINT]) → VARCHAR`

Replaces `count` characters from position `start`, by default as many as `replacement` has. `overlay(s PLACING r FROM a FOR n)` is the same call.

```sql
SELECT overlay('2026-01-15', '12', 6);    -- '2026-12-15'
SELECT overlay('iceberg', 'land', 4, 4);  -- 'iceland'
```

## Search and replacement

### contains

`contains(string VARCHAR, search VARCHAR) → BOOLEAN`

Whether `search` occurs in the string. An empty `search` always does. Also defined for [lists](list.md#list_contains), [maps](struct-map.md#map_contains) and [structs](struct-map.md#struct_contains).

```sql
SELECT contains('iceberg', 'berg');  -- true
SELECT contains('iceberg', 'Berg');  -- false
```

### starts_with

`starts_with(string VARCHAR, search VARCHAR) → BOOLEAN`

**Aliases**: `prefix`

Whether the string starts with `search`. The operator form is `string ^@ search`. A constant prefix on a column prunes files, row groups and pages by their minimum and maximum.

```sql
SELECT starts_with('s3://bucket/key', 's3://');  -- true
SELECT 's3://bucket/key' ^@ 'gs://';             -- false
```

### ends_with

`ends_with(string VARCHAR, search VARCHAR) → BOOLEAN`

**Aliases**: `suffix`

Whether the string ends with `search`.

```sql
SELECT ends_with('data.parquet', '.parquet');  -- true
```

### instr

`instr(string VARCHAR, search VARCHAR) → BIGINT`

**Aliases**: `strpos`, `position`

Position of the first occurrence of `search`, or 0 if there is none. `position(search IN string)` takes them in the other order.

```sql
SELECT instr('iceberg', 'berg');    -- 4
SELECT instr('iceberg', 'x');       -- 0
SELECT position('e' IN 'iceberg');  -- 3
```

### replace

`replace(string VARCHAR, source VARCHAR, target VARCHAR) → VARCHAR`

Replaces every occurrence of `source`. An empty `source` leaves the string as it is.

```sql
SELECT replace('a-b-c', '-', '_');  -- 'a_b_c'
```

### translate

`translate(string VARCHAR, from VARCHAR, to VARCHAR) → VARCHAR`

Replaces each character of `from` by the one at the same position in `to`. Characters of `from` beyond the length of `to` are deleted.

```sql
SELECT translate('1,234.50', ',.', '.,');  -- '1.234,50'
SELECT translate('(555) 010', '() ', '');  -- '555010'
```

## Length and characters

### length

`length(string VARCHAR) → BIGINT`

**Aliases**: `len`, `char_length`, `character_length`

Number of code points. For lists, the number of elements; for `BIT`, the number of bits.

```sql
SELECT length('naïve');       -- 5
SELECT length('🧊❄️');         -- 3
SELECT length([1, NULL, 3]);  -- 3
```

### strlen

`strlen(string VARCHAR) → BIGINT`

Number of bytes in UTF-8.

```sql
SELECT strlen('naïve');  -- 6
```

### ascii

`ascii(string VARCHAR) → INTEGER`

Code point of the first character, 0 for an empty string.

```sql
SELECT ascii('A');  -- 65
```

### unicode

`unicode(string VARCHAR) → INTEGER`

**Aliases**: `ord`

Code point of the first character, -1 for an empty string.

```sql
SELECT unicode('é');  -- 233
SELECT unicode('');   -- -1
```

### chr

`chr(code BIGINT) → VARCHAR`

Returns the character with a code point. Fails for numbers that aren't code points.

```sql
SELECT chr(10052);  -- '❄'
```

### reverse

`reverse(string VARCHAR) → VARCHAR`

Reverses the string by grapheme cluster, so that combining characters stay with their base.

```sql
SELECT reverse('iceberg');  -- 'grebeci'
```

## Grapheme clusters

A grapheme cluster is what a reader sees as one character, such as an emoji with a skin tone. These are the variants of `length`, `left`, `right` and `substring` that count clusters instead of code points.

| Function | Returns | Description | Example |
|---|---|---|---|
| `length_grapheme(string)` | BIGINT | Number of clusters | `length_grapheme('🤦🏼‍♂️!')` → `2` |
| `left_grapheme(string, count)` | VARCHAR | First `count` clusters | `left_grapheme('🤦🏼‍♂️🧊', 1)` → `'🤦🏼‍♂️'` |
| `right_grapheme(string, count)` | VARCHAR | Last `count` clusters | `right_grapheme('🤦🏼‍♂️🧊', 1)` → `'🧊'` |
| `substring_grapheme(string, start [, length])` | VARCHAR | `length` clusters from `start` | `substring_grapheme('a🤦🏼‍♂️🧊', 2, 1)` → `'🤦🏼‍♂️'` |

## Normalization

### strip_accents

`strip_accents(string VARCHAR) → VARCHAR`

Removes accents and other diacritics.

```sql
SELECT strip_accents('Žižek à Málaga');  -- 'Zizek a Malaga'
```

### nfc_normalize

`nfc_normalize(string VARCHAR) → VARCHAR`

Converts to Unicode normalization form C, so that composed and decomposed forms of a character compare equal.

```sql
SELECT nfc_normalize('e' || chr(769)) = 'é';  -- true
```

### icu_sort_key

`icu_sort_key(string VARCHAR, language VARCHAR) → VARCHAR`

Returns the sort key of a string in hexadecimal digits. Keys order as the language orders the strings. The language is a [collation](../queries.md#text-time-zones-and-collations) such as `sv`, or a language tag with collation settings.

```sql
SELECT icu_sort_key('zåb', 'sv');  -- '5D5E79042D01070107'
```

### stem

`stem(word VARCHAR, language VARCHAR) → VARCHAR`

Reduces a word to its stem with the Snowball stemmer of the language. See [stemming](../search.md#stemming) for its use in full-text search.

```sql
SELECT stem('searching', 'english');  -- 'search'
```

## Similarity

### levenshtein

`levenshtein(a VARCHAR, b VARCHAR) → BIGINT`

**Aliases**: `editdist3`

Minimum number of single-character insertions, deletions and substitutions that turn `a` into `b`.

```sql
SELECT levenshtein('kitten', 'sitting');  -- 3
```

### damerau_levenshtein

`damerau_levenshtein(a VARCHAR, b VARCHAR) → BIGINT`

Like `levenshtein`, but swapping two adjacent characters counts as one edit.

```sql
SELECT damerau_levenshtein('parqute', 'parquet');  -- 1
SELECT levenshtein('parqute', 'parquet');          -- 2
```

### hamming

`hamming(a VARCHAR, b VARCHAR) → BIGINT`

**Aliases**: `mismatches`

Number of positions at which the strings differ. Fails if their lengths differ.

```sql
SELECT hamming('10110', '11100');  -- 2
```

### jaccard

`jaccard(a VARCHAR, b VARCHAR) → DOUBLE`

Jaccard similarity of the sets of characters, from 0 to 1. Fails for empty strings.

```sql
SELECT jaccard('duck', 'luck');  -- 0.6
```

### jaro_similarity

`jaro_similarity(a VARCHAR, b VARCHAR [, score_cutoff DOUBLE]) → DOUBLE`

Jaro similarity, from 0 to 1. Results below `score_cutoff` are returned as 0.

```sql
SELECT jaro_similarity('martha', 'marhta');        -- 0.9444444444444445
SELECT jaro_similarity('martha', 'marhta', 0.95);  -- 0.0
```

### jaro_winkler_similarity

`jaro_winkler_similarity(a VARCHAR, b VARCHAR [, score_cutoff DOUBLE]) → DOUBLE`

Jaro similarity with a bonus for a common prefix of up to four characters. Results below `score_cutoff` are returned as 0.

```sql
SELECT jaro_winkler_similarity('martha', 'marhta');  -- 0.9611111111111111
```

## Sizes and paths

### format_bytes

`format_bytes(bytes BIGINT) → VARCHAR`

**Aliases**: `formatReadableSize`

Formats a number of bytes with binary units (1 KiB = 1024 bytes).

```sql
SELECT format_bytes(16384);       -- '16.0 KiB'
SELECT format_bytes(1500000000);  -- '1.3 GiB'
```

### formatReadableDecimalSize

`formatReadableDecimalSize(bytes BIGINT) → VARCHAR`

Formats a number of bytes with decimal units (1 kB = 1000 bytes).

```sql
SELECT formatReadableDecimalSize(1500000000);  -- '1.5 GB'
```

### parse_formatted_bytes

`parse_formatted_bytes(string VARCHAR) → UBIGINT`

Parses a size with a decimal (`kB`, `MB`, `GB`, `TB`) or binary unit (`KiB` to `TiB`) into bytes. Fails without a unit.

```sql
SELECT parse_formatted_bytes('16 KiB');  -- 16384
SELECT parse_formatted_bytes('1.5 GB');  -- 1500000000
```

### parse_filename

`parse_filename(path VARCHAR [, trim_extension BOOLEAN] [, separator VARCHAR]) → VARCHAR`

Last component of a path, without its extension if `trim_extension` is true. `separator` is `'system'` (default), `'both_slash'`, `'forward_slash'` or `'backslash'`, here and in the functions below.

```sql
SELECT parse_filename('s3://b/data/part-0.parquet');        -- 'part-0.parquet'
SELECT parse_filename('s3://b/data/part-0.parquet', true);  -- 'part-0'
```

### parse_dirname

`parse_dirname(path VARCHAR [, separator VARCHAR]) → VARCHAR`

First component of a path, its top-level directory.

```sql
SELECT parse_dirname('data/2026/part-0.parquet');  -- 'data'
```

### parse_dirpath

`parse_dirpath(path VARCHAR [, separator VARCHAR]) → VARCHAR`

The path without its last component.

```sql
SELECT parse_dirpath('data/2026/part-0.parquet');  -- 'data/2026'
```

### parse_path

`parse_path(path VARCHAR [, separator VARCHAR]) → VARCHAR[]`

All components of a path.

```sql
SELECT parse_path('data/2026/part-0.parquet');  -- [data, 2026, part-0.parquet]
```

### path_join

`path_join(path VARCHAR, ...) → VARCHAR`

Joins path components and resolves `.` and `..`. Fails if a later component is an absolute path.

```sql
SELECT path_join('data', '2026', 'part-0.parquet');  -- 'data/2026/part-0.parquet'
SELECT path_join('data/2026', '../2025');            -- 'data/2025'
```

### hive_partition_component

`hive_partition_component(name VARCHAR, value ANY) → VARCHAR`

Name of the Hive directory for a partition column and its value. Both are escaped like [`url_encode`](blob.md#url_encode); `NULL` becomes `__HIVE_DEFAULT_PARTITION__`.

```sql
SELECT hive_partition_component('day', '2026/01');  -- 'day=2026%2F01'
```
