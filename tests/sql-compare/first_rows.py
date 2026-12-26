# first_rows.py BIN SEED N: the first row or rows of each partition of 150,000 to 400,000 rows by row_number, rank, QUALIFY, DISTINCT ON and LATERAL, through
# subqueries that rename or compute columns, with one null in the order of a partition, null values, filters before and after, joins on the
# partition key and one or more other columns, against DuckDB. It prints how many keep the row's values in the group.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-first-'); db = duckdb.connect()
for k, (n, parts) in enumerate([(150_000, 900), (400_000, 20_000), (200_000, 7), (160_000, 90_000)]):
    # Within a partition `o`, `ts` and `x` are different, and its first row has null for them, but not in the partition of null, which unites several.
    db.execute(f"""COPY (SELECT n::INTEGER n, CASE WHEN p % 50 <> 3 THEN p::INTEGER END k, ('p' || p % 97) s, CASE WHEN n >= {parts} OR p % 50 = 3 THEN (n * 7919 % 1000003)::BIGINT END o, CASE WHEN n >= {parts} OR p % 50 = 3 THEN TIMESTAMP '2026-01-01' + INTERVAL 1 SECOND * (n * 7919 % 1000003) END ts,
        CASE WHEN n >= {parts} OR p % 50 = 3 THEN (n * 7919 % 1000003) / 8.0 END x, CASE WHEN n % 3 <> 0 THEN n % 1000 END v, (n % 500)::DECIMAL(9, 2) m, (n % 77)::DECIMAL(25, 3) w, n % 2 = 0 b, 'text ' || n % 300 t, DATE '2026-01-01' + (n % 90)::INTEGER d FROM (SELECT n, n * 31 % {parts} p FROM range({n}) r(n)) ORDER BY n) TO '{T}/t{k}.parquet'""")
def query():
    t = f"'{T}/t{C([0, 0, 1, 1, 2, 3])}.parquet'"
    key = C(['k', 'k', 'k', 'k, s'])
    order = C(['o', 'ts', 'ts', 'x']) + C([' DESC', ' DESC', '', ' DESC NULLS FIRST', ' DESC NULLS LAST', ' NULLS FIRST', ' NULLS LAST'])
    some = R.sample(['v', 'v', 'm', 'b', 'd', 'w', 't', 'n', 'x'], C([1, 1, 1, 1, 2, 3])); some = list(dict.fromkeys(some))
    where = C(['', '', '', ' WHERE n % 5 <> 1', ' WHERE v > 500', ' WHERE k < 400', ' WHERE k IS NOT NULL'])
    after = C(['', '', '', ' AND k < 100', f' AND {some[0]} IS NOT NULL'])
    kind = C(['row', 'row', 'named', 'named', 'computed', 'qualify', 'on', 'lateral', 'joined'])
    wanted = C(['r = 1', 'r = 1', 'r = 1', 'r <= 1', 'r <= 3', 'r = 2'])
    rank = f'{C(["row_number", "row_number", "rank", "dense_rank"])}() OVER (PARTITION BY {key} ORDER BY {order}) r'
    cols = ', '.join(some)
    if kind == 'row': return f'SELECT {key}, {cols}{C(["", ", " + order.split()[0]])} FROM (SELECT *, {rank} FROM {t}{where}) WHERE {wanted}{after}'
    if kind == 'named':
        o = order.split()[0]
        return f'SELECT * FROM (SELECT kk, {", ".join("c_" + c for c in some)}, row_number() OVER (PARTITION BY kk ORDER BY oo{order[len(o):]}) r FROM (SELECT k kk, {o} oo, {", ".join(f"{c} c_{c}" for c in some)} FROM {t}{where})) WHERE {wanted}{after.replace(" k ", " kk ").replace(some[0] + " IS", "c_" + some[0] + " IS")}'
    if kind == 'computed': return f'SELECT * FROM (SELECT k, {C(["v + 1", "coalesce(v, -1)", "m * 2", "n % 10", "upper(t)"])} y, {rank} FROM {t}{where}) WHERE {wanted}'
    if kind == 'qualify': return f'SELECT {key}, {cols} FROM {t}{where} QUALIFY row_number() OVER (PARTITION BY {key} ORDER BY {order}) {C(["= 1", "= 1", "<= 2"])}'
    if kind == 'on': return f'SELECT DISTINCT ON ({key}) {key}, {cols} FROM {t}{where} ORDER BY {key}, {order}'
    if kind == 'lateral': return f'SELECT c.k, l.* FROM (SELECT DISTINCT k FROM {t} WHERE n < {C([10, 3000, 1000000])}) c{C([", LATERAL", " LEFT JOIN LATERAL"])} (SELECT {cols} FROM {t} q WHERE q.k = c.k ORDER BY {order} LIMIT {C([1, 1, 2])}) l'
    return f'SELECT c.n, a.* FROM (SELECT k, n FROM {t} WHERE n < {C([50, 2000])}) c JOIN (SELECT {key}, {cols.replace("n", "n nn") if "n" in some else cols}, {rank} FROM {t}{where}) a ON a.k = c.k WHERE a.{wanted}'
def same(x, y):
    if x == y: return True
    try: return abs(float(x) - float(y)) <= 1e-9 * max(abs(float(x)), abs(float(y)), 1)
    except ValueError: return False
bad = refused = fired = 0
for _ in range(N):
    q = query()
    if ' LEFT JOIN LATERAL' in q: q += ' ON true'
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({q}) z'
    try: want = sorted(['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; continue
    p = subprocess.run([BIN, '--stats', *C([[], [], ['--workers', '1'], ['--memory', '20']]), q], capture_output=True, text=True, timeout=120)
    fired += 'are kept in their groups' in p.stdout + p.stderr
    plain = subprocess.run([BIN, q], capture_output=True, text=True, timeout=120)
    got = sorted(g or [''] for g in list(csv.reader(io.StringIO(plain.stdout)))[1:] if not (g and g[0].startswith('time_us=')))
    if p.returncode or plain.returncode or len(got) != len(want) or not all(len(g) == len(w) and all(map(same, g, w)) for g, w in zip(got, want)):
        bad += 1; print('BAD', q, plain.stderr[:300], [x for g, w in zip(got, want) for x in zip(g, w) if not same(*x)][:3], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB, {fired} keep the first rows in their groups')
sys.exit(bad > 0)
