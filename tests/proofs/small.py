#!/usr/bin/env python3
"""Runs queries over every small table and compares each answer with SQLite's.

For each query below, the engine, compiled from this tree, answers it over all tables of a few rows whose values are null or one of
two or three constants. That goes the whole way: binding, the optimizer's rewrites, lowering, scans of Parquet files, joins and
groupings, windows and sorts. SQLite answers the same, and the bags of rows must be equal, and their order where the query says one. Rows
that a statement writes are read back from the file or table. So for each query it is a proof by exhaustion for these
tables, and says nothing of larger ones. What depends on how large a table is runs again on a build whose limits are those of
tests/sql-compare/tiny.sh, and on one where tables of two rows go to disk.

    python3 tests/proofs/small.py [--part NAME] [-k TEXT] [--limits normal|tiny|spilling] [--breaks]

It takes one to three minutes to build each engine. Needs only the standard library, with SQLite 3.39 or later.
"""
import argparse, itertools, math, multiprocessing, os, pathlib, re, shutil, sqlite3, subprocess, sys, tempfile

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
import changes


# ---- tables

def tables():
    """All tables (k BIGINT, x INTEGER, s VARCHAR), as bags of rows, and where the first of each kind is with how many there are."""
    out, places = [], {}
    # Numbers: s says the same as k, so that it can be a key too.
    row = [(k, x, None if k is None else 'ab'[k]) for k in (None, 0, 1) for x in (None, 0, 1)]
    for n in range(5):
        out += itertools.combinations_with_replacement(row, n)
        places[f'numbers{n}'] = (0, len(out))
    # No key is 0 here, as a column that isn't read may look like that. Texts: as long in characters as in bytes or not, and one too long to be told by a number.
    row = [(k, None, s) for k in (None, 1) for s in (None, '', 'ab', 'é', 'more than eight bytes')]
    first = len(out)
    for n in range(4):
        out += itertools.combinations_with_replacement(row, n)
        places[f'texts{n}'] = (first, len(out) - first)
    # Rows whose x says their order, one of two partitions and three texts for each. They are in the file in an order that differs from table to table.
    row = [(k, s) for k in (None, 1) for s in (None, 'b', 'a text of many bytes')]
    first = len(out)
    for n in range(5):
        for rows in itertools.product(row, repeat=n):
            mixed = list(itertools.permutations(range(n)))
            out.append([(rows[i][0], i, rows[i][1]) for i in mixed[len(out) * 7 % len(mixed)]])
        places[f'rows{n}'] = (first, len(out) - first)
    # Reals: k is a REAL and x a DOUBLE, whose zero is the negative one. SQLite has no NaN, see `NAN`.
    for name, xs, most in (('nans', (None, 0, NAN), 2), ('reals', (None, 0, INF, NAN), 3)):
        row = [(k, x, None if k is None else 'ab'[k > 0]) for k in (None, 0, NAN) for x in xs]
        first = len(out)
        for n in range(most + 1):
            out += map(Reals, itertools.combinations_with_replacement(row, n))
            places[f'{name}{n}'] = (first, len(out) - first)
    # The same rows in two files, in an order that the table declares, so that a sort may be left out. Of some, each file had one more
    # row that was deleted, and takes every other row, so that the files overlap.
    for name, n, kind, gone in (('files', 2, tuple, (False, True)), ('files', 3, tuple, (False,)), ('realfiles', 2, Reals, (False, True))):
        places[f'{name}{n}'] = (len(out), 0)
        row = [(k, x, None if k is None else 'ab'[k > 0]) for k in (None, 0, NAN if kind is Reals else 1) for x in (None, 0, NAN if kind is Reals else 1)]
        for m in range(n + 1):
            for rows in itertools.combinations_with_replacement(row, m):
                out += [Filed(kind, rows, order, with_gone) for order in ORDERS for with_gone in gone]
        places[f'{name}{n}'] = (places[f'{name}{n}'][0], len(out) - places[f'{name}{n}'][0])
    return out, places


# The orders of tables, and how Python sorts by them.
ORDERS = {
    'k nulls last, x nulls last': lambda r: [(v is None, v or 0) for v in r[:2]],
    'k desc nulls first, x desc nulls first': lambda r: [(v is not None, -(v or 0)) for v in r[:2]],
    'x nulls first': lambda r: (r[1] is not None, r[1] or 0),
}


# SQLite has neither NaN nor a way to write infinity that adds up as one. NaN equals itself and is above all other numbers, so any number
# above the others stands for it wherever values are only compared. What calculates goes through `reckon`, which takes them for what they are.
NAN, INF = 10 ** 15, 10 ** 12


class Reals(tuple):
    """The rows of a table (k REAL, x DOUBLE, s VARCHAR)."""


class Filed(tuple):
    """The rows of a table with a declared order, in two files."""
    def __new__(cls, kind, rows, order, gone):
        self = super().__new__(cls, sorted(rows, key=ORDERS[order]))
        self.kind, self.order, self.gone = kind, order, gone
        return self


def meant(v):
    return v if v is None or abs(v) < INF else math.nan if v == NAN else math.copysign(math.inf, v)


def stood_for(v):
    return v if v is None else NAN if math.isnan(v) else (INF if v > 0 else -INF) if math.isinf(v) else int(v) if v == int(v) else v


def reckon(a, op, b):
    """`a op b`, with NaN and infinities as in IEEE 754."""
    if a is None or b is None:
        return None
    a, b = meant(a), meant(b)
    return stood_for(a + b if op == '+' else a - b if op == '-' else a * b)


class Sum:
    """sum(), as an aggregate and as a window function."""
    def __init__(self):
        self.values = []

    def step(self, v):
        self.values += [] if v is None else [meant(v)]

    def inverse(self, v):
        if v is not None:
            v = meant(v)
            self.values.remove(next(x for x in self.values if x == v or x != x and v != v))

    def value(self):
        return stood_for(sum(self.values)) if self.values else None

    finalize = value


class Avg(Sum):
    def value(self):
        return stood_for(sum(self.values) / len(self.values)) if self.values else None

    finalize = value


def literal(v, typ):
    if v is not None and typ in ('real', 'double'):
        v = "'nan'" if v == NAN else "'inf'" if v == INF else "'-0.0'" if v == 0 and typ == 'double' else v
    return f'null::{typ}' if v is None else f"'{v}'::{typ}" if typ == 'varchar' else f'{v}::{typ}'


def create(i, rows):
    """The statements that make a table, one a line."""
    k_type, x_type = ('real', 'double') if Reals in (type(rows), getattr(rows, 'kind', None)) else ('bigint', 'integer')
    said = [f"({literal(k, k_type)}, {literal(x, x_type)}, {literal(s, 'varchar')})" for k, x, s in rows]
    if isinstance(rows, Filed):
        out = [f'create table t{i} (k {k_type}, x {x_type}, s varchar)', f'alter table t{i} write ordered by {rows.order}']
        for part in (said[::2], said[1::2]) if rows.gone else (said[:len(said) // 2], said[len(said) // 2:]):
            part += [f"(0::{k_type}, 7::{x_type}, 'gone')"] if rows.gone else []
            out += [f"insert into t{i} values {', '.join(part)}"] if part else []
        return '\n'.join(out + ([f"delete from t{i} where s = 'gone'"] if rows.gone else []))
    if not rows:
        return f'create table t{i} (k {k_type}, x {x_type}, s varchar)'
    return f"create table t{i} as select * from (values {', '.join(said)}) v(k, x, s)"


# ---- queries

# Each is (kind of A, kind of B or None, text). A and B are the tables. A fourth says what SQLite is asked in place of the text.
def with_cases():
    """A CASE beside a join key, whose condition is known when the query is planned, once a subquery has run, or never."""
    known = ['true', 'false', 'null', '(select count(*) >= 0 from B)', '(select count(*) < 0 from B)', '(select max(k) > 0 from B)']
    asked = ['b.k', 'b.x = b.k', 'a.k = b.k', 'a.k = b.k and a.k = b.x', 'a.x > b.x', 'b.x is null', 'a.k = a.x']
    conds = [f'case when {y} then {c} else {d} end' for y in known for c in asked[1:] for d in ('a.x > 0', 'b.k = b.x', 'null') if c != d]
    conds += [f'case when {y} then {c} else {d} end = {e}' for y in known for c, d, e in [('b.x', 'a.x', 'b.x'), ('a.x', 'b.x', 'b.x'), ('b.k', 'a.k', 'b.x'), ('a.k', 'a.x', 'b.k'), ('b.x', 'null', 'a.k'), ('a.k', 'b.k', 'a.k')]]
    for c in conds:
        for q in ('select a.k, a.x, b.k, b.x from A a, B b where {}', 'select a.k, a.x, b.k, b.x from A a join B b on a.k = b.k where {}',
                  'select a.k, a.x, b.k, b.x from A a left join B b on {}', 'select a.k, a.x, b.k, b.x from A a left join B b on a.k = b.k and {}',
                  'select a.k, a.x, b.k, b.x from A a left join B b on a.k = b.k where {}', 'select a.k, a.x from A a where exists (select 1 from B b where {})',
                  'select a.k, a.x from A a where not exists (select 1 from B b where a.k = b.k and {})', 'select a.k, a.x, b.k, b.x from A a full join B b on a.k = b.k where {}'):
            yield 'numbers1', 'numbers2', q.format(c)


def bounded():
    """HAVING, and other filters over groups, that a grouping is told of."""
    counts = ['count(*)', 'count(x)', 'count(distinct x)', 'sum(x)', 'min(x)', 'max(x)', 'sum(x) filter (where k = 0)', 'count(distinct k + x)', 'min(k + x)']
    asks = ['{} > 1', '{} >= 1', '{} < 1', '{} <= 0', '{} = 1', '{} <> 1', '1 < {}', '{} between 1 and 2', '{} > 0 and {} < 2', '{} is null', 'not {} > 0', '{} > 0 or {} is null', '{} = null', '{} in (0, 2)']
    for c in counts:
        for a in asks:
            h = a.replace('{}', c)
            yield 'numbers3', None, f'select k, {c} from A group by k having {h}'
            yield 'numbers3', None, f'select {c} from A having {h}'
            yield 'numbers3', None, f'select k from A group by k having {h}'
            yield 'numbers3', None, f'select n, k from (select k, {c} n, count(*) m from A group by k) q where {a.replace("{}", "n")} and m < 3'
        for d in counts:
            for op in ('=', '<>', '<', '>='):
                if c < d or op == '<' and c != d:
                    yield 'numbers3', None, f'select k, {c} from A group by k having {c} {op} {d}'
        for q in ('select a.k, {} from A a join (select k kk, x xx from B) b on a.k = b.kk group by a.k having {} > 1', 'select a.k, {} from A a left join (select k kk, x xx from B) b on a.k = b.kk group by a.k having {} = 1',
                  'select b.k, n from (select k, {} n from A group by k) a join B b on n = b.x', 'select b.k, n from (select k, {} n from A group by k having {} > 0) a join B b on n = b.x and a.k = b.k',
                  'select b.k, n from B b left join (select k, {} n from A group by k having {} > 0) a on n = b.x', 'select k from B b where x in (select {} from A group by k having {} < 2)'):
            yield 'numbers2', 'numbers2', q.replace('{}', c)
    texts = ['count(distinct s)', 'count(s)', 'min(s)', 'max(s)', "count(distinct s) filter (where s <> 'ab')", 'sum(length(s))', 'count(distinct length(s))']
    for c in texts:
        for a in asks if 'm' not in c[0] else ["{} > 'ab'", "{} = 'ab'", "{} <= 'more than eight bytes'", "{} <> ''"]:
            for q in ('select k, {} from A group by k having ', 'select {} from A having ', 'select k from A group by k having '):
                yield 'texts3', None, q.replace('{}', c) + a.replace('{}', c)


def together():
    """Aggregates of one table that may take their rows from one scan."""
    wants = ['count(s)', 'count(*)', 'sum(length(s))', 'sum(bytes(s))', 'max(s)', 'count(distinct s)', 'min(length(s))', 'count(k)', 'sum(k)', "count(*) filter (where s = 'ab')", "sum(case when s = '' then 1 else 0 end)"]
    where = ['', ' where k = 1', ' where k >= 1', " where s <> ''", ' where k is null', ' where length(s) = 2']
    for c, d in itertools.product(wants, wants):
        yield 'texts2', None, f'select 1, cast({c} as varchar) v from A union all select 2, cast({d} as varchar) from A'
        yield 'texts2', None, f'select v, w from (select k, {c} v from A group by k) p join (select k kk, {d} w from A group by k) q on k is not distinct from kk'
        yield 'texts2', None, f'select v, w from (select {c} v from A) p, (select s, {d} w from A group by s) q'
        for u, w in itertools.product(where[:4], where):
            if (c, u) != (d, w) and (u or w):
                yield 'texts2', None, f'select 1, cast({c} as varchar) v from A{u} union all select 2, cast({d} as varchar) from A{w}'
        yield 'texts2', None, f'select (select {c} from A), (select {d} from A where k = 1), {c}, {d} from A'


def joined():
    """Joins of every kind with what the planner moves over them."""
    kinds = ['join', 'left join', 'right join', 'full join']
    on = ['a.k = b.k', 'a.k = b.k and a.x = b.x', 'a.k = b.k and a.x < b.x', 'a.k is not distinct from b.k', 'a.k = b.k and b.x = 1', 'a.k = b.k and a.x = 1', 'a.k = b.k or a.x = b.x', 'a.k = b.k and a.x is not distinct from b.x', 'a.k = b.k and b.x is null']
    then = ['', 'where b.k is null', 'where a.x = 1', 'where b.x = 1', 'where b.x is null', 'where a.x is null', 'where a.k = b.x', 'where a.x = b.x or b.x is null', 'where coalesce(a.k, b.k) = 1', 'where a.k = 1', 'where b.x is distinct from 1', 'where not (a.x = b.x)']
    for j, o, w in itertools.product(kinds, on, then):
        yield 'numbers2', 'numbers2', f'select a.k, a.x, b.k, b.x from A a {j} B b on {o} {w}'
    for j, o in itertools.product(kinds, on[:5]):
        for q in ('select count(*), count(a.k), sum(b.x) from', 'select a.k, count(*), count(b.x), sum(a.x) from', 'select b.k, max(a.x), count(distinct b.x) from', 'select distinct a.x, b.x from'):
            g = f' group by {q[7:10]}' if q[8] == '.' else ''
            yield 'numbers2', 'numbers2', f'{q} A a {j} B b on {o}{g}'
    inner = ['b.k = a.k', 'b.k = a.k and b.x = a.x', 'b.k = a.k and b.x > a.x', 'b.k is not distinct from a.k', 'b.x = 1', 'b.k = 1', 'b.k = a.k and b.x is null']
    for n, i in itertools.product(('', 'not '), inner):
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where {n}exists (select 1 from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where a.x = 1 or {n}exists (select 1 from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, a.x from A a where a.x {n}in (select b.x from B b where {i})'
        yield 'numbers2', 'numbers2', f'select a.k, {n}a.x in (select b.x from B b where {i}) from A a'
    for i in inner:
        for c in ('count(*)', 'count(b.x)', 'sum(b.x)', 'max(b.x)', 'coalesce(sum(b.x), 0)'):
            yield 'numbers2', 'numbers2', f'select a.k, (select {c} from B b where {i}) from A a'
            yield 'numbers2', 'numbers2', f'select a.k from A a where a.x = (select {c} from B b where {i})'


def chained():
    """Two and three joins in a row, each on a column of the one before it, with what SQLite is asked: each join over a query for those before it.

    A join passes its pairs on in parts, and the joins after it run on each part before it goes on, so what one keeps between two parts,
    another may not touch."""
    # P is the table before, Q the one that is joined. The last two are for ASOF joins, which also ask for the nearest row.
    conds = ['Q.k = P.k', 'Q.x < P.x', 'Q.x >= P.k', 'Q.x between P.k and P.x', 'P.x between Q.k and Q.x', 'Q.k = P.k and Q.x <= P.x', 'Q.k <> P.k', 'Q.x <= P.x', 'Q.k = P.k and Q.x > P.x']
    nearest = conds[-2:]
    kinds = ['join', 'left join', 'right join', 'full join', 'semi join', 'anti join', 'asof join', 'asof left join']
    def chain(tables, steps):
        """The text of a chain, the query for SQLite, and the columns that it has."""
        text, cols, last = f'{tables[0]} t0', ['t0.k', 't0.x'], 't0'
        flat = lambda c: c.replace('.', '_')
        asked = f'select k t0_k, x t0_x from {tables[0]}'
        for i, (kind, cond) in enumerate(steps, 1):
            on = cond.replace('P.', f'{last}.').replace('Q.', f't{i}.')
            before = re.sub(r'\bt(\d)\.', lambda m: f't{i}.' if int(m[1]) == i else f'p.t{m[1]}_', on)
            text += f' {kind} {tables[i]} t{i} on {on}'
            if kind in ('semi join', 'anti join'):
                asked = f"select * from ({asked}) p where {'not ' if kind[0] == 'a' else ''}exists (select 1 from {tables[i]} t{i} where {before})"
                continue
            joined, how = tables[i], kind
            if kind.startswith('asof'):
                # Rows that are equal are one, as which of them it finds isn't said.
                how = kind[5:]
                near = f"select {'max' if '<=' in cond else 'min'}(x) from {tables[i]} z where {before.replace(f't{i}.', 'z.')}"
                joined, before = f"(select distinct {'k' if 'Q.k' in cond else 'null k'}, x from {tables[i]})", f'{before} and t{i}.x = ({near})'
            asked = f"select {', '.join('p.' + flat(c) for c in cols)}, t{i}.k t{i}_k, t{i}.x t{i}_x from ({asked}) p {how} {joined} t{i} on {before}"
            cols, last = [*cols, f't{i}.k', f't{i}.x'], f't{i}'
        return text, asked, cols
    def told(kind):
        return nearest if kind.startswith('asof') else conds
    def known(cols, steps):
        # ASOF without a key may find rows with other keys.
        return [c for c in cols if not (c[-1] == 'k' and steps[int(c[1]) - 1 if c[1] != '0' else 0][0].startswith('asof') and c[1] != '0' and 'Q.k' not in steps[int(c[1]) - 1][1])]
    n = 0
    def sizes():
        return {0: ('numbers2', 'numbers2'), 5: ('numbers1', 'numbers3')}.get(n % 11, (('numbers2', 'numbers1'), ('numbers1', 'numbers2'))[n % 2])
    def whole(tables, steps):
        text, asked, cols = chain(tables, steps)
        some = known(cols, steps)
        return f"select {', '.join(some)} from {text}", f"select {', '.join(c.replace('.', '_') for c in some)} from ({asked}) q"
    def follows(steps):
        # What an ASOF join found is only asked for its value.
        loose = False
        for kind, cond in steps:
            if loose and 'P.k' in cond:
                return False
            if kind not in ('semi join', 'anti join'):
                loose = kind.startswith('asof') and 'Q.k' not in cond
        return True
    two = [((j, c), (l, d)) for j in kinds for l in kinds for c in told(j) for d in told(l)]
    for i, steps in enumerate(two):
        if not follows(steps):
            continue
        n += 1
        # Ranges twice in a row are asked in all ways, others in every third.
        if i % 3 and ('=' in (steps[0][1][4], steps[1][1][4])):
            continue
        yield *sizes(), *whole([('A', 'B', 'A'), ('B', 'A', 'B'), ('A', 'B', 'B')][n % 3], steps)
    for i in range(0, 8 ** 3 * 2):
        steps = [(k, told(k)[(i // 8 ** m + i * (2 * m + 3)) % len(told(k))]) for m, k in enumerate((kinds[i % 8], kinds[i // 8 % 8], kinds[i // 64 % 8]))]
        if i % 2 or not follows(steps):
            continue
        n += 1
        yield *(('numbers2', 'numbers1') if n % 2 else ('numbers1', 'numbers2')), *whole([('A', 'B', 'A', 'B'), ('B', 'A', 'B', 'A'), ('A', 'B', 'B', 'A')][n % 3], steps)
    # Joins on either of two keys, which look rows up in an index for each and pass pairs on in a way of their own.
    either = 'Q.k = P.k or Q.x = P.x'
    for j, l in itertools.product(kinds[:6], kinds):
        for c, d in ((either, told(l)[0]), (told(l)[-1], either), (either, either)):
            steps = [(j, c), (l, d)] if c == either else [(l, c), (j, d)]
            if follows(steps) and not (c == d and l.startswith('asof')):
                n += 1
                yield *sizes(), *whole([('A', 'B', 'A'), ('B', 'A', 'B'), ('A', 'B', 'B')][n % 3], steps)
    # A chain below EXISTS, IN and NOT IN, the outer row in its conditions or after it, and such a condition over a chain.
    below = [c for c in conds if ' and ' not in c or 'between' in c]
    for i, (j, c, d) in enumerate((j, c, d) for j in kinds[:4] for c in below for d in below):
        n += 1
        text, asked, cols = chain(('B', 'A'), [(j, c)])
        a, b = sizes()
        for k, q in enumerate(('select a.k, a.x from A a where {}exists (select 1 from {} where {})', 'select a.k, a.x from A a where a.x {}in (select t1.x from {} where {})', 'select a.k, a.x, a.k {}in (select t0.k from {} where {}) from A a')):
            if (i + k) % 3 == 0:
                for no in ('', 'not '):
                    on = d.replace('P.', 'a.').replace('Q.', 't1.' if i % 2 else 't0.')
                    yield a, b, q.format(no, text, on), q.replace('t1.x', 't1_x').replace('t0.k', 't0_k').format(no, f'({asked}) q', re.sub(r'\bt(\d)\.', r't\1_', on))
        text, asked, cols = chain(('A', 'B'), [(j, c)])
        on = d.replace('P.', 't1.').replace('Q.', 'e.')
        flat = re.sub(r'\bt(\d)\.', r't\1_', on)
        for k, q in enumerate(('where {}exists (select 1 from B e where {})', 'where t0.x {}in (select e.x from B e where {})', 'where t0.k = 1 or {}exists (select 1 from B e where {})')):
            if (i + k) % 3 != 1:
                for no in ('', 'not '):
                    yield a, b, f"select {', '.join(cols)} from {text} {q.format(no, on)}", f"select * from ({asked}) q {q.replace('t0.', 't0_').format(no, flat)}"
    # Rows of a table in memory, of which workers share the pairs of one batch, with an EXISTS that comes before the join.
    first = '(select k, x from A order by x limit 9) a'
    for j, n, c in itertools.product(['join', 'left join'], ['exists', 'not exists'], ['c.x < a.x', 'c.x < a.x and c.k = a.k', 'c.k = a.k', 'c.k = a.k and c.x + a.x = 1']):
        yield 'numbers3', 'numbers2', f'select count(*), count(b.x), sum(a.x), sum(b.x) from {first} {j} B b on b.k = a.k where {n} (select 1 from A c where {c})'
    for j, n, c in itertools.product(['join', 'left join'], ['exists', 'not exists'], 'AB'):
        yield 'numbers3', 'numbers2', f'select a.k, a.x, b.k, b.x from A a {j} B b on b.k = a.k where {n} (select 1 from {c} c where c.k = a.k and c.x < a.x)'
    # Tables list their rows in rising order, so here the rows of the build side come in falling order.
    for j, c in itertools.product(kinds[:6], ['b.x < a.x', 'b.x >= a.k', 'b.k = a.k and b.x <= a.x', 'a.x between b.x and b.k']):
        cols = 'a.k, a.x' if j[:4] in ('semi', 'anti') else 'a.k, a.x, b.k, b.x'
        asked = f"select a.k, a.x from A a where {'not ' if j[0] == 'a' else ''}exists (select 1 from (select k, 2 - x x from B) b where {c})" if j[:4] in ('semi', 'anti') else None
        yield ('numbers2', 'numbers3', f'select {cols} from A a {j} (select k, 2 - x x from B) b on {c}', *([asked] if asked else []))
    # Conditions that no range of the build side stands for, so that its rows are tried one after the other.
    for n, c in itertools.product(['exists', 'not exists'], ['b.x + a.x = 1', 'b.x <> a.x', '(b.x > a.x or b.x = 0)', 'b.x * a.x = b.x']):
        yield 'numbers3', 'numbers2', f'select a.k, a.x from A a where {n} (select 1 from B b where b.k = a.k and {c})'
        yield 'numbers3', 'numbers2', f'select a.k, a.x, {n} (select 1 from B b where b.k = a.k and {c}) from A a'


FRAMES = ['', 'rows between 1 preceding and current row', 'rows between 1 preceding and 1 following', 'rows between current row and 1 following', 'rows between unbounded preceding and current row',
          'rows between unbounded preceding and unbounded following', 'rows between current row and unbounded following', 'rows between 2 preceding and 1 preceding', 'rows between 1 following and 2 following',
          'range between 1 preceding and current row', 'range between 1 preceding and 1 following', 'range between current row and unbounded following']


def calls():
    """Window calls whose answer is one for each row of the tables `rows`, as x tells all rows apart."""
    orders = ['partition by k order by x', 'partition by k order by x desc', 'order by x', 'partition by s order by x', 'partition by k order by s nulls last, x']
    for o in orders:
        for f in ['lag(s)', 'lead(s)', 'lag(x)', 'lead(x, 2)', "lag(s, 2, 'none')", 'lead(x, 1, k)', 'row_number()', 'ntile(2)', 'rank()']:
            yield f'{f} over ({o})'
        for f in ['first_value(s)', 'last_value(s)', 'nth_value(s, 2)', 'count(*)', 'count(s)', 'sum(x)', 'min(s)', 'max(s)', 'max(x)', 'first_value(x)', "count(*) filter (where s = 'b')", 'sum(length(s))']:
            for w in FRAMES:
                if not w.startswith('range') or 's nulls' not in o:
                    yield f'{f} over ({o} {w})'.replace(' )', ')')
    for f in ['count(*)', 'sum(x)', 'min(s)', 'count(s)', 'max(x)']:
        yield f'{f} over (partition by k)'
        yield f'{f} over (partition by s)'
        yield f'{f} over ()'


def windowed():
    """Windows, alone, two at once, and over ties."""
    one = list(calls())
    for c in one:
        yield 'rows4', None, f'select k, x, s, {c} from A'
    for i, c in enumerate(one):
        yield 'rows3', None, f'select k, x, s, {c}, {one[(i * 37 + 11) % len(one)]} from A'
        if i % 4 == 0:
            yield 'rows4', None, f"select k, {c} from A where s <> 'b'"
            yield 'rows3', None, f'select x, v, count(*) over (partition by v) from (select x, {c} v from A) q'
    ties = ['rank()', 'dense_rank()', 'cast(round(12 * percent_rank()', 'cast(round(12 * cume_dist()', 'count(*)', 'count(x)', 'sum(x)', 'min(x)', 'max(x)', 'sum(k)', 'first_value(x)', 'last_value(x)']
    for f in ties:
        for o in ('partition by k order by x nulls last', 'partition by k order by x nulls first', 'partition by k order by x desc nulls last', 'order by x nulls last', 'order by k nulls first, x desc nulls last', 'partition by k, x order by k nulls last'):
            for w in [''] if f[-2:] == '()' and f != 'count(*)' else ['', 'range between 1 preceding and current row', 'range between current row and unbounded following', 'range between 1 following and 1 following', 'groups between 1 preceding and current row', 'range between unbounded preceding and current row exclude group']:
                if ' 1 ' not in w or 'groups' in w or ', x desc' not in o and ', x order' not in o:
                    yield 'numbers4', None, f'select k, x, {f} over ({o} {w})'.replace(' )', ')') + (') as integer)' if 'cast' in f else '') + ' from A'


def limited():
    """ORDER BY with LIMIT and OFFSET, and the first rows of each partition. The order of rows counts in those that end in ORDER BY."""
    orders = ['k nulls last, x nulls last, s nulls last', 'k nulls first, x desc nulls last, s nulls first', 'x desc nulls first, k desc nulls last, s nulls last', 's nulls last, x nulls last, k nulls first', 's desc nulls first, k nulls last, x nulls last']
    ends = ['', ' limit 0', ' limit 1', ' limit 2', ' limit 3', ' limit 1 offset 1', ' limit 2 offset 1', ' limit 1 offset 3', ' limit 5 offset 2']
    for o, e in itertools.product(orders, ends):
        for t in ('numbers3', 'rows4'):
            yield t, None, f'select k, x, s from A order by {o}{e}'
            yield t, None, f"select k, x, s from A where s <> 'b' order by {o}{e}"
            yield t, None, f'select count(*), min(x), max(k) from (select * from A order by {o}{e}) q'
            yield t, None, f'select k, x, s from A where x in (select x from A order by {o}{e})'
    for e in ends:
        for o in ('k nulls last', 'k desc nulls first', 'n desc, k nulls last', 'n, k nulls first', 'm nulls first, k nulls last', 'm desc nulls last, k nulls last'):
            yield 'numbers3', None, f'select k, count(x) n, max(x) m from A group by k order by {o}{e}'
        for o in ('x nulls last', 'x desc nulls first'):
            yield 'numbers3', None, f'select distinct x from A order by {o}{e}'
            yield 'numbers2', 'numbers2', f'select x from (select x from A union all select x from B) q order by {o}{e}'
            yield 'numbers2', 'numbers2', f'select x from (select x from A union select k from B) q order by {o}{e}'
        for j in ('join', 'left join', 'right join', 'full join'):
            for o in ('p nulls last, q nulls last, r nulls first', 'q desc nulls last, r nulls last, p nulls last', 'r nulls first, p desc nulls last, q nulls last'):
                yield 'numbers2', 'numbers2', f'select a.k p, a.x q, b.x r from A a {j} B b on a.k = b.k order by {o}{e}'
        yield 'numbers3', None, f'select count(*) from (select * from A{e}) q'
        yield 'numbers3', None, f'select count(*) from (select k from A where x = 1{e}) q'
        yield 'numbers3', None, f'select k, x from A where k = (select k from A where k is not null order by k desc limit 1{e[e.index(" offset"):] if "offset" in e else ""})'
    for r in ('r <= 1', 'r <= 2', 'r = 2', 'r < 3 and x > 0', 'r > 1'):
        for o in ('partition by k order by x', 'partition by k order by x desc', 'partition by s order by x', 'partition by k order by s nulls last, x', 'order by s desc nulls first, x', 'partition by k, s order by x'):
            yield 'rows4', None, f'select k, x, s from (select *, row_number() over ({o}) r from A) q where {r}'
            yield 'rows4', None, f'select k, count(*), max(s) from (select *, row_number() over ({o}) r from A) q where {r} group by k'
            yield 'rows4', None, f'select k, x, r from (select *, row_number() over ({o}) r from A) q where {r} order by k nulls last, x limit 2'
        for f in ('rank()', 'dense_rank()'):
            for o in ('partition by k order by x nulls last', 'partition by k order by x desc nulls last', 'order by x nulls first', 'order by k nulls last, x nulls last'):
                yield 'numbers4', None, f'select k, x, r from (select *, {f} over ({o}) r from A) q where {r}'


def written():
    """What tables and files hold once a query's rows were written to them."""
    froms = [f'select k, x, s, {c} w, k + 1 p from A' for c in calls()]
    froms += [f'select k, x, s, {c} w, row_number() over (partition by s order by x) p from A where x > 0' for i, c in enumerate(calls()) if i % 5 == 0]
    froms += [f'select k, x, s, 1 w, k p from A order by {o}{e}' for o in ('k nulls last, x', 's desc nulls first, x', 'x desc') for e in ('', ' limit 2', ' limit 2 offset 1')]
    froms += ['select k, max(x) x, max(s) s, count(*) w, k p from A group by k', 'select distinct k, 0 x, s, 1 w, k p from A']
    for i, q in enumerate(froms):
        # Each in one way, and every third over tables of four rows, as writing takes much longer than asking.
        yield 'rows3' if i // 3 % 3 else 'rows4', None, f'{list(WRITES)[i % 3]}: {q}'


def grouped():
    """ROLLUP, CUBE and GROUPING SETS over joins and single tables, with what SQLite is asked: a grouping for each set, one after the other."""
    joins = ['A a join B b on a.x = b.x', 'A a left join B b on a.x = b.x', 'A a right join B b on a.x = b.x', 'A a full join B b on a.k = b.k', 'A a join B b on a.k = b.k', 'A a left join B b on a.k = b.k and b.x > 0', "A a join B b on a.x = b.x where b.s <> 'b'",
             '(select * from A union all select * from A where x > 0) a join B b on a.x = b.x', 'A a left join B b on a.x = b.x where b.k is null']
    lists = [('b.x', 'b.k'), ('b.s', 'b.k'), ('b.s', 'b.x'), ('a.k', 'b.s'), ('a.s', 'b.k'), ('a.x', 'a.s'), ('b.x', 'b.s', 'a.k'), ('b.s', 'a.s', 'b.k'), ('b.k', 'b.x', 'b.s')]
    aggs = ['count(*)', 'sum(a.x), count(b.k)', 'min(a.s), max(b.s)', 'count(distinct a.k), sum(b.x)', 'count(distinct b.s)', "count(*) filter (where a.s = 'b'), max(b.x)"]
    def how(keys):
        n = len(keys)
        up = [keys[:i] for i in range(n, -1, -1)]
        cube = [tuple(k for i, k in enumerate(keys) if not m >> i & 1) for m in range(1 << n)]
        said = lambda sets: 'grouping sets (' + ', '.join(f'({", ".join(x)})' for x in sets) + ')'
        yield f'rollup ({", ".join(keys)})', up
        yield f'cube ({", ".join(keys)})', cube
        for some in ([keys, ()], [keys, keys[:1]], [keys[:1], keys[1:]], [keys, keys[1:], keys[:1]], [keys[1:], keys, keys]):
            yield said(some), some
        yield f'{keys[0]}, rollup ({", ".join(keys[1:])})', up[:-1]
    def both(source, keys, sets, group, agg, having=''):
        bits = lambda x: sum(1 << len(keys) - 1 - i for i, k in enumerate(keys) if k not in x)
        one = [f"select {', '.join(k if k in x else 'null' for k in keys)}, {bits(x)}, {agg} from {source}{' group by ' + ', '.join(x) if x else ''}{having and ' having ' + having}" for x in sets]
        return f"select {', '.join(keys)}, grouping({', '.join(keys)}), {agg} from {source} group by {group}{having and ' having ' + having}", ' union all '.join(one)
    n = 0
    for j, source in enumerate(joins):
        for i, keys in enumerate(lists):
            for h, (group, sets) in enumerate(how(keys)):
                n += 1
                having = 'count(*) > 1' if n % 7 == 0 else ''
                # One row that meets three others, for groups whose keys neither rise nor fall, or several that meet several.
                a, b = ('rows1', 'rows3') if 'a.k = b.k' in source or n % 4 == 0 else ('numbers2', 'rows2') if n % 4 == 1 else ('rows2', 'rows2')
                yield a, b, *both(source, keys, sets, group, aggs[(n + i + j) % len(aggs)], having)
    for keys in (('a.k', 'a.x'), ('a.s', 'a.k'), ('a.x', 'a.s'), ('a.k', 'a.x', 'a.s')):
        for group, sets in how(keys):
            for agg in ('count(*), sum(a.x)', 'count(distinct a.x), min(a.s)', 'count(a.s)'):
                n += 1
                yield 'numbers3' if n % 2 else 'rows3', None, *both('A a', keys, sets, group, agg)


def rewritten():
    """Queries of the forms that the planner has another way for where tables are large."""
    def first(q, columns, by, end):
        # Which of the rows with equal keys come first is open. So each one has to be among all rows, and the keys right.
        here = ' and '.join(f'z.{c} is not distinct from q.{c}' for c in columns)
        keys = [c for c in columns if re.search(rf'\b{c}\b', by)]
        return f"select {', '.join(f'q.{c}' for c in keys) or 1}, exists (select 1 from ({q}) z where {here}) from ({q}{by and ' order by ' + by}{end}) q"

    ends = [' limit 1', ' limit 2', ' limit 1 offset 1']
    orders = ['x nulls last', 'x desc nulls last', 'x desc nulls first', 'k nulls last, x desc nulls last', 's nulls last', 's desc nulls first']
    for o, e, w in itertools.product(orders, ends, ['', ' where k = 1', " where s <> 'b'", ' where x > 0']):
        yield 'rows3', None, first(f'select k, x, s from A{w}', 'kxs', o, e)
        yield 'numbers3', None, first(f'select k, x, s from A{w}', 'kxs', o, e)
    for e, w in itertools.product(ends + [' limit 5'], ['', ' where k = 1', ' where x > 0', " where s like '%b'"]):
        yield 'numbers3', None, first(f'select k, x, s from A{w}', 'kxs', '', e)
        for agg in ('count(*)', 'sum(x)', 'max(s)', 'count(distinct x)'):
            yield 'numbers3', None, first(f'select k, {agg} n from A{w} group by k', 'kn', '', e)
            for o in ('k nulls last', 'k desc nulls first', 'n desc nulls last', 'n nulls first'):
                yield 'numbers3', None, first(f'select k, {agg} n from A{w} group by k', 'kn', o, e)
    for w, a in itertools.product(['', ' where k = 1', ' where x > 0', " where s <> 'ab'"], ['min(x)', 'max(x)', 'min(x), max(x)', 'max(s)', 'min(s), max(k)', 'max(x) filter (where k = 1)', 'min(x), min(k)', 'min(x), count(*)']):
        yield 'numbers3', None, f'select {a} from A{w}'
        yield 'rows3', None, f'select {a} from A{w}'

    # The first row of each partition, and how many are as low.
    for p, o, r in itertools.product(['k', 's', 'k, s', 'x'], ['x nulls last', 'x desc nulls last', 's desc nulls last, x nulls first'], ['r = 1', 'r <= 2']):
        for f in ('row_number()', 'rank()'):
            q = f'select k, x, s, {f} over (partition by {p} order by {o}) r from A'
            yield 'numbers3', None, f'select k, x, s, r from ({q}) q where {r}', f'select k, x, s, r from ({q}) q where {r}'
            yield 'rows3', None, f'select {p}, count(*), min(r) from ({q}) q where {r} group by {p}'

    # First rows over joins that add columns, and over groups of them.
    on = ['a.k = b.k', 'a.x = b.x', 'a.k = b.k and a.x = b.x', 'a.s = b.s']
    for j, c, o, e in itertools.product(['join', 'left join'], on, ['p nulls last', 'q desc nulls last', 'q nulls first, p nulls last', 'u desc nulls last'], ends):
        yield 'numbers2', 'numbers2', first(f'select a.k p, a.x q, b.x u, b.s v, a.s w from A a {j} B b on {c}', 'pquvw', o, e)
        yield 'rows2', 'rows2', first(f'select a.k p, a.x q, b.x u, b.s v, a.s w from A a {j} B b on {c}', 'pquvw', o, e)
        # More rows on the left than are asked for, of which the first may find no match.
        yield 'rows3', 'rows1', first(f'select a.k p, a.x q, b.x u, b.s v, a.s w from A a {j} B b on {c}', 'pquvw', o, e)
        if o[0] != 'u':
            yield 'numbers2', 'numbers2', first(f'select a.k p, a.s w, sum(b.x) q from A a {j} B b on {c} group by a.k, a.s', 'pwq', o, e)
            yield 'rows2', 'rows2', first(f'select b.k p, b.s w, sum(a.x) q from A a {j} B b on {c} group by b.k, b.s', 'pwq', o, e)
            yield 'rows2', 'rows2', first(f'select b.x p, b.s w, a.x q, count(*) n from A a {j} B b on {c} group by b.x, b.s, a.x', 'pwqn', o, e)

    # Groupings below and beside joins.
    aggs = ['count(b.x)', 'sum(b.x)', 'max(b.x)', 'count(distinct b.x)', "count(*) filter (where b.x = 1)", 'sum(b.x + 1), sum(b.x + 2)', 'min(b.s)', 'sum(a.x * b.x)', 'sum(a.x + b.x), max(a.x - b.x)', 'count(*)', 'avg(b.x)']
    for j, c, g in itertools.product(['join', 'left join', 'right join'], on, aggs):
        for k in ('a.k', 'a.k, a.x', 'b.s', 'b.k + 1', "a.k || '-' || a.x"):
            yield 'numbers2', 'numbers2', f'select {k}, {g} from A a {j} B b on {c} group by {k}'
        yield 'numbers2', 'numbers2', f'select {g} from A a {j} B b on {c}'
    for c, d in itertools.product(['b.x = 1', 'b.x is not null', 'true', 'b.k is null'], repeat=2):
        for g, h in itertools.product(['count(*)', 'sum(b.x)', 'max(b.x)'], repeat=2):
            yield 'numbers2', 'numbers2', f'select a.k, (select {g} from B b where b.k = a.k and {c}), (select {h} from B b where b.k = a.k and {d}) from A a'
            yield 'numbers2', 'numbers2', f'select a.k, p.v, q.v from A a left join (select b.k, {g} v from B b where {c} group by b.k) p on p.k = a.k left join (select b.k, {h} v from B b where {d} group by b.k) q on q.k = a.k'
    for g in ('sum(x)', 'count(*)', 'max(s)'):
        for l, m in itertools.product(['b.k', 'b.x'], repeat=2):
            for j in ('join', 'left join'):
                yield 'numbers2', 'numbers2', f'with g as (select k, {g} v from A group by k) select b.k, b.x, p.v, q.v from B b {j} g p on p.k = {l} {j} g q on q.k = {m}'
        yield 'numbers2', 'numbers2', f'with g as (select k, x, {g} v from A group by k, x) select 1, b.x, p.v from B b join g p on p.k = b.k where b.x = 1 union all select 2, b.x, p.v from B b join g p on p.x = b.x where b.k = 1'

    # A table joined to itself.
    for w, n, y in itertools.product(['', 'and b.x > 0', 'and b.x = 1'], ['exists', 'not exists'], ['exists', 'not exists']):
        yield 'rows4', None, f'select a.k, count(*) from A a where a.x > 0 and {n} (select 1 from A b where b.k = a.k and b.s <> a.s) and {y} (select 1 from A b where b.k = a.k and b.s <> a.s {w}) group by a.k'
        yield 'numbers3', None, f'select a.k, count(*) from A a where a.x = 1 and {n} (select 1 from A b where b.k = a.k and b.x <> a.x) and {y} (select 1 from A b where b.k = a.k and b.x <> a.x {w}) group by a.k'
    # Rows late alone among several of a key, as in TPC-H Q21. What the rows have to pass must read two columns.
    for w, n, y in itertools.product(['q.x > q.k', 'q.x <= q.k', 'q.x + q.k = 1', 'length(q.s) > q.x'], ['exists', 'not exists'], ['exists', 'not exists']):
        for t, g, c in (('numbers3', 'count(*)', '<>'), ('rows3', 'count(*), min(a.x)', '<>'), ('numbers3', 'max(a.x)', 'is distinct from')):
            yield t, 'numbers1', f"select b.x, {g} from B b join A a on b.k = a.k where {w.replace('q.', 'a.')} and {n} (select 1 from A c where c.k = a.k and c.x {c} a.x) and {y} (select 1 from A c where c.k = a.k and c.x {c} a.x and {w.replace('q.', 'c.')}) group by b.x"
    for o, g in itertools.product(['<', '>=', '='], ['avg(b.x)', 'max(b.x)', 'count(*)', '0.5 * sum(b.x)']):
        yield 'numbers3', None, f'select a.k, a.x, a.s from A a where a.x {o} (select {g} from A b where b.k = a.k)'
        yield 'numbers2', 'numbers2', f'select a.k, a.x, c.x from A a join B c on c.k = a.k where a.x {o} (select {g} from A b where b.k = a.k)'
        yield 'numbers3', None, f'select a.k, a.x from A a join (select b.k, {g} v from A b group by b.k having count(*) {o} 1) q on q.k = a.k'
    for c, d in itertools.product(['a.x = 1', 'a.x > 0', 'a.k = 1', 'a.k is not null'], repeat=2):
        yield 'numbers3', None, f"select a.k, a.x, b.x, b.s from (select * from A a where {c}) a join (select * from A a where {d}) b on a.k = b.k"
        yield 'numbers3', None, f"select a.k, a.x from (select * from A a where {c}) a where not exists (select 1 from (select * from A a where {d}) b where b.k = a.k and b.x <> a.x)"

    for n in ('intersect', 'except', 'union'):
        for c in ('k', 'x', 's', 'k, x', 'k, s'):
            for w in ('', ' where k = 1', ' where x > 0'):
                yield 'numbers2', 'numbers2', f'select {c} from A{w} {n} select {c} from B'
                yield 'rows2', 'rows2', f'select {c} from A {n} select {c} from B{w}'
    for c in ('a.k', 'a.k, a.x', 'a.s', 'a.k, b.k'):
        for o in on:
            yield 'numbers2', 'numbers2', f'select distinct {c} from A a join B b on {o}'
            yield 'numbers2', 'numbers2', f'select {c}, max(a.x) from A a join B b on {o} group by {c}'
    for o in ('b.k = a.k + 1', 'b.k + 1 = a.x', "b.s || 'x' = a.s || 'x'", 'abs(b.x) = a.x', 'a.k = b.k and a.s = b.s', 'a.x = b.x and a.s = b.s', 'a.x = b.x and a.s <> b.s', 'a.k = b.k and a.x = b.x and a.s = b.s'):
        for j in ('join', 'left join', 'full join'):
            yield 'numbers2', 'numbers2', f'select a.k, a.x, b.k, b.x, b.s from A a {j} B b on {o}'
            yield 'rows2', 'rows2', f'select a.k, a.x, b.k, b.x, b.s from A a {j} B b on {o}'
        yield 'rows2', 'rows2', f'select a.k, a.x, a.s from A a where exists (select 1 from B b where {o})'
        yield 'rows2', 'rows2', f'select a.k, a.x, a.s from A a where not exists (select 1 from B b where {o})'
    for w in ('b.x > 0', 'coalesce(b.x, 0) > 0', 'b.x is not null', "b.s like '%b'", 'b.k = a.x', 'coalesce(b.x, a.x) = 1', 'a.x > 0', 'coalesce(b.x, 1) > 0'):
        for j, o in itertools.product(['left join', 'right join', 'full join'], on):
            yield 'numbers2', 'numbers2', f'select a.k, a.x, b.k, b.x from A a {j} B b on {o} where {w}'

    # The latest earlier row: SQLite is asked for it row by row.
    for c, up in (('<=', 'desc'), ('<', 'desc'), ('>', 'asc')):
        best = {'desc': 'max', 'asc': 'min'}[up]
        for j in ('join', 'left join'):
            found = '' if j[0] == 'l' else f'where exists (select 1 from B b where b.k = a.k and b.x {c} a.x)'
            yield 'rows2', 'rows3', f'select a.x, {best}(b.x), arg_{best}(b.s, (b.x, b.s)) from A a {j} B b on b.k = a.k and b.x {c} a.x group by a.x', \
                f'select a.x, (select {best}(b.x) from B b where b.k = a.k and b.x {c} a.x), (select b.s from B b where b.k = a.k and b.x {c} a.x and b.s is not null order by b.x {up} limit 1) from A a {found}'
            # Which string arg_max takes is open where values tie, but not whether there is one.
            yield 'rows2', 'rows3', f'select a.x, arg_{best}(b.s, b.x) is null from A a {j} B b on b.k = a.k and b.x {c} a.x group by a.x', f'select a.x, count(b.s) = 0 from A a {j} B b on b.k = a.k and b.x {c} a.x group by a.x'
            yield 'rows2', 'rows3', f'select a.x, {best}(b.x) from A a {j} B b on b.k = a.k and b.x {c} a.x group by a.x'
            yield 'rows2', 'rows3', f'select x, y, s from (select a.x, b.x y, b.s, row_number() over (partition by a.x order by b.x {up} nulls last) r from A a {j} B b on b.k = a.k and b.x {c} a.x) q where r = 1'

    # Aggregates of values apart, conditional sums, and quantiles.
    texts = ["string_agg(s, ',' order by s)", "string_agg(s, ',' order by x desc, s)", "string_agg(s, ',' order by s) filter (where x > 0)"]
    for t, g in itertools.product(texts, ['', ', count(*)', ', sum(x), max(s)', ', count(distinct x)', ', ' + texts[2]]):
        yield 'rows3', None, f'select k, {t}{g} from A group by k'
        yield 'rows3', None, f'select {t}{g} from A'
    when = lambda other, by, v='x': ', '.join(f'sum(case when {by} = {c} then {v}{other} end)' for c in ("'b'", "'ab'", "'a'", "'a text of many bytes'", "'z'"))
    for other, g, v in itertools.product(['', ' else 0', ' else 1', ' else null', ' else x'], ['k', 'x', 'k, x'], ['x', '1', 'k']):
        for by, to in (('s', 'rows3'), ('s', 'numbers3')):
            yield to, None, f'select {g}, {when(other, by, v)} from A group by {g}'
        yield 'numbers3', None, f"select {g}, " + ', '.join(f'sum(case when k = {c} then {v}{other} end), count(case when k = {c} then 1 end), max(case when k = {c} then x end)' for c in range(4)) + f' from A group by {g}'
    # Sums of decimals too, as those of whole numbers have another type than what they add up. Constants, as a cast could fail.
    for g, x, other in itertools.product(['k', 'x', 'k, x'], ['1.5', '-0.5'], ['', ' else 0.0', ' else 1.0', ' else null']):
        yield 'rows3', None, f'select {g}, ' + ', '.join(f"cast(sum(case when s = {c} then {x}{other} end) as double)" for c in ("'b'", "'ab'", "'a'")) + f' from A group by {g}'
    for q in ('median(x)', 'median(k)', 'quantile_disc(x, 0.5)', 'median(x), count(*), sum(x)', 'median(x), median(k)', 'mode(k) filter (where k = 1)'):
        said = lambda c, disc: f'(select {"min(c)" if disc else "avg(c)"} from (select b.{c} c, row_number() over (order by b.{c}) r, count(*) over () n from A b where b.k is not distinct from a.k and b.{c} is not null) where r in ((n + 1) / 2, n / 2 + 1))'
        want = q.replace('median(x)', said('x', False)).replace('median(k)', said('k', False)).replace('quantile_disc(x, 0.5)', said('x', True)).replace('mode(k)', 'max(k)')
        yield 'numbers4', None, f'select k, {q} from A group by k', f'select k, {want} from A a group by k'

    # Windows one after the other, and totals of partitions beside the rows.
    over = ['partition by k order by x nulls last, s nulls last', 'partition by k', 'order by x nulls last, k nulls last, s nulls last', 'partition by s order by x nulls last, k nulls last']
    for o, p in itertools.product(over, repeat=2):
        for w in ('', ' where r > 1', ' where v is null or v > 0'):
            yield 'numbers3', None, f'select k, x, s, r, v, count(*) over ({p}), sum(v) over ({o}) from (select k, x, s, row_number() over ({over[2]}) r, sum(x) over ({o}) v from A) q{w}'
    for g, w in itertools.product(['sum(x)', 'count(*)', 'max(x)', 'avg(x)', 'min(s)'], ['', ' where x > 0', ' where k = 1']):
        yield 'numbers3', None, f'select k, x, {g} over (partition by k) from A{w}'
        yield 'numbers3', None, f'select k, x from (select k, x, {g} over (partition by k) v, count(*) over (partition by k) n from A{w}) q where n > 1 and v is not null'
        yield 'numbers3', None, f'select k, count(*), max(v) from (select k, x, {g} over (partition by k) v from A{w}) q group by k'
    for w, v in itertools.product(['x = 1', 'v = 1', 'side = 1', 'side = 2 and p.v > 0'], ['k', 'x']):
        both = 'with q as (select 1 side, k, sum(x) v from A group by k union all select 2, k, sum(x) from B group by k)'
        yield 'numbers2', 'numbers2', f'{both} select p.k, p.v, r.v from q p left join q r on p.k = r.k and r.side = 2 where p.{w.replace("x =", "v =")}'
    for g, w in itertools.product(['', ' group by k'], ['', ' where x > 0', ' where k = 1']):
        yield 'numbers3', None, f'select sum(x + 1), sum(x + 2), sum(x), count(x) from A{w}{g}'
        yield 'numbers3', None, f'select sum(3 - x), sum(2 * x), sum(x + k), sum(x - k) from A{w}{g}'
    for o, j in itertools.product(["a.s like '%' || b.s || '%'", "b.s like '%' || a.s || '%'", 'a.x > b.x', 'a.x + b.x = 1', "a.s = b.s or a.s = 'ab'", 'a.k = b.k or a.x > b.x'], ['join', 'left join', 'full join']):
        yield 'numbers2', 'numbers2', f'select a.k, a.x, b.k, b.x from A a {j} B b on {o}'
        yield 'texts2', 'texts2', f'select a.k, a.s, b.k, b.s from A a {j} B b on {o}'
    # Windows that only one of many columns is read for.
    for f in ('row_number() over (partition by k order by x)', 'sum(x) over (order by x)', 'max(x) over (partition by k)'):
        yield 'rows4', None, f'select k, x, s, a, b, c, d, {f} r from (select *, k + 1 a, s b, x - 1 c, k + x d from A) q'
        yield 'rows4', None, f'select a, b, c, d, r, sum(r) over (partition by k) from (select *, {f} r from (select *, k + 1 a, s b, x - 1 c, k + x d from A) q) p where r > 0'
        yield 'rows4', None, f'select a, b, c, d, r, sum(r) over (partition by k order by x) from (select *, r0 + x r from (select *, {f} r0 from (select *, k + 1 a, s b, x - 1 c, k + x d from A) q) p) o'
    # Arithmetic between joins, which only what can't fail is: doubles, or decimals of few digits.
    for a, j, c in itertools.product(['double', 'decimal(4, 1)'], ['join', 'left join'], ['c.k = a.k', 'c.x = b.x', 'c.k = b.x']):
        x, y = f'cast(a.x as {a})', f'cast(b.x as {a})'
        for g in (f'sum({x} * {y})', f'sum({x} * (3 - {y})), count(*)', f'max({x} + {y}), sum({x})', f'sum({x} * {y} - {x})'):
            # SQLite's decimals are whole numbers here, so both are asked for doubles in the end.
            g = re.sub(r'(sum|max)\((.*?\)+)\)(?=,|$)', r'cast(\1(\2) as double)', g) if a[1] == 'e' and a[0] == 'd' and '(' in a else g
            yield 'numbers2', 'numbers1', f'select {g} from A a join B b on a.k = b.k {j} B c on {c}'
            yield 'numbers2', 'numbers1', f'select c.k, {g} from A a join B b on a.k = b.k {j} B c on {c} group by c.k'
    # The text of the first or last row of a group, which is told apart by x.
    for f, g in itertools.product(['arg_min(s, x)', 'arg_max(s, x)', 'first(s order by x)', 'last(s order by x)', 'arg_max(s, x), arg_min(s, x), sum(x)'], ['', ' where x > 0']):
        one = lambda f: f"(select b.s from A b where b.k is not distinct from a.k{g.replace('where x', 'and b.x')}{' and b.s is not null' if f[:3] == 'arg' else ''} order by b.x{' desc' if f[:7] in ('arg_max', 'last(s ') else ''} limit 1)"
        yield 'rows4', None, f'select k, {f} from A{g} group by k', f"select k, {', '.join(one(x) if x != 'sum(x)' else x for x in re.split(', (?=arg|sum)', f))} from A a{g} group by k"
    # The first rows by a key that a window has partitions of.
    for f, o, e in itertools.product(['row_number() over (partition by k order by x)', 'sum(x) over (partition by k)', 'count(*) over (partition by k, x)'], ['k nulls last', 'k desc nulls last', 'k nulls last, x nulls last'], [' limit 1', ' limit 2', ' limit 2 offset 1']):
        yield 'rows4', None, first(f'select k, x, s, {f} r from A', 'kxsr', o, e)
        yield 'rows2', 'rows2', first(f"select a.k k, a.x x, b.s s, {f.replace('(x)', '(a.x)').replace('by k, x', 'by a.k, a.x').replace('by k', 'by a.k').replace('order by x', 'order by a.x, b.x')} r from A a join B b on a.k = b.k", 'kxsr', o, e)
    # Groups of which nothing reads the text, or only how many there are.
    for g in ('s', 's, k', 'k, x'):
        for a in ('count(*)', 'count(*), max(n)', 'count(*), sum(n)', 'n, count(*)'):
            yield 'texts3', None, f"select {a} from (select {g}, count(*) n from A group by {g}) q{' group by n' if a[0] == 'n' else ''}"
    for w in ("s like '%b'", "s like 'a%'", "s like '%e%'", "s > 'ab'", "s in ('b', 'ab')", "s = 'ab' and k = 1", "s <> 'ab' or k is null", "length(s) > 1 and s < 'b'"):
        yield 'texts3', None, f'select k, s from A where {w}'
        yield 'texts2', 'texts2', f'select a.k, b.s from A a join B b on a.s = b.s where b.{w}' if ' and ' not in w and ' or ' not in w else f'select a.k, a.s from A a where a.s in (select s from B where {w})'


# How rows are written, and what is asked of them then. Each goes on where the rows of a query stand for Q.
WRITES = {
    'copy': "copy (Q) to '{d}/f{u}.parquet' (format parquet) ;; select * from '{d}/f{u}.parquet'",
    'create': 'create table w{u} as Q ;; select * from w{u} ;; drop table w{u}',
    'insert': 'create table w{u} as select * from (Q) q where x = 0 ;; insert into w{u} select * from (Q) q where x > 0 ;; select * from w{u} ;; drop table w{u}',
}

# A column of the tables, or a name that a query gives to one.
REAL = r'(?:\b\w+\.)?\b(?:k|x|kk|xx)\b'


def of_reals():
    """The queries over numbers, over reals with NaN, infinity and a negative zero.

    A constant that a column is compared with is NaN in every other query and zero in the rest. Left out are those that cast a column or
    make a text of it, frames of a distance, which has another end at infinity, and what calculates with more than two columns or numbers."""
    alone, pairs = {f'numbers{n}': f'reals{min(n, 3)}' for n in range(5)}, {f'numbers{n}': f'nans{min(n, 2)}' for n in range(5)}
    n = 0
    for f in (bounded, joined, chained, windowed, limited, grouped, rewritten, with_cases):
        for i, (a, b, q, *want) in enumerate(f()):
            if not a.startswith('numbers') or b and not b.startswith('numbers') or f is chained and i % 4:
                continue
            asked = want[0] if want else q
            if any(re.search(r'cast\((?!round)|::|[/%]|\bbytes|\babs|\bk?x?x? \* |date|\[|list|strftime|bit|\|\||range between \d', y) for y in (q, asked)):
                continue
            n += 1
            to, number = (("'nan'::double", str(NAN)), ('0', '0'))[n % 2]
            put = lambda y, c: re.sub(rf'({REAL} (?:=|<>|<|<=|>|>=|is distinct from|is not distinct from)) 1\b(?! *[-+*])', lambda m: f'{m[1]} {c}', y)
            # Each sum of two is reckoned; whatever is left with a sign is not for us.
            reckoned = re.sub(rf'({REAL}|\b\d+) ([-+*]) ({REAL}|\b\d+)', r"reckon(\1, '\2', \3)", put(asked, number))
            if re.search(r"[-+*](?!'|\)| from|,|/)", reckoned.replace('count(*)', '')):
                continue
            yield (pairs if b else alone)[a], pairs[b] if b else None, put(q, to), reckoned


def with_nans():
    """What numbers don't have: conditions with NaN and infinity themselves, alone and in a scan's filter, and infinities of both signs."""
    number = {"'nan'::double": str(NAN), "'inf'::double": str(INF), "'-inf'::double": str(-INF), '0': '0', "'nan'::real": str(NAN)}
    def both(kind, q, b=None):
        asked = re.sub(r'(?<![\w.)] )-((?:\w\.)?[kx])\b', r"reckon(0, '-', \1)", re.sub(r'\bx - ([kx])\b', r"reckon(x, '-', \1)", q))
        for c, v in number.items():
            asked = asked.replace(c, v)
        asked = re.sub(r'isnan\(([^()]*)\)', rf'(\1 = {NAN})', asked)
        asked = re.sub(r'isinf\(([^()]*)\)', rf'(abs(\1) = {INF})', re.sub(r'isfinite\(([^()]*)\)', rf'(abs(\1) < {INF})', asked))
        return kind, b, q, asked.replace('greatest(', 'top(').replace('least(', 'low(')
    signs = '(select k, x, s from A union all select k, -x, s from A)'
    ops = ('=', '<>', '<', '<=', '>', '>=', 'is distinct from', 'is not distinct from')
    for c, o, v, f in itertools.product(number, ops, ('k', 'x'), ('A', signs)):
        yield both('reals3', f'select k, x from {f} q where {v} {o} {c}')
        yield both('reals3', f'select k, x, {v} {o} {c}, not ({c} {o} {v}) from {f} q')
        yield both('reals3', f'select count(*), min(x), max(k) from {f} q where not ({v} {o} {c})')
        # Which rows a LIMIT takes is open, but not that they are such ones.
        yield both('reals3', f'select count(*), count(case when {v} {o} {c} then 1 end) from (select k, x from {f} q where {v} {o} {c} limit 1) p')
    for v, w in itertools.product(('k', 'x'), ("in (0, 'nan'::double)", "not in (0, 'nan'::double)", "in ('inf'::double, null)", "between 0 and 'inf'::double", "between 0 and 'nan'::double", "between 'inf'::double and 'nan'::double",
                                              "not between 0 and 'inf'::double", "between 'nan'::double and 'inf'::double", "between '-inf'::double and 0", "is not null and {v} > 0", "= 0 or {v} = 'nan'::double", "> 0 and {v} < 'nan'::double")):
        w = f'{v} {w.replace("{v}", v)}'
        yield both('reals3', f'select k, x from {signs} q where {w}')
        yield both('reals3', f'select k, x from A where {w}')
        yield both('reals3', f'select k, count(*), sum(x) from A where {w} group by k')
        yield both('nans2', f'select a.k, a.x, b.x from A a left join B b on a.k = b.x where a.{w.replace(" " + v, " a." + v)}', 'nans2')
    for g in ('', 'k', 'x', 's'):
        for a in ('sum(y)', 'avg(y)', 'min(y), max(y)', 'count(distinct y)', 'sum(y), sum(k)', 'sum(y) filter (where y > 0)', 'avg(y) filter (where not isnan(y))', 'max(y) filter (where y < \'nan\'::double), min(k)', 'sum(distinct k), count(y)'):
            yield both('reals3', f"select {g + ', ' if g else ''}{a} from (select k, x, s, x y from A union all select k, x, s, -x from A) q{' group by ' + g if g else ''}")
    for f in ('sum(y)', 'min(y)', 'max(y)', 'avg(y)', 'count(y)', 'rank()', 'dense_rank()', 'count(distinct y)'):
        for w in ('partition by k order by y nulls last', 'partition by k', 'order by y desc nulls last', 'partition by y order by k nulls first'):
            yield both('reals2', f'select k, y, {f} over ({w}) from (select k, x y from A union all select k, -x from A) q')
            if f[-2:] != '()' and 'order by y' in w and f != 'count(distinct y)':
                yield both('reals2', f'select k, y, {f} over ({w} groups between 1 preceding and 1 following) from (select k, x y from A union all select k, -x from A) q')
    for e in ('isnan(x)', 'isinf(x)', 'isfinite(x)', 'nullif(x, k)', 'coalesce(x, k)', 'greatest(x, k, 0)', 'least(x, k)', "case when x > k then x else k end", 'case x when k then 1 when 0 then 2 end', '-x', 'x = -x', 'x - k'):
        yield both('reals3', f'select {e} from A')
        yield both('reals3', f'select {e} v, count(*) from A group by {e}')
        yield both('reals3', f'select k, x from A where {e} is not null and k is not null')
    # The NaN that a processor makes of infinity less infinity has other bits than the one in a file.
    made = '(select x, x v from A union all select x, x - x from A)'
    for q in ('v, count(*) from Q q group by v', 'distinct v from Q q', 'count(distinct v) from Q q', 'v, dense_rank() over (order by v nulls last) from Q q', 'v, count(*) over (partition by v) from Q q', 'a.x, q.v from A a join Q q on a.x = q.v'):
        yield both('reals3', f'select {q}'.replace('Q', made))


def either_way():
    """Aggregates, frames, lists of constants and texts that the executor has two ways for, one of them for many rows, groups or values."""
    # Quantiles over more rows than the tables have. SQLite is asked by `Median` and `quantile`.
    for q in ('median(a.x)', 'median(a.x + b.x)', 'quantile_disc(a.x, 0.25)', 'quantile_disc(a.x, 0.75), median(b.x)', 'quantile_disc(a.x + b.x, 0.5), count(*)', 'median(a.x) filter (where b.x = 1)'):
        for g in ('', 'a.k', 'b.k'):
            for w in ('', 'where a.x > 0 or b.x is null'):
                yield 'numbers3', 'numbers2', f"select {g + ', ' if g else ''}{q} from A a, B b {w}{' group by ' + g if g else ''}"
    # A sketch of so few values is exact.
    for c in ('k', 'x', 's', 'k + x', "s || 'x'"):
        for w in ('', ' where x > 0'):
            for more in ('', ', count(*)', ', sum(x)'):
                for g in ('', 'k', 's'):
                    q = f"select {g + ', ' if g else ''}approx_count_distinct({c}){more} from A{w}{' group by ' + g if g else ''}"
                    yield 'numbers3', None, q, re.sub(r'approx_count_distinct\(', 'count(distinct ', q)
                    yield 'texts3', None, q, re.sub(r'approx_count_distinct\(', 'count(distinct ', q)
    # Different values alone, in twos, of numbers and of texts.
    for c in ('x', 'k', 's', 'x + 1', 'x - 1', 'k + 100', "s || 'y'"):
        for w in ('', ' where x > 0', ' where k = 1'):
            for g in ('', 'k', 's', 'x', 'k, s'):
                yield 'numbers3', 'numbers1', f"select {g + ', ' if g else ''}count(distinct {c}), count(distinct x), count(*) from (select k, x, s from A union all select k + 1, x + 1, s from B) q{w}{' group by ' + g if g else ''}"
    # Frames of several aggregates over more rows, for the trees over them.
    more = '(select a.k, a.x + 3 * b.x x, a.s, b.k y from A a, B b where a.x is not null and b.x is not null)'
    for f in ('sum(x)', 'count(y)', 'min(x)', 'max(x)', 'avg(x)', 'min(s)', 'max(s)', 'count(distinct x)', 'count(distinct s)', 'sum(y) filter (where x > 1)', 'median(x)'):
        for w in ('1 preceding and 1 following', '3 preceding and current row', '2 following and 4 following', 'unbounded preceding and 1 following', '1 preceding and unbounded following'):
            for by in ('', 'partition by k '):
                # Which row is before which is open among equal ones, so that the groups of them are the frames.
                yield 'numbers2', 'numbers2', f"select k, x, {f} over ({by}order by x {'groups' if f != 'median(x)' else 'range'} between {w}) from {more} q"
    # What a frame leaves out splits it in two or three parts, which only the tree has together where a value can't be taken back.
    for f in ('min(x)', 'max(x)', 'max(s)', 'min(y)', 'sum(x)', 'count(y)'):
        for w in ('unbounded preceding and unbounded following', 'unbounded preceding and 1 following', '3 preceding and unbounded following', '3 preceding and 3 following'):
            for e in ('current row', 'group', 'ties'):
                yield 'numbers2', 'numbers2', f'select k, x, {f} over (partition by k order by x groups between {w} exclude {e}) from {more} q'
                yield 'numbers3', 'numbers1', f'select k, x, {f} over (order by x range between {w} exclude {e}) from {more} q'
    # Lists of constants, near to each other and far apart.
    for c in ('(0, 1)', '(1, 2, 3)', '(0, 5000)', '(1, 4000)', '(-1, 1, 100000)', '(0, null)', '(1, 1)', '(2, 3, 4, 5, 6, 7)', '(0, 1000000000000)', '(0, 1, 2, 3, 4, 5, 6, 7, 8, 9)', '(-9, -7, -5, -3, -1, 1, 3, 5, 7, 9)', '(1, 70, 80, 90, 100, 110, 120, 130, 9000)', '(1, 2, 3, 4, 5, 6, 7, 8, 9, null)'):
        for v, no in itertools.product(('k', 'x', 'k + x'), ('', 'not ')):
            yield 'numbers3', None, f'select k, x from A where {v} {no}in {c}'
            yield 'numbers3', None, f'select k, x, {v} {no}in {c} from A'
            yield 'numbers2', 'numbers1', f'select a.k, a.x, b.x from A a left join B b on a.k = b.k and a.x {no}in {c} where coalesce(b.x, 1) {no}in {c}'
    # Texts made of a few numbers and texts, which are remembered.
    for c in ('cast(x as varchar)', "s || '-' || x", "coalesce(s, 'none') || k", "replace(s, 'b', 'c')", 'substr(s, 1, 1)', "cast(x + 10 as varchar) || cast(k as varchar)", "case when x = 1 then s else cast(k as varchar) end"):
        for w in ('', ' where x > 0'):
            yield 'numbers3', None, f'select {c} v, k from A{w}'
            yield 'numbers3', None, f'select {c} v, count(*), count(distinct {c}), min({c}) from A{w} group by {c}'
            yield 'numbers3', None, f'select k, max({c}), count(distinct {c}) from A{w} group by k'
            yield 'numbers2', 'numbers1', f'select {c} v, a.y from (select a.k, a.x, b.s, b.x y from A a, B b) a{w}'
    # Joins of three and four tables, whose order is what is known of them, and left joins below groupings.
    for j, l in itertools.product(('join', 'left join'), repeat=2):
        for c, d in itertools.product(('b.k = a.k', 'b.x = a.x'), ('c.k = b.k', 'c.x = a.k', 'c.x = b.x')):
            for w in ('', ' where a.x = 1', ' where c.k is null'):
                yield 'numbers2', 'numbers1', f'select a.k, a.x, b.x, c.x from A a {j} B b on {c} {l} A c on {d}{w}'
                yield 'numbers2', 'numbers1', f'select a.k, count(*), sum(b.x), count(c.x) from A a {j} B b on {c} {l} A c on {d}{w} group by a.k'
        yield 'numbers1', 'numbers2', f'select a.k, b.x, c.x, d.k from A a {j} B b on b.k = a.k {l} B c on c.x = a.x join B d on d.k = a.k'
        yield 'numbers2', 'numbers1', f'select a.k, a.x, n, v from A a {j} (select k, count(*) n from B group by k) b on b.k = a.k {l} (select x, max(k) v from A group by x) c on c.x = a.x'
    # Three groupings of one table that share a scan, and the rows of one of them that have a match.
    for g, w in itertools.product(('count(*)', 'sum(x)'), ('exists (select 1 from B b where b.k = p.k)', 'p.k in (select x from B)', 'not exists (select 1 from B b where b.k = p.k and b.x = p.v)', 'true')):
        for c, d in itertools.product(('q.k = p.k', 'q.v = p.v'), ('r.x = p.k', 'r.x = q.k', 'r.v = q.v')):
            for j in ('join', 'left join'):
                yield 'numbers2', 'numbers1', f'select p.k, p.v, q.v, r.v from (select k, {g} v from A group by k) p {j} (select k, max(x) v from A group by k) q on {c} {j} (select x, {g} v from A group by x) r on {d} where {w}'
                yield 'numbers2', 'numbers1', f'with g as (select k, x, {g} v from A group by k, x) select p.k, p.v, q.v, r.v from (select k, sum(v) v from g group by k) p {j} (select k, max(x) v from g group by k) q on {c} {j} (select x, sum(v) v from g group by x) r on {d} where {w}'
    # Equalities between two such groupings that no join asks, as they only follow from others (PR 1329), and between totals.
    keep = ('', ' where x = 1', ' where x = 0', " where s = 'a'")
    for u, w in itertools.product(keep, repeat=2):
        for y in ('', ' where exists (select 1 from B p where p.k = b.k)', ' where b.k in (select k from B)', ' where a.k > 0 and not exists (select 1 from B p where p.x = c.k)'):
            for g in ('count(*)', 'sum(x)'):
                yield 'numbers3', 'numbers1', f'select a.k, a.x, a.n, b.n, c.m from (select x, k, {g} n from A group by x, k) a join (select x, k, count(*) n from A{u} group by x, k) b on a.k = b.k and a.x = b.x join (select x, k, max(s) m from A{w} group by x, k) c on a.k = c.k and a.x = c.x{y}'
        for g in ('count(*)', 'max(x)'):
            for c in ('p.k = a.n and p.k = b.n', 'p.k = a.n and p.x = b.n', 'p.k = a.k and p.x = a.n and p.x = b.n'):
                yield 'numbers3', 'numbers2', f'select a.k, a.n, b.n, p.x from (select k, {g} n from A{u} group by k) a join (select k, {g} n from A{w} group by k) b on a.k = b.k join B p on {c}'
        for g in ('max(x)', 'count(*)', 'min(k)'):
            for c in ('a.n = b.n', 'a.n < b.n', 'a.n = p.k and b.n = p.k', 'a.n = b.n and b.n = p.x', 'a.n is not distinct from b.n'):
                yield 'numbers3', 'numbers1', f'select a.n, b.n, p.k from (select {g} n from A{u}) a, (select {g} n from A{w}) b, B p where {c}'
                yield 'numbers3', 'numbers1', f'select a.n, b.n, p.k, q.x from (select {g} n from A{u}) a, (select {g} n from A{w}) b, B p left join B q on q.k = p.k where {c}'


def in_files():
    """What may take its order, or its least and greatest values, from the files of a table."""
    ways = [f'{d} nulls {n}' for d in ('', 'desc') for n in ('first', 'last')]
    for a, b in (('files3', 'numbers1'), ('realfiles2', 'nans1')):
        for w in ('', 'where k > 0', 'where x > 0', 'where k is not null', 'where x is null or k = 0', 'where x <= 0'):
            for end in ('', ' limit 1', ' limit 2', ' limit 2 offset 1'):
                for v in ways:
                    for c in ('k', 'x'):
                        yield a, None, f'select {c} from A {w} order by {c} {v}{end}'
                    for u in ways:
                        yield a, None, f'select k, x, s from A {w} order by k {v}, x {u}{end}'
                        if not end:
                            yield a, None, f'select x, k from A {w} order by x {v}, k {u} limit 3'
            for c in ('k', 'x'):
                yield a, None, f'select min({c}), max({c}), count({c}), count(*) from A {w}'
                yield a, None, f'select {c}, count(*), min(x), max(s) from A {w} group by {c} order by {c} nulls last limit 2'
                yield a, None, f'select {c}, count(*) from A {w} group by {c}'
                yield a, None, f'select distinct {c} from A {w} order by {c} desc nulls first'
            for o in ('partition by k order by x nulls last', 'order by k nulls last, x nulls last', 'order by x nulls first, k nulls last'):
                yield a, None, f'select k, x, row_number() over ({o}) r, count(x) over ({o}) from A {w}'
                yield a, None, f'select k, x from (select k, x, row_number() over ({o}) r from A {w}) q where r = 1'
        if a == 'files3':
            for e in ('k + 1', '0 - k', 'k * 2'):
                for v in ways:
                    yield a, None, f'select {e} from A order by {e} {v} limit 2'
        # Joins keep the order of the side that they read by and by.
        for j, c in itertools.product(('join', 'left join'), ('b.k = a.k', 'b.x = a.x', 'b.k = a.k and b.x > a.x')):
            for end in ('', ' limit 1', ' limit 2 offset 1'):
                for v in ways:
                    yield a[:-1] + '2', b, f'select a.k, a.x, b.x from A a {j} B b on {c} order by a.k {v}, a.x {v}, b.x {v}{end}'
        for n in ('', 'not '):
            for v in ways:
                yield a[:-1] + '2', b, f'select a.k, a.x from A a where {n}exists (select 1 from B b where b.k = a.k) order by a.k {v}, a.x {v} limit 2'
                yield a[:-1] + '2', b, f'select a.k, a.x from A a where a.x {n}in (select x from B) order by a.k {v}, a.x {v}'


class Median(Avg):
    """median(), of whole numbers."""
    def value(self):
        at, n = sorted(self.values), len(self.values)
        return stood_for((at[(n - 1) // 2] + at[n // 2]) / 2) if n else None

    finalize = value


class Different(Sum):
    """count(distinct ..), which SQLite has no window function for."""
    def step(self, v):
        self.values += [] if v is None else [v]

    def inverse(self, v):
        if v is not None:
            self.values.remove(v)

    def value(self):
        return len(set(self.values))

    finalize = value


class Quantile:
    """quantile_disc()."""
    def __init__(self):
        self.values, self.part = [], 0

    def step(self, v, part):
        self.values += [] if v is None else [v]
        self.part = part

    def finalize(self):
        return sorted(self.values)[max(math.ceil(len(self.values) * self.part) - 1, 0)] if self.values else None


KINDS = {'cases': with_cases, 'bounds': bounded, 'shared': together, 'joins': joined, 'chains': chained, 'windows': windowed, 'limits': limited, 'writes': written, 'sets': grouped, 'rewrites': rewritten, 'reals': of_reals, 'nans': with_nans, 'ways': either_way, 'files': in_files, 'changes': changes.changed, 'turns': changes.turned}


def queries(part, text):
    seen = {}
    for name, f in KINDS.items():
        if part in name:
            for a, b, q, *want in f():
                if text in q:
                    seen.setdefault((a, b, q), want[0] if want else None)
    return [(*q, want) for q, want in seen.items()]


# ---- both engines

class Stopped(SystemExit):
    """The engine didn't get to the end."""

def for_sqlite(q):
    # SQLite 3.55 finds nothing for a FILTER in frames that start after the row, where it does find something for this.
    q = re.sub(r'count\(\*\) filter \(where ([^()]*)\) over', r'count(case when \1 then 1 end) over', q)
    q = re.sub(r'count\(distinct (\w+)\) over', r'different(\1) over', q)
    return re.sub(r'\bbytes\((\w+)\)', r'length(cast(\1 as blob))', q)


def for_iceblood(q):
    # Nulls are last if nothing is said, so that this is tried too.
    return re.sub(r'\bbytes\((\w+)\)', r'octet_length(encode(\1))', q).replace(' nulls last', '')


def ordered(q):
    """Whether the order of a query's rows counts. A file has them in that order too."""
    return q.startswith(('select', 'copy: ')) and 'order by' in q[q.rfind(')') + 1:]


def named(q):
    return re.sub(r'\b([AB])\b', lambda m: 't{0}' if m[1] == 'A' else 't{1}', q)


def shown(v):
    return 'NULL' if v is None else str(int(v)) if isinstance(v, float) and v == int(v) and abs(v) < INF else SAID.get(v, str(v))


SAID = {NAN: 'nan', INF: 'inf', -INF: '-inf'}


# What a MERGE may say of rows that it can't change.
MAY_FAIL = re.compile(r'error [^/]*what: (several rows of the source match the same row|a row met the error of WHEN)[^/]*?(?= / |$)')

SAME = {'true': '1', 'false': '0'}


def expected(db, text, in_order):
    rows = ['|'.join(map(shown, r)) for r in db.execute(text)]
    return ';'.join(rows if in_order else sorted(rows))


def told(db, want, t, u, in_order=False):
    """What several statements answer, or that one of them fails, from the queries that changes.py makes of them."""
    if isinstance(want, str):
        return expected(db, named(for_sqlite(want)).replace('{0}', str(t)).replace('{1}', str(u)), in_order)
    start, inside, n, looks, instead = want
    ask = lambda q: expected(db, named(f'{start} {q}').replace('{0}', str(t)).replace('{1}', str(u)), False)
    fails = lambda ks: ks and ask(' union all '.join(f'select why from e{k}' for k in ks))
    if fails(range(1, inside + 1)):
        rest = told(db, instead, t, u)
        return rest if rest == 'error' else f'error / {rest}'
    return 'error' if fails(range(inside + 1, n + 1)) else ' / '.join(map(ask, looks))


def in_numbers(said, in_order):
    """The engine's answer with 1 and 0 for true and false, as SQLite has them, and whole numbers without a fraction."""
    if 'true' not in said and 'false' not in said and '.0' not in said:
        return said
    rows = ['|'.join(SAME.get(v) or re.sub(r'^-?(\d+)\.0$', lambda m: str(int(float(v))), v) for v in r.split('|')) for r in said.split(';')]
    return ';'.join(rows if in_order else sorted(rows))


def functions(db, reals):
    """What SQLite lacks, and sums that know NaN if there are `reals`."""
    db.create_function('reckon', 3, reckon, deterministic=True)
    db.create_function('top', -1, lambda *vs: max((v for v in vs if v is not None), default=None), deterministic=True)
    db.create_function('low', -1, lambda *vs: min((v for v in vs if v is not None), default=None), deterministic=True)
    db.create_window_function('median', 1, Median)
    db.create_window_function('different', 1, Different)
    db.create_aggregate('quantile_disc', 2, Quantile)
    if reals:
        db.create_window_function('sum', 1, Sum)
        db.create_window_function('avg', 1, Avg)


def compare(said, asked, rows, places):
    """The queries whose answers in file `said` are wrong, by their number, with the first of each, and how many answers there are."""
    db = sqlite3.connect(':memory:')
    db.executescript(';'.join(f'create table t{i} (k integer, x integer, s text)' for i in range(len(rows))))
    functions(db, any(a[:4] in ('nans', 'real') for a, *_ in asked))
    for i, r in enumerate(rows):
        db.executemany(f'insert into t{i} values (?, ?, ?)', r)
    texts = [for_sqlite(named(q.partition(': ')[2] if q.partition(': ')[0] in WRITES else q)) for _, _, q, _ in asked]
    wrong, count = {}, 0
    for line in open(said):
        q, i, got = line.rstrip('\n').split(' ', 2) if line[:1].isdigit() else sys.exit(line)
        q, i = int(q), int(i)
        count += 1
        a, b, text, want = asked[q]
        if got.startswith('error') and not (want and MAY_FAIL.match(got)):
            wrong.setdefault(q, (i, got, ''))
            continue
        (first, n), (second, _) = places[a], places[b] if b else (0, 1)
        t, u = first + i % n, second + i // n
        right = told(db, want, t, u, ordered(text)) if want else expected(db, texts[q].replace('{0}', str(t)).replace('{1}', str(u)), ordered(text))
        if (MAY_FAIL.sub('error', got) if isinstance(want, tuple) else in_numbers(got, ordered(text))) != right and (q not in wrong or not wrong[q][3:] or wrong[q][0] > i):
            wrong[q] = (i, got, right, rows[t], rows[u] if b else None)
    return wrong, count


def run(driver, asked, rows, places, memory=0):
    """The queries with a wrong answer, with the first of each. Operators may take `memory` bytes, if it isn't 0."""
    wrong, count = {}, 0
    with tempfile.TemporaryDirectory(dir='/dev/shm' if os.path.isdir('/dev/shm') else None) as d:
        d = pathlib.Path(d)
        (d / 'tables').mkdir()
        used = sorted({i for a, b, *_ in asked for x in {a, b or a} for i in range(places[x][0], sum(places[x]))})
        (d / 'made').write_text('\n'.join(create(i, rows[i]) for i in used))
        lines = []
        for a, b, q, _ in asked:
            how, _, rest = q.partition(': ')
            text = WRITES[how].replace('Q', rest) if how in WRITES else q
            lines.append(','.join(map(str, places[a] + (places[b] if b else (0, 1)) + (int(ordered(q)), memory, 0))) + ' ' + for_iceblood(named(text)))
        (d / 'asked').write_text('\n'.join(lines))
        args = [driver, d / 'tables', d / 'made', d / 'asked']
        if any(isinstance(want, tuple) for *_, want in asked):
            made = [x for i in sorted({places[a][0] + i for a, *_, want in asked if isinstance(want, tuple) for i in range(places[a][1])}) for x in changes.shapes(i, rows[i], literal)]
            (d / 'made').write_text((d / 'made').read_text() + '\n' + '\n'.join(made))
        said = subprocess.run([*args, '0/0'], capture_output=True, text=True).stdout.split('\n')
        if any(x.startswith('error') for x in said):
            sys.exit('\n'.join(said))
        files = lambda: {x for x in (d / 'tables').rglob('*') if x.is_file()}
        there, cores = files(), os.cpu_count() or 1
        going = [subprocess.Popen([*args, f'{k}/{cores}'], stdout=open(d / f'out{k}', 'w'), stderr=subprocess.STDOUT) for k in range(cores)]
        stopped = [p.returncode for p in going if p.wait()]
        if stopped:
            raise Stopped(f'the engine stopped with {stopped[0]}, after ' + open(d / 'out0').read()[-300:])
        # What was written for a statement goes with its table, or when it is rolled back.
        if now := there ^ files():
            wrong[0] = (0, f'{len(now)} files left over or gone, as {min(now).relative_to(d)}', 'the files that there were')
        with multiprocessing.get_context('fork').Pool(cores) as pool:
            for some, n in pool.starmap(compare, [(d / f'out{k}', asked, list(map(tuple, rows)), places) for k in range(cores)]):
                count += n
                for q, w in some.items():
                    if q not in wrong or not wrong[q][3:] or w[3:] and w[0] < wrong[q][0]:
                        wrong[q] = w
    total = sum(places[a][1] * (places[b][1] if b else 1) for a, b, *_ in asked)
    if count != total:
        sys.exit(f'{count} answers in place of {total}')
    return wrong, count


# From how many rows, groups or pairs on they are split, shared out or kept apart. Those of tiny.sh are for tables of more than a few
# rows, so here four are many, on both of the other builds. STRETCH_ROWS stays at 64, the bits of a word of marks, which tasks don't share.
FEW = {
    'merge': {'SPLIT_GROUPS': 1, 'PIECE_GROUPS': 1, 'COPIED': 2, 'SPLIT_PAIRS': 1, 'LEAST_STRETCH': 1}, 'pair_split': {'PARTITION_PAIRS': 1}, 'complete': {'LEAST_PART': 1, 'REST_GROUPS': 2},
    'worker': {'LOCAL_GROUPS': 2}, 'groups': {'MIN_SLIDE': 1}, 'winners': {'WINNER_ROWS': 1}, 'sort': {'SPLIT_ROWS': 2, 'RANKED': 1}, 'leading': {'THIN_ROWS': 1},
    'leading_groups': {'PIECE_ROWS': 1, 'COUNTED_ROWS': 1}, 'distinct': {'HANDED': 2, 'HANDED_LEAST': 1}, 'cluster': {'CLUSTER_ROWS': 1, 'CLUSTER_FROM': 2}, 'parcels': {'PARCEL_PAIRS': 1}, 'strays': {'STRAY_BUF_ROWS': 2}, '../engine/window_limit': {'MIN_ROWS': 1},
}

def steps(n):
    """The sizes at which a join goes another way, each 1, 2 or 3 for `n` of 1 to 3: constants of pkg/exec, or code and what takes its place.

    Pairs and rows go out of step, as one pair at a time finds other bugs with whole tables in a batch than with a row in each."""
    rows = n % 3 + 1
    return {
        'vector': {'PAIRS_AT_ONCE': n, 'ROWS_AT_ONCE': rows}, 'worker': {'MAX_PAIRS': n, 'HEAVY_PAIRS': n, 'SHARED_PAIRS': rows}, 'witness': {'FEW': n}, 'run': {'MORSEL': rows, 'FEW_ROWS': 0},
        'parcels': {'PARCEL_PAIRS': n, 'PARCEL_MATCHES': 1}, 'index': {'SEARCH_TILE': n}, 'spans': {'LEAST_SPAN': 1, 'SPAN_BITS': 1, 'SAMPLE_ROWS': n, 'WINDOWS': 2, 'WINDOW': 1}, 'ordered_builds': {'SHARED_KEY': n},
        'build': {'WIDE_BUILD': n, 'HASHED': rows}, 'ranks': {'RANK_WORDS': 0, 'NEAR_WORDS': 0}, 'table': {'LOOKED': 8, 'MAX_LISTED': n, 'RUNS': n}, 'sort': {'RANKED': rows, 'SPLIT_ROWS': rows}, 'pieces': {'LEFT_APART': 1},
        'bars': {'TRIED_ROWS': n}, '../pqwrite/chunk': {'group_rows': rows},
        # What the planner does only for large tables.
        '../engine/lower': {'SORTED_BUILD': n, 'SMALL': 0.0 if n == 1 else 100.0}, '../engine/region': {'BIG_SCAN': 0.0}, '../engine/turned': {'NARROW_ROWS': 0.0},
    }


MANY = '1.0e18'
# What the planner does only where a table is large, or where its guess says that it pays: here always. `n` of 1 has large tables only,
# and `n` of 2 small ones only, which a few rewrites are for. The other sizes are those of `steps`.
def eager(n):
    out = steps(n)
    for file, values in {
        'lower': {'SORTED_BUILD': 1, 'SMALL': 0.0 if n == 1 else 100.0}, 'region': {'BIG_SCAN': 0.0, 'ONE_KEPT_OF': 0.0, 'FAR_SMALLER': 0.0 if n == 1 else 1000.0, 'WORTH_KEYS': 0.0, 'MOST_REFERENCES': MANY},
        'turned': {'NARROW_ROWS': 0.0, 'WORTH_TURNING': 0.0}, 'scanned_once': {'HALF_KEPT': 0.0, 'WORTH_KEEPING': 0.0, 'FEW_OF_TABLE': MANY, 'MOST_WANTED': MANY}, 'extremes': {'LEAST_FOUND': MANY, 'NARROW': MANY},
        'first_groups': {'MORE_VALUES': 0.0}, 'some_groups': {'MANY_ROWS': 0.0, 'WORTH_CHOOSING': 0.0, 'FIRST_ROWS': 2.0 * n - 1.0, 'SMALL_SIDES': MANY}, 'first_joined': {'LEAST_SAVED': 0, 'ROOM': 0.0, 'SPARE_KEYS': n},
        'joined_totals': {'TOTAL_ROWS': 0.0}, 'made_texts': {'PAIR_ROWS': 0.0}, 'groups_fused': {'WORTH_FUSING': MANY}, 'set_keys': {'LEADS_BY': 0.0}, 'united_keys': {'FEW_KEYS': MANY},
        'early': {'MANY_EARLY': MANY, 'FEW_LATE': MANY, 'FEWER_ROWS': 0.0}, 'leaders': {'LEADER_ROWS': 0.0, 'LIGHT_LEADERS': 0.0, 'LIGHT_ROWS': 0.0, 'SAMPLED_ROWS': 1, 'WORTH_SAMPLING': 0.0},
        'readers_first': {'FEW_FIRST': MANY}, 'late_extremes': {'HEAVY_TEXT': 0.0}, 'counted_quantiles': {'COUNTED_ROWS': 0.0}, 'one_scan': {'KEYS_IN_ALL_PAGES': MANY, 'KEPT_FOR_ONE': 0.0, 'KEYS_FOR_ONE': MANY},
        'together': {'MUCH_SMALLER': MANY, 'LEAST_WAIT': MANY, 'MANY_GROUPS': 0.0, 'QUICK_TABLE': 0.0 if n == 1 else MANY}, 'twins': {'FEW': MANY}, 'matched': {'WORTH_MATCHING': 0.0, 'FEW_MATCHES': MANY},
        'pairs_first': {'MANY_SETS': 0.0, 'MANY_SETS_BESIDE': 0.0}, 'late_texts': {'MANY_COMPARED': 0.0, 'NEARLY_UNIQUE': 0.0}, 'id_texts': {'MANY_SHORT': 0.0, 'MANY_IDS': 0.0, 'PLAIN_IDS': 0.0},
        'joined_winners': {'DECODED': '1.0e-18'}, 'best': {'LEAST_LEFT': 0.0}, 'text_ends': {'WORTH_CUTTING': MANY}, 'tally': {'TALLY_ROWS': 1}, 'few_rows': {'FEWEST_TOGETHER': 1},
        'unspared': {'WHOLE_RANGE': 0.0, 'OWN_VALUES': 0.0, 'MOST_ROWS_EACH': MANY}, 'fill': {'SURVEY_ROWS': 1}, 'window_limit': {'MIN_ROWS': 1, 'PREFIX': 2}, 'beside': {'FEW_KEPT': MANY},
        'built_once': {'FEW_SHARED': MANY if n == 1 else 0.0}, 'computed_keys': {'WORTH_COMPUTING': 0.0}, 'dimensions': {'ALONG': MANY if n == 1 else 0.0}, 'either': {'LEAST_FORKED': 0}, 'steps': {'FEW_BUILT': MANY if n == 1 else 0.0},
        'kept_side': {'MOST_FIRST': 100_000 if n == 1 else 0}, 'latest': {'FEW_SHARING': 0.0}, 'narrow_windows': {'FEW_BYTES': 0.0, 'MOST_BYTES': MANY}, 'pivots': {'FEW_VALUES': 1}, 'pivoted': {'LEAST_PIVOTED': 1, 'MOST_CELLS': MANY},
        'key_runs': {'MOST_JOINED': MANY if n == 1 else 0.0},
    }.items():
        out[f'../engine/{file}'] = values
    # The sizes of the executor and the scanner besides those of joins. An odd one stands for what is worth it only for many rows.
    for file, values in {
        'best_groups': {'LEAST_NEAR': 1, 'LEAST_THINNED': n + 1}, 'ceded_texts': {'CEDED_TRIED': n}, 'count_bins': {'HASHED_GROUPS': n}, 'counted': {'LOOKED_AT': n, 'SEEN_BEFORE': 0}, 'cutoff': {'FEW_WANTED': n},
        'distinct': {'HANDED_MOST': 2, 'NEW_LEAST': 1, 'COMPARED': n}, 'doomed': {'DOOM_TRIED': n}, 'few_values': {'MOST_FEW': n, 'FEW_SAMPLED': n}, 'frame_values': {'SHORT_PIECE': n}, 'frames': {'VAN_HERK_MAX_W': 65_536 if n == 1 else 1},
        'gather': {'FEW_RANKED': n - 1}, 'given_back': {'MANY_LEFT': 1, 'LEAST_BACK': n}, 'groups': {'RUN_GROUPS': n, 'RUN_ROWS': 16 if n == 1 else 1, 'RESTARTS': n, 'HASHED_MARKS': 0}, 'joined_parts': {'JOINED_GROUPS': n},
        'leading_groups': {'HEAP_ROWS': 64 if n == 2 else 0}, 'leading': {'PART_BITS': 0 if n == 2 else 16}, 'left_rows': {'LOOKED_UP': 1}, 'make': {'FEW_TO_COMPARE': n - 1}, 'match': {'RARE': n, 'LONG': n}, 'merge': {'MANY_COLUMNS': 1, 'MOST_BESIDE': 256 if n == 1 else 0, 'SPARSEST_RANGE': 65_536 if n == 1 else 1},
        'narrow': {'ADDED_AT_ONCE': n}, 'ranks': {'NEAR_DIRECT': n}, 'retrace': {'PATIENCE': n - 1, 'TRIAL': n}, 'runs': {'RUN_PARTS': n, 'LEAST_GAPS': 1_000_000}, 'seen': {'SEEN': n, 'SEEN_TRIED': n}, 'slot_order': {'SHORT_LIST': n - 1},
        'sort': {'TOP_ROOM': n, 'BAR_ROOM': n}, 'sorted_reals': {'INSERTED_MOST': n}, 'state': {'LEAST_FIT': 0, 'MET_GROUPS': n, 'NEAR_TRIED': n, 'UNIQUE_FROM': n, 'STEM_TEXTS': n, 'LEAST_STEM': 1}, 'strays': {'STRAY_SHARE': 2, 'STRAY_BACK': n, 'STRAY_FAILS': n, 'STRAY_BUF_ROWS': n}, 'text_order': {'FEW_TEXTS': n + 1, 'PAR_TEXT_ROWS': n, 'PAR_SCATTER_ROWS': n},
        'texts': {'FEW_KEYS': n, 'WASTED': 0 if n == 1 else 300, 'SHORT_PART': 1}, 'top_key': {'TOP_KEY_NEWS': 1_000_000}, 'top_runs': {'FEW_IN_RUNS': n + 1, 'SHORT_RUN': 1}, 'twos': {'LEAST_TWOS': n, 'COUNTED_TWOS': 1}, 'wide_order': {'WIDE_LOOKED': n},
        'window': {'NEIGHBOURS': 1}, 'window_carries': {'MOST_AGAIN': n, 'MOST_AGAIN_ALONE': n}, 'window_rows': {'PICKED': n, 'NEAR_ROWS': 64, 'ROUND': 64}, 'witness': {'SHORT': n}, 'word_order': {'FEW_WORDS': 2}, 'worker': {'LOCAL_TEXTS': n, 'LOOSE_ROWS': n, 'FEW_FIT': 1, 'SCANNED_TEXTS': 1}, 'zones': {'KEPT_ZONES': n},
        '../scan/exec': {'SCREEN_ROWS': n, 'COPIED_TEXTS': n, 'MOST_TESTS': n}, '../scan/sieve': {'JUDGED': n}, '../scan/dictionary': {'MAX_WANTED': n, 'MAX_RANGES': n}, '../scan/members': {'DENSE_ROWS': 1, 'FEW_KEYS': n},
    }.items():
        out[file] = {**out.get(file, {}), **values}
    # What decides between two ways to the same rows: one of the builds takes the one, the other the other.
    for file, values in {
        'count_bins': {'MOST_LEADERS': 2_048 if n == 1 else 0, 'HOPED': 1}, 'counted': {'ROWS_A_KEY': 1}, 'distinct': {'SHORT_BITS': 29 + n, 'NEAR': n, 'STAY_LEAST': 1_000_000 if n == 1 else 0}, 'frames': {'FAN': 2, 'FAN_SHIFT': 1, 'VAN_HERK_STRIP': n},
        'best_groups': {'WORTH_CUTTING': 1}, 'groups': {'SAMPLED': 1, 'SIEVE_BITS': 1}, 'in_bitmap': {'IN_BITMAP_MAX_SPAN': 4096 if n == 1 else 1}, 'leading_groups': {'PICKED_ROWS': n}, 'marked_values': {'MARKED_MOST': 8_388_608 if n == 1 else 1},
        'statistics': {'WORTH_SAMPLE': 3, 'PIVOT_SAMPLE': 3, 'PIVOT_BESIDE': 1}, 'steady': {'FEW_STEADY': 256 if n == 1 else 0}, 'text_count': {'MOST_TEXT_ROWS': 2_000_000 if n == 1 else 0}, 'top_key': {'TOP_KEY_POOLED': 1024 if n == 1 else 0, 'TOP_KEY_MAX_REST': 1},
        'twos': {'TWO_GROUPS': n - 1}, 'whole_quantiles': {'GUESSED_FROM': 1, 'OFF_BY': 0}, 'window': {'LOOKS': 1}, 'worker': {'FROZEN_GROUPS': 1, 'RECENT': n, 'LOCAL_BITS': n, 'SLIDE_BITS': n},
        '../engine/computed_keys': {'MOST_GROUPS_LISTED': 1024 if n == 1 else 0}, '../engine/erase': {'FEW_BESIDE': 65_536 if n == 1 else 0, 'MANY_BESIDE': 1 if n == 1 else 1000}, '../engine/few_rows': {'MOST_FEW_ROWS': 64 if n == 1 else 1, 'MOST_SEARCHES': 1},
        '../engine/gathered': {'FEW_LISTS': 4096 if n == 1 else 0}, '../engine/id_joins': {'NEAR_TEXTS': MANY if n == 1 else 0.0}, '../engine/one_scan': {'PAGES_IN_MEMORY': 0.0 if n == 1 else MANY}, '../engine/order': {'BETTER': 0.0 if n == 1 else MANY, 'WIDEST': 13 if n == 1 else 1, 'READ_COST': 0.0},
        '../engine/region': {'MATCHED': 0.0 if n == 1 else 1.0, 'ALIKE_ROWS': MANY if n == 1 else 0.0, 'LARGE_SIEVE': MANY if n == 1 else 0.0}, '../engine/sketched_groups': {'SKETCHED_GROUPS': 0.0 if n == 1 else MANY, 'SKETCHED_VALUES': MANY if n == 1 else 0.0},
        '../engine/streamed_left': {'UNPACKED': MANY if n == 1 else 0.0}, '../engine/together': {'FEW_GROUPS': MANY if n == 1 else 0.0, 'TRIPS': MANY if n == 1 else 0.0},
        '../scan/exec': {'SCREEN_KEEPS': 0 if n == 1 else 1_000_000}, '../scan/members': {'MAX_SPREAD': 1_000_000 if n == 1 else 0}, '../scan/rivals': {'MOST_RIVALS': n - 1},
        '../engine/useful_rows': {'MOST_TO_KEEP': 0.0 if n == 1 else 2.0}, '../scan/unit': {'MOST_KEPT': 0 if n == 1 else 2_000_000},
    }.items():
        out[file] = {**out.get(file, {}), **values}
    return out


# The constants of the files that joins are made of that no build changes, and why. A build with the steps fails on any other, so that a
# new one is either made small or named here.
JOINS = 'bars build forks groups index latest ordered_builds parcels pieces ranks run sieve spans table vector witness worker'.split()
STAYS = {
    'numbers that stand for something, or bits of a layout': 'NONE NONE_YET TWO_VALUES FREE PRIME MARK_ID NO_NAME WORDS IN_STRETCH MOST_RANKED MOST_UNTIL MAX_KEYS',
    'for groupings, which other parts are about': 'FROZEN_GROUPS MOST_GROUPS LOCAL_BITS SLIDE_BITS SIEVE_BITS RECENT MOST_WHOLE SKETCH_BITS SKETCH SAMPLED RUN_GROUPS RUN_ROWS RESTARTS HASHED_MARKS',
    'room, where less of it means nothing for the rows': 'LEAST_ROOM ROOM_SHARE LEAST_SLOTS YARD_BYTES MAX_SET_WORDS MAX_SPLIT_WORDS PLACES_PER_KEY',
    'the most that is tried or shared out, which small tables stay below': 'MOST_LEFT MOST_SPLIT TURNS MOST_SETS MOST_SIEVED',
    'taken apart by PAIRS_AT_ONCE and ROWS_AT_ONCE, or for tables that spill': 'BATCH WHOLE_ROWS FEW_FIT',
}

# How the keys of a join are looked up, for each of 1 to 3: in ranks of a set of bits, by hash, or in a direct table. With 1 and 3 in
# `steps`, EXISTS and left joins look into the inner side however many rows it has, where the planner builds on the outer one if that is smaller.
INNER = ('../engine/region.blood', 'if !left_first(w, i, j, ls) {', 'if true || !left_first(w, i, j, ls) {')
BY_KEY = {
    1: [INNER, ('index.blood', ', 4), 8) }', ', 0), 1) }')],
    2: [('index.blood', ', 4), 8) }', ', 0), 1) }'), *[('ranks.blood', x + '{ .Some(places) }', x + '{ .None }') for x in ('n * 2 <= places) ', 'g.slots_for(n) * 8 ')]],
    3: [INNER],
}

# The same in code, for [[eager]].
ALWAYS = [
    # The place of a number among those seen lately is made for 4,096 of them.
    ('worker.blood', '0x9e37_79b9_7f4a_7c15) >> 52 }', '0x9e37_79b9_7f4a_7c15) >> 52 & (RECENT - 1) }'),
    # What is grouped already isn't grouped below itself again, which is what the guess is for there.
    ('../engine/early.blood', 'if rows < groups * EARLY_ROWS {', 'if h.plan is .Aggregate { .. } {'),
    ('../engine/sets_apart.blood', '    if whole * FEW_ROWS_EACH < rows || each * FEW_ROWS_EACH > whole { return .None }\n', ''),
    # What statistics suggest of keys is looked at again when the rows are there.
    ('../engine/late_joins.blood', 'k.bounded && b.bounded && k.distinct >= rows * 0.9 && k.lo <= b.lo && b.hi <= k.hi && (b.nulls ?? 0.0) <= FEW_NULLS', 'k.distinct >= 0.0 && b.distinct >= 0.0 && rows >= 0.0'),
    # Rows found besides those asked for, in case that some have no match. With 8 of them every small table is found whole.
    ('../engine/late_joins.blood', '{ n + n / 8 + 8 }', '{ n }'),
    ('../engine/some_groups.blood', '    if first * 8.0 > rows { return p.clone() }\n', ''),
    ('../engine/one_scan.blood', 'if !keys_everywhere(mut r, reg, g, l) || is_unpacked(r, reg.parts[l], pool) {', 'if !keys_everywhere(mut r, reg, g, l) && is_unpacked(r, reg.parts[l], pool) && false {'),
    # Leaving rows out before a window pays from a half or three quarters of them on.
    ('leading.blood', 'if left > r.n / 4 {', 'if left > r.n {'),
    ('leading.blood', 'if rows.len() > r.n / 2 {', 'if rows.len() > r.n {'),
    ('leading_groups.blood', 'if !leaves_few(mut sample, one_in, r.n, n) {', 'if !leaves_few(mut sample, one_in, r.n, n) && r.n == 0 {'),
    # The files that an INSERT writes into a table with an order are sorted but don't say so, which only those of other engines do.
    ('../engine/sort_elim.blood', 'if !(e.sort_order_id is .Some(sid) && sid > 0 && t.sort_order(sid) is .Some(_)) {', 'if t.sort_order(1) is .None {'),
    ('../engine/sort_elim.blood', '    if e.sort_order_id is .Some(sid) && sid > 0 {\n        if t.sort_order(sid) is .Some(order)', '    if t.sort_order(1) is .Some(_) {\n        if t.sort_order(1) is .Some(order)'),
    ('whole_quantiles.blood', 'if sample.len() < GUESSED_FROM / 16 {', 'if sample.len() == 0 {'),
    ('counted.blood', 'if n < LOOKED_AT * 8 || cx.on_disk(table)', 'if n < LOOKED_AT || cx.on_disk(table)'),
    ('../engine/narrow_windows.blood', 'r.ctx.rows(t).to_f64() >= SMALL && copies * all.wide > 2 * all.made.len() + 2', 'copies * all.wide > 0'),
]

# What makes tables of a few rows go to disk and through it in pieces, with as little memory as MEMORY says: constants of pkg/exec
# besides those of tiny.sh.
SPILLING = [
    ('vector.blood', 'const WHOLE_ROWS: u64 = BATCH', 'const WHOLE_ROWS: u64 = 1'),
    ('spill.blood', 'const CHUNK: u64 = 4096', 'const CHUNK: u64 = 2'),
    # The first two rows are found without a sort, and more by sorting ranges.
    ('sets.blood', 'const MAX_TOP: u64 = 262_144', 'const MAX_TOP: u64 = 2'),
    ('sort_runs.blood', 'const RUN_LEAST: u64 = 64', 'const RUN_LEAST: u64 = 1'),
    # How many rows apart those are that a table's ranges are chosen by.
    ('apart.blood', 'j += 61', 'j += 1'),
    # So few pieces that some have several of three partitions.
    ('spill.blood', 'const EARLY_PIECES: u64 = 16', 'const EARLY_PIECES: u64 = 2'),
    ('apart.blood', 'cx.split(now, calls[i].partition, cx.pieces(bytes), 0)', 'cx.split(now, calls[i].partition, 2, 0)'),
    ('narrow.blood', 'cx.split(table, by, cx.pieces(whole * 2), 0)', 'cx.split(table, by, 2, 0)'),
    ('window.blood', 'const NEIGHBOURS: u64 = 64', 'const NEIGHBOURS: u64 = 1'),
    # Empty dictionaries alone take more than there is, which would rule out another order for written rows.
    ('window.blood', 'cx.held() + cx.size(table) <= cx.disk.memory', 'true'),
    ('window.blood', 'if r.n < SPLIT_ROWS { return .None }', 'if r.n < 2 { return .None }'),
    ('../engine/change.blood', 'most.memory = pool.limit_memory(most.memory)', ''),
]
LIMITS = {'normal': [0], 'tiny': [0], 'steps1': [0], 'steps2': [0], 'steps3': [0], 'eager1': [0], 'eager2': [0], 'spilling': [100, 400]}
# The parts that a build runs with so much memory, where it isn't all of them. The build that spills has the limits of the tiny one too.
# `--part` and `--limits` together ask a build whatever they say.
ONLY = {('normal', 0): [k for k in KINDS if k not in ('sets', 'chains', 'rewrites', 'ways')], ('spilling', 400): [k for k in KINDS if k not in ('chains', 'rewrites', 'ways', 'reals', 'files')], **{(f'steps{n}', 0): ['joins', 'chains'] for n in (1, 2, 3)},
        **{(f'eager{n}', 0): ['rewrites', 'ways', 'nans', 'files', 'bounds', 'shared', 'windows', 'limits', 'sets'] for n in (1, 2)}, ('tiny', 0): ['cases', 'bounds', 'shared', 'joins', 'sets'], ('spilling', 100): ['windows', 'limits', 'writes']}


def build(into, limits):
    import plans
    plans.copy(into, 'engine', HERE / 'small' / 'driver.blood')
    if limits != 'normal':
        small = [x for x in (ROOT / 'tests/sql-compare/tiny.sh').read_text().splitlines() if x.startswith('sed -i')]
        subprocess.run(['sh', '-ec', '\n'.join(small)], cwd=into, check=True)
        f = into / 'pkg/engine/id_texts.blood'
        f.write_text(re.sub(r'(?m)^(priv const LEAST_IDS: f64 = ).*', r'\g<1>0.0', f.read_text()))
        for sizes in [FEW] + ([(steps if limits.startswith('steps') else eager)(int(limits[-1]))] if limits[-1].isdigit() else []):
            for file, values in sizes.items():
                f = into / 'pkg/exec' / f'{file}.blood'
                for name, value in values.items():
                    text, n = re.subn(rf'(?m)^((?:priv |pub )?const {name}: [iuf]64 = |    pub {name}: u64 = )[^,\n]*', rf'\g<1>{value}', f.read_text())
                    if n != 1:
                        sys.exit(f'{file}.blood has no single {name}')
                    f.write_text(text)
    for file, old, new in SPILLING if limits == 'spilling' else ([x for x in BY_KEY[int(limits[-1])] if x is not INNER] + ALWAYS if limits.startswith('eager') else BY_KEY[int(limits[-1])]) if limits[-1].isdigit() else []:
        f = into / 'pkg/exec' / file
        if f.read_text().count(old) != 1:
            sys.exit(f'{file} has no single {old}')
        f.write_text(f.read_text().replace(old, new))
    if limits.startswith('steps') and (new := unnoticed(into)):
        sys.exit('no build makes these sizes small, and STAYS has no reason for it: ' + ', '.join(new))


def unnoticed(tree):
    """The sizes in the files of JOINS that are the same in `tree` as in the engine, and that STAYS doesn't name."""
    known, out = {x for names in STAYS.values() for x in names.split()}, []
    for file in JOINS:
        said, now = ((x / 'pkg/exec' / f'{file}.blood').read_text().splitlines() for x in (ROOT, tree))
        now = set(now)
        out += [f'{file}.blood: {m[1]}' for x in said if (m := re.match(r'(?:priv |pub )?const (\w+): (?:u64|u32|i64|f64) = ', x)) and x in now and m[1] not in known]
    return out


def sizes_left():
    """Prints the numbers in the engine's code that are the same in all builds: encodings, bytes, and limits that small tables stay below."""
    def numbers(f):
        return dict(re.findall(r'(?m)^(?:priv |pub )?const (\w+): (?:u64|u32|i64|f64) = (.*)$', f.read_text()))
    files = {f.relative_to(ROOT): numbers(f) for p in ('exec', 'engine', 'scan') for f in sorted((ROOT / 'pkg' / p).glob('*.blood')) if not f.name.endswith('tests.blood')}
    left = {(f, n) for f, said in files.items() for n in said}
    known = len(left)
    for limits in LIMITS:
        with tempfile.TemporaryDirectory() as tmp:
            build(pathlib.Path(tmp), limits)
            for f, said in files.items():
                now = numbers(pathlib.Path(tmp) / f)
                left -= {(f, n) for n in said if now.get(n) != said[n]}
    for f, said in files.items():
        if names := [f'{n} = {v}' for n, v in said.items() if (f, n) in left]:
            print(f'{f}: {", ".join(names)}')
    print(f'{known} numbers, {known - len(left)} changed by a build, {len(left)} by none')
    return 0


def seeded(tmp, only):
    """Puts each bug of small/breaks.txt into a copy of the engine. Fails if all answers stay right."""
    rows, places = tables()
    made, missed, total = {}, 0, 0
    import plans
    for part in (HERE / 'small' / 'breaks.txt').read_text().split('\n\n'):
        lines = [x for x in part.splitlines() if x and not x.startswith('#')]
        if not lines or only not in lines[0]:
            continue
        place, limits, which, text = lines[0].split(' ', 3)
        old, _, new = '\n'.join(lines[1:]).partition('\n=>')
        if limits not in made:
            made[limits] = tmp / limits
            made[limits].mkdir()
            build(made[limits], limits)
        f = made[limits] / 'pkg' / place
        whole = f.read_text()
        if whole.count(old) != 1:
            sys.exit(f'{place} has {whole.count(old)} places like: {old}')
        asked = queries(which, text)
        answers = lambda: run(plans.compile_driver(made[limits], 'engine'), asked, rows, places, LIMITS[limits][-1])[0]
        f.write_text(whole.replace(old, new.removeprefix('\n')))
        try:
            wrong = [asked[q][2] for q in answers()]
            f.write_text(whole)
        except Stopped as e:
            wrong = [str(e).splitlines()[0]]
            f.write_text(whole)
            # That is the bug's doing only if the engine gets to the end without it.
            answers()
        total += 1
        missed += not wrong
        print(f'{"found" if wrong else "MISSED":8} {place}: {old.strip()[:90]}' + ''.join(f'\n         {x}' for x in wrong[:1]), flush=True)
    print(f'{total - missed} of {total} seeded bugs found')
    return 1 if missed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-k', default='', help='only queries with this text, or seeded bugs with it in their first line')
    ap.add_argument('--part', default='', help=f'only one part: {", ".join(KINDS)}')
    ap.add_argument('--limits', choices=LIMITS, help='only one of the builds, or the one that --driver is')
    ap.add_argument('--driver', help='a driver that is already built')
    ap.add_argument('--most', type=int, default=20, help='how many wrong queries to show')
    ap.add_argument('--every', type=int, default=1, metavar='N', help='only every Nth query, over all tables')
    ap.add_argument('--sizes', action='store_true', help='print the constants of planner, executor and scanner that no build changes')
    ap.add_argument('--breaks', action='store_true', help='check that seeded bugs are found')
    a = ap.parse_args()
    if a.breaks:
        with tempfile.TemporaryDirectory() as tmp:
            return seeded(pathlib.Path(tmp), a.k)
    if a.sizes:
        return sizes_left()
    rows, places = tables()
    bad = 0
    for limits in [a.limits or 'normal'] if a.limits or a.driver else LIMITS:
        with tempfile.TemporaryDirectory() as tmp:
            driver = a.driver
            if not driver:
                import plans
                build(pathlib.Path(tmp), limits)
                driver = plans.compile_driver(pathlib.Path(tmp), 'engine')
            for memory in LIMITS[limits]:
                asked = [q for part in (KINDS if a.part and a.limits else ONLY.get((limits, memory), KINDS)) if a.part in part for q in queries(part, a.k)][::a.every]
                wrong, count = run(driver, asked, rows, places, memory)
                for q, (_, got, want, *over) in sorted(wrong.items(), key=lambda x: len(asked[x[0]][2]))[:a.most]:
                    print(f'{asked[q][2]}\n    over {over}\n    said {got}\n    not  {want}')
                print(f'{limits} limits{f" and {memory} bytes" if memory else ""}: {len(asked)} queries, {count} answers, {len(wrong)} queries wrong or refused', flush=True)
                bad += len(wrong)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
