# columns.py BIN SEED N [-v]: `COLUMNS` by pattern, list, lambda and star, alone, inside expressions and aggregates, several at once,
# with `EXCLUDE`, `REPLACE`, `RENAME`, `*COLUMNS(..)` as arguments, `* LIKE`, aliases such as `'x_\1'`, and in WHERE, GROUP BY, HAVING,
# ORDER BY, windows, joins with equal names and subqueries, checked against DuckDB with column names and order. `-v` shows those that
# only DuckDB refuses. For expand_item in pkg/engine. Needs duckdb.
import collections, csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-columns-')
pick, chance = R.choice, lambda p: R.random() < p
TABLES = '''create temp table t as select * from (values (1, 10, 100, 7), (2, null, 200, 8), (null, 30, 300, null), (4, 40, null, 9)) v(id, a_x, a_y, "B z");
create temp table u as select * from (values (1, 5, 50), (2, 6, null), (9, null, 70)) v(id, a_x, c)'''


def columns(t='t', many=True):
    q = pick(['', '', '', t + '.']) if t else ''
    names = {'t': ['id', 'a_x', 'a_y', '"B z"'], 'u': ['id', 'a_x', 'c']}.get(t, ['id', 'a_x'])
    return pick([lambda: f'{q}columns(*)', lambda: f"{q}columns('a_.*')", lambda: f"{q}columns('^(.)_(.)$')", lambda: "columns('id|x')", lambda: f"columns([{', '.join(chr(39) + n.strip(chr(34)) + chr(39) for n in R.sample(names, 2))}])",
                 lambda: "columns(lambda c: c like 'a%')", lambda: "columns(c -> length(c) < 3)", lambda: f'columns({q}* exclude ({pick(names)}))', lambda: f'columns({q}* exclude (id))',
                 lambda: "columns('(?i)b.*|id')", lambda: "columns('a_x')", lambda: f'columns({q}* replace (id + 1 as id))'])()


def expression(t='t'):
    c = columns(t)
    return pick([lambda: c, lambda: c, lambda: f'{c} + 1', lambda: f'{c} * {c}', lambda: f'coalesce({c}, 0)', lambda: f'({c})::varchar', lambda: f'case when {c} > 5 then {c} end', lambda: f'{c} is null', lambda: f'coalesce(*{c})', lambda: f'greatest(*{c})', lambda: f'[*{c}]', lambda: f'-{c}', lambda: f'{c} in (1, 40)'])()


def aliased(e): return e + (pick([" as 'n_\\0'", " as 'q_\\1'", ' as v', '']) if chance(.4) else '')


def query():
    t, source = pick([('t', 't'), ('t', 't'), ('u', 'u'), ('t', 't join u using (id)'), ('t', 't left join u on t.id = u.id'), ('', '(select id, a_x + 1 as a_x, 3 as k from t) s'), ('', 'w')])
    k = R.random()
    star = lambda: pick(['*', "* like 'a%'", "* not like 'a%'", "* similar to 'a_.*|id'", '* exclude (id)', '* replace (a_x + 1 as a_x)', '* rename (a_x as r)', "* exclude (id) replace (0 as a_x)"])
    tail = ''
    if chance(.3): tail += f' where {pick([columns(t) + " is not null", columns(t) + " > 1", "coalesce(*" + columns(t) + ") < 100"])}'
    if k < .6:
        items = [aliased(expression(t)) if chance(.75) else star() for _ in range(R.randrange(1, 3))]
        if chance(.3): tail += pick([f' order by {columns(t)}, all', ' order by all'])
    elif k < .85:
        f = pick(['sum', 'min', 'max', 'count', 'avg', 'any_value'])
        items = [aliased(f'{f}({columns(t)})')] + [f'{pick(["sum", "max"])}({expression(t)})' for _ in range(R.randrange(0, 2))]
        if chance(.4): items, tail = ['a_x % 20 as g'] + items, tail + ' group by g'
        if chance(.3): tail += f' having {pick(["count", "max"])}({columns(t)}) > 0'
        tail += ' order by all' if chance(.5) else ''
    else: items = [aliased(f'{pick(["sum", "max", "count"])}({columns(t)}) over ({pick(["", "order by a_x", "partition by a_x % 20"])})')]
    q = f"select {', '.join(items)} from {source}{tail}"
    if chance(.2) and source != 'w': q = f'select {aliased("columns(*)")} from ({q}) z'
    return f'with w as (select id, a_y as a_x, "B z" as b from t) {q}', 'order by all' in q[-14:]


def theirs(q):
    try:
        r = LAKE.execute(q)
        # Its temporary tables are in a catalog of their own, which it writes before the name of a column in an argument list.
        return [d[0].replace('"temp".main.', '') for d in r.description], [tuple(map(show, row)) for row in r.fetchall()]
    except duckdb.Error as e: return str(e).split('\n')[0]


def ours(q):
    r = subprocess.run([BIN, '--folder', T, f"{TABLES};select 'done' as setup;{q}"], capture_output=True, text=True, timeout=60)
    if r.returncode: return r.stderr.strip()[-200:] or f'crash {r.returncode}'
    rows = list(csv.reader(io.StringIO(r.stdout.split('setup\ndone\n')[-1])))
    return rows[0], [tuple(x) or ('',) for x in rows[1:]]


def near(v):
    try: return f'{float(v):.12g}'
    except ValueError: return v


show = lambda v: 'NULL' if v is None else f"[{', '.join(map(show, v))}]" if isinstance(v, list) else str(v).lower() if isinstance(v, bool) else str(v)
LAKE = duckdb.connect()
LAKE.execute(TABLES)
seen = collections.Counter()
with ThreadPoolExecutor(4) as pool:
    qs = [query() for _ in range(N)]
    for (q, ordered), want, got in zip(qs, [theirs(q) for q, _ in qs], pool.map(lambda x: ours(x[0]), qs)):
        if isinstance(want, str) and isinstance(got, str): kind = 'both refuse'
        elif isinstance(want, str): kind = 'only DuckDB refuses'
        elif isinstance(got, str): kind = 'ONLY ICEBLOOD REFUSES'
        else:
            a, b = ([tuple(map(near, r)) for r in x[1]] for x in (want, got))
            kind = 'DIFFERENT ROWS' if sorted(a) != sorted(b) else 'DIFFERENT ORDER' if ordered and a != b else 'DIFFERENT NAMES' if want[0] != got[0] else 'same'
        seen[kind] += 1
        if kind not in ('both refuse', 'same') and (kind != 'only DuckDB refuses' or '-v' in sys.argv): print(f'--- {kind}\n{q}\n  DuckDB   {str(want)[:300]}\n  iceblood {str(got)[:300]}')
print(dict(seen))
sys.exit(any(k.startswith(('DIFFERENT', 'ONLY')) for k in seen))
