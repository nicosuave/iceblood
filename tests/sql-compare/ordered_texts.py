"""ordered_texts.py BIN SEED N: random queries that compare the texts or UUIDs of an ordered subquery, against DuckDB. Nearly all of them
differ, so that workers keep them apart without a look for equal ones, but some come twice, anywhere in the file."""
import os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
C = R.choice
c = duckdb.connect()
file = tempfile.mkdtemp() + "/t.parquet"
bad = 0
for _ in range(N):
    n = C([200000, 300000])
    text = f"md5((case when hash(range, 2) % 40 = 0 then hash(range, 3) % {n} else range end)::varchar)"
    text = C([text, f"{text}::uuid", f"left({text}, 13)"])
    c.execute(f"copy (select range id, case when hash(range) % {C([31, 1000000007])} = 3 then null else {text} end s, "
              f"hash(range) % 1000 g from range({n})) to '{file}' (format parquet, row_group_size {C([10000, 40000])})")
    limit = C(["", f" limit {n - 1000}", f" limit {n // 2} offset 777"])
    o = f"o as materialized (select id, s, g from '{file}' order by {C(['s', 's desc', 'g, s', 'g'])}, id{limit})"
    q = C(["select count(distinct s), count(s) from o",
           "select count(*), sum(k), max(s) from (select s, count(*) k from o group by s having count(*) > 1)",
           "select count(*), sum(a.id % 1009 + b.id % 1013) from o a join o b on a.s = b.s and a.id <> b.id",
           f"select count(*), sum(a.id % 1009) from o a join '{file}' b on a.s = b.s and a.id <> b.id",
           "select count(*) from (select s, lag(s) over (order by s, id) p from o) where s = p",
           "select sum(r), max(d) from (select row_number() over (partition by s order by id) r, dense_rank() over (order by s) d from o)",
           f"select count(*) from (select s from o union select s from '{file}' where g < 500)",
           "select count(*) from (select s from o where g < 500 intersect select s from o where g >= 500)",
           "select count(*) from o a where exists (select 1 from o b where a.s = b.s and a.id < b.id)",
           "select count(*), sum(k) from (select g, count(distinct s) k from o group by g)",
           "select id, s from o order by s, id limit 30 offset 5000"])
    want = [",".join("" if x is None else str(x) for x in row) for row in c.execute(f"with {o} {q}").fetchall()]
    extra = C([[], [], ["--memory", "40"]])
    p = subprocess.run([BIN, "--no-init", "--workers", str(C([2, 4, 8]))] + extra + [f"with {o} {q}"], capture_output=True, text=True)
    got = [x.replace("NULL", "") for x in p.stdout.strip().split("\n")[1:]]
    if got != want:
        bad += 1
        print("BAD", extra, o, q, text, got[:2], want[:2], p.stderr[-300:])
print(seed, "queries", N, "bad", bad)
sys.exit(bad > 0)
