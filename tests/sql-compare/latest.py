# latest.py BIN SEED N: random joins on keys and a range, grouped by the left side's columns, against DuckDB and `--without latest`: the last or first
# of the other table by moments, numbers and dates, with ties, nulls, repeated ids, filters, further bounds, a third table, and aggregates
# that need all pairs. Prints how many ran as a latest join.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-latest-'); db = duckdb.connect()
def null(e): return f'CASE WHEN hash(i, {R.randrange(99)}) % {C([3, 20])} = 0 THEN NULL ELSE {e} END' if C([0, 1]) else e
def h(n): return f'(hash(i, {R.randrange(10**6)}) % {n})::BIGINT'
def table(name, n, keys, span):
    cols = [f"{C(['i', 'i // 2', h(max(n // 3, 1))])} id", f'{null(h(keys))} k', f"{null(h(3))} k2", f'{null(h(span))} n', f"{null(f'make_timestamp({h(span)} * 1000000)')} t", f"{null(f'(DATE {chr(39)}2020-01-01{chr(39)} + {h(max(span // 50, 2))}::INT)')} d",
            f"{null(h(1000))} x", f"{null(f'{chr(39)}s{chr(39)} || {h(500)}')} s", f'{h(4)} f']
    db.execute(f"COPY (SELECT {', '.join(cols)} FROM range({n}) t(i)) TO '{T}/{name}.parquet' (ROW_GROUP_SIZE {C([2048, 122880])})")
    db.execute(f"CREATE VIEW {name} AS FROM '{T}/{name}.parquet'")
sizes = [(C([3, 60, 800]), C([0, 5, 900, 5000]), C([1, 4, 40]), C([5, 300, 100000])) for _ in range(4)]
for q, (a, b, k, s) in enumerate(sizes): table(f'a{q}', a, k, s); table(f'b{q}', b, k, s)
db.execute(f"COPY (SELECT i k, i % 3 w FROM range(40) t(i)) TO '{T}/c.parquet'")
def query():
    q = R.randrange(4); a, b = f"'{T}/a{q}.parquet' a", f"'{T}/b{q}.parquet' b"
    if C([0, 1]): a, b = b.replace(' b', ' a').replace('/b', '/a') if C([0, 0, 1]) else a, b
    by = C('nntd'); below = C([1, 1, 0]); late, early = ('max', 'min') if below else ('min', 'max'); down = 'DESC' if below else 'ASC'
    sign = C(['<=', '<']) if below else C(['>=', '>'])
    near = f'b.{by} {sign} a.{by}'
    on = C([['b.k = a.k'], ['b.k = a.k'], ['a.k = b.k', 'b.k2 = a.k2'], ['b.k = a.k + 1'], []]) + [near]
    if C([0, 0, 1]): on.append({'n': f"b.n {'>' if below else '<'} a.n {'-' if below else '+'} {R.randrange(1, 200)}", 't': f"b.t {'>=' if below else '<='} a.t {'-' if below else '+'} INTERVAL '{R.randrange(1, 90)}' MINUTE", 'd': f"b.d {'>=' if below else '<='} a.d {'-' if below else '+'} 7"}[by])
    if C([0] * 5 + [1]): on.append(C(['a.f = 1', 'b.x > 100']))
    if C([0] * 7 + [1]): on.append(C(['b.x < a.x', 'b.f <> a.f', f'b.{by} {sign} a.{by} - INTERVAL 1 DAY' if by == 't' else f'b.n <= a.n']))
    where = C([[], [], [], ['a.f = 1'], ['b.f < 2'], ['b.s IS NOT NULL'], ['a.f = 1', 'b.x > 100']])
    more = ''
    if C([0, 0, 0, 1]): more = f" JOIN '{T}/c.parquet' c ON c.k = a.k"; where = where + C([[], ['c.w > 0']])
    keep = lambda: C(['', '', '', ' FILTER (WHERE b.f = 1)', ' FILTER (WHERE b.x < 300)', ' FILTER (WHERE a.f > 0)', ' FILTER (WHERE b.f > 0 AND a.f < 3)', ' FILTER (WHERE b.x < a.x)'])
    # Only values that ties can't choose between.
    v = lambda: C(['b.x', 'b.s', 'b.f', 'a.x'])
    def pick():
        x = v(); y = x if C([0, 1, 1]) else C(['b.x', 'b.s'])
        return C([f'arg_{late}({x}, (b.{by}, {x}))', f'arg_{late}(b.{by}, b.{by})', f'first({x} ORDER BY b.{by} {down}, {x} NULLS LAST)', f'any_value({x} ORDER BY b.{by} {down}, {x})', f'arg_{late}({x}, (b.{by}, {x}, b.k))'])
    items = [C([f'{late}(b.{by})', pick()]) + keep() for _ in range(C([1, 1, 2, 3, 4]))]
    if C([0, 0, 1]): items.append(C(['max(a.x)', 'min(a.f)']) + keep())
    if C([0] * 7 + [1]): items.append(C(['count(*)', f'{early}(b.{by})', 'sum(b.x)', 'max(b.x)', 'count(DISTINCT b.x)']))
    keys = C(['a.id', 'a.id', 'a.id', 'a.id, a.x', f'a.id, a.{by}', 'a.f', 'a.id, b.f'])
    q = f"SELECT {keys}, {', '.join(items)} FROM {a}{(first := C([0, 1])) and more or ''} {C(['', '', 'LEFT '])}JOIN {b} ON {' AND '.join(on)}{'' if first else more}{' WHERE ' + ' AND '.join(where) if where else ''} GROUP BY {keys}"
    if C([0, 0, 0, 1]): q = f"SELECT o.id, o.x, l.* FROM {a.replace(' a', ' o')} LEFT JOIN ({q}) l ON l.id = o.id" if keys.startswith('a.id') and ', a.id' not in keys and keys == 'a.id' else q
    return q
def run(q, *opts):
    p = subprocess.run([BIN, *opts, q], capture_output=True, text=True, timeout=120)
    return p.stderr[:300] if p.returncode else sorted(tuple(r or ['']) for r in list(csv.reader(io.StringIO(p.stdout)))[1:])
bad = refused = fired = 0
for _ in range(N):
    q = query()
    try:
        n = len(db.execute(q).description)
        want = sorted(tuple('NULL' if v is None else v for v in w) for w in db.execute(f"SELECT {', '.join(f'c{i}::VARCHAR' for i in range(n))} FROM ({q}) t({', '.join(f'c{i}' for i in range(n))})").fetchall())
    except duckdb.Error as e: refused += 1; continue
    fires = ' latest ' in subprocess.run([BIN, 'EXPLAIN ' + q], capture_output=True, text=True).stdout; fired += fires
    opts = C([[], [], ['--workers', '1'], ['--memory', '4'], ['--without', 'keys']])
    got = run(q, *opts); plain = run(q, '--without', 'latest') if fires else got
    if got != want or plain != want:
        bad += 1
        print('BAD', 'latest' if got != want else '', 'plain' if plain != want else '', opts, fires, q, got if isinstance(got, str) else [x for x in zip(got, want) if x[0] != x[1]][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {fired} latest joins')
