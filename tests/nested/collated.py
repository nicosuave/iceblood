"""collated.py BIN SEED N [OPTIONS...]: texts with a collation inside lists, structs and maps against DuckDB: `=`, `IN`, joins, groupings, DISTINCT, windows, sorts, extrema, set operations
and list functions, over Parquet files of 60 and 6,000 rows. Which of several texts that are equal by the collation comes out is open, so results are shown folded.
A lambda's result keeps its collation here and loses it in DuckDB, so no key is made by one."""
import csv, io, os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb

BIN, SEED, N, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-collated-'); db = duckdb.connect()
WORDS = ['a', 'A', 'á', 'Á', 'b', 'B', 'ab', 'Ab', 'ÁB', 'é', 'E', 'z', 'Ñ', 'n', '', None, 'long text of its own', 'Long Text Of Its Own', 'löng text of its own']
one = lambda: C(WORDS)
for name, n in [('few', 60), ('many', 6000)]:
    db.execute(f'create table {name}(i integer, g integer, s varchar, l varchar[], st struct(a varchar, b integer), ll varchar[][], sl struct(x varchar)[])')
    db.executemany(f'insert into {name} values (?, ?, ?, ?, ?, ?, ?)', [(i, R.randrange(5), one(), C([None, [], [one()], [one(), one()], [one(), one(), one()]]), C([None, {'a': one(), 'b': R.randrange(2)}, {'a': one(), 'b': R.randrange(2)}]),
        C([None, [[one()], [one(), one()]], [[one()]]]), C([None, [{'x': one()}], [{'x': one()}, {'x': one()}]])) for i in range(n)])
    db.execute(f"copy {name} to '{T.name}/{name}.parquet' (row_group_size 2048)")
FILE = {n: f"'{T.name}/{n}.parquet'" for n in ('few', 'many')}
FOLD = {'nocase': 'lower', 'noaccent': 'strip_accents', 'nocase.noaccent': 'both'}


def query():
    kind = C(list(FOLD))
    fold = lambda e: f'lower(strip_accents(({e})::varchar))'
    def value(p='', shape=None):
        shape = shape or C(['list', 'list', 'struct', 'nested', 'field'])
        x = lambda c: f'{p}{c} collate {kind}'
        if shape == 'list': return C([f'[{x("s")}]', f'[{x("s")}, {p}s]', f'[{x("s")}, {p}l[1]]', f"list_filter([{x('s')}, 'B'], lambda e: e is not null)"])
        if shape == 'struct': return C([f"{{'a': {x('s')}, 'b': {p}g}}", f"{{'a': {x('st.a')}, 'b': {p}st.b}}", f"struct_pack(a := {x('l[1]')}, b := {p}g % 2)"])
        if shape == 'nested': return C([f'[[{x("s")}], [{p}l[1]]]', f"[{{'a': {x('s')}}}]", f"{{'a': [{x('s')}], 'b': {p}g}}"])
        return C([x('s'), x('l[1]'), x('st.a'), x('ll[1][1]'), x('sl[1].x')])
    shape = C(['list', 'list', 'struct', 'nested', 'field']); f = FILE[C(['few', 'few', 'many'])]; few = FILE['few']; x = value('', shape); y = value('', shape)
    word = C(["'a'", "'AB'", "'é'", "'LONG TEXT OF ITS OWN'"])
    return C([
        lambda: f'select {fold("k")} k, count(*) n, sum(i) s from (select {x} k, i from {f}) group by k',
        lambda: f'select {fold("k")} k, g, count(*) n from (select {x} k, g from {f}) group by grouping sets ((k), (k, g), ())',
        lambda: f'select g, count(distinct {x}) n from {f} group by g',
        lambda: f'select count(distinct {x}) n, count(distinct {y}) m from {f}',
        lambda: f'select {fold("k")} k from (select distinct {x} k from {f})',
        lambda: f'select g, {fold(f"max({x})")} a, {fold(f"min({x})")} z from {f} group by g',
        lambda: f'select i, {x} = {y} e, {x} < {y} l, {x} is distinct from {y} d from {f}',
        lambda: f'select a.i, c.i j from {few} a {C(["", "left", "full", "semi", "anti"])} join {f} c on {value("a.", shape)} = {value("c.", shape)} and a.g = c.g'.replace(' c.i j', ' a.g j') if R.random() < .3 else f'select a.i, c.i j from {few} a {C(["", "left", "full"])} join {f} c on {value("a.", shape)} = {value("c.", shape)}  and a.g = c.g',
        lambda: f'select i, row_number() over (partition by {x} order by i) n from {f}',
        lambda: f'select i, dense_rank() over (order by {x}{C(["", " desc"])}) n, count(*) over (partition by {y}) c from {f}',
        lambda: f'select i, first_value(i) over (order by {x}, i) n from {f}',
        lambda: f"select g, string_agg(i::varchar, ',' order by {x}{C(['', ' desc'])}, i) l from {f} group by g",
        lambda: f'select {fold("k")} k from (select {x} k from {f} {C(["union", "intersect", "except"])} select {value("", shape)} from {few})',
        lambda: f'select i from {f} where {x} {C(["", "not"])} in (select {value("", shape)} from {few} where i < 9)',
        lambda: f'select i from {f} where {x} in ({value("", shape)}, {value("", shape)})',
        lambda: f"select i, list_contains({value('', 'list')}, {word}) a, list_position({value('', 'list')}, {word}) b, {fold('list_sort(' + value('', 'list') + ')')} c from {f}",
        lambda: f"select i, {fold('list_sort(list_transform(list_distinct(' + value('', 'list') + '), lambda e: lower(strip_accents(e))))')} c, list_has_any({value('', 'list')}, l) d from {f} where {x} is not null",
        lambda: f"select g, list_unique(list({value('', 'field')})) u, list_contains(list({value('', 'field')}), {word}) c from {f} group by g",
        lambda: f"select {fold('u')} k, count(*) n from (select unnest({value('', 'list')}) u from {f}) group by u",
        lambda: f'select i from (select i, {x} k from {f}) where k = (select {value("", shape)} from {few} where i = {R.randrange(60)})',
        lambda: f'select g, arg_min(i, ({x}, i)) m, count(*) filter ({x} = {y}) n from {f} group by g',
        lambda: f"select {fold('k')} k, m from (select distinct on (k) k, i m from (select {x} k, i from {f}) order by k, i)",
        lambda: f"select a.i, (select count(*) from {few} c where {value('c.', shape)} = {value('a.', shape)}) n from {few} a",
        lambda: f"select {fold('k.a')} k, count(*) n from (select {{'a': s collate {kind}}} k from {f}) group by k.a",
    ])()


def show(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
def ours(q):
    try: p = subprocess.run([BIN, '--no-init', *OPTS, q], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired: return 'HUNG'
    return p.stderr[:300] if p.returncode else sorted([r or [''] for r in csv.reader(io.StringIO(p.stdout))][1:])
asked = []; refused = both = bad = 0
for _ in range(N):
    q = query()
    try: asked.append((q, sorted([[show(v) for v in r] for r in db.execute(q).fetchall()])))
    except duckdb.Error as e: asked.append((q, str(e)))
with ThreadPoolExecutor(3) as pool:
    for (q, want), got in zip(asked, pool.map(lambda a: ours(a[0]), asked)):
        if isinstance(want, str): refused += 1; continue
        if got == want: continue
        bad += 1
        if bad <= int(os.environ.get('SHOW', 12)): print('BAD', q.replace(T.name + '/', ''), '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:3], [a for a in want if a not in got][:3], len(got), len(want)), flush=True)
print(f'{SEED}: {N} queries, {refused} refused by DuckDB, {bad} bad'); sys.exit(bad > 0)
