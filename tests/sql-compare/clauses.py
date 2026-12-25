# clauses.py BIN SEED N [-v]: the clauses of one SELECT against each other, checked against DuckDB with column names and order: GROUP
# BY of positions, aliases, ALL, constants, sets, ROLLUP and CUBE; HAVING and QUALIFY that name aliases; DISTINCT and DISTINCT ON;
# ORDER BY of aliases, positions, ALL and what isn't selected; expressions that fold to a constant or NULL, over tables with rows,
# without rows and with filters that keep none. `-v` shows those that only DuckDB refuses. For pkg/engine/bind.blood. Needs duckdb.
import collections, csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-clauses-')
pick, chance = R.choice, lambda p: R.random() < p
TABLES = '''create temp table t as select * from (values (1, 2, 'a', true), (1, 3, 'b', false), (2, null, 'a', null), (2, 2, null, true), (null, 1, 'c', false), (null, 1, 'c', null), (3, 3, 'B', true)) v(i, j, s, b);
create temp table e as select * from t where false'''
# What reads columns, what folds although it does, and what reads none.
READ = ['i', 'j', 's', 'b', 'i + 1', 'i + j', 'coalesce(i, 0)', 'upper(s)', 'i % 2', 'j is null', 'case when i > 1 then s end', 'i > j', '-j', 'greatest(i, j)']
FOLDS = ['i = null', 'b and false', 'b or true', 'i * null', 'nullif(i, i)', 'case when false then i else 7 end', 'coalesce(5, i)', 's || null', 'i is null and false', 'i in (null)', 'case when true then 1 else j end']
CONST = ['1 + 1', 'null', "'k'", 'true', 'null::int', "upper('q')", '2.5', '(select 3)', "date '2024-01-01'"]
AGGS = ['count(*)', 'sum(i)', 'max(s)', 'min(j)', 'count(distinct j)', 'count(i)', 'sum(j) filter (where b)', 'max(null::int)', 'sum(1)', 'count(null)', 'bool_or(b)', 'avg(i)', 'max(i) + min(j)', 'coalesce(sum(i), 0)']


def value(): return pick(READ if chance(.6) else FOLDS if chance(.65) else CONST)


def test(names):
    x = pick(names)
    return pick([f'{x} is not null', f'{x} is null', f'({x})::varchar > \'1\'', f'({x})::varchar <> \'2\'', 'true', 'null', 'false', f'{x} is distinct from null and true'])


def order(names, n, extra):
    if chance(.35): return ' order by all' + pick(['', ' desc', ' nulls first'])
    # Every output follows, so that the order is one.
    keys = [str(pick(range(1, n + 1))) if chance(.3) else pick(names + extra) for _ in range(R.randrange(1, 3))]
    return ' order by ' + ', '.join([k + pick(['', ' desc', ' nulls first', ' desc nulls last']) for k in keys] + [str(i + 1) for i in range(n)])


def query():
    source = pick(['t', 't', 't', 'e', '(select * from t limit 0) t', '(select * from t order by i) t'])
    where = pick(['', '', '', ' where i > 9', ' where i >= 1', ' where false', ' where null', ' where b is not false', ' where i = null'])
    kind, tail = R.random(), ''
    alias = lambda n: pick([f'c{n}', f'c{n}', f'c{n}', 'i', 'j', 's'])
    if kind < .55:
        # DuckDB counts a key that a position or an alias repeats as another one, whose groups show NULL in the column.
        keys = list(dict.fromkeys(value() for _ in range(R.randrange(0, 4))))
        items = [(k, alias(n)) for n, k in enumerate(keys)] + [(pick(AGGS), f'a{n}') for n in range(R.randrange(0 if keys else 1, 3))]
        if chance(.2): items.append((pick(CONST), 'k'))
        R.shuffle(items)
        text = [f'{e} as {a}' if chance(.8) or 'select' in e else e for e, a in items]
        names = [a for (e, a), x in zip(items, text) if ' as ' in x] or ['count(*)']
        refs = [pick([k, k, str(1 + [e for e, _ in items].index(k))]) for k in keys]
        group = pick([f" group by {', '.join(refs)}", ' group by all', ' group by all', f" group by rollup ({', '.join(refs)})", f" group by cube ({', '.join(refs)})", f" group by grouping sets (({', '.join(refs)}), ())", f" group by {', '.join(refs)}, ()"]) if keys else pick(['', ' group by ()', ' group by all'])
        tail = group + (f' having {test(names + AGGS[:4])}' if chance(.35) else '')
        extra = AGGS[:4]
    else:
        items = [(value() if chance(.8) else pick(['count(*) over ()', 'sum(i) over (partition by j)', 'row_number() over (partition by i order by j, s, b)', 'count(i = null) over (partition by b and false)', 'rank() over (order by i * null)']), alias(n)) for n in range(R.randrange(1, 4))]
        text = [f'{e} as {a}' if chance(.8) or 'select' in e else e for e, a in items]
        names = [a for (e, a), x in zip(items, text) if ' as ' in x] or ['i']
        extra = READ[:6]
        if chance(.25): tail = f' qualify {pick([test(names), "row_number() over (order by i, j, s, b) <= 3", "count(*) over (partition by i * null) > 1"])}'
        elif chance(.4): text[0], extra = 'distinct ' + text[0], []
        elif chance(.3): text[0] = f'distinct on ({pick(READ + FOLDS)}) ' + text[0]
    ordered = order(names, len(items), extra) if chance(.7) else ''
    # Otherwise any row of a group can be the one that stays.
    if 'distinct on' in text[0]: ordered = ' order by all'
    limit = f' limit {R.randrange(0, 4)}' + pick(['', ' offset 1']) if ordered and chance(.25) else ''
    return f"select {', '.join(text)} from {source}{where}{tail}{ordered}{limit}", bool(ordered)


def theirs(q):
    try:
        r = LAKE.execute(q)
        return [d[0] for d in r.description], [tuple(map(show, row)) for row in r.fetchall()]
    except duckdb.Error as e: return str(e).split('\n')[0]


def ours(q):
    r = subprocess.run([BIN, '--folder', T, f"{TABLES};select 'done' as setup;{q}"], capture_output=True, text=True, timeout=60)
    if r.returncode: return r.stderr.strip()[-200:] or f'crash {r.returncode}'
    rows = list(csv.reader(io.StringIO(r.stdout.split('setup\ndone\n')[-1])))
    return rows[0], [tuple(x) or ('',) for x in rows[1:]]


def near(v):
    try: return f'{float(v):.12g}'
    except ValueError: return v


show = lambda v: 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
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
