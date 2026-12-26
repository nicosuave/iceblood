# early_unnest.py BIN SEED N: groupings over UNPIVOT and over rows repeated by a constant list, against DuckDB: nulls, repeated names, WHERE before and
# after, conditions that read the element, conversions that fail for rows that a filter drops, HAVING, keys of the table, empty tables.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
csv.field_size_limit(1 << 30)
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-unnest-'); db = duckdb.connect()
for k, n in enumerate([0, 1, 40, 30000]):
    db.execute(f"""COPY (SELECT n, n % 7 g, CASE WHEN n % 5 <> 0 THEN n * 37 % 200 - 100 END a, CASE WHEN n % 3 <> 0 THEN n * 7919 % 650 END b, CASE WHEN n % 11 = 0 THEN n % 50 END c, NULL::BIGINT z, n / 8.0 d, CASE WHEN n % 4 <> 0 THEN (n * 13 % 1000)::DOUBLE END f,
        CASE WHEN n % 6 <> 0 THEN 'x' || n % 9 END s, CASE WHEN n % 13 <> 0 THEN (n % 17)::VARCHAR ELSE 'none' END t, DATE '2026-01-01' + (n % 90)::INTEGER AS day FROM range({n}) r(n)) TO '{T}/t{k}.parquet'""")
def table(): return f"'{T}/t{C([0, 1, 2, 2, 3, 3, 3])}.parquet'"
def aggregates(v, text):
    kinds = ['count(*)', f'count({v})', f'min({v})', f'max({v})', f'count(DISTINCT {v})', f'any_value(g % 1)', 'sum(n)', 'max(s)', f'arg_max(n, n) FILTER (WHERE {v} IS NOT NULL)']
    if not text: kinds += [f'sum({v})'] * 4 + [f'avg({v})', f'sum({v} + 1)', f'sum({v}) FILTER (WHERE {v} > 10)', f'median({v})', f'round(stddev({v}), 6)', f'sum(CASE WHEN {v} > 5 THEN 1 ELSE 0 END)', f'sum(100 / {v})', f'bit_xor(n)']
    else: kinds += [f'max(length({v}))', f"count(*) FILTER (WHERE {v} LIKE '%1')", f'sum({v}::INTEGER)', f'sum(TRY_CAST({v} AS INTEGER))']
    return [C(kinds) for _ in range(C([0, 1, 1, 2, 3, 5]))]
def unpivoted():
    text = R.random() < .25
    columns = R.sample(['s', 't'] if text else ['a', 'b', 'c', 'z', 'd', 'f'], 2 if text else C([1, 2, 3, 3, 4, 6]))
    rest = 'n, g, day, s AS s' if not text else 'n, g, day'
    on = [f'{c} AS {C(["p", "q", c])}' if R.random() < .2 else c for c in columns]
    inner = f'SELECT * FROM {table()} {C(["", "", "WHERE n % 3 = 1", "WHERE a > 0", "WHERE false"])}'
    if text: inner = f'SELECT n, g, day, s, t FROM ({inner})'
    source = f'(UNPIVOT {C(["", "INCLUDE NULLS "]) if R.random() < .5 else ""}({inner}) ON {", ".join(on)} INTO NAME k VALUE v)'
    source = source.replace('UNPIVOT INCLUDE NULLS (' + inner + ')', '(' + inner + ') UNPIVOT INCLUDE NULLS') if 'INCLUDE' in source else source
    if 'INCLUDE' in source: source = f'({inner}) UNPIVOT INCLUDE NULLS (v FOR k IN ({", ".join(on)}))'
    if text: kinds = [x for x in aggregates('v', True) if x != 'max(s)']
    else: kinds = aggregates('v', False)
    keys = C([['k'], ['k'], ['k'], ['g', 'k'], ['k', 'g'], ['k', 'day'], ['upper(k)'], ['length(k)'], ['k', 'v'], ['g'], ["k || '!'", 'n % 3'], ["CASE WHEN k = 'a' THEN 1 ELSE 2 END"], []])
    where = C(['', '', '', "WHERE k <> 'a'", "WHERE k IN ('a', 'b', 's')", 'WHERE v IS NOT NULL', 'WHERE v > 20' if not text else "WHERE v <> 'none'", 'WHERE n % 2 = 0', "WHERE k = 'a' AND g < 3", "WHERE k = 'nothing'"])
    return source, keys, kinds, where
def repeated():
    items, v = C([(['1', '7', '30'], 'n % 40'), (['1', '7', '30'], 'n % 40'), (['1', '2', '2'], 'a'), (["'x1'", "'x2'", "'y'"], 's'), (["DATE '2026-01-05'", "DATE '2026-02-01'"], 'day'), (['0', 'NULL', '3'], 'a'), (['1.5', '2.25'], 'g'), (['5'], 'g'), ([str(i) for i in range(20)], 'n % 25')])
    source = f'{table()} t, unnest([{", ".join(items)}]) u(e)'
    where = C(['', f'WHERE {v} < e', f'WHERE {v} >= e', f'WHERE {v} = e', f'WHERE {v} <= e AND g > 2', f'WHERE {v} < e AND t <> \'none\' AND t::INTEGER > 3', 'WHERE e IS NOT NULL'])
    keys = C([['e'], ['e'], ['e'], ['e', 'g'], ['e', 's'], ['g'], ['e::VARCHAR'], ['e', 'n']])
    kinds = [C(['count(*)', 'count(*)', 'sum(a)', 'max(s)', 'avg(d)', 'count(DISTINCT g)', 'min(e)', f'count(*) FILTER (WHERE {v} > e)', 'sum(t::INTEGER)', 'sum(TRY_CAST(t AS INTEGER))', 'max(day)', 'list(n ORDER BY n)', 'approx_count_distinct(g) > 0', 'arg_min(a, n)']) for _ in range(C([0, 1, 2, 4]))]
    return source, keys, kinds, where
def written():
    # The same without UNPIVOT: VALUES or a UNION ALL that reads the row, lists side by side, a join with literal rows or a series.
    text = R.random() < .2
    columns = [C(['s', 't', 'NULL', "'k'", 'upper(s)']) for _ in range(2)] if text else [C(['a', 'b', 'c', 'z', 'd', 'f', 'a + 1', 'NULL', '7', 'a::DOUBLE']) for _ in range(C([1, 2, 3, 3, 5]))]
    names = [f"'{C(['p', 'q', 'r'])}'" if R.random() < .1 else f"'m{i}'" for i in range(len(columns))]
    pairs = list(zip(names, columns)); t = table(); form = R.randrange(6); v = 'v'
    if form == 0: source = f'{t} t, LATERAL (VALUES {", ".join(f"({n}, {c})" for n, c in pairs)}) u(k, v)'
    elif form == 1: source = f'{t} t LEFT JOIN LATERAL (VALUES {", ".join(f"({n}, {c})" for n, c in pairs)}) u(k, v) ON {C(["true", "true", "v IS NOT NULL", "g > 2"])}'
    elif form == 2: source = f'{t} t, LATERAL ({" UNION ALL ".join(f"SELECT {n} k, {c} v" + C(["", "", "", "", " WHERE g < 4"]) for n, c in pairs)}) u'
    elif form == 3: source = f'(SELECT n, g, s, t, day, unnest([{", ".join(names[:C([9, 9, 1])])}]) k, unnest([{", ".join(columns)}]) v FROM {t})'
    elif form == 4:
        rows, v = [(f"'r{i}'", str(i * 5), C([str(i * 5 + C([5, 5, 9])), 'NULL'])) for i in range(C([2, 3, 6, 7, 12]))], 'n % 60'
        source = f'{t} t {C(["JOIN", "JOIN", "LEFT JOIN"])} (VALUES {", ".join(f"({x})" for x in map(", ".join, rows))}) u(k, lo, hi) ON {C(["n % 60 >= lo AND n % 60 < hi", "a > lo", "g = lo", "a >= lo OR b < hi", "n % 60 >= lo AND g < 5"])}'
    else: source, v = f'{t} t, {C(["range(3)", "generate_series(1, 4)", "range(9, 0)", "range(5, 50, 20)"])} r(k)', 'CASE WHEN k = 0 THEN a WHEN k = 1 THEN b ELSE d END'
    kinds = [x for x in aggregates(v, text) if form != 3 or 'any_value' not in x]
    keys = C([['k'], ['k'], ['k'], ['g', 'k'], ['k', 's'], ['g'], [], ['k', 'n % 3']])
    return source, keys, kinds, C(['', '', '', 'WHERE n % 2 = 0', 'WHERE g < 3', f'WHERE ({v}) IS NOT NULL', "WHERE k::VARCHAR <> 'm1'"])
def query():
    source, keys, kinds, where = C([unpivoted, unpivoted, repeated, written, written, written])()
    kinds = kinds or ([] if keys else ['count(*)'])
    text = f'SELECT {", ".join([f"{k} k{i}" for i, k in enumerate(keys)] + [f"{e} a{i}" for i, e in enumerate(kinds)])} FROM {source} {where}'
    if keys: text += ' GROUP BY ' + ', '.join(str(i + 1) for i in range(len(keys)))
    if keys and R.random() < .05: text = text.replace('GROUP BY 1', 'GROUP BY ALL') if len(keys) == 1 else text
    if keys and R.random() < .15: text += ' HAVING count(*) > ' + C(['1', '100'])
    if keys and R.random() < .15: text += f' ORDER BY ALL LIMIT {C([1, 5])}'
    if keys and R.random() < .1: text = f'SELECT k0, count(*) FROM ({text}) GROUP BY 1'
    return text
def same(x, y):
    if x == y or x.strip('-') == y.strip('-') == 'nan': return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
def ours(q, *how):
    p = subprocess.run([BIN, *how, f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'], capture_output=True, text=True, timeout=120)
    return p, sorted(g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
bad = refused = fired = failed = 0
for _ in range(N):
    q = query(); over = False
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z').fetchall())
    except duckdb.ConversionException: over = True
    except duckdb.Error: refused += 1; continue
    p, got = ours(q, *C([[], ['--workers', '1']]))
    plans = [subprocess.run([BIN, *o, 'explain ' + q], capture_output=True, text=True).stdout.split('time_us')[0] for o in ([], ['--without', 'early-groups'])]
    fired += plans[0] != plans[1]
    if over or p.returncode:
        plain, rows = ours(q, '--without', 'early-groups')
        # DuckDB may not compute what nothing reads, and so not fail.
        failed += p.returncode != 0
        if (p.returncode, p.stderr, got) != (plain.returncode, plain.stderr, rows): bad += 1; print('BAD, not as without', q, p.stderr[:200], plain.stderr[:200])
        continue
    if len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {failed} failed with and without, {fired} rewritten')
sys.exit(bad > 0)
