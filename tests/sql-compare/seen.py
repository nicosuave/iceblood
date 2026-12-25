# seen.py BIN SEED N: texts made of several columns and of numbers, which repeat, never repeat, or start to later, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, group in ((300, 2048), (30000, 2048), (60000, 20000)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    # x repeats in the first half and never in the second, y the other way.
    db.execute(f"""copy (select i::bigint i, {c(1, 4, 0)} k, {c(2, 9, 20)} n, 'v' || {c(3, 6, 0)} s, 'é' || {c(4, 40, 15)} t, (['a', 'b-', '', null])[1 + (hash(i) % 4)::int] w,
        case when i < {n // 2} then i % 7 else i end x, 'y' || case when i < {n // 2} then i else i % 11 end y, ({c(5, 90, 10)} / 4)::decimal(9, 2) m, ({c(6, 9, 0)} / 2)::double f,
        ({c(7, 3, 30)}) = 1 b, date '2024-01-30' + ({c(8, 20, 10)})::int d, {c(9, 5, 10)}::hugeint * 100000000000000000000 h from range({n}) r(i)) to '{path}' (row_group_size {group})""")
    FILES.append(f"'{path}'")

NUMBERS = 'iknxmbdh'


def text(depth=0):
    a = lambda: text(depth + 1) if depth < 2 and R.random() < 0.3 else R.choice('sstwy') if R.random() < 0.7 else f'{R.choice(NUMBERS)}::varchar'
    small = lambda: R.choice(['k', 'n', 'k', '2'])
    return R.choice([f"({a()} || '-' || {a()})", f"({a()} || {a()})", f"concat_ws('/', {a()}, {a()}, {R.choice([a(), repr('x')])})", f'concat({a()}, {a()})', f"concat({R.choice(NUMBERS)}, {a()}, {R.choice(NUMBERS)}, 'x')", f"concat_ws({a()}, {R.choice(NUMBERS)}, {R.choice(NUMBERS)}, {a()})",
        f'left({a()}, {small()})', f'right({a()}, {small()})',
        f"replace({a()}, {R.choice(['s', 'k::varchar', repr('v')])}, {a()})", f"lpad({a()}, {small()}, '0')", f'repeat({a()}, {small()})', f'substring({a()}, {small()}, {small()})', f"split_part({a()}, '-', {R.choice(['k + 1', '1'])})",
        f"(({R.choice(NUMBERS)})::varchar)", f'chr((65 + k)::int)', f'reverse({a()})', f"translate({a()}, w, 'xy')", f'greatest({a()}, {a()})'])


def query():
    t = text()
    where = R.choice(['', '', ' where k < 2', f' where {text()} > {text()}', ' where b', f' where i > {R.randrange(60000)}'])
    rows = f'{R.choice(FILES)} q{where}'
    kind = R.randrange(6)
    if kind == 0: return f'select {t} a, count(*), sum(i) from {rows} group by 1'
    if kind == 1: return f'select min({t}), max({text()}), count(distinct {t}), count({text()}), sum(length({t})) from {rows}'
    if kind == 2: return f'select {t} a, {text()} b, i from {rows} order by i desc limit 5000'
    if kind == 3: return f'select a, b, i from (select {t} a, {text()} b, i from {rows}) z order by a nulls last, b nulls first, i limit {R.choice([3, 500, 5000])}'
    if kind == 4: return f'select a.s, count(*), max(a.a) from (select s, {t} a from {rows}) a join (select distinct {text()} b from {FILES[0]}) b on a.a = b.b group by 1'
    return f'select k, max({t}), min({text()}), max({text()}) from {rows} group by 1'


ok = bad = skipped = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    got = sorted(['NULL' if v == '' else v for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    want = sorted(['NULL' if v == '' else v for v in r] for r in want)
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[-300:], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0 or skipped + refused > N / 2)
