# some_groups.py BIN SEED N: random `GROUP BY .. LIMIT n` and `SELECT DISTINCT .. LIMIT n` without an order. Every row must be one of
# DuckDB's groups over the whole table, none twice, and there must be as many as asked for. For pkg/engine/some_groups.blood.
# Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-some-')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
# `s` is sorted, `r` in no order, `h` mostly null, `few` has few values, `w` is far apart. 1.5 million rows, as smaller tables are grouped whole.
C.execute(f"""create table b as select i // 7 s, case when random() < .1 then null else (random() * 300000)::bigint end r, case when random() < .97 then null else i % 100000 end h, i % 50 few,
    (i % 90000) * 100000000003 w, 'text ' || (i * 7919 % 200000) t, date '1990-01-01' + (i % 70000)::int d, (i % 200000 / 4)::decimal(12, 2) p, i % 1000 / 8.0 f, i v from range(1500000) x(i)""")
C.execute(f"copy b to '{T}/b.parquet' (row_group_size 100000)")
KEYS = ['s', 'r', 'h', 'few', 'w', 't', 'd', 'p', 'f', 's + 1', "t || 'x'", 'r % 1000', "date_trunc('month', d)", 'r::varchar', 'coalesce(r, -1)']
AGGS = ['count(*)', 'sum(v)', 'max(v)', 'min(t)', 'count(r)', 'count(distinct few)', 'sum(few) filter (where v > 1000)', 'avg(v)']


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


os.mkdir(T + '/none')
bad = chosen = 0
for i in range(N):
    keys, n, o = R.sample(KEYS, R.choice([1, 1, 1, 2])), R.choice([1, 10, 10, 100, 3000]), R.choice([0, 0, 0, 5])
    where = R.choice(['', '', '', ' where v % 3 = 0', ' where few = 7', ' where s < 20000', ' where v = 77', ' where r is null'])
    if R.random() < .3: q = f"select distinct {', '.join(keys)} from b{where}"
    else:
        cols = keys + R.sample(AGGS, R.choice([1, 2]))
        q = f"select {', '.join(cols)} from b{where} group by {', '.join(keys)}" + R.choice(['', '', '', ' having count(*) > 3'])
    table = f'{T}/b.parquet'
    want = {tuple(plain(v) for v in x) for x in C.execute(q).fetchall()}
    r = subprocess.run([BIN, '--folder', T + '/none', '--stats', q.replace('from b', f"from '{table}'") + f' limit {n} offset {o}'], capture_output=True, text=True, timeout=120)
    chosen += 'groups chosen' in r.stdout + r.stderr
    got = [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x]
    wrong = [x for x in got if x not in want]
    if r.returncode or wrong or len(got) != max(min(n, len(want) - o), 0) or len(set(got)) != len(got): bad += 1; print('BAD', q, n, o, len(got), 'of', len(want), 'rows, wrong', wrong[:3], r.stderr[:300], flush=True)
print(f'{seed}: {N} queries, {chosen} with chosen groups, {bad} bad')
