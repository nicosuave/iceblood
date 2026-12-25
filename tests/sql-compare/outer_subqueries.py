"""outer_subqueries.py BIN SEED N [OPTIONS...]: subqueries in the conditions of inner, left, right, full, semi and anti joins (scalar, EXISTS, IN, NOT IN, ANY, ALL, correlated with either side, both or
neither, nested in each other), in SELECT and WHERE above such joins, in groupings joined by their keys and in recursive CTEs, over small tables with NULLs and repeats, against DuckDB."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-outer-'); db = duckdb.connect(); db.execute(f'select setseed({SEED % 100 / 100})')
for name, n in [('a', C([12, 40])), ('b', C([15, 60])), ('c', C([8, 30])), ('e', 0)]:
    db.execute(f"""copy (select i::int i, case when random() < .85 then (random() * 6)::int end k, case when random() < .8 then (random() * 9)::int end v, case when random() < .8 then 't' || (random() * 4)::int end s
        from range({n}) r(i)) to '{T.name}/{name}.parquet'""")
F = {n: f"'{T.name}/{n}.parquet'" for n in 'abce'}
OPS = ['=', '=', '<', '>', '<=', '<>']


def inner(): return F[C('bbccce')]
def link(o):
    """Conditions that tie the subquery's `z` to the tables `o` around it."""
    return C(['', '', f' where z.k = {C(o)}.k', f' where z.k = {C(o)}.k and z.v {C(OPS)} {C(o)}.v', f' where z.v {C(OPS)} {C(o)}.v', f' where z.k = {C(o)}.k and z.s = {C(o)}.s', f' where z.k = {o[0]}.k and z.v <> {o[-1]}.v', ' where z.v > 3', f' where z.k is not distinct from {C(o)}.k'])
def value(o, deep=0):
    w = link(o)
    if deep < 1 and R.random() < .15: w += (' and ' if w else ' where ') + test(['z'], deep + 1).replace(' z ', ' y ').replace('z2', 'y2')
    return f"(select {C(['max(z.v)', 'min(z.v)', 'count(*)', 'count(z.v)', 'sum(z.v)', 'coalesce(max(z.v), 2)', 'count(distinct z.v)'])} from {inner()} z{w})"
def test(o, deep=0):
    p = C(o); col = C(['k', 'v'])
    if deep: return C([f'exists (select 1 from {inner()} q where q.k = {p}.k)', f'{p}.v in (select v from {inner()} q)', f'{p}.v > (select min(v) from {inner()} q where q.s = {p}.s)', f'{p}.k not in (select k from {inner()} q where q.v = {p}.v)'])
    return C([
        lambda: f'{p}.{col} {C(OPS)} {value(o)}', lambda: f'{C(["", "not "])}exists (select 1 from {inner()} z{link(o)})', lambda: f'{p}.{col} {C(["in", "not in"])} (select z.{C(["k", "v"])} from {inner()} z{link(o)})',
        lambda: f'{p}.{col} {C(OPS)} {C(["any", "all"])} (select z.{C(["k", "v"])} from {inner()} z{link(o)})', lambda: f'({p}.{col} in (select z.v from {inner()} z{link(o)})) is {C(["null", "true", "not true"])}',
        lambda: f'{value(o)} is {C(["null", "not null"])}', lambda: f'{p}.i {C(["<", "="])} {value(o)} + {o[0]}.k'])()
def on(o):
    tie = f'{o[0]}.k = {o[-1]}.k'
    return C([lambda: f'{tie} and {test(o)}', lambda: f'{tie} and {test(o)}', lambda: test(o), lambda: f'{tie} and ({test(o)} or {o[-1]}.v = {C([1, 4])})', lambda: f'{tie} and {test([o[0]])}', lambda: f'{tie} and {test([o[-1]])}', lambda: f'{tie} and {test(o)} and {test(o)}'])()
def query():
    kind = C(['left', 'left', 'left', 'right', 'full', 'full', 'inner', 'semi', 'anti']); x, y = F[C('aab')], F[C('bbce')]
    first = f'{x} a {kind} join {y} b on {on(["a", "b"])}'
    shown = 'a.i ai, a.k ak' if kind in ('semi', 'anti') else 'a.i ai, b.i bi'; tables = ['a'] if kind in ('semi', 'anti') else ['a', 'b']
    where = C(['', '', '', f' where {test(tables)}', f' where a.v is null or {test(tables)}'])
    return C([
        lambda: f'select {shown} from {first}{where}', lambda: f'select {shown} from {first}{where}', lambda: f'select {shown}, {value(tables)} x from {first}{where}', lambda: f'select a.k, count(*) n, sum({tables[-1]}.v) s from {first}{where} group by a.k having {C(["count(*) > 1", f"count(*) > (select min(z.v) from {inner()} z where z.k = a.k)", "true"])}',
        lambda: f'select {shown}, d.i di from {first} {C(["left", "full", "inner"])} join {inner()} d on d.k = {tables[-1]}.k and {test([tables[-1], "d"])}{where}',
        lambda: f'select g.k, g.m, h.n from (select k, max(v) m from {x} a group by k) g {C(["left", "full", "inner"])} join (select k, count(*) n from {y} b where {test(["b"])} group by k) h on g.k = h.k and g.m {C(OPS)} (select max(z.v) from {inner()} z where z.k = {C("gh")}.k) order by 1, 2, 3',
        lambda: f"select a.i, (with recursive r(n, m) as (select a.k, 0 union all select r.n + 1, r.m + {C(['1', 'coalesce(a.v, 0)'])} from r where r.n < {C(['6', 'a.v', '(select max(z.v) from ' + inner() + ' z where z.k = a.k)'])}) select {C(['count(*)', 'max(n)', 'sum(m)'])} from r) x from {x} a",
        lambda: f'select a.i, t.* from {x} a {C(["left join", "join"])} lateral (select b.v, count(*) n from {y} b where b.k = a.k and {test(["b", "a"])} group by b.v) t on {C(["true", "t.n > 1", "t.v = a.v"])}',
        lambda: f'select a.k, arg_max(a.i, a.v * 100 + a.i) m from {x} a where {test(["a"])} group by a.k',
    ])()


def show(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr[:300] if p.returncode else sorted(list(csv.reader(io.StringIO(p.stdout)))[1:])
asked = []; refused = unsupported = bad = 0; why = {}
for _ in range(N):
    q = query()
    try: asked.append((q, sorted([[show(v) for v in r] for r in db.execute(q).fetchall()])))
    except duckdb.Error as e:
        asked.append((q, str(e)))
        if 'FATAL' in str(e) or 'INTERNAL' in str(e): db = duckdb.connect()  # DuckDB 2.0.1 fails some with an internal error, and all that come after it.
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if isinstance(want, str): refused += 1; continue
        if got == want: continue
        if isinstance(got, str) and "isn't supported" in got: unsupported += 1; why[got[:160]] = q; continue
        bad += 1
        if bad <= int(os.environ.get('SHOW', 12)): print('BAD', q.replace(T.name + '/', ''), '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:3], [a for a in want if a not in got][:3], len(got), len(want)), flush=True)
if os.environ.get('WHY'): print('\n'.join(f'{k}\n    {v}' for k, v in why.items()).replace(T.name + '/', ''))
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {unsupported} only by us, {bad} bad'); sys.exit(bad > 0)
