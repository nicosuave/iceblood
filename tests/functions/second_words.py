"""second_words.py ICEBLOOD SEED N: arithmetic on HUGEINT, UBIGINT and wide DECIMAL columns of which only a few values need more than 64 bits, against DuckDB. Batches hold such numbers in one word a row until a value
needs a second, so one value at the edge of 64 bits, among small ones, negative ones and NULLs, must not change the rows around it. Values are compared row by row, and grouped, joined and used as partitions with little memory."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-second-words-'); db = duckdb.connect(); LEAST = '(-9223372036854775807 - 1)'
FAR = {'bigint': [LEAST, '9223372036854775807', '-9223372036854775807', '922337203685477580', '4611686018427387904'], 'hugeint': [LEAST, '9223372036854775807', '9223372036854775808', '-9223372036854775809', '18446744073709551615', '170141183460469231731687303715'],
       'ubigint': ['9223372036854775807', '9223372036854775808', '18446744073709551615'], 'decimal(35,0)': [LEAST, '9223372036854775808', '99999999999999999999'], 'decimal(20,1)': ['922337203685477580.7', '-922337203685477580.8', '1844674407370955161.5'], 'decimal(30,3)': ['9223372036854775.807', '-9223372036854775.808', '99999999999999999999.999']}
files = []
for k in range(4):
    cols = []
    for j, (t, far) in enumerate(FAR.items()):
        few, null, low = C([97, 997, 4999]), C([0, 7]), 0 if t == 'ubigint' else C([0, 25, 1000]); unit = {'decimal(20,1)': ' / 10.0', 'decimal(30,3)': ' / 1000.0'}.get(t, '')
        cols.append(f"case {f'when hash(i + {j}) % {null} = 0 then null ' * (null > 0)}when hash(i + {j + 10}) % {few} = 1 then ({C(far)})::{t} else (((hash(i + {j + 20}) % 1000)::int - {low}){unit})::{t} end c{j}")
    files.append(f'{T.name}/{k}.parquet'); db.execute(f"copy (select i, (hash(i + 99) % 9)::bigint - 4 s, {', '.join(cols)} from range(60000) x(i)) to '{files[-1]}' (row_group_size {C([5000, 60000])})")
# Types whose common type would need more than 38 digits are left out: DuckDB rounds then.
COL = {f'c{j}': t for j, t in enumerate(FAR)}
def value(depth=2):
    c = C(list(COL)); w = C([c, c, f'{c}::hugeint', f'{c}::decimal(35,0)', f'{c}::decimal(33,3)', f'try_cast({c} as decimal({C([19, 25, 33])},{C([0, 2])}))'])
    if depth == 0 or R.random() < .2: return w
    x = value(depth - 1); n = C(['s', 's', '1', '-1', '10', '3'])
    return C([f'-({x})', f'abs({x})', f'({x}) + {n}', f'({x}) - {n}', f'({x}) * {n}', f'{n} - ({x})', f'round({x}, {C([0, 1, -1, -2])})', f'ceil({x})', f'floor({x})', f'trunc({x})', f'({w})::hugeint // {C(["3", "-1", "nullif(s, 0)"])}', f'({w})::hugeint % {C(["7", "-1", "nullif(s, 0)"])}',
              f'gcd(({w})::hugeint, {n})', f'lcm(({w})::hugeint, {n})', f'greatest({x}, {n})', f'least({x}, {value(0)})', f'coalesce({x}, {n})', f'nullif({x}, {n})', f'case when s > {C([-3, 0])} then {x} else {n} end', f'sign({x})', f'({w})::hugeint & 255', f'xor(({w})::hugeint, {n}::hugeint)', f'({w})::hugeint::double'])
def query():
    f = C(files); v = value(); k = R.randrange(6)
    if k < 3: return f"select i, ({v})::varchar v from '{f}'"
    if k == 3: return f"select ({v})::varchar v, count(*) c, sum(i) from '{f}' group by {v}"
    if k == 4: return f"select i, row_number() over (partition by {v} order by i) r from '{f}'"
    return f"select a.i, b.n from (select i, {v} k from '{f}' where i < 5000) a join (select {v} k, count(*) n from '{f}' group by 1) b on a.k is not distinct from b.k"
def ours(q, k):
    out = f'{T.name}/out{k}.parquet'; how = C([[], [], ['--memory', '8'], ['--workers', '1']])
    p = subprocess.run([BIN, '--no-init', *how, f"copy ({q}) to '{out}'"], capture_output=True, text=True, timeout=60)
    return f'{how} {p.stderr.strip()[-200:]}' if p.returncode else out
both = theirs = alone = bad = 0; asked = []
for _ in range(N):
    q = query()
    try: db.execute(f'create or replace temp table w{len(asked)} as {q}'); asked.append((q, ''))
    except duckdb.Error as e: asked.append((q, str(e)[:150]))
with ThreadPoolExecutor(3) as pool:
    for k, ((q, refused), got) in enumerate(zip(asked, pool.map(lambda a: ours(a[1][0], a[0]), enumerate(asked)))):
        short, fine = q.replace(T.name, 'T'), got.endswith('.parquet')
        if refused: both += not fine; theirs += fine
        elif not fine: alone += 1; print('ONLY US', short, '\n   ', got)
        else:
            # DuckDB writes a sum of integers to Parquet as DOUBLE, ours as DECIMAL.
            diff = [db.execute(f"select columns(*)::varchar from (select * from {a} except all select * from {b}) order by all limit 2").fetchall() for a, b in ((f'w{k}', f"'{got}'"), (f"'{got}'", f'w{k}'))]
            if diff != [[], []]: bad += 1; print('BAD', short, 'DuckDB', diff[0], 'ours', diff[1], flush=True)
        if fine: os.remove(got)
print(f'{SEED}: {N} queries, {both} refused by both, {theirs} only by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad > 0)
