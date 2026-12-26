"""large_keys.py BIN [SEED [N]]: N random groupings over a join against DuckDB, by keys of which some are past 64 bits: DECIMAL(38, 0) on
either side, in all rows or only in the last ones, UUIDs, texts and sums of those. For Context.has_large_key in pkg/exec/run.blood."""
import csv
import io
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 100
rng = random.Random(seed)
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()
KEYS = ['d.h', 'd.t', 'd.u', 'd.late', 'f.h', 'f.s', 'f.late', 'd.s', 'd.h + 1', 'f.t']
AGGS = ['count(*)', 'sum(f.i)', 'max(d.t)', 'min(f.h)', 'count(distinct f.s)', 'sum(d.h)']

for table, n in ('f', 60000), ('d', 9000):
    factor = rng.choice(['1', '10000000000000000', '100000000000000000000'])
    con.execute(f"""copy (select (hash(i + {n}) % 4000)::int k, i, i % 50 s, 'name ' || (hash(i) % 900) t, md5((i % 300)::varchar)::uuid u,
        case when i % 11 = 0 then null else (hash(i) % 700)::hugeint * {factor} end::decimal(38, 0) h,
        case when i < {n} - 3 then i % 77 else 99999999999999999999999 end::decimal(38, 0) late
        from range({n}) r(i)) to '{folder.name}/{table}.parquet' (row_group_size 5000)""")

bad = 0
for _ in range(rounds):
    keys = rng.sample(KEYS, rng.choice([1, 1, 2, 3]))
    by = ', '.join(keys)
    query = f"""select {', '.join(keys + rng.sample(AGGS, 2))} from '{folder.name}/f.parquet' f
        {rng.choice(['', 'left', 'inner'])} join '{folder.name}/d.parquet' d on f.k = d.k
        {rng.choice(['', 'where f.s < 20', 'where d.s <> 3'])} group by {f'rollup({by})' if rng.random() < .15 else by}"""
    if rng.random() < .2:
        query = f"select * from ({query}) union all select * from ({query.replace('f.s < 20', 'f.s >= 20')})"
    want = sorted(tuple('' if v is None else str(v) for v in row) for row in con.execute(query).fetchall())
    ran = subprocess.run([binary, '--no-init', '--mode', 'csv', '--workers', str(rng.choice([1, 4, 8])), query], capture_output=True, text=True)
    got = sorted(tuple('' if v == 'NULL' else v for v in row) for row in list(csv.reader(io.StringIO(ran.stdout)))[1:])
    if got != want:
        bad += 1
        print('BAD', query, len(got), 'rows for', len(want), ran.stderr[:300], flush=True)
print(f'{rounds} queries, seed {seed}, {bad} different')
sys.exit(bad > 0)
