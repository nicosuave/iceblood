# leading_keys.py BIN SEED N: random `GROUP BY .. ORDER BY k LIMIT n` over joins whose key comes from the big table or is joined
# to a column of it, against DuckDB. For pkg/engine/first_groups.blood and pkg/exec/top_key.blood. The first keys often have no
# rows after the join, which must not count for the bound. Fails too when hardly any query takes that way. Needs duckdb.
import csv, io, os, random, re, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-leading-')
os.mkdir(T + '/none')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
# Keys in the order of the rows, against it, clustered and scattered, with nulls and without; texts with and without repeats.
C.execute("""create table b as select i v, i // 7 up, 300000 - i // 4 down, (random() * 50000)::int r, case when random() < .02 then null else (random() * 20000)::int end rn, (i % 40)::int few,
    'k' || lpad((i // 9)::varchar, 6, '0') tu, 'long enough a text to be stored apart ' || (random() * 9000)::int tr, case when i % 13 = 0 then null else 't' || (i * 7919 % 30011) end tn, case when i < 150000 then 'same' else 'z' || i end ts,
    date '2001-01-01' + (random() * 3000)::int d, timestamp '2020-01-01' + interval (i) minute m, (random() * 90000)::int / 8.0 f, (random() * 40000)::decimal(9, 2) p, (random() * 40000)::decimal(30, 2) w, i % 3 = 0 o
    from range(400000) x(i)""")
# Of `r` only every other value from 20000 on, of `up` some, `n` repeats, `k` is null at times.
C.execute("""create table d as select 20000 + i * 2 id, i % 7 one, i * 11 up, 'k' || lpad((i * 5)::varchar, 6, '0') tu, case when i % 5 = 0 then null else i % 3000 * 7 end k, 'n' || (i % 900) n, date '2003-01-01' + i::int d
    from range(9000) x(i)""")
C.execute("create table e as select (i + 3)::int few, 'e' || (i % 9) en from range(20) x(i)")
for t in 'bde': C.execute(f"copy {t} to '{T}/{t}.parquet' (row_group_size {20480 if t == 'b' else 100000})")
JOINS = ['b join d on b.r = d.id', 'd join b on b.r = d.id', 'b join d on b.up = d.up', 'b join d on b.tu = d.tu', 'b join d on b.rn = d.k', 'b left join d on b.r = d.id', 'b left join d on b.rn = d.k and b.v % 5 > d.one',
         'b semi join d on b.r = d.id', 'b anti join d on b.r = d.id', 'b anti join d on b.rn = d.k', 'b join d on b.r = d.id join e on b.few = e.few', 'b left join e on b.few = e.few left join d on b.r = d.id', 'b right join d on b.r = d.id',
         'b full join d on b.r = d.id', 'd left join b on b.r = d.id', 'b join d on b.r = d.id and b.v % 5 > d.one', 'b join d on b.d = d.d', 'b join d on b.r = d.id semi join e on b.few = e.few', 'b join d on b.rn is not distinct from d.k', 'b']
KEYS = ['up', 'down', 'r', 'rn', 'tu', 'tr', 'tn', 'ts', 'd', 'm', 'f', 'p', 'w', 'o', 'rn', 'tn']
FROM_D = ['d.id', 'd.up', 'd.tu', 'd.k', 'n', 'd.d']
AGGS = ['count(*)', 'sum(v)', 'max(v)', 'min(tr)', 'sum(p)', 'count(distinct b.few)', 'max(m)', 'sum(v) filter (where b.few > 20)', 'count(rn)', 'arg_max(r, v)', 'arg_min(tn, v)', 'sum(w)', 'median(v)', 'min(f)', "string_agg(tu, ',' order by v)"]
WHERE = ['b.few < 12', 'v % 3 = 0', 'tn is not null', 'r > 30000', "b.d > date '2004-01-01'", 'rn is null', 'v < 40', 'o', 'v > 200000', "tr like '%7%'"]
OUTER = ['one = 3', 'one is null', "n < 'n5'"]


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v.lower() if v in ('True', 'False') else v


def run(*words):
    p = subprocess.run([BIN, '--folder', T + '/none', '--stats', *words], capture_output=True, text=True, timeout=120)
    return p, [tuple(plain(v) for v in x) for x in list(csv.reader(io.StringIO(p.stdout.split('time_us')[0])))[1:] if x]


bad = bound = 0
for i in range(N):
    source = R.choice(JOINS)
    there = re.search(r'(^|[^i] )(join )?d\b', source) and 'semi join d' not in source and 'anti join d' not in source
    key = R.choice(FROM_D) if there and R.random() < .25 else 'b.' + R.choice(KEYS)
    more = R.sample(['b.few', 'o', 'tn', 'b.rn'] + (['one', 'n'] if there else []), R.choice([0, 0, 1, 2]))
    keys = [key] + [m for m in more if m.split('.')[-1] != key.split('.')[-1]]
    where = [w for w in WHERE if R.random() < .07] + ([w for w in OUTER if R.random() < .06] if there else [])
    order = [f'{k}{R.choice(["", " desc"])}{R.choice(["", "", " nulls first", " nulls last"])}' for k in keys]
    aggs = R.sample(AGGS, R.choice([0, 1, 1, 2, 3]))
    q = f"select {', '.join(keys + aggs)} from {source}{' where ' + ' and '.join(where) if where else ''} group by {', '.join(R.sample(keys, len(keys)))}"
    q += R.choice([''] * 9 + [' having count(*) > 9']) + f" order by {', '.join(order)} limit {R.choice([1, 1, 3, 10, 10, 40, 1000, 3000])}{R.choice(['', '', '', ' offset 5'])}"
    for c in ('v', 'r', 'm', 'p', 'w', 'o', 'f', 'tr', 'tn', 'rn', 'tu'): q = re.sub(rf"(?<![.\w'])\b{c}\b(?!['(.])", 'b.' + c, q)
    want = [tuple(plain(v) for v in x) for x in C.execute(q).fetchall()]
    sql = re.sub(r'\b(from|join) ([bde])\b(?!\.)', lambda m: f"{m[1]} '{T}/{m[2]}.parquet' {m[2]}", q)
    p, got = run('--workers', str(R.choice([1, 2, 4])), sql)
    bound += 'running bound' in p.stdout + p.stderr
    if p.returncode or got != want: bad += 1; print('BAD', q, len(got), len(want), [x for x in zip(got, want) if x[0] != x[1]][:2], p.stderr[-300:], flush=True)
print(f'{seed}: {N} queries, {bound} with a running bound, {bad} bad')
sys.exit(bad > 0 or bound < N / 5)
