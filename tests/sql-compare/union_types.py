# union_types.py BIN: aggregates, groups and orders over UNION ALL of two tables whose columns are of different numeric types, against DuckDB.
# Lists the unions that ran one branch after the other, and why.
import csv, io, itertools, subprocess, sys, tempfile
import duckdb

BIN = sys.argv[1]; db = duckdb.connect(); D = tempfile.TemporaryDirectory()
A, B = f"'{D.name}/a.parquet'", f"'{D.name}/b.parquet'"
db.execute(f"copy (select i id, (hash(i) % 50000 / 100)::decimal(10, 2) price, (hash(i, 1) % 9)::int quantity from range(200000) t(i)) to {A}")
db.execute(f"copy (select (hash(i, 2) % 60)::int discount from range(20000) t(i)) to {B}")
LEFT = ['price', 'price::decimal(12, 2)', 'price::decimal(18, 2)', 'price::decimal(30, 2)', 'quantity', 'id', 'id::hugeint', 'price::double', 'price::real', '(price % 1)::decimal(2, 2)', 'quantity::smallint', 'nullif(price, 5)']
RIGHT = ['discount', 'discount::decimal(4, 2)', 'discount::bigint', 'discount / 7', '(discount / 100)::decimal(3, 3)', 'discount::decimal(10, 2)']
ASKED = ['sum(v), min(v), max(v), avg(v), count(v), typeof(any_value(v)) from u', 'count(distinct v) from u', 'v, count(*) c from u group by 1 order by 2 desc, 1 limit 20', 'v from u order by v desc limit 5']


def same(x, y):
    try: return abs(float(x) - float(y)) <= 1e-6 * max(1, abs(float(y)))
    except ValueError: return x == y


count = bad = 0; apart = set()
for a, b, q in itertools.product(LEFT, RIGHT, ASKED):
    q = f'with u as (select {a} v from {A} union all select {b} from {B}) select {q}'; count += 1
    want = [['NULL' if v is None else str(v) for v in r] for r in db.execute(q).fetchall()]
    p = subprocess.run([BIN, '--no-init', '--stats', '--mode', 'csv', q], capture_output=True, text=True)
    apart |= {f'{a} | {b}: ' + x.split('other: ')[1] for x in p.stderr.split('\n') + p.stdout.split('\n') if 'one after the other: ' in x}
    got = list(csv.reader(io.StringIO(p.stdout)))[1:]
    if len(got) < len(want) or not all(len(x) == len(y) and all(map(same, x, y)) for x, y in zip(got, want)): bad += 1; print('DIFFERS', q, got[:3], want[:3], p.stderr[-200:])
print(f'{count} queries, {bad} differ'); print(*sorted(apart), sep='\n')
sys.exit(bad > 0)
