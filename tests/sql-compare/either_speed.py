# either_speed.py BIN: times left joins on an OR of equalities against DuckDB and without the rewrite, 4M rows against 2 to 100,000.
import subprocess, sys, time, duckdb
from place import TESTS

BIN, D = sys.argv[1], f'{TESTS}/either-speed'
subprocess.run(['mkdir', '-p', D], check=True)
db = duckdb.connect()
db.execute('set threads = 4')
db.execute(f"copy (select (hash(i) % 400000)::bigint o, i % 20 h, i % 1000 v from range(4000000) r(i)) to '{D}/s.parquet'")
db.execute(f"copy (select i, i + 400000 j from range(100000) r(i)) to '{D}/d.parquet'")


def best(run, times):
    took = []
    for _ in range(times):
        t = time.time()
        got = run()
        took.append(time.time() - t)
    return round(min(took) * 1000), got


def ours(q, *args):
    try: p = subprocess.run([BIN, '--no-init', *args, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return None
    assert p.returncode == 0, p.stderr
    return tuple(int(v) for v in p.stdout.split('\n')[1].split(','))


for n in (2, 1000, 100000):
    q = f"select count(*), count(d.i), sum(s.v)::bigint from '{D}/s.parquet' s left join (select * from '{D}/d.parquet' where i < {n}) d on s.o = d.i or s.h = d.j"
    a, x = best(lambda: ours(q), 5)
    b, y = best(lambda: ours(q, '--without', 'either'), 1)
    c, z = best(lambda: tuple(int(v) for v in db.execute(q).fetchone()), 3 if n < 100000 else 1)
    print(f'{n} rows: {a} ms, without the rewrite {b if y else "over 60,000"} ms, DuckDB {duckdb.__version__} {c} ms', '' if x == z and y in (None, x) else 'DIFFERENT', flush=True)
    if x != z or y not in (None, x): sys.exit(1)
