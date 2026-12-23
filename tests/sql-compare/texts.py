# texts.py BIN SEED N: functions of text, dates and numbers, stored, grouped, compared and joined, against DuckDB.
from place import TESTS
import re,sys,random,subprocess,duckdb,csv,io,os
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect()
for t in ('t1','t2','t3','t4','t5'): c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def tx(a,d=0):
    if d>1 or R.random()<.25: return R.choice([f'{a}.s',f'cast({a}.id as varchar)',f'cast({a}.m as varchar)',f'cast({a}.d as varchar)',f'cast({a}.k as varchar)'])
    x=tx(a,d+1)
    return R.choice([f'upper({x})',f'lower({x})',f'substring({x}, {R.randrange(1,4)}, {R.randrange(1,6)})',f"({x} || {tx(a,d+1)})",f"({x} || '-')",f"replace({x}, 'a', '{R.choice(['','zz','a'])}')",f'trim({x})',f"coalesce({x}, {tx(a,d+1)})",f"case when {a}.g>1 then {x} else {tx(a,d+1)} end",f"case when {a}.b then {x} end",f"nullif({x}, 'a')"])
def num(a): return R.choice([f'length({tx(a)})',f'year({a}.d)',f'month({a}.d)*100+day({a}.d)',f'quarter({a}.ts)',f'year({a}.ts)*12+month({a}.ts)',f'cast({a}.m as double)',f'{a}.m*1.5',f'{a}.k'])
def cond(a): return R.choice([f"{tx(a)} = {tx(a)}",f"{tx(a)} < {tx(a)}",f"{tx(a)} like '%{R.choice('ab1-')}%'",f"{tx(a)} in ('a','ab','1','A')",f'length({tx(a)})>3',f"year({a}.d)=2024",f"month({a}.ts) in (1,3)",f"date_trunc('month',{a}.d)=date '2024-01-01'",f"{tx(a)} is not null",f"{a}.id<{R.randrange(9000)}"])
# The first characters of a text against constants, which are tested without making a text of them.
def head(a):
    x,n=tx(a),R.randrange(1,7); part=lambda n: ''.join(R.choice('aab12-é0') for _ in range(n))
    some=[part(n) for _ in range(R.choice([1,2,3,12]))]+R.choice([[],[],[part(n+1)],[part(max(n-1,1))]])
    y=f"substring({x}, 1, {n})"; no=R.choice(['','not '])
    return R.choice([f"{y} {no}in ({', '.join(map(repr,some))}{R.choice(['','',', null'])})",f"{y} = '{some[0]}'",f"'{some[0]}' <> {y}",f"{x} {no}like '{some[0]}%'",f"starts_with({x}, '{some[0]}')",f"{x} like '{some[0]}!%%' escape '!'",f"{x} like '{some[0]}_%'"])
def gen():
    t=R.choice(['t3','t3','t5','t1','t4']); w=' where '+R.choice([cond,head])('a') if R.random()<.6 else ''; k=R.random()
    if k<.25: return f"select {tx('a')}, {num('a')}, {tx('a')} from {t} a{w}"
    if k<.5: return f"select {tx('a')} x, count(*), min({tx('a')}), max({tx('a')}), count(distinct {tx('a')}), sum({num('a')}) from {t} a{w} group by 1"
    if k<.55: return f"select {head('a')} x, {head('a')} y, count(*) from {t} a{w} group by 1, 2"
    if k<.6: return f"select min({tx('a')}), max({tx('a')}), count(distinct {tx('a')}), count({tx('a')}), max({num('a')}) from {t} a{w}"
    if k<.7: return f"select count(*), count(distinct x), min(y) from (select distinct {tx('a')} x, {tx('a')} y from {t} a{w}) z"
    if k<.8: return f"select count(*), min(a.x), max(b.y), sum(a.n) from (select {tx('a')} x, {num('a')} n from {t} a{w}) a join (select {tx('b')} x, {tx('b')} y from t1 b) b on a.x=b.x"
    if k<.9: return f"select x, count(*) from (select {tx('a')} x from {t} a{w} union all select {tx('b')} from t2 b) z group by 1"
    return f"select x, y from (select {tx('a')} x, {tx('a')} y, a.id from {t} a{w}) z order by x nulls last, y nulls last, id limit {R.randrange(1,60)}"
def norm(v):
    if v is None or v in ('NULL',''): return 'NULL'
    v=str(v).lower() if isinstance(v,bool) else str(v)
    if re.fullmatch(r'-?\d+\.\d+(e[-+]?\d+)?',v): return '%.9g'%float(v)
    return v
ok=bad=skip=0
for i in range(N):
    q=gen()
    try: want=sorted([norm(v) for v in x] for x in c.execute(q).fetchall())
    except duckdb.Error as e: skip+=1; continue
    r=subprocess.run([B,*os.environ.get('OPTS','').split(),'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    got=sorted([norm(v) for v in x] for x in [x for x in csv.reader(io.StringIO(r.stdout))][1:])
    if r.returncode or got!=want: bad+=1; print('BAD',q,r.stderr[-300:] if r.returncode else '',[x for x in got if x not in want][:2],[x for x in want if x not in got][:2],len(got),len(want),flush=True)
    else: ok+=1
print(seed,'ok',ok,'bad',bad,'skipped',skip)
sys.exit(bool(bad))
