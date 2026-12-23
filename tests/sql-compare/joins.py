# joins.py BIN SEED N: chains of joins of every kind, SEMI, ANTI and NATURAL ones too, with ON and USING, against DuckDB.
import csv, io, random, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()


def table(name, own):
    rows = [[R.choice([None, 1, 2, 3, 4, 5]), R.choice([None, 1, 2, 3]), f"'{own}{i}'"] for i in range(R.randrange(0, 9))]
    rows = ', '.join('(' + ', '.join('null' if v is None else str(v) for v in r) + ')' for r in rows) or "(1, 1, 'x')"
    return f'{name}(k, g, {own}) as (select * from (values {rows}) v({"k, g, " + own}){" where false" if R.random() < 0.05 else ""})'


def condition(old, new):
    a = R.choice(old)
    c = [f'{a}.{x} {R.choice(["=", "=", "=", "=", "<", ">=", "<>", "is not distinct from"])} {new}.{x}' for x in R.sample(['k', 'g'], R.randrange(1, 3))]
    if R.random() < 0.25: c.append(R.choice([f'{a}.g > 1', f'{new}.k <> 2', f'{new}.g is null', 'true', f'{a}.k + {new}.k > 4', f'{new}.g in (1, 2)']))
    return R.choice([' and '] * 5 + [' or ']).join(c)


def query():
    names = ['a', 'b', 'c', 'd'][:R.randrange(2, 5)]
    q, seen, merged = 'a', ['a'], False
    for n in names[1:]:
        kind = R.choice(['', 'inner ', 'left ', 'right ', 'full ', 'left outer ', 'semi ', 'semi ', 'anti ', 'anti ', 'natural ', 'natural left ', 'natural semi ', 'natural anti ', 'cross '])
        if kind.startswith('natural') and len(seen) > 1: kind = 'semi '
        item = n if R.random() < 0.8 else f'(select * from {n} where g > {R.randrange(3)}) {n}'
        # Two tables with a column of this name would make USING ambiguous.
        if kind.startswith('natural') or kind == 'cross ': q += f' {kind}join {item}'
        elif len(seen) == 1 and R.random() < 0.5: q += f' {kind}join {item} using ({R.choice(["k", "g", "k, g"])})'
        else: q += f' {kind}join {item} on {condition(seen, n)}'
        if 'semi' not in kind and 'anti' not in kind: seen.append(n)
    where = f' where {R.choice(seen)}.{R.choice(["k", "g"])} {R.choice(["> 1", "is null", "< 4"])}' if R.random() < 0.3 else ''
    if R.random() < 0.15: return f'select count(*), sum({R.choice(seen)}.k) from {q}{where}'
    out = f'select * from {q}{where}'
    if R.random() < 0.2: return f'select * from d where {R.choice(["k in", "k not in"])} (select {seen[0]}.k from {q}{where})'
    return out


def plain(v): return 'NULL' if v is None or v == '' else str(v)


ok = bad = skipped = refused = 0
for _ in range(N):
    q = 'with ' + ', '.join(table(n, o) for n, o in zip('abcd', 'wxyz')) + ' ' + query()
    try:
        c = db.execute(q)
        names, want = [d[0] for d in c.description], sorted([plain(v) for v in r] for r in c.fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, q], capture_output=True, text=True)
    if 'supported' in p.stderr: refused += 1; continue
    rows = list(csv.reader(io.StringIO(p.stdout)))
    got = sorted([plain(v) for v in r] for r in rows[1:])
    if p.returncode or got != want or (q.find('count(*)') < 0 and rows[0] != names):
        bad += 1
        print('BAD', q, p.stderr[-200:], rows[:1], names, got[:4], want[:4], flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0)
