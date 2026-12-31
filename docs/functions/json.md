# JSON and VARIANT functions

`JSON` values are stored as text and parsed when they are used; `VARIANT` values are stored in a binary form that files can shred into typed columns, see [`VARIANT`](../sql.md#variant). For files, see [JSON files](../json.md).

A **path** is a JSONPath (`'$.a.b[0]'`), a JSON Pointer (`'/a/b/0'`), or just a key (`'a'`). `[0]` is the first element of an array, `[#-1]` the last, and `*` stands for every key or element, which makes the result a list. A list of paths gives a list of results. A missing path gives `NULL`, and malformed JSON is an error.

## Extraction

### json_extract

`json_extract(json JSON, path VARCHAR | BIGINT | VARCHAR[]) → JSON`

**Aliases**: `json_extract_path`

The value at a path as `JSON`. The operator form is `json -> path`, which needs parentheses in comparisons because of its low precedence, as in DuckDB: `j -> 'a' = 1` is `j -> ('a' = 1)`.

```sql
SELECT json_extract('{"a": {"b": [1, 2]}}', '$.a.b');     -- [1,2]
SELECT json_extract('{"a": {"b": [1, 2]}}', '$.a.b[*]');  -- [1, 2]
SELECT '{"a": "x"}'::JSON -> 'a';                         -- "x"
```

### json_extract_string

`json_extract_string(json JSON, path VARCHAR | BIGINT | VARCHAR[]) → VARCHAR`

**Aliases**: `json_extract_path_text`

The value at a path as text, strings without their quotes. The operator form is `json ->> path`.

```sql
SELECT json_extract_string('{"a": "x"}', '$.a');  -- 'x'
SELECT '{"a": "x"}'::JSON ->> 'a';                -- 'x'
```

### json_value

`json_value(json JSON, path VARCHAR | BIGINT | VARCHAR[]) → VARCHAR`

The value at a path in its JSON form if it is a scalar, or `NULL` for an object or array. Strings keep their quotes.

```sql
SELECT json_value('{"a": "x", "b": [2]}', '$.a');  -- '"x"'
SELECT json_value('{"a": "x", "b": [2]}', '$.b');  -- NULL
```

### json_exists

`json_exists(json JSON, path VARCHAR | VARCHAR[]) → BOOLEAN`

Whether the path exists. A JSON `null` there counts.

```sql
SELECT json_exists('{"a": null}', '$.a');  -- true
SELECT json_exists('{"a": null}', '$.b');  -- false
```

### json_contains

`json_contains(json JSON, value JSON) → BOOLEAN`

Whether `value` occurs anywhere in `json`. An object is contained in one that has all its entries.

```sql
SELECT json_contains('{"a": [1, 2]}', '2');            -- true
SELECT json_contains('{"a": 1, "b": 2}', '{"b": 2}');  -- true
```

## Inspection

### json_type

`json_type(json JSON [, path VARCHAR]) → VARCHAR`

Type of the value: `OBJECT`, `ARRAY`, `VARCHAR`, `BIGINT`, `UBIGINT`, `DOUBLE`, `BOOLEAN` or `NULL`.

```sql
SELECT json_type('{"a": [1, 2]}');         -- 'OBJECT'
SELECT json_type('{"a": [1, 2]}', '$.a');  -- 'ARRAY'
```

### json_valid

`json_valid(json VARCHAR) → BOOLEAN`

Whether a string is well-formed JSON.

```sql
SELECT json_valid('{"a": 1}');  -- true
SELECT json_valid('{a: 1');     -- false
```

### json_keys

`json_keys(json JSON [, path VARCHAR]) → VARCHAR[]`

The keys of an object, or an empty list for other values.

```sql
SELECT json_keys('{"a": 1, "b": 2}');  -- [a, b]
```

### json_array_length

`json_array_length(json JSON [, path VARCHAR]) → UBIGINT`

Number of elements of an array, 0 for other values.

```sql
SELECT json_array_length('[1, 2, 3]');  -- 3
```

### json_structure

`json_structure(json JSON) → JSON`

The structure of a value with the type of each field, in the form that `from_json` takes.

```sql
SELECT json_structure('{"a": 1, "b": ["x"]}');  -- {"a":"UBIGINT","b":["VARCHAR"]}
```

## Rows from JSON

### json_each

`json_each(json JSON [, path VARCHAR]) → TABLE`

One row for each entry of an object or element of an array, for use in `FROM`. The columns are `key`, `value`, `type`, `atom` (the value if it is a scalar), `id`, `parent`, `fullkey` and `path`, plus a hidden 0-based `BIGINT` column `rowid` omitted by `*`.

```sql
SELECT key, value, type, fullkey FROM json_each('{"a": 1, "b": [2, 3]}');
```

```text
┌─────────┬───────┬─────────┬─────────┐
│   key   │ value │  type   │ fullkey │
│ varchar │ json  │ varchar │ varchar │
├─────────┼───────┼─────────┼─────────┤
│ a       │ 1     │ UBIGINT │ $.a     │
│ b       │ [2,3] │ ARRAY   │ $.b     │
└─────────┴───────┴─────────┴─────────┘
```

### json_tree

`json_tree(json JSON [, path VARCHAR]) → TABLE`

Like `json_each`, but descends through all nested objects and arrays, starting with the value itself.

```sql
SELECT fullkey, type, atom FROM json_tree('{"a": 1, "b": [2, 3]}');
```

```text
┌─────────┬─────────┬──────┐
│ fullkey │  type   │ atom │
│ varchar │ varchar │ json │
├─────────┼─────────┼──────┤
│ $       │ OBJECT  │ NULL │
│ $.a     │ UBIGINT │ 1    │
│ $.b     │ ARRAY   │ NULL │
│ $.b[0]  │ UBIGINT │ 2    │
│ $.b[1]  │ UBIGINT │ 3    │
└─────────┴─────────┴──────┘
```

## Conversion

### to_json

`to_json(value ANY) → JSON`

**Aliases**: `json_quote`

Converts any value to JSON.

```sql
SELECT to_json({'x': 1, 'y': ['a', NULL]});  -- {"x":1,"y":["a",null]}
```

### array_to_json

`array_to_json(list T[]) → JSON`

`to_json` for lists.

```sql
SELECT array_to_json([1, 2]);  -- [1,2]
```

### row_to_json

`row_to_json(s STRUCT) → JSON`

`to_json` for structs.

```sql
SELECT row_to_json({'x': 1});  -- {"x":1}
```

### json

`json(json VARCHAR) → JSON`

Parses and minifies a JSON text.

```sql
SELECT json('{ "a": [1,  2] }');  -- {"a":[1,2]}
```

### from_json

`from_json(json JSON, structure VARCHAR) → type given by structure`

**Aliases**: `json_transform`

Converts to the nested type that `structure` describes in JSON, such as `'{"a": "INTEGER", "b": ["VARCHAR"]}'`. Missing fields and values that can't be cast become `NULL`.

```sql
SELECT from_json('{"a": 1, "b": ["x"]}', '{"a": "INTEGER", "b": ["VARCHAR"]}');
-- {'a': 1, 'b': [x]}
SELECT from_json('{"a": "one"}', '{"a": "INTEGER"}');  -- {'a': NULL}
```

### from_json_strict

`from_json_strict(json JSON, structure VARCHAR) → type given by structure`

**Aliases**: `json_transform_strict`

Like `from_json`, but fails for missing fields and values that can't be cast.

```sql
SELECT from_json_strict('{"a": 1}', '{"a": "INTEGER"}');  -- {'a': 1}
```

## Construction and modification

### json_object

`json_object(key VARCHAR, value ANY, ...) → JSON`

Creates an object from keys and values in turn.

```sql
SELECT json_object('id', 7, 'tags', ['a', 'b']);  -- {"id":7,"tags":["a","b"]}
```

### json_array

`json_array(value ANY, ...) → JSON`

Creates an array.

```sql
SELECT json_array(1, 'a', NULL);  -- [1,"a",null]
```

### json_set

`json_set(json JSON, path VARCHAR, value JSON) → JSON`

Sets the value at a path, whether it exists or not. `value` is JSON itself: a string needs its quotes, as in `'"x"'` or `to_json('x')`. The same goes for the next two functions.

```sql
SELECT json_set('{"a": 1}', '$.a', '2');  -- {"a":2}
SELECT json_set('{"a": 1}', '$.b', '2');  -- {"a":1,"b":2}
```

### json_insert

`json_insert(json JSON, path VARCHAR, value JSON) → JSON`

Sets the value at a path only if nothing is there yet.

```sql
SELECT json_insert('{"a": 1}', '$.a', '2');  -- {"a":1}
SELECT json_insert('{"a": 1}', '$.b', '2');  -- {"a":1,"b":2}
```

### json_replace

`json_replace(json JSON, path VARCHAR, value JSON) → JSON`

Sets the value at a path only if there is one already.

```sql
SELECT json_replace('{"a": 1}', '$.a', '2');  -- {"a":2}
SELECT json_replace('{"a": 1}', '$.b', '2');  -- {"a":1}
```

### json_remove

`json_remove(json JSON, path VARCHAR) → JSON`

Removes the value at a path.

```sql
SELECT json_remove('{"a": 1, "b": 2}', '$.a');  -- {"b":2}
```

### json_merge_patch

`json_merge_patch(json JSON, patch JSON, ...) → JSON`

Applies merge patches ([RFC 7396](https://www.rfc-editor.org/rfc/rfc7396)): objects are merged recursively, other values replaced, and `null` in the patch removes a key.

```sql
SELECT json_merge_patch('{"a": 1, "b": {"c": 2}}', '{"a": null, "b": {"d": 3}}');
-- {"b":{"c":2,"d":3}}
```

### json_merge_patch_diff

`json_merge_patch_diff(old JSON, new JSON) → JSON`

The merge patch that turns `old` into `new`.

```sql
SELECT json_merge_patch_diff('{"a": 1, "b": 2}', '{"b": 3}');  -- {"a":null,"b":3}
```

### json_deep_merge

`json_deep_merge(json JSON, other JSON, ...) → JSON`

Merges objects recursively. Unlike in `json_merge_patch`, a `null` doesn't remove its key.

```sql
SELECT json_deep_merge('{"a": 1, "b": {"c": 2}}', '{"a": null, "b": {"d": 3}}');
-- {"a":1,"b":{"c":2,"d":3}}
```

### json_strip_nulls

`json_strip_nulls(json JSON) → JSON`

Removes the object fields whose value is `null`, at every level.

```sql
SELECT json_strip_nulls('{"a": null, "b": {"c": null, "d": 1}}');
-- {"b":{"d":1}}
```

### json_normalize

`json_normalize(json JSON) → VARCHAR`

A canonical form, for comparing documents: sorted keys, no whitespace.

```sql
SELECT json_normalize('{"b": 1, "a": 2.0}');  -- '{"a":2.0,"b":1}'
```

### json_pretty

`json_pretty(json JSON) → VARCHAR`

Formats with line breaks and an indentation of four spaces.

```sql
SELECT json_pretty('{"a": [1, 2]}');
```

## Aggregates

These use the [aggregate syntax](aggregate.md), including `ORDER BY`, `DISTINCT` and `FILTER`.

### json_group_array

`json_group_array(value ANY) → JSON`

Collects the values of a group into a JSON array, `NULL` included.

```sql
SELECT json_group_array(x) FROM (VALUES (1), (2)) t(x);  -- [1,2]
```

### json_group_object

`json_group_object(key VARCHAR, value ANY) → JSON`

Collects keys and values into a JSON object.

```sql
SELECT json_group_object(k, v) FROM (VALUES ('a', 1), ('b', 2)) t(k, v);
-- {"a":1,"b":2}
```

### json_group_structure

`json_group_structure(json JSON) → JSON`

The structure that fits all documents of a group, for use with `from_json`.

```sql
SELECT json_group_structure(j::JSON) FROM (VALUES ('{"a": 1}'), ('{"a": 2.5, "b": "x"}')) t(j);
-- {"a":"DOUBLE","b":"VARCHAR"}
```

## VARIANT

The functions that take the name of a field also take a list of names, and then return a list of results. A name is not a path: `'a.b'` is the field called `a.b`. For nested fields, use `v.a.b`.

### parse_json

`parse_json(json VARCHAR) → VARIANT`

Parses JSON text into a `VARIANT`.

```sql
SELECT parse_json('{"a": [1, 2]}');  -- {'a': [1, 2]}
```

### variant_extract

`variant_extract(v VARIANT, key VARCHAR | INTEGER) → VARIANT`

A field of an object by name, or an element of an array by position from 1. `v.key` and `v[1]` are the operator forms.

```sql
SELECT variant_extract({'a': [1, 2]}::VARIANT, 'a');  -- [1, 2]
SELECT variant_extract([10, 20]::VARIANT, 1);         -- 10
```

### variant_extract_string

`variant_extract_string(v VARIANT, field VARCHAR) → VARCHAR`

A field of an object as text.

```sql
SELECT variant_extract_string({'a': 1, 'b': 'x'}::VARIANT, ['b', 'c']);  -- [x, NULL]
SELECT variant_extract_string({'a': 'x'}::VARIANT, 'a');  -- 'x'
```

### variant_exists

`variant_exists(v VARIANT, field VARCHAR) → BOOLEAN`

Whether an object has the field.

```sql
SELECT variant_exists({'a': 1}::VARIANT, 'b');  -- false
```

### variant_contains

`variant_contains(v VARIANT, value VARIANT) → BOOLEAN`

Whether `value` occurs in `v`.

```sql
SELECT variant_contains([1, 2]::VARIANT, 2::VARIANT);  -- true
```

### variant_keys

`variant_keys(v VARIANT [, field VARCHAR]) → VARCHAR[]`

The keys of an object, or of the object in `field`, which the next functions take too.

```sql
SELECT variant_keys({'a': 1, 'b': 2}::VARIANT);  -- [a, b]
```

### variant_array_length

`variant_array_length(v VARIANT [, field VARCHAR]) → BIGINT`

Number of elements of an array.

```sql
SELECT variant_array_length([1, 2, 3]::VARIANT);  -- 3
```

### variant_type

`variant_type(v VARIANT [, field VARCHAR]) → VARCHAR`

Type of the value in JSON's terms.

```sql
SELECT variant_type([1, 2]::VARIANT);  -- 'ARRAY'
SELECT variant_type(1.5::VARIANT);     -- 'DECIMAL'
```

### variant_typeof

`variant_typeof(v VARIANT) → VARCHAR`

The exact type of the value, with the keys of an object and the length of an array. Integers of up to 64 bits are all `INT64`, and a `DECIMAL` has the largest precision of its encoding: 9, 18 or 38. DuckDB keeps the type that was cast.

```sql
SELECT variant_typeof({'a': 1, 'b': 2}::VARIANT);   -- 'OBJECT(a, b)'
SELECT variant_typeof(DATE '2026-12-25'::VARIANT);  -- 'DATE'
```

### variant_group_array

`variant_group_array(value ANY) → VARIANT`

Collects the values of a group into an array, `NULL` included. An empty group gives `NULL`.

```sql
SELECT variant_group_array(x) FROM (VALUES (1), (2), (NULL)) t(x);  -- [1, 2, NULL]
```

### variant_group_object

`variant_group_object(key VARCHAR, value ANY) → VARIANT`

Collects keys and values into an object. Fails if a key is `NULL` or occurs twice in a group.

```sql
SELECT variant_group_object(k, v) FROM (VALUES ('b', 1), ('a', 2)) t(k, v);
-- {'a': 2, 'b': 1}
```

### variant_to_parquet_variant

`variant_to_parquet_variant(v VARIANT) → STRUCT(metadata BLOB, value BLOB)`

The value in the [Variant encoding](https://github.com/apache/parquet-format/blob/master/VariantEncoding.md) of Parquet. `NULL` gives an encoded null. The width of integers can differ from DuckDB's encoding.

```sql
SELECT variant_to_parquet_variant(true::VARIANT)['value'];  -- \x04
```
