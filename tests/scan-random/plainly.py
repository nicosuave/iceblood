"""Random filters that say a comparison in a roundabout way: CASE, if, coalesce, greatest, least, abs, rounding, casts to text,
strftime, lists of days and rows of columns.

usage: plainly.py ICEBLOOD SEED N
Compares two tables of ten files, one with nulls, with DuckDB over the same rows, as they are and with `--without plainly`.
Ends by checking that such filters open only the files they need. Needs duckdb, pyarrow and pyiceberg."""
import datetime as dt, decimal, os, random, re, shutil, subprocess, sys, tempfile
import duckdb, pyarrow as pa
from pyiceberg.catalog.memory import InMemoryCatalog
from pyiceberg.schema import Schema
from pyiceberg.types import *

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-plainly-')
cat = InMemoryCatalog('t', warehouse=f'file://{T}/lake')
cat.create_namespace('d')
C = duckdb.connect()
S = Schema(NestedField(1, 'x', LongType()), NestedField(2, 'd', IntegerType()), NestedField(3, 'ts', TimestampType()), NestedField(4, 'day', DateType()),
           NestedField(5, 'p', DecimalType(9, 2)), NestedField(6, 'f', DoubleType()), NestedField(7, 's', StringType()))
START = dt.datetime(2026, 1, 1)
for name, share in ('solid', 0), ('gaps', .1):
    t = cat.create_table(f'd.{name}', S, location=f'file://{T}/lake/{name}')
    parts = []
    for k in range(10):
        n = 200
        some = lambda v: [None if R.random() < share else x for x in v]
        c = {'x': [k * 100 - 300 + R.randrange(100) for _ in range(n)], 'd': [k - 3] * n, 'ts': [START + dt.timedelta(days=k * 3, seconds=R.randrange(3 * 86400)) for _ in range(n)],
             'day': [START.date() + dt.timedelta(days=k * 3 + R.randrange(3)) for _ in range(n)], 'f': [R.choice([k - 2.5, k + .25, -k - .5]) for _ in range(n)],
             's': [str(R.randrange(20)) for _ in range(n)]}
        c['p'] = [decimal.Decimal(R.randrange(k * 100, k * 100 + 100) - 300) / 4 for _ in range(n)]
        c = {a: some(v) for a, v in c.items()}
        A = S.as_arrow()
        parts.append(pa.table({f.name: pa.array(c[f.name], f.type) for f in A}, schema=A))
        t.append(parts[-1])
    m = f'{T}/lake/{name}/metadata/'
    shutil.copy(t.metadata_location.replace('file://', ''), m + 'v1.metadata.json')
    open(m + 'version-hint.text', 'w').write('1')
    whole = pa.concat_tables(parts)
    C.register(name + '_arrow', whole)
    C.execute(f'create table {name} as from {name}_arrow')

OPS = ['<', '<=', '=', '>=', '>']


def number(c=None):
    """A column, what it may be compared with, and a constant to use beside it."""
    c = c or R.choice(['x', 'd', 'p', 'f'])
    v = {'x': lambda: str(R.randrange(-310, 710)), 'd': lambda: str(R.randrange(-4, 8)), 'p': lambda: str(R.randrange(-300, 700) / 4), 'f': lambda: f'{R.randrange(-12, 12) / 4}::double'}[c]
    return c, v


def day(): return f"{(START + dt.timedelta(days=R.randrange(-1, 31))).date()}"


def test(d=0):
    k = R.randrange(13 if d < 2 else 11)
    op = R.choice(OPS)
    c, v = number()
    if k == 0: return f"case when {c} {R.choice(OPS)} {v()} then {R.choice(['true', 'false', f'{c} {op} {v()}'])} else {R.choice(['true', 'false', 'null', f'd = {R.randrange(8)}'])} end"
    if k == 1:
        a, b = R.sample([c, v()], 2)
        return R.choice([f'case when {c} {R.choice(OPS)} {v()} then {a} else {b} end {op} {v()}', f'{v()} {op} case when {c} {R.choice(OPS)} {v()} then {a} else {b} end'])
    if k == 2: return f"if({c} {op} {v()}, {R.choice(['true', 'false'])}, {R.choice(['true', 'false'])})"
    if k == 3: return f'coalesce({c} {op} {v()}, {R.choice(["false", "true"])})'
    if k == 4: return f"{R.choice(['greatest', 'least'])}({c}, {v()}) {op} {v()}"
    if k == 5: return R.choice([f'abs({c}) {op} {v()}', f'{v()} {op} abs({c})', f'abs({c} - {v()}) {op} {v()}'])
    if k == 6: return R.choice([f"{R.choice(['round', 'floor', 'ceil'])}({c}) {op} {v()}", f"round({c}, {R.choice([-1, 1])}) {op} {v()}", f"round({c} / {R.choice([3.0, -7.0])}) {op} {v()}"])
    if k == 7:
        c = R.choice(['x', 'd', 'p', 'day', 'ts'])
        w = lambda: {'day': day, 'ts': lambda: day() + ' 00:00:00', 'p': lambda: R.choice(['%.2f', '%.1f', '%g']) % (R.randrange(-300, 700) / 4)}.get(c, lambda: R.choice(['', '', '', ' ', '0', '+']) + number(c)[1]())()
        return f"{c}::varchar = '{w()}'" if R.random() < .6 else f"{c}::varchar in ('{w()}', '{w()}', '{w()}')"
    if k == 8: return f"strftime(ts, '%Y-%m-%d') = '{R.choice([day(), day(), 'x', '2026-1-5'])}'" if R.random() < .6 else f"strftime(ts, '%Y-%m-%d') in ('{day()}', '{day()}')"
    if k == 9: return R.choice([f"ts::date in ('{day()}', '{day()}', '{day()}')", f"date_trunc('day', ts) in (timestamp '{day()}', timestamp '{day()}')", f"year(day) in (2025, 2026)"])
    if k == 10:
        (a, u), (b, w) = number(R.choice(['x', 'd'])), number(R.choice(['x', 'd']))
        return R.choice([f"(ts, {a}) {op} (timestamp '{day()}', {u()})", f'({a}, {b}) {op} ({u()}, {w()})', f"({a}, {b}, day) {op} ({u()}, {w()}, date '{day()}')", f'({a}, 1) {op} ({u()}, {R.choice([0, 1, 2])})'])
    if k == 11: return f'not ({test(d + 1)})'
    return f"({test(d + 1)} {R.choice(['and', 'or'])} {test(d + 1)})"


def ice(q, *more):
    r = subprocess.run([BIN, '--folder', T + '/lake', *more, q], capture_output=True, text=True)
    return [l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1:] if r.returncode == 0 else [r.stderr[:300]], r.stderr + r.stdout


bad = refused = 0
for i in range(N):
    q = f"select count(*), sum(x), count(d), min(s) from {R.choice(['solid', 'gaps'])} where {test()}"
    try: want = [','.join('NULL' if x is None else str(x) for x in C.execute(q).fetchone())]
    except duckdb.Error as e: want, refused = None, refused + 1
    for more in [], ['--without', 'plainly']:
        got, _ = ice(q, *more)
        if want is None: continue
        if got != want:
            bad += 1
            print('DIFFERS', *more, q, '\n  ', got, want)
# Structs are compared field by field in the order of the first, whatever order the other's are in.
for w in "{'a': x, 'b': p} < {'b': 3, 'a': 40}", "{'a': d, 'b': x} <= {'b': 40, 'a': 3}", "{'b': 40, 'a': 3} = {'a': d, 'b': x}":
    q = f'select count(*) from solid where {w}'
    got, _ = ice(q)
    if got != [str(C.execute(q).fetchone()[0])]: bad += 1; print('DIFFERS', q, got)
for w, most in {'greatest(x, 5) < -210': 0, 'greatest(x, -500) < -210': 1, 'abs(x) < 50': 2, 'case when d = 3 then true else false end': 1, 'if(d = 3, true, false)': 1, "d::varchar = '3'": 1, 'coalesce(d = 3, false)': 1,
                "strftime(ts, '%Y-%m-%d') = '2026-01-05'": 1, "ts::date in ('2026-01-05', '2026-01-20')": 2, "(ts, x) > (timestamp '2026-01-29', 5)": 1, 'round(x / 100.0) = 3': 2}.items():
    got, said = ice(f'select sum(p) from solid where {w}', '--stats')
    n = int(re.search(r'files: (\d+)', said)[1]) if re.search(r'files: (\d+)', said) else 0
    if n > most: bad += 1; print('READS', w, n)
shutil.rmtree(T)
print(f'{N} queries, {refused} refused by DuckDB, {bad} wrong')
sys.exit(bad > 0)
