# counted_quantiles.py BIN SEED N: random quantiles by group against DuckDB, of columns whose files show few values and of others: numbers,
# decimals, dates and moments with nulls, one or several keys of different types, several shares, other aggregates beside them, HAVING, WHERE
# and ORDER BY. Each runs with and without lists taken apart (`--without gather`), and some with 4 MB of memory.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-counted-'); db = duckdb.connect()
tables = []
for k, n in enumerate([0, 1, 900, 60000, 400000]):
    v = lambda: C(['i % 10', 'i * 7919 % 100', '5 - i % 11', '-(i % 3) * 20', 'CASE WHEN i % 100 < 97 THEN 5 ELSE i % 60 END', '42', 'i * 31 % 4001', '(i * 7919) % 1000003'])
    null = lambda e: f'CASE WHEN i % {C([2, 17])} = 0 THEN NULL ELSE {e} END' if C([0, 0, 1]) else e
    cols = [f'({null(v())})::BIGINT a', f'({null(v())})::INTEGER b', f"({null(f'DATE {chr(39)}2020-01-01{chr(39)} + ({v()})::INT')})::DATE c", f'{null(f"make_timestamp(({v()})::BIGINT)")} d',
            f'(({null(v())}) / 100)::DECIMAL(12,2) e', f'(({null(v())}) % 100)::TINYINT f', f'({null(v())})::DOUBLE g', f'({null("i * 13 % 7")})::INTEGER k', f"'g' || ({null('i * 11 % 23')}) t", 'i % 50000 u']
    db.execute(f"COPY (SELECT i, {', '.join(cols)} FROM range({n}) t(i)) TO '{T}/t{k}.parquet' (ROW_GROUP_SIZE {C([10000, 122880])})")
    tables.append(f"'{T}/t{k}.parquet'")
def share(): return C(['0.5', '0', '1', '0.25', '0.9', '0.99', '0.0001', str(round(R.random(), 3))])
def quantile(c):
    some = '[' + ', '.join(share() for _ in range(C([1, 2, 5, 18]))) + ']'
    return C([f'median({c})', f'quantile_cont({c}, {share()})', f'quantile_disc({c}, {share()})', f'quantile_cont({c}, {some})', f'quantile_disc({c}, {some})', f"percentile_cont({share()}) WITHIN GROUP (ORDER BY {c}{C(['', ' DESC'])})"])
def query():
    t = C(tables + tables[2:] * 2); c = C('aabbccddeeffg')
    keys = C([['k'], ['k'], ['t'], ['t'], ['k', 't'], ['f'], ['u'], ['k % 3'], ['a'], [c]])
    items = [quantile(c if C([1, 1, 1, 0]) else C('abf')) for _ in range(C([1, 1, 2, 3]))]
    items += R.sample(['count(*)', 'count(b)', 'sum(a)', 'sum(e)', 'min(d)', 'max(c)', 'avg(b)', 'avg(e)', 'count(*) FILTER (WHERE b > 5)', 'sum(f) FILTER (WHERE false)', 'bool_or(a > 3)', 'max(t)', 'count(DISTINCT b)', 'stddev(b)'], C([0, 0, 1, 1, 2, 4]))
    if C([0, 0, 0, 1]): items.append('median(b) - 2 * min(b)')
    if C([0, 0, 0, 0, 1]): items.append('median(b) FILTER (WHERE a > 5)')
    # Windows, read or not, below the groups.
    if C([0, 0, 0, 1]): t = f"(SELECT *, {C(['sum(a) OVER (PARTITION BY k)', 'row_number() OVER (ORDER BY i)'])} w FROM {t}) q"; items.append('max(w)') if C([0, 1]) else 0
    if C([0] * 7 + [1]): items = ['count(*)']
    where = C(['', '', '', 'WHERE i % 3 = 1', 'WHERE b > 2', 'WHERE false'])
    having = C(['', '', '', 'HAVING count(*) > 100', 'HAVING median(b) > 3', f'HAVING {quantile("f").split(", [")[0]} IS NOT NULL' if c != 'f' else '', 'HAVING sum(b) > 10 AND median(b) < 50'])
    if having.count('(') != having.count(')'): having = ''
    out = [f'{e} x{i}' for i, e in enumerate(keys + items)]
    return f"SELECT {', '.join(out)} FROM {t} {where} GROUP BY {', '.join(keys)} {having}{C(['', '', ' ORDER BY 1, 2 LIMIT 5']) if len(keys) == 1 and '[' not in out[1] else ''}"
def same(x, y):
    if x == y: return True
    if x[:1] == '[' and y[:1] == '[':
        p, q = x[1:-1].split(', '), y[1:-1].split(', ')
        return len(p) == len(q) and all(map(same, p, q))
    try: return x.lower() == y.lower() or abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)))
    except ValueError: return False
def rows(all, keys): return sorted(all, key=lambda r: r[:keys])
def run(q, more):
    p = subprocess.run([BIN, *more, q], capture_output=True, text=True, timeout=300)
    return p.returncode, [g or [''] for g in list(csv.reader(io.StringIO(p.stdout)))[1:]], p.stderr
bad = refused = 0
for _ in range(N):
    q = query(); keys = q.split(' FROM ')[0].count(' x') and len(q.split('GROUP BY ')[1].split(' HAVING')[0].split(' ORDER')[0].split(', '))
    try:
        names = [d[0] for d in db.execute(q).description]
        want = rows([['NULL' if v is None else v for v in w] for w in db.execute(f"SELECT {', '.join(f'{n}::VARCHAR' for n in names)} FROM ({q}) t").fetchall()], keys)
    except duckdb.Error: refused += 1; continue
    for more in [C([[], [], ['--memory', '4'], ['--workers', '1']]), ['--without', 'gather']]:
        code, got, err = run(q, more); got = rows(got, keys)
        if code or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
            bad += 1; print('BAD', more, q, err[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
