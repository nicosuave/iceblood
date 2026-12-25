# Struct, map, union and enum functions

See [nested types](../sql.md#nested-types-and-lambdas) for the types themselves.

## Structs

### struct_pack

`struct_pack(name := value, ...) → STRUCT`

Creates a struct with named fields, like `{'x': 1, 'y': 'a'}`.

```sql
SELECT struct_pack(x := 1, y := 'a');  -- {'x': 1, 'y': a}
```

### row

`row(value ANY, ...) → TUPLE`

Creates a struct with unnamed fields, like `(1, 'a')`. Its type is written `TUPLE(INTEGER, VARCHAR)`.

```sql
SELECT row(1, 'a');  -- (1, a)
```

### struct_extract

`struct_extract(s STRUCT, field VARCHAR) → type of the field`<br>
`struct_extract(s STRUCT, index BIGINT) → type of the field`

A field by name, or of a struct with unnamed fields by position from 1. The operator forms are `s.field` and `s['field']`.

```sql
SELECT struct_extract({'x': 1, 'y': 'a'}, 'y');  -- 'a'
SELECT ({'x': 1, 'y': 'a'}).x;                   -- 1
SELECT struct_extract(row(1, 'a'), 2);           -- 'a'
```

### struct_extract_at

`struct_extract_at(s STRUCT, index BIGINT) → type of the field`

A field by position from 1, whether the fields have names or not.

```sql
SELECT struct_extract_at({'x': 1, 'y': 'a'}, 2);  -- 'a'
```

### struct_insert

`struct_insert(s STRUCT, name := value, ...) → STRUCT`

Adds fields at the end. Fails if a field exists already.

```sql
SELECT struct_insert({'x': 1}, y := 2);  -- {'x': 1, 'y': 2}
```

### struct_update

`struct_update(s STRUCT, name := value, ...) → STRUCT`

Replaces the values of existing fields and adds new ones.

```sql
SELECT struct_update({'x': 1, 'y': 2}, y := 'b', z := 3);
-- {'x': 1, 'y': b, 'z': 3}
```

### struct_concat

`struct_concat(s STRUCT, ...) → STRUCT`

Merges structs into one with the fields of all. Field names must be distinct.

```sql
SELECT struct_concat({'x': 1}, {'y': 2});  -- {'x': 1, 'y': 2}
```

### struct_keys

`struct_keys(s STRUCT) → VARCHAR[]`

Names of the fields.

```sql
SELECT struct_keys({'x': 1, 'y': 'a'});  -- [x, y]
```

### struct_values

`struct_values(s STRUCT) → TUPLE`

The values as a struct with unnamed fields.

```sql
SELECT struct_values({'x': 1, 'y': 'a'});  -- (1, a)
```

### struct_contains

`struct_contains(s TUPLE, value ANY) → BOOLEAN`

**Aliases**: `struct_has`

Whether a struct with unnamed fields has the value.

```sql
SELECT struct_contains(row(1, 2, 3), 2);  -- true
```

### struct_position

`struct_position(s TUPLE, value ANY) → BIGINT`

**Aliases**: `struct_indexof`

Position of the value in a struct with unnamed fields, from 1, or `NULL`.

```sql
SELECT struct_position(row(10, 20, 30), 20);  -- 2
```

### remap_struct

`remap_struct(value ANY, target ANY, mapping STRUCT, defaults STRUCT) → ANY`

The value as the type of `target`, whose own value doesn't matter. `mapping` gives each field of the target the name of the field that it is made from. For a nested field that is a row of the name and a mapping of its fields, in which the item of a list is called `list` and those of a map `key` and `value`. `defaults` has constants of the target's types for the fields without a source. Every field of the target needs one of the two; both `mapping` and `defaults` can be `NULL`.

```sql
SELECT remap_struct({'a': 1, 'b': 2}, NULL::STRUCT(x BIGINT, y VARCHAR), {'x': 'b'}, {'y': 'new'});  -- {'x': 2, 'y': new}
SELECT remap_struct([{'a': 1}], NULL::STRUCT(x INTEGER)[], {'list': row('list', {'x': 'a'})}, NULL);  -- [{'x': 1}]
```

## Maps

### map

`map(keys K[], values V[]) → MAP(K, V)`<br>
`map() → MAP`

Creates a map from a list of keys and one of values. Fails for duplicate or `NULL` keys, or lists of different lengths. The literal form is `MAP {'a': 1}`.

```sql
SELECT map(['a', 'b'], [1, 2]);  -- {a=1, b=2}
SELECT MAP {'a': 1, 'b': 2};     -- {a=1, b=2}
```

### map_from_entries

`map_from_entries(entries STRUCT[]) → MAP(K, V)`

Creates a map from a list of pairs.

```sql
SELECT map_from_entries([('a', 1), ('b', 2)]);  -- {a=1, b=2}
```

### map_extract

`map_extract(m MAP(K, V), key K) → V[]`

**Aliases**: `element_at`

List with the value of the key, or an empty list if the map doesn't have it.

```sql
SELECT map_extract(MAP {'a': 1}, 'a');  -- [1]
SELECT map_extract(MAP {'a': 1}, 'b');  -- []
```

### map_extract_value

`map_extract_value(m MAP(K, V), key K) → V`

The value of the key, or `NULL`. The operator form is `m[key]`.

```sql
SELECT map_extract_value(MAP {'a': 1}, 'a');  -- 1
SELECT MAP {'a': 1}['b'];                     -- NULL
```

### map_keys

`map_keys(m MAP(K, V)) → K[]`

All keys.

```sql
SELECT map_keys(MAP {'a': 1, 'b': 2});  -- [a, b]
```

### map_values

`map_values(m MAP(K, V)) → V[]`

All values, in the order of the keys.

```sql
SELECT map_values(MAP {'a': 1, 'b': 2});  -- [1, 2]
```

### map_entries

`map_entries(m MAP(K, V)) → STRUCT(key K, value V)[]`

List of key-value pairs.

```sql
SELECT map_entries(MAP {'a': 1, 'b': 2});
-- [{'key': a, 'value': 1}, {'key': b, 'value': 2}]
```

### map_concat

`map_concat(m MAP(K, V), ...) → MAP(K, V)`

Merges maps. For a key in several, the last value wins.

```sql
SELECT map_concat(MAP {'a': 1, 'b': 2}, MAP {'b': 3});  -- {a=1, b=3}
```

### map_contains

`map_contains(m MAP(K, V), key K) → BOOLEAN`

Whether the map has the key. `contains(m, key)` is the same.

```sql
SELECT map_contains(MAP {'a': 1}, 'a');  -- true
```

### map_contains_value

`map_contains_value(m MAP(K, V), value V) → BOOLEAN`

Whether a key has the value.

```sql
SELECT map_contains_value(MAP {'a': 1}, 1);  -- true
```

### map_contains_entry

`map_contains_entry(m MAP(K, V), key K, value V) → BOOLEAN`

Whether the key has that value.

```sql
SELECT map_contains_entry(MAP {'a': 1}, 'a', 2);  -- false
```

### cardinality

`cardinality(m MAP(K, V)) → UBIGINT`

Number of entries.

```sql
SELECT cardinality(MAP {'a': 1, 'b': 2});  -- 2
```

### switch

`switch(key K, cases MAP(K, V) [, default V]) → V`

The value of the key in `cases`, else `default` or `NULL`. A compact form of `CASE`.

```sql
SELECT switch(2, MAP {1: 'one', 2: 'two'}, 'many');  -- 'two'
SELECT switch(9, MAP {1: 'one', 2: 'two'}, 'many');  -- 'many'
```

## Unions

### union_value

`union_value(tag := value) → UNION`

Creates a union with one member.

```sql
SELECT union_value(num := 7);  -- 7
```

### union_extract

`union_extract(u UNION, tag VARCHAR) → type of the member`

The value if the union holds that member, else `NULL`. Fails if the type has no such member. The operator form is `u.tag`.

```sql
SELECT union_extract(union_value(num := 7), 'num');  -- 7
```

### union_tag

`union_tag(u UNION) → VARCHAR`

Name of the member that the union holds.

```sql
SELECT union_tag(union_value(num := 7));  -- 'num'
```

## Enums

These depend only on the type of the argument, so that a typed `NULL` does.

| Function | Returns | Description | Example |
|---|---|---|---|
| `enum_first(e)` | VARCHAR | First value of the type | `enum_first(NULL::ENUM ('low', 'mid', 'high'))` → `'low'` |
| `enum_last(e)` | VARCHAR | Last value of the type | `enum_last(NULL::ENUM ('low', 'mid', 'high'))` → `'high'` |
| `enum_range(e)` | VARCHAR[] | All values | `enum_range(NULL::ENUM ('low', 'mid', 'high'))` → `[low, mid, high]` |
| `enum_range_boundary(first, last)` | VARCHAR[] | Values from `first` to `last`; `NULL` leaves that end open | `enum_range_boundary(NULL, 'mid'::ENUM ('low', 'mid', 'high'))` → `[low, mid]` |
| `enum_code(e)` | unsigned integer | Position in the type, from 0 | `enum_code('mid'::ENUM ('low', 'mid', 'high'))` → `1` |

## Unpivoting

### unpivot_list

`unpivot_list(value T, ...) → T[]`

List of its arguments, cast to a common type. `UNPIVOT` is built on it; use [`list_value`](list.md#list_value) in queries.

```sql
SELECT unpivot_list(1, 2);  -- [1, 2]
```
