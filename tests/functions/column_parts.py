"""column_parts.py BINARY SEED ROUNDS: rounding of decimals and parts of dates and timestamps over whole columns, some of whose batches
have only small values, as vector loops want them, and others far ones, nulls or infinities. Compared with DuckDB row by row."""
import random, subprocess, sys, tempfile, duckdb
B, SEED, N = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); R = random.Random(SEED); D = tempfile.mkdtemp().replace('\\', '/')
c = duckdb.connect(); c.sql("set timezone = 'UTC'")
PARTS = ['week', 'isoyear', 'yearweek', 'doy', 'quarter', 'dow', 'isodow', 'year', 'month', 'day', 'decade', 'century', 'hour']
STARTS = ['week', 'year', 'quarter', 'month', 'day', 'decade', 'isoyear', 'hour', 'minute', 'second', 'milliseconds']
def days():
    lo, hi = R.choice([('1970-01-01', '2038-01-01'), ('0001-01-01', '9999-12-31'), ('9999-12-01', '9999-12-31'), ('0001-01-01', '0001-01-20'), ('1899-12-20', '1900-03-10'), ('9990-01-01', '12000-01-01')])
    v = f"(date '{lo}' + (random() * (date '{hi}' - date '{lo}'))::int)"
    if R.random() < .2: v = f"case when random() < .001 then date '{R.choice(['infinity', '-infinity', '0044-03-15 (BC)', '0001-01-01 (BC)'])}' else {v} end"
    return v if R.random() < .5 else f'case when random() < .9 then {v} end'
def number(p, s):
    top = 10 ** R.choice([p, min(p, 9), min(p, 8), min(p, 5), min(p, 3)]); v = f'({R.choice(["", "-"])}{top - 1} * random() + {R.choice([0, 0, -top // 2])})'
    return f"case when random() < {R.choice([.9, 1.1])} then (({v})::hugeint % {top}::hugeint)::decimal(38, 0) * 1e-{s}::decimal(38, {s}) end::decimal({p}, {s})" if p < 19 and s < 10 else f"(({v})::hugeint % {top}::hugeint)::decimal({p}, 0)"
bad = refused = 0
for n in range(N):
    p = R.choice([4, 9, 12, 18]); s = R.randint(0, min(p - 1, 9)); c.sql(f'select setseed({R.random()})')
    rows = R.choice([3, 2048, 5000])
    c.sql(f"copy (select i, {days()} d, {days()}::timestamp + to_microseconds((random() * 86399999999)::bigint) t, {number(p, s)} x, (random() * {10 ** R.randint(1, 18)})::bigint * {R.choice([1, -1])} k from range({rows}) r(i)) to '{D}/c.parquet'")
    for _ in range(12):
        v = R.choice(['d', 't']); k = R.randint(-3, s + 1); to = R.randint(1, p); u = R.randint(0, min(to, s + 1))
        e = R.choice([f"date_part('{R.choice(PARTS)}', {v})", f"date_part('{R.choice(PARTS)}', {v})", f"date_trunc('{R.choice(STARTS)}', {v})", f"round(x, {k})", f"floor(x)", f"ceil(x)", f"round(k, {R.randint(-17, 0)})",
                      f"x::{R.choice(['int', 'bigint', 'smallint', f'decimal({to},{u})'])}", f"try_cast(x as decimal({to},{u}))", f"weekofyear({v})", f"dayofyear({v}) + quarter({v})", f"last_day({v})",
                      f"date_diff('{R.choice(['day', 'hour', 'minute', 'second', 'milliseconds', 'week', 'month'])}', {R.choice(['t, d::timestamp', 't, t', "t, timestamp '2001-02-03 04:05:06'", "timestamp '1969-12-31 23:59:59', t", "d, date '2001-02-03'"])})"])
        q = f"select i, {e} y from '{D}/c.parquet'" + R.choice(['', '', f' where i % 7 <> {R.randrange(7)}'])
        try: want = c.sql(q + ' order by i').fetchall()
        except duckdb.Error as x: want = None if 'range' in str(x) or 'Conversion' in str(x) or 'cast' in str(x) or 'verflow' in str(x) else str(x)
        r = subprocess.run([B, f"copy ({q}) to '{D}/o.parquet'"], capture_output=True, text=True)
        got = None if r.returncode else c.sql(f"select * from '{D}/o.parquet' order by i").fetchall()
        refused += got is None
        if got != want:
            bad += 1; at = [(a, b, c.sql(f"select * from '{D}/c.parquet' where i = {a[0]}").fetchall()) for a, b in zip(got or [], want or []) if a != b][:2] if isinstance(want, list) else want
            print('DIFFERS', q.replace(D, ''), f'decimal({p},{s})', at, r.stderr[:200], want is None)
print(f'{N * 12} columns, {bad} bad, {refused} refused by both'); sys.exit(bad > 0)
