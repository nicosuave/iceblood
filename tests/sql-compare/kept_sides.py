# kept_sides.py BIN SEED N: ORDER BY .. LIMIT over left joins, against DuckDB. Fails too when hardly any plan has the rewrite.
#
# Which of tied rows come is open, so the order ends in a unique column of the left side. Rows that differ only in what
# they were joined with must then be some of the rows of the query without a limit.
import csv, io, random, subprocess, sys, duckdb
from collections import Counter

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()


def table(name):
    rows = [f'({n}, {R.choice(["null", 0, 1, 2, 3, 4, 5])}, {R.choice(["null", 0, 1, 2])}, {R.choice(["null", chr(39) + "a" + chr(39), chr(39) + "b" + chr(39), chr(39) * 2])})' for n in range(1, R.choice([1, 4, 12, 60]))]
    return f"{name} as (select * from (values {', '.join(['(0, 1, 1, ' + chr(39) + 'a' + chr(39) + ')'] + rows)}) v(id, k, g, t) where {R.choice(['true', 'true', 'id > 0'])})"


def on(a, b): return R.choice([f'{a}.k = {b}.k', f'{a}.k = {b}.k', f'{a}.g = {b}.g and {a}.k > {b}.k', f'{a}.t = {b}.t', f'{a}.k = {b}.k and {b}.id > 3', f'{a}.k = {b}.k and {a}.g = 1', f'{a}.id = {b}.id', f'{a}.k < {b}.g'])


def query():
    kind = R.choice(['left join'] * 6 + ['join', 'full join', 'right join'])
    q = f'from a {kind} b on {on("a", "b")}'
    ids = 'a.id, b.id'
    if R.random() < 0.3: q += f' {R.choice(["left join", "left join", "join", "semi join", "anti join"])} c on {on(R.choice("ab"), "c")}'
    where = [w for w in ['a.k > 1', 'a.g is not null', 'b.k is null', 'b.id < 5', 'exists (select 1 from c d where d.k = a.k)', 'a.id not in (select g from c d where g is not null)', "a.t <> 'a'"] if R.random() < 0.12]
    if where: q += ' where ' + ' and '.join(where)
    keys = [f'{c}{R.choice(["", " desc"])}{R.choice(["", " nulls first", " nulls last"])}' for c in R.sample(['a.k', 'a.g', 'a.t', 'b.k', 'a.k + 1'], R.choice([0, 1, 1, 2]))]
    keys += [R.choice(['a.id', 'a.id desc'])]
    if R.random() < 0.1: keys = []
    return ids, q, keys


def of(text): return [tuple(None if v in ('NULL', '') else int(v) for v in r) for r in list(csv.reader(io.StringIO(text)))[1:]]


ok = bad = refused = looked = used = 0
for i in range(N):
    head = 'with ' + ', '.join(table(n) for n in 'abc')
    ids, q, keys = query()
    n, skip = R.choice([0, 1, 2, 3, 5, 10, 1000]), R.choice([0, 0, 0, 1, 4])
    full = f'{head} select {ids} {q}'
    end = (f' order by {", ".join(keys)}' if keys else '') + f' limit {n}' + (f' offset {skip}' if skip else '')
    every = db.execute(full).fetchall()
    want = db.execute(full + end).fetchall()
    text = full + end if R.random() < 0.7 else f'{head} select * from (select a.id x, b.id y {q}{end}) z'
    p = subprocess.run([BIN, text], capture_output=True, text=True)
    if 'supported' in p.stderr: refused += 1; continue
    got = of(p.stdout)
    right = len(got) == len(want) and not Counter(got) - Counter(every)
    if keys and right:
        one, two = [r[0] for r in got], [r[0] for r in want]
        right = one == two if text.startswith(full) else sorted(map(str, one)) == sorted(map(str, two))
    if p.returncode or not right:
        bad += 1
        print('BAD', text, p.stderr[-300:], got[:8], want[:8], flush=True)
    else: ok += 1
    if i % 5 == 0:
        looked += 1
        plans = [subprocess.run([BIN, *w, 'explain ' + text], capture_output=True, text=True).stdout.split('time_us')[0] for w in ([], ['--without', 'kept-sides'])]
        used += plans[0] != plans[1]
print(seed, 'ok', ok, 'bad', bad, 'not supported', refused, 'with the rewrite', f'{used} of {looked}')
sys.exit(bad > 0 or refused > N / 2 or used < looked / 8)
