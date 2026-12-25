"""join_forms.py BIN SEED N [OPTIONS...]: joins by every spelling against DuckDB: JOIN BY (TYPE ..), USING and NATURAL, ASOF by numbers, texts, wide decimals, intervals, times and dates, conditions that name an earlier FROM item,
a text beside a unique number; over 0 to 70,000 rows with NULLs and repeats, below groupings, filters, more joins and ordered subqueries with a LIMIT or row_number()."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-forms-'); db = duckdb.connect()


def table(name, n):
    """id is unique but for some repeats and NULLs, the others have few or many values."""
    many = C([3, 40, 1000, max(n, 1)]); gone = C([0, 7, 50])
    null = lambda e: f'case when hash(i, {R.randrange(99)}) % {gone} = 0 then null else {e} end' if gone else e
    db.execute(f"""copy (select {null(C(['i', 'i', 'i', f'i % {many}', 'i * 3']))}::bigint id, {null(f"'http://site/' || (i * 7 % {many}) || '/page'")} url, {null(f'(i * 13 % {many})')}::int k, {null(f"chr((97 + i % 5)::int) || (i * 3 % {many})")} s,
        {null(f'(i * 31 % {many})')}::hugeint::decimal(38, 0) * 100000000000000000000 w, {null(f"time '00:00:00' + to_seconds(i * 11 % {many})")} v, {null(f"timestamp '2026-01-01' + to_seconds(i * 17 % {many})")} t, {null(f"date '2026-01-01' + (i * 5 % {many})::int")} d,
        {null(f'(i * 19 % {many}) / 4.0')}::double f, i n from range({n}) r(i)) to '{T.name}/{name}.parquet' (row_group_size {C([2048, 20000])})""")


KINDS = ['JOIN', 'LEFT JOIN', 'RIGHT JOIN', 'FULL JOIN', 'SEMI JOIN', 'ANTI JOIN']
BY = {'INNER': 'JOIN', 'LEFT': 'LEFT JOIN', 'RIGHT': 'RIGHT JOIN', 'FULL': 'FULL JOIN', 'SEMI': 'SEMI JOIN', 'ANTI': 'ANTI JOIN', 'RIGHT_SEMI': None, 'RIGHT_ANTI': None}
def total(sides, extra=''): return ', '.join(['count(*) c'] + [f'{C(["count", "sum", "max", "min"])}({s}.{C("nk")})' for s in sides] + [f'max({C(sides)}.{C(["url", "s", "t", "w"])})', f'count({C(sides)}.{C(["id", "url", "s", "v"])})'] + ([extra] if extra else []))
def more(a, b): return C(['', '', '', f' AND {a}.k <> {b}.k', f' AND {a}.s < {b}.s', f' AND {a}.url <> {b}.url', f' AND {a}.k % 3 = 0', f" AND {b}.s > 'b'", f' AND length({a}.url) <= length({b}.url)'])
def where(sides): return C(['', '', f' WHERE {sides[0]}.k % 5 > 0', f' WHERE {sides[-1]}.url IS NOT NULL', f" WHERE {sides[-1]}.s LIKE 'a%' OR {sides[0]}.id < 50"])


def query():
    a, b = f"'{T.name}/{C('pqr')}.parquet' a", f"'{T.name}/{C('pqr')}.parquet' b"; shape = R.random()
    on = C(['a.id = b.id', 'a.id = b.id AND a.url = b.url', 'a.id = b.id AND a.url = b.url', 'a.id = b.id AND a.s = b.s AND a.url = b.url', 'a.n = b.n AND a.url = b.url', 'a.id = b.k AND a.url = b.url', 'a.id = b.id AND a.w = b.w', 'a.n = b.n AND a.v = b.v', 'a.n = b.n AND a.url IS NOT DISTINCT FROM b.url', 'a.n = b.n AND a.s COLLATE NOCASE = b.s']) + more('a', 'b')
    if shape < .3:
        kind = C(KINDS); sides = ['a'] if kind[:4] in ('SEMI', 'ANTI') else ['a', 'b']
        if R.random() < .3: return f"SELECT {C(sides)}.{C('ks')} g, {total(sides)} FROM {a} {kind} {b} ON {on}{where(sides)} GROUP BY 1"
        return f'SELECT {total(sides)} FROM {a} {kind} {b} ON {on}{where(sides)}'
    if shape < .45:
        kind = C(list(BY)); sides = ['b'] if kind.startswith('RIGHT_') else ['a'] if kind in ('SEMI', 'ANTI') else ['a', 'b']
        return f'SELECT {total(sides)} FROM {a} JOIN BY (TYPE {kind}) {b} ON {on}{where(sides)}'
    if shape < .7:
        c = C(['s', 'url', 'w', 'v', 't', 'd', 'f', 'k', 'id', 'n']); op = C(['>=', '>', '<=', '<']); by = C(['', 'a.k % 7 = b.k % 7 AND ', 'a.s = b.s AND ', 'a.url = b.url AND '])
        if R.random() < .1: return f"SELECT count(*), count(b.k), max(b.k), min(b.k), sum(b.k) FROM {a} ASOF {C(['JOIN', 'LEFT JOIN'])} {b} ON to_minutes(a.k) {op} to_minutes(b.k)"
        # Of equal values either row may come, so only the value is looked at.
        return f"SELECT count(*), count(b.{c}), max(b.{c}), min(b.{c}), {'sum(a.n)' if c in 'suvwtd' or c == 'url' else f'sum(b.{c})'}, count(DISTINCT b.{c}) FROM {a} ASOF {C(['JOIN', 'LEFT JOIN'])} {b} ON {by}a.{c} {op} b.{c}"
    if shape < .85:
        third = f"'{T.name}/{C('pqr')}.parquet' r"
        return C([f"SELECT {total(['x', 'a', 'r'])} FROM (SELECT * FROM {a} WHERE n < {C([1, 5, 30])}) x, {a} {C(['JOIN', 'LEFT JOIN'])} {third} ON r.n = x.n AND a.n = r.n", f"SELECT count(*), sum(a.n), sum(r.n) FROM (SELECT * FROM {a} WHERE n < 20) x, {a} {C(['JOIN', 'LEFT JOIN'])} {third} ON r.id = x.k AND a.id = r.id",
            f'SELECT count(*), sum(n), max(url) FROM {a} JOIN {b} USING (n, url)'.replace('sum(n)', 'sum(a.k + b.k)'), f'SELECT count(*), sum(n), sum(id) FROM {a} NATURAL {C(["JOIN", "LEFT JOIN", "FULL JOIN"])} {b}', f"SELECT {total(['a', 'b'])} FROM {a} {C(KINDS[:4])} {b} USING ({C(['id', 'n', 'n, s', 'n, url', 'id, url'])})"])
    o = f"SELECT * FROM {a} ORDER BY {C(['url', 's', 'k', 'w', 'v'])} {C(['', 'DESC '])}{C(['NULLS FIRST', 'NULLS LAST'])}, n"
    return C([f'SELECT * FROM ({o}) x LIMIT {C([1, 5, 40])}', f'WITH o AS ({o}) SELECT * FROM o LIMIT {C([1, 5, 40])} OFFSET {C([0, 3, 1000])}', f'SELECT n, j FROM (SELECT n, row_number() OVER () j FROM ({o}) x) y WHERE j <= 30',
        f'SELECT count(*), sum(x.n), max(b.url) FROM (SELECT * FROM ({o}) z LIMIT {C([5, 300])}) x LEFT JOIN {b} ON x.n = b.n AND x.url = b.url', f'SELECT n, k FROM ({o}) x WHERE k % 2 = 0 LIMIT 9', f'SELECT n, url FROM (SELECT n, url FROM ({o}) x) y LIMIT 9'])


def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr[:300] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
def near(a, b):
    try: return a == b or abs(float(a) - float(b)) <= 1e-9 * abs(float(b))
    except ValueError: return False
refused = bad = asked = big = 0; ROUND = 50
for done in range(0, N, ROUND):
    for t in 'pqr': table(t, C([0, 1, 30, 3000, 20000, 70000]))
    todo = []
    for _ in range(min(ROUND, N - done)):
        q = query()
        # A repeated key on both sides makes too many pairs to wait for.
        timer = __import__('threading').Timer(4, db.interrupt); timer.start()
        try: todo.append((q, sorted([['NULL' if v is None else str(v) for v in r] for r in db.execute(f'SELECT COLUMNS(*)::varchar FROM ({q})').fetchall()])))
        except duckdb.InterruptException: big += 1
        except duckdb.Error as e: refused += 1; print('DUCKDB', str(e)[:150], q) if 'REFUSED' in os.environ else None
        timer.cancel()
    with ThreadPoolExecutor(3) as pool:
        for (q, want), got in zip(todo, pool.map(lambda x: ours(f'SELECT COLUMNS(*)::varchar FROM ({x[0]})'), todo)):
            asked += 1
            if got == want or not isinstance(got, str) and len(got) == len(want) and all(near(a, b) for x, y in zip(got, want) for a, b in zip(x, y)): continue
            bad += 1
            if bad <= 12: print('BAD', q, '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:2], [a for a in want if a not in got][:2], len(got), len(want)), flush=True)
print(f'{SEED}: {asked} queries, {refused} refused by DuckDB, {big} too large, {bad} bad'); sys.exit(bad > 0)
