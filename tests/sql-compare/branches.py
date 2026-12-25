# branches.py BIN SEED N: CASE, COALESCE, AND, OR and IN lists, nested in each other, with constant and failing arms, texts of one and of
# several columns, and lists of constants of every width, against DuckDB; as results, filters, group keys and inputs of aggregates by few groups,
# and DISTINCT aggregates and extrema over frames with EXCLUDE. Runs with 1 to 4 workers, some with a memory limit.
import csv, io, math, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; db = duckdb.connect(config={'threads': 2})
T = tempfile.TemporaryDirectory(prefix='iceblood-branches-')
tables = []
for k, n in enumerate([1, 300, 9000, 60000]):
    path = f'{T.name}/t{k}.parquet'
    db.execute(f"""COPY (SELECT i, (hash(i, {seed}) % 7)::INT g, (hash(i, 1) % 5000)::INT - 1000 v, CASE WHEN hash(i, 2) % 4 > 0 THEN (hash(i, 3) % 100)::BIGINT END n,
        CASE WHEN hash(i, 4) % 30 > 0 THEN ((hash(i, 5) % 4000)::INT - 2000) / 8 END x, CASE WHEN hash(i // 3000) % 3 > 0 THEN 't' || hash(i, 6) % 40 END t, 'u' || hash(i, 7) % 50 u, CASE WHEN hash(i, 8) % 50 = 0 THEN 't' || hash(i, 9) % 60 END r,
        hash(i // 2500) % 2 = 0 b, CASE WHEN hash(i, 10) % 3 > 0 THEN hash(i, 11) % 2 = 0 END c, (hash(i, 12) % 100000)::DECIMAL(9, 2) / 100 d FROM range({n}) r(i)) TO '{path}' (ROW_GROUP_SIZE {C([2048, 20000])})""")
    tables.append(path)

def number(k=2):
    if k == 0 or R.random() < .4: return C(['v', 'n', 'v', 'n', 'g', str(R.randrange(-20, 200)), 'NULL::INT'])
    return C([lambda: f'({number(k - 1)} % {C([7, 50, 3000])})', lambda: f'({number(k - 1)} + {R.randrange(50)})', lambda: branch(number, k - 1), lambda: f'abs({number(k - 1)})'])()
def text(k=2):
    if k == 0 or R.random() < .4: return C(['t', 'u', 'r', 't', 'u', "'t3'", "'none'", "''", 'NULL::VARCHAR'])
    return C([lambda: branch(text, k - 1), lambda: branch(text, k - 1), lambda: f'upper({text(k - 1)})', lambda: f"({text(k - 1)} || 'x')"])()
def branch(of, k):
    if R.random() < .4: return f"coalesce({', '.join(of(k) for _ in range(C([2, 2, 3])))})"
    arms = ' '.join(f'WHEN {truth(k)} THEN {of(k)}' for _ in range(C([1, 1, 2, 3])))
    return f"CASE {arms}{C(['', f' ELSE {of(k)}'])} END"
def numbers():
    low, step = R.randrange(-1100, 100), C([1, 1, 7, 40, 997])
    return [str(low + step * i) for i in range(C([1, 2, 5, 9, 30, 100]))] + C([[], [], ['NULL'], ['99999999999'], ['7', '7'], ['2.5']])
def truth(k=2):
    if k == 0 or R.random() < .25: return C(['b', 'c', 'b', 'true', 'false', 'NULL::BOOL', 'v > 0', 'n IS NULL', 't IS NULL', 'x < 0'])
    return C([lambda: f"({f' {C(["AND", "OR"])} '.join(truth(k - 1) for _ in range(2))})", lambda: f"({' AND '.join(truth(k - 1) for _ in range(3))})", lambda: f"({' OR '.join(truth(k - 1) for _ in range(3))})",
        lambda: f'NOT {truth(k - 1)}', lambda: f"({number(k - 1)} {C(['IN', 'NOT IN'])} ({', '.join(numbers())}))", lambda: f"({number(k - 1)} {C(['IN', 'NOT IN'])} ({', '.join(numbers())}))",
        lambda: f"(x * 8 IN ({', '.join(numbers())}))", lambda: f"(d IN ({', '.join(f'{R.randrange(1000)}.5' for _ in range(C([2, 12, 200])))}))",
        lambda: f"({text(k - 1)} IN ({', '.join(repr(C(['t', 'u', 'T']) + str(i)) for i in range(C([1, 3, 12])))}))", lambda: f'({text(k - 1)} {C(["=", "<"])} {text(k - 1)})'])()
def total():
    real = C(['x', 'x + 1', f'CASE WHEN {truth(1)} THEN x END'])
    return C([lambda: f'sum({real})', lambda: f'count({C([real, text(1), number(1), truth(1)])})', lambda: f'{C(["min", "max"])}({C([real, number(), text(1), "d"])})', lambda: f'sum({number()})', lambda: f'count(DISTINCT {text(1)})', lambda: f'min(x) FILTER ({truth(1)})', lambda: f'avg({real})'])()
def framed():
    lo, hi = sorted(R.choices([-3000, -200, -50, -7, -1, 0, 0, 1, 6, 90, 2500], k=2))
    bound = lambda n: 'CURRENT ROW' if n == 0 else f'{abs(n)} {"PRECEDING" if n < 0 else "FOLLOWING"}'
    a, b = C([bound(lo)] * 4 + ['UNBOUNDED PRECEDING']), C([bound(hi)] * 4 + ['UNBOUNDED FOLLOWING'])
    f = C([lambda: f'{C(["min", "max"])}({C(["v", "n", "x", "d"])})', lambda: f'{C(["count", "sum", "avg", "max", "bit_xor", "bit_or"])}(DISTINCT {C(["v", "n", "g"])})', lambda: f'{C(["count", "sum"])}(DISTINCT x)', lambda: f'{C(["sum", "bit_or", "bit_and", "count"])}(n)', lambda: 'sum(x)'])()
    return f"{f} OVER ({C(['', 'PARTITION BY g ', 'PARTITION BY i // 400 '])}ORDER BY {C(['i', 'i', 'v, i'])} ROWS BETWEEN {a} AND {b}{C(['', '', ' EXCLUDE CURRENT ROW', ' EXCLUDE GROUP', ' EXCLUDE TIES'])})"
def query():
    kind = R.random(); src = f"'{C(tables)}'"
    if kind < .4: return f"SELECT i, {', '.join(f'{C([number, text, truth])()} e{j}' for j in range(4))} FROM {src} WHERE {C(['true', truth(), truth()])}"
    if kind < .75: return f"SELECT {C(['g', 'i % 60', text(1), text(), '1'])} k, {', '.join(f'{total()} e{j}' for j in range(4))} FROM {src} GROUP BY 1"
    return f"SELECT i, {', '.join(f'{framed()} e{j}' for j in range(2))} FROM '{C(tables[:3])}'"
def norm(v):
    if v is None or v == 'NULL': return 'NULL'
    if v in ('true', 'false', 'True', 'False'): return v.lower()
    try: return f'{float(v):.9g}'
    except ValueError: return v
bad = refused = 0
for _ in range(N):
    q = f'SELECT COLUMNS(*)::VARCHAR FROM ({query()}) z'
    try: want = sorted([norm(v) for v in x] for x in db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print(str(e)[:200]) if refused < 3 else 0; continue
    how = ['--workers', C(['1', '2', '4']), *C([[], [], ['--memory', '2'], ['--memory', '16']])]
    r = subprocess.run([BIN, '--no-init', *how, q], capture_output=True, text=True, timeout=120)
    got = [] if r.returncode else sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    if r.returncode or got != want:
        bad += 1; print('BAD', how, q, r.stderr[-300:] if r.returncode else '', [(x, y) for x, y in zip(got, want) if x != y][:1], len(got), len(want), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
sys.exit(bad > 0)
