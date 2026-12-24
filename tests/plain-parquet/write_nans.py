"""Filters on reals with NaNs, NULLs and signed zeros, read by iceblood and DuckDB from files that iceblood wrote.

    write_nans.py ICEBLOOD [SEED [FILES]]

A reader that skips row groups or pages by their bounds has to know of the NaNs, which are not in the bounds: DuckDB sorts them
above infinity and goes by `Statistics.nan_count`. Runs of like values make pages without NaNs, with some, and with nothing else. The
right rows come from DuckDB's own table.
"""
import math, os, random, subprocess, sys, tempfile
import duckdb

ICE, SEED, FILES = os.path.abspath(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1, int(sys.argv[3]) if len(sys.argv) > 3 else 4
ROWS, NAN = 120_000, math.nan
rnd, db = random.Random(SEED), duckdb.connect()
wrong = filters = 0


def values():
    out = []
    while len(out) < ROWS:
        base = rnd.choice([-50.0, 0.0, 5.0, 1000.0])
        run = rnd.choice([[base + k * 0.5 for k in range(10)], [base], [NAN], [None], [None, NAN], [base, NAN, None], [0.0, -0.0]])
        out += [rnd.choice(run) for _ in range(5000)]
    return out


def ours(sql):
    p = subprocess.run([ICE, "--no-init", sql], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip().split("\n")[-1]


with tempfile.TemporaryDirectory(prefix="write-nans-") as d:
    for _ in range(FILES):
        with open(f"{d}/s.csv", "w") as f:
            f.write("i,x\n" + "".join(f"{i},{'' if v is None else v}\n" for i, v in enumerate(values())))
        db.execute(f"create or replace table s as select i, x as d, x::float as f from read_csv('{d}/s.csv', types={{'i': 'bigint', 'x': 'double'}})")
        db.execute(f"copy s to '{d}/s.parquet'")
        ours(f"copy (select * from '{d}/s.parquet' order by i) to '{d}/o.parquet' (format parquet, row_group_size {rnd.choice([10_000, 40_000, 200_000])})")
        for column in "df":
            for value in ("5", "5.5", "0", "-0.0", "1000", "1004.5", "-50", "-45.5", "'nan'", "'inf'"):
                for op in ("=", "<>", "<", ">", "<=", ">=", "is distinct from"):
                    where = f"{column} {op} {value}::double"
                    sql = f"select count(*) || ' ' || coalesce(sum(i), 0) from SOURCE where {where}"
                    want = db.execute(sql.replace("SOURCE", "s")).fetchone()[0]
                    file = sql.replace("SOURCE", f"'{d}/o.parquet'")
                    filters += 1
                    for who, got in (("iceblood", ours(file)), ("DuckDB", db.execute(file).fetchone()[0])):
                        if got != want: wrong += 1; print(f"{who}: {where}: {got}, not {want}")
print(f"{filters} filters, {wrong} wrong")
sys.exit(wrong > 0)
