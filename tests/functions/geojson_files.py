#!/usr/bin/env python3
"""geojson_files.py ICEBLOOD [SEED [N]]: N random GeoJSON files read and written by iceblood, compared with Python's json and a WKB writer of its own.

Collections, single Features and one on each line, pretty or compact, with members in any order, foreign members before and after the features,
byte order marks, gzip and zstd, all geometry types in 2D and 3D, empty and null ones, and a tenth of the files broken. What COPY writes from
each is read back by Python: as a collection or lines, packed, partitioned, by 1 to 8 workers and with little memory. Needs zstandard."""
import glob, gzip, json, os, random, struct, subprocess, sys, tempfile
import zstandard

ice = sys.argv[1]; seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1; n = int(sys.argv[3]) if len(sys.argv) > 3 else 60
R, bad, refused, rows_read = random.Random(seed), 0, 0, 0
KINDS = ["Point", "LineString", "Polygon", "MultiPoint", "MultiLineString", "MultiPolygon", "GeometryCollection"]
TEXTS = ["", "x", "a\"b\\c", "line\nbreak", "日本 ünï", "tab\t", "/", "\u0001", "{\"type\":\"Feature\"}", "]}", "😀", "null", "long " * 40]
number = lambda: R.choice([R.randrange(-180, 180), round(R.uniform(-180, 180), 6), R.uniform(-1, 1), 0, 1e-7, -0.5, 1e20])


def shape(depth=0, wide=0):
    # WKB has one number of dimensions for a whole geometry.
    kind, wide = R.choice(KINDS[:6] if depth > 1 else KINDS), wide or R.choice([2, 2, 3]); none = R.random() < .06
    place = lambda: [number() for _ in range(wide)]
    line = lambda k=2: [place() for _ in range(R.randint(k, 5))]
    def ring(): x = line(3); return x + [x[0]]
    if kind == "GeometryCollection": return {"type": kind, "geometries": [] if none else [shape(depth + 1, wide) for _ in range(R.randint(1, 3))]}
    many = lambda f: [f() for _ in range(R.randint(1, 3))]
    return {"type": kind, "coordinates": [] if none else {"Point": place, "LineString": line, "Polygon": lambda: many(ring), "MultiPoint": lambda: many(place),
            "MultiLineString": lambda: many(line), "MultiPolygon": lambda: many(lambda: many(ring))}[kind]()}


def plain(g):
    """Type and coordinates without what WKB can't tell apart: whether an empty one is flat."""
    if g is None: return None
    if g["type"] == "GeometryCollection": return [g["type"], [plain(x) for x in g["geometries"]]]
    tidy = lambda c: [tidy(x) for x in c] if isinstance(c, list) else float(c)
    return [g["type"], tidy(g["coordinates"])]


def wkb(b):
    """The geometry in `b`."""
    at = 0
    def take(f):
        nonlocal at
        x = struct.unpack_from("<" + f, b, at); at += struct.calcsize("<" + f); return x if len(x) > 1 else x[0]
    def one():
        assert take("B") == 1
        kind = take("I"); wide = {0: 2, 1: 3}[kind // 1000]; name = KINDS[kind % 1000 - 1]
        place = lambda: [take("d") for _ in range(wide)]
        line = lambda: [place() for _ in range(take("I"))]
        if name == "Point": x = place(); return [name, [] if x[0] != x[0] else x]
        if name == "LineString": return [name, line()]
        if name == "Polygon": return [name, [line() for _ in range(take("I"))]]
        inner = [one() for _ in range(take("I"))]
        return [name, inner if name == "GeometryCollection" else [x[1] for x in inner]]
    x = one(); assert at == len(b); return x


def value(kind):
    if R.random() < .1: return None
    return {"int": lambda: R.randrange(-10**9, 10**15), "real": lambda: R.choice([.5, 1e300, -2.25, 1e-9, 3.0]), "text": lambda: R.choice(TEXTS), "bool": lambda: R.random() < .5,
            "list": lambda: [R.randrange(9) for _ in range(R.randrange(4))], "struct": lambda: {"p": R.randrange(9), "q": R.choice(TEXTS)}, "mixed": lambda: R.choice([1, "a", [1], {"z": 1}])}[kind]()


def bare(x):
    """Without members that are null, which is what a struct and a column have for those that lack."""
    if isinstance(x, dict): return {k: bare(v) for k, v in x.items() if v is not None}
    return [bare(v) for v in x] if isinstance(x, list) else x


def features(count):
    kinds = {k: R.choice(["int", "real", "text", "bool", "list", "struct", "mixed"]) for k in R.sample(["a", "b", "name", "long name", "é", "x.y", "type", "properties", "id", "features"], R.randint(0, 5))}
    ids = R.choice([None, lambda i: i, lambda i: f"f{i}", lambda i: i if i % 3 else None]); out = []
    for i in range(count):
        f = [("type", "Feature"), ("geometry", None if R.random() < .05 else shape()), ("properties", {k: value(v) for k, v in kinds.items() if i < 50 or R.random() < .9} if kinds or R.random() < .5 else None)]
        if ids and ids(i) is not None: f.append(("id", ids(i)))
        if R.random() < .1: f.append(("bbox", [1, 2, 3, 4]))
        if R.random() < .3: R.shuffle(f)
        out.append(dict(f))
    return out, kinds


def run(sql, *more):
    p = subprocess.run([ice, "--no-init", "--workers", str(R.choice([1, 3, 8])), *more, sql], capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": d}, timeout=120)
    if p.returncode < 0 or "trap" in p.stderr: wrong("crashed", sql, p.stderr[-500:])
    return p


def wrong(*what):
    global bad
    bad += 1; print(*[str(x)[:700] for x in what], sep="\n  ")


def unpacked(path):
    b = open(path, "rb").read()
    return gzip.decompress(b) if path.endswith(".gz") else zstandard.ZstdDecompressor().stream_reader(b, read_across_frames=True).read() if path.endswith(".zst") else b


key = lambda r: json.dumps(r, sort_keys=True)
with tempfile.TemporaryDirectory(prefix="iceblood-geojson-") as d:
    for i in range(n):
        fs, kinds = features(R.choice([0, 1, 2, 30, 30, 3000, 9000])); how = R.choice(["one"] if len(fs) == 1 else ["collection", "collection", "lines"])
        dump = lambda x: json.dumps(x, ensure_ascii=ascii_only, indent=indent, separators=None if spaced else (",", ":"))
        ascii_only, spaced, indent = R.random() < .5, R.random() < .5, None if how == "lines" else R.choice([None, None, 2])
        if how == "collection":
            foreign = [("name", "features"), ("crs", {"type": "name", "properties": {"features": [{"type": "Feature"}]}}), ("bbox", [1, 2.5]), ("note", "x" * R.choice([1, 100_000, 3_000_000]))]
            m = [("type", "FeatureCollection"), ("features", fs)] + R.sample(foreign, R.choice([0, 0, 1, 3]))
            if R.random() < .5: R.shuffle(m)
            text = dump(dict(m))
        elif how == "one": text = dump(fs[0])
        else: text = "".join(dump(f) + R.choice(["\n", "\n", "\r\n", "\n\n"]) for f in fs)
        b = text.encode(); broken = R.random() < .1 and len(b) > 5
        if broken:
            at = R.randrange(1, len(b))
            b = b[:at] if R.random() < .5 else b[:at] + R.choice([b"}", b"]", b"\"", b",", b"\xff", b"{"]) + b[at:]
            try: broken = [json.loads(x) for x in b.decode().split("\n") if x.strip()] and False if how == "lines" else json.loads(b) and False
            except ValueError: broken = True
            if not broken: continue
        if R.random() < .2 and not broken: b = b"\xef\xbb\xbf" + b
        end = R.choice(["", "", ".gz", ".zst"]); path = f"{d}/in{i}.{'geojsonl' if how == 'lines' else 'geojson'}{end}"
        open(path, "wb").write(gzip.compress(b, 1) if end == ".gz" else zstandard.compress(b) if end == ".zst" else b)
        if broken:
            p = run(f"select count(*), count(geometry) from '{path}'")
            if p.returncode == 0: wrong("a broken file was read", path, b[max(0, at - 60):at + 60], p.stdout)
            refused += 1; continue
        # Reading.
        has_id = any("id" in f for f in fs); named = lambda k: "id_1" if k == "id" and has_id else k
        names = [k for k in kinds if any(k in (f["properties"] or {}) for f in fs)]
        cols = ["hex(st_aswkb(geometry)) as g"] + (["id as i"] if has_id else []) + ['"' + named(k) + f'" as c{j}' for j, k in enumerate(names)]
        p = run(f"copy (select {', '.join(cols)} from '{path}') to '{d}/o.json'")
        if p.returncode: wrong("couldn't read", path, p.stderr); continue
        have = [bare(json.loads(x)) for x in open(f"{d}/o.json", encoding="utf-8")]
        for r in have:
            if "g" in r: r["g"] = wkb(bytes.fromhex(r["g"]))
        want = [bare({"g": plain(f["geometry"]), **({"i": f.get("id")} if has_id else {}), **{f"c{j}": (f["properties"] or {}).get(k) for j, k in enumerate(names)}}) for f in fs]
        flat = lambda rs: sorted(key(r).replace(".0,", ",").replace(".0]", "]").replace(".0}", "}") for r in rs)
        if flat(have) != flat(want):
            h, w = flat(have), flat(want); wrong("read other rows", path, len(h), len(w), *next(((x, y) for x, y in zip(h, w) if x != y), ()))
        rows_read += len(have)
        # Writing, from the file.
        lines, pack = R.random() < .5, R.choice(["", "", ".gz", ".zst"]); part = "a" in names and kinds["a"] in ("bool", "int") and len(fs) < 100 and R.random() < .7
        out = f"{d}/out{i}" + ("" if part else (".geojsonl" if lines else ".geojson") + pack)
        options = ([f"format {'geojsonl' if lines else 'geojson'}"]) + (["id_column 'id'"] if has_id else []) + (["partition_by (a)"] if part else [])
        p = run(f"copy (from '{path}') to '{out}' ({', '.join(options)})", *R.choice([[], ["--memory", "200"]]))
        if p.returncode: wrong("couldn't write", path, options, p.stderr); continue
        back = []
        for f in glob.glob(f"{out}/**/*.*", recursive=True) if part else [out]:
            t = unpacked(f).decode()
            try: back += [json.loads(x) for x in t.split("\n") if x] if lines else json.loads(t)["features"]
            except ValueError as e: wrong("wrote what isn't JSON", path, options, e, repr(t[:300]))
        if any(f["type"] != "Feature" for f in back): wrong("wrote no Features", out)
        cut = lambda f, name: bare({"g": plain(f["geometry"]), "i": f.get("id") if has_id else None, "p": {name(x): v for x, v in (f["properties"] or {}).items() if not (part and x == "a")}})
        if flat(cut(f, str) for f in back) != flat(cut(f, named) for f in fs):
            h, w = flat(cut(f, str) for f in back), flat(cut(f, named) for f in fs); wrong("wrote other rows", path, options, len(h), len(w), *next(((x, y) for x, y in zip(h, w) if x != y), ()))
        for f in [path] + ([] if part else [out]): os.remove(f)
print(f"seed {seed}: {n} files, {rows_read} rows, {refused} broken ones refused, {bad} wrong"); sys.exit(bad > 0)
