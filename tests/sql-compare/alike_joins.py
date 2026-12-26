#!/usr/bin/env python3
"""alike_joins.py ICEBLOOD [SEED [N]]: N queries with two or three subqueries over the same inputs that differ in little: the kind of a join (ASOF ones included),
its condition, a filter or an aggregate. Those that are equal are computed once, and none other may be. Compared with DuckDB. Then filters with
random() on the key of a join with the same keys: a semi join has to keep all of their rows and an anti join none."""
import os, random, subprocess, sys, tempfile
import duckdb

ice = os.path.abspath(sys.argv[1]); seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1; n = int(sys.argv[3]) if len(sys.argv) > 3 else 200
R, bad, db, d = random.Random(seed), 0, duckdb.connect(), tempfile.mkdtemp()
os.chdir(d)
for t, rows in (("a", 60), ("b", 40)):
    db.execute(f"select setseed({R.random()})")
    db.execute(f"copy (select distinct on (k, ts) (random() * 9)::int k, case when random() < .9 then (random() * 30)::int end ts, (random() * 5)::int v from range({rows}) order by all) to '{t}.parquet'")


def ours(sql):
    p = subprocess.run([ice, "--no-init", "--workers", R.choice("14"), "--mode", "csv", sql], capture_output=True, text=True)
    return p.stdout.split("\n")[1:-1] if p.returncode == 0 else "error: " + p.stderr[:300]


def theirs(sql):
    try: return [",".join("NULL" if x is None else str(x) for x in r) for r in db.execute(sql).fetchall()]
    except duckdb.Error as e: return "error: " + str(e)[:300]


def one(near, cmp):
    if near: join = f"asof {R.choice(['', 'left', 'right', 'full'])} join b on a.k = b.k and a.ts {cmp} b.ts"
    else:
        kind = R.choice(["", "left", "right", "full", "semi", "anti"])
        join = f"{kind} join b on a.k = b.k" + R.choice(["", f" and a.ts {cmp} b.ts"])
    from_b = not (" semi " in f" {join}" or "anti" in join)
    what = "count(*)" if R.random() < .5 else R.choice(["count(*)", "count(a.ts)", "sum(a.v)"] + ["count(b.ts)", "sum(b.v)", "max(b.ts)"] * from_b)
    return f"(select {what} from a {join}{R.choice(['', '', '', '', '', ' where a.v > 1'])})"


for i in range(n):
    near, cmp = R.random() < .6, R.choice([">=", ">", "<=", "<"])
    sql = f"with a as (from 'a.parquet'), b as (from 'b.parquet') select {', '.join(one(near, cmp) for _ in range(R.choice([2, 2, 3])))}"
    x, y = ours(sql), theirs(sql)
    if x != y and not (isinstance(x, str) and isinstance(y, str)):
        bad += 1; print("BAD", sql, "\n  iceblood", x, "\n  DuckDB  ", y)

db.execute("copy (select i::int k from range(500) t(i)) to 'keys.parquet'")
for _ in range(max(n // 10, 5)):
    draw = R.choice(["k * 0.0 + 0.5 >= random()", "k * 0 + random() < 0.7 or k < 0", "uuid()::varchar || k < '8'"])
    kept = R.choice(["not exists (select 1 from 'keys.parquet' b where b.k = a.k)", "a.k not in (select k from 'keys.parquet')"])
    for sql in (f"select count(*) from (select k from 'keys.parquet' where {draw}) a where {kept}",
                f"with a as materialized (select k from 'keys.parquet' where {draw}) select (select count(*) from a) - (select count(*) from a semi join 'keys.parquet' b on a.k = b.k)",
                f"select count(*) from (select k from 'keys.parquet' where {draw}) a left join 'keys.parquet' b on a.k = b.k where b.k is null"):
        if (x := ours(sql)) != ["0"]: bad += 1; print("BAD", sql, x)
print(f"seed {seed}: {n} queries, {bad} bad"); sys.exit(bad > 0)
