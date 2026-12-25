"""ordered_below.py BIN SEED N [OPTIONS...]: selects of every kind over a subquery, CTE or view-like nesting that ends in ORDER BY, with or without LIMIT, against DuckDB: aggregates with and without an order of their own, groupings,
windows, DISTINCT, UNNEST, HAVING, set operations, LIMIT and joins. The order below is unique, and only what it decides is compared in order."""
import csv, io, os, random, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; db = duckdb.connect()
AGG = ["string_agg(s, ' ' ORDER BY i)", "string_agg(s, ' ' ORDER BY g, i DESC)", 'list(i ORDER BY i)', 'list(i ORDER BY i DESC)', "string_agg(s, ' ')", 'list(i)', 'first(i)', 'last(i)', 'first(i ORDER BY s, i)', 'array_agg(g ORDER BY i)', 'sum(i)', 'count(*)', 'max(s)', 'count(DISTINCT g)', 'arg_max(s, i)', 'list(DISTINCT g ORDER BY g)', 'string_agg(s, \',\' ORDER BY i) FILTER (g > 0)',
    'quantile_cont(i, 0.5)', 'list(i) FILTER (g > 0)', 'percentile_disc(0.5) WITHIN GROUP (ORDER BY i)', '(SELECT count(*) FROM range(3))', '(SELECT max(i) FROM o)', "coalesce(string_agg(s, ' ' ORDER BY i), '')", 'list({\'i\': i, \'s\': s} ORDER BY i)', 'sum(i ORDER BY i)', 'list(i ORDER BY i)[1:2]', 'histogram(g)', 'mode(1)', 'bool_or(g > 1)']
WIN = ['row_number() OVER ()', 'row_number() OVER (ORDER BY i)', 'lag(i) OVER ()', 'sum(i) OVER (ORDER BY i)', 'first_value(i) OVER ()', 'row_number() OVER (PARTITION BY g ORDER BY i)', 'max(i) OVER (PARTITION BY g)', 'row_number() OVER (PARTITION BY g)', 'count(*) OVER ()', 'last_value(s) OVER ()', 'list(i) OVER (ORDER BY i ROWS 1 PRECEDING)', 'ntile(2) OVER ()', 'rank() OVER (ORDER BY g)']
def cut(): return C(['', '', ' LIMIT 7', ' LIMIT 3 OFFSET 1', ' LIMIT 0', ' LIMIT 100'])


def query():
    n = C([0, 1, 9, 60, 5000]); d = C(['', ' DESC']); by = C([f'i{d}', f'g{d}, i', f's{d} NULLS LAST, i DESC', f'(i * 7919) % 10007{d}, i'])
    o = f"SELECT i, i * 7 % 5 g, CASE WHEN i % 4 > 0 THEN 's' || i % 11 END s FROM range({n}) r(i){C(['', '', ' WHERE i % 3 > 0'])} ORDER BY {by}{cut()}"
    if R.random() < .3: o = f"SELECT {C(['*', 'i, g, s', 'i + 0 i, g, s'])} FROM ({o}) q{C(['', ' WHERE i % 2 = 0'])}{cut()}"
    f = C(['o', 'o', f'({o}) p', 'o x']); a = [C(AGG) for _ in range(C([1, 1, 2, 3]))]; w = [C(WIN) for _ in range(C([1, 2]))]
    named = lambda es: ', '.join(f'{e} c{k}' for k, e in enumerate(es)); r = R.random()
    # Next to a window with keys, those without an order see the rows in any order.
    if len(w) > 1 and any('BY' in e for e in w): w = [e for e in w if 'ORDER' in e] or w[:1]
    if r < .4: q = f"SELECT {named(a)} FROM {f}{C(['', '', ' WHERE i > 2', ' HAVING count(*) > 2'])}"
    elif r < .55: q = f"SELECT g, {named(a)} FROM {f} GROUP BY {C(['g', 'ALL', '1'])}{C(['', ' HAVING count(*) > 1', ' ORDER BY g'])}"
    elif r < .7: q = f'SELECT i, {named(w)} FROM {f}'
    elif r < .75: q = f"SELECT {named(a[:1] + ['row_number() OVER ()'])} FROM {f}"
    else: q = C([f'SELECT i, s FROM {f}{cut()}', f'SELECT DISTINCT g FROM {f}', f'SELECT i, unnest([i, g]) u FROM {f}{cut()}', f'SELECT count(*) FROM {f} JOIN range(9) z(k) ON i = k', f'(SELECT i FROM {f}) UNION ALL (SELECT g FROM o LIMIT 0)', f'SELECT list(u ORDER BY u) FROM (SELECT unnest([i, g]) u FROM {f})', f'SELECT DISTINCT ON (g) g, i FROM {f} ORDER BY g, i',
        f'SELECT (SELECT string_agg(s, \' \' ORDER BY i) FROM {f}) x, (SELECT list(i ORDER BY i) FROM o) y', f'SELECT k, (SELECT list(i ORDER BY i) FROM {f} WHERE g = k) FROM range(5) z(k)', f'SELECT i FROM {f} WHERE i = (SELECT first(i ORDER BY i DESC) FROM o)', f'SELECT * FROM (SELECT g, i FROM {f}) PIVOT (list(i ORDER BY i) FOR g IN (0, 1, 2))', f'SELECT list(z) FROM (SELECT string_agg(s, \' \' ORDER BY i) z FROM {f})'])
    return f'WITH o AS ({o}) {q}'


def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    # An empty line is one empty text.
    return p.stderr[:200] if p.returncode else sorted([r or [""] for r in csv.reader(io.StringIO(p.stdout))][1:])
asked = []; refused = bad = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::varchar FROM ({query()})'
    try: asked.append((q, sorted([['NULL' if v is None else v for v in r] for r in db.execute(q).fetchall()])))
    except duckdb.Error as e: refused += 1; print('DUCKDB', str(e)[:120], q) if 'REFUSED' in os.environ else None
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if got == want: continue
        bad += 1
        if bad <= 15: print('BAD', q, '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:2], [a for a in want if a not in got][:2], len(got), len(want)), flush=True)
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {bad} bad'); sys.exit(bad > 0)
