# early_values.py BIN SEED N: random joins of up to four tables, some of them outer, with sums, filters, groups and plain columns that
# compute from several of their columns: decimals of up to 38 digits, doubles and integers, with nulls. Checked against DuckDB with
# and without `--without early-values`, and some with 4 MB of memory. For pkg/engine/early_values.blood. Needs duckdb.
import collections, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-early-')
C = duckdb.connect()
C.execute(f"""copy (select i id, i * 7 % 6000 o, i * 11 % 300 p, i * 13 % 90 s, case when i % 9 > 0 then (i * 31 % 90000 / 100)::decimal(15, 2) end price, (i % 11 / 100)::decimal(15, 2) disc,
    (i * 37 % 50)::decimal(9, 1) qty, i % 1000 / 8.0::double x, (i * 12345678901)::decimal(38, 0) big, i % 100 n from range(40000) r(i)) to '{T}/l.parquet' (row_group_size 8192)""")
C.execute(f"copy (select i oid, i % 700 c, i % 5 kind, (i % 60 / 10)::decimal(5, 1) fee, i % 16 / 4.0::double w from range(6000) r(i)) to '{T}/o.parquet'")
C.execute(f"copy (select i % 300 pp, i * 7 % 90 ps, case when i % 7 > 0 then (i % 1000 / 100)::decimal(15, 2) end cost, i * 1.0::double y from range(5000) r(i) where i % 3 > 0) to '{T}/q.parquet'")
C.execute(f"copy (select i sid, i % 6 nat, 'n' || i % 4 name, (i % 9)::decimal(3, 0) rate from range(80) r(i)) to '{T}/s.parquet'")
TABLES = dict(o=('o', 'l.o = o.oid', ['o.fee'], ['o.w'], ['o.kind', 'o.c % 9'], ['o.kind < 3', 'o.c < 200']),
              q=('q', 'l.p = q.pp and l.s = q.ps', ['q.cost'], ['q.y'], ['q.ps % 4'], ['q.pp < 60', 'q.cost > 3']),
              s=('s', 'l.s = s.sid', ['s.rate'], [], ['s.name', 's.nat'], ["s.name = 'n1'", 's.nat <> 2']))


def query():
    use = R.sample(list(TABLES), R.randint(1, 3))
    decimals, doubles, groups, where = ['l.price', 'l.disc', 'l.qty', 'l.price', 'l.disc'], ['l.x'], ['l.n % 3', 'l.s % 5'], ['l.n < 60', 'l.qty > 10']
    f = 'l'
    for k in use:
        name, on, d, x, g, w = TABLES[k]
        f += f" {R.choice(['join', 'join', 'join', 'join', 'left join'])} {name} on {on}"
        decimals += d; doubles += x; groups += g; where += w

    def value(depth=2):
        some = R.choice([decimals, decimals, decimals, doubles, ['l.n', 'l.s', 'l.id']])
        if R.random() < .08: some = decimals + ['l.big']
        def one(k):
            if k == 0 or R.random() < .2: return R.choice(some)
            if R.random() < .3: return f'(1 - {one(k - 1)})'
            return f"({one(k - 1)} {R.choice('*+-*')} {one(k - 1)})"
        return one(depth)

    def agg():
        v = value()
        if R.random() < .15: v = f"case when {R.choice(where)} then {v} else 0 end"
        a = R.choice(['sum({})', 'sum({})', 'sum({})', 'min({})', 'max({})', 'count({})', 'avg({})', 'sum(coalesce({}, 1))']).format(v)
        return a + (f' filter ({R.choice(where)})' if R.random() < .12 else '')

    w = ' where ' + ' and '.join(R.sample(where, R.randint(1, 2))) if R.random() < .7 else ''
    if R.random() < .15: return f"select l.id, {value()} v, {R.choice(decimals)} d from {f}{w}"
    shown = ', '.join(f'{agg()} v{i}' for i in range(R.choice([1, 1, 2, 3])))
    g = R.choice(groups)
    if R.random() < .3: return f"select g, sum(a) v, count(*) n from (select {g} g, {value()} a from {f}{w}) z group by g"
    return f"select {g} g, {shown} from {f}{w} group by 1" if R.random() < .85 else f"select {shown} from {f}{w}"


def files(q):
    for t in 'loqs': q = q.replace(f'from {t} ', f"from '{T}/{t}.parquet' {t} ").replace(f'join {t} ', f"join '{T}/{t}.parquet' {t} ")
    return q


show = lambda v: format(float(v) + 0.0, '.9g') if isinstance(v, (int, float)) or hasattr(v, 'as_tuple') else v
count = lambda rows: collections.Counter(tuple(map(show, x)) for x in rows)
os.mkdir(T + '/none')
bad, used, skipped = 0, 0, 0
try:
    for i in range(N):
        q = files(query() + ' ')
        try: want = C.execute(q).fetchall()
        except duckdb.Error: skipped += 1; continue
        plans = [subprocess.run([BIN, '--folder', T + '/none', *more, 'explain analyze ' + q], capture_output=True, text=True).stdout for more in ([], ['--without', 'early-values'])]
        used += [[l.split()[:3] for l in p.split('\n') if l.strip().startswith('compute')] for p in plans][0] != [[l.split()[:3] for l in p.split('\n') if l.strip().startswith('compute')] for p in plans][1]
        for more in [], ['--without', 'early-values'], ['--memory', '4']:
            if more == ['--memory', '4'] and i % 5: continue
            out = f'{T}/out.parquet'
            r = subprocess.run([BIN, '--folder', T + '/none', *more, f"copy ({q}) to '{out}' (format parquet)"], capture_output=True, text=True, timeout=120)
            got = None if r.returncode else C.execute(f"select * from '{out}'").fetchall()
            if got is None or count(got) != count(want):
                bad += 1
                print('BAD', more, q.replace(T, ''), '\n   ', (r.stderr[:200] if got is None else (list((count(got) - count(want)).items())[:2], list((count(want) - count(got)).items())[:2])))
finally: shutil.rmtree(T)
print(f'{N} queries, {used} with another plan, {skipped} that DuckDB refuses, {bad} bad')
sys.exit(bad > 0)
