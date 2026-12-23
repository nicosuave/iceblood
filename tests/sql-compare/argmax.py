"""argmax.py BIN SEED N: arg_min and arg_max against DuckDB, by numbers of every size, dates, times and texts.

Where several rows tie, either engine may take any of them. So what is asked for either depends on nothing but what it goes
by, or goes by something that no two rows share. The tables are those of mk.py."""
import csv
import io
import random
import re
import subprocess
import sys

import duckdb

from place import TESTS

binary, seed, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rng = random.Random(seed)
duck = duckdb.connect()
TABLES = ['t1', 't2', 't3', 't4', 't5']
for t in TABLES:
    duck.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")


def unique():
    """Something different in each row, but for nulls."""
    x = f'(a.id * {rng.choice([1, -1, 7919])}) % 1000003'
    return rng.choice([x, f'cast({x} as double) / 7', f'cast({x} as decimal(12, 2))', f"date '2000-01-01' + cast(({x}) % 100000 as int)",
                       f'cast({x} as decimal(38, 0)) * 100000000000000000000', f"cast({x} as varchar)", f'case when a.g > 1 then {x} end'])


def shared():
    return rng.choice(['a.k', 'a.m', 'a.d', 'a.ts', 'a.b', 'a.k * 1.5e0', 'a.s', 'cast(a.k as decimal(38, 0)) * 100000000000000000000'])


def value():
    return rng.choice(['a.id', 'a.s', 'a.m', 'a.d', 'a.k', "a.s || '-' || a.id", 'a.k * 0.5e0', 'cast(a.id as decimal(38, 0)) * 100000000000000000000', 'a.b'])


def call():
    name = rng.choice(['arg_min', 'arg_max', 'max_by', 'min_by'])
    if rng.random() < .6:
        x, y = value(), unique()
    else:
        y = shared()
        x = rng.choice([y, f'cast({y} as varchar)', f'case when {y} is null then 1 else 2 end'])
    keep = rng.choice(['', '', '', ' filter (where a.g = 2)', ' filter (where a.b)', ' filter (where a.id < 0)'])
    return f'{name}({x}, {y}){keep}'


def query():
    calls = ', '.join(call() for _ in range(rng.randrange(1, 4)))
    calls += rng.choice(['', ', count(*)', ', sum(a.k), max(a.s)', ', count(distinct a.k)'])
    where = rng.choice(['', '', ' where a.k > 3', ' where a.id < 0'])
    t = rng.choice(TABLES)
    keys = rng.choice(['', '', 'a.g', 'a.k', 'a.s', 'a.id % 1000', 'a.g, a.b', 'a.id'])
    if not keys:
        return f'select {calls} from {t} a{where}'
    if ',' in keys and rng.random() < .5:
        return f'select {keys}, {calls} from {t} a{where} group by rollup({keys})'
    return f'select {keys}, {calls} from {t} a{where} group by {keys}'


def norm(v):
    if v is None or v in ('NULL', ''):
        return 'NULL'
    v = str(v).lower() if isinstance(v, bool) else str(v)
    try:
        return '%.9g' % float(v)
    except ValueError:
        return re.sub(r'(:\d\d\.\d*?)0+$', r'\1', v)


ok = bad = skipped = 0
for _ in range(count):
    q = query()
    try:
        want = sorted([norm(v) for v in row] for row in duck.execute(q).fetchall())
    except duckdb.Error:
        skipped += 1
        continue
    r = subprocess.run([binary, *(['--memory', '1'] if rng.random() < .2 else []), '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([norm(v) for v in row] for row in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1
        print('BAD', q, r.stderr[-300:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else:
        ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bool(bad))
