# either_keys.py BIN SEED N: joins of every kind on an OR of equalities, against DuckDB. Fails too when hardly any plan has the rewrite.
import csv, io, random, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
db.execute("set timezone = 'UTC'")
# Each column has two or three columns of its type, and few values, so that a pair often matches in several branches.
KINDS = {'i': ['0', '1', '2', '3', '7'], 't': ["''", "'a'", "'b'", "'ab'"], 'd': ["date '1970-01-01'", "date '1970-01-02'", "date '2024-02-29'"],
         'm': ['0.00::decimal(9, 2)', '1.50::decimal(9, 2)', '2.25::decimal(9, 2)'], 'f': ["0.0::double", "-0.0::double", "'nan'::double", "1.5::double"], 'b': ['true', 'false']}


def table(name, kinds):
    rows = []
    for n in range(R.choice([0, 1, 1, 3, 9, 40])):
        rows.append('(' + ', '.join([f'{n}'] + [R.choice(['null'] + KINDS[k] * 2) for k in kinds for _ in range(2)]) + ')')
    cols = ', '.join(['id'] + [f'{k}{n}' for k in kinds for n in range(2)])
    typed = ', '.join(['0'] + [KINDS[k][0] for k in kinds for _ in range(2)])
    return f'{name} as (select * from (values ({typed}){"".join(", " + r for r in rows)}) v({cols}) where {R.choice(["true", "true", "id > 2", "id % 2 = 0"])})'


def grouped(name, kinds):
    # The rows of table NAME_, one for each value of a column.
    cols = [f'{k}{n}' for k in kinds for n in range(2)]
    return f'{name} as (select max(id) id, {cols[0]}, {", ".join(f"max({c}) {c}" for c in cols[1:])} from {name}_ group by {cols[0]})'


def branch(a, b, kinds, shared):
    k = R.choice(kinds)
    l = shared if shared else f'{a}.{k}{R.randrange(2)}'
    r = f'{b}.{l.split(".")[1][0]}{R.randrange(2)}'
    if l.split('.')[1][0] == 'i' and R.random() < 0.3: r += R.choice([' + 1', ' % 3', ' % 7', '::smallint'])
    c = f'{l} = {r}' if R.random() < 0.5 else f'{r} = {l}'
    if R.random() < 0.25: c = f'{c} and ' + R.choice([f'{a}.id < {b}.id', f'{b}.id <> 3', f'{a}.id > 1', f'{a}.id <> {b}.id', f'{b}.{k}1 is not null'])
    return c


def either(a, b, kinds):
    shared = R.choice([None, None, f'{a}.{R.choice(kinds)}{R.randrange(2)}', 'other'])
    if shared == 'other': a, b, shared = b, a, f'{b}.{R.choice(kinds)}{R.randrange(2)}'
    c = '(' + ' or '.join(branch(a, b, kinds, shared) for _ in range(R.choice([2, 2, 2, 3, 4]))) + ')'
    if R.random() < 0.25: c += ' and ' + R.choice([f'{a}.id <= {b}.id', f'{b}.id > 1', f'{a}.id + {b}.id <> 4'])
    if R.random() < 0.08: c += f' and {a}.{kinds[0]}0 = {b}.{kinds[0]}0'
    return c


def query():
    kinds = R.sample(list(KINDS), R.choice([1, 2, 2, 3]))
    tables = ', '.join(table(n, kinds) if R.random() < 0.8 else table(n + '_', kinds) + ', ' + grouped(n, kinds) for n in 'abc')
    on = either('a', 'b', kinds)
    kind = R.choice(['join', 'join', 'join', 'left join', 'left join', 'semi join', 'anti join', 'right join', 'full join', 'exists', 'not exists', 'mark', 'three', 'unmatched'])
    if kind in ('exists', 'not exists'): body = f'select a.* from a where {kind} (select 1 from b where {on})'
    elif kind == 'mark': body = f'select a.id, exists (select 1 from b where {on}) m from a'
    elif kind == 'unmatched': body = f'select a.id from a left join b on {on} where b.id is null'
    elif kind == 'three': body = f'select a.id, b.id, c.id from a {R.choice(["join", "left join"])} b on {on} join c on {either(R.choice("ab"), "c", kinds)}'
    elif kind in ('semi join', 'anti join'): body = f'select * from a {kind} b on {on}'
    else: body = f'select {R.choice(["*", "a.id, b.id", "count(*), sum(a.id), sum(b.id)", "distinct a.id"])} from a {kind} b on {on}' + (f' where {R.choice(["a.id > 1", "b.id < 5"])}' if R.random() < 0.2 else '')
    return f'with {tables} {body}'


def plain(v):
    if v is None or v == '': return 'NULL'
    # Which zero a double is doesn't count.
    if str(v) == '-0.0': return '0.0'
    if isinstance(v, bool): return str(v).lower()
    return str(v)


ok = bad = skipped = refused = looked = used = 0
for i in range(N):
    q = query()
    try: want = sorted([plain(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, q], capture_output=True, text=True)
    if 'supported' in p.stderr: refused += 1; continue
    got = sorted([plain(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-300:], len(got), len(want), got[:4], want[:4], flush=True)
    else: ok += 1
    if i % 5 == 0:
        looked += 1
        plans = [subprocess.run([BIN, *w, 'explain ' + q], capture_output=True, text=True).stdout.split('time_us')[0] for w in ([], ['--without', 'either'])]
        # Branches that share a side change the plan, others only the join.
        used += plans[0] != plans[1] or 'an index for each' in subprocess.run([BIN, 'explain analyze ' + q], capture_output=True, text=True).stdout
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused, 'with the rewrite', f'{used} of {looked}')
sys.exit(bad > 0 or skipped + refused > N / 2 or used < looked / 8)
