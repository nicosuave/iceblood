"""wide_first_rows.py BIN [SEED [N]]: N random `ORDER BY .. LIMIT` of 1,025 to 60,000 rows with texts, lists and structs beside the
keys, against DuckDB, over one file, three, or below a join, with filters, computed keys, NULLs, ties and offsets, a part under
a memory limit. For `repays_winners` in pkg/engine/winners.blood: at least a third of the queries must read rows twice."""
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
con.execute(f"""create table t as select i id, (hash(i) % 5000)::int k, 'v' || (hash(i) % 9) c, 'https://example.com/' || md5(i::varchar) u,
    case when i % 7 = 0 then null else '{{"title": "' || md5((i * 3)::varchar) || '", "n": ' || i % 50 || '}}' end j,
    timestamp '2026-01-01' + to_seconds((i * 7919) % {N} // 3) ts, case when hash(i) % 5 = 0 then null else (i * 104729) % {N} end r,
    (hash(i, 1) % 10000)::decimal(10, 2) / 4 p, case when i % 11 > 0 then [i % 13, i % 5, null][:i % 4] end l,
    {{'a': i % 100, 'b': 'x' || i % 1000}} o from range({N}) x(i)""")
con.execute(f"copy t to '{folder.name}/one.parquet' (row_group_size 20000)")
for part in range(3):
    con.execute(f"copy (from t where id % 3 = {part}) to '{folder.name}/part{part}.parquet' (row_group_size 9000)")
con.execute(f"copy (select i::int k, 'name ' || i || ' ' || md5(i::varchar) n, i % 20 g from range(4900) x(i)) to '{folder.name}/keys.parquet'")

COLUMNS = ['k', 'c', 'u', 'u', 'j', 'j', 'ts', 'r', 'p', 'l', 'o']
KEYS = ['ts', 'r', 'p', 'c', 'k', 'u', 'p * r', 'lower(u)', 'length(j)', 'k % 100', 'r / 7', 'coalesce(r, k)']


def query():
    source = rng.choice([f"'{folder.name}/one.parquet'", f"'{folder.name}/part*.parquet'"])
    columns = list(dict.fromkeys(rng.sample(COLUMNS, rng.randrange(1, 6))))
    keys = [k + rng.choice(['', ' desc']) + rng.choice(['', ' nulls first', ' nulls last']) for k in rng.sample(KEYS, rng.choice([1, 1, 2]))]
    where = rng.choice(['', '', '', 'where p > 300', 'where c <> \'v3\'', "where u like '%a%'", 'where r is not null', 'where id < 100', 'where l is not null'])
    limit = f"limit {rng.choice([1025, 1500, 5000, 20000, 60000])}" + rng.choice(['', '', ' offset 10', ' offset 30000'])
    if rng.random() < .3:
        kind = rng.choice(['join', 'left join'])
        source = f"{source} t {kind} '{folder.name}/keys.parquet' x using (k)"
        columns += rng.choice([['n'], ['g'], ['n', 'g']])
    if 'l' in columns and rng.random() < .3:
        columns[columns.index('l')] = 'len(l) ll'
    return f"select id, {', '.join(columns)} from {source} {where} order by {', '.join(keys)}, id {limit}"


def run(q, *options):
    p = subprocess.run([binary, '--no-init', '--mode', 'csv', *options, q], capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


bad = twice = 0
for _ in range(rounds):
    q = query()
    out = f'{folder.name}/want.csv'
    names = [d[0] for d in con.execute(f'describe {q}').fetchall()]
    want = con.execute(f"select {', '.join(f'{n}::varchar' for n in names)} from ({q})").fetchall()
    options = rng.choice([[], [], ['--memory', '300'], ['--workers', '1']])
    shown = f"select {', '.join(f'{n}::varchar {n}' for n in names)} from ({q})"
    code, text, error = run(shown, '--stats', *options)
    twice += error.count('scan ') > 1 + (' join ' in q)
    got = [tuple(v if v not in ('', 'NULL') else None for v in row) for row in csv.reader(io.StringIO(text))][1:]
    want = [tuple(v if v not in ('', 'NULL') else None for v in row) for row in want]
    if code or got != want:
        bad += 1
        print('BAD', options, q, error[:300] if code else '', len(got), len(want), [p for p in zip(got, want) if p[0] != p[1]][:1], flush=True)
print(f'seed {seed}: {rounds} queries, {bad} bad, {twice} read rows twice')
sys.exit(bool(bad) or twice * 3 < rounds)
