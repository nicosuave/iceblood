# unions.py BIN SEED N: a WITH query, often a UNION ALL whose sides differ by a constant, joined to itself and to
# others, by whole numbers and by texts, so that the sides limit each other. Against DuckDB.
from place import TESTS
import csv, io, os, random, re, subprocess, sys, threading, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
for t in ('t1', 't2', 't3', 't5'):
    db.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")

TAGS = ["'x'", "'y'", "'z'"]


def side(tag, number):
    t, u = R.choice(['t1', 't2', 't3', 't5']), R.choice(['t1', 't2'])
    src = R.choice([t + ' a', f'{t} a join {u} b on a.{R.choice(["k", "g", "id"])} = b.id'])
    b = 'b' if ' b ' in src else 'a'
    where = R.choice(['', '', f' where a.id % {R.randrange(2, 5)} = 0', f' where {b}.g > {R.randrange(4)}', f' where a.id < {R.randrange(1, 60)}'])
    const = f'{tag} tag, {number} n'
    if R.random() < 0.6: return f'select {b}.id k, {b}.s s, a.g % 3 y, {const}, {R.choice(["count(*)", "sum(a.m)", "min(a.id)", "count(a.g)"])} v from {src}{where} group by all'
    return f'select {R.choice([b, "a"])}.id k, {b}.s s, a.g % 3 y, {const}, {R.choice(["a.id", "a.m", b + ".g"])} v from {src}{where}'


def query():
    many = R.choice([1, 2, 2, 3, 3])
    tags = R.sample(TAGS, many) if R.random() < 0.85 else [R.choice(TAGS) for _ in range(many)]
    body = ' union all '.join(side(t, i) for i, t in enumerate(tags))
    if R.random() < 0.15: body = f'select * from ({body}) where y is not null'
    names = 'abcd'[:R.randrange(2, 5)]
    conds = []
    for i, n in enumerate(names):
        if R.random() < 0.85: conds.append(R.choice([f"{n}.tag = {R.choice(tags)}", f"{n}.tag = {R.choice(tags)}", f"{R.choice(tags)} = {n}.tag", f'{n}.n = {R.randrange(many)}', f"{n}.tag <> {R.choice(tags)}", f"{n}.tag in ({', '.join(R.sample(TAGS, 2))})"]))
        if R.random() < 0.5: conds.append(R.choice([f'{n}.y = {R.randrange(3)}', f'{n}.v > {R.randrange(5)}', f'{n}.k < {R.randrange(1, 40)}']))
        # Few different texts make many pairs.
        c = R.choice('ks') if len(names) == 2 else 'k'
        if i: conds.append(f'{names[R.randrange(i)]}.{c} = {n}.{c}')
    if R.random() < 0.3: conds.append(f'{names[0]}.v {R.choice(["<", ">=", "<>"])} {names[-1]}.v')
    extra = ''
    if R.random() < 0.3: extra = f' {R.choice(["left join", "join", "semi join", "anti join"])} q z on z.k = {names[0]}.k and z.tag = {R.choice(tags)}'
    src = ' join '.join(f'q {n}' + (' on true' if i else '') for i, n in enumerate(names)) if extra else ', '.join(f'q {n}' for n in names)
    where = ' where ' + ' and '.join(conds) if conds else ''
    more = f' and {names[0]}.k in (select k from q where tag = {R.choice(tags)})' if conds and R.random() < 0.15 else ''
    out = f'select count(*), count(distinct {names[0]}.k), sum({names[0]}.v), sum({names[-1]}.v), min({names[-1]}.s), max({names[0]}.y) from {src}{extra}{where}{more}'
    if R.random() < 0.15: out += f' union all select count(*), 0, 0, 0, null, 0 from q where tag = {R.choice(tags)}'
    return f'with q as ({body}) {out}'


def plain(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    v = str(v)
    return '%.9g' % float(v) if re.fullmatch(r'-?\d+(\.\d+)?(e[-+]?\d+)?', v) else v


ok = bad = skipped = empty = 0
for _ in range(N):
    q = query()
    # Some make billions of pairs, which nobody has to wait for.
    late = threading.Timer(0.5, db.interrupt)
    late.start()
    try: want = sorted([plain(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    finally: late.cancel()
    p = subprocess.run([BIN, *os.environ.get('OPTS', '').split(), '--warehouse', f'{TESTS}/fuzz/lake', q], capture_output=True, text=True)
    got = sorted([plain(v) for v in x] for x in list(csv.reader(io.StringIO(p.stdout)))[1:])
    empty += want[0][0] == '0'
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-200:], got, want, flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'without rows', empty)
sys.exit(bad > 0)
