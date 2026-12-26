# lists_apart.py BIN SEED N: lists, strings and quantiles with a FILTER or without beside other aggregates, by no, one or two keys, against DuckDB: nulls and
# texts as keys, groups that lose all rows, HAVING, ORDER BY, values computed of lists, and sources that are cheap to read twice or not.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-apart-'); db = duckdb.connect()
for k, n in enumerate([0, 3, 5000, 60000, 600000]):
    db.execute(f"""COPY (SELECT i, CASE WHEN i % 7 <> 2 THEN i % 7 END g, CASE WHEN i % 11 <> 0 THEN i * 7919 % 1000 END v, (i * 31 % 977) / 7.0 d, CASE WHEN i % 5 <> 0 THEN 'e' || i % 13 END s,
        TIMESTAMP '2026-01-01' + INTERVAL 1 MINUTE * i AS ts, i % 3 = 0 b, (i * 37 % 1009)::DECIMAL(12, 2) m, 'u' || i % 20011 u FROM range({n}) t(i)) TO '{T}/t{k}.parquet' (ROW_GROUP_SIZE {C([2048, 20000])})""")
KEYS = ['g', 'g', 's', 's', 'b', 'v', 'm', 'i % 5', "date_trunc('day', ts)", 'ts::DATE', 'extract(hour FROM ts)', 'd', 'upper(s)', 'u', 'i', 'CASE WHEN g < 3 THEN 1 ELSE 0 END', 'coalesce(g, -1)']
def condition(): return C([f"s = 'e{R.randrange(15)}'", f"s = 'e{R.randrange(15)}'", f'v = {R.randrange(1000)}', f's IN (\'e1\', \'e{R.randrange(15)}\')', f'v < {R.randrange(1000)}', f'i >= {R.randrange(6000)}', f'v BETWEEN 100 AND {R.randrange(100, 900)}',
    'b', 'v IS NULL', 's IS NOT NULL', "s LIKE '%1'", 'false', f's = \'e3\' AND g = {R.randrange(8)}', f'g = {R.randrange(8)}', 'v / g > 100', f"ts::DATE = DATE '2026-01-0{R.randrange(1, 9)}'"])
def listed(c):
    f = f' FILTER (WHERE {c})' if c else ''
    c = c or 'i IS NOT NULL'
    return C([f'quantile_cont(d, 0.95){f}', f'quantile_cont(d, 0.95){f}', f'median(i){f}', f'quantile_disc(v, 0.3){f}', f'list(i ORDER BY i DESC){f}', f'len(list(i ORDER BY i){f})', f'coalesce(len(list(i){f}), -1)', f"string_agg(s, ',' ORDER BY i){f}", f'list(DISTINCT v ORDER BY v){f}',
        f'mad(i){f}', f'entropy(v){f}', f'list_sum(list(i){f})', f'median(CASE WHEN {c} THEN i END)', f'quantile_cont(d, [0.1, 0.9]){f}', f'round(quantile_cont(d, 0.5){f}, 1) + 1', f'quantile_cont(d, 0.5){f} IS NULL', f'histogram(g){f}'])
def plain(): return C(['count(*)', 'count(*)', 'count(v)', 'sum(i)', 'max(ts)', 'min(s)', 'avg(v)', 'count(DISTINCT v)', f'sum(i) FILTER (WHERE {condition()})', f'count(*) FILTER (WHERE {condition()})', 'median(v)', 'arg_max(s, i)', 'bool_or(b)', 'max(u)', 'count(DISTINCT s)', 'min(u) FILTER (WHERE b)'])
def query():
    t = f"'{T}/t{C([0, 1, 2, 2, 3, 3, 3, 4])}.parquet'"
    source = C([t] * 6 + [f'(SELECT * FROM {t} UNION ALL SELECT * REPLACE (i + 100000 AS i) FROM {t})', f'{t} JOIN (SELECT range g, range % 3 w FROM range(5)) USING (g)', f'(SELECT * REPLACE (v + 1 AS v) FROM {t} WHERE g > 1)', f"(SELECT * FROM {t} WHERE s LIKE '%2')"])
    c, items = condition() if R.random() < .6 else None, []
    for _ in range(C([1, 1, 1, 2, 3])): items.append(listed(c if c is None or R.random() < .6 else condition()))
    for _ in range(C([0, 1, 1, 2, 3])): items.append(plain())
    R.shuffle(items)
    keys = R.sample(KEYS, C([0, 1, 1, 1, 1, 2]))
    if len(keys) == 2 and R.random() < .2: keys[1] = keys[0]
    where = C(['', '', '', 'WHERE i % 3 = 1', 'WHERE v > 100', 'WHERE false', f'WHERE {condition()}'])
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{x} a{i}" for i, x in enumerate(items)])} FROM {source} {where}'
    if keys: text += ' GROUP BY ' + C([', '.join(str(i + 1) for i in range(len(keys))), ', '.join(keys)])
    if keys and R.random() < .06: text = text.replace('GROUP BY ', 'GROUP BY ROLLUP (') + ')'
    text += C(['', '', '', f' HAVING count(*) > {C([1, 5, 100])}', f' HAVING {listed(c)} IS NOT NULL', f' HAVING median(i) FILTER (WHERE {c or True}) > {R.randrange(3000)}'])
    if R.random() < .1: return f'WITH q AS ({text}) SELECT * FROM q WHERE a0 IS NOT NULL UNION ALL SELECT * FROM q WHERE a0 IS NULL'
    return text
def same(x, y):
    if x == y: return True
    try: return x.lower() == y.lower() or abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1e-3)
    except ValueError: return False
bad = refused = apart = 0
for _ in range(N):
    q = query()
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall())
    except duckdb.Error: refused += 1; continue
    ours = f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'
    how = C([[], [], ['--workers', '1'], ['--memory', '2']])
    p = subprocess.run([BIN, *how, ours], capture_output=True, text=True, timeout=120)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    plans = [subprocess.run([BIN, *o, 'explain ' + q], capture_output=True, text=True).stdout.count(' scan ') for o in ([], ['--without', 'lists-apart'])]
    apart += plans[0] > plans[1]
    if p.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', how, q, p.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {apart} with a scan of their own for the lists')
sys.exit(bad > 0)
