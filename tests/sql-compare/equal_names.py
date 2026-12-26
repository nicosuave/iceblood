# equal_names.py BIN SEED N [-v]: which of several equal names a clause takes, against DuckDB. Three names stand for columns, aliases, columns
# of the query around, fields of structs and what `* RENAME`, `* REPLACE` and `COLUMNS(..) AS` make, in the select list, WHERE, GROUP BY with
# and without sets, HAVING, QUALIFY, DISTINCT ON, ORDER BY and inside of windows. All values differ, so that another column gives another
# answer, and the order of the rows counts. A query that only iceblood refuses is an error; those that only DuckDB refuses are counted, and
# shown with -v. For bind_name, order_expr and group_key in pkg/engine. Needs duckdb.
import collections, os, random, re, sys
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; chance = lambda p: R.random() < p
NAMES = ['a', 'b', 'x']


def table(name, n):
    """A FROM item: some of the names as columns, sometimes one of them a struct with fields of these names."""
    cols = R.sample(NAMES, C([1, 2, 2, 3]))
    salt = R.randrange(1, 9)
    kinds = ['struct' if chance(.15) else 'number' for _ in cols]
    def value(k, i, j):
        v = (i * C([1, 3, 7]) + salt * (j + 1) * 5) % 11 + j * 10
        return '{' + ', '.join(f"'{f}': {v + 100 * (m + 1)}" for m, f in enumerate(fields[j])) + '}' if k == 'struct' else str(v)
    fields = [R.sample(NAMES, 2) for _ in cols]
    rows = ', '.join('(' + ', '.join(value(k, i, j) for j, k in enumerate(kinds)) + ')' for i in range(n))
    return f'(values {rows}) {name}({", ".join(cols)})', [(name, c, k, f) for c, k, f in zip(cols, kinds, fields)]


def ref(tables, aliases=(), around=()):
    """Something that a name may stand for, now and then one that nothing has."""
    if chance(.65): return C([*[c for _, c, *_ in (*tables, *around)], *aliases, *aliases] if chance(.9) else NAMES)
    name, c, kind, fields = C([*tables, *around])
    if kind == 'struct': return C([f'{c}.{C(fields)}', f'{name}.{c}.{C(fields)}'])
    return f'{name}.{c}'


def expr(*names):
    r = ref(*names)
    return C([r, r, r, f'-{r}', f'{r} + 1', f'{r} % 3'])


def select(around=(), top=False):
    f, tables = table('t', C([3, 5]))
    if chance(.3):
        g, more = table('u', 2)
        f, tables = f'{f} cross join {g}', tables + more
    items, aliases = [], []
    grouped = chance(.4)
    k = R.random()
    if not grouped and k < .35:
        # Changes of the star.
        a, b = C(tables)[1], C(NAMES)
        items = [C([f'* rename ({a} as {b})', f'* replace (-{a} as {a})', f"columns('{a}') as {b}", f"columns('{a}') + 1 as {b}", f"-columns('^[ab]$') as {b}", '*', f'* exclude ({a})', f"columns('{a}')", 't.*'])]
        aliases = [b]
    for _ in range(C([1, 1, 2]) if items else C([2, 2, 3])):
        e = expr(tables, (), around)
        if grouped and chance(.25): e = f'{C(["max", "min", "sum"])}({e})'
        elif not grouped and chance(.15): e = f'row_number() over (order by {expr(tables, aliases, around)}, {", ".join(f"{t}.{c}" for t, c, *_ in tables)})'
        if chance(.6):
            aliases.append(C(NAMES))
            e += f' as {aliases[-1]}'
        items.insert(R.randrange(len(items) + 1), e)
    q = f'select {"{on}"}{", ".join(items)} from {f}'
    names = (tables, aliases, around)
    if chance(.35): q += f' where {expr(*names)} {C(["<>", ">", "<"])} {C([expr(*names), str(R.randrange(30))])}'
    if grouped:
        keys = [C([lambda: expr(*names), lambda: C(NAMES), lambda: str(R.randrange(1, len(items) + 1))])() for _ in range(C([1, 2, 3]))]
        q += ' group by ' + C([', '.join(keys), 'all', f'rollup ({", ".join(keys)})', f'rollup ({keys[0]}), {keys[-1]}', f'grouping sets (({", ".join(keys)}), ({keys[0]}))'])
        # DuckDB takes an item that is in the list twice for two keys of a grouping set, and shows null for one of them.
        sets = ' rollup ' in q or ' grouping sets ' in q
        if not sets and chance(.4): q += f' having {C([expr(*names), "max(" + expr(*names) + ")"])} {C(["<>", ">"])} {R.randrange(20)}'
    if chance(.3) and not (grouped and sets): q += f' qualify {C([expr(*names), "row_number() over (order by " + ", ".join([expr(*names), expr(*names)] + ([] if grouped else [f"{t}.{c}" for t, c, *_ in tables])) + ")"])} {C(["<", ">", "<>"])} {C([expr(*names), str(R.randrange(12))])}'
    on = f'distinct on ({expr(*names)}) ' if chance(.15) else 'distinct ' if chance(.05) else ''
    if top or on or chance(.2):
        # No two rows tie: the places of all items follow, and the columns where the query still has them.
        ties = [str(i + 1) for i in range(len(items))] + ([] if grouped or on else [f'{t}.{c}' for t, c, *_ in tables])
        q += ' order by ' + ', '.join([expr(*names) + C(['', ' desc']) for _ in range(C([1, 2]))] + ties)
    return q.replace('{on}', on, 1), on


def query():
    if chance(.55): return select(top=True)
    g, outer = table('o', 2)
    if chance(.7):
        q, on = select([o for o in outer])
        return f'select * from {g} cross join lateral ({q}) q', on or ' '
    # The rows of a query around it, one value for each.
    q, on = select([o for o in outer])
    return f'select {C(["(select count(*) from (" + q + "))", "exists (" + q + ")"])}, {C(NAMES)} from {g}', on or ' '


def show(v):
    if v is None or isinstance(v, (int, str, bool)): return v
    return {k: show(x) for k, x in v.items()} if isinstance(v, dict) else int(v)


D = duckdb.connect()
S = engines.Session('names', BIN, [], [])
seen = collections.Counter()
for _ in range(N):
    q, loose = query()
    try: want = [tuple(map(show, r)) for r in D.execute(q).fetchall()]
    except duckdb.Error as e: want = str(e).split('\n')[0]
    try: got = [tuple(map(show, r)) for r in S.rows(q)]
    except engines.Refused as e: got = str(e)[:200]
    except engines.Broken as e: got, broken = str(e)[:300], True
    key = lambda rows: sorted(rows, key=repr)
    whole = lambda rows: {repr(r) for r in rows if None not in r}
    if isinstance(want, str) and isinstance(got, str): kind = 'both refuse'
    elif isinstance(want, str): kind = 'only DuckDB refuses'
    # An aggregate of an outer column alone below another subquery, places in ORDER BY that aren't there, and a struct beside a number, which DuckDB refuses once there are rows.
    elif isinstance(got, str) and ('must be in GROUP BY' in got and '(select' in q or 'is not one of the' in got or 'a comparison has both' in got): kind = 'known refusal'
    elif isinstance(got, str): kind = 'ONLY ICEBLOOD REFUSES'
    # DuckDB takes an expression that is a key twice for two keys, and shows NULL where one of them is left out, or sorts by nothing.
    elif want != got and any(s in q for s in (' rollup ', ' cube ', ' grouping sets ')) and (whole(want) == whole(got) or re.search(r' group by .*[(, ]\d[,)]', q)): kind = 'other nulls in grouping sets'
    elif key(want) != key(got) and ('distinct on' not in q or len(want) != len(got)): kind = 'DIFFERENT ROWS'
    elif want != got and re.search(r' group by \d,| group by .*, \d\b', q): kind = 'other nulls in grouping sets'
    elif not loose and want != got: kind = 'DIFFERENT ORDER'
    else: kind = 'same'
    seen[kind] += 1
    if kind.isupper() or kind == 'only DuckDB refuses' and '-v' in sys.argv: print(f'--- {kind}\n{q}\n  DuckDB   {str(want)[:300]}\n  iceblood {str(got)[:300]}')
S.close()
print(seed, dict(seen))
sys.exit(any(k.isupper() for k in seen))
