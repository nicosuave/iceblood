#!/usr/bin/env python3
"""Checks GeoJSON files against DuckDB.

    geojson_files.py BINARY [--seed N] [--files N]

Random features, with and without ids and boxes, properties of many types, places with two and three numbers, some of them not features at
all, as a collection or a line each. Both engines have to find the same columns and rows in them, but for the types that docs/json.md says are others, COPY .. FROM has to fill a table with the
same rows, and COPY .. TO has to write the same bytes.
"""

import argparse
import json
import os
import random
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import duckdb

NAMES = ["name", "pop", "id", "geometry", "bbox", "a b", "It's", 'q"q', "Name", "type", "properties", "nested", "when"]


def number(r):
    return r.choice([0, 1, -1.5, r.randrange(-180, 180), round(r.uniform(-180, 180), 6), r.uniform(-90, 90), 1e-7, 1e21])


def place(r, z):
    return [number(r) for _ in range(3 if z and r.random() < 0.8 else 2)]


def shape(r, deep=0):
    z = r.random() < 0.2
    line = lambda least: [place(r, z) for _ in range(r.randrange(least, least + 4))]
    kind = r.choice(["Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon"] + ["GeometryCollection"] * (deep < 2))
    if kind == "GeometryCollection":
        return {"type": kind, "geometries": [shape(r, deep + 1) for _ in range(r.randrange(3))]}
    made = {
        "Point": lambda: place(r, z),
        "LineString": lambda: line(2),
        "Polygon": lambda: [line(4) for _ in range(r.randrange(1, 3))],
        "MultiPoint": lambda: line(0),
        "MultiLineString": lambda: [line(2) for _ in range(r.randrange(3))],
        "MultiPolygon": lambda: [[line(4)] for _ in range(r.randrange(3))],
    }[kind]()
    return {"type": kind, "coordinates": made}


def value(r, kind):
    if r.random() < 0.15:
        return None
    return {
        "whole": lambda: r.randrange(-100, 10**r.randrange(1, 12)),
        "real": lambda: number(r) + 0.5,
        "text": lambda: r.choice(["", "x", "it's", 'a "b"', "ü\n", "1", "\\"]),
        "day": lambda: f"20{r.randrange(10, 30)}-0{r.randrange(1, 10)}-1{r.randrange(10)}",
        "bool": lambda: r.random() < 0.5,
        "list": lambda: [r.randrange(9) for _ in range(r.randrange(3))],
        "object": lambda: {"x": r.randrange(9), "g": shape(r)},
        "shape": lambda: shape(r),
        "mixed": lambda: r.choice([1, "x", [2], {"y": 1}]),
    }[kind]()


def features(r):
    keys = {k: r.choice(["whole", "real", "text", "day", "bool", "list", "object", "shape", "mixed"]) for k in r.sample(NAMES, r.randrange(0, 7))}
    has_id, has_box, odd = r.random() < 0.5, r.random() < 0.3, r.random() < 0.1
    id_kind = r.choice(["whole", "text"])
    out = []
    for _ in range(r.choice([1, 2, 5, 40])):
        f = {"type": "Feature"}
        if has_id and r.random() < 0.9:
            f["id"] = value(r, id_kind)
        f["geometry"] = None if r.random() < 0.1 else shape(r)
        if has_box:
            f["bbox"] = [number(r) + 0.5 for _ in range(4)]
        if odd:
            f["more"] = 1
        f["properties"] = {k: value(r, t) for k, t in keys.items() if r.random() < 0.95}
        out.append(f)
    return out, keys


def ask(binary, sql):
    p = subprocess.run([binary, "--no-init", "--mode", "jsonlines"], input=sql + ";\n", capture_output=True, text=True, timeout=100)
    if p.returncode != 0:
        return "error: " + p.stderr.strip()[-300:]
    return [list(json.loads(x).values()) for x in p.stdout.split("\n") if x.startswith("{")]


def told(db, sql):
    try:
        return [list(x) for x in db.execute(sql).fetchall()]
    except duckdb.Error as e:
        return "error: " + str(e)[:300]


def quoted(name):
    return '"' + name.replace('"', '""') + '"'


def file(k, seed, folder, binary):
    r = random.Random(seed * 1009 + k)
    db = duckdb.connect()
    db.execute("SET threads = 1")
    bad = []

    def same(what, sql, theirs=None):
        a, b = ask(binary, sql), told(db, theirs or sql)
        if isinstance(a, str) and isinstance(b, str):
            return
        if what == "columns" and isinstance(b, list):
            b = [[n, t.replace("HUGEINT", "BIGINT").replace('"NULL"', "JSON")] for n, t in b]
        if a != b:
            bad.append(f"{what}: {sql}\n  iceblood {str(a)[:400]}\n  DuckDB   {str(b)[:400]}")

    rows, keys = features(r)
    lines = r.random() < 0.4
    source = os.path.join(folder, f"s{k}.geojson{'l' if lines else ''}")
    with open(source, "w") as f:
        dent = r.choice([None, 1]) if not lines else None
        if lines:
            f.write("".join(json.dumps(x, ensure_ascii=r.random() < 0.5) + "\n" for x in rows))
        else:
            whole = {"type": "FeatureCollection", "name": "x", "features": rows, "crs": {"type": "name"}}
            f.write(json.dumps(whole if r.random() < 0.7 else {"features": rows, "type": "FeatureCollection"}, indent=dent))
    columns = told(db, f"SELECT column_name, column_type FROM (DESCRIBE FROM '{source}')")
    same("columns", f"SELECT column_name, column_type FROM (DESCRIBE FROM '{source}')")
    if isinstance(columns, list):
        shown = ", ".join(f"{quoted(n)}::VARCHAR AS c{i}" for i, (n, _) in enumerate(columns))
        same("rows", f"SELECT {shown} FROM '{source}'")
        same("a column", f"SELECT {quoted(columns[-1][0])}::VARCHAR AS c, count(*) n FROM read_json('{source}') GROUP BY ALL ORDER BY ALL")
        same("count", f"SELECT count(*) n FROM read_json('{source}', geojson = {r.choice(['true', 'false'])})")
        # A table with some of the columns, in another order.
        some = [c for c in columns if c[1] in ("GEOMETRY", "BIGINT", "VARCHAR", "DOUBLE", "DOUBLE[]", "DATE", "BOOLEAN")]
        r.shuffle(some)
        if some:
            made = f"CREATE TEMP TABLE t ({', '.join(quoted(n) + ' ' + t for n, t in some)}); COPY t FROM '{source}' (FORMAT geojson)"
            shown = ", ".join(f"{quoted(n)}::VARCHAR AS c{i}" for i, (n, _) in enumerate(some))
            db.execute("DROP TABLE IF EXISTS t")
            a = ask(binary, f"{made}; SELECT {shown} FROM t")
            b = told(db, made)
            b = b if isinstance(b, str) else told(db, f"SELECT {shown} FROM t")
            a = a if isinstance(a, str) else [x for x in a if len(x) == len(some)][-len(b):] if len(b) else []
            if a != b and not (isinstance(a, str) and isinstance(b, str)):
                bad.append(f"COPY FROM: {made}\n  iceblood {str(a)[:400]}\n  DuckDB   {str(b)[:400]}")
        # Written again by both.
        typed = f"SELECT * FROM '{source}'"
        options = [r.choice(["FORMAT geojson", "FORMAT geojsonl", "FORMAT geojson, ARRAY false"])]
        if r.random() < 0.4:
            options.append("BBOX true")
        if r.random() < 0.2:
            options.append("ID_COLUMN " + r.choice(["NULL"] + [quoted(n) for n, _ in columns]))
        if r.random() < 0.2:
            options.append("GEOMETRY_COLUMN " + r.choice(["NULL"] + [quoted(n) for n, _ in columns]))
        if r.random() < 0.2:
            options.append("DATEFORMAT '%d.%m.%Y'")
        ours, theirs = os.path.join(folder, f"i{k}"), os.path.join(folder, f"d{k}")
        a = ask(binary, f"COPY ({typed}) TO '{ours}' ({', '.join(options)})")
        b = told(db, f"COPY ({typed}) TO '{theirs}' ({', '.join(options)})")
        if isinstance(a, str) != isinstance(b, str):
            bad.append(f"COPY TO ({', '.join(options)}) of {source}\n  iceblood {str(a)[:300]}\n  DuckDB   {str(b)[:300]}")
        elif not isinstance(a, str) and open(ours, "rb").read() != open(theirs, "rb").read():
            x, y = open(ours).read().split("\n"), open(theirs).read().split("\n")
            i = next((i for i in range(min(len(x), len(y))) if x[i] != y[i]), min(len(x), len(y)))
            bad.append(f"COPY TO ({', '.join(options)}) of {source}, line {i}\n  iceblood {x[i : i + 1]}\n  DuckDB   {y[i : i + 1]}")
    return bad


def main():
    a = argparse.ArgumentParser()
    a.add_argument("binary")
    a.add_argument("--seed", type=int, default=1)
    a.add_argument("--files", type=int, default=200)
    a = a.parse_args()
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(os.cpu_count()) as pool:
        bad = [x for y in pool.map(lambda k: file(k, a.seed, folder, a.binary), range(a.files)) for x in y]
    for x in bad[:20]:
        print("DIFFERENT", x)
    print(f"{a.files} files, {len(bad)} different")
    raise SystemExit(1 if bad else 0)


if __name__ == "__main__":
    main()
