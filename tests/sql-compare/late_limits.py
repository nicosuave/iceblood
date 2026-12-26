# late_limits.py BIN SEED N: `LIMIT` without an order where some files and row groups hold only rows that pass and others few, against
# DuckDB. For pkg/scan/limit_order.blood, which reads the former first and drops the others once they have enough rows. Plain files and an
# Iceberg table with deleted rows. Any rows will do, so their number, that they pass and that none comes twice are checked. Needs duckdb.
import csv, io, os, random, subprocess, sys, tempfile
import duckdb

BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
R = random.Random(seed)
T = tempfile.mkdtemp(prefix='iceblood-late-')
os.makedirs(T + '/lake/m')
C = duckdb.connect()
C.execute(f'select setseed({R.random()})')
C.execute("""create table t as select i v, i // 1000 f, case when random() < .001 then 99 else i // 1000 end k, date '2024-01-01' + (case when i % 700 = 3 then 30 else i // 1000 end)::int d, case when i // 1000 % 3 = 0 and random() < .1 then null else i // 2000 end n,
    's' || lpad((i // 1000)::varchar, 2, '0') s, case when i // 1000 % 4 = 0 and random() < .05 then 'nan'::double else i / 1000.0 end x, i % 7 w, (i // 1000)::decimal(9, 2) c from range(24000) q(i)""")
for f in range(24): C.execute(f"copy (select * exclude f from t where f = {f} order by v) to '{T}/{f:02}.parquet' (row_group_size {R.choice([200, 1000])})")
script = ['create table m.t (v bigint, k bigint, d date, n bigint, s string, x double, w bigint, c decimal(9, 2))']
for f in R.sample(range(0, 24, 2), 12): script.append(f"insert into m.t select * from read_parquet(['{T}/{f:02}.parquet', '{T}/{f + 1:02}.parquet'])")
script += ['delete from m.t where v % 11 = 1 and k > 15', 'delete from m.t where v between 21100 and 21900']
open(T + '/make.sql', 'w').write(';\n'.join(script) + ';')
p = subprocess.run([BIN, '--folder', T + '/lake', '--file', T + '/make.sql'], capture_output=True, text=True)
if p.returncode: raise SystemExit(p.stderr)
C.execute('create table g as select * from t where not coalesce(v % 11 = 1 and k > 15, false) and v not between 21100 and 21900')
PRED = ["k >= 12", "k < 20", "k <> 5", "d >= date '2024-01-13'", "d < date '2024-01-20'", 'n >= 5', 'n is not null', 'n is null', "s >= 's12'", "s in ('s14', 's15', 's16')", "s like 's1%'", 'x >= 12.5', 'x < 20', 'x > 3 or k < 2', 'k >= 15 or n < 3', 'k in (13, 14, 15, 16)',
        'w < 7', 'w <> 3', 'c >= 12', 'c between 5 and 18.5', "d between date '2024-01-05' and date '2024-02-05'", 'n <> 7', "s <> 's13'", 'not (k = 4)', 'k + 1 > 13']
bad = 0
for i in range(N):
    lake, cond = R.random() < .6, ' and '.join(R.sample(PRED, R.choice([1, 1, 2, 3])))
    cond = ' and '.join(f'({c})' for c in cond.split(' and ')) if ' between ' not in cond else cond.replace('x > 3 or k < 2', '(x > 3 or k < 2)').replace('k >= 15 or n < 3', '(k >= 15 or n < 3)')
    if i % 6 == 5: cond = 'true'
    limit = f'limit {R.choice([1, 10, 500, 1000, 1900, 2500, 9000, 30000])}{R.choice(["", "", " offset 700"])}'
    q = f"select v from {'m.t' if lake else f'read_parquet({chr(39)}{T}/*.parquet{chr(39)})'} where {cond} {limit}"
    p = subprocess.run([BIN, '--workers', R.choice('124'), '--folder', T + '/lake', q], capture_output=True, text=True, timeout=60)
    got = [int(x[0]) for x in list(csv.reader(io.StringIO(p.stdout)))[1:] if x and x[0].isdigit()]
    passing = {x[0] for x in C.execute(f"select v from {'g' if lake else 't'} where {cond}").fetchall()}
    want = C.execute(f"select count(*) from (select v from {'g' if lake else 't'} where {cond} {limit})").fetchone()[0]
    if p.returncode or len(got) != want or len(set(got)) != want or not passing.issuperset(got):
        bad += 1
        print('BAD', q, f'{len(got)} rows, {want} wanted, {len(set(got) - passing)} that do not pass', p.stderr[-200:], sep='\n  ')
print(f'{N} queries, {bad} bad; files in {T}')
sys.exit(bad > 0)
