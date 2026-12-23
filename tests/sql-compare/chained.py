"""chained.py BIN SEED N: random filters that compare columns with each other and with constants, over a table sorted by one of them, against
DuckDB. With --bytes only what two such filters read."""
import os,random,re,subprocess,sys,tempfile
import duckdb
BIN=os.path.abspath(sys.argv[1])
def run(folder,sql,*more):
    r=subprocess.run([BIN,'--no-init','--folder',folder,*more,sql],capture_output=True,text=True)
    if r.returncode: sys.exit(sql+'\n'+r.stdout+r.stderr)
    return r.stdout+r.stderr if more else r.stdout
con=duckdb.connect(); wrong=0
with tempfile.TemporaryDirectory() as d:
    if '--bytes' in sys.argv:
        for j in range(6): run(d,('INSERT INTO' if j else 'CREATE TABLE')+f" h{'' if j else ' AS'} SELECT i x, (hash(i) % 6000000)::BIGINT z, i % 100 g FROM range({j}*1000000, {j+1}*1000000) t(i)")
        for w in ('x < z AND z < 5000','x > z AND z > 5900000'):
            t=run(d,f'SELECT sum(g) FROM h WHERE {w}','--stats'); print(w,re.findall(r'files: \d+|bytes_read: \d+|time_us=\d+',t))
        sys.exit()
    rnd=random.Random(int(sys.argv[2])); types={'a':'BIGINT','b':'BIGINT','c':'BIGINT','s':'VARCHAR','t':'VARCHAR','e':'DOUBLE','f':'DOUBLE','n':'INTEGER'}
    con.execute("""CREATE TABLE r AS SELECT i a, CASE WHEN hash(i)%20>0 THEN (hash(i,1)%4000)::BIGINT END b, (hash(i,2)%4000)::BIGINT c, 'w'||lpad((hash(i,3)%300)::VARCHAR,3,'0') s,
        CASE WHEN hash(i)%9>0 THEN 'w'||lpad((hash(i,4)%300)::VARCHAR,3,'0') END t, CASE WHEN hash(i,5)%50=0 THEN 'nan'::DOUBLE ELSE (hash(i,5)%4000)/2.0 END e,
        CASE WHEN hash(i,6)%50=0 THEN 'nan'::DOUBLE ELSE (hash(i,6)%4000)/2.0 END f, (hash(i,7)%4000)::INTEGER n FROM range(4000) t(i)""")
    con.execute(f"COPY r TO '{d}/r.parquet'")
    for t in ('r','u'): run(d,f"CREATE TABLE {t} AS SELECT * FROM '{d}/r.parquet' WHERE a < 1000")
    for j in (1,2,3): run(d,f"INSERT INTO r SELECT * FROM '{d}/r.parquet' WHERE a >= {j}000 AND a < {j+1}000")
    con.execute("CREATE TABLE u AS FROM r WHERE a < 1000")
    const=lambda c: f"'w{rnd.randrange(300):03}'" if types[c]=='VARCHAR' else rnd.choice([str(rnd.randrange(4000)),"'nan'::DOUBLE"] if types[c]=='DOUBLE' and rnd.random()<.2 else [str(rnd.randrange(4000))])
    op=lambda: rnd.choice(['<','<=','>','>=','<','>','=','<>'])
    for _ in range(int(sys.argv[3])):
        two=rnd.random()<.3; tests=[]
        name=lambda c: (rnd.choice(['x.','y.']) if two else '')+c
        for _ in range(rnd.randrange(2,6)):
            c=rnd.choice(list(types)); same=[o for o in types if o!=c and (types[o]=='VARCHAR')==(types[c]=='VARCHAR')]
            tests.append(f'{name(c)} {op()} {name(rnd.choice(same)) if rnd.random()<.6 else const(c)}')
        if two: tests.append('x.a = y.c')
        sql=f"SELECT count(*), sum({'x.' if two else ''}a), min({'y.' if two else ''}s) FROM {'r x '+rnd.choice(['JOIN','LEFT JOIN'])+' u y ON '+' AND '.join(tests[-1:]) if two else 'r'} WHERE {' AND '.join(tests)}"
        want=','.join('NULL' if v is None else str(v) for v in con.execute(sql).fetchone()); got=[l for l in run(d,sql).splitlines()[1:] if not l.startswith('time_us')]
        if got!=[want]: wrong+=1; print(sql,got,want)
print(sys.argv[3],'filters,',wrong,'wrong'); sys.exit(wrong>0)
