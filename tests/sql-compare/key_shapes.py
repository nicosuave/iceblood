"""key_shapes.py BIN SEED N: joins whose build sides are unique, repeat keys a little or a lot, or hold wide keys of two columns and NULLs, against DuckDB:
INNER, LEFT, RIGHT, FULL, ASOF, range joins, semi, anti and mark joins with conditions beside the keys, NOT IN over NULLs, and the first or last groups by key
above joins. Some queries run with one worker or little memory."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from threading import Timer
import duckdb

BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(SEED); C = R.choice
db = duckdb.connect()
D = tempfile.TemporaryDirectory(prefix='key-shapes-')
BIG, MID, FEW = C([300_000, 700_000]), C([40_000, 150_000]), C([300, 3000])


def table(name, rows, span):
    """k repeats as `span` says, w is a wide number, s a text, t a time, d a date; each with some NULLs."""
    null = C([0, 7, 50])
    def n(x): return f'case when hash(i, 9 + {len(x)}) % 100 < {null} then null else {x} end' if null else x
    key = C([f'hash(i, {SEED}) % {span}', f'(i * 7919) % {span}', f'i // {max(1, rows // span)}', f'(hash(i, 1) % {span}) * 1000003'])
    db.execute(f"""create table {name} as select i::bigint id, {n(f'({key})::bigint')} k, {n(f'(hash(i, 2) % 5)::int')} g, {n(f"'k' || ({key}) % {max(2, span // 3)}")} s,
      {n(f'(({key})::hugeint * 1000000007 * 1000000007)::decimal(38,0)')} w, {n(f"timestamp '2026-01-01' + to_seconds((hash(i, 4) % 5000000)::bigint)")} t,
      {n(f'date $$2026-01-01$$ + (({key}) % 900)::int')} d, {n('(hash(i, 5) % 1000)::double / 8')} x, (hash(i, 6) % 100)::int v from range({rows}) r(i)""")
    db.execute(f"copy {name} to '{D.name}/{name}.parquet' (row_group_size {C([5000, 40000, 122880])})")


NAMES = {'big': (BIG, C([50, 5000, BIG])), 'other': (BIG // 2, C([2000, BIG])), 'mid': (MID, C([100, MID // 3, MID])), 'few': (FEW, C([20, FEW])), 'none': (0, 10)}
for name, (rows, span) in NAMES.items(): table(name, rows, span)
db.execute('set threads=3')


def on(a='a', b='b'):
    keys = C([['k'], ['k'], ['s'], ['w'], ['d'], ['k', 'g'], ['s', 'g'], ['w', 'k'], ['t', 'g']])
    how = C(['=', '=', '=', 'is not distinct from']) if len(keys) == 1 else '='
    return keys, ' and '.join(f'{a}.{k} {how} {b}.{k}' for k in keys)


def rest(): return C(['', '', '', ' and a.v < b.v', ' and a.x <> b.x', ' and b.v > 50', ' and a.v + b.v < 120'])


def pair():
    a, b = C([('big', 'few'), ('big', 'mid'), ('few', 'big'), ('mid', 'other'), ('mid', 'few'), ('big', 'none'), ('none', 'mid'), ('few', 'mid')])
    fa, fb = (C(['{0}', '{0}', '(select * from {0} where v < 40)', '(select * from {0} where g = 2)']).format(t) for t in (a, b))
    return fa, fb


def sums(two=True):
    b = ', count(b.id), sum(b.v), min(b.t), max(b.s)' if two else ''
    return 'count(*), count(a.id), sum(a.v), sum(a.x), max(a.t), min(a.s)' + b


def query():
    a, b = pair(); _, cond = on()
    kind = C(['join', 'join', 'asof', 'range', 'exists', 'in', 'mark', 'top', 'top', 'top', 'parts'])
    if kind == 'join': return f'select {sums()} from {a} a {C(["join", "left join", "right join", "full join"])} {b} b on {cond}{rest()}'
    if kind == 'asof':
        by, op = C(['k', 's', 'g', 'd']), C(['>=', '>', '<=', '<'])
        # Of ties in b.t any row may come, so only b.t itself is compared.
        return f'select count(*), sum(a.v), count(b.t), sum(epoch(b.t)::bigint), min(b.t) from {a} a asof {C(["join", "left join"])} {b} b on a.{by} = b.{by} and a.t {op} b.t'
    if kind == 'range':
        lo = C(["b.t - interval 40 minutes and b.t", "b.t and b.t + interval 1 hour"])
        return f'select {sums()} from {a} a {C(["join", "left join"])} (select * from {b} where v < 3) b on a.t between {lo}'
    if kind == 'exists': return f'select {sums(False)} from {a} a where {C(["", "not "])}exists (select 1 from {b} b where {cond}{rest()})'
    # Correlated by g, of 5 values, a NOT IN or an IN used as a value compares all pairs of a group and takes minutes.
    if kind == 'in':
        k = C(['k', 's', 'd', 'w'])
        return f'select {sums(False)} from {a} a where a.{k} {C(["", "not "])}in (select b.{k} from {b} b {C(["", "where b.k is not null", "where b.d = a.d", "where b.d = a.d and b.v > 30"])})'
    if kind == 'mark':
        k = C(['k', 's', 'd'])
        return f'select a.{k} in (select b.{k} from {b} b {C(["", "where b.d = a.d"])}) m, count(*), sum(a.v) from {a} a group by 1'
    if kind == 'parts': return f"select {C(['hour(a.t)', 'dayofweek(a.d)', 'minute(a.t)', 'second(a.t)', 'week(a.t)'])} p, date_trunc('{C(['day', 'week', 'hour', 'month'])}', b.t) q, count(*), sum(b.v) from {a} a {C(['join', 'left join'])} (select * from {b} where v < 10) b on {cond} group by 1, 2"
    key = C(['a.k', 'a.s', 'a.d', 'a.t', 'a.w', 'a.k, a.g', 'b.k', 'b.s', 'a.x'])
    how = C(['join', 'join', 'left join', 'right join', 'full join', 'semi join', 'anti join'])
    if how[:4] in ('semi', 'anti'): key = key.replace('b.', 'a.')
    direction = C(['', ' desc', ' nulls first', ' desc nulls last'])
    order = ', '.join(k + direction for k in key.split(', '))
    tail = C(['', '', ', count(*) desc'])
    has = C(['', '', '', ' having count(*) > 2'])
    return f'select {key}, {sums(how[:4] not in ("semi", "anti"))} from {a} a {how} {b} b on {cond}{rest()}{C(["", "", " where a.v > 20"])} group by {key}{has} order by {order}{tail} limit {C([1, 5, 20, 1000])}{C(["", "", " offset 3"])}'


def norm(v): return f'{float(v):.6g}' if '.' in v and v.replace('.', '', 1).replace('-', '', 1).replace('e+', '').isdigit() else v


def ask(q, how, want):
    s = q
    for t in NAMES: s = s.replace(f'from {t} ', f"from '{D.name}/{t}.parquet' ").replace(f'join {t} ', f"join '{D.name}/{t}.parquet' ")
    r = subprocess.run([BIN, '--no-init', *how, f'select columns(*)::varchar from ({s}) z'], capture_output=True, text=True, timeout=120)
    if r.returncode: return r.stderr[-300:]
    import csv, io
    got = sorted([norm(v) for v in x] for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
    return '' if got == want else f'{len(got)} rows for {len(want)}, such as {[x for x in zip(got, want) if x[0] != x[1]][:1]}'


bad = late = refused = 0; jobs = []
with ThreadPoolExecutor(2) as pool:
    for _ in range(N):
        q = query(); slow = Timer(8, db.interrupt); slow.start()
        try: want = sorted([norm('NULL' if v is None else v) for v in x] for x in db.execute(f'select columns(*)::varchar from ({q}) z').fetchall())
        except duckdb.InterruptException: late += 1; continue
        except duckdb.Error as e: refused += 1; print('refused', q, str(e)[:200]) if refused < 3 else 0; continue
        finally: slow.cancel()
        how = C([[], [], [], ['--workers', '1'], ['--workers', '3'], ['--memory', '60'], ['--memory', '150']])
        jobs.append((q, how, pool.submit(ask, q, how, want)))
    for q, how, f in jobs:
        try: r = f.result()
        except subprocess.TimeoutExpired: r = 'took more than 2 minutes'
        if r: bad += 1; print('BAD', how, q, r[:600], flush=True)
print(f'{SEED}: {len(jobs)} queries, {bad} bad, {late} slow in DuckDB, {refused} refused by it'); sys.exit(bad > 0)
