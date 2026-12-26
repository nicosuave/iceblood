# asof.py BIN SEED N: ASOF joins of every kind, over whole numbers, doubles, decimals, dates and times, against DuckDB.
# The right table never has two rows with one time, since either could be the nearest then.
import csv, io, random, subprocess, sys, threading, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()


def ask(q):
    """DuckDB's names and rows. 2.0.1 now and then waits for itself in an ASOF join, so it gets two seconds."""
    stop = threading.Timer(2, db.interrupt)
    stop.start()
    try:
        c = db.execute(q)
        return [d[0] for d in c.description], c.fetchall()
    finally: stop.cancel()


TIMES = [
    lambda i: str(i - 9),
    lambda i: f"{(i - 9) / 4}::double",
    lambda i: f"{(i - 9) / 4}::decimal(9, 2)",
    lambda i: f"date '2024-02-20' + {i}",
    lambda i: f"timestamp '2024-02-20 10:00:00' + interval ({i * 7}) hour",
]


def table(name, own, time, unique):
    n = R.choice([0, 1, 5, 12, 20])
    ts = R.sample(range(24), n) if unique else [R.randrange(24) for _ in range(n)]
    if R.random() < 0.3: ts.sort()
    rows = [[R.choice([None, 1, 2, 3]), R.choice([None, 1, 2]), None if R.random() < 0.1 else time(t), f"'{own}{i}'"] for i, t in enumerate(ts)]
    rows = [f"select {i} n, " + ', '.join(f"{'null' if v is None else v} {c}" for v, c in zip(r, ['k', 'g', 't', own])) for i, r in enumerate(rows)]
    rows = ' union all '.join([f"select 0 n, 1 k, 1 g, {time(0)} t, 'x' {own} where false"] + rows)
    return f'{name} as (select k, g, t, {own} from ({rows}))'


def query():
    kind = R.choice(['', '', 'inner ', 'left ', 'left ', 'left outer ', 'right ', 'full ', 'semi ', 'anti '])
    keys = R.choice([[], ['k'], ['k'], ['g'], ['k', 'g']])
    if keys and R.random() < 0.3: q = f'a asof {kind}join b using ({", ".join(keys + ["t"])})'
    else:
        on = [f'a.{k} {R.choice(["=", "=", "=", "is not distinct from"])} b.{k}' for k in keys]
        op = R.choice(['>=', '>', '<', '<='])
        on.append(f'a.t {op} b.t' if R.random() < 0.7 else f'b.t {op} a.t')
        if kind not in ('right ', 'full ') and R.random() < 0.3: on.append(R.choice(['a.g > 1', 'b.g > 1', 'b.k <> 2', 'b.g is null', 'a.k + b.g > 2', 'a.k <> b.g', 'true']))
        R.shuffle(on)
        q = f'a asof {kind}join b on {" and ".join(on)}'
    seen = ['a'] if kind in ('semi ', 'anti ') else ['a', 'b']
    if R.random() < 0.2: q += f' {R.choice(["", "left "])}join c on {R.choice(seen)}.k = c.k'
    where = f' where {R.choice(seen)}.{R.choice(["k", "g"])} {R.choice(["> 1", "is null", "< 3"])}' if R.random() < 0.3 else ''
    if R.random() < 0.15 and kind not in ('right ', 'full '): return f'select count(*), sum({R.choice(seen)}.k) from {q}{where}'
    return f'select * from {q}{where}'


def plain(v):
    if v is None or v == '': return 'NULL'
    try: return repr(float(v))
    except (TypeError, ValueError): return str(v)


def lost(q, names, got, want):
    """Whether DuckDB lacks only rows of `b` that nothing came near to: 2.0.1 loses some in RIGHT and FULL joins. An
    inner join, which it gets right, says which ones have a match."""
    kind = 'right' if ' asof right join ' in q else 'full' if ' asof full join ' in q else ''
    if not kind or 'x' not in names: return False
    rest = list(got)
    for w in want:
        if w not in rest: return False
        rest.remove(w)
    q = q.rsplit(' where ', 1)[0] if ') select' not in q.split(' where ')[-1] else q
    head, tail = q.rsplit('select * from a asof', 1)
    taken = {r[0] for r in ask(f"{head} select x from a asof{tail.replace(f'{kind} join', 'join', 1)}")[1]}
    there = {r[0] for r in ask(f'{head} select x from b')[1]}
    x, w = names.index('x'), names.index('w')
    alone = [r for r in rest if r[w] == 'NULL' and r[x] in there - taken]
    return len(alone) == len(rest)


ok = bad = skipped = refused = theirs = 0
for _ in range(N):
    time = R.choice(TIMES)
    q = 'with ' + ', '.join([table('a', 'w', time, False), table('b', 'x', time, True), table('c', 'y', time, False)]) + ' ' + query()
    try:
        names, rows = ask(q)
        want = sorted([plain(v) for v in r] for r in rows)
    except duckdb.Error as e: skipped += 1; print(str(e)[:150], q[-150:]) if '-v' in sys.argv else 0; continue
    p = subprocess.run([BIN, q], capture_output=True, text=True)
    if 'supported' in p.stderr: refused += 1; continue
    rows = list(csv.reader(io.StringIO(p.stdout)))
    got = sorted([plain(v) for v in r] for r in rows[1:])
    if not p.returncode and got != want and rows[0] == names and lost(q, names, got, want): theirs += 1; continue
    if p.returncode or got != want or ('count(*)' not in q and rows[0] != names):
        bad += 1
        print('BAD', q, p.stderr[-200:], rows[:1], names, [g for g in got if g not in want][:4], [w for w in want if w not in got][:4], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused, 'lost by DuckDB', theirs)
sys.exit(bad > 0)
