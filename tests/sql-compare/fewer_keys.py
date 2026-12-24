# fewer_keys.py BIN SEED N: GROUP BY and DISTINCT over keys that are computed from other keys, constants and repeats, against DuckDB: nulls, texts,
# doubles with both zeros, intervals, expressions that fail, HAVING, LIMIT, joins and grouping sets. Errors must be those of `--without fewer-keys`.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-keys-'); db = duckdb.connect()
for k, n in enumerate([0, 1, 60, 20000]):
    db.execute(f"""COPY (SELECT n, CASE WHEN n % 7 <> 0 THEN n % 7 END g, CASE WHEN n % 5 <> 0 THEN n * 7919 % 3001 - 1500 END v, CASE n % 4 WHEN 0 THEN 0.0 WHEN 1 THEN -0.0 ELSE n % 9 / 4.0 END d, CASE WHEN n % 11 <> 0 THEN 'S' || n % 13 END s,
        DATE '2026-01-01' + (n % 90)::INTEGER t, TIMESTAMP '2026-01-01' + INTERVAL 7 MINUTE * n u, CASE WHEN n % 1999 = 1 THEN 9223372036854775807 ELSE n % 50 END l, (n % 40)::DECIMAL(9, 2) m, n % 2 = 0 b FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
BY = {'g': ['g + 1', 'g * 2 - 1', 'g % 3', 'CASE WHEN g < 3 THEN 0 ELSE g END', 'coalesce(g, -1)', 'g IS NULL', 'g::VARCHAR', 'g / 2', '10 // g', '-g'], 'v': ['v - 1', 'v + g', 'abs(v)', 'v > 0', 'v::DOUBLE', 'v::TINYINT'], 'd': ['1 / d', 'd::VARCHAR', 'd + 1', 'signbit(d)', '-d'],
    's': ['lower(s)', 'length(s)', "s || 'x'", 'upper(s)', "s LIKE '%1'", "s = 'S3'", 'substr(s, 1, 2)'], 't': ["date_trunc('month', t)", 'year(t)', 't + 1', 'dayofweek(t)', "t::VARCHAR", 't - INTERVAL 1 DAY'], 'u': ['u::DATE', "date_trunc('hour', u)", 'extract(hour FROM u)'], 'l': ['l + 1', 'l - 1', 'l * 2', 'l > 5'], 'm': ['m + 1', 'm::INTEGER', 'round(m)'], 'b': ['NOT b', 'b::INTEGER']}
def query():
    cols = R.sample(sorted(BY), C([1, 1, 2, 2, 3])); keys = cols if R.random() < .85 else cols[1:]
    keys = keys + [C(BY[c]) for c in cols for _ in range(C([0, 1, 1, 2, 3]))] + R.sample(['1', "'a'", 'NULL::INTEGER', '2 + 3', cols[0]], C([0, 0, 1, 2])); R.shuffle(keys)
    t = f"'{T}/t{C([0, 1, 2, 3, 3, 3])}.parquet'"
    source = C([t, t, t, f'(SELECT * FROM {t} WHERE n % 3 = 0)', f'{t} JOIN (SELECT range g, range % 2 w FROM range(4)) USING (g)', f'(SELECT * FROM {t} UNION ALL SELECT * FROM {t})'])
    names = [f'{k} k{i}' for i, k in enumerate(keys)]
    if R.random() < .2: return f'SELECT DISTINCT {", ".join(names)} FROM {source}'
    aggs = R.sample(['count(*)', 'sum(n)', 'min(s)', 'max(v)', 'avg(v)', 'count(DISTINCT v)', 'median(n)', f'sum(n) FILTER (WHERE b)'], C([0, 1, 1, 2, 3]))
    text = f'SELECT {", ".join(names + [f"{a} a{i}" for i, a in enumerate(aggs)])} FROM {source} {C(["", "", "WHERE v > 0", "WHERE false"])} GROUP BY {", ".join(str(i + 1) for i in range(len(keys)))}'
    # Of a key that ROLLUP has twice, DuckDB shows a null for the one left out.
    if len(set(keys)) == len(keys) and R.random() < .1: text = text[:text.rindex('GROUP BY ')] + 'GROUP BY ROLLUP (' + ', '.join(str(i + 1) for i in range(len(keys))) + ')'
    if R.random() < .2: text += f' HAVING {C(["count(*) > 3", "min(n) > 5", "max(v) IS NOT NULL"])}'
    if R.random() < .15: text += f' ORDER BY {", ".join(str(i + 1) for i in R.sample(range(len(names) + len(aggs)), len(names) + len(aggs)))} LIMIT {C([1, 7])}'
    elif R.random() < .15: text = f'SELECT * FROM ({text}) WHERE k0 IS NOT NULL'
    return text
# Which of two equal zeros a group shows is up to the engine.
def plus(v): return '0.0' if v == '-0.0' else v
def same(x, y):
    if x == y: return True
    try: return float(x) == float(y) == 0 or abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)))
    except ValueError: return False
bad = fired = passed = 0
for _ in range(N):
    q = query(); want = None
    text = f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'
    try: want = sorted(['NULL' if v is None else plus(v) for v in r] for r in db.execute(text).fetchall())
    except duckdb.Error: pass
    run = lambda *o: subprocess.run([BIN, *o], capture_output=True, text=True, timeout=120)
    p, plain = run(text), run('--without', 'fewer-keys', text)
    rows = lambda r: sorted([plus(v) for v in g] or [''] for g in list(csv.reader(io.StringIO(r.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    alike = lambda a, b: len(a) == len(b) and all(len(x) == len(y) and all(map(same, x, y)) for x, y in zip(a, b))
    fired += run('explain ' + q).stdout.split('time_us')[0] != run('--without', 'fewer-keys', 'explain ' + q).stdout.split('time_us')[0]
    if p.returncode or plain.returncode:
        passed += 1
        if (p.returncode, p.stderr) != (plain.returncode, plain.stderr): bad += 1; print('BAD, not as without', q, p.stderr[:200], plain.stderr[:200])
    elif not alike(rows(p), rows(plain)) or want is not None and not alike(rows(p), want):
        bad += 1; print('BAD', q, [(g, w) for g, w in zip(rows(p), want or rows(plain)) if not all(map(same, g, w))][:2], len(rows(p)), len(rows(plain)), len(want or []))
print(f'{seed}: {N} queries, {bad} bad, {passed} fail, {fired} with fewer keys')
