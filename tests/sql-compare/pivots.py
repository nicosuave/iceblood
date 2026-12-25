# pivots.py BIN SEED N [-v]: random PIVOT and UNPIVOT statements and table expressions, checked against DuckDB with their column names:
# several ON columns and expressions, IN lists with aliases, several aggregates with and without aliases, GROUP BY, nulls, booleans,
# dates and decimals as values, sources with stars, joins and WITH, UNPIVOT of groups of columns, INCLUDE NULLS and COLUMNS, and PIVOT
# of what UNPIVOT gives. Also as prepared statements with parameters. A query that only iceblood refuses is an error; `-v` shows those
# that only DuckDB refuses. For pkg/engine/pivots.blood and pkg/sql/pivot.blood. Needs duckdb.
import collections, csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-pivots-')
pick, chance = R.choice, lambda p: R.random() < p
some = lambda xs, most: R.sample(xs, R.randrange(1, min(most, len(xs)) + 1))

COLUMNS = {'k': 'int', 's': 'varchar', 'b': 'boolean', 'd': 'date', 'm': 'decimal(6,2)', 'x': 'int', 'y': 'double'}
VALUES = {'k': ['1', '2', '3', 'null'], 's': ["'a'", "'B b'", "'c_1'", "''", 'null'], 'b': ['true', 'false', 'null'], 'd': ["date '2024-01-01'", "date '2024-02-01'", 'null'], 'm': ['1.50', '2.00', 'null'],
          'x': ['1', '2', '5', '-4', 'null'], 'y': ['0.5', '2.0', '1e3', 'null']}


def table(name):
    rows = [f"({', '.join(pick(VALUES[c]) for c in COLUMNS)})" for _ in range(R.randrange(4, 14))]
    casts = ', '.join(f'{c}::{t} as {c}' for c, t in COLUMNS.items())
    return f"create temp table {name} as select {casts} from (values {', '.join(rows)}) v({', '.join(COLUMNS)})"


def source():
    """A FROM item and its columns."""
    k = R.random()
    if k < .4: return 't', list(COLUMNS)
    if k < .6:
        own = some(list(COLUMNS), 6)
        while len(own) < 3: own = some(list(COLUMNS), 6)
        return f"(select {', '.join(own)} from t{pick(['', ' where x > 0', ' where k is not null'])})", own
    if k < .75:
        out = R.sample(list(COLUMNS), 2)
        return f"(select * exclude ({', '.join(out)}) from t)", [c for c in COLUMNS if c not in out]
    if k < .9: return '(select t.k, t.s, u.x, u.y, u.b from t join u on t.k = u.k)', ['k', 's', 'x', 'y', 'b']
    return '(select k, s, sum(x) as x, count(*) as y, bool_or(b) as b from t group by k, s)', ['k', 's', 'x', 'y', 'b']


def using(cols):
    nums = [c for c in cols if c in 'xykm'] or cols
    out = []
    for i in range(pick([1, 1, 1, 2, 3])):
        c = pick(nums)
        e = pick([f'sum({c})', f'max({c})', f'min({c})', 'count(*)', f'count({c})', f'sum({c}) filter ({c} > 1)', f'max({c}) + 1', f'count(distinct {c})', f'coalesce(sum({c}), 0)']) if nums is not cols else pick([f'max({c})', 'count(*)', f'count({c})'])
        out.append(e + (f" as {pick(['n', 'q', 'S', chr(34) + 'o p' + chr(34)])}{i}" if chance(.4) else ''))
    return out


def listed(c):
    vs = R.sample(VALUES[c], R.randrange(1, len(VALUES[c]) + 1))
    return ', '.join(v + (f' as v{i}' if chance(.25) else '') for i, v in enumerate(vs))


def pivot(src, cols, statement):
    on = [c for c in cols if c in 'ksbdm']
    if not on: return None
    on = some(on, 2)
    items = []
    for c in on:
        k = R.random()
        if not statement or k < .35: items.append(f'{c} in ({listed(c)})')
        elif k < .5 and c in 'km': items.append(f'({c} * 2)')
        elif k < .6: items.append(f"coalesce({c}::varchar, 'none')")
        else: items.append(c)
    if len(on) == 2 and chance(.2) and statement: items = [f"{on[0]} || '-' || {on[1]}"]
    rest = [c for c in cols if c not in on]
    use = using(rest or cols)
    if statement and chance(.1): use = []
    keys = some(rest, 2) if rest and chance(.6) else []
    if statement:
        return (f"pivot {src} on {', '.join(items)}" + (f" using {', '.join(use)}" if use else '') + (f" group by {', '.join(keys)}" if keys else ''))
    return f"from {src} pivot ({', '.join(use)} for {' '.join(items)}{' group by ' + ', '.join(keys) if keys else ''})"


def unpivot(src, cols, statement):
    kind = pick(['num', 'num', 'text', 'expr', 'group'])
    nums = [c for c in cols if c in 'kxym']
    nulls = pick(['', '', 'include nulls ' if not statement else ''])
    if kind == 'group' and len(nums) >= 4 and not statement:
        a = R.sample(nums, 4)
        return f"from {src} unpivot {nulls}((v1, v2) for name in (({a[0]}, {a[1]}){pick(['', ' as one'])}, ({a[2]}, {a[3]})))"
    if kind == 'text' or not nums: on = some([c for c in cols], 3); items = [f'{c}::varchar as {c}' if statement else c for c in on]
    else:
        on = some(nums, 3)
        items = [f"{c} as {pick(['p', 'Q', 'r'])}{i}" if chance(.25) else f'({c} + 1) as {c}' if kind == 'expr' and statement else c for i, c in enumerate(on)]
    if kind == 'num' and chance(.2) and len(on) < len(cols) and nums: items = [f"columns(* exclude ({', '.join(c for c in cols if c not in on)}))"]
    name = pick(['name', '"the name"', 'f'])
    if statement: return f"unpivot {src} on {', '.join(items)}" + (f' into name {name} value v' if chance(.6) else '')
    return f"from {src} unpivot {nulls}(v for {name} in ({', '.join(items)}))"


def query():
    src, cols = source()
    if cols == ['k', 's', 'x', 'y', 'b'] and chance(.2): src = f'(select * from {src} order by k)'
    statement = chance(.6)
    q = None
    while q is None: q = pick([pivot, pivot, unpivot])(src, cols, statement)
    if chance(.15): q = f'with w as (select * from t where x is not null) ' + (q.replace(' t ', ' w ', 1) if src == 't' else q)
    if chance(.15): q = f"select {pick(['count(*) as n', '*', 'columns(*)::varchar'])} from ({q})"
    elif chance(.1) and q.startswith('unpivot') and ' into ' in q and 'the name' not in q and src == 't':
        f = q.split('into name ')[1].split()[0]
        q = f'pivot ({q}) on {f} using count(v)'
    return q


def theirs(q):
    c = duckdb.connect()
    try:
        for x in q.split(';\n'): r = c.execute(x)
        return [x[0] for x in r.description], [tuple(map(show, row)) for row in r.fetchall()]
    except duckdb.Error as e: return str(e).split('\n')[0]


def ours(q):
    r = subprocess.run([BIN, '--folder', T, q], capture_output=True, text=True, timeout=60)
    if r.returncode: return r.stderr.strip()[-200:] or f'crash {r.returncode}'
    rows = list(csv.reader(io.StringIO(r.stdout.split('setup\ndone\n')[-1])))
    return rows[0], [tuple(x) or ('',) for x in rows[1:]]


show = lambda v: 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
seen = collections.Counter()
with ThreadPoolExecutor(4) as pool:
    qs = []
    for _ in range(N):
        q = query()
        if chance(.1): q = f'prepare p as {q};\nexecute p'
        qs.append(';\n'.join([table('t'), table('u'), "select 'done' as setup", q]))
    for q, want, got in zip(qs, map(theirs, qs), pool.map(ours, qs)):
        if isinstance(want, str) and isinstance(got, str): kind = 'both refuse'
        elif isinstance(want, str): kind = 'only DuckDB refuses'
        elif isinstance(got, str): kind = 'ONLY ICEBLOOD REFUSES'
        elif want[0] != got[0]: kind = 'DIFFERENT NAMES'
        elif collections.Counter(want[1]) != collections.Counter(got[1]): kind = 'DIFFERENT ROWS'
        else: kind = 'same'
        seen[kind] += 1
        if kind not in ('both refuse', 'same') and (kind != 'only DuckDB refuses' or '-v' in sys.argv): print(f'--- {kind}\n{q}\n  DuckDB   {str(want)[:400]}\n  iceblood {str(got)[:400]}')
print(dict(seen))
sys.exit(any(k.startswith(('DIFFERENT', 'ONLY')) for k in seen))
