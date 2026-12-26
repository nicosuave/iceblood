# deleted_limits.py BIN SEED N [ROWS] [MEMORY]: random queries on Iceberg tables of one to six files with deleted rows and nearly sorted columns, against
# DuckDB: LIMIT that counts rows from metadata, sorts and windows over long runs, arg_min below groupings, joins and EXISTS on several keys,
# tables read twice. ROWS is 300,000 unless given; MEMORY in MB makes queries spill. Needs duckdb.
import collections, os, random, sys, tempfile
import duckdb
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'oracles'))
import engines
BIN, seed, N = os.path.abspath(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
ROWS = int(sys.argv[4]) if len(sys.argv) > 4 else 300_000
MEM = sys.argv[5] if len(sys.argv) > 5 else None
R = random.Random(seed); C = R.choice
D = duckdb.connect(); D.execute('set preserve_insertion_order=true')


def near():
    """An ascending column with falls all over, in one stretch, or between long runs."""
    lo = R.randrange(ROWS); w = C([300, 3000, 20000])
    m = C([80,120,230])
    if C([0,1]): return f'case when i between {lo} and {lo+60000} and i%{m}=0 then i+1 when i between {lo} and {lo+60000} and i%{m}=1 then i-1 else i end'
    return C(['i', f'case when i between {lo} and {lo+w} then (hash(i)%{ROWS})::bigint else i end',
      f'case when hash(i)%{C([40,250,1000])}=0 then i-{C([1,1000,100000])} else i end', f'i%{C([257,5000,70000])}', f'i//{C([3,100])} - case when i between {lo} and {lo+w} and i%2=0 then {C([5,5000])} else 0 end',
      f'case when i%{C([64,1000])}=5 then null else i end', f'-i', f'(i+{lo})%{ROWS}'])


def table(t):
    n = C([ROWS//10, ROWS, ROWS])
    D.execute(f"create or replace table {t} as select i, {near()} a, ({near()})::int b, {near()} c, (hash(i,1)%{C([5,300,20000])})::int g, 'k'||(hash(i,2)%{C([9,5000])}) x, (hash(i,3)%1000)/8 d from range({n}) r(i)")
    f = f'{folder}/{t}.parquet'
    D.execute(f"copy (select * from {t}) to '{f}' (row_group_size {C([5000,50000,122880])})")
    S.rows(f"drop table if exists {t}")
    parts = C([1, 1, 3, 6])
    S.rows(f"create table {t} as select * from read_parquet('{f}') where i < {n // parts}")
    for p in range(1, parts): S.rows(f"insert into {t} select * from read_parquet('{f}') where i >= {n * p // parts}" + (f" and i < {n * (p + 1) // parts}" if p + 1 < parts else ""))
    for _ in range(C([0, 1, 2])):
        lo = R.randrange(n); w = C([f'i%{C([2,7,100])}={C([0,1])}', f'i between {lo} and {lo+n//5}', f"x='k3'", 'i<70000'])
        D.execute(f'delete from {t} where {w}'); S.rows(f'delete from {t} where {w}')


k = lambda: C('abc')
flt = lambda: C(['', '', f'where i%{C([3,11])}<>0', f'where g<{C([2,100])}', f'where a>{R.randrange(ROWS)}', f'where i<{R.randrange(ROWS)}'])


def query():
    t, u = C(['t','u']), C(['t','u']); a, b = k(), k(); de = lambda: C(['', '', ' desc']) + C(['', ' nulls first', ' nulls last'])
    ag = C(['arg_min(x, i)', 'arg_max(x, i)', 'arg_min(x, i), min(x)', 'arg_min(d, i)', 'max(x), arg_max(g, i)', 'arg_min(x, a)::varchar is null'])
    n = C([1, 10, 3000, 100000])
    return C([
     lambda: f'select count(*), sum(rn*(i%1000)) from (select i, row_number() over (order by {a}{de()}, i) rn from {t} {flt()})',
     lambda: f'select sum((i*31+rn*17)%1000003) from (select i, row_number() over (partition by {C(["g","x","g%3"])} order by {a}{de()}, i{de()}) rn from {t} {flt()})',
     lambda: f'select {a}, i from {t} {flt()} order by {a}{de()}, i{de()} limit {n} offset {C([0,5,50000])}',
     lambda: f'select g, {a}, i from {t} {flt()} order by g, {a}{de()}, i limit {n}',
     lambda: f'with s as materialized (select * from {t} {flt()} order by {a}{de()}, i) select count(*), sum(q) from (select ({b}::bigint - lag({b}) over (order by {a}, i)) q from s)',
     lambda: f'select count(*) from (select {C(['1','typeof(g)','i'])} from {t} {C(['','',flt()])} limit {C([1,1000,ROWS//3,ROWS//2,ROWS*2//3,ROWS])})',
     lambda: f'select count(*), count(z) from (select typeof(g) z from {t} limit {C([1,1000,ROWS//2,ROWS])} offset {C([0,10,ROWS//4])})',
     lambda: f'select g, count(*) from (select g, x, {ag} from {t} {flt()} group by g, x) group by g order by g limit 50',
     lambda: f'select m, count(*), sum(c) from (select g, x, {C(["arg_min(x, i)", "arg_max(x, i)", "min(x)"])} m, count(*) c from {t} {flt()} group by g, x) group by m order by m limit 50',
     lambda: f'select x, {ag} from {t} {flt()} group by x order by x limit 60',
     lambda: f'select count(*), sum(p.i), sum(q.i) from {t} p {C(["","left","full"])} join {u} q on p.i = q.i and p.g = q.g and p.x = {C(["q.x", repr("k3")])} where p.g is null or p.g = {C([1,4])}',
     lambda: f'select p.g, count(*), sum(q.i%100) from {t} p join {u} q on p.g = {R.randrange(5)} and q.g = p.g and q.i = p.i{C(["", "+1"])} group by all order by 1',
     lambda: f'with j as (select p.i, p.g, q.x from {t} p {C(["","left"])} join {u} q on p.{a} = q.i) select count(*), sum(j.i), (select count(*) from {t}), (select max(rn) from (select row_number() over (partition by x order by i) rn from {u})) from j join {t} z on z.i = j.i',
     lambda: f'select i, arg_min(x, i) over (partition by g order by i rows between {C([2,20])} preceding and current row) from {t} {flt()} order by i limit 200',
     lambda: f'select count(*), sum(i%997) from {t} p where {C(["","not "])}exists (select 1 from {u} q where q.{b} = p.{a} and q.g {C(["=","<>"])} p.g)',
     lambda: f'select i, {a} from {t} {flt()} qualify row_number() over (partition by g order by {a}{de()}, i) <= {C([1,2])} order by i limit 500',
    ])()


def told(rows): return [tuple(str(v) for v in r) for r in rows]


with tempfile.TemporaryDirectory(prefix='iceblood-limits-') as folder:
    os.mkdir(folder + '/db')
    S = engines.Session('limits', BIN, ['--folder', folder + '/db', '--workers', str(C([2,4]))] + (['--memory', MEM] if MEM else []), [])
    seen = collections.Counter()
    for j in range(N):
        if j % 40 == 0: table('t'); table('u')
        q = query()
        try: want = told(D.execute(q).fetchall())
        except duckdb.Error as e: want = str(e)
        try: got = told(S.rows(q))
        except (engines.Refused, engines.Broken) as e: got = str(e)
        r = isinstance(want, str), isinstance(got, str)
        how = 'both refuse' if all(r) else 'same' if want == got else 'WRONG'
        seen[how] += 1
        if how != 'same': print(f'--- {how}\n{q}\n', str([(x,y) for x,y in zip(want,got) if x!=y][:2] if not any(r) else (want[:200], got[:300]))[:600], len(want), len(got), flush=True)
    S.close()
print(seed, dict(seen)); sys.exit(1 if seen['WRONG'] else 0)
