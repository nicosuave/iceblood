"""collated_columns.py BIN SEED TABLES [OPTIONS...]: tables whose text columns have a collation, against DuckDB tables declared alike: inserts, UPDATE, DELETE and MERGE by those columns, partitions, sort orders and small
row groups, then filters that bounds could prune by, joins, groupings, DISTINCT, windows, set operations and top-N, none of which names the collation. Of several texts that are equal by it any may come out, so results are folded."""
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, SEED, TABLES, OPTS = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), sys.argv[4:]
R = random.Random(SEED); C = R.choice; T = tempfile.TemporaryDirectory(prefix='iceblood-collated-'); db = duckdb.connect()
STEMS = ['a', 'b', 'ab', 'é', 'e', 'z', 'n', 'ñ', 'ma', 'long text of its own ', 'x']
def word(): w = C(STEMS) + C(['', '', '1', '2', 'b', 'É']); return C([str, str.upper, str.capitalize, str.swapcase])(w)
def lit(): return "'" + word() + "'"
def run(q):
    p = subprocess.run([BIN, '--no-init', '--folder', T.name + '/lake', *OPTS, q], capture_output=True, text=True, timeout=60)
    return p.stderr[:300] if p.returncode else [r or [''] for r in csv.reader(io.StringIO(p.stdout))][1:]
def show(v): return 'NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)
fold = lambda e: f'lower(strip_accents(({e})::varchar))'
asked = refused = bad = 0
def differ(what, q, got, want):
    global bad; bad += 1
    if bad <= int(os.environ.get('SHOW', 12)): print('BAD', what, '\n  ', q, '\n   ', got if isinstance(got, str) else ([a for a in got if a not in want][:3], [a for a in want if a not in got][:3], len(got), len(want)), flush=True)
os.mkdir(T.name + '/lake')
for k in range(TABLES):
    kinds = {c: C(['nocase', 'noaccent', 'nocase.noaccent', 'nocase', None]) for c in 'st'}; n = C([40, 700, 9000]); t, u = f't{k}', f'u{k}'
    cols = 'i int, ' + ', '.join(f'{c} varchar' + (f' collate {x}' if x else '') for c, x in kinds.items()) + ', g int'
    some = lambda n, at: ', '.join(f"({at + i}, {lit() if R.random() > .08 else 'null'}, {lit() if R.random() > .08 else 'null'}, {R.randrange(4)})" for i in range(n))
    made = C(['', '', ' partitioned by (s)', ' partitioned by (bucket(4, s))', ' partitioned by (truncate(1, s))', ' partitioned by (g)'])
    steps = [(f"create table {t} ({cols}){made} with ('format-version' = '{C([2, 3])}', 'write.parquet.row-group-limit' = '{C([500, 100000])}')", f'create table {t} ({cols})'), (f'create table {u} ({cols})',) * 2]
    rows = some(min(n, 700), 0); steps.append((f'insert into {t} values {rows}',) * 2)
    if n > 700: steps.append((f'insert into {t} select i + 700 * r, s, t, g from {t}, range(1, 13) x(r)',) * 2)
    steps += [(f'insert into {t} select * from {t} where g = 1 order by s, i',) * 2] * (R.random() < .3) + [(f'insert into {u} values {some(60, 0)}',) * 2]
    test = lambda p='': C([lambda: f'{p}{C("st")} {C(["=", "=", "<>", "<", "<=", ">", ">="])} {lit()}', lambda: f'{p}s in ({lit()}, {lit()}, {lit()})', lambda: f'{p}s not in ({lit()}, {lit()})', lambda: f'{p}{C("st")} between {lit()} and {lit()}', lambda: f"{p}s like '{word()[0]}%'",
        lambda: f"starts_with({p}s, '{word()[0]}')", lambda: f'{p}s = {p}t', lambda: f'{p}t > {p}s', lambda: f'({p}s = {lit()} or {p}t < {lit()})', lambda: f'{p}s is not distinct from {lit()}', lambda: f'coalesce({p}s, {p}t) = {lit()}', lambda: f'{p}s in (select {C("st")} from {u} where i < 6)'])()
    for _ in range(C([0, 2, 5])):
        steps.append((C([lambda: f'delete from {t} where {test()} and g = {R.randrange(4)}', lambda: f'update {t} set t = {lit()} where {test()} and g < 2', lambda: f'update {t} set s = t where {test()}', lambda: f'insert into {t} values {some(30, 20000 + R.randrange(9000))}',
            lambda: f'merge into {t} using (select s, max(i) i from {u} group by s) v on {t}.s = v.s when matched and {t}.g > 1 then update set g = 9 when not matched then insert values (v.i + 50000, v.s, null, 3)', lambda: f'delete from {t} where {test()} and s in (select s from {u} where g = 2)'])(),) * 2)
    history = '; '.join(a for a, _ in steps)
    try:
        for _, q in steps: db.execute(q)
    except duckdb.Error as e: refused += 1; print('DuckDB refuses', str(e)[:200]) if os.environ.get('WHY') else None; continue
    got = run(history)
    if isinstance(got, str) and 'different collations' in got: refused += 1; continue
    if isinstance(got, str): differ('table', history[:3000] if os.environ.get('LONG') else history[:200], got, []); continue
    qs = [f'select i, {fold("s")} s, {fold("t")} t, g from {t}']
    for _ in range(24):
        x = C('st'); qs.append(C([
            lambda: f'select i from {t} where {test()}', lambda: f'select i from {t} where {test()}', lambda: f'select i from {t} where {test()} and {test()}', lambda: f'select count(*), count({x}), {fold(f"min({x})")}, {fold(f"max({x})")} from {t} where {test()}',
            lambda: f'select {fold(x)} k, count(*) n, sum(i) q from {t} group by {x}', lambda: f'select {fold(f"min({x})")} a, {fold(f"max({x})")} b, count(distinct {x}) n from {t}', lambda: f'select g, count(distinct {x}) n, count(distinct t || s) m from {t} group by g',
            lambda: f'select a.i, b.i j from {t} a {C(["join", "left join", "full join"])} {u} b on a.{x} = b.{x} and a.g = b.g', lambda: f'select a.i from {u} a {C(["semi", "anti"])} join {t} b on a.{x} = b.{x}', lambda: f'select i from {t} where {x} {C(["in", "not in"])} (select {x} from {u} where {x} is not null and i < 20)',
            lambda: f'select i from {t} order by {x} {C(["", "desc"])} {C(["nulls first", "nulls last"])}, i limit {C([5, 40])}', lambda: f'select i, dense_rank() over (order by {x}) r, count(*) over (partition by {x}) n from {t}', lambda: f'select {fold(x)} k from (select {x} from {t} {C(["union", "intersect", "except"])} select {x} from {u})',
            lambda: f'select {fold("k")} k, n from (select {x} k, count(*) n from {t} group by {x}) where k > {lit()}', lambda: f'select {fold("k")} k, count(*) n from (select {x} k from {t} union all select {x} from {u}) group by k', lambda: f'select distinct on ({x}) i from {t} order by {x}, i',
            lambda: f'select a.i, (select count(*) from {t} b where b.{x} = a.{x}) n from {u} a', lambda: f'select g, {x} = lag({x}) over (partition by g order by i, s, t) e, i from {t}'])())
    for q in qs:
        try: want = sorted([show(v) for v in r] for r in db.execute(q).fetchall())
        except duckdb.Error: refused += 1; continue
        asked += 1; got = run(q); got = got if isinstance(got, str) else sorted(got)
        if isinstance(got, str) and 'different collations' in got: refused += 1; continue  # DuckDB takes the one of the left side for IN over a query.
        if got != want: differ(f'{kinds}{made}', q, got, want)
print(f'{SEED}: {TABLES} tables, {asked} queries, {refused} refused by one of both, {bad} bad'); sys.exit(bad > 0)
