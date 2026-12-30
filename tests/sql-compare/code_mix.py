# Counts, sums and averages of one dictionary-encoded column, filtered and grouped, in every place a query can hold them, against DuckDB:
# all column types, predicates that keep NULLs, texts, OR and IN lists, HAVING, CTEs read twice, joins on the groups, unions, views.
# Usage: code_mix.py BIN SEED N
import csv, io, os, random, subprocess, sys, tempfile, duckdb, pyarrow as pa, pyarrow.parquet as pq
B, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); r = random.Random(seed); C = r.choice
c = duckdb.connect(); T = tempfile.TemporaryDirectory(prefix='code-mix-'); d = T.name
TY = {
 'TINYINT': (lambda v: v % 250 - 125), 'SMALLINT': (lambda v: v * 3 - 900), 'INTEGER': (lambda v: v * C([1]) - 20), 'BIGINT': (lambda v: v * 4611686018427387 % 2**63 - 2**62),
 'UBIGINT': (lambda v: v * 1000003), 'DECIMAL(38,0)': (lambda v: v * 10**20 - 10**21), 'DECIMAL(9,2)': (lambda v: f'{v - 30}.25'), 'DECIMAL(18,3)': (lambda v: f'{v * 10**11}.125'), 'DECIMAL(30,4)': (lambda v: f'{v * 10**20}.5'),
 'DOUBLE': (lambda v: ['0.0', '-0.0', 'nan', 'inf', '-inf'][v] if v < 5 else f'{v / 8}'), 'FLOAT': (lambda v: ['-0.0', 'nan'][v] if v < 2 else f'{v / 4}'), 'BOOLEAN': (lambda v: 'true' if v % 2 else 'false'),
 'DATE': (lambda v: f'{1960 + v % 100}-0{1 + v % 9}-1{v % 10}'), 'TIMESTAMP': (lambda v: f'2024-01-{1 + v % 28:02} {v % 24:02}:00:00.{v:06}'), 'TIME': (lambda v: f'{v % 24:02}:{v % 60:02}:00'),
 'VARCHAR': (lambda v: ['', ' ', 'NULL', 'é', 'a' * 40, 'a' * 41, 'val_1'][v] if v < 7 else f'val_{v}' + 'x' * (v % 17)), 'UUID': (lambda v: f'{v * 2654435761 % 2**32:08x}-0000-4000-8000-{v:012x}'),
}
tabs = []
def many(t):
    # So many values that a worker fills several tables of groups with one row group's dictionary.
    n, m, g = C([(420000, 70000, 3), (600000, 70000, 4), (900000, 150000, 3), (900000, 100000, 4)]); ks = ['INTEGER', 'BIGINT', 'DOUBLE', 'DECIMAL(18,3)', 'DATE']; st = C([7919, 104729, 1299709])
    e = [f'(i * {st} % {m})::int', f'(i * {st} % {m})::bigint * 1000003', f'(i * {st} % {m}) / 8.0', f'(i * {st} % {m} - 500)::decimal(18, 3) / 4', f"date '1970-01-01' + (i * {st} % {m})::int"]
    e = [f"case when i % {C([3, 1000])} = 0 then null else {x} end::{k} c{j}" if r.random() < .4 else f"({x})::{k} c{j}" for j, (x, k) in enumerate(zip(e, ks))]
    c.execute(f"create table t{t} as select {', '.join(e)}, i as id from range({n}) x(i)"); os.mkdir(f'{d}/t{t}')
    c.execute(f"copy t{t} to '{d}/t{t}/0.parquet' (row_group_size {n // g}, dictionary_size_limit 1000000)")
    tabs.append((f't{t}', ks, {j: [str(v) for v, in c.execute(f'select distinct c{j}::varchar from t{t} where id < 40 and c{j} is not null').fetchall()] for j in range(5)}))
for t in range(5):
    if t == 4: many(t); break
    cols = {}; n = C([900, 5000, 30000, 130000])
    ks = r.sample(list(TY), 5); vals = {}
    for j, k in enumerate(ks):
        m = C([1, 2, 3, 5, 17, 60, 64, 65, 130, 300, 2000, 9000]); vals[j] = sorted({str(TY[k](v)) for v in range(min(m, n))})
    q = []
    for j, k in enumerate(ks):
        m = len(vals[j]); lst = '[' + ','.join("'" + x + "'" for x in vals[j]) + ']'
        code = C([f'(i // {C([1, 9, 300, 5000])}) % {m}', f'((hash(i + {j}) >> 2)::bigint % {m})', f'case when i % {C([7, 50])} = 0 then (hash(i) >> 2)::bigint % {m} else {r.randrange(m)} end', f'(i * i) % {m}'])
        v = f"({lst}[({code})::bigint + 1])::{k}"
        if r.random() < .55: v = f"case when {C([f'i % {C([2, 9, 1000])} = 0', 'i // 700 % 3 = 1', f'(hash(i) >> 2)::bigint % 5 = 0'])} then null else {v} end"
        q.append(f'{v} as c{j}')
    os.mkdir(f'{d}/t{t}'); c.execute(f"create table t{t} as select {', '.join(q)}, i as id from range({n}) x(i)")
    F = C([1, 2, 3]); arrow = r.random() < .5 and not any(k in ('UUID', 'TIME') for k in ks)
    for f in range(F):
        s = f"from t{t} where id % {F} = {f}" if C([0, 1]) or F == 1 else f"from t{t} where id >= {n * f // F} and id < {n * (f + 1) // F}"
        s = f"from t{t} where id >= {n * f // F} and id < {n * (f + 1) // F}"
        if arrow: pq.write_table(c.sql(s).to_arrow_table(), f'{d}/t{t}/{f}.parquet', row_group_size=C([2048, 9000, 40000, 200000]), use_dictionary=C([True, True, True, False]), data_page_size=C([600, 9000, 1 << 20]), data_page_version=C(['1.0', '2.0']), dictionary_pagesize_limit=C([300, 9000, 1 << 20]), compression=C(['snappy', 'zstd', 'none']))
        else: c.execute(f"copy ({s}) to '{d}/t{t}/{f}.parquet' (row_group_size {C([2048, 10240, 40960, 200000])}, parquet_version {C(['v1', 'v2'])}{C(['', ', dictionary_size_limit 20', ', dictionary_size_limit 100000'])})")
    tabs.append((f't{t}', ks, vals))
SUM = {k for k in TY if k not in ('DATE', 'TIMESTAMP', 'TIME', 'VARCHAR', 'UUID', 'BOOLEAN')}
def pred(x, k, vs):
    L = lambda: f"'{C(vs)}'::{k}" if r.random() < .85 else (f"'{TY[k](3)}'::{k}")
    P = [f'{x} = {L()}', f'{x} <> {L()}', f'{x} is distinct from {L()}', f'{x} is not distinct from {L()}', f'{x} is null', f'{x} is not null', f'{x} is null or {x} = {L()}', f'{x} is null or {x} > {L()}',
         f'{x} in ({L()}, {L()}, {L()})', f'{x} not in ({L()}, {L()})', f'{x} in ({L()}, null)', f'{x} = {L()} or {x} = {L()}', f'not ({x} = {L()} or {x} > {L()})', f'coalesce({x}, {L()}) = {L()}', f'({x} = {L()}) is not true']
    if k != 'BOOLEAN': P += [f'{x} > {L()}', f'{x} <= {L()}', f'{x} between {L()} and {L()}', f'{x} > {L()} and {x} <> {L()}', f'{x} < {L()} or {x} > {L()}', f'{x} >= {L()} and {x} < {L()} and {x} is not null']
    if k == 'VARCHAR': P += [f"{x} <> ''", f"{x} like 'val%'", f"{x} like '%1%'", f"{x} not like '%x'", f"length({x}) > 5", f"starts_with({x}, 'val_1')", f"{x} ilike 'VAL_1%'", f"{x} || '' <> 'a'"]
    if k in SUM and k not in ('DOUBLE', 'FLOAT'): P += [f'{x} % 2 = 0', f'abs({x}) > 5', f'{x} in ({", ".join(L() for _ in range(30))})']
    if k == 'BOOLEAN': P += [x, f'not {x}', f'{x} is true', f'{x} is not true']
    return C(P)
def aggs(x, k):
    A = ['count(*)', f'count({x})', 'count(*)', 'count(1)'] + ([f'sum({x})', f'avg({x})'] if k in SUM and k not in ('DOUBLE', 'FLOAT') else [])
    if r.random() < .15: A += [f'min({x})', f'max({x})', f'count(distinct {x})', f'count(*) filter ({x} is not null)', f'bool_and({x} is null)']
    return r.sample(A, r.randint(1, min(3, len(A))))
def one(grouped, tab=None):
    t, ks, vals = tab or C(tabs); j = r.randrange(5); k = ks[j]; x = f'c{j}'; w = [pred(x, k, vals[j]) for _ in range(C([0, 1, 1, 1, 2]))]
    if r.random() < .08: j2 = r.randrange(5); w.append(pred(f'c{j2}', ks[j2], vals[j2]))
    if r.random() < .06: w.append(f'id {C(["<", ">="])} {C([2048, 5000, 20000])}')
    w = ' where ' + ' and '.join(f'({p})' for p in w) if w else ''
    a = aggs(x, k); al = ', '.join(f'{y} as a{i}' for i, y in enumerate(a))
    if not grouped: return f'select {al} from {{{t}}}{w}', len(a), k
    h = C(['', '', '', ' having count(*) > 3', f' having count({x}) > 0', f' having {x} is not null'])
    return f'select {x} as g, {al} from {{{t}}}{w} group by {C([x, "1", "all"])}{h}', len(a), k
def query():
    if r.random() < .12: a, n, k = one(True, tabs[-1]); return f'select count(*), sum(a0), max(a0) from ({a})'
    K = r.random(); q, n, k = one(r.random() < .65)
    if K < .55: return q
    if K < .62: a, _, _ = one(False); return f'select ({a.replace("select ", "select max(a0) from (select ", 1)})) s, z.* from ({q}) z'
    if K < .70: tab = C(tabs); a, n1, _ = one(True, tab); return f'with w as ({a}) select x.g, x.a0, y.a0 from w x join w y on x.g is not distinct from y.g'
    if K < .78: a, _, _ = one(True); b, _, _ = one(True); return f'select g::varchar, a0::varchar from ({a}) union all select g::varchar, a0::varchar from ({b})'
    if K < .85: a, _, k = one(True); return f'select g, a0 from ({a}) order by a0::varchar desc, g::varchar limit {C([1, 3, 10])}'
    if K < .90:
        t, ks, vals = C(tabs); j = r.randrange(5); p = pred(f'c{j}', ks[j], vals[j]); return f'select distinct c{j} from {{{t}}} where {p}'
    if K < .95:
        t, ks, vals = C(tabs); j = r.randrange(5); return f'select c{j}, count(*) from {{{t}}} where c{j} in (select c{j} from {{{t}}} where {pred(f"c{j}", ks[j], vals[j])}) group by 1'
    t, ks, vals = C(tabs); j = r.randrange(5); x = f'c{j}'; return f'select {x}, grouping({x}), count(*), count({x}) from {{{t}}} where {pred(x, ks[j], vals[j])} group by rollup({x})'
def norm(v):
    if v is None or v == 'NULL' and False: return 'NULL'
    v = str(v)
    try:
        if v.lower() in ('nan', '-nan', 'inf', '-inf', 'infinity', '-infinity'): return v.lower().replace('infinity', 'inf').replace('-nan', 'nan')
        if '_' in v or v.strip() != v: return v
        if any(x in v for x in '.e') and not v.count(':') : f = float(v); return '%.12g' % (f + 0.0 if f else 0.0)
        if v == '-0': return '0'
    except ValueError: pass
    return v
def run(qs, opts):
    p = subprocess.run([B, '--no-init', *opts, ''.join(q + ";select '#####' as mark;" for q in qs)], capture_output=True, text=True, timeout=100)
    out, cur = [], []
    for row in csv.reader(io.StringIO(p.stdout)):
        if row == ['mark']: continue
        if row == ['#####']: out.append(sorted(tuple(map(norm, x)) for x in cur[1:])); cur = []
        else: cur.append(row or [''])
    return out, p.stderr[-300:]
bad = ref = full = skip = 0; ours = {t: f"'{d}/{t}/*.parquet'" for t, _, _ in tabs}; same = {t: t for t in ours}; done = 0
# One worker has all the groups of each column of the last table.
for j in range(5):
    q = f'select count(*), sum(n)::bigint, max(n) from (select c{j}, count(*) n from {{t4}} group by 1)'; w = [tuple(map(str, x)) for x in c.execute(q.format(**same)).fetchall()]; g, err = run([q.format(**ours)], ['--workers', '1'])
    if g != [w]: bad += 1; print('BAD many groups', j, g, w, err, flush=True)
while done < N:
    qs, want = [], []
    while len(qs) < 25 and done < N:
        done += 1; q = query()
        try: rows = c.execute('select columns(*)::varchar from (' + q.format(**same) + ')').fetchall()
        except duckdb.Error as e: skip += 1; continue
        qs.append(q.format(**ours)); want.append(sorted(tuple(map(norm, x)) for x in rows)); full += len(rows) > 0
    opts = C([[], ['--workers', '1'], ['--workers', '1'], ['--workers', '7'], ['--memory', '80']])
    got, err = run(qs, opts)
    if len(got) < len(qs): got = []
    for i, q in enumerate(qs):
        g = got[i] if got else (run([q], opts)[0] or [None])[0]
        if g is None: ref += 1; print('REFUSED', opts, q.replace(d, ''), run([q], opts)[1][-250:], flush=True)
        elif g != want[i]: bad += 1; print('BAD', opts, q.replace(d, ''), [x for x in g if x not in want[i]][:3], [x for x in want[i] if x not in g][:3], len(g), len(want[i]), flush=True)
print(f'{seed}: {N} queries, {bad} bad, {ref} refused, {full} not empty, {skip} refused by DuckDB')
