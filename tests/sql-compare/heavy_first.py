"""heavy_first.py BIN SEED N [TABLES]: distinct aggregates where a few groups have the first rows and many small ones the rest, against DuckDB.

Those first rows make workers move values to the tables they share, and the rest makes them go back, see exec/given_back.blood. Prints how
many queries did that. Run it with a build of tiny.sh too, over
the tables `ab`: hundreds of thousands of groups take that seconds."""
import csv
import io
import math
import os
import random
import subprocess
import sys

import duckdb
from place import TESTS

binary, seed, count = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
tables = sys.argv[4] if sys.argv[4:] else 'abc'
rng = random.Random(seed)
con = duckdb.connect()
folder = f'{TESTS}/heavy_first'
os.makedirs(folder, exist_ok=True)
for name, rows, heavy, groups in [('a', 120_000, 12_000, 40_000), ('b', 60_000, 4_000, 25_000), ('c', 600_000, 100_000, 300_000)]:
    if os.path.exists(f'{folder}/{name}.parquet'): continue
    con.execute(f"""copy (select i, case when i < {heavy} then i % 7 else (hash(i) % {groups})::int end k, case when hash(i, 5) % 20 = 0 then null else hash(i, 6) % 3 end z,
        (hash(i, 1) % {rows // 3})::bigint n, 't' || hash(i, 2) % 50000 s, case when hash(i, 3) % 15 = 0 then null else cast(md5((hash(i, 4) % {rows // 2})::varchar) as uuid)::varchar end u
        from range({rows}) r(i)) to '{folder}/{name}.{os.getpid()}' (format parquet, row_group_size 30000)""")
    os.replace(f'{folder}/{name}.{os.getpid()}', f'{folder}/{name}.parquet')
KEYS = [['k'], ['k'], ["'g' || k"], ['k', 'z'], ['k % 100000', "'g' || k"], ['nullif(k, 3)']]
VALUES = ['count(distinct n)', 'count(distinct u)', 'count(distinct s)', 'sum(distinct n)', 'count(distinct n::hugeint * 9007199254740993 * i)', 'avg(distinct n)', 'count(distinct lower(u))',
          'count(distinct s) filter (where z = 1)', 'count(distinct u) filter (where i % 3 > 0)', 'max(distinct n)', 'count(*)', 'min(s)', 'sum(n)', 'max(u)', 'avg(i)']


def number(v):
    try: return float(v)
    except ValueError: return v


def same(a, b): return a == b or isinstance(a, float) and isinstance(b, float) and math.isclose(a, b, rel_tol=1e-9)


bad = back = 0
for _ in range(count):
    keys, values = rng.choice(KEYS), rng.sample(VALUES, rng.randint(1, 5))
    if not any('distinct' in v for v in values): values.append('count(distinct n)')
    named = ', '.join(f'{v} v{i}' for i, v in enumerate(values))
    totals = ', '.join(f'min(v{i}), max(v{i}), count(v{i})' + ('' if v[:3] == 'max' or v[:3] == 'min' else f', sum(v{i})') for i, v in enumerate(values))
    q = f"select count(*), {totals} from (select {', '.join(keys)}, {named} from '{folder}/{rng.choice(tables)}.parquet'{rng.choice(['', '', ' where i % 5 > 0'])} group by {', '.join(str(i + 1) for i in range(len(keys)))}) x"
    options = ['--no-init', '--without', rng.choice(['pairs-first', 'pairs-first,id-texts']), '--workers', rng.choice(['1', '2', '4', '9']), *rng.choice([[], [], [], ['--memory', '100']])]
    want = [number('NULL' if v is None else str(v)) for v in con.execute(q).fetchone()]
    r = subprocess.run([binary, *options, q], capture_output=True, text=True, timeout=60)
    got = [number(v) for v in list(csv.reader(io.StringIO(r.stdout)))[1]] if r.returncode == 0 else []
    if len(got) != len(want) or not all(map(same, got, want)):
        bad += 1
        print('BAD', options, q, r.stderr[-300:], [(a, b) for a, b in zip(got, want) if not same(a, b)][:3], flush=True)
    plan = subprocess.run([binary, *options, f'explain analyze {q}'], capture_output=True, text=True).stdout
    back += 'give values back' in plan
print(f'{seed}: {count - bad} equal, {bad} different, values went back in {back}')
