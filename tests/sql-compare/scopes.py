# scopes.py BIN SEED N: random queries about what names mean, checked against DuckDB: tables, aliases and WITH queries that hide one
# another, stars with EXCLUDE, REPLACE and RENAME over USING, ORDER BY of nested set operations by name, place and table, aliases in
# WHERE, GROUP BY and HAVING, correlated subqueries several levels deep, LATERAL, PIVOT and UNPIVOT. Column names are compared too. A query
# that only iceblood refuses is an error; of those that only DuckDB refuses the number is shown, and with `-v` the queries. For pkg/engine/bind.blood and names.blood. Needs duckdb.
import collections, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-scopes-')
BASE = {'t': ['a', 'b', 'c'], 'u': ['b', 'c', 'd'], 'v': ['a', 'd']}
HEAD = ('t(a, b, c) as (values (1, 2, 3), (2, null, 4), (3, 2, 1), (null, 5, 2)), u(b, c, d) as (values (2, 3, 7), (2, 1, 8), (5, null, 9), (null, 4, 6)), '
        'v(a, d) as (values (1, 7), (3, 9), (4, null))')
pick, chance = R.choice, lambda p: R.random() < p


class Names:
    """What can be read at one place: the tables of FROM by name, and those of the queries around it."""
    def __init__(self, tables, around): self.tables, self.around = tables, around

    def column(self, far=.25):
        s = self
        while s.around and (chance(far) or not s.tables): s = s.around
        name, cols = pick(s.tables)
        c = pick(cols)
        return c if chance(.35) else f'{name}.{c}'


def value(s, d, far=.2):
    k = R.random()
    if k < .55 or d <= 0: return s.column(far)
    if k < .68: return f'{s.column(far)} + {R.randrange(1, 4)}'
    if k < .76: return f'coalesce({s.column(far)}, {s.column(far)})'
    if k < .82: return str(R.randrange(1, 5)) + '::int'
    if k < .95: return f"(select {pick(['max', 'min', 'sum', 'count'])}({{}}) from {{}})".format(*inner(s, d))
    return f'case when {test(s, d - 1)} then {s.column()} end'


def inner(s, d):
    f, tables = source(s, d - 1, False)
    here = Names(tables, s)
    return here.column(.15), f + (f' where {test(here, d - 1, .4)}' if chance(.7) else '')


def test(s, d, far=.2):
    k = R.random()
    if k < .7 or d <= 0: return f"{s.column(far)} {pick(['=', '<', '>=', '<>', 'is distinct from'])} {s.column(far)}"
    if k < .8: return '{1}exists (select {0} from {2})'.format(*(lambda c, f: (c, pick(['', 'not ']), f))(*inner(s, d)))
    if k < .9: return '{0} {1} (select {2} from {3})'.format(s.column(), pick(['in', 'not in', '= any', '< all']), *inner(s, d))
    return f'({test(s, d - 1)} {pick(["and", "or"])} {test(s, d - 1)})'


def source(around, d, joins=True):
    """A FROM clause, and its tables with their columns."""
    n = pick([1, 1, 2, 2, 3]) if joins else 1
    out, tables = '', []
    for i in range(n):
        k = R.random()
        if k < .7 or d <= 0:
            name = pick(list(CTES))
            cols, text = CTES[name], name
        else:
            k = R.random()
            if k < .2 and i:
                text, cols = query(Names(tables, around), 0)
                text = f'lateral ({text})'
            elif k < .3: text, cols = '(pivot t on b in (2, 4) using sum(c) group by a)', ['a', '"2"', '"4"']
            elif k < .4: text, cols = '(select c, e from (unpivot u on b, d into name f value e))', ['c', 'e']
            elif k < .5: text, cols = '(select a, unnest([b, c]) as e from t)', ['a', 'e']
            else:
                text, cols = query(None, d - 1)
                text = f'({text})'
            name = f'q{R.randrange(3)}'
        if '(' in text or chance(.4) or name in [x for x, _ in tables]:
            name = pick(['x', 'y', 'z', 't', 'u', name if '(' in text else 'x'])
            while name in [x for x, _ in tables]: name += pick('12')
            if chance(.2):
                cols = [pick('abcdef') + pick(['', '1']) if chance(.4) else c for c in cols]
                text += f" {name}({', '.join(cols)})"
            else: text += f' {name}'
        if not i: out = text
        else:
            both = [c for c in cols if cols.count(c) == 1 and any(c in y for _, y in tables) and sum(y.count(c) for _, y in tables) == 1]
            k = R.random()
            how = pick(['join', 'join', 'left join', 'right join', 'full join', 'semi join', 'anti join'])
            if both and k < .55: out += f" {how} {text} using ({', '.join(R.sample(both, R.randrange(1, len(both) + 1)))})"
            elif both and k < .62 and how[0] not in 'sa': out += f' natural {how} {text}'
            elif k < .9 or how[0] in 'sa':
                here = Names(tables, None)
                out += f' {how} {text} on {here.column()} = {name}.{pick(cols)}'
            else: out += f'{pick([",", " cross join"])} {text}'
            if how[0] in 'sa' and ('semi' in out[-200:] or 'anti' in out[-200:]) and f'{how} {text}' in out: continue
        tables.append((name, cols))
    return out, tables


def star(tables):
    """`*` with changes, and the names that it may have after them."""
    names = [c for _, cols in tables for c in cols]
    q = pick(['', '', '', pick(tables)[0] + '.'])
    if q: names = dict(tables)[q[:-1]]
    more = ''
    if chance(.35):
        c = pick(names)
        name, cols = pick(tables)
        more += f' exclude ({c if q or chance(.5) else name + "." + pick(cols)})'
    if chance(.2): more += f' replace ({pick(names)} * 10 as {pick(names)})'
    elif chance(.25): more += f" rename ({pick(names)} as {pick(['a', 'z', 'b'])})"
    return f'{q}*{more}', names


def select(around, d, width=None):
    f, tables = source(around, d)
    s = Names(tables, around)
    where = f' where {test(s, d)}' if chance(.4) else ''
    k = R.random()
    if width is None and k < .25:
        item, names = star(tables)
        return f'select {item} from {f}{where}', names, s
    if k > .8:
        keys = [value(s, 0, .05) for _ in range(max(1, (width or R.randrange(2, 4)) - 1))]
        names = [pick('abkz') for _ in keys] + ['n']
        by = pick([lambda: ', '.join(keys), lambda: 'all', lambda: ', '.join(str(i + 1) for i in range(len(keys)))])()
        having = f" having {pick(['count(*) > 0', 'n > 1', keys[0] + ' > 1'])}" if chance(.3) else ''
        items = [f'{e} as {n}' for e, n in zip(keys, names)] + [f"{pick(['count', 'sum', 'max'])}({s.column(.05)}) as n"]
        if width == 1: items, names, by = items[:1], names[:1], by if by == 'all' else by.split(', ')[0]
        return f"select {', '.join(items)} from {f}{where} group by {by}{having if width != 1 else ''}", names, s
    items, names = [], []
    for _ in range(width or R.randrange(1, 4)):
        e = value(s, d)
        if chance(.4) or not e.replace('.', '').replace('_', '').isalnum() or e[0].isdigit():
            names.append(pick('abcdxz'))
            items.append(f'{e} as {names[-1]}')
        else:
            names.append(e.split('.')[-1])
            items.append(e)
    return f"select {pick(['', '', '', 'distinct '])}{', '.join(items)} from {f}{where}", names, s


CTES = dict(BASE)


def query(around, d, top=False):
    q, names, s = select(around, d)
    parts = 1
    if '*' not in q.split(' from ')[0] and chance(.4):
        for _ in range(pick([1, 1, 2])):
            r, more, _ = select(around, d, len(names))
            if chance(.25) and parts == 1: r, more = f'({r} union all {select(around, 0, len(names))[0]})', names
            op = pick(['union', 'union all', 'union all', 'except', 'intersect'])
            if op.startswith('union') and len(set(names)) == len(names) and set(names) == set(more) and chance(.4): op += ' by name'
            q += f' {op} {r}'
            parts += 1
    if top or chance(.25):
        by = []
        for _ in range(R.randrange(1, 3)):
            by.append(pick([lambda: pick(names), lambda: pick(names), lambda: str(R.randrange(1, len(names) + 1)) if '*' not in q.split(' from ')[0] else pick(names), lambda: s.column(0), lambda: s.column(0) + ' + 1', lambda: f'-{pick(names)}',
                            lambda: f'{pick(names)} in (select a from v)'])() + pick(['', ' desc', ' nulls first']))
        # Sometimes so that no two rows tie, which makes their order comparable.
        if top and '*' not in q.split(' from ')[0] and chance(.5): by += [str(i + 1) for i in range(len(names))]
        q += ' order by ' + ', '.join(by)
    return q, names


def whole():
    global CTES
    CTES = dict(BASE)
    extra = ''
    for _ in range(pick([0, 0, 1, 2])):
        q, names = query(None, 1)
        name = pick(['w', 'x', 'r'])
        if name in CTES or len(set(names)) < len(names) or '*' in q.split(' from ')[0]: continue
        extra += f', {name} as {pick(["", "", "materialized ", "not materialized "])}({q})'
        CTES[name] = names
    q, _ = query(None, 2, True)
    return f'with {HEAD}{extra} {q}'


def theirs(q):
    c = C.cursor()
    try:
        r = c.execute(q)
        return [x[0] for x in r.description], [tuple(row) for row in r.fetchall()]
    except duckdb.Error as e: return str(e).split('\n')[0]


def ours(q):
    r = subprocess.run([BIN, '--folder', T, q], capture_output=True, text=True, timeout=60)
    if r.returncode: return r.stderr.strip()[:200] or f'crash {r.returncode}'
    lines = [x for x in r.stdout.split('\n') if x]
    return lines[0].split(','), [tuple(x.split(',')) for x in lines[1:]]


def ordered(q, rows):
    """Whether the order names all that a row has: a place for each column."""
    by = q.rsplit(' order by ', 1)[1]
    return ')' not in by and {str(i + 1) for i in range(len(rows[0]))} <= {x.split()[0] for x in by.split(', ')}


C = duckdb.connect()
rows = lambda all: [tuple(map(show, r)) for r in all]
show = lambda v: 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
seen = collections.Counter()
with ThreadPoolExecutor(4) as pool:
    qs = [whole() for _ in range(N)]
    for q, want, got in zip(qs, map(theirs, qs), pool.map(ours, qs)):
        if isinstance(want, str) and isinstance(got, str): kind = 'both refuse'
        elif isinstance(want, str): kind = 'only DuckDB refuses'
        elif isinstance(got, str): kind = 'ONLY ICEBLOOD REFUSES'
        elif collections.Counter(tuple(map(show, r)) for r in want[1]) != collections.Counter(got[1]): kind = 'DIFFERENT ROWS'
        # DuckDB numbers repeated names where it computes the order of a set operation.
        elif want[0] != got[0] and [n.split('_')[0] for n in want[0]] != got[0]: kind = 'DIFFERENT NAMES'
        elif rows(want[1]) != got[1] and ordered(q, want[1]): kind = 'DIFFERENT ORDER'
        else: kind = 'same'
        seen[kind] += 1
        if kind not in ('both refuse', 'same') and (kind != 'only DuckDB refuses' or '-v' in sys.argv): print(f'--- {kind}\n{q.replace(HEAD, "HEAD")}\n  DuckDB   {str(want)[:300]}\n  iceblood {str(got)[:300]}')
print(dict(seen))
sys.exit(any(k.startswith(('DIFFERENT', 'ONLY')) for k in seen))
