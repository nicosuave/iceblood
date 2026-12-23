"""anymatch.py ICEBLOOD SEED COUNT: groups with two or three left joins, of which a filter asks that one found a match.

Compares with DuckDB. Build with tiny.sh, or the tables are too small for rows to be looked up before they are grouped."""
import csv, io, os, random, subprocess, sys

import duckdb

from place import TESTS

B, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
c = duckdb.connect()
T = ['t1', 't2', 't3', 't5']
for t in T:
    c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
KEYS = ['id', 'k', 'g', 's', 'd']


def grouped(keys, name):
    aggs = R.sample(['sum(q.id)', 'count(*)', 'min(q.m)', 'max(q.k)', 'count(q.s)'], 2)
    inner = f"from {R.choice(T)} q"
    if R.random() < .3:
        inner += f" {R.choice(['join', 'left join'])} {R.choice(T)} p on q.{R.choice(['id', 'k'])} = p.id"
    if R.random() < .4:
        inner += R.choice([' where q.g < 3', ' where q.k > 4', " where q.s like 'a%'", ' where q.id % 5 = 1'])
    ks = ', '.join(f'q.{k} as {k}' for k in keys)
    return f"(select {ks}, {aggs[0]} as v, {aggs[1]} as w {inner} group by {', '.join('q.' + k for k in keys)}) {name}"


def wants(name):
    v = f'{name}.{R.choice("vw")}'
    return R.choice([f'coalesce({v}, 0) > 0', f'{name}.v is not null', f'{v} > 3', f'coalesce({v}, 0) <> 0', f'not ({v} is null)',
                     f'coalesce({v}, 1) > 0', f'({v} > 1 and a.w > 1)', f'{name}.w + a.w > 2'])


def gen():
    keys = R.sample(KEYS, R.choice([1, 2, 2, 3]))
    names = 'bcd'[:R.choice([1, 2, 2, 2, 3])]
    q = f'select a.*, {", ".join(f"{n}.v, {n}.w" for n in names)} from {grouped(keys, "a")}'
    for n in names:
        used = keys if R.random() < .7 else R.sample(keys, R.randrange(1, len(keys) + 1))
        right = grouped(keys, n) if R.random() < .7 else f"(select {', '.join(keys)}, id as v, k as w from {R.choice(T)} where id % 7 = {R.randrange(7)}) {n}"
        on = [f'{n}.{k} = a.{k}' for k in used]
        if R.random() < .2:
            on.append(R.choice([f'{n}.v > a.w', f'{n}.w > 2', 'a.w > 1']))
        q += f' left join {right} on {" and ".join(on)}'
    some = names if R.random() < .8 else names[:1]
    if len(some) == 2 and R.random() < .3:
        q += f' where coalesce({some[0]}.w, 0) + coalesce({some[1]}.w, 0) > 0'
    else:
        q += ' where (' + ' or '.join(wants(n) for n in some) + ')'
    return q + R.choice(['', '', ' and a.w > 1', ' and a.v is not null'])


def norm(v):
    if v is None or v == 'NULL' or v == '':
        return 'NULL'
    try:
        return '%.9g' % float(v)
    except (ValueError, TypeError):
        return str(v)


ok = bad = empty = 0
for _ in range(N):
    q = gen()
    if c.execute(f'select count(*) from ({q}) z').fetchone()[0] > 200000:
        continue
    want = sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    r = subprocess.run([B, *os.environ.get('OPTS', '').split(), '--warehouse', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1
        print('BAD', q, r.stderr[-300:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else:
        ok += 1
        empty += not want
print(seed, 'ok', ok, 'bad', bad, 'without rows', empty)
sys.exit(bool(bad))
