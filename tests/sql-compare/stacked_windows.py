# stacked_windows.py BIN SEED N: windows over the results of windows, with wide columns that only pass through, against DuckDB: renamed, repeated
# and missing columns, membership tests in lists of a partition, texts, structs and numbers past 64 bits made on the way, filters, joins and COPY on
# top, to one file or one per worker. Runs without a limit, with memory limits, and without narrow-windows. Run it on a build of tiny.sh too, where small tables stay in memory.
import csv, io, os, random, shutil, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed); C = R.choice; db = duckdb.connect(config={'memory_limit': '3GB', 'threads': 2})
T = tempfile.TemporaryDirectory(prefix='iceblood-stacked-')
WIDE = ['w0', 'w1', 'w2', 'l', 'st', 'h', 'dec', 'w3']
tables = []
for k, n in enumerate([0, 700, 20000, 130000]):
    path = f'{T.name}/t{k}.parquet'
    db.execute(f"""COPY (SELECT i, hash(i // 30 + {seed}) % 3000 u, CASE WHEN hash(i // 90) % 11 > 0 THEN 's' || hash(i // 90) % 40 END s, i // 4 % 500 t, CASE WHEN hash(i, 1) % 5 > 0 THEN 'n' || hash(i, 2) % 7 END a,
        CASE WHEN hash(i, 3) % 4 > 0 THEN 'n' || hash(i, 4) % 9 END b, (hash(i, 5) % 1000)::INT - 500 v, md5(i::VARCHAR) || repeat('x', (hash(i) % 40)::INT) w0, 'some text ' || hash(i) % 50 w1, CASE WHEN i % 3 = 0 THEN md5((i // 7)::VARCHAR) END w2,
        CASE WHEN i % 7 > 0 THEN [i, NULL, i % 5] END l, {{'x': i, 'y': 'y' || i % 9}} st, i::HUGEINT * 100000000000000000000 h, (i / 8)::DECIMAL(12, 3) dec, md5((i * 3)::VARCHAR) w3 FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000])})""")
    tables.append(path)

def over(more=()):
    by = C(['u, s, t', 'u, s, t', 'u, s', 'u', 's', 's, t', 'v % 3', 'a'])
    return f'PARTITION BY {by}', C(['i', 't, i', 'v DESC, i', 's NULLS FIRST, i', 'a DESC, i DESC'] + [f'{m}, i' for m in more])
def call(made):
    """A window call, its type and whether it is a truth value."""
    part, order = over([n for n, _ in made])
    numbers = ['v', 't', 'i'] + [n for n, t in made if t == 'number']
    texts = ['a', 'b', 's', "coalesce(a, '')", 'w1'] + [n for n, t in made if t == 'text']
    flags = ['v > 0', 'a IS NULL'] + [n for n, t in made if t == 'flag']
    n, x, f = C(numbers), C(texts), C(flags)
    return C([
        lambda: (f'array_contains(array_agg({x}) OVER ({part}), {C(texts)})', 'flag'),
        lambda: (f'{f} OR len(array_agg(CASE WHEN {f} THEN {x} END) OVER ({part})) > {C([2, 30])}', 'flag'),
        lambda: (f'array_contains(list({x}) FILTER ({f}) OVER ({part}), {C(texts)})', 'flag'),
        lambda: (f'row_number() OVER ({part} ORDER BY {order})', 'number'),
        lambda: (f'{C(["sum", "min", "max", "count"])}({n}) OVER ({part}){C(["", " + 1"])}', 'number'),
        lambda: (f'sum({n}) OVER ({part} ORDER BY {order} ROWS BETWEEN {C(["UNBOUNDED", "2"])} PRECEDING AND CURRENT ROW)', 'number'),
        lambda: (f'{C(["lag", "lead", "first_value"])}({x}) OVER ({part} ORDER BY {order})', 'text'),
        lambda: (f"upper(max({x}) OVER ({part})) || '!'", 'text'),
        lambda: (f'count(*) OVER ({part}) > {C([1, 3, 20])}', 'flag'),
        lambda: (f'len(list({n}) OVER ({part}))', 'number'),
        lambda: (f'lag({C(["st", "l", "h", "dec"])}) OVER ({part} ORDER BY {order})', 'other'),
        lambda: (f'CASE WHEN {f} THEN {n} ELSE sum({n}) OVER ({part}) END', 'number'),
        lambda: (f"{{'n': max({n}) OVER ({part}), 'x': {x}}}", 'other')])()
def query():
    q, made = f"'{C(tables + tables[2:] * 2)}'", []
    if R.random() < .2: q = f'(SELECT * FROM {q} WHERE v % {C([2, 5, 1000])} <> 0)'
    if R.random() < .15: q = f'(SELECT x.* FROM {q} x JOIN (SELECT range::INT g FROM range(0, 500, 2)) ON g = t)'
    for level in range(C([1, 2, 3, 3, 4])):
        items = []
        for j in range(C([1, 1, 2])):
            e, typ = call(made)
            items.append((f'c{level}{j}', e, typ))
        q = f"(SELECT *, {', '.join(f'{e} {n}' for n, e, _ in items)} FROM {q})"
        made += [(n, typ) for n, _, typ in items]
    outs = ['i'] + R.sample(WIDE, C([0, 1, 3, 5, 8])) + [n for n, _ in made if R.random() < .7] + R.sample(['u', 's', 'a', 'v'], C([0, 1, 3]))
    if R.random() < .2: outs += [f'{C(outs)} again', 'w0 twice']
    if R.random() < .2: outs += [f"w1 || '-' || v joined"]
    q = f"SELECT {', '.join(outs)} FROM {q} z"
    if R.random() < .2: q += C([' WHERE c00 IS NOT NULL', ' WHERE v > 0', ' WHERE u < 500'])
    elif R.random() < .15: q += ' JOIN (SELECT range AS u2 FROM range(200)) ON u = u2'
    elif R.random() < .15: q += ' ORDER BY i DESC LIMIT 50'
    return q
def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    return v.lower() if v in ('True', 'False') else v
bad = refused = narrow = poured = 0
for _ in range(N):
    q = query()
    plain = f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'
    try: want = sorted([norm(v) for v in x] for x in db.execute(plain).fetchall())
    except duckdb.Error as e: refused += 1; print(str(e)[:200]) if refused < 3 else 0; continue
    how = C([[], [], ['--memory', '1'], ['--memory', '4'], ['--memory', '20'], ['--memory', '60'], ['--memory', '2', '--workers', '1'], ['--without', 'narrow-windows']])
    written = C(['', '', 'FORMAT parquet', 'FORMAT parquet, PER_THREAD_OUTPUT', 'FORMAT parquet, ROW_GROUP_SIZE 5000'])
    out = f"{T.name}/{'many' if 'PER_THREAD' in written else 'out.parquet'}"
    if out.endswith('many'): shutil.rmtree(out, ignore_errors=True)
    r = subprocess.run([BIN, '--no-init', '--profile', *how, f"COPY ({q}) TO '{out}' ({written})" if written else plain], capture_output=True, text=True, timeout=120)
    narrow += 'narrow rows for windows' in r.stderr
    poured += 'write stored rows' in r.stderr
    if r.returncode: got = []
    elif written: got = sorted([norm(v) for v in x] for x in db.execute(f"SELECT COLUMNS(*)::VARCHAR FROM '{out}{'/*.parquet' if out.endswith('many') else ''}'").fetchall())
    else: got = sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1; print('BAD', how, written, q, r.stderr[-300:] if r.returncode else '', [(x, y) for x, y in zip(got, want) if x != y][:1], len(got), len(want), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {narrow} on narrow rows, {poured} written from disk by all workers')
sys.exit(bad > 0)
