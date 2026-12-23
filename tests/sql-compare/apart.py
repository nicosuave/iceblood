# apart.py BIN SEED N: WITH queries that are nearly a table, each read in several places, against DuckDB. Also with
# `--without apart`, which has them run once for all readers.
from place import TESTS
import csv, io, os, random, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
for t in ('t1', 't2', 't3', 't5'): db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")

FILTERS = ['g < 3', "s <> 'b'", "s in ('a', 'ab', 'zed')", 'm > 0', 'x is not null', 'id % 3 = 0', 'k between 3 and 200', '(g = 1 or m < 0)']
TOTALS = ['sum(m)', 'count(*)', 'min(id)', 'max(s)', 'count(distinct g)', 'count(x)', 'sum(m) filter (where g > 1)']


def body(names):
    """A table with some filters, its columns under their own names or swapped and worked out from others."""
    t = R.choice(names)
    cols = R.choice(['*', '*', 'id, k, g, s, m, x', 'g k, k g, id, s, m, x', 'id + 1 id, k, g, s, m, x', "id, k, coalesce(g, 0) g, s, -m m, x"])
    where = f" where {' and '.join(R.sample(FILTERS, R.randrange(1, 3)))}" if R.random() < 0.4 else ''
    q = f'select {cols} from {t}{where}'
    return q if R.random() < 0.8 else f'select * from ({q}) where {R.choice(FILTERS)}'


def reader(names):
    where = f" where {' and '.join(R.sample(FILTERS, R.randrange(1, 3)))}" if R.random() < 0.7 else ''
    return f'(select * from {R.choice(names)}{where})'


def query():
    names, withs = ['t1', 't2', 't3', 't5'], []
    own = []
    for n in ['p', 'q', 'r'][:R.randrange(1, 4)]:
        withs.append(f'{n} as ({body(names + own)})')
        own.append(n)
    a, b, c = reader(own), reader(own), reader(own)
    key = R.choice(['k', 'id', 'g, k'])
    on = ' and '.join(f'a.{x.strip()} = b.{x.strip()}' for x in key.split(','))
    way = R.randrange(8)
    if way == 0: q = f'select count(*), sum(a.id), max(b.s) from {a} a, {b} b where {on} and a.id < 90'
    elif way == 1: q = f'select a.id, a.s, b.m from {a} a left join {b} b on {on} and b.g = 1 where a.id < 50'
    elif way == 2: q = f'select id, k, s from {a} a where {R.choice(["", "not "])}exists (select 1 from {b} b where {on} and b.m > 0)'
    elif way == 3: q = 'select ' + ', '.join(f'(select {R.choice(TOTALS)} from {x})' for x in (a, b, c))
    elif way == 4: q = f'select * from (select {R.choice(TOTALS[:3])} from {a}) x(a), (select {R.choice(TOTALS[:3])} from {b}) y(b), (select {R.choice(TOTALS[:3])} from {c}) z(c)'
    elif way == 5: q = f'select g, {R.choice(TOTALS)} from {a} group by g union all select k, {R.choice(TOTALS[1:3])} from {b} where g > 1 group by k'.replace('max(s)', 'count(s)')
    elif way == 6: q = f'select id, m from {a} where m > (select avg(m) from {b}) and k in (select k from {c} where id < 100)'
    else: q = f'select a.s, count(*), sum(b.g) from {a} a, {b} b, {c} c where {on} and b.id = c.id and c.id < 200 group by a.s'
    return 'with ' + ', '.join(withs) + ' ' + q


def norm(v):
    if v is None or v in ('NULL', ''): return 'NULL'
    try: return '%.9g' % float(v)
    except (ValueError, TypeError): return str(v).lower()


ok = bad = skipped = 0
for _ in range(N):
    q = query()
    try: want = sorted([norm(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    for more in ([], ['--without', 'apart']):
        p = subprocess.run([BIN, *os.environ.get('OPTS', '').split(), *more, '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
        got = sorted([norm(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
        if p.returncode or got != want:
            bad += 1
            print('BAD', *more, q, p.stderr[-200:] if p.returncode else '', [g for g in got if g not in want][:2], [w for w in want if w not in got][:2], len(got), len(want), flush=True)
        else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bad > 0)
