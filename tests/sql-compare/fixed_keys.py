"""Joins of groupings by keys of which some are constants above the grouping, as in TPC-DS 78, against DuckDB.

    fixed_keys.py ICEBLOOD SEED [N] [--fused]

Two groupings of one table may become one scan, and then what else they have to equal in each other must still be
asked. Such keys can't be used to look groups up before they are made, so the join has to drop what differs in them. Sides are groupings of large tables, filtered to a few keys or not, joined INNER, LEFT, RIGHT or FULL or asked by EXISTS, with constants that agree, differ or are NULL.
With --fused all queries are of the second kind, over smaller tables: 300 take about 40 s.
"""

import os
import random
import subprocess
import sys
import tempfile

import duckdb

FUSED = "--fused" in sys.argv
if FUSED:
    sys.argv.remove("--fused")
BINARY, SEED = os.path.abspath(sys.argv[1]), int(sys.argv[2])
N = int(sys.argv[3]) if len(sys.argv) > 3 else 60
R = random.Random(SEED)
one = lambda *xs: R.choice(xs)  # noqa: E731

FOLDER = tempfile.TemporaryDirectory()
duck = duckdb.connect()
for name, rows, keys in (("a", 600000, 90000), ("b", 400000, 70000), ("c", 3000, 2500)):
    if FUSED:
        rows, keys = rows // 3, keys if name == "c" else keys // 10
    duck.execute(
        f"copy (select 1998 + (hash(i) % 5)::int y, case when hash(i, 1) % 50 > 0 then (hash(i, 2) % {keys})::int end k, (hash(i, 3) % 7)::int m, "
        f"(hash(i, 5) % 97)::int b, "
        f"(hash(i, 4) % 1000)::int v from range({rows}) t(i)) to '{FOLDER.name}/{name}.parquet'"
    )


def side(alias, most):
    """A grouping whose key `y` is fixed, by a condition or as it is written."""
    t = one(*most)
    how = R.random()
    year = one(1998, 2000, 2000, 2000, 2001)
    where = []
    if R.random() < 0.3:
        where.append(one("m < 2", "k % 11 = 3", "k < 400"))
    if how < 0.55:
        where.append(f"y = {year}")
        y, group = "y", "y, k"
    elif how < 0.8:
        y, group = one(str(year), f"{year}::int", "null::int", f"{year - 1} + 1"), "k"
    else:
        y, group = "y", "y, k"
    if R.random() < 0.3:
        y, group = y, group + ", m"
        m = "m"
    else:
        m = one("3", "null::int", "max(m)")
    q = f"select {y} as y, k, {m} as m, sum(v) as s, count(*) as n from '{FOLDER.name}/{t}.parquet'{' where ' + ' and '.join(where) if where else ''} group by {group}"
    if R.random() < 0.3:
        q = f"select * from ({q}) where {one('y = 2000', 's > 900', 'y is not null', 'n > 1')}"
    return f"({q}) {alias}"


def needed():
    """Groups of one side that are only needed where another side has a match, which can be looked up before they are made."""

    def big(t):
        year = one("y = 2000", "y = 2000", "y = 1998", "y in (1999, 2000)", "y is not null")
        y = one("y", "y", "y", "2000", "null::int")
        q = f"select {y} as y, k, b, sum(v) as s, count(*) as n, max(m) as m from '{FOLDER.name}/{t}.parquet' where {year} group by {'y, ' if y == 'y' else ''}k, b"
        return f"({q})"

    on = lambda p: " and ".join(R.sample([f"x.k = {p}.k", f"x.b = {p}.b", f"x.y = {p}.y"], 3))  # noqa: E731
    few = one("z.s > 0 or w.s > 0", "z.s > 0 or w.s > 0", "coalesce(z.n, 0) > 0 or coalesce(w.n, 0) > 0", "z.k is not null or w.m > 3", "z.s > 0")
    more = one("", "", " and x.y = 2000", " and x.y = 1998", " and x.k < 60000", " and z.y = 2000")
    return (
        "select count(*), count(z.k), count(w.k), sum(x.s), sum(z.s), sum(w.s), sum(x.k), sum(x.y), sum(z.y), sum(w.y), sum(x.b) "
        f"from {big('a')} x left join {big(one('b', 'b', 'c'))} z on {on('z')} left join {big('b')} w on {on('w')}{one('', ' and w.s > 500')} where ({few}){more}"
    )


def fused():
    """Two to four groupings of one table that differ in their filters, joined by keys and more, beside another join, EXISTS or IN."""
    t = f"'{FOLDER.name}/{one('a', 'b')}.parquet'"
    names = ["x", "z", "w", "u"][: one(2, 3, 3, 4)]
    sides = []
    for n in names:
        where = " where " + one("m = 0", "m = 1", "m < 3", "y = 2000", "y = 2001") if R.random() < 0.8 else ""
        having = f" having {one('count(*) > 1', 'sum(v) > 900')}" if R.random() < 0.25 else ""
        fixed = one("y", "m") if R.random() < 0.3 else ""
        key = f"{fixed} as f" if fixed else "7 as f"
        sides.append(f"(select k, {key}, count(*) as n, max(v) as s from {t}{where} group by k{', ' + fixed if fixed else ''}{having}) {n}")
    q = f"select count(*), {', '.join(f'count({n}.k), sum({n}.n), sum({n}.s)' for n in names)} from {sides[0]}"
    for i in range(1, len(names)):
        a, b = R.choice(names[:i]), names[i]
        more = R.choice([f" and {a}.{c} = {b}.{c}" for c in "nsf"]) if R.random() < 0.4 else ""
        q += f" {one('join', 'join', 'join', 'left join')} {sides[i]} on {a}.k = {b}.k{more}"
    if R.random() < 0.3:
        q += f" {one('join', 'left join')} (select distinct k from '{FOLDER.name}/c.parquet') c on c.k = x.k"
    asks = [one("x.k % 7 = 3", "x.k < 5000", "x.k is not null")]
    if R.random() < 0.6:
        asks.append(one(f"exists (select 1 from '{FOLDER.name}/c.parquet' c where c.k = x.k)", f"x.k in (select k from '{FOLDER.name}/c.parquet')", f"not exists (select 1 from '{FOLDER.name}/c.parquet' c where c.k = z.k)"))
    if R.random() < 0.3:
        asks.append(one("x.n = z.n", "x.s = z.s", "z.f = x.f", "x.n < z.n"))
    return q + " where " + " and ".join(asks)


def query():
    if FUSED:
        return fused()
    how = R.random()
    if how < 0.35:
        return needed()
    if how < 0.6:
        return fused()
    x, z, w = side("x", "aab"), side("z", "abbc"), side("w", "abc")
    on = lambda p, q: " and ".join(R.sample([f"{p}.k = {q}.k", f"{p}.y = {q}.y"], 2) + ([one(f"{p}.m = {q}.m", f"{p}.n = {q}.n")] if R.random() < 0.4 else []))  # noqa: E731
    kinds = ["join", "join", "left join", "left join", "right join", "full join"]
    few = f" where {one('x', 'z')}.{one('k < 300', 's > 1500', 'k % 97 = 5', 'y = 2000')}" if R.random() < 0.6 else ""
    if R.random() < 0.15:
        return f"select count(*), sum(x.s), sum(x.k) from {x} where {one('', 'not ')}exists (select 1 from {z} where {on('x', 'z')})"
    totals = "count(*), count(x.k), count(z.k), sum(x.s), sum(z.s), sum(x.k * z.n), sum(x.y), sum(z.y), sum(x.m), sum(z.m)"
    within = ""
    if R.random() < 0.3:
        within = f"{' and' if few else ' where'} {one('', 'not ')}exists (select 1 from '{FOLDER.name}/c.parquet' c where c.k = {one('x', 'z')}.k)"
    if R.random() < 0.4:
        return f"select {totals}, count(w.k), sum(w.s), sum(w.y) from {x} {one(*kinds)} {z} on {on('x', 'z')} {one(*kinds)} {w} on {on('x', 'w')}{few}"
    return f"select {totals} from {x} {one(*kinds)} {z} on {on('x', 'z')}{few}{within}"


bad = 0
with_rows = 0
for _ in range(N):
    q = query()
    want = [str(v) if v is not None else "NULL" for v in duck.execute(q).fetchone()]
    r = subprocess.run([BINARY, "--workers", one("1", "4", "8"), *one([], ["--memory", "20"]), q], capture_output=True, text=True)
    got = r.stdout.strip().split("\n")[-1].split(",") if r.returncode == 0 else [r.stderr[:300]]
    with_rows += want[0] != "0"
    if got != want:
        bad += 1
        print("BAD", q.replace(FOLDER.name, "."), "\n  ours  ", got, "\n  DuckDB", want)
print(f"{SEED}: {N} queries, {with_rows} with rows, {bad} bad")
sys.exit(bad > 0)
