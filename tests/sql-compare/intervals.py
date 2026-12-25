"""intervals.py BIN SEED N: random filters that compute with several columns, over a partitioned table of small files with tight ranges, against
DuckDB: integers of three widths, decimals, dates, timestamps with and without time zone, nulls, CASE, NOT, OR, casts, joins."""
import os,random,subprocess,sys,tempfile
from concurrent.futures import ThreadPoolExecutor
import duckdb
BIN=os.path.abspath(sys.argv[1]); rnd=random.Random(int(sys.argv[2])); N=int(sys.argv[3])
ZONE=rnd.choice(['UTC','America/New_York','Asia/Kolkata']) if '--zone' not in sys.argv else sys.argv[sys.argv.index('--zone')+1]
def run(folder,sql):
    r=subprocess.run([BIN,'--no-init','--folder',folder,sql],capture_output=True,text=True,timeout=60)
    return ('error',(r.stdout+r.stderr)[-200:]) if r.returncode else ('ok',[l for l in r.stdout.splitlines()[1:] if not l.startswith('time_us')])
K={'i':['i','j','l'],'n':['n','s'],'c':['c','e'],'d':['d','f'],'t':['t','u'],'z':['z']}
def con(k):
    if k=='i': return str(rnd.choice([2147483647,-2147483648,9223372036854775807,3000000000])) if rnd.random()<.05 else str(rnd.randrange(-40,900))
    if k=='n': return str(rnd.randrange(-50,900))
    if k=='c': return f'{rnd.randrange(-500,90000)/100:.2f}::DECIMAL(9,2)'
    if k=='d': return "DATE '%s'"%(rnd.choice(['infinity','-infinity']) if rnd.random()<.05 else f'19{rnd.randrange(69,73)}-{rnd.randrange(1,13):02}-{rnd.randrange(1,28):02}')
    s=rnd.choice(['infinity','-infinity']) if rnd.random()<.05 else f'19{rnd.randrange(69,73)}-{rnd.randrange(1,13):02}-{rnd.randrange(1,28):02} {rnd.randrange(24):02}:{rnd.randrange(60):02}:00'
    return ("TIMESTAMP '%s'" if k=='t' else "TIMESTAMPTZ '%s'")%s
def val(k,q,depth=2):
    col=lambda: q()+rnd.choice(K[k])
    if depth==0 or rnd.random()<.4: return col() if rnd.random()<.7 else con(k)
    a=lambda x=k: val(x,q,depth-1); r=rnd.random()
    if r<.08: return f'CASE WHEN {test(q,1)} THEN {a()} WHEN {test(q,0)} THEN {a()} ELSE {a()} END'
    if r<.12: return f'coalesce({a()}, {a()})'
    if r<.15: return f'nullif({a()}, {a()})'
    if r<.18: return f'{rnd.choice(["least","greatest"])}({a()}, {a()})'
    if k in 'in':
        if r<.3: return f"({a('d')} - {a('d')})" if k=='i' else f"extract({rnd.choice(['year','month','day'])} FROM {a('d')})"
        if r<.4: return f'(-{a()})'
        if r<.5: return f'({a()} // {rnd.choice([con(k),a(),"3","-7"])})'
        if r<.6: return f'({a()} * {rnd.choice([a(),"2","-3","0"])})'
        if r<.65: return f"CAST({a('n' if k=='i' else 'i')} AS {'BIGINT' if k=='i' else 'INTEGER'})"
        if r<.68: return f'({a()} % 7)'
        if r<.72: return f"CAST({a('c')} AS INTEGER)"
        return f'({a()} {rnd.choice("+-")} {a()})'
    if k=='c': return f"CAST(({a()} {rnd.choice('+-')} {a()}) AS DECIMAL(12,2))" if r<.4 else f'({a()} {rnd.choice("+-*")} {rnd.choice([a(),"1.5","2"])})'
    if k=='d': return f'({a()} {rnd.choice("+-")} {rnd.choice([a("n"),str(rnd.randrange(400))])})' if r<.6 else f"CAST({a(rnd.choice('tz'))} AS DATE)"
    if r<.4: return f"CAST({a('d')} AS {'TIMESTAMP' if k=='t' else 'TIMESTAMPTZ'})"
    if r<.5: return f"CAST({a('z' if k=='t' else 't')} AS {'TIMESTAMP' if k=='t' else 'TIMESTAMPTZ'})"
    return f"({a()} {rnd.choice('+-')} INTERVAL {rnd.randrange(400)} {rnd.choice(['DAY','HOUR','MONTH'])})"
def test(q,depth=2):
    r=rnd.random()
    if depth and r<.12: return f'(NOT {test(q,depth-1)})'
    if depth and r<.32: return '('+' OR '.join(test(q,depth-1) for _ in range(rnd.randrange(2,4)))+')'
    if depth and r<.4: return '('+' AND '.join(test(q,depth-1) for _ in range(2))+')'
    k=rnd.choice('iiinncdddttz'); a=val(k,q); b=lambda: val(rnd.choice({'i':'iin','n':'nni','d':'ddt','t':'ttdz','z':'zzt'}.get(k,k)),q)
    if r<.5: return f'{a} BETWEEN {b()} AND {b()}'
    if r<.55: return f'{a} IS {rnd.choice(["","NOT "])}NULL'
    if r<.6: return f'{a} {rnd.choice(["","NOT "])}IN ({", ".join(con(k) for _ in range(3))}{", NULL" if rnd.random()<.2 else ""})'
    if r<.64: return f'{a} IS {rnd.choice(["","NOT "])}DISTINCT FROM {b()}'
    if r<.68: return rnd.choice([q()+'b','(NOT '+q()+'b)',f'({q()}b = ({a} < {b()}))'])
    return f'{a} {rnd.choice(["<","<=",">",">=","=","<>"])} {b()}'
DEF="i BIGINT, j BIGINT, l INTEGER, n INTEGER, s SMALLINT, c DECIMAL(9,2), e DECIMAL(9,2), d DATE, f DATE, t TIMESTAMP, u TIMESTAMP, z TIMESTAMPTZ, b BOOLEAN"
duck=duckdb.connect(); duck.execute(f"SET TimeZone='{ZONE}'"); wrong=errs=both=hits=0
with tempfile.TemporaryDirectory() as d:
    h=lambda k,m,o: f"CASE WHEN hash(i,{k})%{rnd.choice([1000,9,9])}>0 THEN (({o})+(hash(i,{k+50})%{m})::BIGINT) END"
    duck.execute(f"CREATE TABLE r({DEF})")
    parts=['','PARTITIONED BY (year(d))','PARTITIONED BY (month(t))','PARTITIONED BY (day(z))','PARTITIONED BY (l)','PARTITIONED BY (bucket(4, i), truncate(10, n))']
    part=parts[int(sys.argv[2])%len(parts)]; files=[]
    for j in range(8):
        o=j*100
        duck.execute(f"""CREATE OR REPLACE TABLE x AS SELECT i::BIGINT i, {h(1,60,o)} j, ({h(2,5,j)})::INTEGER l, ({h(3,90,o-50)})::INTEGER n, ({h(4,40,700-o)})::SMALLINT s, (({h(5,5000,o*100-400)})/100.0)::DECIMAL(9,2) c, (({h(6,900,80000-o*100)})/100.0)::DECIMAL(9,2) e,
            DATE '1969-10-01'+({h(7,40,o)})::INTEGER d, DATE '1969-10-01'+({h(8,30,o+20)})::INTEGER f, TIMESTAMP '1969-11-01'+to_minutes({h(9,50000,o*1440)}) t, CASE WHEN {j}=5 AND i%9=0 THEN 'infinity' ELSE TIMESTAMP '1969-12-01'+to_minutes({h(10,50000,(700-o)*1440)}) END u,
            (TIMESTAMP '1969-11-01'+to_minutes({h(11,30000,o*1440)}))::TIMESTAMPTZ z, CASE WHEN {j}%3=0 THEN true ELSE i%3=0 END b FROM range({o},{o}+40) q(i)""")
        if j==6: duck.execute("UPDATE x SET j=NULL, d=NULL, t=NULL")
        duck.execute(f"COPY x TO '{d}/x{j}.parquet'"); duck.execute("INSERT INTO r FROM x")
    k,out=run(d,f"CREATE TABLE r ({DEF}) {part}")
    if k=='error': sys.exit(out)
    for j in range(8):
        k,out=run(d,f"INSERT INTO r SELECT * FROM '{d}/x{j}.parquet'")
        if k=='error': sys.exit(out)
    sqls=[]
    for _ in range(N):
        r=rnd.random(); two=r<.3; q=(lambda: rnd.choice(['x.','y.'])) if two else (lambda: 'x.')
        w=' AND '.join(test(q) for _ in range(rnd.randrange(1,5)))
        if two: sqls.append(f"SELECT count(*), sum(x.i), sum(y.i) FROM r x {rnd.choice(['JOIN','LEFT JOIN','FULL JOIN'])} r y ON x.l = y.l AND x.n % 9 = y.n % 9 {'AND '+test(q) if rnd.random()<.5 else ''} WHERE {w}")
        else: sqls.append(f'SELECT count(*), sum(x.i), min(x.n) FROM r x WHERE {w}')
    with ThreadPoolExecutor(3) as pool: gots=list(pool.map(lambda s: run(d,f"SET TimeZone='{ZONE}'; "+s),sqls))
    for sql,(k,got) in zip(sqls,gots):
        try: want=','.join('NULL' if v is None else str(v) for v in duck.execute(sql).fetchone())
        except Exception as e:
            want=None
        if want is None and k=='error': both+=1; continue
        if want is None or k=='error':
            errs+=1
            if '--errors' in sys.argv: print('ERR',sql,'|',got,'|',want)
            continue
        hits+=not want.startswith('0,')
        if got[-1:]!=[want]: wrong+=1; print('WRONG',sql,got,want,flush=True)
print(f'{ZONE} {part}: {N} filters, {wrong} wrong, {hits} with rows, {errs} failed in one engine only, {both} in both'); sys.exit(wrong>0)
