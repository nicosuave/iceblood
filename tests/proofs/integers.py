"""Bit-vector formulas as linear arithmetic over the integers, for proofs about divisions by constants.

Bit-blasting needs forever to show that x / 86400000000 grows with x; the simplex method does it at once. The translation is
exact: a sum or a product by a constant that may leave its range gets a variable for the multiple of 2^n that it wraps by. What
has no such form, such as the xor of two variables, raises `NotLinear`.
"""
import z3


class NotLinear(Exception):
    pass


class Integers:
    """Translates terms to signed integers and collects what is known of the variables it makes."""

    def __init__(self):
        self.known, self.terms, self.bools, self.keep, self.count = [], {}, {}, [], 0

    def new(self, low, high):
        self.count += 1
        v = z3.Int(f'n!{self.count}')
        if low is not None:
            self.known += [v >= low, v <= high]
        return v

    def wrap(self, x, low, high, n):
        """`x`, known to lie in low..high, brought into the n bits of a signed number."""
        least, most = -(1 << (n - 1)), (1 << (n - 1)) - 1
        if low >= least and high <= most:
            return x, low, high
        size = 1 << n
        k = self.new((low - least) // size, (high - least) // size)
        r = x - k * size
        self.known += [r >= least, r <= most]
        return r, least, most

    def unsigned(self, t, n):
        x, low, high = self.term(t)
        if low >= 0:
            return x, low, high
        if high < 0:
            return x + (1 << n), low + (1 << n), high + (1 << n)
        return z3.If(x < 0, x + (1 << n), x), 0, max(high, (1 << n) - 1)

    def divided(self, x, low, high, c):
        """Quotient and rest of a division by c > 0 that rounds down."""
        if low >= 0 and high < c:
            return (z3.IntVal(0), 0, 0), (x, low, high)
        key = (x.get_id(), c)
        got = self.terms.get(('div', key))
        if got is None:
            q, r = self.new(low // c, high // c), self.new(0, c - 1)
            self.known.append(x == q * c + r)
            self.keep.append(x)
            got = self.terms['div', key] = ((q, low // c, high // c), (r, 0, c - 1))
        return got

    def term(self, t):
        """A signed integer and bounds of it."""
        got = self.terms.get(t.get_id())
        if got is None:
            got = self.terms[t.get_id()] = self.make(t)
            self.keep.append(t)
        return got

    def make(self, t):
        n, k, a = t.size(), t.decl().kind(), t.children()
        least, most = -(1 << (n - 1)), (1 << (n - 1)) - 1
        if z3.is_bv_value(t):
            v = t.as_signed_long()
            return z3.IntVal(v), v, v
        if k == z3.Z3_OP_UNINTERPRETED:
            return self.new(least, most), least, most
        if k == z3.Z3_OP_BADD:
            x, low, high = self.term(a[0])
            for b in a[1:]:
                y, l, h = self.term(b)
                x, low, high = x + y, low + l, high + h
            return self.wrap(x, low, high, n)
        if k == z3.Z3_OP_BSUB:
            (x, l1, h1), (y, l2, h2) = self.term(a[0]), self.term(a[1])
            return self.wrap(x - y, l1 - h2, h1 - l2, n)
        if k == z3.Z3_OP_BNEG:
            x, l, h = self.term(a[0])
            return self.wrap(-x, -h, -l, n)
        if k == z3.Z3_OP_BNOT:
            x, l, h = self.term(a[0])
            return -x - 1, -h - 1, -l - 1
        if k == z3.Z3_OP_BMUL and len(a) == 2:
            if z3.is_bv_value(a[1]):
                a = [a[1], a[0]]
            if not z3.is_bv_value(a[0]):
                raise NotLinear('product')
            c = a[0].as_signed_long()
            x, l, h = self.term(a[1])
            return self.wrap(x * c, min(l * c, h * c), max(l * c, h * c), n)
        if k == z3.Z3_OP_ITE:
            (x, l1, h1), (y, l2, h2) = self.term(a[1]), self.term(a[2])
            return z3.If(self.formula(a[0]), x, y), min(l1, l2), max(h1, h2)
        if k == z3.Z3_OP_SIGN_EXT:
            return self.term(a[0])
        if k == z3.Z3_OP_ZERO_EXT:
            return self.unsigned(a[0], a[0].size())
        if k == z3.Z3_OP_CONCAT:
            x, l, h = self.term(a[0])
            for b in a[1:]:
                y, l2, h2 = self.unsigned(b, b.size())
                x, l, h = x * (1 << b.size()) + y, l * (1 << b.size()) + l2, h * (1 << b.size()) + h2
            return x, l, h
        if k == z3.Z3_OP_EXTRACT:
            high, low = t.params()
            x, l, h = self.term(a[0])
            if low:
                x, l, h = self.divided(x, l, h, 1 << low)[0]
            if low + n == a[0].size() or (l >= least and h <= most):
                return x, l, h
            x, l, h = self.divided(x, l, h, 1 << n)[1]
            return z3.If(x > most, x - (1 << n), x), least, most
        if k in (z3.Z3_OP_BLSHR, z3.Z3_OP_BASHR) and z3.is_bv_value(a[1]) and a[1].as_long() < n:
            x, l, h = self.unsigned(a[0], n) if k == z3.Z3_OP_BLSHR else self.term(a[0])
            q, l, h = self.divided(x, l, h, 1 << a[1].as_long())[0]
            return self.wrap(q, l, h, n)
        if k == z3.Z3_OP_BSHL and z3.is_bv_value(a[1]) and a[1].as_long() < n:
            c = 1 << a[1].as_long()
            x, l, h = self.term(a[0])
            return self.wrap(x * c, l * c, h * c, n)
        if k in (z3.Z3_OP_BUDIV, z3.Z3_OP_BUREM, z3.Z3_OP_BUDIV_I, z3.Z3_OP_BUREM_I) and z3.is_bv_value(a[1]) and a[1].as_long():
            x, l, h = self.unsigned(a[0], n)
            q, r = self.divided(x, l, h, a[1].as_long())
            return self.wrap(*(q if k in (z3.Z3_OP_BUDIV, z3.Z3_OP_BUDIV_I) else r), n)
        raise NotLinear(t.decl().name())

    def formula(self, f):
        got = self.bools.get(f.get_id())
        if got is None:
            got = self.bools[f.get_id()] = self.make_formula(f)
            self.keep.append(f)
        return got

    def make_formula(self, f):
        k, a = f.decl().kind(), f.children()
        if z3.is_true(f) or z3.is_false(f) or k == z3.Z3_OP_UNINTERPRETED:
            return f
        if k in (z3.Z3_OP_AND, z3.Z3_OP_OR, z3.Z3_OP_NOT, z3.Z3_OP_IMPLIES, z3.Z3_OP_XOR, z3.Z3_OP_ITE) or (k in (z3.Z3_OP_EQ, z3.Z3_OP_DISTINCT) and z3.is_bool(a[0])):
            return f.decl()(*[self.formula(x) for x in a]) if k not in (z3.Z3_OP_AND, z3.Z3_OP_OR) else (z3.And if k == z3.Z3_OP_AND else z3.Or)(*[self.formula(x) for x in a])
        if not a or not z3.is_bv(a[0]):
            raise NotLinear(f.decl().name())
        if k in (z3.Z3_OP_ULT, z3.Z3_OP_ULEQ, z3.Z3_OP_UGT, z3.Z3_OP_UGEQ):
            x, y = (self.unsigned(b, b.size())[0] for b in a)
        else:
            x, y = (self.term(b)[0] for b in a)
        if k == z3.Z3_OP_EQ: return x == y
        if k == z3.Z3_OP_DISTINCT and len(a) == 2: return x != y
        if k in (z3.Z3_OP_ULT, z3.Z3_OP_SLT): return x < y
        if k in (z3.Z3_OP_ULEQ, z3.Z3_OP_SLEQ): return x <= y
        if k in (z3.Z3_OP_UGT, z3.Z3_OP_SGT): return x > y
        if k in (z3.Z3_OP_UGEQ, z3.Z3_OP_SGEQ): return x >= y
        raise NotLinear(f.decl().name())


def check(facts, timeout_ms):
    """z3.unsat if no values satisfy all of `facts`, z3.sat if some do, and z3.unknown if that can't be told here."""
    n = Integers()
    out, all_said = [], True
    for f in facts:
        try:
            out.append(n.formula(f))
        except NotLinear:
            # Without a fact more values are left, so none left is still an answer.
            all_said = False
    s = z3.Solver()
    s.set('timeout', timeout_ms)
    s.add(*n.known, *out)
    r = s.check()
    return r if r == z3.unsat or all_said else z3.unknown
