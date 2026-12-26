#!/usr/bin/env python3
"""geo_boxes.py ICEBLOOD [SEED [N]]: filters by place over N random sets of files, against the same filters under an OR that keeps boxes from being used, and
against DuckDB. The files have covering columns (GeoParquet 1.1) of floats or doubles, boxes in the metadata, Parquet's geospatial statistics, or an Iceberg table's
bounds, and some of them none, without statistics, damaged, or over the antimeridian. Geometries are null, empty and with NaN too."""
import csv, io, json, math, os, random, re, struct, subprocess, sys, tempfile
import duckdb, pyarrow as pa, pyarrow.parquet as pq

ice = os.path.abspath(sys.argv[1]); seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1; n = int(sys.argv[3]) if len(sys.argv) > 3 else 40
R, bad, db = random.Random(seed), 0, duckdb.connect()
NAN, count = float("nan"), {"asked": 0, "matched": 0, "groups": 0, "files": 0, "over": 0}


def wkb(kind, places):
    o = R.choice("<<>"); head = struct.pack(o + "BI", o == "<", kind)
    body = b"".join(struct.pack(o + "dd", *p) for p in places)
    return head + (struct.pack(o + "II", 1, len(places)) if kind == 3 else struct.pack(o + "I", len(places)) if kind == 2 else b"") + body


def geometry(x, y, wide, odd):
    """A geometry near a place, and its box: None for null and empty ones and where a coordinate is NaN."""
    if R.random() < .06: return None, None
    if R.random() < .06: return R.choice([wkb(1, [(NAN, NAN)]), wkb(2, [])]), None
    near = lambda: (x + R.uniform(-wide, wide), y + R.uniform(-wide, wide))
    kind = R.choice([1, 1, 2, 3]); places = [near() for _ in range(1 if kind == 1 else R.randint(kind, 4))]
    if kind == 3: places.append(places[0])
    if R.random() < odd: i = R.randrange(len(places)); places[i] = R.choice([(NAN, places[i][1]), (places[i][0], NAN)]); return wkb(kind, places), None
    beyond = [abs(p[0]) > 180 for p in places]; places = [((p[0] + 540) % 360 - 180, p[1]) if o else p for p, o in zip(places, beyond)]
    if any(beyond) and not all(beyond):
        # Over the antimeridian: its least x is in the east.
        count["over"] += 1; return wkb(kind, places), (min(p[0] for p in places if p[0] > 0), min(p[1] for p in places), max(p[0] for p in places if p[0] < 0), max(p[1] for p in places))
    return wkb(kind, places), (min(p[0] for p in places), min(p[1] for p in places), max(p[0] for p in places), max(p[1] for p in places))


def write(path, rows, per):
    """A GeoParquet file by pyarrow, and which boxes it has."""
    real, sides = R.choice([pa.float32(), pa.float64()]), ["xmin", "ymin", "xmax", "ymax"]
    boxes = [b for _, _, b in rows]; whole = [b for b in boxes if b]; fields = [pa.field(s, real) for s in R.choice([sides, ["xmin", "xmax", "ymin", "ymax"]])]
    empty = R.choice([None, None, dict.fromkeys(sides)])
    places = [empty if b is None else dict(zip(sides, b)) for b in boxes]
    # Where nothing is odd the fields may be required, and empty geometries have NaN for a box in some writers.
    if all(boxes) and R.random() < .5: fields = [f.with_nullable(False) for f in fields]
    elif all(b or g is None or len(g) in (9, 21) and (len(g) == 9 or math.isnan(struct.unpack(("<" if g[0] else ">") + "d", g[13:])[0])) for _, g, b in rows) and R.random() < .3: places = [p or dict.fromkeys(sides, NAN) for p in places]
    about = {"encoding": "WKB", "geometry_types": []}; unknown = any(b is None and g is not None for _, g, b in rows); over = any(b[0] > b[2] for b in whole)
    name = R.choice(["bbox", "g_bbox", "a b"])
    if R.random() < .85: about["covering"] = {"bbox": {s: [name, s] for s in sides}}
    if whole and not unknown and R.random() < .6:
        about["bbox"] = [-180, min(b[1] for b in whole), 180, max(b[3] for b in whole)] if over else [min(b[0] for b in whole), min(b[1] for b in whole), max(b[2] for b in whole), max(b[3] for b in whole)]
        if R.random() < .2: about["bbox"][2:2] = [0]; about["bbox"].append(9)
    if R.random() < .15 and "covering" in about: about["covering"]["bbox"][R.choice(sides)] = R.choice([None, [name], [name, "xmid"], ["none", "xmin"], [1, 2], "xmin", ["i"]])
    table = pa.table({"i": pa.array([i for i, _, _ in rows], pa.int64()), name: pa.array(places, pa.struct(fields)), "g": pa.array([g for _, g, _ in rows], pa.binary())})
    table = table.replace_schema_metadata({"geo": json.dumps({"version": "1.1.0", "primary_column": "g", "columns": {"g": about}})})
    pq.write_table(table, path, row_group_size=per, write_statistics=R.choice([True, True, True, True, False, [f"{name}.xmin", f"{name}.ymin", f"{name}.xmax", f"{name}.ymax"], ["g"]]), data_page_version=R.choice(["1.0", "2.0"]))


def turn(path, rows, per):
    """Gives each row group of points of `path` whose least x is west and greatest east the box over the antimeridian that they have, as Parquet's format allows."""
    data = bytearray(open(path, "rb").read()); foot = len(data) - 8 - struct.unpack("<I", data[-8:-4])[0]; at = foot
    for k in range(0, len(rows), per):
        xs = [b[0] for _, _, b in rows[k:k + per] if b]; east, west = [x for x in xs if x > 90], [x for x in xs if x < -90]
        if not east or not west or len(east) + len(west) < len(xs): continue
        i = data.find(struct.pack("<d", min(xs)), at); j = data.find(struct.pack("<d", max(xs)), at)
        if i < 0 or j < 0: continue
        data[i:i + 8] = struct.pack("<d", min(east)); data[j:j + 8] = struct.pack("<d", max(west)); at = max(i, j) + 8; count["over"] += 1
    open(path, "wb").write(data)


def ours(sql, folder):
    p = subprocess.run([ice, "--no-init", "--stats", "--folder", folder, sql], capture_output=True, text=True)
    if p.returncode: return p.stderr.strip()
    for k in "groups", "files": count[k] += sum(map(int, re.findall(rf"\b{k}_pruned: (\d+)", p.stdout + p.stderr)))
    return [int(r[0]) for r in csv.reader(io.StringIO(p.stdout)) if r and r[0].isdigit()]


def filters(rows):
    """Conditions by place, near where some row is."""
    some = [b for _, _, b in rows if b] or [(0, 0, 0, 0)]
    for _ in range(6):
        b = R.choice(some); x, y, w = b[0] + R.choice([0, 0, R.uniform(-30, 30)]), b[1] + R.choice([0, R.uniform(-9, 9)]), R.choice([0, .5, 5, 40])
        around = f"'LINESTRING ({x!r} {y!r}, {x + w!r} {y + w!r})'::geometry"; box, corner = f"st_makeenvelope({x!r}, {y!r}, {x + w + 1!r}, {y + w + 1!r})", f"st_point({b[0]!r}, {b[1]!r})"; other = R.choice(some); f = R.choice(["st_x", "st_xmin", "st_xmax", "st_y", "st_ymin", "st_ymax"]); v = x if "x" in f[3:4] else y
        yield R.choice([
            f"g && {around}", f"st_intersects_extent({around}, g)", f"g && {around} and g && 'POINT ({other[0]!r} {other[1]!r})'::geometry", f"st_x(g) between {x!r} and {x + w!r} and st_y(g) between {y!r} and {y + w!r}",
            f"st_xmin(g) <= {x + w!r} and st_xmax(g) >= {x!r} and st_ymin(g) <= {y + w!r} and st_ymax(g) >= {y!r}", f"{f}(g) {R.choice(['<', '<=', '>', '>=', '='])} {v!r}", f"{v!r} {R.choice(['<', '<=', '>', '>=', '='])} {f}(g)", f"{f}(g) > {v!r} and {f}(g) < {v + w!r}",
            *[f"st_{r}" for r in (f"intersects(g, {around})", f"intersects({box}, g)", f"within(g, {box})", f"contains({box}, g)", f"contains(g, {R.choice([corner, around])})", f"within({corner}, g)", f"dwithin(g, {R.choice([corner, around, box])}, {R.choice([0, w, 3.5])!r})")],
            f"{f}(g) <= 'nan'::double and {f}(g) >= {v!r}"])


with tempfile.TemporaryDirectory(prefix="iceblood-boxes-") as d:
    for round in range(n):
        per, odd, wraps = R.choice([1, 3, 8]), R.choice([0, 0, 0, .1]), R.random() < .4; sets, rows = [], []
        for f in range(R.choice([1, 1, 3])):
            mine = []
            for g in range(R.randint(2, 8)):
                # Rows of a row group are near each other, with some elsewhere.
                x, y, wide = (R.choice([179.5, -179.5]) if wraps and R.random() < .5 else R.uniform(-170, 170)), R.uniform(-80, 80), R.choice([.01, 1, 5])
                for _ in range(per): mine.append((len(rows) + len(mine), *geometry(x if R.random() < .95 else 0, y, wide, odd)))
            write(f"{d}/{round}-{f}.parquet", mine, per); rows += mine; sets.append(f"{d}/{round}-{f}.parquet")
        db.execute("create or replace table t(i bigint, g geometry)"); db.executemany("insert into t select ?, st_geomfromwkb(?)", [(i, g) for i, g, _ in rows])
        sources = [f"read_parquet({sets})"]
        # Points at both ends of the map, whose row groups get boxes that go over the antimeridian.
        points = [(i, wkb(1, [(x, y)]), (x, y, x, y)) for i in range(per * 4) for x, y in [(R.choice([-1, 1]) * R.uniform(170, 180), R.uniform(-80, 80))]]
        made = f"copy (select i, st_geomfromwkb(b) g from (values {', '.join(f'''({i}, '{''.join(chr(92) + 'x%02X' % c for c in g)}'::blob)''' for i, g, _ in points)}) v(i, b) order by i) to '{d}/turned.parquet' (row_group_size {per})"
        if isinstance(said := ours(made, d), str): sys.exit(f"couldn't write: {said}")
        turn(f"{d}/turned.parquet", points, per); db.execute("create or replace table turned(i bigint, g geometry)"); db.executemany("insert into turned select ?, st_geomfromwkb(?)", [(i, g) for i, g, _ in points])
        said = ours(f"create or replace table t as select i, g from {sources[0]} order by i", d); sources.append("t")
        if isinstance(said, str): sys.exit(f"couldn't write: {said}")
        asks = [(s, "t", w) for w in filters(rows) for s in sources] + [(f"'{d}/turned.parquet'", "turned", w) for w in filters(points)]
        for source, truth, where in asks:
            open_to_all = f"select i from {source} where ({where}) or i < 0 order by i"; want = ours(open_to_all, d)
            # The other functions are in DuckDB's spatial extension only.
            if "&&" in where and (theirs := [i for i, in db.execute(f"select i from {truth} where {where} order by i").fetchall()]) != want: bad += 1; print("BAD", open_to_all[:700], "\n  ours  ", str(want)[:300], "\n  duckdb", str(theirs)[:300])
            got = ours(f"select i from {source} where {where} order by i", d); count["asked"] += 1; count["matched"] += len(got)
            if got != want or isinstance(got, str): bad += 1; print("BAD", source, where[:700], "\n  boxes  ", str(got)[:300], "\n  without", str(want)[:300])
        for f in sets: os.remove(f)
print(f"seed {seed}: {n} sets of files, {count['over']} geometries and row groups over the antimeridian, {count['asked']} filters, {count['matched']} rows, {count['groups']} row groups and {count['files']} files skipped, {bad} bad")
sys.exit(bad > 0 or n >= 5 and not count["groups"])
