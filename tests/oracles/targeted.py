"""SQL oracles over the live rows of the Python table model."""
from collections import defaultdict

from comparison import bag, same
from exprs import negate, within
from values import KINDS, literal


class Constants:
    """CODDTest: replace an IN subquery with the typed values it should return."""
    @staticmethod
    def make(m):
        cols = [(t, c, ty) for t in m.tables if t.data is not None for c, ty in t.columns
                if KINDS[ty] in ('int', 'dec', 'date', 'str', 'bool')]
        probes = [col for col in cols if col[0].data]
        if not probes: return None
        a, x, ty = m.r.choice(probes)
        b, y, _ = m.r.choice([col for col in cols if col[2] == ty])
        # The model gives each table unique nonnegative ids, even after deletes.
        return [a, x, b, y, ty, m.r.choice([0, 1, 4, 8, 16, 32]), m.chance(.5), m.chance(.5), m.chance(.5)]

    @staticmethod
    def check(case, run):
        a, x, b, y, ty, limit, add_null, negative, project = case
        sub = f'select {y} from {b.sql} where id < {limit}'
        values = [r[y] for r in b.data if r['id'] < limit]
        if values and add_null:
            extra = [values[0], None]
            sub += ''.join(f' union all select {literal(v, ty)}' for v in extra)
            values += extra
        op = 'not in' if negative else 'in'
        original = f'{x} {op} ({sub})'
        folded = f"{x} {op} ({', '.join(literal(v, ty) for v in values)})" if values else str(negative).lower()
        want = []
        for r in a.data:
            p = within(r[x], *values)
            if negative: p = negate(p)
            if project: want.append((r['id'], p))
            elif p: want.append((r['id'],))
        for expr in (original, folded):
            sql = f'select id, {expr} from {a.sql}' if project else f'select id from {a.sql} where {expr}'
            same('IN substitution', bag(run(sql)), bag(want), sql, 'Python, live values')


class JoinBag:
    """TQS-inspired three-way joins with known fanout and duplicate projections."""
    @staticmethod
    def make(m):
        tables = [t for t in m.tables if t.data]
        middle = [t for t in tables if len(t.data) >= 2]
        if not middle: return None
        b = m.r.choice(middle)
        a = m.r.choice([t for t in tables if t != b] or tables)
        c = m.r.choice([t for t in tables if t not in (a, b)] or tables)
        # B has repeated keys on both sides. A missing B never matches a C.
        k, h = [m.r.randint(1, len(b.data) - 1) for _ in range(2)]
        ab, bc = [m.r.choice(['join', 'left join']) for _ in range(2)]
        ids = m.chance(.5)
        bs, cs = defaultdict(list), defaultdict(list)
        for r in b.data: bs[r['id'] % k].append(r['id'])
        for r in c.data: cs[r['id'] % h].append(r['id'])
        want = []
        for r in a.data:
            x = r['id']
            for y in bs[x % k] or ([None] if ab == 'left join' else []):
                zids = cs[y % h] if y is not None else []
                for z in zids or ([None] if bc == 'left join' else []):
                    if len(want) >= min(m.budget, 4096): return None
                    want.append((x, y, z) if ids else (x, None if z is None else z % h))
        if not want: return None
        fields = 'a.id, b.id, c.id' if ids else f'a.id, c.id % {h}'
        sql = (f'select {fields} from {a.sql} a {ab} {b.sql} b on a.id % {k} = b.id % {k} '
               f'{bc} {c.sql} c on b.id % {h} = c.id % {h}')
        return [sql, want]

    @staticmethod
    def check(case, run):
        sql, want = case
        same('Three-way join', bag(run(sql)), bag(want), sql, 'Python, matching triples')


TARGETED = {'constants': Constants, 'joinbag': JoinBag}
