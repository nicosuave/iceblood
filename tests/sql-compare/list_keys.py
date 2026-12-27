"""list_keys.py BIN [SEED [N]]: N random queries against DuckDB with lists as keys of groupings, joins and set operations and in
count(DISTINCT): lists of numbers, of structs of numbers, dates, long decimals, texts and lists, with and without NULLs. For
`push_numbers_of` in pkg/exec/slots.blood."""
import csv
import io
import os
import random
import subprocess
import sys
import tempfile

import duckdb

binary = os.path.abspath(sys.argv[1])
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
rng = random.Random(seed)
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()
con.execute('create macro h(i, x, n) as (hash(i * 1000 + x) % n)::bigint')
LISTS = {
    'a': 'h(i, x, 5)::int',
    'b': "{'k': h(i, x, 6)::int, 'v': h(i, x + 50, 3)}",
    'c': "{'k': h(i, x, 4)::double / 2, 'v': case when h(i, x, 5) > 0 then h(i, x + 50, 3) end}",
    'e': 'h(i, x, 4)::decimal(30, 2)',
    'f': "date '2024-01-01' + h(i, x, 4)::int",
    'm': '[h(i, x, 3)::int]',
    't': "'x' || h(i, x, 3)",
    'u': "{'k': h(i, x, 3)::smallint, 's': 'y' || h(i, x + 50, 2)}",
    'z': 'case when h(i, x, 4) > 0 then h(i, x, 7) end',
}
made = ', '.join(f"case when h(i, 90, 9) > 0 or '{name}' in ('a', 'b') then list_transform(range(h(i, 91, 4)), lambda x: {value}) end {name}" for name, value in LISTS.items())
con.execute(f"copy (select i id, i % 7 g, {made} from range(60000) r(i)) to '{folder.name}/t.parquet' (row_group_size 9000)")
table = f"'{folder.name}/t.parquet'"


def query():
    c = rng.choice(list(LISTS))
    where = rng.choice(['', 'where id % 3 = 0', 'where g <> 2'])
    e = rng.choice([c, c, f'{c}[1:2]', f'list_reverse({c})'])
    return rng.choice([
        f'select count(distinct {e}), count(*) from {table} {where}',
        f'select g, count(distinct {e}) from {table} {where} group by g order by g',
        f'select count(*), sum(n), max(n) from (select {e} x, count(*) n from {table} {where} group by 1)',
        f'select count(*) from (select {e} x from {table} {where} intersect select {c} from {table} where id % 5 = 0)',
        f'select count(*) from (select {e} x from {table} {where} except select {c} from {table} where id % 5 = 0 and g = 1)',
        f'select {e}::varchar x, count(*) n from {table} {where} group by {e} order by n desc, x limit 20',
        f'select count(*) from {table} a join (select distinct {c} x from {table} where id % 50 = 0) b on a.{c} = b.x'])


bad = 0
for _ in range(rounds):
    q = query()
    want = [['' if v is None else str(v) for v in row] for row in con.execute(q).fetchall()]
    p = subprocess.run([binary, '--no-init', '--mode', 'csv', q], capture_output=True, text=True)
    got = [['' if v == 'NULL' else v for v in row] for row in csv.reader(io.StringIO(p.stdout))][1:]
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, got[:3], want[:3], p.stderr[:200], flush=True)
print(f'seed {seed}: {rounds} queries, {bad} bad')
sys.exit(bool(bad))
