"""Random queries as trees over the tables of a database: joins of every kind, subqueries, CTEs, groupings, windows, set operations, limits."""
import collections
import copy

from exprs import Col, E, Gen, Lit, SCALARS, any_of, both, compare, extreme, within
from values import KINDS, NESTED, norm

JOINS = ['join', 'join', 'join', 'left join', 'left join', 'right join', 'full join', 'semi join', 'anti join', 'cross join']


class Rel:
    """A table, a CTE or a subquery with an alias. `cols` are its columns as the query sees them, `rows` an estimate."""
    def __init__(self, source, alias, cols, rows): self.source, self.alias, self.cols, self.rows = source, alias, cols, rows

    def sql(self): return f'({self.source.sql()}) {self.alias}' if isinstance(self.source, Q) else f'{self.source} {self.alias}'


class Q:
    def __init__(self, rel):
        self.ctes, self.rel, self.joins, self.where, self.groups, self.sets, self.having = [], rel, [], None, [], '', None
        self.items, self.distinct, self.order, self.limit, self.offset, self.setop = [], '', [], None, 0, None
        self.qualify = None

    def scope(self):
        """The columns that conditions and results may use."""
        out = list(self.rel.cols)
        for kind, rel, _ in self.joins:
            if kind not in ('semi join', 'anti join'): out += rel.cols
        return out

    def source(self):
        s = self.rel.sql()
        for kind, rel, on in self.joins: s += f' {kind} {rel.sql()}' + (f' on {on.sql()}' if on else '')
        return s

    def sql(self, extra=None, items=None):
        """`extra` is one more condition, `items` replaces the results."""
        s = f"with {', '.join(f'{n} as {m}({q.sql()})' for n, m, q in self.ctes)} " if self.ctes else ''
        s += f"select {self.distinct}{items or ', '.join(f'{x.sql()} c{i}' for i, x in enumerate(self.items))} from {self.source()}"
        conditions = [x.sql() for x in (self.where, extra) if x]
        if conditions: s += ' where ' + ' and '.join(conditions)
        if self.groups:
            keys = ', '.join(x.sql() for x in self.groups)
            s += ' group by ' + (f'{self.sets}({keys})' if self.sets else keys)
        if self.having: s += f' having {self.having.sql()}'
        if self.qualify: s += f' qualify {self.qualify.sql()}'
        if self.setop: s += f' {self.setop[0]} {self.setop[1].sql()}'
        if self.order: s += ' order by ' + ', '.join(f'{i + 1}{d}' for i, d in self.order)
        if self.limit is not None: s += f' limit {self.limit}' + (f' offset {self.offset}' if self.offset else '')
        return s


class SubE(E):
    """An expression around a subquery, which stands at {q}."""
    def __init__(self, kind, text, q, args=()): super().__init__(kind, text, args); self.q = q

    def sql(self): return self.text.format(*(a.sql() for a in self.args), q=self.q.sql())

    def with_child(self, i, x): return self.with_query(self.q, self.args[:i] + [x] + self.args[i + 1:])

    def with_query(self, q, args=None): return SubE(self.kind, self.text, q, self.args if args is None else args)


class KnownSub(SubE):
    """A subquery over one table whose rows Python has. `fold` makes the value of what the subquery gives and of `args`."""
    def __init__(self, kind, text, q, args, fold): super().__init__(kind, text, q, args); self.fold = fold

    def with_query(self, q, args=None): return KnownSub(self.kind, self.text, q, self.args if args is None else args, self.fold)

    def eval(self, row):
        got, q = [], self.q
        for x in q.rel.data:
            values = {**row, **{(q.rel.alias, c): v for c, v in x.items()}}
            if q.where is None or q.where.eval(values) is True: got.append(q.items[0].args[0].eval(values) if isinstance(q.items[0], Agg) and q.items[0].args else q.items[0].eval(values) if not isinstance(q.items[0], Agg) else 1)
        return self.fold(got, *(a.eval(row) for a in self.args))


def narrowed(q, more):
    """`q` with one more condition."""
    n = copy.copy(q)
    n.where = E('bool', '({0} and {1})', [q.where, more], both) if q.where else more
    return n


class KnownSubs:
    """Makes subqueries for a Gen whose expressions Python has to evaluate."""
    def __init__(self, m): self.m, self.r = m, m.r

    def inner(self, scope):
        m, fit = self.m, [t for t in self.m.tables if t.data is not None and t.count <= 60]
        if not fit: return None
        t, a = self.r.choice(fit), m.name()
        q = Q(Rel(t.sql, a, [Col(a, n, ty) for n, ty in t.columns], t.count))
        q.rel.data = t.data
        pairs = [(x, y) for x in q.rel.cols for y in scope if x.kind == y.kind]
        conditions = []
        if pairs and m.chance(.5):
            x, y = self.r.choice(pairs)
            conditions.append(E('bool', f"({{0}} {(o := self.r.choice(['=', '=', '=', '<', '<>']))} {{1}})", [x, y], compare(o)))
        if m.chance(.4): conditions.append(Gen(self.r).bool(q.rel.cols + (scope if m.chance(.15) else []), 1))
        for c in conditions: q.where = E('bool', '({0} and {1})', [q.where, c], both) if q.where else c
        return q

    def scalar(self, scope, kind, depth):
        q = self.inner(scope)
        if not q: return Gen(self.r).leaf(scope, kind)
        if kind == 'int' and self.r.random() < .3:
            q.items = [Agg(kind, 'count(*)')]
            return KnownSub(kind, '({q})', q, [], len)
        name = self.r.choice(['min', 'max'])
        if self.r.random() < .3:
            q.items = [Gen(self.r).leaf(q.scope(), kind)]
            pick = extreme(max if name == 'max' else min)
            return KnownSub(kind, f"({{q}} order by 1 {'desc ' if name == 'max' else ''}nulls last limit 1)", q, [], lambda got: pick(*got))
        q.items = [Agg(kind, name + '({0})', [Gen(self.r).leaf(q.scope(), kind)])]
        pick = extreme(max if name == 'max' else min)
        return KnownSub(kind, '({q})', q, [], lambda got: pick(*got))

    def condition(self, scope, depth):
        r, q, k = self.r, self.inner(scope), self.r.randrange(6)
        if not q: return Gen(r).simple(scope)
        if k == 0:
            q.items = [Lit('int', 1)]
            def exists(q, no): return KnownSub('bool', '(not exists ({q}))' if no else 'exists ({q})', q, [], lambda got: bool(got) != no)
            one = exists(q, r.random() < .5)
            if r.random() < .5: return one
            # Two over the same rows, where one asks for more.
            two = [one, exists(narrowed(q, Gen(r).simple(q.scope())), r.random() < .5)]
            return E('bool', '({0} and {1})', r.sample(two, 2), both)
        if k == 1:
            q.items, o = [Agg('int', 'count(*)')], r.choice(['=', '>', '<'])
            return KnownSub('bool', f'(({{q}}) {o} {{0}})', q, [Lit('int', r.choice([0, 1, 2]))], lambda got, n: compare(o)(len(got), n))
        both_have = [c for c in scope if any(c.kind == x.kind for x in q.scope())] or scope
        x = r.choice(both_have)
        q.items = [Gen(r).leaf(q.scope(), x.kind)]
        if k < 5:
            no, most = r.random() < .5, r.choice([0, 0, 1, 2])
            def often(got):
                n = collections.Counter(map(norm, got))
                return [y for y in got if n[norm(y)] > most]
            return KnownSub('bool', f"({{0}} {'not in' if no else 'in'} ({{q}}{f' group by 1 having count(*) > {most}' if most else ''}))", q, [x], lambda got, v: (lambda y: y if not no or y is None else not y)(within(v, *often(got))))
        o, every = r.choice(['=', '<>', '<', '>=']), r.random() < .5
        def fold(got, v):
            out = every
            for y in got: out = (both if every else any_of)(out, compare(o)(v, y))
            return out
        return KnownSub('bool', f"({{0}} {o} {'all' if every else 'any'} ({{q}}))", q, [x], fold)


class Agg(E):
    pass


class Maker:
    """Makes queries over `tables`, objects with name, columns (name and type) and count."""
    def __init__(self, r, tables, budget=60_000):
        self.r, self.tables, self.budget, self.names, self.gen, self.level = r, tables, budget, 0, Gen(r, self), 0

    def chance(self, p): return self.r.random() < p

    def name(self):
        self.names += 1
        return f'r{self.names}'

    def table(self, most):
        fit = [t for t in self.tables if t.count <= most] or [min(self.tables, key=lambda t: t.count)]
        t, a = self.r.choice(fit), self.name()
        return Rel(t.sql, a, [Col(a, n, ty) for n, ty in t.columns], t.count)

    def rel(self, depth, most, ctes=()):
        fit = [c for c in ctes if c[1].rows <= most]
        if fit and self.chance(.5):
            n, c = self.r.choice(fit)
            a = self.name()
            return Rel(n, a, [Col(a, x.name, x.kind) for x in c.cols], c.rows)
        if depth <= 0 or self.chance(.55): return self.table(most)
        q, a = self.query(depth - 1, most, below=True), self.name()
        return Rel(q, a, [Col(a, f'c{i}', x.kind) for i, x in enumerate(q.items)], q.rows)

    def on(self, left, right, depth):
        """A condition for a join: mostly an equality that some rows meet, and sometimes anything."""
        r = self.r
        if self.chance(.12): return self.gen.bool(left + right, 1)
        pairs = [(a, b) for a in left for b in right if a.kind == b.kind or {a.kind, b.kind} <= {'int', 'dbl', 'dec'} and self.chance(.1)]
        if not pairs: return self.gen.bool(left + right, 1)
        def one():
            a, b = r.choice(pairs)
            x = self.gen.of(left, a.kind, 1) if self.chance(.1) else a
            return E('bool', f"({{0}} {r.choice(['=', '=', '=', '=', '=', 'is not distinct from', '<', '>='])} {{1}})", [x, b])
        # Keys past 64 bits go another way through a join, and so does all that is above it.
        wide = [x for x in pairs if getattr(x[0], 'type', '') == getattr(x[1], 'type', '') in ('decimal(38,10)', 'hugeint')]
        if wide and self.chance(.5): return E('bool', '({0} = {1})', r.choice(wide))
        c = one()
        for _ in range(r.choice([0, 0, 0, 1, 1, 2])):
            c = E('bool', f"({{0}} {r.choice(['and', 'and', 'and', 'or'])} {{1}})", [c, one() if self.chance(.5) else self.gen.bool(left + right, 1)])
        return c

    def body(self, depth, most, ctes=(), joins=None):
        q = Q(self.rel(depth, most, ctes))
        q.rows = max(q.rel.rows, 1)
        for _ in range(self.r.choice([0, 0, 1, 1, 1, 2, 3]) if joins is None else joins):
            other = self.rel(depth, max(1, min(most, self.budget // q.rows)), ctes)
            # Even the smallest table may be too much.
            if joins is None and q.rows * other.rows > 5 * self.budget: break
            kind = self.r.choice(JOINS)
            q.joins.append((kind, other, None if kind == 'cross join' else self.on(q.scope(), other.cols, depth)))
            if kind not in ('semi join', 'anti join'): q.rows = q.rows * max(other.rows, 1)
        return q

    def about(self, q):
        """The columns for a filter over `q`: often those of one side of an outer join, which is where a planner asks what NULLs do."""
        sides = [rel.cols for kind, rel, _ in q.joins if kind in ('left join', 'full join')] + ([q.rel.cols] if any(kind in ('right join', 'full join') for kind, _, _ in q.joins) else [])
        return self.r.choice(sides) if sides and self.chance(.5) else q.scope()

    def filter(self, q, depth):
        s = self.about(q)
        if self.chance(.1): return E('bool', f"({{0}} is {self.r.choice(['', '', 'not '])}null)", [self.r.choice(s)])
        plain = [c for c in s if c.kind in ('int', 'dec', 'date', 'ts', 'str', 'tz')]
        if plain and self.chance(.12):
            # What statistics of files, row groups and pages answer: a column, or something that rises with it, among values or in a range.
            c, r = self.r.choice(plain), self.r
            f = r.choice(['{0}'] + {'int': ['({0} + 1)', '(2 - {0})'], 'dec': ['({0} + 1)'], 'date': ["date_trunc('month', {0})::date"], 'ts': ["date_trunc('day', {0})::timestamp"], 'str': ['substr({0}, 1, 2)'], 'tz': ['{0}::date', "date_trunc('day', {0})"]}[c.kind])
            n = r.choice([2, 3, 5])
            # The values go through the same function, so that some rows have them.
            text = ', '.join(f.replace('{0}', f'{{{i + 1}}}') for i in range(n))
            return E('bool', f'({f} in ({text}))' if self.chance(.6) else f"({f} between {f.replace('{0}', '{1}')} and {f.replace('{0}', '{2}')})", [c] + [self.gen.constant(c.kind) for _ in range(n)])
        if self.chance(.12):
            # What makes something of a NULL, and a condition that holds for that.
            c, r = self.r.choice(s), self.r
            v = self.gen.constant('str' if c.kind in NESTED else c.kind)
            ways = ['coalesce({0}, {1})', 'case when {0} is null then {1} else {0} end', 'case when {0} = {1} then {0} else {1} end', 'greatest({0}, {1})', 'least({0}, {1})'] + ["concat({0}, {1})", "concat_ws('', {0}, {1})"] * 2 * (c.kind == 'str')
            if c.kind not in NESTED: return E('bool', f"({r.choice(ways)} {r.choice(['=', '=', '<=', '>=', 'is not distinct from'])} {{1}})", [c, v])
        return self.gen.bool(s, depth)

    def grouped(self, q, a):
        """A condition for HAVING, on aggregates and keys."""
        c = E('bool', f"({{0}} {self.r.choice(['>', '<', '=', '<>', '<='])} {{1}})", [a, self.gen.constant(a.kind)])
        if q.groups and self.chance(.5):
            k = self.r.choice(q.groups)
            d = E('bool', f"({{0}} is {self.r.choice(['', 'not '])}null)", [k]) if self.chance(.3) else E('bool', f"({{0}} {self.r.choice(['=', '<>', '<', '>='])} {{1}})", [k, self.gen.constant(k.kind)])
            c = d if self.chance(.4) else E('bool', f"({{0}} {self.r.choice(['and', 'and', 'or'])} {{1}})", [c, d])
        return c

    def aggregate(self, scope):
        r = self.r
        col = lambda *kinds: self.gen.any(scope, r.choice([0, 0, 1]), kinds)
        plain = [c for c in scope if c.kind == 'dbl' and isinstance(c, Col) and getattr(c, 'type', '') in KINDS]
        small = [c for c in scope if getattr(c, 'type', '') in ('integer', 'smallint', 'tinyint', 'utinyint', 'decimal(9,2)', 'decimal(4,1)')]
        k = r.randrange(15)
        only = f' filter (where {self.gen.bool(scope, 1).sql()})'.replace('{', '{{').replace('}', '}}') if self.chance(.2) else ''
        if k == 0: a = Agg('int', 'count(*)' + only)
        elif k < 3: a = Agg('int', 'count({0})' + only, [col(*SCALARS)])
        elif k < 5: a = Agg('int', 'count(distinct {0})' + only, [col(*SCALARS)])
        elif k < 9:
            x = col(*SCALARS)
            a = Agg(x.kind, r.choice(['min', 'max']) + '({0})' + only, [x])
        elif k < 11 and self.chance(.6): a = Agg('int', 'sum({0})' + only, [col('int')])
        elif k < 11: a = self.lengths(scope, only)
        elif k == 11 and plain: a = Agg('dbl', 'sum({0})' + only, [r.choice(plain)])
        elif k == 12 and small: a = Agg('dbl', 'avg({0})' + only, [r.choice(small)])
        elif self.chance(.3):
            x = col('int', 'dbl', 'dec', 'date', 'ts', 'tz')
            a = Agg(x.kind, f'quantile_disc({{0}}, {r.choice([0, .1, .25, .5, .9, 1])})' + only, [x]) if self.chance(.6) or x.kind not in ('int', 'dbl') else Agg('dbl', 'median({0})' + only, [x])
        elif self.chance(.5): a = Agg('bool', r.choice(['bool_and', 'bool_or']) + '({0})' + only, [self.gen.bool(scope, 1)])
        else:
            x = col('str')
            # A text alone is refused as an order, as in DuckDB.
            if not any(isinstance(y, Col) for y in walk(x)): return Agg('str', 'max({0})' + only, [x])
            a = Agg('str', "string_agg({0}, ',' order by {0})" + only, [x])
        return a

    def lengths(self, scope, only=''): return Agg('int', f"{self.r.choice(['sum', 'sum', 'max', 'min'])}({self.r.choice(['length', 'strlen'])}({{0}})){only}", [self.gen.any(scope, self.r.choice([0, 0, 1]), ('str',))])

    def keyed(self):
        """A grouping or DISTINCT by one to three columns."""
        q = self.body(0, 10**9, joins=self.r.choice([0, 0, 1, 1]))
        keys = self.r.sample(q.scope(), min(len(q.scope()), self.r.choice([1, 2, 2, 3])))
        # Numbers without gaps, which groups are kept by in an array.
        if len(keys) == 1 and self.chance(.7): keys = [self.r.choice([c for c in q.scope() if c.kind == 'int'])]
        if self.chance(.25):
            # One of them twice, under two names.
            below, a = self.body(0, 10**9, joins=0), self.name()
            below.items = self.r.sample(below.scope(), min(len(below.scope()), self.r.choice([1, 2])))
            below.items.append(below.items[0])
            # A projection alone would be seen through.
            if self.chance(.7): below.setop = 'union all', copy.copy(below)
            q = Q(Rel(below, a, [Col(a, f'c{i}', x.kind) for i, x in enumerate(below.items)], 2 * below.rows))
            q.rows, keys = 2 * below.rows, self.r.sample(q.scope(), len(q.scope()))
        if self.chance(.3): q.items, q.distinct = keys, 'distinct '
        else: q.groups, q.items = keys, keys + [self.aggregate(q.scope()) for _ in range(self.r.choice([0, 0, 1]))]
        if self.chance(.3): q.where = self.filter(q, 1)
        elif self.chance(.5):
            # One that most rows pass.
            c = self.r.choice(q.scope())
            q.where = E('bool', '({0} is distinct from {1})', [c, self.gen.constant(c.kind)])
            if self.chance(.5): q.where = E('bool', '({0} <> {1})', q.where.args)
        return q

    def first_groups(self):
        """A grouping of a join with many rows, mostly by a number or a time first: a join may drop the rows of groups past a LIMIT."""
        q = self.body(0, 10**9, joins=0)
        other = self.table(max(1, self.budget // q.rows))
        on = self.on(q.scope(), other.cols, 0) if self.chance(.5) else None
        q.joins, q.rows = [('join' if on else 'cross join', other, on)], q.rows * max(other.rows, 1)
        scope = q.scope()
        q.groups = [self.r.choice([c for c in scope if c.kind in ('int', 'date', 'ts', 'str')])] + self.r.sample(scope, self.r.choice([0, 0, 1]))
        q.items = q.groups + [Agg('int', 'count(*)'), self.aggregate(scope)]
        return q

    def beside(self, q):
        """Makes `q` a UNION ALL of two or three groupings of its table, which one scan can serve."""
        r, scope, all = self.r, q.scope(), [q]
        for _ in range(r.choice([1, 1, 2])): all.append(copy.copy(q))
        # Its CTEs, if any, are in scope for all of them.
        for x in all[1:]: x.ctes = []
        for i, x in enumerate(all):
            # Mostly the same rows.
            if i and self.chance(.2): x.where = self.filter(x, 1)
            k = E('str', '({0}::varchar)', [r.choice(scope)])
            if self.chance(.3): x.items, x.distinct = [k, E('int', '({0} is null)::int', [r.choice(scope)])], 'distinct '
            else:
                few = [lambda: Agg('int', 'count(*)'), lambda: Agg('int', 'count({0})', [r.choice(scope)]), lambda: Agg('int', 'count(distinct {0})', [r.choice(scope)]), lambda: self.lengths(scope)]
                x.groups = [k] if self.chance(.8) else []
                x.items = (x.groups or [self.gen.constant('str')]) + [r.choice(few)()]
            if i: all[i - 1].setop = 'union all', x
        q.rows = sum(x.rows for x in all)

    def told_apart(self, q):
        """Makes `q` a UNION ALL of joins that deliver nothing but which of them a row is from."""
        all = [q]
        for _ in range(self.r.choice([1, 2])):
            x = self.body(self.r.choice([0, 1, 1]), 3000, joins=self.r.choice([1, 1, 2]))
            if self.chance(.3): x.where = self.filter(x, 1)
            all.append(x)
        for i, x in enumerate(all):
            x.items = [Lit('int', i)]
            if i: all[i - 1].setop = 'union all', x
        q.rows = sum(x.rows for x in all)

    def window(self, scope):
        r = self.r
        by = [self.gen.leaf(scope, self.kind(scope)) for _ in range(r.choice([0, 1, 1, 2]))]
        # All columns in the order: rows that still tie are equal, so that no order between them can be seen.
        order = ', '.join(f"{c.sql()} {r.choice(['', 'desc'])} nulls {r.choice(['first', 'last'])}" for c in r.sample(scope, len(scope)))
        part = f"partition by {', '.join(x.sql() for x in by)} " if by else ''
        k = r.randrange(6)
        nums = [c for c in scope if c.kind == 'int'] or [Lit('int', 1)]
        some = r.choice(scope)
        if k == 0: kind, s = 'int', f'row_number() over ({part}order by {order})'
        elif k == 1: kind, s = 'int', f"{r.choice(['rank', 'dense_rank'])}() over ({part}order by {some.sql()})"
        elif k == 2: kind, s = 'int', f"sum({r.choice(nums).sql()}::hugeint) over ({part}order by {order} rows between {r.choice(['unbounded', '1', '3'])} preceding and {r.choice(['current row', '1 following', '1 preceding'])})"
        elif k == 3: kind, s = some.kind, f"{r.choice(['lag', 'lead', 'first_value', 'last_value'])}({some.sql()}) over ({part}order by {order})"
        elif k == 4: kind, s = 'int', f"count({some.sql()}) over ({part})"
        else: kind, s = some.kind, f"{r.choice(['min', 'max'])}({some.sql()}) over ({part}{r.choice(['', f'order by {some.sql()}'])})"
        return E(kind, s.replace('{', '{{').replace('}', '}}'))

    def kind(self, scope):
        return self.r.choice([c.kind for c in scope])

    def items(self, scope, n, depth): return [self.gen.any(scope, self.r.choice([0, 0, 0, depth])) for _ in range(n)]

    def query(self, depth, most=10**9, kinds=None, below=False):
        """`kinds` fixes how many columns there are and of what kinds, for set operations. One `below` another is cut more often: little may be moved into it then."""
        r, ctes, defs = self.r, [], []
        if depth > 0 and not kinds and self.chance(.15):
            c, n = self.query(depth - 1, most), self.name()
            defs.append((n, r.choice(['', '', 'materialized ']), c))
            ctes.append((n, Rel(n, n, [Col(n, f'c{i}', x.kind) for i, x in enumerate(c.items)], c.rows)))
        q = self.body(depth, most, ctes)
        q.ctes = defs
        scope = q.scope()
        if self.chance(.55): q.where = self.filter(q, r.choice([1, 1, 2, 3]))
        shape = r.randrange(10) if not kinds else 9
        if shape < 4:
            q.groups = self.items(scope, r.choice([0, 1, 1, 1, 2, 3]), 1)
            # A constant as a key would be the place of a column.
            q.groups = [g for g in q.groups if any(isinstance(x, Col) for x in walk(g))]
            if q.groups and self.chance(.12): q.sets = r.choice(['rollup', 'cube'])
            q.items = q.groups + [self.aggregate(scope) for _ in range(r.choice([0, 1, 1, 2, 3]) if q.groups else r.choice([1, 2, 3]))]
            if self.chance(.25): q.having = self.grouped(q, self.aggregate(scope))
            if not q.groups: q.rows = 1
        elif shape == 4:
            q.items = self.items(scope, r.choice([1, 2]), 1) + [self.window(scope) for _ in range(r.choice([1, 1, 2]))]
            if self.chance(.35):
                w = q.items[-1]
                q.qualify = E('bool', f"({{0}} {r.choice(['=', '<=', '>', '<'])} {{1}})", [w, self.gen.constant(w.kind) if w.kind != 'int' else Lit('int', r.choice([1, 1, 2, 5]))])
        elif shape == 5: q.items, q.distinct = self.items(scope, r.choice([1, 1, 2, 3]), 1), 'distinct '
        elif shape == 6 and self.chance(.3): self.beside(q)
        elif shape == 6 and self.chance(.2): self.told_apart(q)
        elif shape == 6 and depth > 0:
            q.items = [self.gen.constant(self.kind(scope)) for _ in range(r.choice([1, 2]))] if self.chance(.2) else self.items(scope, r.choice([1, 2]), 1)
            q.setop = r.choice(['union', 'union all', 'union all', 'intersect', 'except', 'intersect all', 'except all']), self.query(0, most, [x.kind for x in q.items])
            q.rows += q.setop[1].rows
        # Branches of a UNION ALL often tell where a row is from, and nothing else.
        elif kinds and self.chance(.3): q.items = [self.gen.constant(k) for k in kinds]
        else: q.items = [self.gen.of(scope, k, r.choice([0, 1])) for k in kinds] if kinds else self.items(scope, r.choice([1, 2, 3, 4]), 2)
        # One column under two names.
        if shape >= 5 and not kinds and not q.setop and self.chance(.1): q.items = q.items + [r.choice(q.items)]
        if kinds and self.chance(.3):
            q.setop = 'union all', self.query(0, most, kinds)
            q.rows += q.setop[1].rows
        if not kinds and self.chance(.35 if below else .2):
            places = list(range(len(q.items)))
            r.shuffle(places)
            q.order = [(i, f"{r.choice(['', ' desc'])} nulls {r.choice(['first', 'last'])}") for i in places]
            if self.chance(.8): q.limit, q.offset = r.choice([0, 1, 1, 3, 10, 100]), r.choice([0, 0, 0, 1, 5])
            if q.limit is not None: q.rows = min(q.rows, q.limit)
        return q

    # What Gen asks for.

    def inner(self, scope, most=3000):
        q = self.body(0, min(most, 3000), joins=self.r.choice([0, 0, 0, 1]))
        pairs = [(a, b) for a in q.scope() for b in scope if a.kind == b.kind]
        conditions = []
        for a, b in self.r.sample(pairs, min(len(pairs), self.r.choice([0, 1, 1, 1, 2]))):
            conditions.append(E('bool', f"({{0}} {self.r.choice(['=', '=', '=', '=', 'is not distinct from', '<', '<>'])} {{1}})", [a, b]))
        # Now and then a subquery in the subquery, which may read the columns of both.
        plain, self.level = Gen(self.r, self if not self.level and self.chance(.15) else None), self.level + 1
        if self.chance(.5): conditions.append(plain.bool(q.scope() + (scope if self.chance(.15) else []), 1))
        self.level -= 1
        for c in conditions: q.where = E('bool', '({0} and {1})', [q.where, c]) if q.where else c
        return q

    def scalar(self, scope, kind, depth):
        q = self.inner(scope)
        x = Gen(self.r).leaf(q.scope(), kind)
        if kind == 'int' and self.chance(.25):
            q.items = [Agg(kind, 'count(*)')]
            return SubE(kind, '({q})', q)
        if self.chance(.25):
            q.items = [x]
            return SubE(kind, f"({{q}} order by 1 {self.r.choice(['', 'desc '])}nulls {self.r.choice(['first', 'last'])} limit 1)", q)
        q.items = [Agg(kind, self.r.choice(['min', 'max']) + '({0})', [x])]
        return SubE(kind, '({q})', q)

    def condition(self, scope, depth):
        r, q, plain = self.r, self.inner(scope), Gen(self.r)
        k = r.randrange(4)
        if k == 0:
            q.items = [Lit('int', 1)]
            def exists(q): return SubE('bool', r.choice(['exists ({q})', '(not exists ({q}))']), q)
            if self.chance(.5): return exists(q)
            # Two over the same rows, where one asks for more.
            return E('bool', '({0} and {1})', r.sample([exists(q), exists(narrowed(q, plain.simple(q.scope())))], 2))
        if k == 3:
            q.items = [Agg('int', 'count(*)')]
            return SubE('bool', f"(({{q}}) {r.choice(['=', '>', '<'])} {{0}})", q, [Lit('int', r.choice([0, 1, 2]))])
        kind = self.kind(scope) if self.chance(.9) else 'int'
        q.items = [plain.leaf(q.scope(), kind)]
        x = plain.of(scope, kind, r.choice([0, 0, 1]))
        if k == 1: return SubE('bool', f"({{0}} {r.choice(['in', 'not in'])} ({{q}}{r.choice(['', '', '', ' group by 1 having count(*) > 1'])}))", q, [x])
        return SubE('bool', f"({{0}} {r.choice(['=', '<>', '<', '>='])} {r.choice(['any', 'all'])} ({{q}}))", q, [x])


def walk(e):
    yield e
    for a in e.args: yield from walk(a)


def smaller(e, top=True):
    """Expressions that are a step simpler than `e`."""
    for a in e.args:
        if a.kind == e.kind: yield a
    if isinstance(e, SubE):
        for q in smaller_query(e.q, fixed=True): yield e.with_query(q)
    if not isinstance(e, (Lit, Agg)) and e.kind in ('int', 'str', 'bool', 'dbl'):
        for v in {'int': [1], 'str': ['a'], 'bool': [True, False, None], 'dbl': [1.0]}[e.kind]: yield Lit(e.kind, v, 'boolean' if v is None else None)
    for i, a in enumerate(e.args):
        for x in smaller(a, False): yield e.with_child(i, x)


def smaller_query(q, fixed=False):
    """Queries a step simpler than `q`. `fixed` keeps the number and kinds of the columns."""
    def but(**changes):
        n = copy.copy(q)
        for k, v in changes.items(): setattr(n, k, v)
        return n
    for name, empty in (('setop', None), ('where', None), ('having', None), ('qualify', None), ('distinct', ''), ('sets', ''), ('limit', None), ('order', [])):
        if getattr(q, name) and not (name == 'order' and q.limit is not None): yield but(**{name: empty})
    if q.offset: yield but(offset=0)
    if q.ctes: yield but(ctes=[])
    for i in range(len(q.joins)): yield but(joins=q.joins[:i] + q.joins[i + 1:])
    for i, (k, rel, on) in enumerate(q.joins):
        if k not in ('join', 'cross join', 'semi join', 'anti join'): yield but(joins=q.joins[:i] + [('join', rel, on)] + q.joins[i + 1:])
        if on:
            for x in smaller(on): yield but(joins=q.joins[:i] + [(k, rel, x)] + q.joins[i + 1:])
        if isinstance(rel.source, Q):
            for x in smaller_query(rel.source, True): yield but(joins=q.joins[:i] + [(k, Rel(x, rel.alias, rel.cols, 0), on)] + q.joins[i + 1:])
    if isinstance(q.rel.source, Q):
        for x in smaller_query(q.rel.source, True): yield but(rel=Rel(x, q.rel.alias, q.rel.cols, 0))
    if not fixed and not q.setop and not q.order and len(q.items) > 1:
        for i, x in enumerate(q.items): yield but(items=q.items[:i] + q.items[i + 1:], groups=[g for g in q.groups if g is not x])
    for name in ('where', 'having', 'qualify'):
        if e := getattr(q, name):
            for x in smaller(e): yield but(**{name: x})
    for i, x in enumerate(q.items):
        for y in smaller(x):
            if y.kind == x.kind and not (x in q.groups and isinstance(y, Lit)): yield but(items=q.items[:i] + [y] + q.items[i + 1:], groups=[y if g is x else g for g in q.groups])
    for i, (n, m, c) in enumerate(q.ctes):
        for x in smaller_query(c, True): yield but(ctes=q.ctes[:i] + [(n, m, x)] + q.ctes[i + 1:])
    if q.setop:
        for x in smaller_query(q.setop[1], True): yield but(setop=(q.setop[0], x))
