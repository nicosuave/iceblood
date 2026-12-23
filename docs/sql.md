# SQL

iceblood follows DuckDB's dialect. This page lists what works, what doesn't and where answers differ.
[Functions](functions.md) has every function by name.

## Queries

- `select` with `where`, `group by` (also `all`, `rollup`, grouping sets), `having`, window functions with frames,
  `qualify`, `order by` (also `all`, `nulls first`), `limit`, `offset`, and `from` first: `from t select a`
- inner, left, right, full, cross, semi, anti and natural joins, with `on` or `using`
- subqueries anywhere, correlated ones included; `with`, also recursive
- `union`, `intersect`, `except`, `union [all] by name`, `values`, and `table t` for `select * from t`
- `select distinct on (a, b) ..`, the first row in the order for each `a` and `b`
- `select * exclude (..)`, `replace (..)`, `rename (..)`, `* like 'x%'`
- `columns(..)` for an expression over many columns: `max(columns(*))`, `columns('^pay_(.*)') as '\1'`, `columns(['a', 'b']) > 1` in `where`,
  `columns(lambda c: c like 'a%')`, and `coalesce(*columns(..))` for all of them as arguments
- names of the select list in the rest of it and in `where`: `select a + b as c, c * 2 where c > 1`. A column goes before a name
- `window w as (partition by a)`, then `over w` and `over (w order by b)`
- `?` and `$1` parameters, through the server

In expressions there are also `x > any (select ..)` and `all`, `x in list`, `x is true`, `glob`, `array(select ..)`, calls written as
methods (`name.upper().length()`), `integer '5'`, `1_000_000`, aliases in front (`total: sum(x)`), and commas after the last item of a list.

One run takes one statement.

## Statements

| | |
|---|---|
| Tables | `create [or replace] table [as]`, `alter table`, `drop table`, `truncate` |
| Rows | `insert`, `update`, `delete`, `merge`, with `returning` |
| Views and schemas | `create`, `alter` and `drop view`, `create` and `drop schema` |
| Looking | `show tables`, `show all tables`, `show schemas`, `describe`, `summarize`, `explain [analyze]` (of queries) |
| Files | `copy .. to`, `copy .. from` |
| [Earlier states and changes](tables.md#earlier-states-of-a-table) | `version as of`, `timestamp as of`, `at (..)`, `table_changes('t')`, metadata tables such as `t.files` |
| Upkeep | `call system.<procedure>(..)` |
| Search | `create index`, `reindex` |

See [writing tables](tables.md), [Parquet files](parquet.md) and [search](search.md).

## Types

`boolean`, `integer`, `bigint`, `float`, `double`, `decimal(p, s)` up to 38 digits, `varchar`, `blob`, `uuid`, `date`,
`time`, `timestamp`, `timestamptz`, `timestamp_ns`, lists (`int[]`), structs (`struct(a int)`) and maps
(`map(varchar, int)`). `tinyint` and `smallint` become `integer`. `variant`, `geometry` and
`geography` work too. A `json` column is stored as `varchar`. `hugeint`, unsigned types and `interval` can't be
column types.

`timestamptz` is always shown in UTC, and the time zone can't be set.

## Lists, maps and structs

```sql
select [1, 2, 3][2:], {'a': 1}.a, map {'k': 1}['k'];
select [x * 2 for x in [1, 2, 3] if x > 1], list_transform([1, 2], lambda x: x + 1);
select unnest([1, 2]), '[1, 2]'::int[], '{a: 1}'::struct(a int);
```

They can be compared, sorted, grouped, joined on and unnested. A lambda can't hold a subquery.

## Differences from DuckDB

- Computed whole numbers are `BIGINT`, and go to 128 bits where DuckDB reports an overflow:
  `9223372036854775807 + 1` is `9223372036854775808`.
- Intervals can't be columns of a table or a Parquet file.
- `update .. from` and `delete .. using` count a row once; `merge` refuses to update a row twice.

## Not supported

The most used first: `PIVOT` and `UNPIVOT`, `ASOF` and `POSITIONAL` joins, `LATERAL` before a subquery, `USING SAMPLE`,
`SET` and variables, `CREATE MACRO`, temporary tables, several statements in one run, `EXCLUDE`, `GROUPS` and `IGNORE NULLS` in windows,
`LIMIT` with a percentage or a subquery, `AT TIME ZONE`, `PREPARE`, `COLLATE`, transactions (`BEGIN`), `query(..)`, `rowid`,
types and sequences of your own, and the table function `read_csv`. `tests/syntax` tries each form in DuckDB's documentation.

## Variants

A variant holds a value of any type, and is written as in Parquet and Iceberg. It comes from a cast of anything
(`{'a': 1}::variant`) or from JSON (`'{"a": 1}'::json::variant`, `parse_json(..)`), and is taken apart by field (`v.a.b`,
`v['a']`, in the case that the data has) and by element (`v[1]`). What isn't there is null. A cast gives a value back as a
type: `v.a::bigint`, `v.l::varchar[]`. `v::json` and `to_json(v)` write JSON.

Variants of different kinds are never equal, and sort by kind: truth values, whole numbers with decimals, doubles, text,
bytes, UUIDs, moments, times, arrays and objects. `GROUP BY` and `DISTINCT` show equal values in their shortest form, so
`1.50` as `1.5`. Beside a number in a calculation, a variant is taken as that number's type, and `sum` takes whole numbers,
all as in DuckDB: write the cast where it matters.

There are `variant_extract`, `variant_extract_string`, `variant_exists`, `variant_contains`, `variant_keys`,
`variant_array_length`, `variant_type` and `variant_typeof`.

Variant columns are read from Parquet, ORC and Avro, inside structs, lists and maps too. A shredded one is put together
from whatever columns each file has for it. A query that takes only fields of it (`v.a`, `v.b.c::date`, `v.l[1].x`) reads
only the columns those are in, and a filter on such a field skips what the bounds of its column rule out.
In Arrow they are the extension type `arrow.parquet.variant`: a struct of `metadata` and `value`.

A variant column is shredded when the table has the property `write.parquet.shred-variants` = `true`. Iceberg leaves that
off by default. `CREATE TABLE` turns it on for a table with a variant column unless the statement sets the property itself,
since queries of single fields are much faster then. It also sets `read.parquet.vectorization.enabled` = `false`, because
the default Parquet reader of Iceberg's Spark (1.12) fails on any column of a file with a shredded variant, Spark's own
files included. For a table that Spark reads more than iceblood does, set the first to `false`.

Shredding goes by what the rows hold, chosen anew for each insert: a field that a tenth of
the objects have gets a column of the type that most of its values have, up to 300 columns. Those get bounds, in the
manifest too where all values are of that type. Whole numbers of several sizes in one field then come back in the
widest. Variants inside lists and structs are written whole.

## Geometries

Columns of the types geometry and geography hold well-known binary. They print as text (`POINT (1 2)`), become text and
bytes and come from them by a cast, and can be compared, sorted, grouped and joined on as bytes, as in DuckDB. There are
`st_astext`, `st_aswkb`, `st_asgeojson`, `st_geomfromtext`, `st_geomfromwkb`, `st_geomfromgeojson`, `st_point`, `st_x` to
`st_m`, `st_xmin` to `st_mmax`, `st_geometrytype`, `st_crs`, `st_setcrs`, `vertex_extract` and `&&`
(`st_intersects_extent`). In Arrow they are GeoArrow's `geoarrow.wkb` with the column's reference system.

In `CREATE TABLE` the types are `geometry`, `geometry('EPSG:3857')`, `geography` and `geography('OGC:CRS84', 'karney')`,
the last saying how edges run. Without a reference system they have Iceberg's own, longitude and latitude. Files and
manifests get the box around all geometries; for geographies only when they are points, since an edge on the globe can
leave the box around its ends. `&&` with a constant skips files and row groups by those boxes.

Geometric computation, such as distances and areas, isn't there.
