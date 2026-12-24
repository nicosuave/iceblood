"""COLLATE against DuckDB: random queries over text that differs by case and accents.

usage: collate.py ICEBLOOD [SEED N] [-v]
Two tables of short words, 40 and 5,000 rows, are read from Parquet. Which of the texts that are equal by a collation a group shows
depends on the order its rows come in, so what a query shows of those goes through the same collation first."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

args = [a for a in sys.argv[1:] if a != '-v']
BIN = args[0]
seed, N = (int(args[1]), int(args[2])) if len(args) > 2 else (1, 400)
R = random.Random(seed)
D = tempfile.mkdtemp().replace('\\', '/')
C = duckdb.connect()
WORDS = ['a', 'A', 'á', 'Á', 'b', 'B', 'ab', 'Ab', 'aB', 'ÁB', 'àb', 'É', 'e', 'E', 'z', 'Z', 'ß', 'ẞ', 'ss', 'Ñ', 'n', 'ñ', '', ' ', 'a b', 'A B', 'x%', 'X_', '日', 'Ж', 'ж', 'I', 'i', 'İ', 'ı']
for name, n in [('small', 40), ('large', 5000)]:
    rows = [(i, R.choice(WORDS + [None]), R.choice(WORDS + [None]) if n < 100 else R.choice(WORDS) + R.choice(WORDS), R.randrange(4)) for i in range(n)]
    C.execute(f'create table {name}(i integer, s varchar, t varchar, g integer)')
    C.executemany(f'insert into {name} values (?, ?, ?, ?)', rows)
    C.execute(f"copy {name} to '{D}/{name}.parquet'")
    C.execute(f"create or replace view {name}_file as from '{D}/{name}.parquet'")

KINDS = {'nocase': 'lower({})', 'noaccent': 'strip_accents({})', 'nocase.noaccent': 'lower(strip_accents({}))', 'NOCASE': 'lower({})', '"noaccent"': 'strip_accents({})'}

def word(): return "'" + R.choice(WORDS) + "'"

def query():
    kind = R.choice(list(KINDS))
    key = lambda e: KINDS[kind].format(f'({e})::varchar')
    table = R.choice(['small', 'small', 'large'])
    f = f"'{D}/{table}.parquet'"
    def text(p=''):
        """Text with the collation."""
        c = p + R.choice('st')
        return R.choice([lambda: f'{c} collate {kind}', lambda: f'{c} collate {kind}', lambda: f"({c} || 'B') collate {kind}", lambda: f"({c} collate {kind} || {word()})", lambda: f'upper({c} collate {kind})',
                         lambda: f"coalesce({c} collate {kind}, {word()})", lambda: f"case when {p}g > 1 then {c} collate {kind} else {word()} end", lambda: f'substr({c} collate {kind}, 1, 1)', lambda: f"({c} collate {kind})::varchar"])()
    def test(p=''):
        x = text(p)
        return R.choice([lambda: f"{x} {R.choice(['=', '<>', '<', '<=', '>', '>='])} {word()}", lambda: f"{word()} {R.choice(['=', '<'])} {x}", lambda: f'{x} in ({word()}, {word()}, {word()})', lambda: f'{x} not in ({word()}, {word()})',
                         lambda: f'{x} between {word()} and {word()}', lambda: f'{x} is not distinct from {p}t', lambda: f"{x} like '%b'", lambda: f"{x} like 'A%'", lambda: f"contains({x}, {word()})", lambda: f"starts_with({x}, 'A')",
                         lambda: f"instr({x}, 'B') = 1", lambda: f'{x} = {p}t', lambda: f"nullif({x}, {word()}) is null", lambda: f"case {x} when {word()} then true else g = 1 end" if p == '' else f'{x} is null'])()
    x = text()
    shapes = [
        lambda: (f'select i from {f} where {test()} order by i', 1),
        lambda: (f'select i, {test()} as x from {f} order by i', 1),
        lambda: (f'select i from {f} order by {x}{R.choice(["", " desc", " nulls first"])}, i', 1),
        lambda: (f'select {key("k")} as k, count(*) as n, sum(i) as s from (select {x} as k, i from {f}) group by k', 0),
        lambda: (f'select {key("k")} as k, count(*) as n from (select {x} as k, g from {f}) group by grouping sets ((k), (g), ())', 0),
        lambda: (f'select g, count(distinct {x}) as n from {f} group by g', 0),
        lambda: (f'select g, {key(f"max({x})")} as a, {key(f"min({x})")} as z from {f} group by g', 0),
        lambda: (f'select {key("k")} as k from (select distinct {x} as k from {f})', 0),
        lambda: (f'select {key("k")} as k from (select {x} as k from {f} {R.choice(["union", "intersect", "except"])} select t from \'{D}/small.parquet\')', 0),
        lambda: (f"select a.i, c.i as j from '{D}/small.parquet' a {R.choice(['', 'left'])} join {f} c on {text('a.')} = c.{R.choice('st')} and a.g = c.g", 0),
        lambda: (f"select i from {f} where {x} {R.choice(['', 'not'])} in (select s from '{D}/small.parquet' where s is not null)", 0),
        lambda: (f'select i, row_number() over (partition by {x} order by i) as n, {R.choice(["rank", "dense_rank"])}() over (order by {text()}) as r from {f}', 0),
        lambda: (f'select i, {key(f"max({x}) over (partition by g order by i)")} as m from {f}', 0),
        lambda: (f'select {key("k")} as k, m from (select distinct on (k) k, i as m from (select {x} as k, i from {f}) order by k, i)', 0),
        lambda: (f"select g, string_agg(i::varchar, ',' order by {x}, i) as l from {f} group by g", 0),
        lambda: (f'select i from (select i, {x} as k from {f}) where k = {word()} or k > {word()}', 0),
        lambda: (f'select g, arg_max(i, {x} order by i) as m from {f} where i < 0 group by g', 0),
        lambda: (f"select i, {key(f'greatest({x}, {word()}, t)')} as k from {f}", 0),
        lambda: (f"select k = 'b' as x, count(*) as n from (select {x} as k from {f} union all select {word()}) group by all", 0),
        lambda: (f"select a.i, (select count(*) from '{D}/small.parquet' c where c.s = {text('a.')}) as n from '{D}/small.parquet' a", 0),
    ]
    return R.choice(shapes)()

def show(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)

checked = bad = refused = 0
todo = []
for _ in range(N):
    q, ordered = query()
    try: todo.append((q, ordered, [[show(v) for v in r] for r in C.execute(q).fetchall()]))
    except duckdb.Error as e:
        if '-v' in sys.argv: print('DUCKDB', q, str(e)[:150])
while todo:
    some = todo[:50]
    p = subprocess.run([BIN, ' '.join(f"select 'mark' as m; {q};" for q, _, _ in some)], capture_output=True)
    parts = p.stdout.decode().split('m\nmark\n')[1:]
    done = len(some) if p.returncode == 0 else len(parts) - 1
    for (q, ordered, want), part in zip(some[:done], parts):
        got = [r if r else [''] for r in csv.reader(io.StringIO('\n'.join(l for l in part.split('\n')[:-1] if not l.startswith('time_us=')) + '\n'))][1:]
        checked += 1
        if not ordered: want, got = sorted(want), sorted(got)
        if want != got:
            bad += 1
            i = next((i for i in range(len(want)) if i >= len(got) or want[i] != got[i]), len(want))
            print('DIFFERS', q, '| row', i, 'of', len(want), len(got), '| duckdb', want[i:i + 1], '| ours', got[i:i + 1])
    if p.returncode != 0:
        refused += 1
        print('REFUSED', some[done][0], '|', p.stderr.decode()[-200:].strip())
        done += 1
    todo = todo[done:]
print(f'collations: {checked} compared, {bad} differ, {refused} refused')
sys.exit(1 if bad or refused or checked < N * 0.9 else 0)
