"""truths.py BIN SEED N: AND, OR and NOT over conditions with nulls, against DuckDB.

The same conditions are filters, parts of CASE, filters of aggregates, join conditions and plain values in turn, since the
engine skips telling false from unknown where only true matters. The tables are those of mk.py."""
import csv
import io
import random
import subprocess
import sys

import duckdb

from place import TESTS

binary, seed, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rng = random.Random(seed)
duck = duckdb.connect()
for t in ('t1', 't2', 't3', 't4', 't5'):
    duck.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")


def simple(a):
    """A condition that is often null, and never fails."""
    x, y = rng.sample(['k', 'g', 'm', 'id'], 2)
    return rng.choice([f'{a}.{x} between {rng.randrange(5)} and {rng.randrange(40)}', f'{a}.{x} < {a}.{y}', f'{a}.{x} <> {rng.randrange(9)}', f'{a}.b',
                       f"{a}.s > '{rng.choice('abm1')}'", f'{a}.{x} is null', f'{a}.{x} in (1, 2, 5, null)', f"{a}.d >= date '2024-02-01'", 'null'])


def cond(a, depth=0):
    if depth > 2 or rng.random() < .25:
        return simple(a)
    if rng.random() < .2:
        return f'not ({cond(a, depth + 1)})'
    word = rng.choice([' and ', ' or '])
    return '(' + word.join(cond(a, depth + 1) for _ in range(rng.randrange(2, 5))) + ')'


def query():
    t = rng.choice(['t1', 't2', 't3', 't4', 't5'])
    c, d = cond('a'), cond('a')
    either = rng.choice([c, d, f'({c}) and ({d})', f'({c}) or ({d})'])
    return rng.choice([
        f'select count(*), sum(a.k), count(a.m) from {t} a where {c}',
        f'select a.id, {c}, {d} from {t} a where {either}',
        f'select {c} x, {either} y, count(*) from {t} a group by 1, 2',
        f'select a.g, sum(case when {c} then a.k end), sum(case when {c} then a.m else null end), count(case when {d} then 1 else 0 end) from {t} a group by 1',
        f'select sum(a.k) filter (where {c}), count(distinct a.g) filter (where {either}), max(a.s) filter (where {d}), bool_or({c}) from {t} a',
        f'select a.id, case when {c} then a.m when {d} then a.k else -1 end, case when {either} then a.s end from {t} a',
        f'select count(*), sum(b.id) from t1 a left join t2 b on a.k = b.k and ({cond("b")}) and ({c})',
        f'select count(*), sum(a.id) from t1 a where exists (select 1 from t2 b where a.k = b.k and ({cond("b")} or {c}))',
    ])


def norm(v):
    if v is None or v in ('NULL', ''):
        return 'NULL'
    v = str(v).lower() if isinstance(v, bool) else str(v)
    try:
        return '%.9g' % float(v)
    except ValueError:
        return v


ok = bad = skipped = 0
for _ in range(count):
    q = query()
    try:
        want = sorted([norm(v) for v in row] for row in duck.execute(q).fetchall())
    except duckdb.Error:
        skipped += 1
        continue
    r = subprocess.run([binary, '--folder', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([norm(v) for v in row] for row in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1
        print('BAD', q, r.stderr[-300:], [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else:
        ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bool(bad))
