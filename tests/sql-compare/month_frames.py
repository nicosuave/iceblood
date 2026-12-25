# month_frames.py BIN SEED N: calls over RANGE frames with offsets in months over timestamps, against DuckDB. A month from January 30 at noon ends after one
# from January 31 at dawn, so such frames may go back from row to row.
import os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-months-')
db = duckdb.connect()
db.execute(f"""copy (select i, (hash(i, 1) % 3)::int p, case when hash(i, 2) % 7 = 0 then null else (hash(i, 3) % 1000)::int end v,
    case when hash(i, 9) % 9 = 0 then null else 't' || hash(i, 4) % 50 end s, (hash(i, 5) % 4000) / 8.0 d,
    timestamp '2019-01-01' + to_microseconds((hash(i, 6) % 90000000000000)::bigint) ts from range(6000) r(i)) to '{T.name}/t.parquet'""")


def edge(end):
    way = C(['preceding', 'following'])
    return C([f"interval '{C([1, 2, 3, 12])} months' {way}", f"interval '{C([1, 20])} days' {way}", 'current row', f'unbounded {end}'])


def same(x, y): return x == y or None not in (x, y) and not isinstance(x, str) and abs(float(x) - float(y)) <= 1e-6 * max(1, abs(float(x)))


CALLS = ['sum(v)', 'count(*)', 'avg(v)', 'min(v)', 'max(s)', 'min(d)', 'sum(d)', 'count(distinct v)', 'sum(distinct v)', 'median(v)', 'quantile_disc(v, 0.3)', 'stddev_pop(v)', 'first_value(i)',
    'last_value(i)', 'nth_value(i, 2)', 'bit_xor(v)', 'sum(v) filter (v > 300)', 'len(list(v))']
bad = refused = 0
for k in range(N):
    a, b = edge('preceding'), edge('following')
    if 'month' not in a + b: a = "interval '13 months' preceding"
    query = f"select i, {C(CALLS)} over ({C(['', 'partition by p '])}order by ts {C(['', 'desc '])}range between {a} and {b} {C(['', '', 'exclude current row'])}) x from '{T.name}/t.parquet'"
    try: want = dict(db.execute(query).fetchall())
    except duckdb.Error: refused += 1; continue
    p = subprocess.run([BIN, '--no-init', '--workers', C(['1', '4']), f"copy ({query}) to '{T.name}/out.parquet' (format parquet)"], capture_output=True, text=True)
    got = dict(db.execute(f"from '{T.name}/out.parquet'").fetchall()) if p.returncode == 0 else {}
    wrong = [(i, x, got.get(i)) for i, x in want.items() if i not in got or not same(x, got[i])]
    if wrong: bad += 1; print('BAD', k, query, len(wrong), wrong[:2], p.stderr[-300:] if p.returncode else '', flush=True)
print(f'{SEED}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
