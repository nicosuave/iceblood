"""hashed_joins.py BIN [SEED [N [KEYS]]]: N random joins against DuckDB whose keys only a hash table can hold: sparse numbers of 64 bits, DECIMAL(38, 0),
doubles, UUIDs, UUIDs and other ids as text, and two of these, with NULLs, repeated keys and conditions beside the key. The build sides are large
enough for every worker to help (exec/hash_build.blood). KEYS such as `u,d` are the only ones joined on then."""
import csv
import io
import random
import subprocess
import sys
import tempfile

import duckdb

binary = sys.argv[1]
seed = int(sys.argv[2]) if len(sys.argv) > 2 else 1
rounds = int(sys.argv[3]) if len(sys.argv) > 3 else 60
rng = random.Random(seed)
folder = tempfile.TemporaryDirectory()
con = duckdb.connect()
KEYS = ['b', 'd', 'x', 'u', 'ut', 'odd', 'h16', 'hex', 's', 'k']
JOINED = sys.argv[4].split(',') if len(sys.argv) > 4 else KEYS

keys = rng.choice([500, 40000, 90000, 300000])
for table, n, less in ('f', 150000, 0), ('g', rng.choice([90000, 200000]), rng.choice([0, 1000])):
    v = f"(hash(i + {less}) % {keys})::bigint"
    con.execute(f"""copy (select i, v k, i % 50 s50,
        case when i % 97 = 0 then null else hash(v)::ubigint::hugeint::decimal(38, 0)::hugeint % 9000000000000000000 end::bigint b,
        case when i % 89 = 0 then null else (hash(v)::hugeint * 1000000007 - 90000000000000000000000000) * (case when v % 2 = 0 then 1 else -1 end) end::decimal(38, 0) d,
        (v * 1.37 + 0.001)::double x,
        case when i % 83 = 0 then null else md5(v::varchar)::uuid end u,
        case when i % 79 = 0 then null else md5(v::varchar)::uuid::varchar end ut,
        case when v % 41 = 0 then 'not an id ' || v when v % 43 = 0 then upper(md5(v::varchar)::uuid::varchar) else md5(v::varchar)::uuid::varchar end odd,
        substr(md5(v::varchar), 1, 16) h16, md5(v::varchar) "hex", 'session-' || v || '-' || v % 3 s
        from range({n}) r(i), lateral (select {v} v){rng.choice(['', ' order by u'])}) to '{folder.name}/{table}.parquet' (row_group_size {rng.choice([5000, 40000])})""")


def rows(sql):
    r = subprocess.run([binary, '--no-init', '--mode', 'csv', sql], capture_output=True, text=True, timeout=120)
    if r.returncode:
        return r.stderr.strip()
    return sorted(tuple(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:])


def text(v):
    return 'NULL' if v is None else str(v)


bad = 0
matched = 0
for _ in range(rounds):
    some = rng.sample(JOINED, min(len(JOINED), rng.choice([1, 1, 1, 2])))
    on = ' and '.join(f'f."{k}" {rng.choice(["=", "=", "=", "is not distinct from"])} g."{k}"' for k in some)
    if rng.random() < 0.3:
        on += rng.choice([' and f.s50 < g.s50', ' and g.i % 3 <> 0', ' and f.i <= g.i'])
    few = rng.choice(['', ' where i % 3 = 0', " where s50 < 20"])
    left, right = f'(from f{few}) f', f'(from g{rng.choice(["", "", " where s50 <> 7"])}) g'
    if rng.random() < 0.3:
        left, right = f'(from g{few}) f', '(from f) g'
    shape = rng.choice(['inner', 'inner', 'left', 'full', 'semi', 'anti', 'exists'])
    out = f'count(*), sum(f.i), min(f."{rng.choice(KEYS)}"), max(f."{rng.choice(KEYS)}")'
    if shape == 'exists':
        q = f'select {out} from {left} where {rng.choice(["", "not "])}exists (from {right} where {on})'
    elif shape in ('semi', 'anti'):
        q = f'select {out} from {left} {shape} join {right} on {on}'
    else:
        q = f'select {out}, count(g.i), sum(g.i), max(g."{rng.choice(KEYS)}") from {left} {shape} join {right} on {on}'
        if rng.random() < 0.3:
            q = q.replace('select ', 'select f.s50, ', 1) + ' group by f.s50'
    if keys == 500 and len(some) == 1 and shape not in ('semi', 'anti', 'exists'):
        # 300 rows a key on both sides are enough of a few.
        q = q.replace(left, left.replace(') f', (' and' if ' where ' in left else ' where') + ' i % 50 = 1) f'), 1)
    q = q.replace('(from f', f"(from '{folder.name}/f.parquet'").replace('(from g', f"(from '{folder.name}/g.parquet'")
    want = con.execute(q).fetchall()
    matched += any(r[-1] for r in want)
    want = sorted(tuple(text(v) for v in r) for r in want)
    got = rows(q)
    if isinstance(got, list) and len(got) == len(want) and all(len(a) == len(b) and all(x == y or x[:12] == y[:12] and '.' in x for x, y in zip(a, b)) for a, b in zip(got, want)):
        continue
    bad += 1
    print('DIFFERENT', q, '\n  want', want[:2], '\n  got ', got[:2] if isinstance(got, list) else got)
print(f'{rounds} joins over {keys} keys, seed {seed}, {matched} with matches, {bad} different')
sys.exit(bad > 0)
