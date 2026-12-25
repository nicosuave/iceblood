# prepared.py BIN SEED N [-v]: random prepared statements, checked against DuckDB with their column names: parameters in the select
# list, filters, join conditions, IN lists, CASE, casts, functions, HAVING, windows, subqueries, LIMIT and OFFSET, by number, by name
# and as `?`, each executed with two or three sets of values of several types, nulls included. A statement that only iceblood
# refuses is an error; `-v` shows those that only DuckDB refuses. For pkg/sql/kept.blood and filled.blood. Needs duckdb.
import collections, csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-prepared-')
pick, chance = R.choice, lambda p: R.random() < p
TABLES = '''create temp table t as select * from (values (1, 'a', date '2024-01-01', 1.50, 2.5::double, true), (2, 'Bb', date '2024-02-01', 2.25, null, false), (3, null, null, -1.00, 0.5::double, null), (null, 'c%', date '2023-12-31', null, 1e3::double, true), (5, '', date '2024-01-15', 10.00, -2.0::double, false)) v(i, s, d, m, x, b);
create temp table u as select * from (values (1, 'a', 10), (1, 'z', 20), (3, 'Bb', null), (4, null, 40)) v(i, s, n)'''
VALUES = {'i': ['1', '2', '3', '5', '-1', '0', 'null', '3000000000'], 's': ["'a'", "'Bb'", "'%b'", "''", 'null', "'c'"], 'd': ["date '2024-01-01'", "date '2024-01-20'", "'2024-02-01'", 'null'], 'm': ['1.5', '2.25', '10', '-1', '0.125', 'null'],
          'x': ['0.5', '2', '1e3', 'null'], 'b': ['true', 'false', 'null'], 'n': ['0', '1', '2', '3']}


class Statement:
    def __init__(self):
        self.style, self.kinds = pick(['$', '$', '?', 'name']), []
        self.text = self.select()

    def value(self, kind):
        """A parameter for a value of this kind, or one used before."""
        old = [i for i, k in enumerate(self.kinds) if k == kind]
        if self.style == '?' or not old or chance(.75):
            self.kinds.append(kind)
            i = len(self.kinds) - 1
        else: i = pick(old)
        return {'$': f'${i + 1}', '?': '?', 'name': f'$p{i}'}[self.style]

    def scalar(self, kind=None):
        """An expression of a kind, over t."""
        kind = kind or pick('isdmxb')
        v = self.value
        return kind, pick({
            'i': [lambda: 'i', lambda: f"i + {v('i')}", lambda: f"coalesce(i, {v('i')})", lambda: f"{v('i')}::int", lambda: f"cast({v('i')} as bigint) * 2", lambda: f"case when b then i else {v('i')} end", lambda: f"length({v('s')}::varchar)", lambda: f"abs({v('i')})", lambda: f"greatest(i, {v('i')})"],
            's': [lambda: 's', lambda: f"s || {v('s')}", lambda: f"coalesce(s, {v('s')})", lambda: f"{v('s')}::varchar", lambda: f"case i when {v('i')} then 'one' else s end", lambda: f"substr(s, {v('n')})", lambda: f"concat(s, {v('i')})", lambda: f"upper({v('s')})", lambda: f"nullif(s, {v('s')})"],
            'd': [lambda: 'd', lambda: f"d + {v('n')}::int", lambda: f"coalesce(d, {v('d')})", lambda: f"{v('d')}::date", lambda: f"d - to_days({v('n')}::int)", lambda: f"least(d, {v('d')}::date)"],
            'm': [lambda: 'm', lambda: f"m * {v('m')}", lambda: f"m + {v('i')}", lambda: f"coalesce(m, {v('m')})", lambda: f"round(m, {v('n')}::int)"],
            'x': [lambda: 'x', lambda: f"x / {v('x')}", lambda: f"x + {v('m')}", lambda: f"coalesce(x, {v('x')})", lambda: f"sqrt({v('n')})"],
            'b': [lambda: 'b', lambda: self.test()]}[kind])()

    def test(self, a='', joined=False):
        k = pick('iisdmxb')
        v, c = self.value, a + k
        out = pick([lambda: f"{c} {pick(['=', '<', '>=', '<>', 'is distinct from'])} {v(k)}", lambda: f"{v(k)} = {c}", lambda: f"{c} in ({v(k)}, {v(k)})", lambda: f"{c} between {v(k)} and {v(k)}",
                    lambda: f"{a}s like {v('s')}", lambda: f"{v('b')} and {c} is not null", lambda: f"{a}i in (select i from u where n > {v('i')})", lambda: f"exists (select 1 from u where u.i = {a or 't.'}i and u.s = {v('s')})", lambda: f"{a}i = any ([{v('i')}, {v('i')}])", lambda: f"{v(k)} is null"])()
        return f'({out} {pick(["and", "or"])} {self.test(a)})' if chance(.2) else out

    def select(self):
        k = R.random()
        v = self.value
        where = lambda a='': f' where {self.test(a)}' if chance(.6) else ''
        if k < .5:
            items = [self.scalar()[1] for _ in range(R.randrange(1, 4))]
            if chance(.2): items.append(v(pick('isdm')))
            q = f"select {', '.join(f'{e} as c{i}' if chance(.8) else e for i, e in enumerate(items))} from t{where()}"
        elif k < .7:
            key = self.scalar(pick('isb'))[1]
            q = f"select {key} as k, count(*) as n, {pick(['sum', 'max', 'min'])}({self.scalar(pick('imx'))[1]}) as a from t{where()} group by {pick(['1', 'k', 'all'])}" + (f' having count(*) >= {v("n")}' if chance(.5) else '')
        elif k < .85: q = f"select t.i, u.s, n from t {pick(['', 'left ', 'full '])}join u on t.i = u.i and {pick([lambda: 'u.n > ' + v('i'), lambda: 't.s = ' + v('s')])()}{where('t.')}"
        elif k < .93: q = f"select i, {pick(['lag', 'lead'])}(i, {v('n')}::int) over (order by i nulls last) as l, sum(i) over (order by i nulls last rows between {v('n')} preceding and current row) as r from t"
        else: q = f"with w as (select i, {v('i')} as p from t{where()}) select * from w union all select i, {v('i')} from u"
        if chance(.3): q = f"select * from ({q}) order by all limit {v('n')}" + (f" offset {v('n')}" if chance(.5) else '')
        return q

    def runs(self):
        for _ in range(R.randrange(2, 4)):
            vs = [pick(VALUES[k]) for k in self.kinds]
            yield 'execute p' + (f"({', '.join(f'p{i} := {v}' if self.style == 'name' else v for i, v in enumerate(vs))})" if vs else '')


def theirs(p, runs):
    c = duckdb.connect()
    out = []
    try:
        for x in (TABLES + ';\n' + p).split(';\n'): c.execute(x)
    except duckdb.Error as e: return [str(e).split('\n')[0]] * len(runs)
    for x in runs:
        try:
            r = c.execute(x)
            out.append(([d[0] for d in r.description], [tuple(map(show, row)) for row in r.fetchall()]))
        except duckdb.Error as e: out.append(str(e).split('\n')[0])
    return out


def ours(p, runs):
    out = []
    for x in runs:
        r = subprocess.run([BIN, '--folder', T, f"{TABLES};{p};select 'done' as setup;{x}"], capture_output=True, text=True, timeout=60)
        rows = list(csv.reader(io.StringIO(r.stdout.split('setup\ndone\n')[-1])))
        out.append((rows[0], [tuple(x) or ('',) for x in rows[1:]]) if not r.returncode else r.stderr.strip()[-200:] or f'crash {r.returncode}')
    return out


def near(a, b):
    """The same rows, doubles by 12 digits."""
    def key(v):
        try: return f'{float(v):.12g}' if '.' in v or 'e' in v else v
        except ValueError: return v
    return collections.Counter(tuple(map(key, r)) for r in a) == collections.Counter(tuple(map(key, r)) for r in b)


show = lambda v: 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
seen = collections.Counter()
with ThreadPoolExecutor(4) as pool:
    ps = [(f'prepare p as {s.text}', list(s.runs())) for s in (Statement() for _ in range(N))]
    for (p, runs), wants, gots in zip(ps, [theirs(*x) for x in ps], pool.map(lambda x: ours(*x), ps)):
        for x, want, got in zip(runs, wants, gots):
            if isinstance(want, str) and isinstance(got, str): kind = 'both refuse'
            elif isinstance(want, str): kind = 'only DuckDB refuses'
            elif isinstance(got, str): kind = 'ONLY ICEBLOOD REFUSES'
            elif not near(want[1], got[1]): kind = 'DIFFERENT ROWS'
            elif want[0] != got[0]: kind = 'DIFFERENT NAMES'
            else: kind = 'same'
            seen[kind] += 1
            if kind not in ('both refuse', 'same') and (kind != 'only DuckDB refuses' or '-v' in sys.argv): print(f'--- {kind}\n{p};\n{x}\n  DuckDB   {str(want)[:300]}\n  iceblood {str(got)[:300]}')
print(dict(seen))
sys.exit(any(k.startswith(('DIFFERENT', 'ONLY')) for k in seen))
