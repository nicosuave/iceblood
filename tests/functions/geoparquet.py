#!/usr/bin/env python3
"""geoparquet.py ICEBLOOD [SEED [N]]: N random sets of one to three Parquet files with GeoParquet metadata, much of it damaged, against DuckDB: which columns are
geometries, with which reference system, their rows, filters and groups, and which files are refused."""
import csv, io, json, os, random, re, struct, subprocess, sys, tempfile
import duckdb

ice = os.path.abspath(sys.argv[1]); seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1; n = int(sys.argv[3]) if len(sys.argv) > 3 else 100
R, bad, seen = random.Random(seed), 0, {"rows": 0, "refused": 0, "geometries": 0}
NAMES = ["g", "h", "Shape", "a b"]
SYSTEMS = [None, None, {}, {"type": "GeographicCRS", "name": "WGS 84", "id": {"authority": "EPSG", "code": 4326}}, {"type": "ProjectedCRS", "name": "Web", "id": {"authority": "EPSG", "code": 3857}}, {"type": "GeographicCRS", "name": "x", "id": {"authority": "OGC", "code": "CRS84"}}]


def point():
    """A point or a line, in either byte order."""
    o, xy = R.choice("<<>"), lambda: (R.randrange(4), R.randrange(4))
    if R.random() < .7: return struct.pack(o + "BIdd", o == "<", 1, *xy())
    return struct.pack(o + "BIIdddd", o == "<", 2, 2, *xy(), *xy())


def damage(m):
    """Changes one thing in the metadata, anywhere."""
    spots = [(m, k) for k in m] + [(c, k) for c in m["columns"].values() for k in c] + [(m["columns"], k) for k in m["columns"]]
    where, key = R.choice(spots)
    if R.random() < .3: del where[key]
    else: where[key] = R.choice([None, 1, "3.1.0", "WKT", "point", [], {}, "", True, [1], {"id": 1}])
    return m


def metadata(columns):
    named = [c for c in columns if R.random() < .7] + [c for c in ("G", "none", "s", "i") if R.random() < .1]
    m = {"version": R.choice(["1.0.0", "1.0.0", "1.1.0", "0.4.0", "2.0.0"]), "primary_column": R.choice(named or ["g"]), "columns": {}}
    for c in named:
        m["columns"][c] = {"encoding": "WKB", "geometry_types": R.choice([[], ["Point", "LineString"]]), "bbox": [0, 0, 4, 4]}
        if R.random() < .4: m["columns"][c]["crs"] = R.choice(SYSTEMS)
    if R.random() < .3: damage(m)
    text = json.dumps(m, indent=R.choice([None, 2]))
    return R.choice(["", "{", text[:-1], text + "x", "[]", "null", "7"]) if R.random() < .08 else text


def ours(sql):
    p = subprocess.run([ice, "--no-init", sql], capture_output=True, text=True)
    return [[None if c == "NULL" else c for c in r] for r in csv.reader(io.StringIO(p.stdout))][1:] if p.returncode == 0 else p.stderr.strip()


def theirs(sql):
    # Its runtime join filters compare statistics of big-endian bytes with little-endian keys, and leave rows out.
    db = duckdb.connect(config={"disabled_optimizers": "join_filter_pushdown"})
    try: return [[None if c is None else str(c) for c in r] for r in db.execute(sql).fetchall()]
    except duckdb.Error as e: return str(e)


def plain(rows):
    """The same rows with every point and line little-endian: where the first file has bytes, DuckDB still rewrites the geometries of later ones."""
    def one(c):
        if not c or not re.fullmatch("0000[0-9A-F]+", c): return c
        b = bytes.fromhex(c); f = "BIdd" if len(b) == 21 else "BIIdddd"; return struct.pack("<" + f, 1, *struct.unpack(">" + f, b)[1:]).hex().upper()
    return [[one(c) for c in r] for r in rows] if isinstance(rows, list) else rows


def system(t):
    """DuckDB shows the whole definition of a reference system, and iceblood its name."""
    if m := re.fullmatch(r"GEOMETRY\('(\{.*\})'\)", t): d = json.loads(m[1].replace("''", "'"))["id"]; return f"GEOMETRY('{d['authority']}:{d['code']}')"
    return t


with tempfile.TemporaryDirectory(prefix="iceblood-geoparquet-") as d:
    for round in range(n):
        files, columns = [], R.sample(NAMES, R.randint(1, 3))
        for f in range(R.choice([1, 1, 2, 3])):
            db = duckdb.connect(); db.execute("create table t(i int, " + ", ".join(f'"{c}" blob' for c in columns) + ", s struct(g blob))")
            some = [point() for _ in range(R.randint(1, 9))]
            db.executemany(f"insert into t values (?, {', '.join('?' * len(columns))}, {{'g': ?::blob}})", [[f * 1000 + i, *(R.choice(some + [None]) for _ in columns), R.choice(some)] for i in range(R.choice([1, 5, 40]))])
            files.append(f"{d}/{round}-{f}.parquet")
            geo = "" if R.random() < .1 else ", kv_metadata {geo: '" + metadata(columns).replace("'", "''") + "'}"
            db.execute(f"copy t to '{files[-1]}' (row_group_size 2048{geo})")
        source = f"read_parquet({files}{R.choice(['', ', union_by_name = true'])})"
        off = "set enable_geoparquet_conversion = false; " if R.random() < .1 else ""
        types = theirs(f"{off}describe from {source}"); got = ours(f"{off}describe from {source}")
        if isinstance(types, str) or isinstance(got, str):
            seen["refused"] += 1
            # DuckDB describes files with several reference systems, but doesn't read them.
            if isinstance(types, str) != isinstance(got, str) and not isinstance(theirs(f"{off}from {source}"), str): bad += 1; print("BAD describe", files, "\n  ours  ", got, "\n  duckdb", types)
            continue
        kinds = {t[0]: system(t[1]) for t in types}
        if kinds != {t[0]: t[1] for t in got}: bad += 1; print("BAD types", files, source[-22:], "\n  ours  ", got, "\n  duckdb", kinds); continue
        show = lambda c: f'"{c}"::varchar' if kinds[c].startswith("GEOMETRY") else f'hex("{c}")'
        asked, c = [f"select i, {', '.join(map(show, columns))} from {source} order by i"], R.choice(columns)
        if kinds[c].startswith("GEOMETRY"):
            # Without the OR, DuckDB compares statistics of big-endian bytes with a little-endian constant, and leaves rows out.
            seen["geometries"] += 1; g = R.choice([f"POINT ({R.randrange(4)} {R.randrange(4)})", f"LINESTRING ({R.randrange(4)} 1, 2 {R.randrange(4)})"])
            asked += [f"select i from {source} where \"{c}\" = '{g}'::geometry or i < 0 order by i", f"select i from {source} where \"{c}\" && '{g}'::geometry order by i", f"select {show(c)} t, count(*) from {source} group by \"{c}\" order by t nulls last"]
            asked += [f"select count(distinct \"{c}\"), min(\"{c}\")::varchar, max(\"{c}\")::varchar, count(\"{c}\") from {source}", f"select a.i, b.i from {source} a join {source} b on a.\"{c}\" = b.\"{c}\" order by 1, 2"]
        for q in asked:
            a, b = plain(ours(off + q)), plain(theirs(off + q)); seen["rows"] += len(b) if isinstance(b, list) else 0
            # DuckDB also refuses a later file for its metadata where the first one has no geometries.
            if isinstance(b, str) and "Geoparquet" in b and not any(k.startswith("GEOMETRY") for k in kinds.values()): continue
            if (isinstance(a, str) != isinstance(b, str)) or isinstance(b, list) and a != b: bad += 1; print("BAD", off + q, "\n  ours  ", str(a)[:300], "\n  duckdb", str(b)[:300])
print(f"{n} sets of files, seed {seed}: {seen['geometries']} with a geometry, {seen['rows']} rows, {seen['refused']} sets refused, {bad} bad")
sys.exit(bad > 0)
