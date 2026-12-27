"""late_extremes.py BIN [SEED [N]]: N random groupings with arg_min, arg_max, first, last and any_value of texts against DuckDB, over one
file or three. `last` without an order is compared with DuckDB's ordered by file and row, any_value and first by the length of
what they give. The texts are long and nearly unique, with and without NULLs, the columns that decide have no ties but NULLs. For
pkg/engine/late_extremes.blood: at least a fifth of the queries must run differently with `--without late-extremes`."""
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
N = 240000
con.execute(f"""create table t as select i id, (hash(i) % 5000)::int k, (hash(i + 7) % 12)::int s, 'v' || (hash(i) % 9) c,
    'https://example.com/' || md5(i::varchar) u, case when i % 7 = 0 then null else 'title of ' || md5((i * 3)::varchar) end n,
    timestamp '2026-01-01' + to_seconds((i * 7919) % {N}) ts, case when hash(i) % 5 = 0 then null else (i * 104729) % {N} end r,
    ((i * 31) % {N})::double / 8 - 1000 d from range({N}) x(i)""")
con.execute(f"copy t to '{folder.name}/one.parquet' (row_group_size 20000)")
for part in range(3):
    con.execute(f"copy (from t where id % 3 = {part}) to '{folder.name}/part{part}.parquet' (row_group_size 9000)")

SCANNED = '/* as scanned */'


def aggregate():
    text = rng.choice(['u', 'u', 'u', 'n'])
    by = rng.choice(['ts', 'r', 'd', 'id', '-id'])
    only = rng.choice(['', '', '', " filter (where c = 'v3')", ' filter (where s < 3)', ' filter (where id < 0)', ' filter (where r is null)'])
    kind = rng.choice(['arg_min', 'arg_max', 'arg_max', 'first', 'last', 'scan'])
    if kind == 'scan':
        if rng.random() < .3:
            return f"length({rng.choice(['any_value', 'first'])}(u){only})"
        return f"last({rng.choice(['u', 'u', 'n', 'c', 'd', 'r', 'r + 1', 'length(n)'])} {SCANNED}){only}"
    if kind in ('first', 'last'):
        return f"{kind}({text} order by {'id' if by == 'r' else by}){only}"
    return f'{kind}({text}, {by}){only}'


def query():
    aggs = [aggregate() for _ in range(rng.choice([1, 1, 2, 3]))]
    aggs += rng.sample(['count(*)', 'sum(d)', 'max(ts)', 'arg_max(id, ts)', 'count(n)', "arg_max(c, id)", 'count(distinct s)', 'min(u)', 'max(length(u))'], rng.choice([0, 1, 1, 2]))
    source = rng.choice([f"'{folder.name}/one.parquet'", f"'{folder.name}/part*.parquet'"])
    where = rng.choice(['', '', ' where s <> 4', " where c in ('v1', 'v5')", ' where k < 40', ' where id > 100000', " where u like '%a%'"])
    keys = rng.choice([['k'], ['k'], ['k', 's'], ['c'], ['s', 'c'], ['k % 100'], ['r % 50']])
    by = ', '.join(keys)
    q = f"select {', '.join(f'{k} g{i}' for i, k in enumerate(keys))}, {', '.join(f'{a} a{i}' for i, a in enumerate(aggs))} from {source}{where} group by {by}"
    form = rng.randrange(8)
    if form == 0:
        return f'select g0, a0, count(*) from ({q}) group by all'
    if form == 1:
        return f'select * from ({q}) where a0 is not null and g0 is not null'
    if form == 2:
        return f"select x.*, y.s from ({q}) x join (select distinct s from '{folder.name}/one.parquet') y on x.g0::varchar = y.s::varchar"
    if form >= 6:
        return f"select {rng.choice(['', 'g0, '])}count(*), max(a0::varchar), sum(length(a0::varchar)) from ({q}){'' if form == 6 else ' where a0 is not null'} group by all"
    if form == 3:
        return f'{q} order by all limit 20'
    return q


def plain(v):
    if v is None or v in ('', 'NULL'):
        return ''
    try:
        return f'{float(v):.6g}'
    except (TypeError, ValueError):
        return str(v)


def run(text, *more):
    ran = subprocess.run([binary, '--no-init', '--mode', 'csv', '--stats', *more, text], capture_output=True, text=True)
    return sorted([plain(v) for v in row] for row in list(csv.reader(io.StringIO(ran.stdout)))[1:] if row), ran.stderr


bad = late = 0
for _ in range(rounds):
    text = query()
    want = sorted([plain(v) for v in row] for row in con.execute(text.replace(SCANNED, 'order by id' if 'one.parquet' in text.split(' group by ')[0] else 'order by id % 3, id')).fetchall())
    more = ['--workers', str(rng.choice([1, 3, 4, 8]))] + rng.choice([[], [], ['--memory', '60']])
    got, said = run(text, *more)
    late += said.count('.parquet') > run(text, *more, '--without', 'late-extremes')[1].count('.parquet')
    if got != want:
        bad += 1
        print('BAD', more, text, '\n ', len(got), got[:2], '\n ', len(want), want[:2], said[:300], flush=True)
print(f'{rounds} queries, seed {seed}, {late} read texts last, {bad} different')
sys.exit(bad > 0 or late * 5 < rounds)
