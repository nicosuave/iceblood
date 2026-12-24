# turned.py BIN SEED N: left and right joins whose kept side is the smaller one, against DuckDB. Fails too when hardly any plan builds it.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
db.execute("set timezone = 'UTC'")
home = tempfile.mkdtemp()
NULL = lambda e, p: f'case when hash(i * 7 + {R.randrange(99)}) % 100 < {p} then null else {e} end'


def make(name, rows, keys):
    path = os.path.join(home, name + '.parquet')
    h = lambda: f'(hash(i + {R.randrange(1000)}) % {keys})::bigint'
    db.execute(f"""copy (select i::bigint id, {NULL(h(), 10)} k, {NULL(h(), 0)} u, {NULL("'s' || " + h(), 10)} t, {NULL("date '2024-01-01' + " + h() + "::int", 5)} d,
        (i % 5)::bigint g, ('x' || i % 11) w from range({rows}) r(i)) to '{path}' (row_group_size 2048)""")
    return f"'{path}'"


SMALL = [make(f's{n}', n, k) for n, k in ((0, 9), (1, 3), (30, 40), (300, 200), (900, 20))]
BIG = [make(f'b{n}', n, k) for n, k in ((5000, 200), (9000, 4000), (20000, 60))]


def side(files, name):
    f = R.choice(files)
    r = R.random()
    if r < 0.6: return f'{f} {name}'
    if r < 0.8: return f'(select * from {f} where {R.choice(["g <> 2", "u < 30", "id % 3 = 0"])}) {name}'
    return f'(select k, max(id) id, min(u) u, max(t) t, max(d) d, min(g) g, max(w) w from {f} group by k) {name}'


def on(a, b):
    c = R.choice([f'{a}.k = {b}.k'] * 4 + [f'{a}.t = {b}.t', f'{a}.d = {b}.d', f'{a}.k = {b}.k and {a}.g = {b}.g', f'{a}.u = {b}.k + 1', f'({a}.k = {b}.k or {a}.u = {b}.u)',
        f'({a}.k = {b}.k or {a}.t = {b}.t)', f'{a}.k is not distinct from {b}.k', f'{a}.id = {b}.id', f'{a}.id between {b}.id and {b}.id + 2'])
    if R.random() < 0.4: c += ' and ' + R.choice([f'{a}.id < {b}.id', f'{b}.g <> 1', f'{a}.g = 2', f'{a}.w <= {b}.w', f'{a}.g + {b}.g > 3', f'{a}.d >= {b}.d - 20'])
    return c


def query():
    a, b = side(SMALL, 'a'), side(BIG, 'b')
    j = f'{a} left join {b} on {on("a", "b")}' if R.random() < 0.75 else f'{b} right join {a} on {on("a", "b")}'
    names = 'ab'
    if R.random() < 0.4:
        c = R.choice([side(SMALL, 'c'), side(BIG, 'c')])
        # On keys that are mostly unique, or the pairs multiply.
        l = R.choice('ab')
        j += f' {R.choice(["left join", "join", "semi join", "anti join"])} {c} on {l}.id = c.id' + R.choice(['', ' and c.g < 3', f' and {l}.w <> c.w'])
    if R.random() < 0.3: j += ' where ' + R.choice(['b.id is null', 'b.g is distinct from 3', 'a.g < 3', 'coalesce(b.u, 5) < 60', "a.w <> 'x3'"])
    all = 'a.id, a.k, a.t, a.w, b.id, b.k, b.t, b.d, b.w'
    s = R.choice([f'select {all} from {j}', f'select count(*), count(b.id), sum(a.id), sum(b.id), min(b.t), max(b.w) from {j}', f'select a.g, count(*), count(b.k), sum(b.u), max(b.t) from {j} group by a.g',
        f'select b.w, count(*), sum(a.id) from {j} group by b.w', f'select distinct a.w, b.w from {j}', f'select {all} from {j} order by {", ".join(str(n + 1) + " nulls last" for n in range(9))} limit 20',
        f'select a.id, b.id, count(*) over (partition by b.g) n from {j}', f'select count(*) from (select a.id, b.w from {j} union all select id, w from {SMALL[2]})'])
    return s


def plain(v):
    return 'NULL' if v is None or v == '' else str(v)


ok = bad = skipped = refused = looked = used = 0
for i in range(N):
    q = query()
    try: rows = db.execute(q).fetchmany(400_001)
    except duckdb.Error as e: skipped += 1; continue
    if len(rows) > 400_000: skipped += 1; continue
    want = sorted([plain(v) for v in r] for r in rows)
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr: refused += 1; continue
    got = sorted([plain(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
    if p.returncode or got != want:
        bad += 1
        print('BAD', q, p.stderr[-300:], len(got), len(want), [x for x in got if x not in want[:2000]][:3], flush=True)
    else: ok += 1
    if i % 5 == 0:
        looked += 1
        used += "the build side's rows without a match" in subprocess.run([BIN, '--no-init', 'explain analyze ' + q], capture_output=True, text=True).stdout
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused, 'turned', f'{used} of {looked}')
sys.exit(bad > 0 or skipped + refused > N / 2 or used < looked / 5)
