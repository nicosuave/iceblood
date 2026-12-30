"""check.py BIN SEED DATABASES [TINY]: SQLancer's oracles on random databases and queries, which need no other engine. See README.md.

QUERIES=150 sets how many queries a database gets, JOBS=3 how many databases run at once, ONLY=tlp,pqs picks oracles, SHOW=1 prints every query, SHRINK=0 leaves findings as they are.
CAMPAIGN=random or guided enables profiles. ORACLE_REPORT and REPLAY take JSON paths. CPU_SECONDS caps CPU time per database on Linux.
AT=17 runs one database. TINY is a build of ../sql-compare/tiny.sh, which takes the ways of large tables."""
import collections
import concurrent.futures
import copy
import json
import math
import multiprocessing
import os
from pathlib import Path
import random
import re
import shutil
import sys
import tempfile
import time
import zoneinfo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from comparison import Wrong, bag, same, same_types
from engines import Broken, Refused, Session, shortcuts
from exprs import Col, CantEvaluate, E, Gen, Lit, compare
from feedback import Feedback, cpu_used
from queries import KnownSubs, Maker, Q, Rel, smaller, smaller_query, walk
from tables import Database
from targeted import TARGETED
from values import KINDS, ZONES, norm, row


def is_true(p): return E('bool', '({0} is true)', [p])
def is_not(p): return E('bool', '(not {0})', [p])
def is_null(p): return E('bool', '({0} is null)', [p])


# Each oracle has `make`, which draws a case from a Maker, and `check(case, run)`, which raises Wrong. `run(sql, i)` asks session i. A case is a list of queries, expressions and plain values.

class TLP:
    """Ternary logic partitioning: the rows where p is true, false and null make up all rows."""
    @staticmethod
    def make(m):
        q = m.body(m.r.choice([0, 0, 1]), 10**9)
        if m.chance(.2): q.where = m.gen.bool(q.scope(), 1)
        q.items = m.items(q.scope(), m.r.choice([1, 2, 3]), 1)
        kind = m.r.choice(['where', 'where', 'where', 'distinct', 'groups', 'total'])
        if kind in ('groups', 'total'):
            aggs = [('count(c1)', 'sum(a0)::bigint'), ('min(c1)', 'min(a1)'), ('max(c1)', 'max(a2)'), ('count(*)', 'sum(a3)::bigint')]
            if len(q.items) == 1: q.items = q.items * 2
            return [q, m.filter(q, m.r.choice([1, 2, 3])), kind, aggs]
        return [q, m.filter(q, m.r.choice([1, 2, 3])), kind, None]

    @staticmethod
    def check(case, run):
        q, p, kind, aggs = case
        parts = [q.sql(x) for x in (p, is_not(p), is_null(p))]
        if kind == 'where':
            a, b = bag(run(q.sql())), sum((bag(run(x)) for x in parts), collections.Counter())
            same('TLP where', a, b, q.sql(), '\nunion all '.join(parts))
        elif kind == 'distinct':
            x, y = f'select distinct * from ({q.sql()}) q', '\nunion '.join(parts)
            same('TLP distinct', bag(run(x)), bag(run(y)), x, y)
        elif len(q.items) > 1:
            by = kind == 'groups'
            inner = lambda s: f"select {'c0 k, ' if by else ''}{', '.join(f'{a} a{i}' for i, (a, _) in enumerate(aggs))} from ({s}) q{' group by c0' if by else ''}"
            x = inner(q.sql())
            y = f"select {'k, ' if by else ''}{', '.join(b for _, b in aggs)} from (" + '\nunion all '.join(inner(s) for s in parts) + f"){' group by k' if by else ''}"
            same('TLP ' + kind, bag(run(x)), bag(run(y)), x, y)


class Having:
    """The groups where a condition on aggregates is true, false and null make up all groups."""
    @staticmethod
    def make(m):
        q = m.body(m.r.choice([0, 0, 1]), 10**9)
        s = q.scope()
        q.groups = [x for x in m.items(s, m.r.choice([1, 1, 2]), 1) if any(isinstance(y, Col) for y in walk(x))]
        if not q.groups: return None
        if m.chance(.4): q.where = m.gen.bool(s, 1)
        a = [m.aggregate(s) for _ in range(m.r.choice([1, 2]))]
        q.items = q.groups + a
        if m.chance(.3): q.sets = m.r.choice(['rollup', 'cube'])
        c = m.grouped(q, a[0])
        if len(a) > 1: c = E('bool', f"({{0}} {m.r.choice(['and', 'or'])} {{1}})", [c, E('bool', '({0} >= {1})', [a[1], m.gen.constant(a[1].kind)])])
        return [q, c]

    @staticmethod
    def check(case, run):
        q, c = case
        if not q.groups: return
        def having(x):
            n = copy.copy(q)
            n.having = x
            return n.sql()
        parts = [having(x) for x in (c, is_not(c), is_null(c))]
        same('TLP having', bag(run(q.sql())), sum((bag(run(x)) for x in parts), collections.Counter()), q.sql(), '\nunion all '.join(parts))


class NoREC:
    """Non-optimizing reference: the rows that pass a filter are those for which it is true when it is a result. Counted, or compared."""
    @staticmethod
    def make(m):
        if m.chance(.4):
            # Right above a whole query, since a filter moves down through windows, groups, set operations and limits.
            inner, a = m.query(m.r.choice([0, 0, 1]), below=True), m.name()
            cols = [Col(a, f'c{i}', x.kind) for i, x in enumerate(inner.items)]
            q = Q(Rel(inner, a, cols, inner.rows))
            q.items = list(cols)
            return [q, m.filter(q, m.r.choice([1, 1, 2])), 'rows']
        q = m.body(m.r.choice([0, 0, 1]), 10**9)
        q.items = m.items(q.scope(), m.r.choice([1, 2]), 1)
        return [q, m.filter(q, m.r.choice([1, 2, 3])), m.r.choice(['rows', 'count'])]

    @staticmethod
    def check(case, run):
        q, p, how = case
        if how == 'rows':
            n = copy.copy(q)
            n.items = q.items + [p]
            x, y = q.sql(p), n.sql()
            return same('NoREC rows', bag(run(x)), bag(v[:-1] for v in run(y) if v[-1] is True), x, y)
        x, y = q.sql(p, 'count(*)'), q.sql(None, f'{p.sql()} c0')
        a, b = run(x)[0][0], sum(v is True for v, in run(y))
        if a != b: raise Wrong(f'NoREC: {a} rows pass, but the condition is true for {b}\n-- first\n{x}\n-- second\n{y}')


class PQS:
    """Pivoted query synthesis: Python evaluates the condition and the results on rows that it knows: on all of one table, or on a pivot row of a join."""
    @staticmethod
    def make(m):
        known = [t for t in m.tables if t.data]
        if not known: return None
        g, rels = Gen(m.r, KnownSubs(m)), []
        for t in [m.r.choice(known) for _ in range(m.r.choice([1, 1, 1, 2]))]: rels.append((t, (a := m.name()), [Col(a, n, ty) for n, ty in t.columns]))
        q = Q(Rel(rels[0][0].sql, rels[0][1], rels[0][2], 0))
        q.joins = [(m.r.choice(['join', 'left join', 'full join']), Rel(t.sql, a, c, 0), g.bool(rels[0][2] + c, 1)) for t, a, c in rels[1:]]
        q.items = [g.any(q.scope(), m.r.choice([0, 1, 2])) for _ in range(m.r.choice([1, 2, 3]))]
        pivots = [m.r.choice(t.data) for t, _, _ in rels] if len(rels) > 1 else None
        return [q, g.bool(q.scope(), m.r.choice([1, 2, 3])), [(t, a) for t, a, _ in rels], pivots]

    @staticmethod
    def check(case, run):
        q, p, rels, pivots = case
        # The seldom operations without an evaluation here, and those that fail, end the case.
        def evaluate(x, values):
            try: return x.eval(values)
            except (ArithmeticError, ValueError, OverflowError) as e: raise CantEvaluate(str(e)) from e
        if pivots is None:
            t, a = rels[0]
            rows = [{(a, c): v for c, v in x.items()} for x in t.data[:400]]
            if len(rows) < len(t.data): return
            want = bag([evaluate(x, r) for x in q.items] for r in rows if evaluate(p, r) is True)
            same('PQS, engine and Python', bag(run(q.sql(p))), want, q.sql(p), f'Python, over {t.name}')
            return
        if len(q.joins) != 1: return
        values = {(a, c): v for (_, a), x in zip(rels, pivots) for c, v in x.items()}
        def rectified(x):
            v = evaluate(x, values)
            return is_true(x) if v is True else is_null(x) if v is None else is_not(x)
        n = copy.copy(q)
        kind, rel, on = q.joins[0]
        n.joins = [(kind, rel, rectified(on))]
        want = row([evaluate(x, values) for x in q.items])
        if want not in bag(run(s := n.sql(rectified(p)))): raise Wrong(f'PQS: the row {want} of pivots {pivots} is missing\n-- first\n{s}')


class Plans:
    """Differential query plans: the same answer without shortcuts, with little memory, with other numbers of workers, and from a build with small limits."""
    @staticmethod
    def make(m):
        q = m.keyed() if m.chance(.2) else m.query(m.r.choice([0, 1, 1, 2]))
        return [q, sorted(m.r.sample(range(1, SESSIONS), min(3, SESSIONS - 1)))]

    @staticmethod
    def check(case, run):
        q, others = case
        s = q.sql()
        a = run(s)
        ordered = [tuple(norm(x[i]) for i, _ in q.order) for x in a] if q.order else None
        for i in others:
            b = run(s, i)
            same(f'Plans, sessions 0 and {i}', bag(a), bag(b), s, f'in session {i}')
            if q.order and ordered != [tuple(norm(x[j]) for j, _ in q.order) for x in b]: raise Wrong(f'Plans, sessions 0 and {i}: another order\n-- first\n{s}')


class Slices:
    """ORDER BY .. LIMIT gives a stretch of what ORDER BY alone gives."""
    @staticmethod
    def make(m):
        # Groups in the order of a key: their number is known before their rows are.
        q, by_key = (m.first_groups() if m.chance(.7) else m.keyed(), True) if m.chance(.4) else (m.query(m.r.choice([0, 1])), False)
        places = m.r.sample(range(len(q.items)), len(q.items))
        if by_key: places.sort(key=bool)
        q.order = [(i, f"{m.r.choice(['', ' desc'])} nulls {m.r.choice(['first', 'last'])}") for i in places]
        q.limit, q.offset = m.r.choice([1, 2, 5, 20, 1000]), m.r.choice([0, 0, 1, 4, 50])
        return [q]

    @staticmethod
    def check(case, run):
        q, = case
        if q.limit is None: return
        n = copy.copy(q)
        n.limit, n.offset = None, 0
        a, b = [row(x) for x in run(q.sql())], [row(x) for x in run(n.sql())]
        if a != b[q.offset:q.offset + q.limit]: raise Wrong(f'Slices: {a[:3]} but should be {b[q.offset:q.offset + q.limit][:3]}\n-- first\n{q.sql()}\n-- second\n{n.sql()}')


class Joins:
    """An outer join is the inner join and the rows without a match, with NULLs. A semi join and an anti join make up the left side."""
    @staticmethod
    def make(m):
        q = m.body(m.r.choice([0, 1]), 3000, joins=1)
        kind, rel, on = q.joins[0]
        on = on or m.on(q.rel.cols, rel.cols, 0)
        q.joins = [('join', rel, on)]
        if m.chance(.4): q.where = m.gen.bool(q.rel.cols, 1)
        q.items = m.r.sample(q.rel.cols, min(2, len(q.rel.cols))) + m.r.sample(rel.cols, min(2, len(rel.cols)))
        return [q]

    @staticmethod
    def check(case, run):
        q, = case
        if len(q.joins) != 1 or not q.joins[0][2]: return
        kind, rel, on = q.joins[0]
        def but(k, items=None):
            n = copy.copy(q)
            n.joins, n.items = [(k, rel, on)] if k else [], items or q.items
            return n.sql()
        left = [x for x in q.items if x in q.rel.cols]
        if not left: return
        nulls = [x if x in left else Lit(x.kind, None) for x in q.items]
        inner, outer, anti = but('join'), but('left join'), but('anti join', nulls)
        same('Joins, left', bag(run(outer)), bag(run(inner)) + bag(run(anti)), outer, f'{inner}\nunion all {anti}')
        alone, semi, anti = but(None, left), but('semi join', left), but('anti join', left)
        same('Joins, semi and anti', bag(run(alone)), bag(run(semi)) + bag(run(anti)), alone, f'{semi}\nunion all {anti}')


class UnionJoins:
    """When a branch delivers only a constant, the join still decides its multiplicity."""
    @staticmethod
    def make(m):
        known = [t for t in m.tables if t.data]
        anchors = [t for t in known if len(t.data) >= 3]
        if not anchors: return None
        a = m.r.choice(anchors)
        b, c = m.r.choices(known, k=2)
        return [a, b, c, m.r.randrange(2, 12), m.r.choice(b.data)['id']]

    @staticmethod
    def check(case, run):
        a, b, c, modulus, bound = case
        sql = (f'select 1 k from (select id % {modulus} x, count(*) n from {a.sql} group by 1) g join {a.sql} a on g.x = a.id '
               f'union all select 2 from {a.sql} a join {b.sql} b on a.id = b.id where b.id <= {bound} '
               f'union all select 3 from {a.sql} a join {c.sql} c on a.id = c.id')
        # Generated id columns are unique, even after updates and deletes.
        ids = {x['id'] for x in a.data}
        matches = [ids & {i % modulus for i in ids}, ids & {x['id'] for x in b.data if x['id'] <= bound},
                   ids & {x['id'] for x in c.data}]
        want = bag((k,) for k, group in enumerate(matches, 1) for _ in group)
        same('UNION ALL join branches', bag(run(sql)), want, sql, 'Python, by branch')


class Rewritten:
    """Equivalent expressions: a filter and results give the same when they are written in a roundabout way that no rule undoes."""
    @staticmethod
    def make(m):
        q = m.body(m.r.choice([0, 1]), 10**9)
        s = q.scope()
        q.where = m.filter(q, m.r.choice([1, 2]))
        q.items = m.items(s, m.r.choice([1, 2, 3]), 2)
        return [q, m.gen.bool(s, 1), m.r.randrange(4)]

    @staticmethod
    def check(case, run):
        q, c, how = case
        if not q.where: return
        def other(x):
            if how == 0: return E(x.kind, 'case when {1} then {0} else {0} end', [x, c])
            if x.kind == 'bool' and how == 1: return E('bool', '({0} and ({1} or not {1} or {1} is null))', [x, c])
            if x.kind == 'bool' and how == 2: return E('bool', '({0} or ({1} and not {1} and {1} is not null))', [x, c])
            return E(x.kind, 'coalesce({0}, {0})', [x])
        n = copy.copy(q)
        n.where, n.items = other(q.where), [other(x) for x in q.items]
        same('Rewritten', bag(run(q.sql())), bag(run(n.sql())), q.sql(), n.sql())


class Windows:
    """A filter on the partition key gives the same before and after a window. One on any column gives the rows of the whole for which it is true, also above windows with several partitions."""
    @staticmethod
    def make(m):
        q = m.body(0, 10**9)
        s = q.scope()
        k = m.r.choice(s)
        order = ', '.join(f'{c.sql()} nulls first' for c in m.r.sample(s, len(s)))
        x = m.r.choice(s)
        over = f'(partition by {k.sql()} order by {order})'
        q.items = [k, m.r.choice(s), E('int', f'row_number() over {over}'), m.r.choice([E(x.kind, f'lag({x.sql()}) over {over}'), E('int', f'count({x.sql()}) over (partition by {k.sql()})'), E(x.kind, f'max({x.sql()}) over {over}')])]
        if m.chance(.5):
            j = m.r.choice(s)
            q.items[1:2] = [j, m.r.choice(s), E('int', m.r.choice([f'count(*) over (partition by {j.sql()})', f'count({x.sql()}) over (partition by {j.sql()}, {k.sql()})', f'row_number() over (partition by {j.sql()} order by {order})']))]
            cols = [Col('w', f'c{i}', y.kind) for i, y in enumerate(q.items)]
            if m.chance(.4): return [q, None, Gen(m.r).bool(cols, m.r.choice([0, 1, 1])), True]
            return [q, None, m.gen.bool(cols[:m.r.choice([2, 2, 3])], m.r.choice([0, 0, 1])), False]
        a = Col('w', 'c0', k.kind)
        return [q, k, Gen(m.r).simple([a]), False]

    @staticmethod
    def check(case, run):
        q, k, p, qualify = case
        def moved(e, to): return to(e) if isinstance(e, Col) else e if isinstance(e, Lit) else E(e.kind, e.text, [moved(a, to) for a in e.args], e.fn)
        if k is None:
            if len(q.items) < 5: return
            if qualify:
                n, y = copy.copy(q), f'select * exclude (p) from (select *, {p.sql()} p from ({q.sql()}) w) where p'
                n.qualify = moved(p, lambda c: q.items[int(c.name[1:])])
                return same('Windows, QUALIFY', bag(run(n.sql())), bag(run(y)), n.sql(), y)
            x, y = f'select * from ({q.sql()}) w where {p.sql()}', f'select *, {p.sql()} from ({q.sql()}) w'
            return same('Windows, several', bag(run(x)), bag(v[:-1] for v in run(y) if v[-1] is True), x, y)
        if not q.items or q.items[0] is not k: return
        x = f'select * from ({q.sql()}) w where {p.sql()}'
        y = q.sql(moved(p, lambda _: k))
        same('Windows', bag(run(x)), bag(run(y)), x, y)


class Repeats:
    """DISTINCT and GROUP BY give what Python makes of the rows below them."""
    @staticmethod
    def make(m):
        # Of the keys of a grouping some repeat, and all of them together don't.
        inner, a = m.keyed() if m.chance(.5) else m.query(m.r.choice([0, 0, 1]), below=True), m.name()
        cols = [Col(a, f'c{i}', x.kind) for i, x in enumerate(inner.items)]
        q = Q(Rel(inner, a, cols, inner.rows))
        q.items = m.r.sample(cols, m.r.randrange(1, len(cols) + 1))
        return [q, m.r.choice(['distinct', 'groups'])]

    @staticmethod
    def check(case, run):
        q, how = case
        s = q.sql()
        rows = bag(run(s))
        if how == 'distinct':
            n = copy.copy(q)
            n.distinct = 'distinct '
            return same('Repeats, DISTINCT', bag(run(n.sql())), collections.Counter(list(rows)), n.sql(), s)
        x = f"select {', '.join(f'c{i}' for i in range(len(q.items)))}, count(*) from ({s}) g group by all"
        same('Repeats, GROUP BY', bag(run(x)), collections.Counter((*k, str(v)) for k, v in rows.items()), x, s)


class Recursive:
    """A recursive CTE that walks along the rows of a table gives what a walk in Python does, also below filters, groupings and joins."""
    @staticmethod
    def make(m):
        r = m.r
        known = [(t, [(a, b) for a, x in t.columns for b, y in t.columns if x == y and a != b]) for t in m.tables if t.data and len(t.data) <= 120]
        known = [x for x in known if x[1]]
        if not known: return None
        t, pairs = r.choice(known)
        a, b = r.choice(pairs)
        g, kind = Gen(r), dict(t.columns)[a]
        cols = lambda rel: [Col(rel, n, ty) for n, ty in t.columns]
        return [t, a, b, g.bool(cols('s'), 1), g.bool(cols('t'), 1) if r.random() < .5 else Lit('bool', True), r.random() < .5, r.choice([1, 2, 3, 4]), r.choice(['rows', 'groups', 'filter', 'filter', 'in']), g.simple([Col('w', 'n', kind)])]

    @staticmethod
    def check(case, run):
        t, a, b, first, step, all, deep, how, p = case
        see = lambda e, rel, x: e.eval({(rel, c): v for c, v in x.items()}) is True
        try:
            new = [(x[a], 0) for x in t.data if see(first, 's', x)]
            on = [(x[a], x[b]) for x in t.data if see(step, 't', x)]
            rows, had = [], set()
            while new:
                if not all: new = list({norm(n): (n, 0) for n, _ in new if norm(n) not in had}.values())
                had |= {norm(n) for n, _ in new}
                rows += new
                if len(rows) > 5000: raise CantEvaluate('many rows')
                new = [(y, d + 1) for n, d in new if not all or d < deep for x, y in on if compare('=')(n, x) is True]
            if how == 'filter': rows = [x for x in rows if p.eval({('w', 'n'): x[0]}) is True]
        except (ArithmeticError, ValueError, OverflowError) as e: raise CantEvaluate(str(e)) from e
        d, plus, until = (', d', ', d + 1', f' and d < {deep}') if all else ('', '', '')
        s = f"with recursive w(n{d}) as (select {a}{', 0' if all else ''} from {t.sql} s where {first.sql()} union {'all ' if all else ''}select t.{b}{plus} from w join {t.sql} t on w.n = t.{a} where {step.sql()}{until}) "
        if how == 'in':
            s += f'select id from {t.sql} t where {b} in (select n from w)'
            want = [(x['id'],) for x in t.data if any(compare('=')(n, x[b]) is True for n, _ in rows)]
        elif how == 'groups':
            s += 'select n, count(*) from w group by n'
            by = {}
            for n, _ in rows: by.setdefault(norm(n), []).append(n)
            want = [(x[0], len(x)) for x in by.values()]
        else:
            s += f"select n{d} from w{f' where {p.sql()}' if how == 'filter' else ''}"
            want = rows if all else [(n,) for n, _ in rows]
        same('Recursive, engine and Python', bag(run(s)), bag(want), s, f'Python, over {t.name}')


class Lateral:
    """A scalar subquery gives the same as a LEFT JOIN LATERAL of it."""
    @staticmethod
    def make(m):
        q = m.body(0, 3000)
        s = q.scope()
        q.items = m.items(s, m.r.choice([1, 2]), 0)
        sub = m.scalar(s, m.gen.any(s, 0).kind, 1)
        p = Gen(m.r).simple([Col('l', 'v', sub.kind)]) if m.chance(.6) else Lit('bool', True)
        return [q, sub, p]

    @staticmethod
    def check(case, run):
        q, sub, p = case
        if not hasattr(sub, 'q'): return
        items = ', '.join(f'{x.sql()} c{i}' for i, x in enumerate(q.items))
        x = f'select * from (select {items}, {sub.sql()} v from {q.source()}) l where {p.sql()}'
        y = f"select {items}, l.v from {q.source()} left join lateral {sub.sql()} l(v) on true where {p.sql()}"
        same('Lateral', bag(run(x)), bag(run(y)), x, y)


class Unnest:
    """UNNEST beside its table gives the elements that Python takes out of the lists."""
    OF = {'ilist': 'int', 'slist': 'str', 'lists': 'ilist', 'structs': 'struct'}

    @staticmethod
    def make(m):
        known = [t for t in m.tables if t.data and len(t.data) <= 400]
        if not known: return None
        r, t = m.r, m.r.choice(known)
        g, cols = Gen(r), [Col('t', n, ty) for n, ty in t.columns]
        kind = r.choice([c.kind for c in cols if c.kind in Unnest.OF] or list(Unnest.OF))
        v = Col('u', 'v', Unnest.OF[kind])
        return [t, g.of(cols, kind, r.choice([0, 1, 2])), r.random() < .4, g.bool(cols + [v] * 4, r.choice([0, 1])) if r.random() < .6 else Lit('bool', True), r.random() < .3]

    @staticmethod
    def check(case, run):
        t, xs, left, p, grouped = case
        want = []
        try:
            for x in t.data:
                row = {('t', c): v for c, v in x.items()}
                for v in xs.eval(row) or ([None] if left else []):
                    if p.eval({**row, ('u', 'v'): v}) is True: want.append((x['id'], v))
        except (ArithmeticError, ValueError, OverflowError) as e: raise CantEvaluate(str(e)) from e
        s = f"from {t.sql} t {'left join' if left else 'cross join'} unnest({xs.sql()}) u(v){' on true' if left else ''} where {p.sql()}"
        if grouped:
            s, by = f'select v, count(*), min(id) {s} group by v', {}
            for i, v in want: by.setdefault(norm(v), []).append((i, v))
            want = [(x[0][1], len(x), min(i for i, _ in x)) for x in by.values()]
        else: s = f'select id, v {s}'
        same('Unnest, engine and Python', bag(run(s)), bag(want), s, f'Python, over {t.name}')


ORACLES = {'tlp': TLP, 'having': Having, 'norec': NoREC, 'pqs': PQS, 'plans': Plans, 'slices': Slices, 'joins': Joins, 'unionjoins': UnionJoins, 'rewritten': Rewritten, 'windows': Windows, 'repeats': Repeats, 'recursive': Recursive, 'lateral': Lateral, 'unnest': Unnest}
WEIGHTS = {'tlp': 4, 'having': 1, 'norec': 3, 'pqs': 5, 'plans': 8, 'slices': 2, 'joins': 2, 'unionjoins': 1, 'rewritten': 2, 'windows': 2, 'repeats': 2, 'recursive': 2, 'lateral': 2, 'unnest': 1}
ORACLES.update(TARGETED)
EXPANDED = {**WEIGHTS, **dict.fromkeys(TARGETED, 2)}
SESSIONS = 6


def simpler(case):
    for i, x in enumerate(case):
        if isinstance(x, Q): steps = smaller_query(x)
        elif isinstance(x, E): steps = smaller(x)
        else: continue
        for y in steps: yield case[:i] + [y] + case[i + 1:]


def told(e):
    """What kind of finding it is, to shrink towards the same one."""
    s = str(e)
    return re.sub(r'\d+', 'N', s.split('\n')[0].split(':')[0] if isinstance(e, Wrong) else s.split('\n')[0])[:60]


def attempt(oracle, case, run):
    try: oracle.check(case, run)
    except (Wrong, Broken) as e: return e
    except (Refused, CantEvaluate): return None
    return None


def shrink(oracle, case, error, run, seconds=20):
    end, size = time.time() + seconds, lambda c: sum(len(x.sql()) for x in c if isinstance(x, (Q, E)))
    while time.time() < end:
        for c in sorted(simpler(case), key=size):
            if time.time() > end or size(c) >= size(case): break
            e = attempt(oracle, c, run)
            if e and told(e) == told(error):
                case, error = c, e
                break
        else: break
    return case, error


def database(args):
    return campaign(args)[:3]


def campaign(args, mode=None, budget=None, replay=None):
    start = cpu_used()
    feedback, findings = Feedback(), []
    weights = EXPANDED if mode else WEIGHTS
    binary, tiny, seed, at, queries, only = args
    r = random.Random(f'{seed}/{at}')
    folder = tempfile.mkdtemp(prefix=f'oracles-{seed}-{at}-')
    count, found, refused = collections.Counter(), [], collections.Counter()
    db = Database(r, folder, r.random() < .2)
    zone = r.choice(ZONES)
    Gen.zone = zoneinfo.ZoneInfo(zone)
    db.each.insert(0, f"set timezone = '{zone}'")
    names = shortcuts(binary)
    base = ['--folder', folder, '--workers', str(r.choice([2, 4]))]
    options = [('default', binary, []), ('all shortcuts off', binary, ['--without', ','.join(names)]), ('some off', binary, ['--without', ','.join(sorted(r.sample(names, r.randrange(1, 12))))]),
               ('memory 1', binary, ['--memory', '1', '--workers', str(r.choice([1, 2, 4]))]), ('tiny', tiny or binary, ['--workers', str(r.choice([1, 3, 7]))]),
               ('tiny, some off, memory 4', tiny or binary, ['--memory', '4', '--payload', r.choice(['early', 'late']), '--without', ','.join(sorted(r.sample(names, r.randrange(1, 6))))])]
    sessions = [Session(f"{n}: {' '.join(o)}", b, base + o, db.each, profile=f'{folder}/session{i}.jsonl' if mode else None)
                for i, (n, b, o) in enumerate(options)]
    def run(sql, i=0):
        rows = sessions[i].rows(sql)
        if i: same_types(i, sessions[0].types, sessions[i].types, sql)
        return rows
    def finding(e, name, n):
        kind = 'WRONG' if isinstance(e, Wrong) else 'BROKEN'
        count[kind] += 1
        findings.append(dict(kind=kind, oracle=name, database=at, query=n, timeout=str(e).startswith('hung ['),
                             folder=folder, database_cpu_seconds=cpu_used(sessions if Path('/proc/self/stat').exists() else ()) - start))
    try:
        writer = Session('setup', binary, base, [])
        try:
            for q in db.setup:
                try: writer.rows(q)
                except Refused as e: raise Broken(f'setup refused: {e}\n{q[:1000]}') from e
        finally: writer.close()
        db.finish()
        for t in db.tables:
            # The rows that the model has, before anything is asked about them.
            if t.data is not None: same(f'table {t.name}, {t.how}', bag(run(f"select {', '.join(c for c, _ in t.columns)} from {t.sql}")), bag([x[c] for c, _ in t.columns] for x in t.data), t.name, 'the model')
        Gen.stored = {}
        for t in db.tables:
            for x in r.sample(t.data or [], min(len(t.data or []), 8)):
                for c, ty in t.columns:
                    if x[c] is not None: Gen.stored.setdefault(KINDS[ty], []).append((ty, x[c]))
        for n in range(len(replay) if replay is not None else queries):
            if budget and cpu_used(sessions) - start >= budget:
                count['budget reached'] += 1
                break
            name, r = feedback.choose(f'{seed}/{at}/{n}', weights, only, mode == 'guided', replay)
            count['attempted'] += 1
            oracle = ORACLES[name]
            case = oracle.make(Maker(r, db.tables))
            if case is None:
                count['no case'] += 1
                continue
            asked, profiles = [], []
            def spy(sql, i=0):
                if 'SHOW' in os.environ: print(f'#{at}/{n} {name} session {i}\n{sql}', flush=True)
                out = run(sql, i)
                asked.append(len(out))
                if mode: profiles.append(sessions[i].signals())
                return out
            try:
                oracle.check(case, spy)
                if not asked:
                    count['no SQL'] += 1
                    continue
                if mode and feedback.record(name, profiles):
                    count['different profiles'] += 1
                    if name == 'plans': count['plans differed'] += 1
                feedback.passed.append(n)
                count['compared'] += 1
                count[name] += 1
                count['with rows'] += any(asked)
            except CantEvaluate: count['Python has no answer'] += 1
            except Refused as e:
                count[e.why] += 1
                if e.why == 'rejected' and 'REFUSED' in os.environ: print(f'#{at}/{n} {name} rejected: {e}\n{e.sql}\n', flush=True)
                if e.why in ('rejected', 'unsupported'): refused[re.sub(r"\d+|r\w+\.c\w+|'[^']*'", '_', str(e))[:110]] += 1
            except (Wrong, Broken) as e:
                finding(e, name, n)
                if os.environ.get('SHRINK') != '0': case, e = shrink(oracle, case, e, run)
                found.append((told(e), f'#{at}/{n} {name}\n{e}'))
    except (Wrong, Broken) as e:
        finding(e, 'setup', None)
        found.append((told(e), f'#{at} setup\n{e}'))
    finally:
        for s in sessions: s.close()
    if found:
        Path(folder, 'findings.txt').write_text('\n\n'.join(text for _, text in found) + '\n')
        if mode:
            Path(folder, 'replay.json').write_text(json.dumps(dict(seed=seed, mode=mode, only=only, schedules={at: feedback.schedule})))
        with open(f'{folder}/setup.sql', 'w') as f: f.write(';\n'.join(db.setup + db.each) + ';\n')
        found = [(k, f'{t}\ntables in {folder}, equality deletes {db.equality}, sessions {[s.name for s in sessions]}') for k, t in found]
    else: shutil.rmtree(folder)
    return count, found, refused, findings, feedback


def main():
    binary, seed, n = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
    tiny = os.path.abspath(sys.argv[4]) if len(sys.argv) > 4 else None
    only = os.environ['ONLY'].split(',') if 'ONLY' in os.environ else None
    mode = os.environ.get('CAMPAIGN') or None
    budget = float(os.environ['CPU_SECONDS']) if 'CPU_SECONDS' in os.environ else None
    if budget is not None and not (0 < budget < math.inf and Path('/proc/self/stat').exists()):
        sys.exit('CPU_SECONDS needs a positive finite value and Linux /proc')
    indices = [int(os.environ['AT'])] if 'AT' in os.environ else list(range(n))
    schedules = {}
    if 'REPLAY' in os.environ:
        data = json.loads(Path(os.environ['REPLAY']).read_text())
        if data['seed'] != seed or budget is not None: sys.exit('use the recorded seed without CPU_SECONDS')
        mode, only, schedules = data['mode'], data['only'], data['schedules']
        if any(str(i) not in schedules for i in indices): sys.exit('missing replay schedule, select a recorded database with AT')
        if any(name not in (only or ORACLES) for names in schedules.values() for name in names): sys.exit('invalid replay schedule')
    if mode not in (None, 'random', 'guided'): sys.exit('CAMPAIGN must be random or guided')
    if only and set(only) - ORACLES.keys(): sys.exit('unknown oracle in ONLY')
    total, refused, findings, start = collections.Counter(), collections.Counter(), [], time.time()
    observed, contrasts, saved = collections.Counter(), collections.Counter(), {}
    passed = {}
    # os.times() counts reaped children. A forkserver would be the workers' parent.
    context = multiprocessing.get_context()
    if context.get_start_method() == 'forkserver': context = multiprocessing.get_context('spawn')
    with concurrent.futures.ProcessPoolExecutor(int(os.environ.get('JOBS', 3)), mp_context=context) as pool:
        jobs = [pool.submit(campaign, (binary, tiny, seed, i, int(os.environ.get('QUERIES', 150)), only),
                            mode, budget, schedules.get(str(i))) for i in indices]
        for i, job in zip(indices, jobs):
            count, found, no, events, feedback = job.result()
            total += count
            refused += no
            findings.extend(events)
            observed.update(feedback.observed)
            contrasts.update(feedback.contrasts)
            saved[i], passed[i] = feedback.schedule, feedback.passed
            for _, text in found: print(text + '\n', flush=True)
    if 'ORACLE_REPORT' in os.environ:
        report = dict(seed=seed, mode=mode, only=only, schedules=saved, passed=passed, counts=total, findings=findings,
                      observed=observed, contrasts=contrasts, cpu_seconds=cpu_used())
        Path(os.environ['ORACLE_REPORT']).write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    if 'REFUSED' in os.environ:
        for text, k in refused.most_common(40): print(f'{k:6} {text}')
    print(f'seed {seed}, {len(indices)} databases, {time.time() - start:.0f} s:', dict(total))
    sys.exit(bool(findings))


if __name__ == '__main__': main()
