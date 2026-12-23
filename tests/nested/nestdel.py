from place import DATA,S3SIM
from fx import *
import subprocess,json,random,csv,io,duckdb,urllib.request as U
BIN=sys.argv[1]; rnd=random.Random(3); n=30000
t=pa.table({'id':pa.array(range(n),pa.int64()),'l':pa.array([None if i%11==0 else [rnd.choice([None,'a','bb',str(i)]) for _ in range(rnd.randrange(5))] for i in range(n)],pa.list_(pa.string())),
 's':pa.array([None if i%13==0 else {'x':i,'m':[(1,i/2)] if i%3 else None} for i in range(n)],pa.struct([('x',pa.int64()),('m',pa.map_(pa.int32(),pa.float64()))]))})
tb=mk('nestdel',t); tb.append(t.slice(0,20000)); tb=cat.load_table('d.nestdel'); tb.append(t.slice(20000)); tb=cat.load_table('d.nestdel')
w=Work(tb); fs=w.files(); gone=set(); out=[]
for i,f in enumerate(fs):
    ids_=pq.read_table(R+f.file_path[5:],columns=['id'])['id'].to_pylist(); y=sorted(rnd.sample(range(f.record_count),f.record_count//3))+[]; gone|={ids_[k] for k in y}
    q,z=w.put(f'pd-{i}.parquet',pa.table([pa.array([f.file_path]*len(y)),pa.array(y)],schema=POS)); b=f.file_path.encode(); out.append(w.dele(DataFileContent.POSITION_DELETES,q,z,len(y),f.partition,{2147483546:b},{2147483546:b}))
w.commit(out)
ks=[i for i in range(n) if i%17==0]; gone|=set(ks); q,z=w.put('eq.parquet',pa.table([pa.array(ks,pa.int64())],schema=ids(['id'],[pa.int64()],[1]))); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,z,len(ks),Record(),equality_ids=[1])]); w.finish()
con=duckdb.connect(); con.register('nestdel',t.filter(pa.array([i not in gone for i in range(n)])))
P=9166; s=subprocess.Popen([S3SIM,'--port',str(P),DATA],stdout=subprocess.DEVNULL); time.sleep(.5); bad=0
try:
    Q=[f'select id,l::varchar as l,s::varchar as s from nestdel where {w_} order by id' for w_ in('1=1','id%9=2','id>19900 and id<20100')]+['select count(l),count(s),count(*) from nestdel','select len(l),count(*),sum(s.x) from nestdel group by 1 order by 1','select count(distinct l),count(distinct s) from nestdel']
    for q in Q:
        r=subprocess.run([BIN,'--warehouse','s3://wh',q],env={'PATH':'/usr/bin','AWS_ENDPOINT_URL':f'http://127.0.0.1:{P}'},capture_output=True,text=True); got=list(csv.reader(io.StringIO(r.stdout,newline='')))[1:]
        if got!=[['NULL' if z is None else str(z) for z in y] for y in con.execute(q).fetchall()]: bad+=1; print('BAD',q,r.stderr[:300],got[:2])
finally: s.kill()
print(len(Q),'queries',bad,'wrong',len(gone),'deleted')
sys.exit(bool(bad))
