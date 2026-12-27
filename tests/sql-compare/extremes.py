# extremes.py BIN SEED N: EXISTS, IN and ANY whose rows of a key are asked by one <, <=, > or >=, so that the greatest or least value of
# the key answers them, beside forms that it can't answer: two conditions, texts, wide numbers, values that a cast changes. As conditions, negated,
# as values, below OR, in DELETE and UPDATE. Values are NULL, NaN, infinite and at the ends of their types. Against DuckDB.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed); C = R.choice; T = tempfile.mkdtemp(prefix='iceblood-extremes-'); db = duckdb.connect(config={'temp_directory': T + '/spill', 'max_temp_directory_size': '1GB', 'memory_limit': '3GB'})
SIZES = [0, 40, 3000, 70_000, 260_000]
VALUES = {
    'i': "case h % 50 when 0 then 9223372036854775807 when 1 then -9223372036854775808 when 2 then null else (h // 50) % {w} end",
    'n': "case when h % 9 = 0 then null else ((h // 50) % {w})::int end",
    'd': "case h % 40 when 0 then 'nan'::double when 1 then 'inf'::double when 2 then '-inf'::double when 3 then -0.0::double when 4 then null else ((h // 50) % {w} - 20) / 4.0 end",
    'f': "case h % 40 when 0 then 'nan'::float when 1 then null else (((h // 50) % {w}) / 8.0)::float end",
    'm': "case when h % 30 = 0 then null else (((h // 50) % {w}) / 4.0)::decimal(12, 2) end",
    'e': "case when h % 30 = 0 then null else date '1969-06-01' + ((h // 50) % {w} % 40000)::int end",
    's': "case h % 60 when 0 then 'infinity'::timestamp when 1 then null when 2 then '-infinity'::timestamp else timestamp '1969-12-01' + interval 1 minute * ((h // 50) % {w})::int end",
    'z': "case when h % 60 = 1 then null else timestamptz '1969-12-01 00:00:00+00' + interval 1 minute * ((h // 50) % {w})::int end",
    'c': "case when h % 60 = 1 then null else time '01:00:00' + interval 1 second * ((h // 50) % {w} % 70000)::int end",
    't': "case when h % 30 = 0 then null else 'x' || (h // 50) % {w} end",
    'g': "case when h % 30 = 0 then null else ((h // 50) % {w})::hugeint * 100000000000000000000 end",
    'b': "case when h % 30 = 0 then null else h // 50 % 2 = 0 end"}
db.execute("set timezone = 'UTC'")
def table(k, n):
    keys, w = max(C([1, 5, 200, n // 3, n // 40]), n // 500, 1), C([2, 7, 1000, 10_000_000])
    cols = ', '.join(f'{x.format(w=w).replace("h ", f"h{j} ")} {c}' for j, (c, x) in enumerate(VALUES.items()))
    db.execute(f"""create or replace table t{k} as select r, case when r % 17 = 3 then null else hash(r, {k}) % {keys} end::bigint k, 'k' || hash(r, {k + 9}) % {max(keys // 4, 1)} p, r % 10 q,
        {cols} from (select r, {', '.join(f'(hash(r, {k * 100 + j}) // 4)::bigint h{j}' for j in range(len(VALUES)))} from range({n}) x(r))""")
    db.execute(f"copy t{k} to '{T}/t{k}.parquet' (row_group_size {C([2048, 20000, 122880])})")
def cond(a, b):
    v = C(list(VALUES)); op = C(['<', '<=', '>', '>='])
    y = C([f'{b}.{v}'] * 5 + [f'{b}.{C(["i", "n"])}' if v in 'in' else f'{b}.{v}']); x = C([f'{a}.{v}'] * 4 + [{'i': f'{a}.n + 3', 'n': f'{a}.n * 2', 'd': f'{a}.d + 1', 'm': f'{a}.m + 1', 'e': f'{a}.e + 5',
        's': f'{a}.s - interval 1 hour', 'f': f'{a}.d', 'z': f'{a}.z + interval 1 day', 't': f"{a}.t || 'a'"}.get(v, f'{a}.{v}')])
    return C([f'{y} {op} {x}', f'{x} {op} {y}']), x, y, op
def exists(a):
    k = R.randrange(len(SIZES)); b = 'b'; e, x, y, op = cond(a, b)
    key = C([f'b.k = {a}.k'] * 5 + [f'b.p = {a}.p'] * 2 + [f'b.k = {a}.k and b.p = {a}.p', f'b.k is not distinct from {a}.k', f'b.k + 1 = {a}.k', f'b.q = {a}.q'][:11 if k < 3 else 10])
    more = C([''] * 5 + [' and b.q > 3', f' and {a}.q <> 2', ' and b.k > 4', ' and b.r % 3 = 0']) + C([''] * 6 + [f' and {cond(a, b)[0]}', f' and b.r <> {a}.r'])
    p = R.random(); rows = C([f't{k} b'] * 5 + [f'(select * from t{k} union all select * from t1) b', f'(select k, p, q, max(r) r, {", ".join(f"max({v}) {v}" for v in VALUES)} from t{k} group by 1, 2, 3) b'])
    if p < .7: return f'{C(["", "", "not "])}exists (select 1 from {rows} where {key} and {e}{more})'
    if p < .85: return f'({x} {op} {C(["any", "all"])} (select {y} from {rows} where {key}{more}))'
    return f'{a}.q {C(["in", "not in"])} (select b.q from {rows} where {key} and {e}{more})'
def query():
    k = R.randrange(1, len(SIZES)); e = exists('a'); p = R.random(); w = C(['', '', '', ' and a.q < 5', ' and a.k < 90'])
    if p < .35: return f'select count(*), sum(a.r), min(a.r) from t{k} a where {e}{w}'
    if p < .5: return f'select a.q, count(*), sum(a.r) from t{k} a where {e}{w} group by 1'
    if p < .65: return f'select {e} x, count(*), sum(a.r) from t{k} a where true{w} group by 1'
    if p < .75: return f'select count(*), sum(a.r) from t{k} a where ({e} or a.q = 3){w}'
    if p < .85: return f'select count(*), sum(a.r) from t{k} a where {e} and {exists("a")}'
    if p < .92: return f'select count(*), sum(a.r) from t{k} a join t{R.randrange(1, 3)} c on a.k = c.k where {e}'
    return f'select a.r from t{k} a where {e}{w} order by a.r desc limit 7'
def changed(k):
    e = exists('x').replace(f't{k} b', f't{k} b'); return C([f'delete from x where {e}', f'update x set q = q + 100 where {e}'])
norm = lambda rows: sorted([('NULL' if v is None else str(v).lower() if isinstance(v, bool) else str(v)) for v in r] for r in rows)
def ours(q, tables=True):
    names = '; '.join(f"create temp view t{k} as select * from '{T}/t{k}.parquet'" for k in range(len(SIZES)))
    p = subprocess.run([BIN, '--no-init', '--folder', f'{T}/lake', '--workers', C('14'), '--mode', 'csv', "set timezone = 'UTC'; " + names + '; ' + q], capture_output=True, text=True, timeout=300)
    return p, [r or [''] for r in list(csv.reader(io.StringIO(p.stdout)))]
bad = refused = 0; os.makedirs(f'{T}/lake')
for i in range(N):
    if i % 40 == 0:
        for k, n in enumerate(SIZES): table(k, n)
    q = change = None
    if R.random() < .12:
        k = R.randrange(1, 4); change = changed(k); q = 'select q, count(*), sum(r) from x group by 1'
        mine = f'create or replace table x as select * exclude (g, c) from t{k}; {change}; {q}'
        if any(f'.{v} ' in change + ' ' or f'.{v})' in change for v in 'gc'): continue
    else: q = mine = query()
    try:
        if change: db.execute(f'create or replace table x as select * from t{k}'); db.execute(change)
        want = norm(db.execute(q).fetchall())
    except duckdb.Error as e: refused += 1; print('refused', str(e)[:150], mine[:300]) if '-v' in sys.argv else None; continue
    try: p, got = ours(mine)
    except subprocess.TimeoutExpired: bad += 1; print('BAD timeout', mine); continue
    got = sorted(got[-len(want):]) if want else []
    if p.returncode or got != want: bad += 1; print('BAD', mine, p.stderr[-300:], [x for x in zip(got, want) if x[0] != x[1]][:2], len(got), len(want))
print(f'{seed}: {N} queries, {bad} bad, {refused} refused by DuckDB')
subprocess.run(['rm', '-r', T]); sys.exit(bad > 0)
