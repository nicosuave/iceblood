# Geometry functions

Functions over `GEOMETRY` and `GEOGRAPHY`, which are stored as Well-Known Binary (WKB). See [the types](../sql.md) for how Iceberg tables store them and how bounding boxes prune files. For the functions of DuckDB's spatial extension that aren't listed here, convert with `ST_AsWKB`.

## Construction

### st_geomfromwkb

`st_geomfromwkb(wkb BLOB) → GEOMETRY`

Reads WKB.

```sql
SELECT st_geomfromwkb('\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\xF0\x3F\x00\x00\x00\x00\x00\x00\x00\x40'::BLOB);
-- POINT (1 2)
```

### st_geomfromtext

`st_geomfromtext(wkt VARCHAR) → GEOMETRY`

Reads Well-Known Text. The cast `'POINT (1 2)'::GEOMETRY` is the same.

```sql
SELECT st_geomfromtext('LINESTRING (0 0, 3 4)');  -- LINESTRING (0 0, 3 4)
```

### st_geomfromgeojson

`st_geomfromgeojson(geojson JSON) → GEOMETRY`

Reads a GeoJSON geometry object.

```sql
SELECT st_geomfromgeojson('{"type": "Point", "coordinates": [1, 2]}');
-- POINT (1 2)
```

### st_point

`st_point(x DOUBLE, y DOUBLE) → GEOMETRY`

A point.

```sql
SELECT st_point(1, 2);  -- POINT (1 2)
```

### st_makeenvelope

`st_makeenvelope(xmin DOUBLE, ymin DOUBLE, xmax DOUBLE, ymax DOUBLE) → GEOMETRY`

A rectangle.

```sql
SELECT st_makeenvelope(0, 0, 2, 1)::VARCHAR;  -- 'POLYGON ((0 0, 0 1, 2 1, 2 0, 0 0))'
```

## Conversion

### st_astext

`st_astext(geom GEOMETRY) → VARCHAR`

**Aliases**: `st_aswkt`

Writes Well-Known Text.

```sql
SELECT st_astext('POINT (1 2)'::GEOMETRY);  -- 'POINT (1 2)'
```

### st_aswkb

`st_aswkb(geom GEOMETRY) → BLOB`

**Aliases**: `st_asbinary`

Writes WKB.

```sql
SELECT st_aswkb('POINT (1 2)'::GEOMETRY);
-- \x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x00\xF0?\x00\x00\x00\x00\x00\x00\x00@
```

### st_asgeojson

`st_asgeojson(geom GEOMETRY) → JSON`

Writes a GeoJSON geometry object.

```sql
SELECT st_asgeojson('POINT (1 2)'::GEOMETRY);
-- {"type":"Point","coordinates":[1.0,2.0]}
```

## Properties and predicates

### st_geometrytype

`st_geometrytype(geom GEOMETRY) → VARCHAR`

Kind of geometry.

```sql
SELECT st_geometrytype('POINT (1 2)'::GEOMETRY);  -- 'POINT'
```

### Coordinates

`NULL` for a dimension that the geometry lacks.

| Function | Returns | Description | Example |
|---|---|---|---|
| `st_x(geom)` | `DOUBLE` | X coordinate of a point | `st_x('POINT (1 2)'::GEOMETRY)` → `1.0` |
| `st_y(geom)` | `DOUBLE` | Y coordinate of a point | `st_y('POINT (1 2)'::GEOMETRY)` → `2.0` |
| `st_z(geom)`, `st_m(geom)` | `DOUBLE` | Z and M coordinate of a point | `st_z('POINT Z (1 2 3)'::GEOMETRY)` → `3.0` |
| `st_xmin(geom)`, `st_ymin(geom)`, `st_zmin(geom)`, `st_mmin(geom)` | `DOUBLE` | Least coordinate | `st_ymin('LINESTRING (0 1, 2 3)'::GEOMETRY)` → `1.0` |
| `st_xmax(geom)`, `st_ymax(geom)`, `st_zmax(geom)`, `st_mmax(geom)` | `DOUBLE` | Greatest coordinate | `st_xmax('LINESTRING (0 1, 2 3)'::GEOMETRY)` → `2.0` |

### st_intersects_extent

`st_intersects_extent(a GEOMETRY, b GEOMETRY) → BOOLEAN`

Whether the bounding boxes intersect. The operator form is `a && b`. With a constant geometry, it prunes files and row groups by their [bounding boxes](../sql.md#geometry-and-geography). A `NaN` coordinate makes the box unbounded on that axis, and an empty geometry meets nothing.

```sql
SELECT st_intersects_extent('LINESTRING (0 0, 2 2)'::GEOMETRY, 'POINT (1 0)'::GEOMETRY);
-- true
```

### st_intersects

`st_intersects(a GEOMETRY, b GEOMETRY) → BOOLEAN`

Whether the geometries have a place in common, boundaries included. This and the next three functions compute on the plane, in the units of the coordinates, ignore `z` and `m`, and mean what they do in DuckDB's spatial extension. An empty geometry meets nothing, and neither does a `NaN` coordinate. A ring that isn't closed fails the query, unless the bounding boxes already say no. With a constant geometry they prune files and row groups by their [bounding boxes](../sql.md#geometry-and-geography).

```sql
SELECT st_intersects('LINESTRING (0 0, 2 2)'::GEOMETRY, 'LINESTRING (0 2, 2 0)'::GEOMETRY);
-- true
```

### st_contains

`st_contains(a GEOMETRY, b GEOMETRY) → BOOLEAN`

Whether no place of `b` is outside `a`, and one is inside both. So a polygon doesn't contain a point or a line on its boundary.

```sql
SELECT st_contains(st_makeenvelope(0, 0, 2, 2), 'POINT (1 1)'::GEOMETRY);  -- true
```

### st_within

`st_within(a GEOMETRY, b GEOMETRY) → BOOLEAN`

`st_contains(b, a)`.

```sql
SELECT st_within('POINT (0 1)'::GEOMETRY, st_makeenvelope(0, 0, 2, 2));  -- false
```

### st_dwithin

`st_dwithin(a GEOMETRY, b GEOMETRY, distance DOUBLE) → BOOLEAN`

Whether the shortest distance between the geometries is `distance` or less.

```sql
SELECT st_dwithin('POINT (0 0)'::GEOMETRY, 'POINT (3 4)'::GEOMETRY, 5);  -- true
```

### st_crs

`st_crs(geom GEOMETRY) → VARCHAR`

Coordinate reference system of the type, or `NULL`.

```sql
SELECT st_crs('POINT (1 2)'::GEOMETRY('OGC:CRS84'));  -- 'OGC:CRS84'
```

### st_setcrs

`st_setcrs(geom GEOMETRY, crs VARCHAR) → GEOMETRY`

Sets the coordinate reference system without transforming coordinates.

```sql
SELECT st_crs(st_setcrs('POINT (1 2)'::GEOMETRY, 'EPSG:4326'));  -- 'EPSG:4326'
```
