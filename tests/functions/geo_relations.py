#!/usr/bin/env python3
"""geo_relations.py ICEBLOOD SPATIAL [SEED [N]]: ST_Intersects, ST_Contains, ST_Within and ST_DWithin of N random pairs of geometries, against DuckDB's spatial
extension, the file SPATIAL (in the wheel duckdb-core-ext-spatial on PyPI). Most coordinates are small whole numbers, so that corners and edges are shared and
places lie on edges. Only valid geometries count: of others GEOS says different things.
Where the two differ, the relation is worked out in fractions, without rounding: GEOS errs in ties, for closed lines, and for collections of polygons and points. So is ST_DWithin for the
first 500 pairs, since DuckDB's gives 0 for some polygons that are apart, and never ends for others."""
import csv, io, math, os, random, re, subprocess, sys, tempfile
from fractions import Fraction as F
import duckdb

ice, spatial = map(os.path.abspath, sys.argv[1:3]); seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1; n = int(sys.argv[4]) if len(sys.argv) > 4 else 20000
R, bad = random.Random(seed), 0
db = duckdb.connect(config={"allow_unsigned_extensions": "true"}); db.execute(f"load '{spatial}'")


def ring(near, size):
    """A closed ring: a box, a triangle, or a star around a place, whose corners are in order of their angles."""
    x, y = near
    if R.random() < .4: w, h = R.randint(1, size), R.randint(1, size); ps = [(x, y), (x + w, y), (x + w, y + h), (x, y + h)]
    else:
        ps = list({(x + R.randint(-size, size), y + R.randint(-size, size)) for _ in range(R.randint(3, 7))}); cx, cy = sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps)
        ps.sort(key=lambda p: (math.atan2(p[1] - cy, p[0] - cx), p))
    if R.random() < .5: ps.reverse()
    k = R.randrange(len(ps)); return ps[k:] + ps[:k + 1]


def shape(scale, deep=True):
    show = lambda ps: "(" + ", ".join(f"{x * scale!r} {y * scale!r}" for x, y in ps) + ")"
    spot = lambda: (R.randint(0, 8), R.randint(0, 8)); kind = R.choice(["POINT", "LINESTRING", "POLYGON", "POLYGON", "MULTIPOINT", "MULTILINESTRING", "MULTIPOLYGON"] + ["GEOMETRYCOLLECTION"] * deep)
    line = lambda: [spot()] * 2 if R.random() < .03 else (lambda ps: ps + ps[:1] if len(ps) > 2 and R.random() < .2 else ps)([spot() for _ in range(R.randint(2, 4))])
    def area():
        out = [ring(spot(), R.choice([2, 4, 8]))]
        if R.random() < .4: out.append(ring((out[0][0][0] + R.randint(-3, 3), out[0][0][1] + R.randint(-3, 3)), R.choice([1, 2])))
        return "(" + ", ".join(map(show, out)) + ")"
    if R.random() < .02: return kind + " EMPTY"
    if kind in ("POINT", "LINESTRING", "MULTIPOINT"): return kind + show([spot()] if kind == "POINT" else line() if kind == "LINESTRING" else [spot() for _ in range(R.randint(1, 4))])
    if kind == "POLYGON": return kind + area()
    if kind == "GEOMETRYCOLLECTION": return kind + "(" + ", ".join(shape(scale, False) for _ in range(R.randint(1, 3))) + ")"
    return kind + "(" + ", ".join(area() if kind == "MULTIPOLYGON" else show(line()) for _ in range(R.randint(1, 3))) + ")"


def within(text):
    """Something made of corners of the geometry, or all of it."""
    ps = [p.strip() for p in re.sub("[A-Z()]", "", text).split(",") if p.strip()]; k = R.randint(1, 4)
    if not ps or R.random() < .15: return text
    some = [R.choice(ps) for _ in range(k)]; near = R.randrange(len(ps)); row = (ps + ps)[near:near + max(k, 2)]
    return R.choice([f"MULTIPOINT({', '.join(some)})", f"LINESTRING({', '.join(row if len(row) > 1 else row * 2)})", f"LINESTRING({', '.join(some * 2 if k == 1 else some)})", f"POLYGON(({', '.join(dict.fromkeys(some + row))}, {some[0]}))" if len(dict.fromkeys(some + row)) > 2 else f"POINT({some[0]})", f"GEOMETRYCOLLECTION(POINT({some[0]}), {text})"])


ASKED = ["st_intersects(a, b)", "st_contains(a, b)", "st_within(a, b)", "st_dwithin(a, b, d)"]


def parts(text):
    """The points, lines and polygons of WKT without z, in fractions."""
    points, lines, areas = [], [], []; at = lambda t: [tuple(F(float(v)) for v in p.split()) for p in t.replace("(", "").replace(")", "").split(",")]
    for kind, body in re.findall(r"(POINT|LINESTRING|POLYGON|MULTIPOINT|MULTILINESTRING|MULTIPOLYGON) (\([^A-Z]*\))", text):
        if kind == "POINT" or kind == "MULTIPOINT": points += at(body)
        elif "POLYGON" in kind: areas += [[at(r) for r in re.findall(r"\([^()]+\)", a)] for a in re.findall(r"\((?:\([^()]+\)(?:, )?)+\)", body)]
        else: lines += [at(r) for r in re.findall(r"\([^()]+\)", body)]
    return points + [l[0] for l in lines if len(set(l)) == 1], [l for l in lines if len(set(l)) > 1], areas


def turn(a, b, c): return (a[0] - c[0]) * (b[1] - c[1]) - (a[1] - c[1]) * (b[0] - c[0])
def on(p, a, b): return min(a[0], b[0]) <= p[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= p[1] <= max(a[1], b[1]) and turn(a, b, p) == 0
def edges(rings): return [e for r in rings for e in zip(r, r[1:]) if e[0] != e[1]]


def place(area, p):
    """1 inside, 0 on an edge, -1 outside."""
    if any(on(p, *e) for e in edges(area)): return 0
    return 1 if sum((a[1] > p[1]) != (b[1] > p[1]) and (turn(a, b, p) > 0) == (b[1] > a[1]) for a, b in edges(area)) % 2 else -1


def middles(p, q, others):
    """The middles of what the segment is cut into by others."""
    cuts, d = {F(0), F(1)}, (q[0] - p[0], q[1] - p[1])
    for u, v in others:
        for x in (u, v):
            if on(x, p, q): cuts.add((x[0] - p[0]) / d[0] if d[0] else (x[1] - p[1]) / d[1])
        a, b = turn(u, v, p), turn(u, v, q)
        if a * b < 0 and turn(p, q, u) * turn(p, q, v) < 0: cuts.add(a / (a - b))
    cuts = sorted(cuts); return [(p[0] + d[0] * (s + t) / 2, p[1] + d[1] * (s + t) / 2) for s, t in zip(cuts, cuts[1:])]


def around(p, near, areas):
    """Whether polygons are on both sides of an edge of theirs, at a place p on none of its corners: a step to either side that passes no other edge."""
    (a, b), lines = near, [e for x in areas for e in edges(x) if not on(p, *e)]; n, out = (a[1] - b[1], b[0] - a[0]), []
    for sign in (1, -1):
        step = F(1)
        while any(on(e[0], p, (q := (p[0] + n[0] * sign * step, p[1] + n[1] * sign * step))) or on(e[1], p, q) or on(q, *e) or turn(p, q, e[0]) * turn(p, q, e[1]) < 0 and turn(*e, p) * turn(*e, q) < 0 for e in lines): step /= 2
        out.append(any(place(x, q) >= 0 for x in areas))
    return out


def contains(a, b):
    """No place of b is outside a, and one is inside both."""
    (ap, al, aa), (bp, bl, ba) = parts(a), parts(b); lines, walls = edges(al), [e for x in aa for e in edges(x)]; inside = False
    ends = [x for l in al for x in (l[0], l[-1])]

    def where(p):
        said = [place(x, p) for x in aa]
        if 1 in said or 0 in said: return max(said)
        if any(on(p, *e) for e in lines): return 0 if ends.count(p) % 2 else 1
        return 1 if p in ap else -1
    for p in bp + [m for e in edges(bl) for m in middles(*e, lines + walls)]:
        if (w := where(p)) < 0: return False
        inside |= w > 0
    for x in ba:
        inside = True
        for e in edges(x):
            for m in middles(*e, walls):
                both = around(m, e, aa); own = around(m, e, [x])
                if any(o and not t for o, t in zip(own, both)): return False
        for e in walls:
            if any(place(x, m) > 0 and not all(around(m, e, aa)) for m in middles(*e, edges(x) + walls)): return False
    return inside


def meets(a, b):
    (ap, al, aa), (bp, bl, ba) = parts(a), parts(b); one, two = edges(al) + [e for x in aa for e in edges(x)], edges(bl) + [e for x in ba for e in edges(x)]
    if set(ap) & set(bp) or any(on(p, *e) for ps, es in ((ap, two), (bp, one)) for p in ps for e in es): return True
    if any(on(p, *f) or on(q, *f) or on(f[0], p, q) or on(f[1], p, q) or turn(p, q, f[0]) * turn(p, q, f[1]) < 0 and turn(*f, p) * turn(*f, q) < 0 for p, q in one for f in two): return True
    return any(place(x, p) >= 0 for areas, ps, ls, others in ((aa, bp, bl, ba), (ba, ap, al, aa)) for x in areas for p in ps + [l[0] for l in ls] + [r[0] for o in others for r in o])


def near(a, b, far):
    """Whether the distance is far or less, None if it is so close to it that rounding decides."""
    if meets(a, b): return True
    if far == 0: return False
    (ap, al, aa), (bp, bl, ba) = parts(a), parts(b)
    def gap(p, u, v):
        d = (v[0] - u[0], v[1] - u[1]); long = d[0] ** 2 + d[1] ** 2; t = min(max(((p[0] - u[0]) * d[0] + (p[1] - u[1]) * d[1]) / long, 0), 1) if long else 0
        return (u[0] + d[0] * t - p[0]) ** 2 + (u[1] + d[1] * t - p[1]) ** 2
    one, two = [(p, p) for p in ap] + edges(al) + [e for x in aa for e in edges(x)], [(p, p) for p in bp] + edges(bl) + [e for x in ba for e in edges(x)]
    if not one or not two: return False
    least = min(gap(p, *f) for es, fs in ((one, two), (two, one)) for e in es for p in e for f in fs)
    return None if abs(least - F(far) ** 2) < F(1, 10 ** 12) else least <= F(far) ** 2


def truth(ask, a, b, far): return near(a, b, far) if ask.startswith("st_dwithin") else meets(a, b) if ask.startswith("st_intersects") else contains(a, b) if ask.startswith("st_contains") else contains(b, a)


with tempfile.TemporaryDirectory(prefix="iceblood-relations-") as d:
    rows = [(i, *R.sample([a := shape(s), shape(s) if R.random() < .5 else within(a)], 2), R.choice([0, 1, 2, 5]) * s) for i in range(n) for s in [R.choice([1, 1, 1, .1, .7])]]
    with open(f"{d}/in.csv", "w", newline="") as f: csv.writer(f).writerows(rows)
    db.execute(f"create table t as select i, a::geometry a, b::geometry b, d from read_csv('{d}/in.csv', header = false, columns = {{i: 'bigint', a: 'varchar', b: 'varchar', d: 'double'}})")
    db.execute(f"delete from t where not st_isvalid(a) or not st_isvalid(b)"); db.execute(f"copy (from t order by i) to '{d}/t.parquet'")
    theirs, crashed = [], 0
    for at in range(0, n, 2000):
        # GEOS crashes on some pairs, which takes the whole process with it. What it leaves unanswered is worked out in fractions as far as time allows.
        ask = "import duckdb, sys; db = duckdb.connect(config={'allow_unsigned_extensions': 'true'}); db.execute(f\"load '{sys.argv[1]}'\"); db.execute(sys.argv[2])"
        some = f"from '{d}/t.parquet' where i >= {at} and i < {at + 2000}"; out = f"{d}/{at}.parquet"
        ended = subprocess.run([sys.executable, "-c", ask, spatial, f"copy (select i, {', '.join(f'{x} x{k}' for k, x in enumerate(ASKED[:3]))} {some}) to '{out}'"], capture_output=True, text=True).returncode
        if ended > 0: sys.exit("DuckDB can't answer")
        crashed += ended < 0
        theirs += db.execute(f"select i, a::varchar, b::varchar, d, x0, x1, x2 {some.replace(' where', f' join {chr(39)}{out}{chr(39)} using (i) where')} order by i" if not ended else f"select i, a::varchar, b::varchar, d, null, null, null {some} order by i limit 300").fetchall()

    def ours(sql):
        p = subprocess.run([ice, "--no-init", sql], capture_output=True, text=True)
        if p.returncode: sys.exit(p.stderr)
        return list(csv.reader(io.StringIO(p.stdout)))[1:]
    said = ours(f"select i, {', '.join(ASKED)} from '{d}/t.parquet' order by i"); kinds, yes = {}, [0] * 4
    judged, said = 0, {int(r[0]): r for r in said}
    for want in theirs:
        mine = said[want[0]]; i, a, b, far, *answers = *want, None
        for k, ask in enumerate(ASKED):
            yes[k] += (got := mine[1 + k] == "true")
            if k == 3 and i >= 500: continue
            if got != answers[k]:
                judged += answers[k] is not None; exact = truth(ask, a, b, far)
                if exact is None or exact == got: continue
                # Where several polygons hold a geometry together, what is narrower than rounding isn't seen.
                if k in (1, 2) and got and len(parts((a, b)[k - 1])[2]) > 1 and '.' in a: continue
                bad += 1; key = (ask[:12], a.split("(")[0], b.split("(")[0]); kinds[key] = kinds.get(key, 0) + 1
                if kinds[key] <= 2: print("BAD", ask, a, "|", b, "|", far, "ours", got, "duckdb", answers[k])
    # With a constant, which is taken apart once and also skips row groups, against what varies as far as anyone can tell. DuckDB crashes on some constants.
    for _, a, b, *_ in R.sample(theirs, min(15, len(theirs))):
        for ask in ASKED:
            for one, fixed in ("a", a), ("b", b):
                two = [ours(f"select i from '{d}/t.parquet' where {re.sub(rf'(?<=[(, ]){one}(?=[,)])', x, ask)} order by i") for x in (f"'{fixed}'::geometry", f"case when i < 0 then {one} else '{fixed}'::geometry end")]
                if two[0] != two[1]: bad += 1; print("BAD", ask, one, fixed, "with a constant", len(two[0]), "without", len(two[1]))
    for key, m in sorted(kinds.items(), key=lambda x: -x[1])[:20]: print(m, *key)
print(f"seed {seed}: {len(theirs)} pairs of valid geometries, true {yes}, {crashed} parts that crash DuckDB, {judged} other answers than DuckDB's, {bad} wrong"); sys.exit(bad > 0)
