# stars.py BIN SEED N: GROUP BY ALL, ORDER BY ALL and `*` with EXCLUDE, REPLACE and RENAME, against DuckDB, names of columns included.
from place import TESTS
import csv, io, random, re, subprocess, sys, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
for t in ('t1', 't2', 't3', 't5'):
    db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
COLS = ['id', 'k', 'g', 'd', 'm', 's', 'b']
NEW = {'id': '-id', 'k': 'k*2', 'g': 'g+1', 'm': '-m', 's': "s||'!'", 'b': 'not b', 'd': 'd'}


def star(of, cols, some=0.8):
    """`of` with changes, and the names it leaves."""
    drop, swap, ren = [], [], []
    for c in cols:
        k = R.random()
        if k < 0.35: drop.append(c)
        elif k < 0.45: swap.append(c)
        elif k < 0.6: ren.append(c)
    if len(drop) == len(cols) or R.random() > some: return of
    up = lambda c: R.choice([c, c, c.upper(), f'"{c}"'])
    listed = lambda word, xs: '' if not xs else f' {word} {xs[0]}' if len(xs) == 1 and R.random() < 0.5 and word != 'except' else f" {word} ({', '.join(xs)})"
    q = '' if of == '*' else of[:-1]
    return (of + listed(R.choice(['exclude', 'exclude', 'except']), [up(c) for c in drop])
            + listed('replace', [f'{re.sub(r"\b([a-z]+)\b(?!!)", lambda m: q + m[1] if m[1] in COLS else m[1], NEW[c]) if q else NEW[c]} as {up(c)}' for c in swap])
            + listed('rename', [f'{up(c)} as {c}{c}' for c in ren]))


def query():
    t, u = R.choice(['t1', 't2', 't3', 't5']), R.choice(['t1', 't2'])
    by = f"order by all{R.choice(['', ' desc'])}{R.choice(['', ' nulls first', ' nulls last'])}"
    only = '* exclude (ts, x)'
    where = R.choice(['', f' where id % 5 = {R.randrange(5)}', ' where k > 3', ' where id < 0'])
    form = R.randrange(6)
    if form == 0: return f'select {star("*", COLS)} from (select {only} from {t}{where}) {by}'
    if form == 1: return f'select {star("a.*", COLS)}, b.id as other from (select {only} from {t}{where}) a join {u} b on a.id = b.id {by}'
    if form == 2: return f'select {star("*", COLS[1:])} from (select k, g, d, m, s, b from {u}{where}) group by all {by}'
    keys = R.sample(['k', 'g', 's', 'b', 'k%3', 'upper(s)', 'year(d) as y', '(select max(g) from t2) as top', '7', 'case when b then g end as c'], R.randrange(0, 4))
    aggs = R.sample(['count(*)', 'sum(m) as total', 'min(s)', 'max(id)-min(id) as span', 'count(distinct g)', 'coalesce(sum(k), 0) as sk', 'sum(m) filter (where b) as f'], R.randrange(0 if keys else 1, 3))
    items = keys + aggs
    R.shuffle(items)
    having = R.choice(['', '', ' having count(*) > 1'])
    q = f"select {', '.join(items)} from {t}{where} group by all{having}"
    if form == 3: return f'{q} {by} limit {R.randrange(1, 40)}'
    if form == 4: return f'{q} union all select {", ".join(items)} from {u} group by all {by}'
    return f'select {R.choice(["*", "count(*)"])} from ({q}) {by}'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+\.\d+(e[-+]?\d+)?', v) else v.lower() if v in ('True', 'False') else v


ok = bad = skipped = 0
for _ in range(N):
    q = query()
    try: r = db.execute(q); names = [d[0] for d in r.description]; want = [[plain(v) for v in x] for x in r.fetchall()]
    except duckdb.Error as e: skipped += 1; print('skipped', q, str(e)[:120].replace('\n', ' ')); continue
    p = subprocess.run([BIN, '--warehouse', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    out = list(csv.reader(io.StringIO(p.stdout)))
    got = [[plain(v) for v in x] for x in out[1:]]
    got = [x or ['NULL'] for x in got]  # a lone empty value is an empty line
    if p.returncode or got != want or any(re.fullmatch(r'\w+', n) and n.lower() != m.lower() for n, m in zip(names, out[0])):
        bad += 1
        print('BAD', q, p.stderr[-200:], out[:1], names, [x for x in got if x not in want][:2], [x for x in want if x not in got][:2], len(got), len(want), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped)
sys.exit(bad > 0)
