# plain_keys.py BIN SEED N: DISTINCT ON and window calls whose order repeats partition keys, with filters on either copy, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, k in ((0, 3), (300, 7), (30000, 300), (250000, 900)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    db.execute(f"""copy (select i::bigint i, {c(1, k, 5)} g, {c(2, 4, 0)} h, 'v' || {c(3, k, 10)} s, {c(4, 50, 15)} x, ({c(5, 90, 10)} / 4)::decimal(9, 2) m, ({c(6, 9, 5)} / 2 - 2)::double f,
        date '2024-01-30' + ({c(7, 20, 10)})::int d, timestamp '2024-01-01' + to_seconds((hash(i + 8) % 100000)::bigint) t, 'long text ' || i w from range({n}) r(i)) to '{path}' (row_group_size 5000)""")
    FILES.append(f"'{path}'")

way = lambda: R.choice(['', ' desc', ' nulls first', ' desc nulls last', ' desc nulls first'])


def order(keys, total):
    out = [k + way() for k in keys]
    if R.random() < 0.8: out += [c + way() for c in R.sample(['x', 'm', 'd', 't', 's', 'f'], R.choice([0, 1, 1, 2]))]
    if R.random() < 0.3: out.append(R.choice(keys) + way())
    if total: out.append(R.choice(['i', 'i desc']))
    return out


def query():
    file = R.choice(FILES + FILES[2:])
    keys = R.sample(['g', 'h', 's', 'd', 'f', 'g % 5', 'upper(s)', 'm'], R.choice([1, 1, 1, 2]))
    where = R.choice(['', '', ' where x > 10', ' where h = 1'])
    kind = R.randrange(6)
    named = [f'{k} k{i}' for i, k in enumerate(keys)]
    outer = R.choice(['', '', '', ' where k0 is not null', ' where k0 is null', " where k0::varchar > '2'", ' where again = k0'])
    names = [f'k{i}' for i in range(len(keys))]
    if kind < 2:
        what = ', '.join(named + [f'{keys[0]} again'] + R.choice([['i', 'x', 'w'], ['i'], ['t', 'i', 'm', 's s2', 'd d2'], ['x']]))
        o = order(keys, True)
        return f'select * from (select distinct on ({", ".join(keys)}) {what} from {file}{where} order by {", ".join(o)}) z{outer}'
    if kind == 2:
        # Without a whole order any row will do, so only what all rows of a key have in common is shown.
        o = f' order by {", ".join(order(keys, False)[:R.choice([1, 9])] if len(keys) == 1 else keys)}' if R.random() < 0.6 else ''
        inner = f'select distinct on ({", ".join(keys)}) {", ".join(named)}, {keys[0]} again, i, w from {file}{where}{o}'
        return f"select {', '.join(names)}, count(*), bool_and(w = 'long text ' || i) from ({inner}) z{outer} group by all"
    o = ', '.join(order(keys, True))
    p = ', '.join(R.sample(keys + keys[:R.choice([0, 1])], len(keys)) if R.random() < 0.5 else keys + keys[:1])
    call = R.choice(['row_number()', 'rank()', 'lag(x)', 'sum(x)', 'first_value(x)', 'count(*)', 'last_value(i)', 'lead(i, 2)'])
    frame = R.choice(['', '', ' rows between 2 preceding and current row', ' rows between unbounded preceding and unbounded following']) if '(x)' in call and 'lag' not in call else ''
    q = f'select {", ".join(named)}, {keys[0]} again, i, {call} over (partition by {p} order by {o}{frame}) r, row_number() over (partition by {keys[0]} order by {o}) n from {file}{where}'
    if kind == 3: return f'select * from ({q}) z{outer} order by i limit 3000'
    if kind == 4: return f'select * from ({q}) z where n {R.choice(["= 1", "<= 2", "< 4"])}'
    return f'select k0, again, count(*), sum(n), max(r) from ({q}) z{outer} group by all'


ok = bad = skipped = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else str(v).lower() for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    got = sorted([v.lower() if v != '' else 'null' for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    want = sorted([v.lower() for v in r] for r in want)
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[-300:], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0 or skipped + refused > N / 2)
