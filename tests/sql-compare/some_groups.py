# some_groups.py BIN SEED N: random `GROUP BY .. LIMIT n` and `SELECT DISTINCT .. LIMIT n` without an order,
# over one table or joins with small ones. Every row must be one of DuckDB's groups over all rows, none twice, and there must be as many as asked for. For pkg/engine/some_groups.blood.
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
# Small tables to join: `c` has two rows for some keys and none for others.
C.execute("create table c as select i % 40 few, i % 1000 / 8.0 f, 'name ' || i % 25 n, i z from range(60) x(i)")
C.execute(f"copy c to '{T}/c.parquet'")
C.execute("create table e as select i * 3 r, 'e' || i % 700 en from range(40000) x(i)")
C.execute(f"copy e to '{T}/e.parquet'")
JOINS = [(' join c on b.few = c.few', ['n', 'z', 'b.few']), (' left join c on b.few = c.few and z > 20', ['n', 'coalesce(n, t)']), (' join e on b.r = e.r', ['en', 'b.r']), (' left join e on b.r = e.r', ['en', 'b.r']),
         (' join c on b.few = c.few left join e on e.r = b.r', ['n', 'en']), (' semi join e on b.r = e.r', []), (' anti join c on b.few = c.few', []), (' right join c on b.few = c.few', ['n', 'b.few'])]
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
    join, more = R.choice(JOINS) if R.random() < .5 else ('', [])
    if join:
        keys = [re.sub(r'\b(r|few|f)\b(?!\()', r'b.\1', k) for k in keys]
        if more: keys = R.sample(more, 1) + (keys[:1] if R.random() < .7 else [])
        keys = list(dict.fromkeys(keys))
        where = where.replace('few', 'b.few').replace('where r', 'where b.r')
    if R.random() < .3: q = f"select distinct {', '.join(keys)} from b{join}{where}"
    else:
        cols = keys + [re.sub(r'\b(r|few)\b', r'b.\1', a) if join else a for a in R.sample(AGGS, R.choice([1, 2]))]
        q = f"select {', '.join(cols)} from b{join}{where} group by {', '.join(keys)}" + R.choice(['', '', '', ' having count(*) > 3'])
    table = f'{T}/b.parquet'
    want = {tuple(plain(v) for v in x) for x in C.execute(q).fetchall()}
    r = subprocess.run([BIN, '--folder', T + '/none', '--stats', re.sub(r'\bjoin (c|e)\b', lambda m: f"join '{T}/{m[1]}.parquet' {m[1]}", q.replace('from b', f"from '{table}' b")) + f' limit {n} offset {o}'], capture_output=True, text=True, timeout=120)
    chosen += 'groups chosen' in r.stdout + r.stderr
    got = [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(r.stdout.split('time_us')[0])))[1:] if x]
    wrong = [x for x in got if x not in want]
    if r.returncode or wrong or len(got) != max(min(n, len(want) - o), 0) or len(set(got)) != len(got): bad += 1; print('BAD', q, n, o, len(got), 'of', len(want), 'rows, wrong', wrong[:3], r.stderr[:300], flush=True)
print(f'{seed}: {N} queries, {chosen} with chosen groups, {bad} bad')
