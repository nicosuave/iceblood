# unnests.py BIN SEED N: UNNEST of lists made from texts and numbers, which repeat, never repeat, or start to later, against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile, duckdb

BIN, seed, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
db = duckdb.connect()
home = tempfile.mkdtemp()
FILES = []
for n, group in ((0, 2048), (300, 2048), (30000, 5000), (90000, 30000)):
    path = os.path.join(home, f't{n}.parquet')
    c = lambda s, m, p: f'case when hash(i * 3 + {s}) % 100 < {p} then null else (hash(i + {s}) % {m})::bigint end'
    # s repeats, u never does, v repeats in the first half only, e has empty texts.
    db.execute(f"""copy (select i::bigint i, {c(1, 5, 10)} k, 'a/' || {c(2, 90, 10)} || '/b' || {c(3, 7, 0)} s, i || '/' || i % 9 || 'x' u, case when i < {n // 2} then 'p/' || i % 40 else 'q/' || i end v,
        (['', '/', 'x', null, 'a//b'])[1 + (hash(i) % 5)::int] e, {c(4, 30, 10)} x from range({n}) r(i)) to '{path}' (row_group_size {group})""")
    FILES.append(f"'{path}'")


def lists():
    t = R.choice('ssuve')
    return R.choice([(f"string_split({t}, '{R.choice(['/', '/', '//', '/b', '', 'é'])}')", 't')] * 4 + [(f"string_split({t} || '/z', '/')", 't'), (f"list_transform(string_split({t}, '/'), y -> length(y))", 'n'), (f"regexp_extract_all({t}, '[0-9]')", 't'), ('[k, x, 3]', 'n'), ('[s, u]', 't'),
        ('range(k)', 'n'), (f"case when k > 1 then string_split({t}, '/') end", 't'), (f"list_filter(string_split({t}, '/'), y -> y > 'b')", 't'), ("[x / 4, null]", 'n')])


def query():
    f, (l, kind) = R.choice(FILES + FILES[2:]), lists()
    v = R.choice(['t', 't', "t || '!'", 'upper(t)', 'length(t)', 't']) if kind == 't' else R.choice(['t', 't + 1', 't * i'])
    where = R.choice(['', '', ' where k < 3', f' where i > {R.randrange(90000)}'])
    if R.random() < 0.3:
        # Side by side, or with the row it came from.
        other = lists()[0]
        rows = R.choice([f'(select i, k, unnest({l}) t, unnest({other}) o from {f}{where})', f'(select i, k, t, o from {f} q, unnest({l}) a(t), unnest({other}) b(o){where})'])
    else:
        rows = R.choice([f'(select i, k, unnest({l}) t from {f}{where})', f'(select i, k, t from {f} q, unnest({l}) a(t){where})', f'(select i, k, t from {f} q left join unnest({l}) a(t) on true{where})', f'(select i, k, t, o from {f} q, unnest({l}) with ordinality a(t, o){where})',
            f'(select i, k, t, o from {f} q left join lateral (select t, o from unnest({l}) with ordinality a(t, o)) on true{where})'])
    kind = R.randrange(5)
    o = ', max(o), count(o)' if ' o ' in rows or ', o' in rows else ''
    if kind == 0: return f'select {v} a, count(*), sum(i){o} from {rows} z group by 1'
    if kind == 1: return f'select count(*), count(t), min({v}), max({v}), count(distinct t){o} from {rows} z'
    if kind == 2: return f'select k, count(*), max({v}){o} from {rows} z where t is not null group by 1'
    if kind == 3: return f'select i, {v} a from {rows} z where i % 50 = 0'
    return f"select k, {v} a, count(*) from {rows} z{R.choice(['', ' where k = 2', ' where t is null'])} group by 1, 2"


def shown(v):
    if v is None or v in ('', 'NULL'): return 'NULL'
    try: return '%.12g' % float(v)
    except ValueError: return str(v)


ok = bad = skipped = refused = 0
for _ in range(N):
    q = query()
    try: want = sorted([shown(v) for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error: skipped += 1; continue
    p = subprocess.run([BIN, '--no-init', q], capture_output=True, text=True)
    if 'supported' in p.stderr or "doesn't take" in p.stderr: refused += 1; continue
    got = sorted([shown(v) for v in r] for r in list(csv.reader(io.StringIO(p.stdout)))[1:] if r)
    if p.returncode or got != want:
        bad += 1
        print('BAD', q.replace(home, ''), p.stderr[:600], len(got), len(want), next(((a, b) for a, b in zip(got, want) if a != b), ''), flush=True)
    else: ok += 1
print(seed, 'ok', ok, 'bad', bad, 'skipped', skipped, 'not supported', refused)
sys.exit(bad > 0 or skipped + refused > N / 2)
