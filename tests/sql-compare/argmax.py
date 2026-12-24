"""argmax.py BIN SEED N: arg_min, arg_max and first, last and any_value in an order against DuckDB, by numbers of every size, dates, times and texts.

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


def struct():
    """A struct of two fields, or three with a constant, of which one is different in each row."""
    alone = unique()
    while alone.startswith('case'):
        alone = unique()
    fields = [alone, shared()]
    rng.shuffle(fields)
    if rng.random() < 0.3: fields.insert(rng.randrange(3), '1')
    return f"({', '.join(fields)})"


def shared():
    return rng.choice(['a.k', 'a.m', 'a.d', 'a.ts', 'a.b', 'a.k * 1.5e0', 'a.s', 'cast(a.k as decimal(38, 0)) * 100000000000000000000'])


def value():
    return rng.choice(['a.id', 'a.s', 'a.m', 'a.d', 'a.k', "a.s || '-' || a.id", 'a.k * 0.5e0', 'cast(a.id as decimal(38, 0)) * 100000000000000000000', 'a.b'])


def call():
    name = rng.choice(['arg_min', 'arg_max', 'max_by', 'min_by'])
    if rng.random() < .6:
        x, y = value(), rng.choice([unique, unique, struct])()
    else:
        y = shared()
        x = rng.choice([y, f'cast({y} as varchar)', f'case when {y} is null then 1 else 2 end'])
    keep = rng.choice(['', '', '', ' filter (where a.g = 2)', ' filter (where a.b)', ' filter (where a.id < 0)'])
    return f'{name}({x}, {y}){keep}'


def ordered():
    """The first or last value by something. Rows without it tie, so then the value depends on nothing else."""
    if rng.random() < .6:
        y = unique()
        while y.startswith('case'):
            y = unique()
        x = rng.choice([value(), value(), 'nullif(a.g, 2)', "case when a.id % 3 = 0 then a.s end"])
    else:
        y = shared()
        x = rng.choice([y, f'cast({y} as varchar)', f'case when {y} is null then 1 else 2 end', f'case when {y} is not null then 5 end'])
    keep = rng.choice(['', '', '', ' filter (where a.g = 2)', ' filter (where a.b)', ' filter (where a.id < 0)'])
    order = y + rng.choice(['', ' desc']) + rng.choice(['', '', ' nulls first', ' nulls last'])
    return f"{rng.choice(['first', 'last', 'any_value'])}({x} order by {order}){keep}"


def several():
    """Calls that all want the first few values by the same keys, the last of which no two rows share."""
    if rng.random() < .5:
        x, name = rng.choice(['a.k', 'a.id', 'a.m', 'a.g']), rng.choice(['min', 'max'])
        return ', '.join(f'cast({name}({x}, {rng.choice([1, 2, 3, 7])}) as varchar)' for _ in range(rng.randrange(1, 3)))
    order = f"{shared()}{rng.choice(['', ' desc'])}{rng.choice(['', ' nulls first', ' nulls last'])}, a.id{rng.choice(['', ' desc'])}"
    return ', '.join(f"{rng.choice(['first', 'any_value'])}({value()} order by {order})" for _ in range(rng.randrange(1, 3)))


def two():
    """The first or last value by two things that rows may share, so the value depends on nothing but them."""
    y, z = rng.choice([shared(), 'a.g', '-0e0 * a.k']), rng.choice([shared(), shared(), 'a.g', '-a.k', 'nullif(a.id, 7)'])
    while z == y:
        z = shared()
    way = [rng.choice(['', ' desc']) + rng.choice(['', '', ' nulls first', ' nulls last']) for _ in range(2)]
    x = rng.choice([z, z, y if not y.startswith('-0e0') else z, f'cast({z} as varchar)', f'case when {z} is null then 1 end'])
    keep = rng.choice(['', '', '', ' filter (where a.g = 2)', ' filter (where a.b)', ' filter (where a.id < 0)'])
    return f"{rng.choice(['first', 'last', 'any_value'])}({x} order by {y}{way[0]}, {z}{way[1]}){keep}"


def query():
    calls = ', '.join(two() for _ in range(rng.randrange(1, 3))) if rng.random() < .3 else several() if rng.random() < .3 else ', '.join(ordered() if rng.random() < .4 else call() for _ in range(rng.randrange(1, 4)))
    calls += rng.choice(['', '', ', count(*)', ', sum(a.k), max(a.s)', ', count(distinct a.k)'])
    where = rng.choice(['', '', ' where a.k > 3', ' where a.id < 0'])
    t = rng.choice(TABLES + ['(select * from t3 union all select * replace (id + 50000 as id) from t5)'])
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
    # A lone empty text is an empty line.
    got = sorted([norm(v) for v in row or ['']] for row in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1
        print('BAD', q, r.stderr[-300:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else:
        ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bool(bad))
