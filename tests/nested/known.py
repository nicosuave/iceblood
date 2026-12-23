# columns with one value in a file: partitions, equal bounds, all null; counts; deletes. known.py BIN SEED NQ
from place import DATA,S3SIM
from fx import *
import subprocess,random,csv,io,duckdb,datetime as dt,re
from pyiceberg.partitioning import PartitionSpec,PartitionField
from pyiceberg.transforms import *
BIN,SEED,NQ=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); rnd=random.Random(SEED); con=duckdb.connect(); bad=0; tb={}; counted=files=0
S=pa.schema([('id',pa.int64()),('a',pa.int32()),('s',pa.string()),('d',pa.date32()),('m',pa.decimal128(12,2)),('x',pa.float64()),('b',pa.bool_()),('w',pa.decimal128(30,3)),('ts',pa.timestamp('us'))])
import decimal
gen={'a':lambda:rnd.randrange(-3,4),'s':lambda:rnd.choice(['','x','yy','a rather long text value','a rather long text valuf']),'d':lambda:dt.date(2020,1,1)+dt.timedelta(rnd.randrange(5)),'m':lambda:decimal.Decimal(rnd.randrange(-300,300))/100,'x':lambda:rnd.choice([0.0,-0.0,1.5,float('nan')]),'b':lambda:rnd.random()<.5,'w':lambda:decimal.Decimal(rnd.choice([10**24,-10**24,5]))/1000,'ts':lambda:dt.datetime(2021,1,1)+dt.timedelta(seconds=rnd.randrange(4))}
def col(k,n):
    r=rnd.random(); g=gen[k]
    if r<.35: v=g(); return [v]*n
    if r<.5: return [None]*n
    if r<.7: v=g(); return [None if rnd.random()<.2 else v for _ in range(n)]
    if r<.85: return [g() for _ in range(n)]
    return [None if rnd.random()<.3 else g() for _ in range(n)]
for v in range(4):
    nm=f'kn{SEED}_{v}'; e=pa.Table.from_batches([],S); t=mk(nm,e)
    if v%2:
        with t.update_spec() as u:
            for k in rnd.sample(['a','s','d','b','m'],rnd.choice([1,2])): u.add_field(k,IdentityTransform())
            if rnd.random()<.4: u.add_field('id',BucketTransform(3))
        t=cat.load_table('d.'+nm)
    base=0; rows=[]
    for step in range(5):
        n=rnd.choice([3,40,3000]); a=pa.table({'id':pa.array(range(base,base+n),pa.int64()),**{k:pa.array(col(k,n),S.field(k).type) for k in gen}},schema=S); base+=n; rows.append(a); t.append(a); t=cat.load_table('d.'+nm)
        if v==3 and step==2:
            with t.update_spec() as u: u.add_field('ts',IdentityTransform())
            t=cat.load_table('d.'+nm)
    w=Work(t); gone=set()
    if v in(2,3):
        out=[]
        for i,f in enumerate(w.files()):
            if rnd.random()<.6: continue
            ids_=pq.read_table(R+f.file_path[5:],columns=['id'])['id'].to_pylist(); y=sorted(rnd.sample(range(f.record_count),max(1,f.record_count//rnd.choice([1,3])))); gone|={ids_[k] for k in y}
            q,z=w.put(f'pd-{SEED}-{i}.parquet',pa.table([pa.array([f.file_path]*len(y)),pa.array(y)],schema=POS)); b=f.file_path.encode(); D=w.dele(DataFileContent.POSITION_DELETES,q,z,len(y),f.partition,{2147483546:b},{2147483546:b}); out.append((f.spec_id,D))
        for k in {k for k,_ in out}: w.commit([D for j,D in out if j==k],t.specs()[k])
    if v==2:
        ks=[i for i in range(base) if i%17==0]; gone|=set(ks); q,z=w.put(f'eq{SEED}.parquet',pa.table([pa.array(ks,pa.int64())],schema=ids(['id'],[pa.int64()],[1]))); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,z,len(ks),Record(),equality_ids=[1])])
    w.finish(); z=pa.concat_tables(rows); con.register('z',z.filter(pa.array([i not in gone for i in range(base)]))); con.execute(f'create table {nm} as select * from z')
K=list(gen)
def lit(k):
    v=gen[k](); return f"'{v}'" if k=='s' else f"date '{v}'" if k=='d' else f"timestamp '{v}'" if k=='ts' else f"'{v}'::double" if k=='x' else str(v).lower()
def pred():
    k=rnd.choice(K); r=rnd.random()
    if r<.2: return f"{k} is {rnd.choice(['','not '])}null"
    if r<.35: return f"id<{rnd.randrange(3000)}"
    if r<.5: return f"{k} in ({lit(k)},{lit(k)})"
    return f"{k} {rnd.choice(['=','<','>=','<>'])} {lit(k)}"
def q():
    t=f'kn{SEED}_{rnd.randrange(4)}'; w=' where '+rnd.choice([' and ',' or ']).join(pred() for _ in range(rnd.choice([1,1,2]))) if rnd.random()<.5 else ''; r=rnd.random(); ks=rnd.sample(K,rnd.choice([1,2]))
    c=lambda:rnd.choice(['count(*)']+[f'count({k})' for k in K]*2+[f'min({k})' for k in K if k!='x']+[f'max({k})' for k in K if k!='x']+['sum(a)','count(distinct s)',f"count(*) filter (where {pred()})",f"count(a) filter (where {pred()})",'sum(w)','count(id)'])
    A=','.join(c() for _ in range(rnd.randrange(1,4)))
    if r<.4: return f'select {A} from {t}{w}'
    G=','.join(ks)
    if r<.75: return f'select {G},{A} from {t}{w} group by {G} order by {G}'.replace(' x,',' x+0 as x,') if 'x' not in ks else f'select {A} from {t}{w} group by {G}'
    if r<.85: return f'select distinct {ks[0]} from {t}{w} order by 1'
    if r<.93: return f'select count(l.{ks[0]}),count(*) from {t} l join (select distinct a from {t}) r on l.a=r.a'
    return f'select id,{G} from {t}{w} order by id limit 20'
P=9200+SEED%100; srv=subprocess.Popen([S3SIM,'--port',str(P),DATA],stdout=subprocess.DEVNULL); time.sleep(.5)
norm=lambda y:['0.0' if g=='-0.0' else g.lower() if g in('True','False') else g for g in y]
try:
    for i in range(NQ):
        Q=q(); r=subprocess.run([BIN,'--warehouse','s3://wh','--stats',Q],env={'PATH':'/usr/bin','AWS_ENDPOINT_URL':f'http://127.0.0.1:{P}'},capture_output=True,text=True); got=[norm(y) for y in [y or [''] for y in csv.reader(io.StringIO(r.stdout,newline=''))][1:]]
        counted+=sum(map(int,re.findall(r'counted: (\d+)',r.stderr))); files+=sum(map(int,re.findall(r'ScanStats . files: (\d+)',r.stderr)))
        want=[norm(['NULL' if z is None else str(z) for z in y]) for y in con.execute(Q).fetchall()]
        if (sorted(got)!=sorted(want)):
            bad+=1
            if bad<7: print('BAD',Q,r.stderr[:200],'\n got',got[:3],'\n want',want[:3])
finally: srv.kill()
print(SEED,NQ,'queries',bad,'wrong; files known',counted,'of',files)
sys.exit(bool(bad))
