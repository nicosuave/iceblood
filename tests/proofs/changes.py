"""UPDATE, DELETE and MERGE for small.py: statements over every small table, and what each table holds after them.

What it should hold is worked out by SQLite from the definition of the statement, as a query over the table before it: a MERGE takes the
pairs that ON holds for, the rows of either side without one, and gives each the first WHEN that fits. No statement of SQLite's
that changes rows is used, as it has no MERGE.

In the statements `T` is the changed table, called `a`, and `B` the other one, called `b`. A row has an `id` in SQLite, its
place among the table's first rows, which is its `_row_id` in tables of format version 3 until it is deleted.
"""

NEW = 1000  # The ids of rows that the first statement adds start here, those of the second at twice that.


class Update:
    def __init__(self, sets, where='true', source=None):
        self.sets, self.where, self.source = sets, where, source

    def text(self):
        return 'update T a set ' + ', '.join(f'{c} = {e}' for c, e in self.sets.items()) + (f' from {self.source}' if self.source else '') + f' where {self.where}'

    def parts(self, n):
        # Of several source rows any may count, so no statement here depends on which.
        new = ', '.join(f'{self.sets.get(c, "a." + c)} {c}' for c in 'kxs')
        if not self.source:
            return {'acted': f"select a.id, 'UPDATE' act, {new} from T a where {self.where}"}
        return {'acted': f"select id, act, k, x, s from (select a.id, 'UPDATE' act, {new}, row_number() over (partition by a.id) r from T a join {self.source} on {self.where}) q where r = 1"}


class Delete:
    def __init__(self, where='true', source=None):
        self.where, self.source = where, source

    def text(self):
        return 'delete from T a' + (f' using {self.source}' if self.source else '') + f' where {self.where}'

    def parts(self, n):
        return {'acted': f"select a.id, 'DELETE' act, a.k, a.x, a.s from T a where " + (f'exists (select 1 from {self.source} where {self.where})' if self.source else self.where)}


class Merge:
    """`whens` are (`matched`, `not matched` or `not matched by source`, condition or None, action). An action is `delete`, `do nothing`,
    `error`, `update set *`, `insert *`, a dict of columns to set or a list of the values to insert."""

    def __init__(self, on, *whens, source='B b'):
        self.on, self.whens, self.source = on, whens, source

    def text(self):
        def said(a):
            return 'update set ' + ', '.join(f'{c} = {e}' for c, e in a.items()) if isinstance(a, dict) else f'insert values ({", ".join(a)})' if isinstance(a, list) else a
        return f'merge into T a using {self.source} on {self.on} ' + ' '.join(f'when {kind}{f" and {c}" if c else ""} then {said(a)}' for kind, c, a in self.whens)

    def picked(self, kind, old):
        """The columns `act`, k, x and s for rows of one kind, by the first WHEN that fits."""
        mine = [(c or 'true', a) for k, c, a in self.whens if k == kind]
        if not mine:
            return None
        def values(a, i):
            if isinstance(a, dict):
                return a.get('kxs'[i], f'a.{"kxs"[i]}')
            return a[i] if isinstance(a, list) else f'b.{"kxs"[i]}' if a.endswith('*') else old.format('kxs'[i])
        name = lambda a: 'UPDATE' if isinstance(a, dict) or a == 'update set *' else 'INSERT' if isinstance(a, list) or a == 'insert *' else {'delete': 'DELETE', 'error': 'ERROR'}.get(a, '')
        out = ["case " + ' '.join(f"when {c} then '{name(a)}'" for c, a in mine) + " else '' end act"]
        return ', '.join(out + [f'case {" ".join(f"when {c} then {values(a, i)}" for c, a in mine)} end {"kxs"[i]}' for i in range(3)])

    def parts(self, n):
        acted = []
        if p := self.picked('matched', 'a.{}'):
            acted.append(f"select a.id, {p} from T a join {self.source} on {self.on}")
        if p := self.picked('not matched by source', 'a.{}'):
            acted.append(f"select a.id, {p} from T a where not exists (select 1 from {self.source} where {self.on})")
        out = {'acted': "select * from (" + ' union all '.join(acted) + ") q where act <> ''"} if acted else {}
        if p := self.picked('not matched', 'null'):
            out['added'] = f"select {NEW * n} + row_number() over () id, q.* from (select {p} from {self.source} where not exists (select 1 from T a where {self.on})) q where act <> ''"
        return out


NONE = "select 0 id, '' act, null k, null x, null s where false"


class Insert:
    def __init__(self, query):
        self.query = query

    def text(self):
        return f'insert into T {self.query}'

    def parts(self, n):
        return {'added': f"select {NEW * n} + row_number() over () id, 'INSERT' act, q.* from ({self.query}) q"}


def replaced(q, table):
    """`q` with the changed table called `table`."""
    import re
    return re.sub(r'\bT\b', lambda _: table, q)


def meaning(first, changes):
    """What SQLite is asked: tables `r0`, `r1` .. for what the table holds before and after each of `changes`, where `first` gives
    r0, and `e1`, `e2` .. that have rows if a statement must fail. A statement's whole answer is told by a tuple: this text, how many
    of the statements are in one transaction, how many there are, what is asked of the `r`, and the tuple for if the transaction fails."""
    out = [f'r0 as ({first})']
    for n, c in enumerate(changes, 1):
        p, was = c.parts(n), f'r{n - 1}'
        out.append(f'd{n}(id, act, k, x, s) as materialized ({replaced(p.get("acted", NONE), was)})')
        out.append(f'i{n}(id, act, k, x, s) as materialized ({replaced(p.get("added", NONE), was)})')
        # A row may be deleted twice, but not updated twice.
        out.append(f"e{n} as (select 'twice' why from d{n} group by id having count(*) > 1 and max(act) = 'UPDATE' union all select 'ERROR' from d{n} where act = 'ERROR' union all select 'ERROR' from i{n} where act = 'ERROR')")
        out.append(f"r{n} as materialized (select * from {was} where id not in (select id from d{n}) union all select id, k, x, s from d{n} where act = 'UPDATE' union all select id, k, x, s from i{n})")
    return 'with ' + ', '.join(out)


# ---- tables to change

# A copy, as a statement may read the table itself, two files, of which the second has lost a row to a delete file or a deletion vector, or files of partitions. Each is made of the
# rows of one of small.py's tables. In those of version 3 rows have their places as ids.
def shapes(i, rows, literal):
    said = [f"({literal(k, 'bigint')}, {literal(x, 'integer')}, {literal(s, 'varchar')})" for k, x, s in rows]
    half = len(rows) // 2
    yield f'create table o{i} as select * from t{i}'
    for name, version in (('u', 2), ('v', 3)):
        yield f"create table {name}{i} (k bigint, x integer, s varchar) with ('format-version' = '{version}')"
        if half:
            yield f'insert into {name}{i} values {", ".join(said[:half])}'
        yield f"insert into {name}{i} values {', '.join(said[half:] + ['(7, 7, null)'])}"
        yield f'delete from {name}{i} where k = 7'
    yield f"create table p{i} (k bigint, x integer, s varchar) partitioned by (k) with ('format-version' = '2')"
    if rows:
        yield f'insert into p{i} values {", ".join(said)}'
    yield f"create table q{i} (k bigint, x integer, s varchar) partitioned by (bucket(2, x), k) with ('format-version' = '3')"
    for r in said:
        yield f'insert into q{i} values {r}'


SHAPES = {'o': 2, 'u': 2, 'v': 3, 'p': 2, 'q': 3}
FIRST = 'select rowid - 1 id, k, x, s from A'
# Tables of a statement's own, which are committed: how each is made, its version, and its rows in the order of their ids.
OWN = [
    ("create table w{u} with ('format-version' = '2') as select * from A", 2, FIRST),
    ("create table w{u} with ('format-version' = '3') as select * from A where x = 0 ;; insert into w{u} select * from A where x is distinct from 0", 3, 'select row_number() over (order by x is not 0, rowid) - 1 id, k, x, s from A'),
    ("create table w{u} (k bigint, x integer, s varchar) partitioned by (k) with ('format-version' = '2') ;; insert into w{u} select * from A", 2, FIRST),
    ("create table w{u} (k bigint, x integer, s varchar) partitioned by (x) with ('format-version' = '3') ;; insert into w{u} select * from A where x = 1 ;; insert into w{u} select * from A where x = 0 ;; insert into w{u} select * from A where x is null",
     3, 'select row_number() over (order by x is not 1, x is not 0, rowid) - 1 id, k, x, s from A'),
]


PRUNED = ', (select count(*) from {0} where k = 1), (select count(*) from {0} where x is null)'


def look(table, version, pruned=False):
    """Asks for all rows, how many the metadata says there are, and in version 3 which of them were there before. With `pruned` also for
    how many a scan finds that may leave out files and partitions."""
    known = ', case when _row_id < (select count(*) from A) then _row_id else -1 end' if version == 3 else ''
    return f'select k, x, s, (select count(*) from {table}){PRUNED.format(table) if pruned else ""}{known} from {table}'


def held(n, version, pruned=False):
    return f'select k, x, s, (select count(*) from r{n}){PRUNED.format(f"r{n}") if pruned else ""}{f", case when id < {NEW} then id else -1 end" if version == 3 else ""} from r{n}'


def rolled_back(changes, shape, returning=False):
    """`changes` in a transaction that is rolled back: what the table holds in it, and what afterwards."""
    t, v = shape + '{0}', SHAPES[shape]
    texts = [replaced(c.text(), t) for c in changes]
    looks = [(look(t, v), held(len(changes), v))]
    if returning:
        n = len(changes)
        action = 'merge_action, ' if isinstance(changes[-1], Merge) else ''
        texts[-1] += f' returning {action}k, x, s'
        columns = f'{"act, " if action else ""}k, x, s'
        # A row that is deleted by several source rows is told of once.
        looks.insert(0, ('', f"select {columns} from (select * from d{n} group by id union all select * from i{n}) q"))
    said = ' ;; '.join(['begin'] + texts + [looks[-1][0], 'rollback', look(t, v)])
    n, before = len(changes), held(0, v)
    return said, (meaning(FIRST, changes), n, n, [w for _, w in looks] + [before], (meaning(FIRST, []), 0, 0, [before], None))


def committed(changes, own, rest, turn):
    """`changes` in one commit if `turn`, or else one each, a compaction, and then `rest`."""
    made, v, first = OWN[own]
    t = 'w{u}'
    both = [*changes, *rest]
    said = [made, *['begin'] * turn, *[replaced(c.text(), t) for c in changes], *['commit'] * turn, look(t, v, True), "call system.rewrite_data_files(table => 'w{u}', options => map('rewrite-all', 'true'))", look(t, v, True)]
    said += [replaced(c.text(), t) for c in rest] + [look(t, v, True), 'drop table w{u}']
    n, m = len(changes), len(rest)
    # If a statement fails, all of its transaction is undone, and the rest still comes. Outside of one the answers end there.
    instead = (meaning(first, rest), 0, m, [held(0, v, True), held(0, v, True), held(m, v, True)], None)
    return ' ;; '.join(said), (meaning(first, both), n * turn, n + m, [held(n, v, True), held(n, v, True), held(n + m, v, True)], instead)


# ---- statements

def alone():
    """Statements that read one table."""
    conds = ['a.k = 1', 'a.k is null', 'a.x > 0', 'a.x is not null', 'a.k = a.x', 'a.k = 0 or a.x = 1', 'not (a.k = 1)', 'a.k in (select x from T)', 'a.x = (select max(x) from T)', 'a.x < (select count(*) from T)', "a.s = 'b'", 'true', 'false', 'null']
    for c in conds:
        yield Delete(c)
        yield Update({'x': 'a.x + 1'}, c)
        yield Update({'k': 'a.x', 'x': 'cast(a.k as integer)'}, c)
        yield Update({'k': 'null', 's': "'new'"}, c)
        yield Update({'x': '(select min(x) from T)', 'k': 'coalesce(a.k, 0) + 1'}, c)


def joined():
    """UPDATE .. FROM and DELETE .. USING."""
    one = '(select k, max(x) x, count(*) n from B group by k) b'
    for on in ('a.k = b.k', 'a.k = b.k and a.x < b.x', 'a.k is not distinct from b.k', 'a.x = b.k', 'a.k = b.k or a.x = b.x', 'b.x = 1', 'a.k = b.k and a.x = 1'):
        yield Delete(on, 'B b')
        yield Update({'x': 'a.x + 1', 's': "'new'"}, on, 'B b')
        yield Update({'k': 'a.x'}, on, 'B b')
        if ' or ' not in on and 'b.k' in on:
            yield Update({'x': 'b.x', 'k': 'a.k + 1'}, on, one)
            yield Update({'k': 'b.n', 'x': 'a.x'}, on, one)
    yield Delete('a.k in (select k from B)')
    yield Delete('a.k not in (select k from B)')
    yield Delete('not exists (select 1 from B b where a.k = b.k and a.x = b.x)')
    yield Update({'x': '(select cast(count(*) as integer) from B b where a.k = b.k)'}, 'a.k is not null')
    yield Update({'k': '(select max(b.k) from B b where a.x = b.x)'})


ON = ['a.k = b.k', 'a.k = b.k and a.x = b.x', 'a.k is not distinct from b.k', 'a.k = b.k and b.x = 1', 'a.k = b.k and a.x = 1', 'a.x < b.x', 'a.k = 1', 'a.k = b.k or a.x = b.x', 'a.s = b.s', 'false']
MATCHED = [
    [], [(None, 'delete')], [(None, {'x': 'b.x', 's': "'new'"})], [(None, 'update set *')], [(None, {'k': 'b.x'})], [('b.x > 0', 'delete')], [('a.x = b.x', {'x': 'a.x + 1'}), (None, 'delete')],
    [('a.x is null', {'x': 'b.x'}), ('b.x is null', 'do nothing'), (None, {'k': 'null'})], [('b.x = 0', 'do nothing'), ('a.x = 1', 'delete'), ('b.x = 1', {'k': 'a.k + b.x', 'x': 'b.x'})], [('b.x = 1 and a.x = 0', 'error'), ('a.x > 0', {'x': 'a.x - 1'})],
]
MISSING = [[], [(None, 'insert *')], [('b.x is not null', ['b.k', 'b.x + 1', "'added'"])], [('b.k is null', 'do nothing'), ('b.x = 1', ['b.x', 'null', 'b.s']), (None, ['b.k', 'b.x', "'else'"])]]
OVER = [[], [(None, 'delete')], [('a.x = 1', 'delete'), (None, {'x': 'coalesce(a.x, 0) + 1'})], [('a.k is not null', {'k': 'a.x', 's': "'left'"})]]


def merges():
    n = 0
    for i, m in enumerate(MATCHED):
        for j, a in enumerate(MISSING):
            for k, o in enumerate(OVER):
                if not (m or a or o):
                    continue
                n += 1
                whens = [('matched', *w) for w in m] + [('not matched', *w) for w in a] + [('not matched by source', *w) for w in o]
                # Every combination with two conditions, and with equal keys if there is something for each kind.
                for on in dict.fromkeys([ON[n % len(ON)], ON[(n * 3 + i + k) % len(ON)]] + [ON[0]] * (n % 3 == 0)):
                    yield Merge(on, *whens)
    # Sources that are queries, or the table itself.
    up = [('matched', None, {'x': 'b.x'}), ('not matched', None, ['b.k', 'b.x', "'added'"])]
    for source in ('(select k, max(x) x, min(s) s from B group by k) b', '(select distinct k, x, s from B where x is not null) b', 'T b', '(select k, max(x) x from T group by k) b', '(select x k, x + 1 x from T where x is not null) b'):
        for on in ('a.k = b.k', 'a.k = b.k and a.x = b.x', 'a.k is not distinct from b.k'):
            yield Merge(on, *up, source=source)
            yield Merge(on, ('matched', 'a.x < b.x', 'delete'), *up, ('not matched by source', None, 'delete'), source=source)


def several():
    """Statements that follow each other. What one adds or moves the next has to find."""
    pool = [
        Update({'x': 'a.x + 1'}, 'a.k = 1'), Update({'k': 'a.x'}), Delete('a.x = 1'), Delete('a.k is null'), Insert('select x, x, s from B'), Insert('select k, x, s from T'), Delete('a.k in (select k from B)'),
        Merge('a.k = b.k', ('matched', None, {'x': 'b.x', 's': "'new'"}), ('not matched', None, 'insert *')), Merge('a.k = b.k and a.x = b.x', ('matched', None, 'delete'), ('not matched', None, 'insert *'), ('not matched by source', 'a.x = 0', {'k': 'null'})),
        Delete(), Update({'k': '0', 's': "'all'"}, 'a.k = 0 or a.x is null'),
    ]
    for i, c in enumerate(pool):
        for j, d in enumerate(pool):
            yield [c, d]
            yield [c, d, pool[(i * 3 + j * 5 + 1) % len(pool)]]


def reads(changes):
    return any(x in c.text() for c in changes for x in ('B b', 'from B'))


def changed():
    """Everything in transactions that are rolled back, as (kind of A, kind of B or None, text, what SQLite is asked)."""
    names = list(SHAPES)
    n = 0
    for c in alone():
        for shape in names:
            n += 1
            yield 'numbers3', None, *rolled_back([c], shape, n % 4 == 0)
    for c in joined():
        for k in range(2):
            n += 1
            yield *(('numbers2', 'numbers1') if n % 3 else ('numbers2', 'numbers2')), *rolled_back([c], names[n % 5], n % 4 == 0 and 'max(b.k)' not in c.text())
    for c in merges():
        n += 1
        kinds = [('numbers2', None)] if not reads([c]) else [('numbers2', 'numbers1'), ('numbers1', 'numbers2')] if n % 12 else [('numbers2', 'numbers2')]
        for a, b in kinds:
            n += 1
            yield a, b, *rolled_back([c], names[n % 5], n % 4 == 0)


def turned():
    """Several statements in a transaction that is rolled back, and in tables that keep what they do and are compacted."""
    names = list(SHAPES)
    for n, cs in enumerate(several()):
        yield 'numbers2', 'numbers1' if reads(cs) else None, *rolled_back(cs, names[(n * 2 + n // 5) % 5])
        yield *(('numbers2', 'numbers1') if n % 4 else ('numbers1', 'numbers2')), *committed(cs[:2], (n + n // 4) % 4, cs[2:], n % 3 != 0)
