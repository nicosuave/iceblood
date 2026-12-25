"""A symbolic executor for the LLVM IR that Blood emits.

It runs a function on arguments that stand for every value of their type and follows every path that some value takes. Z3
decides which branches are feasible. A path ends with a result, a trap, or a fault: an access outside of an allocation or after
its release, a violated `llvm.assume`, division by zero, `unreachable`. So "every path returns true" is a proof about the
compiled function, within the bounds of what its arguments build, such as the length of a list.

Replaced by models: the allocator (fresh blocks at distinct addresses, never reused), and `memcpy`, `memset` and the other
intrinsics. Flags such as `nsw` that would make a result poison are ignored: arithmetic wraps, as it does on the machines we
build for. What isn't known here raises `Unknown`, so it never counts as proven.
"""
import re
import z3

import integers

MASK = {n: (1 << n) - 1 for n in range(1, 513)}


class Unknown(Exception):
    """Something that the executor doesn't model."""


class Fault(Exception):
    """The end of a path in something other than a result."""


# ---------------------------------------------------------------- parsing

TOKEN = re.compile(r'''\s*(?:
    (?P<str>c?"(?:[^"\\]|\\.)*") |
    (?P<local>%(?:"[^"]*"|[-\w.$]+)) |
    (?P<global>@(?:"[^"]*"|[-\w.$]+)) |
    (?P<meta>!(?:"[^"]*"|[-\w.$]*)) |
    (?P<attr>\#\d+) |
    (?P<num>-?\d+(?:\.\d+(?:e[+-]?\d+)?)?(?![\w.])|0x[0-9A-Fa-f]+) |
    (?P<dots>\.\.\.) |
    (?P<word>[A-Za-z_][\w.]*) |
    (?P<punct>[=,(){}\[\]<>*:|])
)''', re.X)


def tokens(text):
    out, at = [], 0
    while at < len(text):
        m = TOKEN.match(text, at)
        if not m:
            if text[at:].strip() == '' or text[at:].lstrip().startswith(';'):
                break
            raise Unknown('token: ' + text[at:at + 60])
        out.append((m.lastgroup, m.group(m.lastgroup)))
        at = m.end()
    out.append(('end', ''))
    return out


INT = re.compile(r'i(\d+)$')


class Reader:
    def __init__(self, module, toks):
        self.m, self.t, self.i = module, toks, 0

    def peek(self, k=0):
        return self.t[min(self.i + k, len(self.t) - 1)][1]

    def kind(self):
        return self.t[self.i][0]

    def next(self):
        self.i += 1
        return self.t[self.i - 1][1]

    def eat(self, word):
        if self.peek() == word:
            self.i += 1
            return True
        return False

    def need(self, word):
        if not self.eat(word):
            raise Unknown(f'expected {word}, got {[x[1] for x in self.t[max(0, self.i - 6):self.i + 6]]}')

    def type(self):
        w = self.next()
        m = INT.match(w)
        if m:
            t = ('i', int(m[1]))
        elif w == 'ptr':
            t = ('p',)
        elif w == 'void':
            t = ('v',)
        elif w in ('double', 'float'):
            t = ('f', 64 if w == 'double' else 32)
        elif w in ('metadata', 'label', 'token'):
            t = (w,)
        elif w == '[':
            n = int(self.next()); self.need('x'); e = self.type(); self.need(']')
            t = ('a', n, e)
        elif w == '{':
            t = self.members('}', False)
        elif w == '<':
            if self.peek() == '{':
                self.next(); t = self.members('}', True); self.need('>')
            else:
                n = int(self.next()); self.need('x'); e = self.type(); self.need('>')
                t = ('vec', n, e)
        elif w.startswith('%'):
            t = ('n', w)
        else:
            raise Unknown('type ' + w)
        return self.m.resolve(t)

    def members(self, close, packed):
        ms = []
        while not self.eat(close):
            ms.append(self.type())
            self.eat(',')
        return ('s', tuple(ms), packed)

    def attributes(self):
        """Skips parameter attributes."""
        while self.t[self.i][0] == 'word' and self.peek() not in VALUE_WORDS and not INT.match(self.peek()):
            w = self.next()
            if w == 'align' and self.kind() == 'num':
                self.next()
            elif self.peek() == '(':
                depth = 0
                while True:
                    x = self.next()
                    depth += (x == '(') - (x == ')')
                    if depth == 0:
                        break

    def value(self, t):
        """An operand: ('r', name), or a constant that `const` in Module evaluates."""
        kind, w = self.t[self.i]
        self.i += 1
        if kind == 'local':
            return ('r', w)
        if kind == 'global':
            return ('g', w)
        if kind == 'num':
            if t[0] == 'f':
                return ('fp', w)
            return ('c', int(w, 0) & MASK[t[1]])
        if w == 'true':
            return ('c', 1)
        if w == 'false' or w == 'null':
            return ('c', 0)
        if w in ('zeroinitializer', 'undef', 'poison'):
            return ('zero' if w == 'zeroinitializer' else 'undef', t)
        if kind == 'str':
            return ('bytes', unescape(w[2:-1]))
        if w == 'getelementptr':
            for x in ('inbounds', 'nuw', 'nusw'):
                self.eat(x)
            self.need('(')
            e = self.type(); self.need(',')
            ops = self.typed_list(')')
            return ('gep', e, ops)
        if w in ('ptrtoint', 'inttoptr', 'bitcast', 'trunc', 'zext'):
            self.need('('); a = self.type(); v = self.value(a); self.need('to'); b = self.type(); self.need(')')
            return ('cast', w, a, v, b)
        if w in ('sub', 'add', 'xor'):
            for x in ('nuw', 'nsw'):
                self.eat(x)
            self.need('(')
            (a, x), (_, y) = self.typed_list(')')
            return ('op', w, a, x, y)
        if w in ('{', '[', '<'):
            if w == '<' and self.eat('{'):
                vs = self.typed_list('}'); self.need('>')
                return ('agg', vs)
            return ('agg', self.typed_list({'{': '}', '[': ']', '<': '>'}[w]))
        if w == 'dso_local_equivalent' or w == 'no_cfi':
            return self.value(t)
        raise Unknown('value ' + w)

    def typed_list(self, close):
        out = []
        while not self.eat(close):
            self.eat('inrange')
            t = self.type()
            self.attributes()
            out.append((t, self.value(t)))
            self.eat(',')
        return out


VALUE_WORDS = {'true', 'false', 'null', 'zeroinitializer', 'undef', 'poison', 'getelementptr', 'ptrtoint', 'inttoptr', 'bitcast',
               'trunc', 'zext', 'sub', 'add', 'xor', 'c', 'dso_local_equivalent', 'no_cfi'}


def unescape(s):
    out, i = bytearray(), 0
    while i < len(s):
        if s[i] == '\\':
            if s[i + 1] == '\\':
                out.append(92); i += 2
            else:
                out.append(int(s[i + 1:i + 3], 16)); i += 3
        else:
            out += s[i].encode('latin1'); i += 1
    return bytes(out)


class Module:
    def __init__(self, text):
        self.types, self.raw, self.funs, self.globals, self.sizes = {}, {}, {}, {}, {}
        self.bodies = {}
        body = None
        for line in text.split('\n'):
            if body is not None:
                if line == '}':
                    body = None
                else:
                    body.append(line)
            elif line.startswith('define'):
                name = re.search(r'@("[^"]*"|[-\w.$]+)\(', line)
                body = []
                self.bodies['@' + name[1]] = (line, body)
            elif line.startswith('%'):
                name, _, t = line.partition(' = type ')
                self.raw[name] = t
            elif line.startswith('@'):
                name, _, rest = line.partition(' = ')
                self.globals[name] = rest
        for name in self.raw:
            self.resolve(('n', name))

    def resolve(self, t):
        if t[0] == 'n':
            if t[1] not in self.types:
                self.types[t[1]] = Reader(self, tokens(self.raw[t[1]])).type() if self.raw[t[1]] != 'opaque' else ('opaque',)
            return self.types[t[1]]
        return t

    def layout(self, t):
        """Size and alignment in bytes."""
        got = self.sizes.get(t)
        if got:
            return got
        k = t[0]
        if k == 'i' or k == 'f':
            n = max(1, (t[1] + 7) // 8)
            p = 1
            while p < n:
                p *= 2
            r = (p, min(p, 16))
        elif k == 'p':
            r = (8, 8)
        elif k == 'a':
            s, a = self.layout(t[2]); r = (s * t[1], a)
        elif k == 'vec':
            s, _ = self.layout(t[2]); r = (s * t[1], s * t[1]) if t[2] != ('i', 1) else ((t[1] + 7) // 8,) * 2
        elif k == 's':
            at, al = 0, 1
            for m in t[1]:
                s, a = self.layout(m)
                a = 1 if t[2] else a
                at = (at + a - 1) // a * a + s
                al = max(al, a)
            r = ((at + al - 1) // al * al, al)
        else:
            raise Unknown('layout of ' + str(t))
        self.sizes[t] = r
        return r

    def field(self, t, i):
        if t[0] in ('a', 'vec'):
            return t[2], self.layout(t[2])[0] * i
        at = 0
        for k, m in enumerate(t[1]):
            s, a = self.layout(m)
            a = 1 if t[2] else a
            at = (at + a - 1) // a * a
            if k == i:
                return m, at
            at += s
        raise Unknown('field')

    def function(self, name):
        f = self.funs.get(name)
        if f is None:
            if name not in self.bodies:
                return None
            f = self.funs[name] = Function(self, *self.bodies[name])
        return f


LABEL = re.compile(r'^("[^"]*"|[-\w.$]+):')


class Function:
    def __init__(self, module, head, lines):
        r = Reader(module, tokens(head[head.index('('):] if '@"' not in head else head[head.index('(', head.index('"', head.index('@"') + 2)):]))
        r.need('(')
        self.params = []
        while not r.eat(')'):
            t = r.type()
            r.attributes()
            self.params.append((t, r.next() if r.kind() == 'local' else None))
            r.eat(',')
        self.blocks = {}
        now = None
        joined = []
        for line in lines:
            # A switch goes over several lines.
            if joined and joined[-1].count('[') > joined[-1].count(']'):
                joined[-1] += ' ' + line
            else:
                joined.append(line)
        for line in joined:
            if not line.strip() or line.lstrip().startswith(';'):
                continue
            m = LABEL.match(line)
            if m:
                now = self.blocks[  '%' + m[1]] = []
                continue
            if now is None:
                now = self.blocks['%0'] = []
            now.append(parse_instruction(module, line))
        self.first = next(iter(self.blocks))
        self.name = head


FLAGS = ('nuw', 'nsw', 'exact', 'disjoint', 'nneg', 'fast', 'nnan', 'ninf', 'nsz', 'arcp', 'contract', 'afn', 'reassoc', 'samesign')
BINARY = {'add', 'sub', 'mul', 'udiv', 'sdiv', 'urem', 'srem', 'shl', 'lshr', 'ashr', 'and', 'or', 'xor',
          'fadd', 'fsub', 'fmul', 'fdiv', 'frem'}
CASTS = {'zext', 'sext', 'trunc', 'ptrtoint', 'inttoptr', 'bitcast', 'uitofp', 'sitofp', 'fptoui', 'fptosi', 'fpext', 'fptrunc'}


def parse_instruction(m, line):
    r = Reader(m, tokens(line))
    out = None
    if r.kind() == 'local' and r.peek(1) == '=':
        out = r.next(); r.next()
    op = r.next()
    if op in ('tail', 'musttail', 'notail'):
        op = r.next()
    if op in BINARY:
        while r.peek() in FLAGS:
            r.next()
        t = r.type(); a = r.value(t); r.need(','); b = r.value(t)
        return (op, out, t, a, b)
    if op in ('icmp', 'fcmp'):
        while r.peek() in FLAGS:
            r.next()
        p = r.next(); t = r.type(); a = r.value(t); r.need(','); b = r.value(t)
        return (op, out, p, t, a, b)
    if op in CASTS:
        while r.peek() in FLAGS:
            r.next()
        t = r.type(); a = r.value(t); r.need('to')
        return ('cast', out, op, t, a, r.type())
    if op == 'load':
        for x in ('volatile', 'atomic'):
            r.eat(x)
        t = r.type(); r.need(','); r.type()
        return (op, out, t, r.value(('p',)))
    if op == 'store':
        for x in ('volatile', 'atomic'):
            r.eat(x)
        t = r.type(); v = r.value(t); r.need(','); r.type()
        return (op, None, t, v, r.value(('p',)))
    if op == 'getelementptr':
        while r.peek() in ('inbounds', 'nuw', 'nusw'):
            r.next()
        e = r.type(); r.need(',')
        ops = []
        while True:
            t = r.type(); ops.append((t, r.value(t)))
            if not (r.peek() == ',' and not r.peek(1).startswith('!')):
                break
            r.next()
        return (op, out, e, ops)
    if op == 'select':
        ops = []
        while len(ops) < 3:
            t = r.type(); ops.append((t, r.value(t))); r.eat(',')
        return (op, out, ops[1][0], ops[0], ops[1][1], ops[2][1])
    if op == 'br':
        if r.eat('label'):
            return ('jump', None, r.next())
        r.type(); c = r.value(('i', 1)); r.need(','); r.need('label'); a = r.next(); r.need(','); r.need('label')
        return ('br', None, c, a, r.next())
    if op == 'switch':
        t = r.type(); v = r.value(t); r.need(','); r.need('label'); other = r.next(); r.need('[')
        arms = []
        while not r.eat(']'):
            r.type(); k = r.value(t); r.need(','); r.need('label'); arms.append((k[1], r.next()))
        return (op, None, t, v, other, arms)
    if op == 'phi':
        t = r.type()
        arms = {}
        while True:
            r.need('['); v = r.value(t); r.need(','); arms[r.next()] = v; r.need(']')
            if not (r.peek() == ',' and r.peek(1) == '['):
                break
            r.next()
        return (op, out, t, arms)
    if op == 'call':
        while r.peek() in ('fastcc', 'ccc', 'coldcc') or r.peek() in FLAGS:
            r.next()
        while r.kind() == 'word' and not INT.match(r.peek()) and r.peek() not in ('ptr', 'void', 'double', 'float'):
            r.next()
            if r.peek() == '(':
                while r.next() != ')':
                    pass
            elif r.kind() == 'num':
                r.next()
        t = r.type()
        if r.peek() == '(':
            while r.next() != ')':
                pass
        if r.peek() == 'asm':
            return ('asm', out, line)
        f = r.value(('p',)); r.need('(')
        args = []
        while not r.eat(')'):
            a = r.type()
            if a[0] == 'metadata':
                r.next(); r.eat(','); args.append((a, None)); continue
            r.attributes(); args.append((a, r.value(a))); r.eat(',')
        return (op, out, t, f, args)
    if op == 'ret':
        t = r.type()
        return (op, None, t, None if t[0] == 'v' else r.value(t))
    if op == 'extractvalue':
        t = r.type(); v = r.value(t); path = []
        while r.peek() == ',' and not r.peek(1).startswith('!'):
            r.next(); path.append(int(r.next()))
        return (op, out, v, path)
    if op == 'insertvalue':
        t = r.type(); v = r.value(t); r.need(','); e = r.type(); x = r.value(e); path = []
        while r.peek() == ',' and not r.peek(1).startswith('!'):
            r.next(); path.append(int(r.next()))
        return (op, out, t, v, x, path)
    if op == 'alloca':
        t = r.type(); n = ('c', 1)
        if r.peek() == ',' and INT.match(r.peek(1)):
            r.next(); e = r.type(); n = r.value(e)
        return (op, out, t, n)
    if op == 'freeze':
        t = r.type()
        return (op, out, r.value(t), t)
    if op == 'extractelement':
        t = r.type(); v = r.value(t); r.need(','); e = r.type()
        return (op, out, v, r.value(e))
    if op == 'insertelement':
        t = r.type(); v = r.value(t); r.need(','); e = r.type(); x = r.value(e); r.need(','); k = r.type()
        return (op, out, t, v, x, r.value(k))
    if op == 'shufflevector':
        t = r.type(); a = r.value(t); r.need(','); r.type(); b = r.value(t); r.need(','); k = r.type()
        return (op, out, t, a, b, k, r.value(k))
    if op in ('unreachable', 'fence'):
        return (op, None)
    # An instruction that no proof reaches doesn't matter.
    return ('unknown', out, line.strip()[:120])


# ---------------------------------------------------------------- values
# An i1 is 0, 1 or a z3 Bool; a wider integer or a pointer is an int or a z3 BitVec; a double is a BitVec of its bits;
# a vector, array or struct is a tuple.

def is_const(x):
    return type(x) is int


def bv(x, n):
    if type(x) is int:
        return z3.BitVecVal(x, n)
    if z3.is_bool(x):
        return z3.If(x, z3.BitVecVal(1, n), z3.BitVecVal(0, n))
    return x


def as_bool(x):
    if type(x) is int:
        return z3.BoolVal(x & 1 == 1)
    if z3.is_bool(x):
        return x
    return x == 1


def norm(x):
    if type(x) is int or type(x) is tuple:
        return x
    x = z3.simplify(x)
    if z3.is_bv_value(x):
        return x.as_long()
    if z3.is_true(x):
        return 1
    if z3.is_false(x):
        return 0
    return x


def signed(x, n):
    return x - (1 << n) if x >> (n - 1) else x


CMP = {
    'eq': (lambda a, b, n: a == b, lambda a, b: a == b), 'ne': (lambda a, b, n: a != b, lambda a, b: a != b),
    'ult': (lambda a, b, n: a < b, z3.ULT), 'ule': (lambda a, b, n: a <= b, z3.ULE),
    'ugt': (lambda a, b, n: a > b, z3.UGT), 'uge': (lambda a, b, n: a >= b, z3.UGE),
    'slt': (lambda a, b, n: signed(a, n) < signed(b, n), lambda a, b: a < b),
    'sle': (lambda a, b, n: signed(a, n) <= signed(b, n), lambda a, b: a <= b),
    'sgt': (lambda a, b, n: signed(a, n) > signed(b, n), lambda a, b: a > b),
    'sge': (lambda a, b, n: signed(a, n) >= signed(b, n), lambda a, b: a >= b),
}


def compare(p, a, b, n):
    if is_const(a) and is_const(b):
        return int(CMP[p][0](a, b, n))
    if n == 1:
        a, b = as_bool(a), as_bool(b)
        if p == 'eq':
            return norm(a == b)
        if p == 'ne':
            return norm(z3.Xor(a, b))
        a, b = bv(a, 1), bv(b, 1)
    return norm(CMP[p][1](bv(a, n), bv(b, n)))


def tdiv(a, b):
    q = abs(a) // abs(b)
    return -q if (a < 0) != (b < 0) else q


def arith(op, a, b, n):
    m = MASK[n]
    if is_const(a) and is_const(b):
        if op == 'add': return (a + b) & m
        if op == 'sub': return (a - b) & m
        if op == 'mul': return (a * b) & m
        if op == 'and': return a & b
        if op == 'or': return a | b
        if op == 'xor': return a ^ b
        if op == 'shl': return (a << b) & m if b < n else 0
        if op == 'lshr': return a >> b if b < n else 0
        if op == 'ashr': return (signed(a, n) >> min(b, n - 1)) & m
        if op == 'udiv': return a // b
        if op == 'urem': return a % b
        if op == 'sdiv': return tdiv(signed(a, n), signed(b, n)) & m
        if op == 'srem':
            x, y = signed(a, n), signed(b, n)
            return (x - tdiv(x, y) * y) & m
    if n == 1:
        a, b = as_bool(a), as_bool(b)
        if op == 'and': return norm(z3.And(a, b))
        if op == 'or': return norm(z3.Or(a, b))
        if op in ('xor', 'add', 'sub'): return norm(z3.Xor(a, b))
        raise Unknown('i1 ' + op)
    if is_const(b):
        if b == 0 and op in ('add', 'sub', 'or', 'xor', 'shl', 'lshr', 'ashr'): return a
        if b == 0 and op in ('and', 'mul'): return 0
        # A power of two divides by a shift, which solvers like better.
        if b & (b - 1) == 0:
            k = b.bit_length() - 1
            if op == 'mul': return norm(bv(a, n) << k)
            if op == 'udiv': return norm(z3.LShR(bv(a, n), k))
            if op == 'urem': return norm(bv(a, n) & (b - 1))
    x, y = bv(a, n), bv(b, n)
    if op == 'add': r = x + y
    elif op == 'sub': r = x - y
    elif op == 'mul': r = x * y
    elif op == 'and': r = x & y
    elif op == 'or': r = x | y
    elif op == 'xor': r = x ^ y
    elif op == 'shl': r = x << y
    elif op == 'lshr': r = z3.LShR(x, y)
    elif op == 'ashr': r = x >> y
    elif op == 'udiv': r = z3.UDiv(x, y)
    elif op == 'urem': r = z3.URem(x, y)
    elif op == 'sdiv': r = x / y
    elif op == 'srem': r = z3.SRem(x, y)
    else: raise Unknown(op)
    return norm(r)


def choose(c, a, b, t):
    if is_const(c):
        return a if c else b
    if type(a) is tuple:
        ts = t[1] if t[0] == 's' else [t[2]] * t[1]
        return tuple(choose(c, x, y, e) for x, y, e in zip(a, b, ts))
    if t == ('i', 1):
        return norm(z3.If(c, as_bool(a), as_bool(b)))
    n = 64 if t[0] == 'p' else t[1]
    if is_const(a) and is_const(b) and a == b:
        return a
    return norm(z3.If(c, bv(a, n), bv(b, n)))


# ---------------------------------------------------------------- memory

class Block:
    """An allocation: cells by offset, each an (integer or BitVec, size in bytes). Bytes that nobody wrote are free variables."""
    __slots__ = ('base', 'size', 'cells', 'live', 'name')

    def __init__(self, base, size, name):
        self.base, self.size, self.cells, self.live, self.name = base, size, {}, True, name

    def copy(self):
        b = Block(self.base, self.size, self.name)
        b.cells, b.live = dict(self.cells), self.live
        return b


class Memory:
    def __init__(self):
        self.blocks, self.owned, self.top = {}, set(), 1 << 32

    def fork(self):
        m = Memory()
        m.blocks, m.top = dict(self.blocks), self.top
        self.owned = set()
        return m

    def new(self, size, name, align=64):
        base = self.top
        self.top = (base + size + 4096 + 65535) & ~65535
        self.blocks[base >> 16] = b = Block(base, size, name)
        for k in range(base >> 16, self.top >> 16):
            self.blocks[k] = b
        self.owned.add(base)
        return base

    def find(self, a):
        return self.blocks.get(a >> 16)

    def mine(self, b):
        if b.base in self.owned:
            return b
        c = b.copy()
        for k in range(b.base >> 16, (b.base + max(b.size, 1) + 4096 + 65535) >> 16):
            if self.blocks.get(k) is b:
                self.blocks[k] = c
        self.owned.add(b.base)
        return c


def stored(t):
    """The bytes that a load or store of a scalar touches, which are fewer than its place takes for an i56."""
    return 8 if t[0] == 'p' else (t[1] + 7) // 8


def byte_of(cell, k):
    v, _ = cell
    if is_const(v):
        return (v >> (8 * k)) & 255
    return norm(z3.Extract(8 * k + 7, 8 * k, v))


FRESH = [0]


def fresh(n, name='free'):
    FRESH[0] += 1
    return z3.BitVec(f'{name}!{FRESH[0]}', n)


def get(b, at, n):
    c = b.cells.get(at)
    if c is not None and c[1] == n:
        return c[0]
    bytes_ = []
    for i in range(at, at + n):
        for back in range(0, 64):
            c = b.cells.get(i - back)
            if c is not None and c[1] > back:
                bytes_.append(byte_of(c, back))
                break
        else:
            v = fresh(8, 'memory')
            b.cells[i] = (v, 1)
            bytes_.append(v)
    if all(is_const(x) for x in bytes_):
        return sum(x << (8 * k) for k, x in enumerate(bytes_))
    if n == 1:
        return bytes_[0]
    return norm(z3.Concat(*[bv(x, 8) for x in reversed(bytes_)]))


def clear(b, at, n):
    for i in range(at - 63, at + n):
        c = b.cells.get(i)
        if c is None or i + c[1] <= at:
            continue
        del b.cells[i]
        for k in range(c[1]):
            if not at <= i + k < at + n:
                b.cells[i + k] = (byte_of(c, k), 1)


def put(b, at, v, n):
    c = b.cells.get(at)
    if c is None or c[1] != n:
        clear(b, at, n)
    b.cells[at] = (v, n)


# ---------------------------------------------------------------- execution

class Frame:
    __slots__ = ('f', 'regs', 'block', 'at', 'out', 'allocas', 'prev')

    def copy(self):
        g = Frame()
        g.f, g.regs, g.block, g.at, g.out, g.allocas, g.prev = self.f, dict(self.regs), self.block, self.at, self.out, list(self.allocas), self.prev
        return g


class State:
    __slots__ = ('frames', 'mem', 'depth', 'pending', 'steps')

    def fork(self):
        s = State()
        s.frames, s.mem, s.depth, s.pending, s.steps = [f.copy() for f in self.frames], self.mem.fork(), self.depth, None, self.steps
        return s


def value_in(model, a):
    """An argument's value in a model of Z3's."""
    if is_const(a):
        return a
    v = model.eval(a, model_completion=True)
    return int(z3.is_true(v)) if z3.is_bool(v) else v.as_long()


class Result:
    def __init__(self):
        self.paths, self.queries, self.counterexample, self.why = 0, 0, None, None


class Executor:
    """Runs functions of a module. `models` maps the start of a function's name to a Python function that stands for it."""

    def __init__(self, module, models=None, max_steps=2_000_000, timeout_ms=120_000):
        self.m, self.max_steps, self.timeout_ms = module, max_steps, timeout_ms
        self.models = models or {}
        self.model_cache = {}
        self.base = Memory()
        self.places, self.names = {}, {}

    def address(self, name):
        """Where a global or function lies. Globals are laid out when first used, the same on every path."""
        a = self.places.get(name)
        if a is None:
            k = len(self.places) + 1
            a = self.places[name] = k << 40
            self.names[a] = name
        return a

    def global_block(self, a):
        name = self.names.get(a >> 40 << 40)
        if name is None or name not in self.m.globals:
            return None
        rest = self.m.globals[name]
        r = Reader(self.m, tokens(rest))
        while r.peek() not in ('global', 'constant'):
            if r.kind() == 'end':
                raise Unknown('global ' + name)
            r.next()
        r.next()
        t = r.type()
        b = Block(a >> 40 << 40, self.m.layout(t)[0], name)
        if 'external' in rest.split('constant')[0].split('global')[0]:
            return b
        self.fill(b, 0, t, r.value(t))
        return b

    def fill(self, b, at, t, v):
        size = self.m.layout(t)[0]
        if v[0] in ('zero', 'undef'):
            for i in range(0, size // 8 * 8, 8):
                b.cells[at + i] = (0, 8)
            for i in range(size // 8 * 8, size):
                b.cells[at + i] = (0, 1)
        elif v[0] == 'bytes':
            for i, x in enumerate(v[1]):
                b.cells[at + i] = (x, 1)
        elif v[0] == 'agg':
            for i, (e, x) in enumerate(v[1]):
                self.fill(b, at + self.m.field(t, i)[1], e, x)
        else:
            b.cells[at] = (self.const(v, t), size)

    def const(self, v, t):
        k = v[0]
        if k == 'c':
            return v[1]
        if k == 'g':
            return self.address(v[1])
        if k in ('zero', 'undef'):
            if t[0] == 's':
                return tuple(self.const(v, e) for e in t[1])
            if t[0] in ('a', 'vec'):
                return (self.const(v, t[2]),) * t[1]
            return 0
        if k == 'agg':
            return tuple(self.const(x, e) for e, x in v[1])
        if k == 'bytes':
            return tuple(v[1])
        if k == 'gep':
            return self.offset(v[1], [(e, self.const(x, e)) for e, x in v[2]])
        if k == 'cast':
            x = self.const(v[3], v[2])
            return x & MASK[64 if v[4][0] == 'p' else v[4][1]]
        if k == 'op':
            return arith(v[1], self.const(v[3], v[2]), self.const(v[4], v[2]), v[2][1])
        if k == 'fp':
            return float_bits(v[1], t[1])
        raise Unknown('constant ' + k)

    def offset(self, e, ops):
        at = ops[0][1]
        def add(at, i, n, size):
            if not is_const(i) and n < 64:
                i = z3.SignExt(64 - n, i)
            elif is_const(i) and n < 64:
                i = signed(i, n) & MASK[64]
            return arith('add', at, arith('mul', i, size, 64), 64)
        at = add(at, ops[1][1], ops[1][0][1], self.m.layout(e)[0])
        for t, i in ops[2:]:
            if e[0] in ('a', 'vec'):
                e = e[2]
                at = add(at, i, t[1], self.m.layout(e)[0])
            else:
                e, d = self.m.field(e, i)
                at = arith('add', at, d, 64)
        return at

    # ---- solving

    def ask(self, *extra, quick=False):
        """Whether the path has values that satisfy `extra` too: sat, unsat or unknown."""
        self.result.queries += 1
        limit = 1000 if quick else self.timeout_ms
        # Divisions are for the simplex method, and most else for bit-blasting.
        first = bool(self.quotients)
        if first:
            r = integers.check([*self.solver.assertions(), *extra], min(limit, 10_000))
            # Callers that need values ask the other solver for them.
            if r == z3.unsat or (quick and r == z3.sat):
                return r
        self.solver.set('timeout', 300 if quick else 5000)
        r = self.solver.check(*extra)
        if r != z3.unknown:
            return r
        if (not first or not quick) and integers.check([*self.solver.assertions(), *extra], limit) == z3.unsat:
            return z3.unsat
        if quick:
            return r
        self.solver.set('timeout', self.timeout_ms)
        return self.solver.check(*extra)

    def feasible(self, c):
        """Whether `c` may hold on this path. A path that no value takes does no harm, so where Z3 can't tell quickly it may."""
        return self.ask(c, quick=True) != z3.unsat

    def holds(self, c):
        """Whether `c` holds for every value of this path. Otherwise the path goes on with values for which it doesn't."""
        r = self.ask(z3.Not(c))
        if r == z3.unknown:
            raise Unknown('solver: ' + self.solver.reason_unknown())
        if r == z3.sat:
            self.solver.add(z3.Not(c))
        return r == z3.unsat

    def model(self):
        """Values that take this path. One that nothing takes ends here."""
        r = self.ask()
        if r == z3.unsat:
            raise Fault('no values')
        if r == z3.unknown:
            raise Unknown('solver: ' + self.solver.reason_unknown())
        return self.solver.model()

    def split(self, s, c, left, right):
        """Goes on where `c` holds and where it doesn't: `left` and `right` change a state before it goes on."""
        yes = self.feasible(c)
        no = self.feasible(z3.Not(c)) if yes else True
        if yes and no:
            o = s.fork()
            right(o)
            o.pending = z3.Not(c)
            self.stack.append(o)
            self.assume(s, c)
            left(s)
        elif yes:
            left(s)
        else:
            right(s)

    def assume(self, s, c):
        self.solver.push()
        self.solver.add(c)
        s.depth += 1

    def pin(self, s, v, n):
        """A constant that `v` is on this path, after going on elsewhere where it is another."""
        while not is_const(v):
            k = self.model().eval(v, model_completion=True).as_long()
            c = v == k
            if self.feasible(z3.Not(c)):
                o = s.fork()
                # The other side runs the instruction again.
                o.frames[-1].at -= 1
                o.pending = z3.Not(c)
                self.stack.append(o)
                self.assume(s, c)
            v = k
        return v

    # ---- memory

    def block(self, s, a):
        b = s.mem.find(a)
        if b is None and a >= 1 << 40:
            b = self.global_block(a)
            if b is not None:
                for k in range(b.base >> 16, ((b.base + b.size) >> 16) + 1):
                    s.mem.blocks[k] = b
        return b

    def place(self, s, a, n):
        """The block that `a` points into, and the offsets where it can point: a constant or a list."""
        if is_const(a):
            b = self.block(s, a)
            if b is None:
                raise Fault(f'access at address {a:#x}')
            at = a - b.base
            if at < 0 or at + n > b.size:
                raise Fault(f'access outside of {b.name}: {n} bytes at {at} of {b.size}')
            if not b.live:
                raise Fault('use after free of ' + b.name)
            return b, at
        b = next((self.block(s, x.as_long()) for x in a.children() if z3.is_bv_value(x) and x.as_long() >> 32 and x.as_long() < 1 << 62), None)
        if b is None:
            k = self.model().eval(a, model_completion=True).as_long()
            b = self.block(s, k)
            if b is None:
                raise Fault(f'access at address {k:#x}')
        def within(b):
            return z3.And(z3.UGE(a, b.base), z3.ULE(a, b.base + b.size - n)) if b.size >= n else z3.BoolVal(False)
        while (r := self.ask(z3.Not(within(b)))) != z3.unsat:
            # It may point into one of several blocks, such as the one or the other text. This path takes one, another path the rest and
            # runs the instruction again, which looks at every address left, so that one outside of all blocks is found.
            if r == z3.unknown:
                raise Unknown('solver: ' + self.solver.reason_unknown())
            k = self.solver.model().eval(a, model_completion=True).as_long()
            other = self.block(s, k)
            if other is None or other is b or k + n > other.base + other.size:
                self.solver.add(z3.Not(within(b)))
                raise Fault(f'access outside of {b.name}, {n} bytes of {b.size}')
            if self.feasible(within(b)):
                o = s.fork()
                o.frames[-1].at -= 1
                o.pending = z3.Not(within(b))
                self.stack.append(o)
                self.assume(s, within(b))
                break
            b = other
        if not b.live:
            raise Fault('use after free of ' + b.name)
        # The places in reach. One that Z3 can't rule out quickly only makes the value longer.
        found = []
        if b.size <= 256:
            found = [x for x in range(0, b.size - n + 1) if (x % n == 0 or n > 8) and self.feasible(a == b.base + x)]
            if not self.holds(z3.Or(*[a == b.base + x for x in found])):
                raise Unknown('a pointer between elements')
            if not found:
                raise Fault('a pointer to nowhere')
            return b, found
        self.solver.push()
        while True:
            r = self.ask()
            if r == z3.unknown:
                raise Unknown('solver')
            if r == z3.unsat:
                break
            k = self.solver.model().eval(a, model_completion=True).as_long()
            found.append(k - b.base)
            self.solver.add(a != k)
            if len(found) > 256:
                self.solver.pop()
                raise Unknown('a pointer with more than 256 targets')
        self.solver.pop()
        if not found:
            raise Fault('a pointer to nowhere')
        return b, sorted(found)

    def load(self, s, a, t):
        k = t[0]
        if k == 's' or k == 'a':
            n = len(t[1]) if k == 's' else t[1]
            out = []
            for i in range(n):
                e, d = self.m.field(t, i)
                out.append(self.load(s, arith('add', a, d, 64), e))
            return tuple(out)
        if k == 'vec':
            if t[2] == ('i', 1):
                raise Unknown('load of bits')
            size = self.m.layout(t[2])[0]
            return tuple(self.load(s, arith('add', a, i * size, 64), t[2]) for i in range(t[1]))
        size = stored(t)
        b, at = self.place(s, a, size)
        if type(at) is int:
            v = get(b, at, size)
        else:
            v = bv(get(b, at[-1], size), size * 8)
            for x in at[:-1]:
                v = z3.If(a == b.base + x, bv(get(b, x, size), size * 8), v)
            v = norm(v)
        n = 64 if k == 'p' else t[1]
        if n < size * 8:
            v = v & MASK[n] if is_const(v) else norm(z3.Extract(n - 1, 0, v))
            if n == 1 and not is_const(v):
                v = norm(v == 1)
        return v

    def store(self, s, a, v, t):
        k = t[0]
        if k in ('s', 'a', 'vec'):
            if t[-1] == ('i', 1) and k == 'vec':
                raise Unknown('store of bits')
            n = len(t[1]) if k == 's' else t[1]
            for i in range(n):
                e, d = self.m.field(t, i)
                self.store(s, arith('add', a, d, 64), v[i], e)
            return
        size = stored(t)
        n = 64 if k == 'p' else t[1]
        if not is_const(v) and (n < size * 8 or z3.is_bool(v)):
            v = bv(v, 1) if n == 1 else v
            v = norm(z3.ZeroExt(size * 8 - n, v))
        b, at = self.place(s, a, size)
        b = s.mem.mine(b)
        if type(at) is int:
            put(b, at, v, size)
        else:
            for x in at:
                old = get(b, x, size)
                put(b, x, norm(z3.If(a == b.base + x, bv(v, size * 8), bv(old, size * 8))), size)

    def move(self, s, to, frm, n):
        if n == 0:
            return
        if not (is_const(to) and is_const(frm)):
            vs = [self.load(s, arith('add', frm, i, 64), ('i', 8)) for i in range(n)]
            for i, v in enumerate(vs):
                self.store(s, arith('add', to, i, 64), v, ('i', 8))
            return
        a, x = self.place(s, frm, n)
        b, y = self.place(s, to, n)
        cells, i = [], 0
        while i < n:
            c = a.cells.get(x + i)
            if c is not None and i + c[1] <= n:
                cells.append((i, c)); i += c[1]
            else:
                cells.append((i, (get(a, x + i, 1), 1))); i += 1
        b = s.mem.mine(b)
        clear(b, y, n)
        for i, c in cells:
            b.cells[y + i] = c

    # ---- running

    def start(self, name, args):
        f = self.m.function(name)
        s = State()
        s.frames, s.mem, s.depth, s.pending, s.steps = [], self.base.fork(), 0, None, 0
        self.enter(s, f, args, None)
        return s

    def enter(self, s, f, args, out):
        fr = Frame()
        fr.f, fr.block, fr.at, fr.out, fr.allocas, fr.prev = f, f.blocks[f.first], 0, out, [], None
        fr.regs = {p[1]: a for p, a in zip(f.params, args)}
        s.frames.append(fr)
        if len(s.frames) > 200:
            raise Unknown('recursion')

    def prove(self, name, args, holds, assuming=()):
        """Checks that `holds(result)` on every path. Returns a Result whose `why` is None if so."""
        self.result = res = Result()
        self.solver = z3.Solver()
        for c in assuming:
            self.solver.add(c)
        self.quotients = {}
        self.stack = [self.start(name, args)]
        self.solver.push()
        level = 0
        while self.stack:
            s = self.stack.pop()
            if s.depth < level:
                self.solver.pop(level - s.depth)
            level = s.depth
            if s.pending is not None:
                self.assume(s, s.pending)
                s.pending = None
                level = s.depth
            try:
                got = self.run(s)
                level = s.depth
                res.paths += 1
                if self.holds(holds(got)):
                    continue
                res.why = 'false'
            except Fault as e:
                level = s.depth
                # Nothing is wrong if no value takes this path after all.
                r = self.ask()
                if r == z3.unsat:
                    continue
                if r == z3.unknown:
                    raise Unknown('solver: ' + self.solver.reason_unknown())
                res.why = str(e)
            if self.ask() != z3.sat:
                raise Unknown('no counterexample found, but no proof either')
            m = self.solver.model()
            res.counterexample = [value_in(m, a) for a in args]
            return res
        return res

    def run(self, s):
        """Follows one path to its end and leaves others on the stack."""
        while True:
            fr = s.frames[-1]
            ins = fr.block[fr.at]
            fr.at += 1
            s.steps += 1
            if s.steps > self.max_steps:
                raise Unknown('too many steps')
            op, out = ins[0], ins[1]
            R = fr.regs
            def val(v, t):
                return R[v[1]] if v[0] == 'r' else self.const(v, t)
            if op in BINARY:
                t = ins[2]
                a, b = val(ins[3], t), val(ins[4], t)
                R[out] = self.binary(s, op, a, b, t)
            elif op == 'icmp':
                t = ins[3]
                a, b = val(ins[4], t), val(ins[5], t)
                if t[0] == 'vec':
                    n = 64 if t[2][0] == 'p' else t[2][1]
                    R[out] = tuple(compare(ins[2], x, y, n) for x, y in zip(a, b))
                else:
                    R[out] = compare(ins[2], a, b, 64 if t[0] == 'p' else t[1])
            elif op == 'load':
                R[out] = self.load(s, val(ins[3], ('p',)), ins[2])
            elif op == 'store':
                self.store(s, val(ins[4], ('p',)), val(ins[3], ins[2]), ins[2])
            elif op == 'getelementptr':
                R[out] = self.offset(ins[2], [(t, val(v, t)) for t, v in ins[3]])
            elif op == 'select':
                t = ins[2]
                c = val(ins[3][1], ins[3][0])
                a, b = val(ins[4], t), val(ins[5], t)
                if type(c) is not tuple and not is_const(c) and is_const(a) and is_const(b) and a != b and t != ('i', 1):
                    # Lengths and the like stay constants where the path decides them.
                    c = 0 if not self.feasible(c) else 1 if not self.feasible(z3.Not(c)) else c
                R[out] = tuple(choose(x, y, z, t[2]) for x, y, z in zip(c, a, b)) if type(c) is tuple else choose(c, a, b, t)
            elif op == 'jump':
                self.go(s, ins[2])
            elif op == 'br':
                c = val(ins[2], ('i', 1))
                if is_const(c):
                    self.go(s, ins[3] if c else ins[4])
                else:
                    self.split(s, as_bool(c), lambda x: self.go(x, ins[3]), lambda x: self.go(x, ins[4]))
            elif op == 'switch':
                v = val(ins[3], ins[2])
                n = ins[2][1]
                if not is_const(v):
                    forked = False
                    for k, to in ins[5]:
                        c = bv(v, n) == k
                        if self.feasible(c):
                            o = s.fork()
                            self.go(o, to)
                            o.pending = c
                            self.stack.append(o)
                            forked = True
                    rest = z3.And(*[bv(v, n) != k for k, _ in ins[5]])
                    if not self.feasible(rest):
                        if not forked:
                            raise Fault('a switch without a way out')
                        # The last of the forks goes on instead.
                        o = self.stack.pop()
                        self.assume(s, o.pending)
                        s.frames, s.mem = o.frames, o.mem
                    else:
                        self.assume(s, rest)
                        self.go(s, ins[4])
                else:
                    self.go(s, dict(ins[5]).get(v, ins[4]))
            elif op == 'cast':
                R[out] = self.cast(ins[2], val(ins[4], ins[3]), ins[3], ins[5])
            elif op == 'extractvalue':
                v = val(ins[2], None)
                for k in ins[3]:
                    v = v[k]
                R[out] = v
            elif op == 'insertvalue':
                def deep(v, path, x):
                    return v[:path[0]] + ((deep(v[path[0]], path[1:], x) if len(path) > 1 else x),) + v[path[0] + 1:]
                t = ins[2]
                e = t
                for k in ins[5]:
                    e = e[1][k] if e[0] == 's' else e[2]
                R[out] = deep(val(ins[3], t), ins[5], val(ins[4], e))
            elif op == 'alloca':
                n = val(ins[3], ('i', 64))
                R[out] = a = s.mem.new(self.m.layout(ins[2])[0] * n, 'stack slot ' + out)
                fr.allocas.append(a)
            elif op == 'freeze':
                R[out] = val(ins[2], ins[3])
            elif op == 'extractelement':
                R[out] = val(ins[2], None)[self.pin(s, val(ins[3], ('i', 64)), 64)]
            elif op == 'insertelement':
                v, k = val(ins[3], ins[2]), val(ins[5], ('i', 64))
                R[out] = v[:k] + (val(ins[4], ins[2][2]),) + v[k + 1:]
            elif op == 'shufflevector':
                v = val(ins[3], ins[2]) + val(ins[4], ins[2])
                R[out] = tuple(v[k] for k in val(ins[6], ins[5]))
            elif op == 'ret':
                v = None if ins[3] is None else val(ins[3], ins[2])
                for a in fr.allocas:
                    b = s.mem.mine(s.mem.find(a)); b.live = False
                s.frames.pop()
                if not s.frames:
                    return v
                if fr.out is not None:
                    s.frames[-1].regs[fr.out] = v
            elif op == 'call':
                self.call(s, ins, val)
            elif op == 'fence':
                pass
            elif op == 'unreachable':
                raise Fault('unreachable code')
            elif op == 'fcmp':
                t = ins[3]
                R[out] = self.fcmp(ins[2], val(ins[4], t), val(ins[5], t), t[1])
            else:
                raise Unknown(str(ins))

    def go(self, s, to):
        fr = s.frames[-1]
        # Which block this was: phis ask.
        frm = fr.prev if fr.prev is not None else fr.f.first
        fr.block = block = fr.f.blocks[to]
        fr.prev = to
        fr.at = 0
        got = []
        while block[fr.at][0] == 'phi':
            _, out, t, arms = block[fr.at]
            v = arms[frm]
            got.append((out, fr.regs[v[1]] if v[0] == 'r' else self.const(v, t)))
            fr.at += 1
        for out, v in got:
            fr.regs[out] = v

    def binary(self, s, op, a, b, t):
        if t[0] == 'vec':
            return tuple(self.binary(s, op, x, y, t[2]) for x, y in zip(a, b))
        if t[0] == 'f':
            f = {'fadd': z3.fpAdd, 'fsub': z3.fpSub, 'fmul': z3.fpMul, 'fdiv': z3.fpDiv}.get(op)
            if f is None:
                raise Unknown(op)
            return norm(z3.fpToIEEEBV(f(z3.RNE(), fp(a, t[1]), fp(b, t[1]))))
        if op in ('udiv', 'sdiv', 'urem', 'srem'):
            if is_const(b):
                if b == 0:
                    raise Fault('division by zero')
            elif not self.holds(b != 0):
                raise Fault('division by zero')
            if op in ('sdiv', 'srem') and not (is_const(a) and is_const(b)):
                return self.divide(op, a, b, t[1])
        if op == 'mul' and self.quotients:
            r = self.multiple(a, b, t[1])
            if r is not None:
                return r
        return arith(op, a, b, t[1])

    def divide(self, op, a, b, n):
        """A signed division as two new variables with a == q * b + r. `multiple` knows that q * b is a - r, so that rounding
        to a multiple of a variable needs no multiplication in Z3."""
        x, y = bv(a, n), bv(b, n)
        if z3.is_app_of(y, z3.Z3_OP_ITE) and z3.is_bv_value(y.arg(1)) and z3.is_bv_value(y.arg(2)):
            return choose(y.arg(0), self.divide(op, a, y.arg(1).as_long(), n), self.divide(op, a, y.arg(2).as_long(), n), ('i', n))
        key = (x.get_id(), y.get_id())
        got = self.quotients.get(key)
        if got is None:
            q, r = fresh(n, 'quotient'), fresh(n, 'rest')
            least = z3.BitVecVal(1 << (n - 1), n)
            size = z3.If(y < 0, -y, y)
            facts = [z3.Implies(x >= 0, z3.And(r >= 0, z3.ULT(r, size))), z3.Implies(x < 0, z3.And(r <= 0, z3.ULT(-r, size)))]
            if is_const(b):
                top = (1 << (n - 1)) // abs(signed(b, n))
                facts += [x == q * y + r, q <= top, q >= -top]
            else:
                facts += [z3.Implies(z3.And(x >= 0, y > 0), z3.And(q >= 0, q <= x)), z3.Implies(z3.And(x < 0, y > 0), z3.And(q <= 0, q >= x)),
                          z3.Implies(z3.And(x >= 0, y > x), z3.And(q == 0, r == x)),
                          z3.Implies(z3.And(x >= 0, y > 0, y <= x, x - y < y), z3.And(q == 1, r == x - y)),
                          z3.Implies(y == 1, q == x), z3.Implies(z3.And(z3.Not(z3.And(x == least, y == -1))), x == q * y + r)]
            got = self.quotients[key] = (q, r, x, y, facts)
        # On this path the facts may not be known yet.
        self.solver.add(*got[4])
        return got[0] if op == 'sdiv' else got[1]

    def multiple(self, a, b, n):
        """a * b where a is a quotient by b, or one more or less, on each side of an `If`."""
        if is_const(a):
            a, b = b, a
        if is_const(a):
            return None
        for a, b in ((a, b), (b, a)):
            if is_const(a):
                continue
            if z3.is_app_of(a, z3.Z3_OP_ITE):
                x, y = self.multiple(a.arg(1), b, n), self.multiple(a.arg(2), b, n)
                if x is not None and y is not None:
                    return norm(z3.If(a.arg(0), bv(x, n), bv(y, n)))
            if z3.is_app_of(a, z3.Z3_OP_BADD) and a.num_args() == 2 and z3.is_bv_value(a.arg(0)):
                x = self.multiple(a.arg(1), b, n)
                if x is not None:
                    return arith('add', x, arith('mul', a.arg(0).as_long(), b, n), n)
            for q, r, x, y, _ in self.quotients.values():
                if a.eq(q) and bv(b, n).eq(y):
                    return norm(x - r)
        return None

    def cast(self, op, v, t, to):
        if t[0] == 'vec' and to[0] == 'vec' and t[1] == to[1] and op != 'bitcast':
            return tuple(self.cast(op, x, t[2], to[2]) for x in v)
        if op == 'bitcast':
            if t[0] == 'vec' or to[0] == 'vec':
                return self.recast(v, t, to)
            return v
        n = 64 if t[0] == 'p' else t[1]
        m = 64 if to[0] == 'p' else to[1]
        if op in ('ptrtoint', 'inttoptr'):
            op = 'zext' if m > n else 'trunc'
        if op == 'zext':
            if is_const(v):
                return v
            return norm(bv(v, m)) if n == 1 else (v if m == n else norm(z3.ZeroExt(m - n, v)))
        if op == 'sext':
            if is_const(v):
                return signed(v, n) & MASK[m]
            return norm(z3.If(v, z3.BitVecVal(MASK[m], m), z3.BitVecVal(0, m))) if n == 1 else norm(z3.SignExt(m - n, v))
        if op == 'trunc':
            if is_const(v):
                return v & MASK[m]
            if m == n:
                return v
            v = norm(z3.Extract(m - 1, 0, v))
            return v if m > 1 or is_const(v) else norm(v == 1)
        if op == 'fpext' or op == 'fptrunc':
            # The bits of a NaN aren't modelled: z3 has one NaN.
            return norm(z3.fpToIEEEBV(z3.fpFPToFP(z3.RNE(), fp(v, n), sort(m))))
        if op == 'sitofp':
            return norm(z3.fpToIEEEBV(z3.fpSignedToFP(z3.RNE(), bv(v, n), sort(m))))
        if op == 'uitofp':
            return norm(z3.fpToIEEEBV(z3.fpUnsignedToFP(z3.RNE(), bv(v, n), sort(m))))
        raise Unknown(op)

    def recast(self, v, t, to):
        """Between vectors and integers of the same number of bits."""
        n = t[2][1] if t[0] == 'vec' else t[1]
        v = v if type(v) is tuple else (v,)
        bits = norm(z3.Concat(*[bv(x, n) for x in reversed(v)])) if len(v) > 1 else v[0]
        if to[0] != 'vec':
            return bits
        m, total = to[2][1], n * len(v)
        if is_const(bits):
            return tuple((bits >> (i * m)) & MASK[m] for i in range(to[1]))
        bits = bv(bits, total)
        return tuple(norm(z3.Extract(i * m + m - 1, i * m, bits)) for i in range(to[1]))

    def fcmp(self, p, a, b, n):
        x, y = fp(a, n), fp(b, n)
        nan = z3.Or(z3.fpIsNaN(x), z3.fpIsNaN(y))
        base = {'eq': z3.fpEQ, 'lt': z3.fpLT, 'le': z3.fpLEQ, 'gt': z3.fpGT, 'ge': z3.fpGEQ, 'ne': lambda c, d: z3.Not(z3.fpEQ(c, d))}
        if p == 'uno':
            return norm(nan)
        if p == 'ord':
            return norm(z3.Not(nan))
        c = base[p[1:]](x, y)
        return norm(z3.Or(nan, c) if p[0] == 'u' else z3.And(z3.Not(nan), c))

    # ---- calls

    def call(self, s, ins, val):
        _, out, t, f, args = ins
        if f[0] != 'g':
            a = val(f, ('p',))
            name = self.names.get(a) if is_const(a) else None
            if name is None:
                raise Unknown('indirect call')
        else:
            name = f[1]
        R = s.frames[-1].regs
        if name.startswith('@llvm.'):
            vs = [None if v is None else val(v, a) for a, v in args]
            r = self.intrinsic(s, name[6:], vs, args, t)
            if out is not None:
                R[out] = r
            return
        vs = [val(v, a) for a, v in args]
        got = self.model_cache.get(name, 0)
        if got == 0:
            got = self.model_cache[name] = next((h for k, h in self.models.items() if name.lstrip('@').strip('"').startswith(k)), None)
        if got is not None:
            r = got(self, s, vs)
            if out is not None:
                R[out] = r
            return
        g = self.m.function(name)
        if g is None:
            raise Unknown('call of ' + name)
        self.enter(s, g, vs, out)

    def intrinsic(self, s, name, v, args, t):
        base = name.split('.')
        n = args[0][0][1] if args and args[0][0][0] == 'i' else None
        if base[0] in ('lifetime', 'experimental', 'dbg', 'prefetch', 'donothing'):
            return None
        if base[0] == 'assume':
            c = v[0]
            if is_const(c):
                if not c:
                    raise Fault('assumption violated')
            elif not self.holds(as_bool(c)):
                raise Fault('assumption violated')
            return None
        if base[0] == 'threadlocal':
            return v[0]
        if base[0] == 'expect':
            return v[0]
        if base[0] == 'trap':
            raise Fault('trap')
        if base[0] == 'memcpy' or base[0] == 'memmove':
            self.move(s, v[0], v[1], self.pin(s, v[2], 64))
            return None
        if base[0] == 'memset':
            k = self.pin(s, v[2], 64)
            if k == 0:
                return None
            a, i = v[0], 0
            while i < k:
                size = 8 if k - i >= 8 and is_const(v[1]) else 1
                x = v[1] * (0x0101010101010101 if size == 8 else 1) if is_const(v[1]) else v[1]
                self.store(s, arith('add', a, i, 64), x, ('i', size * 8))
                i += size
            return None
        if len(base) > 1 and base[1] == 'with':
            a, b = v
            op = base[0][1:]
            r = arith(op, a, b, n)
            if is_const(a) and is_const(b):
                f = {'add': lambda x, y: x + y, 'sub': lambda x, y: x - y, 'mul': lambda x, y: x * y}[op]
                over = f(a, b) != r if base[0][0] == 'u' else f(signed(a, n), signed(b, n)) != signed(r, n)
                return (r, int(over))
            x, y = bv(a, n), bv(b, n)
            w = 2 * n if op == 'mul' else n + 1
            ext = z3.ZeroExt if base[0][0] == 'u' else z3.SignExt
            X, Y = ext(w - n, x), ext(w - n, y)
            wide = X + Y if op == 'add' else X - Y if op == 'sub' else X * Y
            return (r, norm(wide != ext(w - n, bv(r, n))))
        if type(v[0]) is tuple:
            if base[0] in ('umin', 'umax', 'smin', 'smax') or len(base) > 1 and base[1] == 'sat':
                e = args[0][0][2]
                return tuple(self.scalar(base, x, y, e[1]) for x, y in zip(v[0], v[1]))
            raise Unknown('llvm.' + name)
        if base[0] == 'fabs':
            n = args[0][0][1]
            return arith('and', v[0], MASK[n - 1], n)
        if base[0] == 'fptoui' and base[1] == 'sat':
            to, of = int(base[2][1:]), args[0][0][1]
            x = fp(v[0], of)
            most = z3.fpUnsignedToFP(z3.RNE(), z3.BitVecVal(MASK[to], to), sort(of))
            low = z3.Or(z3.fpIsNaN(x), z3.fpIsNegative(x))
            return norm(z3.If(low, z3.BitVecVal(0, to), z3.If(z3.fpGEQ(x, most), z3.BitVecVal(MASK[to], to), z3.fpToUBV(z3.RTZ(), x, z3.BitVecSort(to)))))
        if base[0] in ('ctpop', 'ctlz', 'cttz', 'bswap', 'abs', 'fshl', 'fshr'):
            return self.bits(base[0], v, n)
        return self.scalar(base, v[0], v[1] if len(v) > 1 else None, n)

    def scalar(self, base, a, b, n):
        k = base[0]
        if k in ('umin', 'umax', 'smin', 'smax'):
            c = compare({'umin': 'ult', 'umax': 'ugt', 'smin': 'slt', 'smax': 'sgt'}[k], a, b, n)
            return choose(c, a, b, ('i', n))
        if len(base) > 1 and base[1] == 'sat':
            w = n + 1
            ext = z3.ZeroExt if k[0] == 'u' else z3.SignExt
            x, y = ext(1, bv(a, n)), ext(1, bv(b, n))
            r = x + y if k[1:] == 'add' else x - y
            if k == 'uadd':
                return norm(z3.If(z3.UGT(r, MASK[n]), z3.BitVecVal(MASK[n], n), z3.Extract(n - 1, 0, r)))
            if k == 'usub':
                return norm(z3.If(z3.ULT(bv(a, n), bv(b, n)), z3.BitVecVal(0, n), z3.Extract(n - 1, 0, r)))
            top, low = (1 << (n - 1)) - 1, -(1 << (n - 1))
            return norm(z3.If(r > top, z3.BitVecVal(top, n), z3.If(r < z3.BitVecVal(low, w), z3.BitVecVal(low, n), z3.Extract(n - 1, 0, r))))
        raise Unknown('llvm.' + '.'.join(base))

    def bits(self, k, v, n):
        a = v[0]
        if k == 'fshl' or k == 'fshr':
            if not is_const(v[2]):
                raise Unknown('funnel shift by a variable')
            by = v[2] % n
            if k == 'fshr':
                by = (n - by) % n
            if by == 0:
                return v[0] if k == 'fshl' else v[1]
            return arith('or', arith('shl', a, by, n), arith('lshr', v[1], n - by, n), n)
        if is_const(a):
            if k == 'ctpop': return bin(a).count('1')
            if k == 'ctlz': return n - a.bit_length()
            if k == 'cttz': return (a & -a).bit_length() - 1 if a else n
            if k == 'bswap': return int.from_bytes(a.to_bytes(n // 8, 'little'), 'big')
            if k == 'abs': return abs(signed(a, n)) & MASK[n]
        if k == 'bswap':
            return norm(z3.Concat(*[z3.Extract(i * 8 + 7, i * 8, a) for i in range(n // 8)]))
        if k == 'abs':
            return norm(z3.If(a < 0, -a, a))
        if k == 'ctpop':
            return norm(z3.Sum([z3.ZeroExt(n - 1, z3.Extract(i, i, a)) for i in range(n)]))
        r = z3.BitVecVal(n, n)
        order = range(n - 1, -1, -1) if k == 'cttz' else range(n)
        for i in order:
            r = z3.If(z3.Extract(i, i, a) == 1, z3.BitVecVal(i if k == 'cttz' else n - 1 - i, n), r)
        return norm(r)


def sort(n):
    return z3.Float64() if n == 64 else z3.Float32()


def fp(x, n):
    return z3.fpBVToFP(bv(x, n), sort(n))


def float_bits(w, n):
    import struct
    if w.startswith('0x'):
        bits = int(w, 16)
        return bits if n == 64 else struct.unpack('<I', struct.pack('<f', struct.unpack('<d', struct.pack('<Q', bits))[0]))[0]
    x = float(w)
    return struct.unpack('<Q', struct.pack('<d', x))[0] if n == 64 else struct.unpack('<I', struct.pack('<f', x))[0]


# ---------------------------------------------------------------- Blood's runtime

def trap(kind):
    def f(ex, s, v):
        raise Fault('trap: ' + kind)
    return f


def allocate(ex, s, n, size):
    n, size = ex.pin(s, n, 64), ex.pin(s, size, 64)
    if n * size > 1 << 24:
        raise Unknown(f'allocation of {n} x {size}')
    return s.mem.new(max(n * size, 1) + 8, f'buffer of {n} x {size}')


def alloc(ex, s, v):
    return allocate(ex, s, v[0], v[1])


def alloc_zeroed(ex, s, v):
    a = allocate(ex, s, v[0], v[1])
    b = s.mem.find(a)
    for i in range(b.size):
        b.cells[i] = (0, 1)
    return a


def release(ex, s, v):
    a = ex.pin(s, v[0], 64)
    if a == 0:
        return None
    b = s.mem.find(a)
    if b is None or b.base != a:
        raise Fault('free of what was not allocated')
    if not b.live:
        raise Fault('double free')
    s.mem.mine(b).live = False
    return None


def regrow(ex, s, v):
    """`buf_regrow_u8_val`: a block for `target` elements with the old ones moved over. The capacity is what was asked for,
    the least that the runtime promises."""
    data, old_len, old_cap, used_or_elem, target, flag = v[:6]
    data, target = ex.pin(s, data, 64), ex.pin(s, target, 64)
    old_len, x = ex.pin(s, old_len, 64), ex.pin(s, used_or_elem, 64)
    size, keep, length = (1, x, target) if ex.pin(s, bv(flag, 1) if not is_const(flag) else flag, 1) else (x, old_len * x, old_len)
    cap = target or max(length, 1)
    a = allocate(ex, s, cap, size)
    if data:
        ex.move(s, a, data, min(keep, cap * size))
        if ex.pin(s, old_cap, 64):
            release(ex, s, [data])
    return (a, min(length, cap), cap)


def grow(ex, s, v):
    """`buf_grow_val`: room for one element more."""
    data, length, cap, size = (ex.pin(s, x, 64) for x in v[:4])
    want = 4
    while want < length + 1:
        want *= 2
    a = allocate(ex, s, want, size)
    if data:
        ex.move(s, a, data, length * size)
        if cap:
            release(ex, s, [data])
    return (a, want)


def copy_val(ex, s, v):
    old, want, keep, size = (ex.pin(s, x, 64) for x in v[:4])
    cap = max(want, 1)
    a = allocate(ex, s, cap, size)
    kept = 0 if old == 0 and size else min(keep, cap)
    ex.move(s, a, old, kept * size)
    return (a, kept, cap)


RUNTIME = {
    '__blood_trap': trap('trap'),
    'blood$std.rt.rt_trap': trap('runtime'),
    'blood$std.rt.buf_alloc_zeroed': alloc_zeroed,
    'blood$std.rt.buf_alloc_exact': alloc,
    'blood$std.rt.buf_alloc_checked': alloc,
    'blood$std.rt.buf_free_sized': release,
    'blood$std.rt.str_free_val': release,
    'blood$std.rt.buf_grow_val': grow,
    'blood$std.rt.buf_regrow_u8_val': regrow,
    'blood$std.rt.buf_copy_val': copy_val,
    # A block that holds others is only marked: what it held is never used again.
    '__blood_schedule_drop': lambda ex, s, v: None,
}
