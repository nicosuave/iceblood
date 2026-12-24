"""Lists, structs and maps in files that COPY and CREATE TABLE AS write, against DuckDB's answer to the same query: random types with nulls
and empty lists at every level, read from Parquet or made by the query, filtered, joined, unnested, in one row group or many.

    python3 write_nested.py path/to/iceblood SEED N
"""

import glob
import os
import random
import subprocess
import sys
import tempfile

import duckdb

BIN, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED)
SINGLE = {
    "bigint": "({h} % 1000)::bigint - 500",
    "integer": "({h} % 7)::int",
    "varchar": "'t' || {h} % 50",
    "varchar ": "md5({h}::varchar)",
    "double": "({h} % 999) / 4.0::double",
    "boolean": "{h} % 2 = 0",
    "date": "date '2020-01-01' + ({h} % 900)::int",
    "decimal(12,2)": "(({h} % 100000) / 100.0)::decimal(12,2)",
    "decimal(30,4)": "(({h} % 100000)::decimal(30,4) * 1000000000000000)::decimal(30,4)",
    "uuid": "md5({h}::varchar)::uuid",
    "blob": "encode('b' || {h} % 9)",
    "timestamp": "make_timestamp(1600000000000000 + ({h} % 1000000000)::bigint)",
}


def made(depth, seed):
    """An expression of row `r` for a random type, null now and then."""
    h = f"hash(r * 31 + {R.randrange(10**6)}{seed})"
    kind = R.choice(["single", "single", "list", "struct", "map"]) if depth > 0 else "single"
    if kind == "single":
        e = SINGLE[R.choice(list(SINGLE))].replace("{h}", h)
    elif kind == "list":
        v = f"x{depth}"
        e = f"list_transform(range(({h} % {R.choice([1, 2, 5, 9])})::bigint), lambda {v}: {made(depth - 1, seed + f' + {v} * 7')})"
    elif kind == "map":
        v = f"x{depth}"
        n = f"range(({h} % 4)::bigint)"
        key = R.choice([f"'k' || {v}", v])
        e = f"map(list_transform({n}, lambda {v}: {key}), list_transform({n}, lambda {v}: {made(depth - 1, seed + f' + {v} * 7')}))"
    else:
        e = "{" + ", ".join(f"'{f}': {made(depth - 1, seed)}" for f in "abc"[: R.randrange(1, 4)]) + "}"
    often = R.choice([0, 0, 3, 20])
    return f"case when hash(r + {R.randrange(10**6)}{seed}) % {often} = 0 then null else {e} end" if often else e


def query(t):
    q = R.choice([
        "select * from {t}", "select a, r from {t}", "select a from {t} where r % 3 = 1", "select b, a, a a2 from {t} where hash(r) % 50 = 0",
        "select x.a, y.b from {t} x join {t} y on x.r = y.r + 1", "select x.a, y.b from {t} x left join (from {t} where r % 5 = 0) y on x.r = y.r",
        "select b, unnest([r, a::varchar.len()]) u from {t}", "select [r, r + 1] l, [a] n, {{'a': a, 'r': r}} s from {t}",
        "select a from {t} union all select a from {t} where r % 2 = 0", "select r // 7 g, list(b order by r) l from {t} group by 1",
        "select r // 7 g, list(r order by r) l from {t} group by 1", "select a, b from {t} order by r desc", "select a from {t} order by r limit 1000",
        "select case when r % 2 = 0 then a end a, b from {t}", "select * from {t} where false", "select list_transform([r, null], lambda x: x * 2) l from {t}",
        "select r, unnest([a, null]) u from {t}", "select [r::varchar, 'x' || r % 9] l from {t} where r % 4 > 0", "select first(a order by r) a from {t} group by r % 100",
    ])
    return q.format(t=t).replace("a::varchar.len()", "len(a::varchar)")


def total(c, q):
    return c.execute(f"select count(*), sum(hash(x)::hugeint) from ({q}) x").fetchone()


c = duckdb.connect()
bad = 0
with tempfile.TemporaryDirectory() as d:
    for i in range(N):
        t, out = f"{d}/t.parquet", f"{d}/o.parquet"
        rows = R.choice([0, 1, 700, 5000, 30000])
        c.execute(f"copy (select range r, {made(3, '')} a, {made(2, '')} b from (select range from range({rows}))) to '{t}' (row_group_size {R.choice([2048, 100000])})".replace("select range r,", "select r,").replace("(select range from range(", "(select range r from range("))
        for _ in range(4):
            q = query(f"'{t}'")
            workers = R.choice(["1", "4"])
            if R.random() < 0.3:
                lake = f"{d}/lake{R.randrange(10**9)}"
                os.mkdir(lake)
                line = [BIN, "--no-init", "--workers", workers, "--folder", lake, f"create table z as {q}"]
                back = f"{lake}/**/data/**/*.parquet"
            else:
                line = [BIN, "--no-init", "--workers", workers, f"copy ({q}) to '{out}' (row_group_size {R.choice([100, 5000, 200000])}, compression {R.choice(['snappy', 'zstd'])})"]
                back = out
            p = subprocess.run(line, capture_output=True, text=True)
            if p.returncode:
                c.execute(f"copy (from '{t}') to '/tmp/wrong.parquet'")
                print("FAILED", " ".join(line[2:]), c.execute(f"select typeof(a), typeof(b) from '{t}' limit 1").fetchall(), p.stderr[:300])
                bad += 1
                continue
            want = total(c, q)
            files = glob.glob(back, recursive=True)
            types = [x[1] for x in c.execute(f"describe {q}").fetchall()]
            names = [x[0] for x in c.execute(f"describe {q}").fetchall()]
            cast = ", ".join(f'"{n}"::{y} "{n}"' for n, y in zip(names, types))
            got = total(c, f"select {cast} from read_parquet({files})") if files else (0, None)
            if want != got:
                print("WRONG", " ".join(line[1:]), types, want, got)
                c.execute(f"copy (from '{t}') to '/tmp/wrong.parquet'")
                bad += 1
print(f"seed {SEED}: {N * 4} queries, {bad} wrong")
sys.exit(bad > 0)
