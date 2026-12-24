"""Queries with ORDER BY that spill, their CSV compared with DuckDB's.

    order_by.py ICEBLOOD [SEED [ROUNDS [ROWS]]]

Each round makes a Parquet file of columns of all kinds, some with nulls, and sorts its rows by random keys and then by a
unique one, with or without LIMIT and OFFSET, under a random memory limit. Every third query is copied to Parquet, whose
rows have to be in that order, and every fourth sorts what a join or a UNION ALL of the file with itself leaves. Prints how many queries spilled.
"""
import random, shutil, subprocess, sys, tempfile
import duckdb

ice, seed, rounds, rows = sys.argv[1], *[int(sys.argv[k]) if len(sys.argv) > k else d for k, d in ((2, 1), (3, 12), (4, 1_500_000))]
rnd, db = random.Random(seed), duckdb.connect()
COLUMNS = {
    "id": "i",
    "few": "(h % 9)::int",
    "many": "h - 4611686018427387904",
    "gaps": "case when h % 5 = 0 then null else (h % 100000)::int end",
    "wide": "case when h % 7 = 0 then null else ((h::decimal(38,2) * 1000000000) * (case when h % 2 = 0 then 1 else -1 end))::decimal(38,2) end",
    "price": "(h % 10000000 / 100)::decimal(15,2)",
    "day": "case when h % 23 = 0 then null else date '1990-01-01' + (h % 5000)::int end",
    "moment": "timestamp '2020-01-01' + to_microseconds(h % 100000000000)",
    "tag": "case when h % 13 = 0 then null else 'tag ' || (h % 40) end",
    "note": "case when h % 17 = 0 then null else 'note, ' || h || repeat('x', (h % 20)::int) || (case when h % 3 = 0 then '\"' else '' end) end",
    "twice": "'text ' || (h % (n // 2 + 1))",
    "yes": "case when h % 19 = 0 then null else h % 2 = 0 end",
}
dir = tempfile.mkdtemp(prefix="iceblood-order-by-")
bad = spilled = 0
for round in range(rounds):
    n = rnd.choice([rows, rows, rows, rows // 40])
    h = rnd.choice([f"hash(i + {rnd.randrange(1000)}) >> 2", f"(hash(i // 50 + {seed}) >> 2)", "i * 1000"])
    db.execute(f"copy (select {', '.join(f'{e} as {c}' for c, e in COLUMNS.items())} from (select i, {n} as n, ({h})::bigint as h from range({n}) r(i))) to '{dir}/in.parquet' (format parquet)")
    keys = rnd.sample([c for c in COLUMNS if c != "id"], rnd.choice([1, 1, 2, 3]))
    by = ", ".join([f"{k} {rnd.choice(['asc', 'desc'])} nulls {rnd.choice(['first', 'last'])}" for k in keys] + ["id"])
    out = rnd.choice(["*", "*", ", ".join(rnd.sample(list(COLUMNS), 4)), f"{keys[0]}, id as a, id as b"])
    cut = rnd.choice(["", "", f" limit {rnd.randrange(n // 5, n // 2)}", f" limit {rnd.randrange(1, n)}", f" limit {rnd.randrange(1, n)} offset {rnd.randrange(n)}", f" limit 10 offset {rnd.randrange(n)}"])
    memory = rnd.choice([120, 120, 200, 400, 4000])
    table = f"'{dir}/in.parquet'"
    if round % 4 == 3:
        table = rnd.choice([
            f"(select a.*, b.note as other from {table} a join {table} b on a.id = b.id + 7)",
            f"(select a.*, b.note as other from {table} a left join {table} b on a.many = b.many and b.few < 7 and a.id = b.id)",
            f"(select *, 'a' as other from {table} union all select id + {n}, * exclude (id), note from {table} where few > 3)",
        ])
    sql = f"select {out} from {table} order by {by}{cut}"
    what = f"{n} rows, {memory} MB: {sql}"
    db.execute(f"copy ({sql}) to '{dir}/right.csv' (header true, nullstr 'NULL')")
    if round % 3 == 2:
        p = subprocess.run([ice, "--no-init", "--memory", str(memory), "--stats", f"copy ({sql}) to '{dir}/out.parquet'"], capture_output=True, text=True)
        if p.returncode == 0:
            db.execute(f"copy (from '{dir}/out.parquet') to '{dir}/out.csv' (header true, nullstr 'NULL')")
    else:
        with open(f"{dir}/out.csv", "wb") as f:
            p = subprocess.run([ice, "--no-init", "--memory", str(memory), "--profile", sql], stdout=f, stderr=subprocess.PIPE, text=True)
    if p.returncode:
        bad += 1
        print(f"FAILED {what}\n{p.stderr[-500:]}")
        continue
    spilled += "spill written" in p.stderr
    # DuckDB quotes a few more values than have to be, so values are compared, not bytes.
    read = lambda name: f"(select row_number() over () as place, * from read_csv('{dir}/{name}', all_varchar=true, header=true, nullstr='NULL', quote='\"', escape='\"'))"
    a, b = (db.execute(f"select count(*), bit_xor(hash(x)) from {read(k)} x").fetchone() for k in ("out.csv", "right.csv"))
    if a != b:
        bad += 1
        print(f"WRONG {what}: {a} against {b}")
print(f"{rounds} queries, {spilled} spilled, {bad} wrong")
shutil.rmtree(dir)
sys.exit(bad > 0)
