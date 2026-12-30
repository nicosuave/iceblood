# heavy_shapes.py BIN SEED N [ROWS]: `GROUP BY .. ORDER BY count(*) DESC LIMIT n` over subqueries, CTEs, UNION ALL and IN, with computed keys,
# skewed texts, UUIDs and booleans, against `--without heavy-keys` row by row and against DuckDB's counts. heavy_keys.py has the types and edge values.
import csv
import io
import random
import subprocess
import sys
import tempfile

import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 2_300_000
KEYS = ["a", "t", "s", "c", "b", "a % 1000", "lower(s)", "num", "date_trunc('day', ts)", "bo", "u", "length(t)", "v", "1"]
AGGS = ["sum(v)", "count(s)", "min(s)", "max(t)", "avg(v)", "count(distinct b)", "sum(c)", "count(*) filter (where v > 500)", "bool_or(bo)", "min(ts)", "max(num)", "stddev(v)"]
HAVINGS = ["", "", "", "count(*) > 3", "count(*) < 50", "max(v) > 990", "count(distinct b) > 1", "sum(v) % 2 = 0"]


def write_tables(R, d, db):
    paths = []
    for f in range(R.choice([1, 3, 5])):
        paths.append(f"{d}/t{f}.parquet")
        db.execute(f"""
            copy (select case when h % 97 = 0 then null else a end a, (hash(i, 2) % {R.choice([3, 40, 3000])})::int b,
                (hash(a, i % {R.choice([2, 9, 500])}) % 1000000)::bigint c, case when hash(i, 5) % 11 = 0 then null else 'user name ' || a end t,
                case when hash(i, 6) % 3 = 0 then '' else 's' || (hash(a, hash(i, 7) % {R.choice([1, 4, 60])}) % 50000) end s,
                (hash(i, 8) % 1000)::int v, '2' || (hash(i, 9) % 50) num, timestamp '2024-01-01' + to_seconds((hash(i, 10) % 9000000)::bigint) ts,
                hash(i, 12) % 7 = 0 bo, case when hash(i, 13) % 20 = 0 then null else uuid '00000000-0000-0000-0000-000000000000' end u
            from (select i, hash(i, 3) h, floor({ROWS} * pow((hash(i, 1) % 1000000007) / 1000000007.0, {R.choice([2, 4, 8])}))::bigint a
                from range({ROWS * f}, {ROWS * f + ROWS // 2}) r(i)))
            to '{paths[-1]}' (row_group_size {R.choice([5000, 50000, 122880])})""")
    return "read_parquet([" + ", ".join(f"'{p}'" for p in paths) + "])"


def query(R, src):
    """A query, the place of its count among the columns, and whether its order leaves ties."""
    first, rows = R.choice([
        ("", src),
        ("", src),
        ("", f"(select * replace (num::int as num) from {src} where v < 900)"),
        ("", f"(select a, b, c, t, s, v, num::int num, ts, bo, u from {src} union all select c, b, a, s, t, v, v, ts, bo, u from {src} where v % 3 = 0)"),
        (f"with x as (select * from {src} where v <> 5) ", "x"),
        ("", f"(select * from {src} where v < (select avg(v) + 300 from {src}))"),
        ("", f"(select * from {src} where b in (select b from {src} where v = 7))"),
    ])
    keys = R.sample(KEYS, R.choice([2, 2, 3, 4]))
    aggs = R.sample(AGGS, R.choice([0, 0, 1, 2]))
    places = range(len(keys))
    items = [f"{e} k{i}" for i, e in zip(places, keys)] + ["count(*) n"] + [f"{e} g{i}" for i, e in enumerate(aggs)]
    having = R.choice(HAVINGS)
    ties = R.random() < 0.3
    order = ["n desc"] if ties else ["n desc"] + [f"k{i} {R.choice(['asc', 'desc'])} nulls {R.choice(['first', 'last'])}" for i in places]
    q = f"{first}select {', '.join(items)} from {rows} group by {', '.join(str(i + 1) for i in places)}{' having ' + having if having else ''}"
    q += f" order by {', '.join(order)} limit {R.choice([1, 5, 10, 10, 100, 1000, 3000])} offset {R.choice([0, 0, 0, 3, 1000])}"
    return (f"select z.*, 1 one from ({q}) z" if R.random() < 0.3 else q), len(keys), ties


def run(q, *flags):
    return subprocess.run([BIN, "--no-init", "--mode", "csv", "--stats", *flags, q], capture_output=True, text=True, timeout=300)


def rounded(v):
    return f"{float(v):.6g}" if v.replace(".", "", 1).replace("-", "", 1).isdigit() and "." in v else v


def rows_of(p):
    return [[rounded(v) for v in row] for row in list(csv.reader(io.StringIO(p.stdout)))[1:]]


bad = used = twice = 0
db = duckdb.connect()
with tempfile.TemporaryDirectory(prefix="iceblood-shapes-") as d:
    for k in range(N):
        R = random.Random(SEED * 7919 + k)
        if k % 8 == 0:
            src = write_tables(R, d, db)
        q, at, ties = query(R, src)
        flags = ["--workers", str(R.choice([1, 2, 4, 9])), *R.choice([[], ["--memory", "100"], ["--memory", "300"]]), *R.choice([[], ["--cache-memory", "0"]])]
        p, plain = run(q, *flags), run(q, "--without", "heavy-keys")
        used += "heavy keys: " in p.stderr
        twice += "(2 rounds" in p.stderr
        got, want = rows_of(p), rows_of(plain)
        counts = [str(row[at]) for row in db.execute(q).fetchall()]
        same = [row[at] for row in got] == [row[at] for row in want] if ties else got == want
        if p.returncode or plain.returncode or not same or [row[at] for row in got] != counts:
            bad += 1
            print("BAD", k, *flags, "\n ", q, "\n ", p.stderr[-300:], plain.stderr[-300:], got[:3], want[:3], counts[:3], flush=True)
print(f"seed {SEED}: {N} queries, {bad} bad, heavy keys used {used} times, {twice} with a second round")
sys.exit(1 if bad else 0)
