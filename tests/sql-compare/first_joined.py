# first_joined.py BIN SEED N: random `GROUP BY .. ORDER BY k LIMIT n` over joins whose key comes from a small table, some of whose
# keys have no rows, against DuckDB. For pkg/engine/first_joined.blood. Fails too when hardly any query takes that way.
# Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-first-')
os.mkdir(T + '/none')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
# `late` only has the last keys of `d`, `r` is null at times. 2.5 million rows, as fewer are grouped whole.
C.execute("""create table b as select case when random() < .1 then null else (random() * 30000)::int end r, 25000 + i % 5000 late, i % 40 few, i v, (i % 1000 / 4)::decimal(12, 2) p
    from range(2500000) x(i)""")
# Keys of all kinds: unique, repeated, null at times, of few values.
C.execute("""create table d as select i::int id, 'name ' || (i * 7919 % 9000) n, case when i % 11 = 0 then null else 'x' || (i % 4000) end m, date '2001-01-01' + (i % 3000)::int dt, (i % 5000)::decimal(9, 2) dec,
    (i % 2500) / 8.0 f, i % 7 one, i % 40 few, case when i % 5 = 0 then null else i % 6000 end k from range(30000) x(i)""")
C.execute("create table e as select i few, 'e' || (i % 9) en from range(30) x(i)")
for t in 'bde': C.execute(f"copy {t} to '{T}/{t}.parquet' (row_group_size 100000)")
JOINS = ['b join d on b.r = d.id', 'd join b on b.r = d.id', 'b join d on b.late = d.id', 'b join d on b.r = d.id join e on b.few = e.few', 'b join d on b.r = d.id left join e on d.few = e.few', 'd left join b on b.r = d.id',
         'b left join d on b.r = d.id', 'b right join d on b.r = d.id', 'b full join d on b.r = d.id', 'b join d on b.r = d.id and b.v % 5 > d.one', 'b join d on b.r = d.id semi join e on b.few = e.few', 'b join d on b.late = d.id anti join e on d.few = e.few']
KEYS = ['d.id', 'n', 'm', 'dt', 'dec', 'f', 'k', 'd.id', 'n', 'k', 'd.id + 1']
MORE = ['one', 'b.few', 'd.few', 'm', 'k']
AGGS = ['count(*)', 'sum(v)', 'max(v)', 'min(n)', 'sum(p)', 'count(distinct b.few)', 'max(dt)', 'sum(v) filter (where b.few > 20)', 'count(b.r)']
WHERE = ['one = 3', 'd.id > 20000', "n > 'name 5'", 'b.few < 12', 'v % 3 = 0', 'm is not null', 'v < 40', 'k is null', "dt < date '2004-01-01'"]


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


def run(*words):
    p = subprocess.run([BIN, '--folder', T + '/none', '--stats', *words], capture_output=True, text=True, timeout=120)
    return p, [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout.split('time_us')[0])))[1:] if x]


bad = early = few = 0
for i in range(N):
    key, more = R.choice(KEYS), R.sample(MORE, R.choice([0, 0, 1, 2]))
    keys = [key] + [m for m in more if m != key]
    source = R.choice(JOINS[:6] + JOINS)
    where = [w for w in WHERE if R.random() < .05]
    order = [f'{k}{R.choice(["", "", " desc"])}{R.choice(["", "", "", "", "", " nulls first", " nulls last"])}' for k in keys]
    q = f"select {', '.join(keys + R.sample(AGGS, R.choice([1, 2])))} from {source}{' where ' + ' and '.join(where) if where else ''} group by {', '.join(R.sample(keys, len(keys)))}"
    q += R.choice([''] * 9 + [' having count(*) > 30']) + f" order by {', '.join(order)} limit {R.choice([1, 3, 10, 10, 40])}{R.choice(['', '', ' offset 5'])}"
    if R.random() < .15: q = q.replace(source, 'j').replace('b.few', 'bf').replace('d.few', 'df').replace('d.id', 'id').replace('b.r', 'r'); q = f'with j as (select b.few bf, d.few df, id, r, n, m, dt, dec, f, one, k, v, p from {source}) {q}'
    want = [tuple(plain(v) for v in x) for x in C.execute(q).fetchall()]
    p, got = run(re.sub(r'\b(from|join) ([bde])\b', lambda m: f"{m[1]} '{T}/{m[2]}.parquet' {m[2]}", q))
    said = p.stdout + p.stderr
    early += 'groups of the first' in said
    few += 'groups, too few' in said
    if p.returncode or got != want: bad += 1; print('BAD', q, got[:4], want[:4], p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {early} by their first keys, {few} with too few of them, {bad} bad')
sys.exit(bad > 0 or early < N / 8 or (N >= 100 and few == 0))
