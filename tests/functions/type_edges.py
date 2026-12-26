"""type_edges.py ICEBLOOD SEED N: values at the edges of their types, read from Parquet, against DuckDB: decimals of up to 38 decimal places around the middle between two numbers, HUGEINT and wide decimals cast to decimals that
they may not fit, moments in nanoseconds at both ends of their range, NaN of either sign, -0.0 and intervals of equal length inside lists, structs and map keys, and texts that are almost a time. The same expressions are computed
per row, in filters, as keys of groups and of joins. Constants alone are folded elsewhere and often right where columns aren't, so every expression has a column."""
import os, random, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN, SEED, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); C = R.choice
T = tempfile.TemporaryDirectory(prefix='iceblood-type-edges-'); db = duckdb.connect(); db.execute("set timezone = 'UTC'"); ROWS = 400
SCALES = [(38, 37), (38, 30), (38, 20), (38, 19), (38, 18), (38, 1), (38, 0), (30, 25), (20, 19), (20, 0), (18, 18), (18, 9), (9, 2)]
def decimal(p, s):
    """A number of `p` digits, `s` of them behind the point: random, near the end, or in the middle between two at a lower scale or next to it."""
    n = C([R.randrange(10 ** R.randint(1, p)), 10 ** p - 1 - R.randrange(3), 5 * 10 ** R.randrange(p) + C([-1, 0, 0, 1]), R.randrange(1000) * 10 ** R.randrange(max(p - 3, 1)), 10 ** R.randrange(p), 2 ** 63 + R.randint(-2, 2), 2 ** 64 + R.randint(-2, 2), 0])
    n = min(n, 10 ** p - 1); t = str(n).rjust(s + 1, '0')
    return ('-' if R.random() < .4 else '') + (t[:-s] + '.' + t[-s:] if s else t)
def near(ends): return str(C(ends) + C([0, 0, 1, -1, R.randrange(-2000, 2000), R.randrange(-10 ** 12, 10 ** 12)]))
def null(v): return 'null' if R.random() < .06 else v
LAST = 2 ** 63 - 1
NANOS = ["'1677-09-21 00:12:43.145224194'", "'1677-09-21 00:12:43.145225193'", "'1677-09-21 23:59:59.9999999'", "'1677-09-22 00:00:00'", "'2262-04-11 23:47:16.854775806'", "'2262-04-11 23:47:16.854775'", "'2262-04-11 00:00:00.0000005'", "'1969-12-31 23:59:59.9999995'", "'2024-02-29 23:59:59.999999500'", "'2024-02-29 12:00:00.000000499'", "'infinity'", "'-infinity'"]
TIMES = ['12:34', '12:34:', '12:34:56', '12:34:56.789', '12:34:56+05', '12:34:56-05:30', '12:34:+05', '+12:34:56', '-00:00:00', '12:+34:56', '12:34:-5', '24:00:00', '24:00:01', '12:60:00', '1:2:3', '12:34:56.', ' 12:34:56 ', '12:34:56Z', '::', '12::56']
REALS = ["'nan'", "-('nan'::double)", '0.0', '-0.0', '1.5', "'infinity'", "'-infinity'", 'null']
db.execute('create table t(i bigint, ' + ', '.join(f'd{j} decimal({p},{s})' for j, (p, s) in enumerate(SCALES)) + ', h varchar, b bigint, n timestamp_ns, c varchar, f double, g double, m int, e int, u int)')
for i in range(ROWS):
    row = [str(i)] + [null(decimal(p, s)) + f'::decimal({p},{s})' for p, s in SCALES]
    row += [null("'" + C([decimal(38, 0), near([2 ** 127 - 1 - 10 ** 12, -2 ** 127 + 1 + 10 ** 12, 10 ** 38, -10 ** 38, 10 ** 19, 2 ** 63])]) + "'"), null(near([LAST - 10 ** 12, -LAST + 10 ** 12, 0])), null(C(NANOS)), null("'" + C(TIMES) + "'"), C(REALS), C(REALS)]
    row += [str(C([0, 1, 1, 2, -1])), str(C([0, 30, 30, 60, -30, 1])), str(C([0, 0, 86400, 86400 * 30, -86400]))]
    db.execute(f"insert into t values ({', '.join(row)})")
FILE = f'{T.name}/t.parquet'; db.execute(f"copy t to '{FILE}' (row_group_size {C([50, 400])})")
HUGE = 'try_cast(h as hugeint)'; SPAN = ['to_months(m)', 'to_days(e)', 'to_seconds(u)', '(to_months(m) + to_seconds(u))']
def number():
    j = R.randrange(len(SCALES)); p, s = SCALES[j]; x = f'd{j}'
    if R.random() < .3: x, p, s = C([(HUGE, 39, 0), ('b', 19, 0), (f'({HUGE} // 7)', 39, 0), ('(b::hugeint * 1000)', 22, 0), ('(b::hugeint - 1)', 39, 0), (f'case when b > 0 then {HUGE} else b end', 39, 0)])
    k = R.randrange(10)
    if k == 9:
        big = C(['try_cast(h as bignum)', f'{HUGE}::bignum', 'b::bignum']); big = C([big, f'({big} {C(["+", "-"])} b::bignum)', f'-({big})'])
        return C([big, f'try_cast({big} as {C(["bigint", "int", "hugeint", "uhugeint", "ubigint"])})', f'({big} {C(["<", "=", ">="])} {C(["b", "b::bignum", "0"])})'])
    if k < 4:
        q = R.randint(1, 38); return f'try_cast({x} as decimal({q},{C([0, 0, min(q, 1), R.randint(0, q), R.randint(0, q)])}))'
    if k == 4 and s: return f"{C(['floor', 'ceil', 'round', 'trunc'])}({x})"
    # To 39 digits it fails, which the last place that is asked for rules out.
    if k == 5 and s: return f"{C(['round', 'trunc'])}({x}, {R.randint(max(s - p + 1, -18), s)})"
    if k == 6: return f'try_cast({x} as {C(["bigint", "int", "hugeint", "ubigint", "smallint", "uhugeint", "varchar"])})'
    if k == 7: return f'({x} {C(["<", "=", ">=", "is distinct from"])} {decimal(min(p, 38), s)})'
    return f'try_cast({x}::varchar as decimal(38,{C([s, 0, 10])}))'
def moment():
    c = C(["'2262-04-11 23:47:16.854776'", "'2262-04-11 23:47:16.854775'", "'1677-09-21 00:12:43.145226'", "'1677-09-21 00:12:43.145225'", "'2024-03-01'", "'1970-01-01'", "'infinity'"]); far = c == "'2262-04-11 23:47:16.854776'"
    # DuckDB refuses constants outside the range, for which what is before the last moment stands in.
    k = R.randrange(6)
    if k == 0: return (f'n {C(["<", "=", ">", "<=", ">=", "<>"])} timestamp ' + c, None) if not far else (f'n = timestamp {c}', "case when n is not null then false end")
    if k == 1: return f"n {C(['+', '-'])} interval '{C(['0 days', '1 hour', '1 microsecond', '1 day', '1 month'])}'", 'n is null or n between timestamp_ns \'1700-01-01\' and timestamp_ns \'2200-01-01\' or isinf(n)'
    if k == 2: return f'try_cast(n as {C(["date", "timestamp", "time", "timestamp_ms", "timestamp_s", "varchar"])})', None
    if k == 3: return f'n::variant::{C(["date", "timestamp", "time", "varchar", "timestamp_ns"])}', 'not isinf(n)'
    if k == 4: return f"{C(['year', 'hour', 'microsecond', 'dayofweek'])}(n)", None
    return f'try_cast(c as {C(["time", "time", "time_ns"])})', None
def real(): return C(['f', 'g', '-f', '-g', '(f + g)', "-('nan'::double)", "'nan'::double", '-0.0::double', 'f::float::double'])
SHAPES = ['[{}]', '[{}, null]', "{{'a': {}}}", "[{{'a': 1, 'b': [{}]}}]", "{{'a': {}, 'b': 'x'}}"]
def equal():
    shape = C(SHAPES); x, y = (real(), C(['f', 'g', '-g'])) if R.random() < .6 else (C(SPAN), C(SPAN))
    return shape.format(x), shape.format(y)
def keyed():
    x, y = R.sample(SPAN, 2); shape = C(['{}', '[{}]', "{{'k': {}}}"]); x, y = shape.format(x), shape.format(y)
    return C([f'map([{x}, {y}], [1, 2])', f'map_from_entries([({x}, 1), ({y}, 2)])']), f'{x} is distinct from {y}'
def query():
    k = R.randrange(10)
    if k < 4:
        v = number()
        return C([f"select i, ({v})::varchar v from '{FILE}'", f"select i from '{FILE}' where ({v}) is null", f"select ({v})::varchar v, count(*) n from '{FILE}' group by {v}"])
    if k < 6:
        v, keep = moment(); where = f' where {keep}' if keep and not keep.startswith('case') else ''
        return f"select i, ({v})::varchar v from '{FILE}'{where}", f"select i, ({keep})::varchar v from '{FILE}'" if keep and keep.startswith('case') else None
    if k == 6: v, keep = keyed(); return f"select i, cardinality({v})::int v from '{FILE}' where {keep}"
    if k == 7: v, keep = keyed(); return f"select {v} v from '{FILE}' where not ({keep})", 'refused'
    x, y = equal()
    if k == 8: return C([f"select i, {x} = {y} v, {x} < {y} w, {x} is distinct from {y} z from '{FILE}'", f"select i from '{FILE}' where {x} {C(['=', '<>', '<='])} {y}", f"select i, {y} in ({x}, {y}) v, list_contains([{x}], {y}) w from '{FILE}'"])
    return C([f"select count(*) n, min(i) i from '{FILE}' group by {y}", f"select count(distinct {y}) n from '{FILE}'", f"select dense_rank() over (order by {y}) r, i from '{FILE}'",
              f"select count(*) n, sum(a.i) s from (select i, {x} k from '{FILE}') a join (select {y} k from '{FILE}' where i < 50) b on a.k = b.k"])
def ours(q, k):
    out = f'{T.name}/out{k}.parquet'
    p = subprocess.run([BIN, '--no-init', *C([[], ['--workers', '1']]), f"copy ({q}) to '{out}'"], capture_output=True, text=True, timeout=60)
    return p.stderr.strip()[-200:] if p.returncode else out
both = theirs = alone = bad = 0; asked = []
for k in range(N):
    q = query(); q, as_theirs = q if isinstance(q, tuple) else (q, None)
    try: db.execute(f'create or replace temp table w{k} as {as_theirs if as_theirs and as_theirs != "refused" else q}'); asked.append((q, ''))
    except duckdb.Error as e: asked.append((q, str(e)[:150]))
with ThreadPoolExecutor(3) as pool:
    for k, ((q, refused), got) in enumerate(zip(asked, pool.map(lambda a: ours(a[1][0], a[0]), enumerate(asked)))):
        short, fine = q.replace(T.name, 'T'), got.endswith('.parquet')
        if refused:
            both += not fine; theirs += fine
            if fine or 'trap' in got: print('ONLY DUCKDB' if fine else 'BAD', short, '\n   ', refused if fine else got)
            bad += 'trap' in got
        elif not fine: alone += 1; bad += 'trap' in got; print('ONLY US', short, '\n   ', got)
        else:
            diff = [db.execute(f"select columns(*)::varchar from (select * from {a} except all select * from {b}) order by all limit 2").fetchall() for a, b in ((f'w{k}', f"'{got}'"), (f"'{got}'", f'w{k}'))]
            if diff != [[], []]: bad += 1; print('BAD', short, 'DuckDB', diff[0], 'ours', diff[1], flush=True)
        if fine: os.remove(got)
print(f'{SEED}: {N} queries, {both} refused by both, {theirs} only by DuckDB, {alone} only by us, {bad} bad'); sys.exit(bad > 0)
