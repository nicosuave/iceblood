#!/usr/bin/env python3
"""geometry_nan.py ICEBLOOD [SEED [N]]: && of N random geometries, NaN coordinates and empty ones among them, and a constant, against DuckDB: row by row,
as a filter over Parquet files of both writers with small row groups, and over an Iceberg table. Then N random GeoJSON texts, some of them broken, cast to GEOMETRY."""
import csv, io, json, os, random, subprocess, sys, tempfile
import duckdb

ice = os.path.abspath(sys.argv[1]); seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1; n = int(sys.argv[3]) if len(sys.argv) > 3 else 200
R, bad, db = random.Random(seed), 0, duckdb.connect()


def place(d, odd): return " ".join("NaN" if R.random() < odd else str(R.randrange(12)) for _ in range(d))


def shape():
    kind, (tag, d), odd = R.choice(["POINT", "POINT", "LINESTRING", "POLYGON", "MULTIPOINT", "GEOMETRYCOLLECTION"]), R.choice([("", 2), ("", 2), ("Z ", 3), ("M ", 3)]), R.choice([0, 0, 0, .3])
    if R.random() < .05: return f"{kind} {tag}EMPTY"
    line = lambda k: ", ".join(place(d, odd) for _ in range(k))
    if kind == "POINT": return f"POINT {tag}({place(d, odd)})"
    if kind == "POLYGON": first = place(d, 0); return f"POLYGON {tag}(({first}, {line(3)}, {first}))"
    if kind == "GEOMETRYCOLLECTION": return f"{kind} {tag}(POINT {tag}({place(d, odd)}), LINESTRING {tag}({line(2)}))"
    return f"{kind} {tag}({line(R.randint(2, 4))})"


def rows(sql, folder):
    p = subprocess.run([ice, "--no-init", "--folder", folder, sql], capture_output=True, text=True)
    return [r for r in csv.reader(io.StringIO(p.stdout)) if r and r[0].isdigit()] if p.returncode == 0 else p.stderr.strip()


def differ(what, ours, theirs):
    global bad
    if ours != theirs: bad += 1; print("BAD", what[:400], "\n  ours  ", str(ours)[:300], "\n  duckdb", str(theirs)[:300])


with tempfile.TemporaryDirectory(prefix="iceblood-nan-") as d:
    some = [(i, shape()) for i in range(n)]
    db.execute("create table t(i int, g geometry)"); db.executemany("insert into t values (?, ?::geometry)", some)
    # Neighbours in a row group are near each other, so that boxes leave groups out.
    db.execute(f"copy (from t order by i) to '{d}/duck.parquet' (row_group_size 2048, geoparquet_version 'V2')")
    values = ", ".join(f"({i}, '{s}'::geometry)" for i, s in some)
    for sql in [f"copy (select * from (values {values}) v(i, g) order by i) to '{d}/ours.parquet' (row_group_size 4)", f"create table t as select * from (values {values}) v(i, g)"]:
        if isinstance(said := rows(sql, d), str): sys.exit(f"couldn't write: {said}")
    # DuckDB leaves rows out by statistics that an open axis on both sides breaks, but not under an OR.
    for _ in range(25):
        s = shape(); want = [[str(i)] for i, in db.execute(f"select i from t where g && '{s}'::geometry or i < 0 order by i").fetchall()]
        for source in ["t", f"'{d}/ours.parquet'", f"'{d}/duck.parquet'", f"(values {values}) v(i, g)"]:
            differ(f"{s} in {source[:40]}", rows(f"select i from {source} where g && '{s}'::geometry order by i", d), want)
    texts = []
    for i in range(n):
        x = {"type": R.choice(["Point", "Point", "LineString", "MultiPoint"])}; one = lambda: [R.choice([1, 2.5, 3, 4, 5, 6, 7, "x", None]) if R.random() < .3 else R.randrange(9) for _ in range(R.choice([1, 2, 2, 2, 3, 3, 4]))]
        x["coordinates"] = one() if x["type"] == "Point" else [one() for _ in range(R.randrange(3))]
        if R.random() < .1: x["other"] = [1, {}]
        texts.append(json.dumps(x) + (R.choice([" ", "\n", " x", "{}", ",", "]"]) if R.random() < .2 else ""))
    for t in texts:
        try: want = [["1", db.execute("select ?::json::geometry::varchar", [t]).fetchone()[0]]]
        except duckdb.Error: want = None
        for cast in [f"'{t}'::json::geometry", f"st_geomfromgeojson('{t}')"]:
            have = rows(f"select 1 as k, {cast}::varchar as v", d); differ(f"{cast}", None if isinstance(have, str) else have, want)
print(f"seed {seed}: {n} geometries and texts, {bad} bad"); sys.exit(bad > 0)
