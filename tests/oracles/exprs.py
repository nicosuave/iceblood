"""Random typed expressions as trees: they print as SQL, shrink, and most of them can be evaluated in Python on one row.

The evaluation is a second implementation of SQL's semantics, written without looking at the engine's, which the pivoted query oracle needs."""
import datetime as dt
import math
import re
import struct

from values import D, KINDS, NESTED, UTC, Span, literal, maybe, of_type

BY_KIND = {}
for _t, _k in KINDS.items(): BY_KIND.setdefault(_k, []).append(_t)
SCALARS = ['int', 'dbl', 'dec', 'str', 'date', 'ts', 'bool', 'uuid', 'time', 'blob', 'tz']


class CantEvaluate(Exception): pass


class E:
    """A node. `text` has {0}, {1} where the SQL of `args` goes. `fn` computes the value from those of `args`, or is None."""
    def __init__(self, kind, text, args=(), fn=None): self.kind, self.text, self.args, self.fn = kind, text, list(args), fn

    def sql(self): return self.text.format(*(a.sql() for a in self.args))

    def eval(self, row):
        if self.fn is None: raise CantEvaluate(self.text)
        return self.fn(*(a.eval(row) for a in self.args))

    def children(self): return self.args

    def with_child(self, i, x): return E(self.kind, self.text, self.args[:i] + [x] + self.args[i + 1:], self.fn)


class Col(E):
    def __init__(self, rel, name, type): super().__init__(KINDS.get(type, type), f'{rel}.{name}'); self.rel, self.name, self.type = rel, name, type

    def eval(self, row): return row[self.rel, self.name]


class Lit(E):
    def __init__(self, kind, value, type=None): super().__init__(kind, ''); self.value, self.type = value, type

    def sql(self): return literal(self.value, self.type)

    def eval(self, row): return self.value


class Sum(E):
    """`{0} op {1}` of floating point: a REAL with an integer or a REAL is a REAL, so Python only knows what needs no rounding."""
    def eval(self, row):
        out = super().eval(row)
        if out is not None and self.single() and any(isinstance(x, (int, float)) and not is_single(x) for x in [out, *(a.eval(row) for a in self.args)]): raise CantEvaluate('a REAL that is rounded')
        return out

    def single(self):
        todo = [self]
        while todo:
            e = todo.pop()
            if getattr(e, 'type', None) == 'real': return True
            todo += e.children()
        return False

    def with_child(self, i, x): return Sum(self.kind, self.text, self.args[:i] + [x] + self.args[i + 1:], self.fn)


def is_single(x):
    try: return x != x or struct.unpack('f', struct.pack('f', x))[0] == x
    except OverflowError: return False


def strict(f): return lambda *xs: None if any(x is None for x in xs) else f(*xs)


def key(x):
    """Orders values of one kind as SQL does: NaN is the greatest number and equal to itself, texts go by their bytes, NULL in a list or struct is last."""
    if isinstance(x, float): return (1, 0) if x != x else (0, x)
    if isinstance(x, str): return x.encode()
    if isinstance(x, (list, tuple)): return [(1,) if y is None else (0, key(y)) for y in x]
    if isinstance(x, dict): return [(1,) if y is None else (0, key(y)) for y in x.values()]
    if isinstance(x, Span): return (0, x.length())
    if isinstance(x, (int, D)): return (0, x)
    return x


def pair(a, b):
    """A double beside another number makes that a double."""
    if isinstance(a, float) != isinstance(b, float): return key(float(a)), key(float(b))
    return key(a), key(b)


def compare(op):
    def f(a, b):
        x, y = pair(a, b)
        return {'=': x == y, '<>': x != y, '<': x < y, '<=': x <= y, '>': x > y, '>=': x >= y}[op]
    return strict(f)


def distinct(a, b):
    if a is None or b is None: return (a is None) != (b is None)
    x, y = pair(a, b)
    return x != y


def both(a, b): return False if a is False or b is False else None if a is None or b is None else True
def any_of(a, b): return True if a is True or b is True else None if a is None or b is None else False
def negate(a): return None if a is None else not a


def within(x, *xs):
    out = False
    for y in xs: out = any_of(out, compare('=')(x, y))
    return out


def ascii_only(*xs):
    if any(not x.isascii() for x in xs): raise CantEvaluate('case of letters outside ASCII')


def like(s, p, nocase=False):
    if nocase: ascii_only(s, p); s, p = s.lower(), p.lower()
    return re.fullmatch(''.join('.*' if c == '%' else '.' if c == '_' else re.escape(c) for c in p), s, re.S) is not None


def upper(s): ascii_only(s); return s.upper()
def lower(s): ascii_only(s); return s.lower()


def nocase(op):
    def f(a, b): ascii_only(a, b); return compare(op)(a.lower(), b.lower())
    return strict(f)


def arithmetic(op):
    def f(a, b):
        if isinstance(a, float) or isinstance(b, float): a, b = float(a), float(b)
        return {'+': lambda: a + b, '-': lambda: a - b, '*': lambda: a * b}[op]()
    return strict(f)


def later(sign):
    def f(a, b):
        if b.months: raise CantEvaluate('months later')
        return a + sign * dt.timedelta(days=b.days, microseconds=b.micros)
    return strict(f)


def remainder(a, b):
    if b == 0: raise CantEvaluate('x % 0')
    return int(math.copysign(1, a)) * (abs(a) % abs(b))


def extreme(pick):
    def f(*xs):
        xs = [x for x in xs if x is not None]
        return pick(xs, key=key) if xs else None
    return f


def coalesce(*xs): return next((x for x in xs if x is not None), None)


def conditional(*xs):
    for c, v in zip(xs[::2], xs[1::2]):
        if c is True: return v
    return xs[-1]


def local(a): return a.astimezone(Gen.zone).replace(tzinfo=None)


def instant(a):
    """The instant of a local time that is there once."""
    one, two = (a.replace(tzinfo=Gen.zone, fold=f) for f in (0, 1))
    if one.utcoffset() != two.utcoffset(): raise CantEvaluate('a local time that is there twice or never')
    return one.astimezone(UTC)


def substring(s, a, n): return s[max(a - 1, 0):max(a - 1 + n, 0)]


class Gen:
    """Expressions over the columns of a scope. `sub` makes subqueries for it, or is None where Python has to evaluate the result."""
    # Values of the tables by kind, with their types: most conditions on others hold for no row or for all. `database` sets it.
    stored = {}
    # The time zone of the sessions. `database` sets it.
    zone = UTC

    def __init__(self, r, sub=None, plain=False): self.r, self.sub, self.plain = r, sub, plain

    def chance(self, p): return self.r.random() < p

    def constant(self, kind, like=None):
        t = like or self.r.choice(BY_KIND[kind])
        v = maybe(self.r, t, .06)
        if not like and self.stored.get(kind) and self.chance(.5): t, v = self.r.choice(self.stored[kind])
        # Integers and decimals without a cast are what people write, and what the planner folds.
        bare = kind in ('str', 'bool', 'date', 'ts', 'time', 'tz') or kind in ('int', 'dec') and self.chance(.7)
        return Lit(kind, v, None if bare and v is not None else t)

    def leaf(self, scope, kind):
        cols = [c for c in scope if c.kind == kind]
        return self.r.choice(cols) if cols and self.chance(.8) else self.constant(kind)

    def any(self, scope, depth, kinds=None):
        have = [c.kind for c in scope if not kinds or c.kind in kinds]
        return self.of(scope, self.r.choice(have) if have and self.chance(.85) else self.r.choice(kinds or SCALARS), depth)

    def of(self, scope, kind, depth):
        if depth <= 0: return self.leaf(scope, kind)
        if kind == 'bool': return self.bool(scope, depth)
        if self.chance(.35): return self.leaf(scope, kind)
        r, d = self.r, depth - 1
        go = lambda k: self.of(scope, k, d)
        k = r.randrange(9)
        if k == 0: return E(kind, 'case when {0} then {1} else {2} end', [go('bool'), go(kind), go(kind)], conditional)
        if k == 1: return E(kind, 'coalesce({0}, {1})', [go(kind), go(kind)], coalesce)
        if k == 2 and kind not in NESTED:
            name = r.choice(['greatest', 'least'])
            return E(kind, name + '({0}, {1})', [go(kind), go(kind)], extreme(max if name == 'greatest' else min))
        if k == 3: return E(kind, 'nullif({0}, {1})', [go(kind), go(kind)], lambda a, b: a if compare('=')(a, b) is not True else None)
        if k == 4 and self.sub and self.chance(.4) and kind in SCALARS: return self.sub.scalar(scope, kind, d)
        return self.special(scope, kind, go)

    def special(self, scope, kind, go):
        r = self.r
        if kind == 'int':
            return r.choice([
                lambda: E(kind, '({0} ' + (o := r.choice('++-*')) + ' {1})', [go('int'), go('int')], arithmetic(o)),
                lambda: E(kind, '({0} % {1})', [go('int'), Lit('int', r.choice([2, 3, 7, -3]))], strict(remainder)),
                lambda: E(kind, '(-{0})', [go('int')], strict(lambda a: -a)), lambda: E(kind, 'abs({0})', [go('int')], strict(abs)),
                lambda: E(kind, 'length({0})', [go('str')], strict(len)),
                lambda: E(kind, r.choice(['year', 'month', 'day']) + '({0})', [go('date')]),
                lambda: E(kind, 'year({0})', [go('date')], strict(lambda a: a.year)), lambda: E(kind, 'month({0})', [go('ts')], strict(lambda a: a.month)),
                lambda: E(kind, '({0} - {1})', [go('date'), go('date')], strict(lambda a, b: (a - b).days)),
                lambda: E(kind, '{0}::integer', [go('bool')], strict(int)),
                lambda: E(kind, 'len({0})', [go(r.choice(['ilist', 'slist']))], strict(len)),
                lambda: E(kind, '{0}[' + str(i := r.choice([1, 2, 3])) + ']', [go('ilist')], strict(lambda a: a[i - 1] if len(a) >= i else None)),
                lambda: E(kind, 'hour({0})', [go('tz')], strict(lambda a: local(a).hour)), lambda: E(kind, 'day({0})', [go('tz')], strict(lambda a: local(a).day)),
                lambda: E(kind, 'len({0})', [go(r.choice(['lists', 'structs']))], strict(len)), lambda: E(kind, 'cardinality({0})', [go('map')], strict(len)),
                lambda: E(kind, f"{{0}}['{(i := r.choice(['a', 'b', 'z']))}']", [go('map')], strict(lambda a: dict(a).get(i))),
                lambda: E(kind, '{0}.a', [self.leaf_of(scope, 'struct')], strict(lambda a: a['a'])),
                lambda: E(kind, 'strpos({0}, {1})', [go('str'), go('str')], strict(lambda a, b: a.find(b) + 1)),
                lambda: E(kind, 'try_cast({0} as bigint)', [go('str')])])()
        if kind == 'dbl':
            return r.choice([
                lambda: Sum(kind, '({0} ' + (o := r.choice('+-*')) + ' {1})', [go('dbl'), go(r.choice(['dbl', 'int']))], arithmetic(o)),
                lambda: E(kind, '{0}[1]', [go('dlist')], strict(lambda a: a[0] if a else None)),
                lambda: E(kind, '(-{0})', [go('dbl')], strict(lambda a: -a)), lambda: E(kind, 'abs({0})', [go('dbl')], strict(abs)),
                lambda: E(kind, '{0}::double', [go(r.choice(['int', 'dec']))], strict(float)), lambda: E(kind, '({0} / {1})', [go('int'), go('int')]),
                lambda: E(kind, 'list_sum(list_transform([1::double, 2], lambda y: y * {0} + {1}))', [go('dbl'), go('dbl')], strict(lambda a, b: (a + b) + (2 * a + b))),
                lambda: E(kind, 'floor({0})', [go('dbl')], strict(lambda a: a if math.isinf(a) or a != a else float(math.floor(a))))])()
        if kind == 'span':
            return r.choice([lambda: E(kind, '({0} - {1})', [go('ts'), go('ts')], strict(lambda a, b: Span(0, 0, (a - b) // dt.timedelta(microseconds=1)))),
                             lambda: E(kind, '({0} + {1})', [go('span'), go('span')], strict(lambda a, b: Span(a.months + b.months, a.days + b.days, a.micros + b.micros))),
                             lambda: E(kind, '({0} * {1})', [go('span'), Lit('int', r.choice([-1, 0, 2, 3]))], strict(lambda a, b: Span(a.months * b, a.days * b, a.micros * b))),
                             lambda: E(kind, '(-{0})', [go('span')], strict(lambda a: Span(-a.months, -a.days, -a.micros))),
                             lambda: E(kind, '(to_' + (u := r.choice(['hours', 'days', 'minutes'])) + '({0} % 50))', [go('int')], strict(lambda a: Span(0, 0, dt.timedelta(**{u: remainder(a, 50)}) // dt.timedelta(microseconds=1))))])()
        if kind == 'dec':
            return r.choice([lambda: E(kind, '({0} ' + (o := r.choice('+-')) + ' {1})', [go('dec'), go(r.choice(['dec', 'int']))], arithmetic(o)),
                             lambda: E(kind, '(-{0})', [go('dec')], strict(lambda a: -a)), lambda: E(kind, 'abs({0})', [go('dec')], strict(abs))])()
        if kind == 'str':
            return r.choice([
                lambda: E(kind, '({0} || {1})', [go('str'), go('str')], strict(lambda a, b: a + b)),
                lambda: E(kind, 'upper({0})', [go('str')], strict(upper)), lambda: E(kind, 'lower({0})', [go('str')], strict(lower)),
                lambda: E(kind, 'substr({0}, ' + str(a := r.choice([1, 2, 3])) + ', ' + str(n := r.choice([0, 1, 2, 5])) + ')', [go('str')], strict(lambda s: substring(s, a, n))),
                lambda: E(kind, 'concat({0}, {1})', [go('str'), go('str')], lambda a, b: (a or '') + (b or '')),
                lambda: E(kind, '{0}::varchar', [go('int')], strict(str)), lambda: E(kind, '{0}::varchar', [go('bool')], strict(lambda a: str(a).lower())),
                lambda: E(kind, '{0}::varchar', [go(r.choice(['date', 'ts', 'dec', 'uuid', 'dbl']))]),
                lambda: E(kind, "replace({0}, 'a', {1})", [go('str'), go('str')], strict(lambda a, b: a.replace('a', b))),
                lambda: E(kind, 'trim({0})', [go('str')], strict(lambda a: a.strip(' '))), lambda: E(kind, 'reverse({0})', [go('str')]),
                lambda: E(kind, '{0}.b', [self.leaf_of(scope, 'struct')], strict(lambda a: a['b'])),
                lambda: E(kind, "array_to_string({0}, ',')", [go('slist')], strict(lambda a: ','.join(x for x in a if x is not None) if not a or any(x is not None for x in a) else None)),
                lambda: E(kind, '{0}[1]', [go('slist')], strict(lambda a: a[0] if a else None))])()
        if kind == 'date':
            return r.choice([lambda: E(kind, '({0} + ' + str(n := r.randrange(1, 40)) + ')', [go('date')], strict(lambda a: a + dt.timedelta(n))),
                             lambda: E(kind, '{0}::date', [go('ts')], strict(lambda a: a.date())), lambda: E(kind, '{0}::date', [go('tz')], strict(lambda a: local(a).date())),
                             lambda: E(kind, "date_trunc('month', {0})::date", [go('date')], strict(lambda a: a.replace(day=1)))])()
        if kind == 'ts':
            return r.choice([lambda: E(kind, '({0} ' + (o := r.choice('+-')) + ' {1})', [go('ts'), go('span')], later(1 if o == '+' else -1)),
                             lambda: E(kind, '{0}::timestamp', [go('tz')], strict(local)), lambda: E(kind, '{0}::timestamp', [go('date')], strict(lambda a: dt.datetime.combine(a, dt.time(0)))),
                             lambda: E(kind, "date_trunc('day', {0})::timestamp", [go('ts')], strict(lambda a: a.replace(hour=0, minute=0, second=0, microsecond=0))),
                             lambda: E(kind, '({0} + interval ' + str(n := r.randrange(1, 50)) + ' hours)', [go('ts')], strict(lambda a: a + dt.timedelta(hours=n)))])()
        if kind == 'dlist': return r.choice([lambda: E(kind, '[{0}, {1}]', [go('dbl'), go('dbl')], lambda a, b: [a, b]), lambda: E(kind, 'list_reverse({0})', [go('dlist')], strict(lambda a: a[::-1]))])()
        if kind == 'tz':
            return r.choice([lambda: E(kind, '{0}::timestamptz', [go(r.choice(['ts', 'date']))], strict(lambda a: instant(a if isinstance(a, dt.datetime) else dt.datetime.combine(a, dt.time(0))))),
                             lambda: E(kind, "date_trunc('day', {0})", [go('tz')], strict(lambda a: instant(local(a).replace(hour=0, minute=0, second=0, microsecond=0)))),
                             lambda: E(kind, '({0} + interval ' + str(n := r.randrange(1, 50)) + ' hours)', [go('tz')], strict(lambda a: a + dt.timedelta(hours=n)))])()
        if kind == 'lists': return r.choice([lambda: E(kind, '[{0}, {1}]', [go('ilist'), go('ilist')], lambda a, b: [a, b]), lambda: E(kind, 'list_reverse({0})', [go('lists')], strict(lambda a: a[::-1]))])()
        if kind == 'structs': return r.choice([lambda: E(kind, '[{0}]', [go('struct')], lambda a: [a]), lambda: E(kind, 'list_filter({0}, lambda y: y.a >= {1})', [go('structs'), go('int')], lambda a, b: None if a is None else [x for x in a if x is not None and compare('>=')(x['a'], b) is True])])()
        if kind == 'ilist':
            plus = arithmetic('+')
            return r.choice([
                lambda: E(kind, '[{0}, {1}]', [go('int'), go('int')], lambda a, b: [a, b]), lambda: E(kind, '{0}[1]', [go('lists')], strict(lambda a: a[0] if a else None)),
                lambda: E(kind, 'flatten({0})', [go('lists')], strict(lambda a: [y for x in a if x is not None for y in x])),
                lambda: E(kind, 'list_transform({0}, lambda y: y.a)', [go('structs')], strict(lambda a: [x and x['a'] for x in a])),
                # The columns in a lambda are the same for every element.
                lambda: E(kind, 'list_transform({0}, lambda y: y + {1} + {2})', [go('ilist'), go('int'), go('int')], lambda a, b, c: None if a is None else [plus(plus(x, b), c) for x in a]),
                lambda: E(kind, 'list_filter({0}, lambda y: y ' + (o := r.choice(['<', '>=', '<>'])) + ' {1})', [go('ilist'), go('int')], lambda a, b: None if a is None else [x for x in a if compare(o)(x, b) is True])])()
        if kind == 'slist': return r.choice([lambda: E(kind, '[{0}, {1}]', [go('str'), go('str')], lambda a, b: [a, b]), lambda: E(kind, 'list_reverse({0})', [go('slist')], strict(lambda a: a[::-1])), lambda: E(kind, 'map_keys({0})', [go('map')], strict(lambda a: [k for k, _ in a]))])()
        if kind == 'struct' and self.chance(.4): return E(kind, '{0}[1]', [go('structs')], strict(lambda a: a[0] if a else None))
        if kind == 'struct': return E(kind, "{{'a': {0}, 'b': {1}}}", [go('int'), go('str')], lambda a, b: {'a': a, 'b': b})
        return self.leaf(scope, kind)

    def leaf_of(self, scope, kind):
        cols = [c for c in scope if c.kind == kind]
        return self.r.choice(cols) if cols else self.constant(kind, 'struct(a integer, b varchar)')

    def bool(self, scope, depth):
        r, d = self.r, depth - 1
        go = lambda k: self.of(scope, k, d)
        k = r.randrange(22)
        if k < 5: return E('bool', '({0} ' + (o := r.choice(['and', 'or'])) + ' {1})', [self.bool(scope, d), self.bool(scope, d)] if d else [self.simple(scope), self.simple(scope)], both if o == 'and' else any_of)
        if k == 5: return E('bool', '(not {0})', [go('bool')], negate)
        if k == 6: return E('bool', '({0} is ' + (o := r.choice(['true', 'false', 'not true', 'not false'])) + ')', [go('bool')], lambda a: ((a is True) if 'true' in o else (a is False)) != ('not' in o))
        if k == 7: return E('bool', 'case when {0} then {1} else {2} end', [go('bool'), go('bool'), go('bool')], conditional)
        if k == 8: return E('bool', '({0} ' + (o := r.choice(['=', '<>', '<', '>'])) + ' {1})', [go('bool'), go('bool')], compare(o))
        if k < 12 and self.sub and self.chance(.7): return self.sub.condition(scope, d)
        return self.simple(scope, d)

    def simple(self, scope, d=0):
        """One condition on values."""
        r = self.r
        x = self.any(scope, d, ['int', 'int', 'dbl', 'dec', 'str', 'str', 'date', 'ts', 'uuid', 'time', 'blob', 'ilist', 'slist', 'struct', 'tz', 'tz', 'lists', 'structs', 'dlist', 'span'])
        kind = x.kind
        # A number may be compared with one of another type.
        other = lambda: self.of(scope, r.choice(['int', 'dbl', 'dec']) if kind in ('int', 'dbl', 'dec') and self.chance(.2) else kind, d if self.chance(.5) else 0)
        k = r.randrange(13)
        if k < 5: return E('bool', '({0} ' + (o := r.choice(['=', '=', '<>', '<', '<=', '>', '>='])) + ' {1})', [x, other()], compare(o))
        if k == 5: return E('bool', '({0} is ' + (o := r.choice(['', 'not '])) + 'null)', [x], lambda a: (a is None) != bool(o))
        if k == 6: return E('bool', '({0} is ' + (o := r.choice(['', 'not '])) + 'distinct from {1})', [x, other()], lambda a, b: distinct(a, b) != bool(o))
        if k == 7:
            xs = [self.constant(kind) for _ in range(r.choice([1, 2, 3, 6]))]
            return E('bool', '({0} ' + (o := r.choice(['', 'not '])) + 'in (' + ', '.join(f'{{{i + 1}}}' for i in range(len(xs))) + '))', [x] + xs, lambda a, *ys: negate(within(a, *ys)) if o else within(a, *ys))
        if k == 8 and kind not in NESTED:
            return E('bool', '({0} ' + (o := r.choice(['', 'not '])) + 'between {1} and {2})', [x, self.of(scope, kind, 0), self.of(scope, kind, 0)], lambda a, b, c: (lambda v: negate(v) if o else v)(both(compare('>=')(a, b), compare('<=')(a, c))))
        if kind == 'str' or k == 9:
            x = x if kind == 'str' else self.of(scope, 'str', d)
            j = r.randrange(5)
            p = r.choice(['a%', '%a', '%a%', 'a_', '_', '%', '', 'a', 'x%y', '%b%', 'A%', '_b%', '%1%', 'xxxxxxxxxxxxxxx%'])
            if j < 2: return E('bool', '({0} ' + (o := r.choice(['like', 'not like', 'ilike', 'not ilike'])) + ' {1})', [x, Lit('str', p)], strict(lambda a, b: like(a, b, 'ilike' in o) != ('not' in o)))
            if j == 2: return E('bool', '({0} collate nocase ' + (o := r.choice(['=', '<>', '<', '>='])) + ' {1})', [x, self.of(scope, 'str', 0)], nocase(o))
            f = {'contains': lambda a, b: b in a, 'starts_with': str.startswith, 'ends_with': str.endswith}
            return E('bool', (o := r.choice(list(f))) + '({0}, {1})', [x, self.of(scope, 'str', 0)], strict(f[o]))
        if kind == 'ilist': return E('bool', 'list_contains({0}, {1})', [x, self.of(scope, 'int', 0)], lambda a, b: None if a is None else False if not a else None if b is None else any(y == b for y in a))
        if kind == 'dlist' and self.chance(.5): return E('bool', 'list_contains({0}, {1})', [x, self.of(scope, 'dbl', 0)], lambda a, b: None if a is None else False if not a else None if b is None else any(y is not None and key(y) == key(b) for y in a))
        return E('bool', '({0} ' + (o := r.choice(['=', '<', '>='])) + ' {1})', [x, other()], compare(o))
