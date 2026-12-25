#!/usr/bin/env python3
"""Proves that the planner keeps the meaning of filters. See README.md.

    plans.py [--random N] [--seed S] [--driver PROGRAM] [--iceblood BINARY] [-k TEXT] [--breaks]

Writes conditions over the columns of a table, has the engine's own binder and optimizer plan each (plans/driver.blood), and
proves with Z3 for every row, whatever its values:

1. The bound condition is true for the rows for which SQL says so, and fails only where SQL does.
2. The optimized plan, which is what the scan applies and what a filter then checks, keeps the same rows and fails for none that
   the bound condition doesn't fail for.
3. No row that it keeps is outside of what the scan skips files, row groups and pages by.
4. A condition in which a column was replaced by a constant and worked out is what it was for rows with that value.

Integers, dates, timestamps and decimals are unbounded integers with the limits of their types, doubles are numbered in the
order in which SQL sorts them, texts are places in an order. NULL is a value of its own.
"""
import argparse
import itertools
import multiprocessing
import os
import pathlib
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import z3

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
MIN, MAX = -2**63, 2**63 - 1
DAY = 86_400_000_000
INF_KEY, NAN_KEY = 0x7ff0 << 48, MAX

# ---- values: whether it failed, whether it is null, and what it is if neither

F, T = z3.BoolVal(False), z3.BoolVal(True)


class Unsupported(Exception):
    pass


def I(x):
    return z3.IntVal(x)


def real_key(bits):
    size = bits & MAX
    if size > INF_KEY:
        return NAN_KEY
    return -size if bits >> 63 & 1 else size


def key_of(x):
    return real_key(struct.unpack('<Q', struct.pack('<d', x))[0])


class V:
    def __init__(s, err, null, v):
        s.err, s.null, s.v = err, null, v


NAMES = ['i', 'j', 'n', 'd', 'e', 'b', 'c', 'm', 't', 'u', 's']
KIND = dict(i='int', j='int', n='int', d='real', e='real', b='bool', c='bool', m='int', t='int', u='int', s='text')
COLUMN = {x: V(F, z3.Bool(x + '_null'), z3.Bool(x) if KIND[x] == 'bool' else z3.Int(x)) for x in NAMES}
LIMITS = [
    *(z3.And(COLUMN[x].v >= lo, COLUMN[x].v <= hi) for x, lo, hi in [
        ('i', MIN, MAX), ('j', MIN, MAX), ('n', -2**31, 2**31 - 1), ('m', -10**9 + 1, 10**9 - 1), ('t', -2**31, 2**31 - 1), ('u', MIN, MAX), ('s', 0, 10**6)]),
    *(z3.Or(COLUMN[x].v == NAN_KEY, z3.And(COLUMN[x].v >= -INF_KEY, COLUMN[x].v <= INF_KEY)) for x in 'de'),
]


def number_in(v):
    return z3.If(v, I(1), I(0)) if z3.is_bool(v) else v


def outside(v, lo, hi):
    return z3.Or(v < lo, v > hi)


def true(v):
    return z3.And(z3.Not(v.null), v.v)


def strict(f, *vs):
    """Null if an argument is, and fails if one does. `f` returns the value and whether that fails."""
    v, bad = f(*[x.v for x in vs])
    null = z3.Or(*[x.null for x in vs])
    return V(z3.Or(*[x.err for x in vs], z3.And(z3.Not(null), bad)), null, v)


def truth(x):
    """A null has no type, and is a number here."""
    return x if z3.is_bool(x.v) else V(x.err, x.null, F)


def both(vs):
    vs = [truth(x) for x in vs]
    return V(z3.Or(*[x.err for x in vs]), z3.And(z3.Or(*[x.null for x in vs]), *[z3.Or(x.null, x.v) for x in vs]), z3.And(*[x.v for x in vs]))


def either(vs):
    vs = [truth(x) for x in vs]
    return V(z3.Or(*[x.err for x in vs]), z3.And(z3.Or(*[x.null for x in vs]), *[z3.Or(x.null, z3.Not(x.v)) for x in vs]), z3.Or(*[z3.And(z3.Not(x.null), x.v) for x in vs]))


def no(x):
    x = truth(x)
    return V(x.err, x.null, z3.Not(x.v))


def same(a, z):
    return V(z3.Or(a.err, z.err), F, z3.Or(z3.And(a.null, z.null), z3.And(z3.Not(a.null), z3.Not(z.null), a.v == z.v)))


def choose(vs):
    """CASE. Arms that aren't chosen don't fail."""
    vs = [truth(x) if i % 2 == 0 and i + 1 < len(vs) or any(z3.is_bool(y.v) for y in [*vs[1::2], vs[-1]]) else x for i, x in enumerate(vs)]
    out = vs[-1]
    for c, a in reversed(list(zip(vs[:-1:2], vs[1:-1:2]))):
        t = true(c)
        out = V(z3.Or(c.err, z3.If(t, a.err, out.err)), z3.If(t, a.null, out.null), z3.If(t, a.v, out.v))
    return out


def first(vs):
    out = vs[-1]
    for a in reversed(vs[:-1]):
        out = V(z3.Or(a.err, z3.And(a.null, out.err)), z3.And(a.null, out.null), z3.If(a.null, out.v, a.v))
    return out


def quotient(x, k):
    """`x / k` rounded towards zero, `k` a constant."""
    return z3.If(x >= 0, x / abs(k), -((-x) / abs(k))) * (1 if k > 0 else -1)


# ---- SQL, as the generator writes it and as it is meant

class E:
    """`sql`, its type and `of`, which gives its value where texts have the places `rank`. `lits` are the texts in it."""
    def __init__(s, sql, typ, of, lits=()):
        s.sql, s.typ, s.of, s.lits = sql, typ, of, tuple(lits)


SCALE = {'dec': 2}
RANGE = {'big': (MIN, MAX), 'int': (-2**31, 2**31 - 1)}


def col(x):
    return E(x, dict(i='big', j='big', n='int', d='real', e='real', b='bool', c='bool', m='dec', t='date', u='ts', s='text')[x], lambda r: COLUMN[x])


def null(typ):
    return E('null', typ, lambda r: V(F, T, F if typ == 'bool' else I(0)))


def number(text):
    x = text.split('.')
    typ, v = ('int' if -2**31 <= int(text) < 2**31 else 'big' if MIN <= int(text) <= MAX else 'huge', int(text)) if len(x) == 1 else (('dec', len(x[1])), int(''.join(x)))
    return E(text, typ, lambda r: V(F, F, I(v)))


def real(text):
    return E(f"'{text}'::double", 'real', lambda r: V(F, F, I(key_of(float(text)))))


def date(text):
    import datetime
    d = (datetime.date.fromisoformat(text) - datetime.date(1970, 1, 1)).days
    return E(f"date '{text}'", 'date', lambda r: V(F, F, I(d)))


def moment(text):
    import datetime
    d = (datetime.datetime.fromisoformat(text) - datetime.datetime(1970, 1, 1)) // datetime.timedelta(microseconds=1)
    return E(f"timestamp '{text}'", 'ts', lambda r: V(F, F, I(d)))


def word(text):
    return E(f"'{text}'", 'text', lambda r: V(F, F, I(r[text.encode()])), [text.encode()])


def scale_of(t):
    return t[1] if type(t) is tuple else SCALE.get(t, 0)


def alike(r, a, z):
    """The values of both sides of a comparison as numbers of one kind."""
    x, y = a.of(r), z.of(r)
    if a.typ == 'date' and z.typ == 'ts':
        x = strict(lambda v: (v * DAY, outside(v * DAY, MIN, MAX)), x)
    if z.typ == 'date' and a.typ == 'ts':
        y = strict(lambda v: (v * DAY, outside(v * DAY, MIN, MAX)), y)
    k = max(scale_of(a.typ), scale_of(z.typ))
    return V(x.err, x.null, x.v * 10**(k - scale_of(a.typ))) if k > scale_of(a.typ) else x, V(y.err, y.null, y.v * 10**(k - scale_of(z.typ))) if k > scale_of(z.typ) else y


COMPARE = {
    '=': lambda x, y: x == y, '<>': lambda x, y: x != y, '<': lambda x, y: x < y, '<=': lambda x, y: x <= y, '>': lambda x, y: x > y, '>=': lambda x, y: x >= y,
}


def compared(op, a, z):
    def of(r):
        x, y = alike(r, a, z)
        if op == 'is distinct from':
            return no(same(x, y))
        if op == 'is not distinct from':
            return same(x, y)
        return strict(lambda p, q: (COMPARE[op](number_in(p), number_in(q)), F), x, y)
    return E(f'{a.sql} {op} {z.sql}', 'bool', of, a.lits + z.lits)


def among(a, zs, out):
    def of(r):
        x = either([strict(lambda p, q: (p == q, F), *alike(r, a, z)) for z in zs])
        return no(x) if out else x
    return E(f"{a.sql} {'not in' if out else 'in'} ({', '.join(z.sql for z in zs)})", 'bool', of, sum((z.lits for z in zs), a.lits))


def between(a, lo, hi, out):
    def of(r):
        x = both([compared('>=', a, lo).of(r), compared('<=', a, hi).of(r)])
        return no(x) if out else x
    return E(f"{a.sql} {'not ' if out else ''}between {lo.sql} and {hi.sql}", 'bool', of, a.lits + lo.lits + hi.lits)


def is_null(a, out=False):
    return E(f"{a.sql} is {'not ' if out else ''}null", 'bool', lambda r: (lambda x: V(x.err, F, z3.Not(x.null) if out else x.null))(a.of(r)), a.lits)


def is_truth(a, what, out):
    def of(r):
        x = a.of(r)
        v = z3.And(z3.Not(x.null), x.v if what == 'true' else z3.Not(x.v))
        return V(x.err, F, z3.Not(v) if out else v)
    return E(f"({a.sql}) is {'not ' if out else ''}{what}", 'bool', of, a.lits)


def like(a, prefix, out):
    end = prefix[:-1] + chr(ord(prefix[-1]) + 1)
    def of(r):
        x = strict(lambda v: (z3.And(v >= r[prefix.encode()], v < r[end.encode()]), F), a.of(r))
        return no(x) if out else x
    return E(f"{a.sql} {'not ' if out else ''}like '{prefix}%'", 'bool', of, a.lits + (prefix.encode(), end.encode()))


def arithmetic(op, a, k):
    """With a constant. An INTEGER beside one that fits stays an INTEGER."""
    typ = 'dec' if a.typ == 'dec' else 'big' if 'big' in (a.typ, k.typ) else 'int'
    def f(x, y):
        k0 = int(k.sql)
        v = x + y * (100 if a.typ == 'dec' else 1) if op == '+' else x - y * (100 if a.typ == 'dec' else 1) if op == '-' else x * y if op == '*' else quotient(x, k0) if op == '//' else x - quotient(x, k0) * k0
        return v, outside(v, *RANGE[typ]) if typ in RANGE else F
    return E(f'({a.sql} {op} {k.sql})', typ, lambda r: strict(f, a.of(r), k.of(r)), a.lits)


def added(a, z):
    return E(f'({a.sql} + {z.sql})', 'big', lambda r: strict(lambda x, y: (x + y, outside(x + y, MIN, MAX)), a.of(r), z.of(r)))


def minus(a):
    if a.typ == 'real':
        return E(f'(-{a.sql})', 'real', lambda r: strict(lambda x: (z3.If(x == NAN_KEY, x, -x), F), a.of(r)))
    return E(f'(-{a.sql})', a.typ, lambda r: strict(lambda x: (-x, outside(-x, *RANGE[a.typ]) if a.typ in RANGE else F), a.of(r)))


def size(a):
    def f(x):
        v = z3.If(x < 0, -x, x)
        return v, outside(v, *RANGE[a.typ]) if a.typ in RANGE else F
    return E(f'abs({a.sql})', a.typ, lambda r: strict(f, a.of(r)), a.lits)


def fallback(a, z):
    return E(f'coalesce({a.sql}, {z.sql})', a.typ, lambda r: first([a.of(r), z.of(r)]), a.lits + z.lits)


def case(c, a, z):
    return E(f'case when {c.sql} then {a.sql} else {z.sql} end', a.typ if a.sql != 'null' else z.typ, lambda r: choose([c.of(r), a.of(r), z.of(r)]), c.lits + a.lits + z.lits)


def day_of(a):
    return E(f'{a.sql}::date', 'date', lambda r: strict(lambda x: (x / DAY, F), a.of(r)))


def negated(a):
    return E(f'not ({a.sql})', 'bool', lambda r: no(a.of(r)), a.lits)


def joined(op, xs):
    return E(f' {op} '.join(f'({x.sql})' for x in xs), 'bool', lambda r: (both if op == 'and' else either)([x.of(r) for x in xs]), sum((x.lits for x in xs), ()))


# ---- the engine's expressions, as plans/driver.blood prints them

class X:
    def __init__(s, words):
        s.op, typ, v, w, text, n = (next(words) for _ in range(6))
        s.op = s.op.removeprefix('Op.')
        s.typ, s.v, s.w, s.s = typ.removeprefix('Type.'), int(v), int(w), text_of(text)
        s.args = [X(words) for _ in range(int(n))]

    def texts(s):
        if s.typ == 'Text' and s.op == 'Const':
            yield s.s
        if s.op == 'Like':
            yield from ends_of(s)
        for a in s.args:
            yield from a.texts()

    def scale(s):
        m = re.search(r'scale:(\d+)', s.typ)
        return int(m[1]) if m else 0


def text_of(x):
    return bytes(int(c) for c in x[1:].split(',') if c)


def ends_of(x):
    if not re.fullmatch(rb'[a-z]+%', x.s) or x.w:
        raise Unsupported('LIKE ' + repr(x.s))
    return x.s[:-1], x.s[:-2] + bytes([x.s[-2] + 1])


LIKE_NUMBERS = ('Int', 'Date', 'Timestamp', 'Decimal')
WIDTHS = {0: (-2**7, 2**7 - 1), 1: (-2**15, 2**15 - 1), 2: (-2**31, 2**31 - 1), 3: (MIN, MAX), 4: (-2**127, 2**127 - 1)}


def value(x, rank, names):
    """What an expression of the engine gives."""
    def of(e):
        return value(e, rank, names)
    op, kind = x.op, x.typ.split('{')[0]
    def limited(v):
        return outside(v, MIN, MAX) if kind in ('Int', 'Date', 'Timestamp') else F
    if op == 'Col':
        return COLUMN[names[x.v]]
    if op == 'Null':
        return V(F, T, F if kind == 'Bool' else I(0))
    if op == 'Const':
        if kind == 'Text':
            return V(F, F, I(rank[x.s]))
        if kind == 'Bool':
            return V(F, F, z3.BoolVal(x.v != 0))
        if kind == 'Double':
            return V(F, F, I(real_key(x.v & 2**64 - 1)))
        if kind in LIKE_NUMBERS:
            return V(F, F, I(int(x.s) if x.s else x.v))
        raise Unsupported('constant ' + x.typ)
    if op in ('And', 'Or'):
        return (both if op == 'And' else either)([of(a) for a in x.args])
    if op == 'Not':
        return no(of(x.args[0]))
    if op == 'IsNull':
        a = of(x.args[0])
        return V(a.err, F, a.null)
    if op in ('Eq', 'NotEq', 'Less', 'LessEq', 'Same', 'In'):
        if any(a.scale() != x.args[0].scale() and a.op != 'Null' for a in x.args) or len({a.typ.split('{')[0].replace('Decimal', 'Int') for a in x.args if a.op != 'Null'}) > 1:
            raise Unsupported('comparison of ' + ' and '.join(a.typ for a in x.args))
        a = [of(y) for y in x.args]
        if op == 'Same':
            return same(*a)
        if op == 'In':
            return either([strict(lambda p, q: (p == q, F), a[0], z) for z in a[1:]])
        test = {'Eq': '=', 'NotEq': '<>', 'Less': '<', 'LessEq': '<='}[op]
        return strict(lambda p, q: (COMPARE[test](number_in(p), number_in(q)), F), *a)
    if op == 'Case':
        return choose([of(a) for a in x.args])
    if op == 'Coalesce':
        return first([of(a) for a in x.args])
    if op in ('Add', 'Sub', 'Mul') and kind in LIKE_NUMBERS:
        if op != 'Mul' and any(a.scale() != x.scale() for a in x.args) or op == 'Mul' and sum(a.scale() for a in x.args) != x.scale():
            raise Unsupported('scales of ' + op)
        def f(p, q):
            v = p + q if op == 'Add' else p - q if op == 'Sub' else p * q
            return v, limited(v)
        return strict(f, *[of(a) for a in x.args])
    if op in ('IntDiv', 'Mod') and kind == 'Int' and x.args[1].op == 'Const' and x.args[1].v:
        k = x.args[1].v
        return strict(lambda p: (lambda v: (v, limited(v)))(quotient(p, k) if op == 'IntDiv' else p - quotient(p, k) * k), of(x.args[0]))
    if op == 'Neg' or op == 'Call{0:Func.Abs}':
        def f(p):
            if kind == 'Double':
                return (z3.If(p == NAN_KEY, p, -p) if op == 'Neg' else z3.If(p < 0, -p, p)), F
            v = -p if op == 'Neg' else z3.If(p < 0, -p, p)
            return v, limited(v)
        return strict(f, of(x.args[0]))
    if op == 'Call{0:Func.Maths{0:Maths.Within}}' and x.args[1].op == 'Const':
        return strict(lambda p: (p, outside(p, *WIDTHS[x.args[1].v])), of(x.args[0]))
    if op == 'Like':
        lo, end = ends_of(x)
        return strict(lambda p: (z3.And(p >= rank[lo], p < rank[end]), F), of(x.args[0]))
    if op == 'Cast':
        frm, a = x.args[0].typ.split('{')[0], of(x.args[0])
        up = x.scale() - x.args[0].scale()
        if frm in ('Int', 'Decimal') and kind in ('Int', 'Decimal') and up >= 0:
            digits = re.search(r'precision:(\d+)', x.typ)
            return strict(lambda p: (p * 10**up, outside(p * 10**up, -10**int(digits[1]) + 1, 10**int(digits[1]) - 1) if digits else limited(p)), a)
        if (frm, kind) == ('Date', 'Timestamp'):
            return strict(lambda p: (p * DAY, limited(p * DAY)), a)
        if (frm, kind) == ('Timestamp', 'Date'):
            return strict(lambda p: (p / DAY, F), a)
        raise Unsupported(f'cast from {frm} to {kind}')
    raise Unsupported(op)


# ---- what is proved

# What `zz_folds` in the driver replaces, by number.
FIXED = [('i', 5), ('i', None), ('b', True), ('b', None), ('d', NAN_KEY), ('d', key_of(1.5))]


class Plan:
    """A line of the driver's output."""
    def __init__(s, line):
        s.bound, s.rest, s.applied, s.skips, s.folds, s.none = [], [], [], [], [], False
        for part in line.split('|'):
            what, _, said = part.partition(' ')
            if what == 'names':
                s.names = dict((int(k), v) for k, v in (x.split('=') for x in said.split(',')))
            elif what in ('bound', 'rest'):
                getattr(s, what).append(X(iter(said.split(' '))))
            elif what == 'fold':
                at, k, *words = said.split(' ')
                s.folds.append((int(at), int(k), X(iter(words))))
            elif what in ('range', 'members', 'oneof'):
                s.applied.append((what, said.split(' ')))
            elif what == 'other':
                s.none = True
            else:
                s.skips.append((what, said.split(' ')))

    def texts(s):
        for e in s.bound + s.rest + [x for *_, x in s.folds]:
            yield from e.texts()
        for what, w in s.applied + s.skips:
            if what == 'oneof':
                yield from map(text_of, w[1].split(';'))
            if what == 'within':
                for r in w[2].split(';'):
                    yield from (text_of(x) for x in r.split(':')[:2] if x != '-')
            if what == 'holds':
                yield text_of(w[1])


def in_ranges(text, names):
    out = []
    for lists in text.split(';'):
        all_ = []
        for r in lists.split(','):
            c, lo, hi, or_null = r.split(':')
            x = COLUMN[names[int(c)]]
            v = number_in(x.v)
            all_.append(z3.Or(z3.And(z3.Not(x.null), v >= int(lo), v <= int(hi)), z3.And(x.null, or_null == '1')))
        out.append(z3.And(*all_))
    return z3.Or(*out)


def questions(cond, line):
    """What must not be possible, by name."""
    p = Plan(line)
    texts = sorted({*cond.lits, *p.texts(), b''})
    # No text is between one and the same with a zero byte at its end.
    rank = {b'': 0}
    for x, y in itertools.pairwise(texts):
        rank[y] = rank[x] + (1 if y == x + b'\0' else 10)
    sql = cond.of(rank)
    bound = both([value(e, rank, p.names) for e in p.bound])
    keeps = [z3.Not(p.none)] if p.none else []
    for what, w in p.applied:
        x = COLUMN[p.names[int(w[0])]]
        v = number_in(x.v)
        keeps.append(z3.Not(x.null))
        if what == 'range':
            keeps += [v >= int(w[1]), v <= int(w[2])] + ([v != int(w[3])] if w[3] != '-' else [])
        elif what == 'members':
            keeps.append(z3.Or(*[v == int(k) for k in w[1].split(',') if k]))
        else:
            keeps.append(z3.Or(*[v == rank[text_of(k)] for k in w[1].split(';')]))
    if p.none:
        keeps = [F]
    scan = z3.And(*keeps) if keeps else T
    rest = both([value(e, rank, p.names) for e in p.rest]) if p.rest else V(F, F, T)
    kept = z3.And(scan, true(rest))
    fine = z3.Not(sql.err)
    yield 'binding fails', z3.And(fine, bound.err)
    yield 'binding changes the answer', z3.And(fine, z3.Not(bound.err), true(sql) != true(bound))
    fine = z3.Not(bound.err)
    yield 'the optimized filter fails', z3.And(fine, scan, rest.err)
    yield 'the optimized filter differs', z3.And(fine, true(bound) != kept)
    for at, k, e in p.folds:
        name, v = FIXED[k]
        x, a, z = COLUMN[name], value(p.bound[at], rank, p.names), value(e, rank, p.names)
        there = x.null if v is None else z3.And(z3.Not(x.null), x.v == v)
        yield 'working out constants changes a condition', z3.And(there, z3.Not(a.err), z3.Or(z.err, a.null != z.null, z3.And(z3.Not(a.null), a.v != z.v)))
    for what, w in p.skips:
        if what == 'either':
            ok = in_ranges(w[0], p.names)
        else:
            x = COLUMN[p.names[int(w[0])]]
            if what == 'onlynull':
                ok = x.null
            elif what == 'filled':
                ok = z3.And(z3.Not(x.null), x.v != rank[b''])
            elif what == 'within':
                each = [r.split(':') for r in w[2].split(';')]
                ok = z3.Or(z3.And(x.null, w[1] == '1'), z3.And(z3.Not(x.null), z3.Or(*[z3.And(x.v >= rank[text_of(a)], x.v < rank[text_of(z)] if z != '-' else T) for a, z, _ in each])))
            else:
                raise Unsupported(what)
        yield f'skipping by {what} loses rows', z3.And(fine, kept, z3.Not(ok))


def row_of(model):
    out = {}
    for x in NAMES:
        c = COLUMN[x]
        if z3.is_true(model.eval(c.null, model_completion=True)):
            out[x] = None
        else:
            v = model.eval(c.v, model_completion=True)
            out[x] = z3.is_true(v) if z3.is_bool(v) else v.as_long()
    return out


def prove(job):
    cond, line = CONDITIONS[job], LINES[job]
    if line.startswith('error'):
        return job, 'refused', line, None
    try:
        for what, q in questions(cond, line):
            s = z3.Solver()
            s.set('timeout', 20_000)
            s.add(*LIMITS, q)
            r = s.check()
            if r != z3.unsat:
                return job, 'unknown' if r == z3.unknown else 'false', what, row_of(s.model()) if r == z3.sat else None
    except Unsupported as e:
        return job, 'unsupported', str(e), None
    return job, 'proved', '', None


# ---- conditions

NUMBERS = ['0', '5', '-5', '1', '2147483648', '9223372036854775807', '-9223372036854775808', '9223372036854775808', '5.5', '-0.05', '0.004']
REALS = ['0', '-0.0', '1.5', '-1.5', 'inf', '-inf', 'nan', '5e-324']


def terms():
    i, n, m, d, t, u, s = (col(x) for x in 'inmdtus')
    k = lambda x: number(x)
    whole = [i, n, m, added(i, col('j')), arithmetic('+', i, k('1')), arithmetic('-', i, k('9223372036854775807')), arithmetic('*', i, k('-3')), arithmetic('+', n, k('1')), arithmetic('*', n, k('2')),
             arithmetic('//', i, k('7')), arithmetic('//', i, k('-7')), arithmetic('%', i, k('7')), arithmetic('+', m, k('1')), minus(i), minus(n), minus(m), size(i), size(n), size(m),
             fallback(i, k('0')), fallback(n, k('5')), case(col('b'), i, k('5')), case(compared('>', i, k('3')), i, k('0')), case(is_null(i), k('0'), i), size(arithmetic('+', i, k('1')))]
    return {
        'number': (whole, [k(x) for x in NUMBERS] + [col('j'), col('n')]),
        'real': ([d, size(d), minus(d), fallback(d, real('0')), size(minus(d)), case(col('b'), d, real('nan')), case(compared('<', d, real('0')), minus(d), d)], [real(x) for x in REALS] + [col('e')]),
        'date': ([t, day_of(u), fallback(t, date('1970-01-01'))], [date('1970-01-01'), date('2024-02-29'), date('0001-01-01'), day_of(u), moment('2024-02-29 00:00:00'), moment('2024-02-29 12:00:00')]),
        'moment': ([u], [date('2024-02-29'), moment('2024-02-29 00:00:00'), moment('1969-12-31 23:59:59.999999'), t]),
        'text': ([s, fallback(s, word('')), case(col('b'), s, word('ab'))], [word(x) for x in ('', 'a', 'ab', 'b', 'abc')]),
    }


def atoms():
    out = [col('b'), E('true', 'bool', lambda r: V(F, F, T)), E('false', 'bool', lambda r: V(F, F, F)), null('bool')]
    ops = [*COMPARE, 'is distinct from', 'is not distinct from']
    for xs, ks in terms().values():
        for x in xs:
            for z in ks:
                if x.sql == z.sql:
                    continue
                for op in ops:
                    out.append(compared(op, x, z))
                    out.append(compared(op, z, x))
            for z in ks[:3]:
                for w in ks[1:5]:
                    out += [between(x, z, w, False), between(x, z, w, True)]
            for out_ in (False, True):
                same_type = [z for z in ks if z.sql not in NAMES]
                out += [among(x, same_type[:n], out_) for n in (1, 2, 4)]
                out += [among(x, [same_type[0], null(x.typ)], out_), among(x, [same_type[1], same_type[1]], out_), is_null(x, out_)]
    for x in terms()['text'][0]:
        out += [like(x, p, o) for p in ('a', 'ab') for o in (False, True)]
    out += [compared(op, col('b'), z) for op in ops for z in (col('c'), out[1], out[2])]
    # Conditions that are known from the start.
    known = [case(k, a, z) for k in out[1:4] for a in (col('b'), null('bool')) for z in (col('c'), out[1], out[2])]
    # And conditions that are, once a column's value is.
    five, larger = compared('=', col('i'), number('5')), compared('>', col('i'), number('3'))
    out += known + [joined('and', [five, case(joined('and', [larger, k]), a, z)]) for k in out[1:4] for a in (col('b'), null('bool')) for z in (col('c'), out[1], out[2])]
    return out


def wrapped(a, b, c):
    """Ways of putting conditions together."""
    t, f, u = (E(x, 'bool', (lambda v: lambda r: v)(v)) for x, v in (('true', V(F, F, T)), ('false', V(F, F, F)), ('null', V(F, T, F))))
    return [negated(a), joined('and', [a, b]), joined('or', [a, b]), joined('or', [a, b, c]), joined('and', [a, b, c]), negated(joined('and', [a, b])), negated(joined('or', [a, b])),
            joined('or', [joined('and', [a, b]), joined('and', [a, c])]), joined('and', [joined('or', [a, b]), joined('or', [a, c])]), joined('or', [a, joined('and', [a, b])]),
            case(a, t, f), case(a, f, t), case(a, b, f), case(a, b, t), case(a, f, b), case(a, t, b), case(a, u, b), case(a, b, u), case(a, b, c),
            fallback(E(f'({a.sql})', 'bool', a.of, a.lits), f), fallback(E(f'({a.sql})', 'bool', a.of, a.lits), t), negated(fallback(E(f'({a.sql})', 'bool', a.of, a.lits), f)),
            *(is_truth(a, w, o) for w in ('true', 'false') for o in (False, True)), is_null(E(f'({a.sql})', 'bool', a.of, a.lits)), negated(negated(a))]


def conditions(n, seed):
    rng = random.Random(seed)
    base = atoms()
    out = list(base)
    # The same columns often, so that parts of a condition say something about each other.
    by_column = {x: [a for a in base if re.search(rf'\b{x}\b', a.sql)] for x in NAMES}
    plain = {x: [a for a in v if '(' not in a.sql and 'case' not in a.sql] or v for x, v in by_column.items()}
    for _ in range(n):
        pool = rng.choice([base, by_column[rng.choice(NAMES)], plain[rng.choice(NAMES)], plain[rng.choice('idmst')], plain[rng.choice('idmst')]])
        parts = [rng.choice(pool) for _ in range(3)]
        for _ in range(rng.choice([1, 1, 2, 3])):
            parts[rng.randrange(3)] = rng.choice(wrapped(*parts))
            parts[0] = rng.choice(wrapped(*parts))
        if len(parts[0].sql) < 1500:
            out.append(parts[0])
    return out


# ---- running it

def copy(into, name, driver):
    """Copies the packages, with `driver` as the main function of package `name`."""
    for x in ('pkg', 'apps'):
        shutil.copytree(ROOT / x, into / x, ignore=shutil.ignore_patterns('.blood', '*_tests.blood', 'node_modules'))
    for x in ('workspace.blood', 'package.lock'):
        shutil.copy(ROOT / x, into)
    if (ROOT / '.blood' / 'pkgs').exists():
        shutil.copytree(ROOT / '.blood' / 'pkgs', into / '.blood' / 'pkgs', symlinks=True)
    shutil.copy(driver, into / 'pkg' / name / 'zz_driver.blood')
    p = into / 'pkg' / name / 'package.blood'
    text = p.read_text()
    p.write_text(text[:text.rindex('}')].rstrip().rstrip(',') + f'\n    entry: "{name}.main"\n}}\n')


def compile_driver(into, name):
    r = subprocess.run(['blood', 'build', f'{name}.main', '--release', '-o', 'driver'], cwd=into, capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout + r.stderr)
    return into / 'driver'


def literal(x, v):
    if v is None:
        return 'NULL'
    if x in 'bc':
        return str(v).lower()
    if x in 'de':
        bits = NAN_KEY if v == NAN_KEY else v if v >= 0 else -v | 1 << 63
        f = struct.unpack('<d', struct.pack('<Q', bits))[0]
        return f"'{f!r}'::double"
    if x == 'm':
        return f"{'-' if v < 0 else ''}{abs(v) // 100}.{abs(v) % 100:02}"
    if x == 't':
        return f"(date '1970-01-01' + ({v}))"
    if x == 'u':
        return f'make_timestamp({v})'
    return f'({v})' if x != 's' else f"'?{v}'"


def replay(binary, cond, row):
    """The engine's answer for a table of that one row, and the same for the condition as a value, which no filter sees."""
    if any(row[x] is not None and x == 's' for x in NAMES if re.search(rf'\b{x}\b', cond.sql)):
        return 'not replayed: a text'
    with tempfile.TemporaryDirectory() as d:
        types = dict(i='BIGINT', j='BIGINT', n='INTEGER', d='DOUBLE', e='DOUBLE', b='BOOLEAN', c='BOOLEAN', m='DECIMAL(9,2)', t='DATE', u='TIMESTAMP', s='VARCHAR')
        said = []
        for sql in [f"CREATE TABLE f ({', '.join(f'{x} {t}' for x, t in types.items())})",
                    f"INSERT INTO f VALUES ({', '.join(literal(x, row[x]) if re.search(rf'\\b{x}\\b', cond.sql) else 'NULL' for x in NAMES)})",
                    f'SELECT count(*) FROM f WHERE {cond.sql}', f'SELECT {cond.sql} FROM f']:
            r = subprocess.run([binary, '--no-init', '--folder', d, sql], capture_output=True, text=True)
            said.append(r.stdout.split('\n')[1] if r.returncode == 0 and sql.startswith('SELECT') else r.stderr.strip()[:150] if r.returncode else '')
        return f'rows kept: {said[2]}, the condition as a value: {said[3]} {said[0]} {said[1]}'


CONDITIONS, LINES = [], []


def run(driver, conds, binary, quiet=False):
    global CONDITIONS, LINES
    CONDITIONS = conds
    with tempfile.NamedTemporaryFile('w', suffix='.txt') as f:
        f.write('\n'.join(c.sql for c in conds))
        f.flush()
        r = subprocess.run([driver, f.name], capture_output=True, text=True)
    LINES = r.stdout.splitlines()
    if quiet and r.returncode:
        return 'the planner stops: ' + r.stderr.strip().split('\n')[0]
    if len(LINES) != len(conds):
        sys.exit(f'{len(LINES)} plans for {len(conds)} conditions\n{r.stderr[-2000:]}')
    count, why = dict.fromkeys(('proved', 'false', 'unknown', 'unsupported', 'refused'), 0), {}
    with multiprocessing.Pool() as pool:
        for job, what, said, row in pool.imap_unordered(prove, range(len(conds)), 8):
            count[what] += 1
            if what in ('unsupported', 'refused'):
                why[said[:90]] = why.get(said[:90], 0) + 1
            elif what == 'false' and quiet:
                return f'{said}: {conds[job].sql}'
            elif what != 'proved':
                used = {x: v for x, v in (row or {}).items() if re.search(rf'\b{x}\b', conds[job].sql)}
                print(f'{what}: {said}\n    {conds[job].sql}\n    {used}', flush=True)
                if row and binary:
                    print('    ' + replay(binary, conds[job], row), flush=True)
    if quiet:
        return None
    for k, n in sorted(why.items(), key=lambda x: -x[1])[:20]:
        print(f'{n:6} left out: {k}')
    return count


def seeded(into, conds):
    """Puts each bug of plans/breaks.txt into the copy of the engine. Fails if the planner's output can still be proved right."""
    copy(into, 'engine', HERE / 'plans' / 'driver.blood')
    missed = total = 0
    for part in (HERE / 'plans' / 'breaks.txt').read_text().split('\n\n'):
        lines = [x for x in part.splitlines() if x and not x.startswith('#')]
        if not lines:
            continue
        old, new = '\n'.join(lines[1:]).split('\n=>\n')
        f = into / 'pkg' / lines[0]
        text = f.read_text()
        if text.count(old) != 1:
            sys.exit(f'{lines[0]} has {text.count(old)} places like: {old}')
        f.write_text(text.replace(old, new))
        found = run(compile_driver(into, 'engine'), conds, None, quiet=True)
        f.write_text(text)
        total += 1
        missed += not found
        print(f'{"found" if found else "MISSED":8} {lines[0]}: {old.strip()[:90]}\n         {found or ""}', flush=True)
    print(f'{total - missed} of {total} seeded bugs found')
    return 1 if missed else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--random', type=int, default=4000, help='how many conditions to put together at random, besides the simple ones')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--driver', help='a driver that is already built')
    ap.add_argument('--iceblood', help='the engine, to run counterexamples on')
    ap.add_argument('--breaks', action='store_true', help='check that seeded bugs are found')
    ap.add_argument('-k', default='', help='only conditions with this text')
    a = ap.parse_args()
    conds = [c for c in conditions(a.random, a.seed) if a.k in c.sql]
    with tempfile.TemporaryDirectory() as tmp:
        if a.breaks:
            return seeded(pathlib.Path(tmp), conds)
        if not a.driver:
            copy(pathlib.Path(tmp), 'engine', HERE / 'plans' / 'driver.blood')
        count = run(a.driver or compile_driver(pathlib.Path(tmp), 'engine'), conds, a.iceblood)
    print(', '.join(f'{n} {k}' for k, n in count.items()))
    return 1 if count['false'] or count['unknown'] else 0


if __name__ == '__main__':
    sys.exit(main())
