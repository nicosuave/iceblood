"""keyed.py BINARY SEED N: random recursive queries, most with USING KEY, over random graphs, compared with DuckDB. The step makes one
row for each key and turn, so that LAST, FIRST and ANY_VALUE have one answer. `speed` in place of SEED N times large graphs."""
import csv, io, os, random, re, subprocess, sys, tempfile, time, duckdb
from concurrent.futures import ThreadPoolExecutor
B = sys.argv[1]; D = tempfile.mkdtemp()
con = duckdb.connect()
def ours(q):
    t = time.time(); r = subprocess.run([B, '--folder', D, q], capture_output=True, text=True, timeout=300)
    return (r.stderr.strip() if r.returncode else [tuple(x) for x in csv.reader(io.StringIO(r.stdout))][1:]), time.time() - t
def text(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else '%.10g' % v if isinstance(v, float) else str(v)
def plain(rows): return sorted(tuple('%.10g' % float(x) if re.fullmatch(r'-?\d+\.\d+(e[-+]?\d+)?', x) else x for x in r) for r in rows)
def make(name, q):
    con.execute(f'create table {name} as {q}'); con.execute(f"copy {name} to '{D}/{name}.parquet'")
def here(q, tables): return re.sub(r'\b(%s)\b' % '|'.join(tables), lambda m: f"'{D}/{m[0]}.parquet'", q)
if sys.argv[2] == 'speed':
    con.execute('set threads=4')
    make('wide', 'select (hash(i) % 200000)::bigint a, (hash(i, 7) % 200000)::bigint b, (hash(i, 9) % 100)::bigint w from range(1000000) t(i)')
    make('chain', 'select i a, i + 1 b, 1::bigint w from range(1000) t(i)')
    for name, e in [('wide', 'wide'), ('chain', 'chain')]:
        for what, q in {
            'shortest paths, recurring': f'with recursive t(n, d) using key (n) as (select 0::bigint, 0::bigint union select g.b, min(t.d + g.w) from t join {e} g on g.a = t.n left join recurring.t r on r.n = g.b where r.d is null or t.d + g.w < r.d group by g.b) select count(*), sum(d) from t',
            'shortest paths, min': f'with recursive t(n, d) using key (n, min(d)) as (select 0::bigint, 0::bigint union select g.b, t.d + g.w from t join {e} g on g.a = t.n) select count(*), sum(d) from t',
            'components': f'with recursive t(n, c) using key (n, min(c)) as (select a, a from {e} union select g.b, t.c from t join {e} g on g.a = t.n) select count(*), sum(c) from t'}.items():
            t = time.time(); want = con.execute(q).fetchall(); d = time.time() - t
            got, o = ours(here(q, ['wide', 'chain']))
            print(f'{name} {what}: {o * 1000:.0f} ms, DuckDB {d * 1000:.0f}', '' if got == [tuple(map(text, r)) for r in want] else f'DIFFERENT {got} {want}', flush=True)
    sys.exit()
R = random.Random(int(sys.argv[2])); N = int(sys.argv[3])
for g in range(4):
    null = lambda x, p: 'null' if R.random() < p else x
    n = R.choice([4, 8, 30])
    make(f'g{g}', 'select a::bigint a, b::bigint b, w::bigint w, s::varchar s from (values ' + ', '.join(f"({null(R.randint(0, n), g * .03)}, {null(R.randint(0, n), g * .03)}, {null(R.randint(0, 9), .05)}, {null(R.choice(['1', '2']), .05).join(chr(39) * 2) if R.random() < .95 else 'null'})" for _ in range(R.choice([5, 40, 90]))) + ') v(a, b, w, s)')
GRAPHS = [f'g{i}' for i in range(4)]
def query():
    e = R.choice(GRAPHS); one = R.choice
    if R.random() < .15:
        # Without keys, but with text, lists and queries that every turn reads.
        kept = one(["t.s || g.s", "left(g.s || coalesce(t.s, '-'), 3)", "list_append(t.s, g.s)"]); first = '[s]' if 'list' in kept else 's'
        return f"with recursive k as materialized (select b, count(*) n from {e} group by b), t(n, s, i) as (select a, {first}, 0 from {e} where w > 4 {one(['union', 'union all'])} select g.b, {kept}, t.i + 1 from t join {e} g on g.a = t.n join k on k.b = g.b where t.i < {R.randint(1, 3)} and k.n < 4) select n, s::varchar, i, count(*) from t group by all"
    if R.random() < .3:
        # Until nothing changes.
        f, less = one([('min', '<'), ('max', '>')]); more = '+ 0' if f == 'max' else one(['+ g.w', '+ 0', '+ 1'])
        base = one([f'select a, {f}(w) from {e} group by a', f'select {R.randint(0, 5)}::bigint, 0::bigint', f'select a, a from {e}'])
        if R.random() < .5: return f'with recursive t(n, d) using key (n, {f}(d)) as ({base} union select g.b, t.d {more} from t join {e} g on g.a = t.n) select * from t'
        base = re.sub(r'select a, a from', 'select distinct a, a from', base)
        return f'with recursive t(n, d) using key (n) as ({base} union select g.b, {f}(t.d {more}) from t join {e} g on g.a = t.n left join recurring.t r on r.n is not distinct from g.b where r.d is null and t.d {more} is not null or t.d {more} {less} r.d group by g.b) select * from t'
    # So many turns, which column `i` counts.
    kinds = ['', '', 'min', 'max', 'sum', 'count', 'avg', 'any_value', 'first', 'last', 'list', 'product', 'stddev_pop']
    v = one(kinds); s = one(['', '', 'min', 'max', 'last', 'first', 'any_value', 'count'])
    keys = ['n', *([f'{v}(v)'] if v else []), *([f'{s}(s)'] if s else [])]
    if R.random() < .2: keys = ['n', one(['v: max(v + i)', 'min(i) as v', 'arg_max(v, i)', 'arg_min(v, i)', 'v: sum(v * 2)'])]; v = 'x'; s = ''
    if R.random() < .15: keys = ['n', 'i', *keys[1:]]
    R.shuffle(keys)
    whole = v in ('', 'min', 'max', 'last', 'first', 'any_value', 'x') and s != 'count'
    both = one(['union', 'union all']) if whole else 'union all'
    names = 'n, v, s, i'; k = R.randint(1, 4)
    old = R.random() < .3 and v != 'list'
    step = f"select g.b, {one(['sum(t.v)', 'min(t.v + g.w)', 'max(g.w)', 'count(*)', 'max(g.w) + ' + str(k)])}{'+ coalesce(max(r.i), 0)' if old else ''}, {one(['min(g.s)', 'max(t.s)', 'null', 'min(g.s) || max(g.s)'])}, t.i + 1 from t join {e} g on g.a = t.n{' left join recurring.t r on r.n = g.b' + (' and r.i = t.i' if 'i' in keys else '') if old else ''} where t.i < {k} group by g.b, t.i"
    base = one([f'select a, sum(w)::bigint, max(s), 0 from {e} group by a', f"select {R.randint(0, 3)}::bigint, 1::bigint, 'q', 0"])
    return f"with recursive t({names}) using key ({', '.join(keys)}) as ({base} {both} {step}) select * from t{one(['', ' where n > 1', ' join ' + e + ' h on h.a = t.n'])}"
def show(v): return '[' + ', '.join(map(text, v)) + ']' if isinstance(v, list) else text(v)
def run(q):
    try: return ours(here(q, GRAPHS))[0]
    except subprocess.TimeoutExpired: return 'no end'
qs = [query() for _ in range(N)]; bad = same = failed = 0
with ThreadPoolExecutor(4) as pool:
    for q, got in zip(qs, pool.map(run, qs)):
        try: want = [tuple(map(show, r)) for r in con.execute(q).fetchall()]
        except Exception as x: want = 'ERR ' + str(x)[:150]
        if isinstance(want, str) or isinstance(got, str): ok = isinstance(want, str) and isinstance(got, str); failed += ok
        else: ok = plain(got) == plain(want)
        same += ok
        if not ok:
            bad += 1
            if bad < 6: print(q, '\n  ours  ', str(got)[:400], '\n  DuckDB', str(want)[:400])
print(f'{N} queries, {bad} bad, {failed} refused by both'); sys.exit(bad > 0)
