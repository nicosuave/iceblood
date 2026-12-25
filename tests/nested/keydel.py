"""keydel.py BIN SEED TABLES: random tables whose files and equality deletes come in turns, by one or two columns of numbers close
together or far apart, dates and texts, with nulls, in several encodings. Some data files are ORC. Compares random queries, filters on the keys among them, with DuckDB over the rows
that are left. The answers of a second run in the same process must be the same, and a query of all rows after it right.
Then one process queries random snapshots in turn, so that keys kept from one are used, added to or left alone by the next.
At the end rows are deleted by random filters, of whole files among them, and the rows before and after are compared, all in one process. In tables of
format 3 those become deletion vectors."""
from fx import *
import datetime,duckdb,glob,pyarrow.orc as po
from pyiceberg.schema import Schema
from pyiceberg.types import *
BIN,SEED,TABLES=os.path.abspath(sys.argv[1]),int(sys.argv[2]),int(sys.argv[3])
rnd=random.Random(SEED); con=duckdb.connect(); S3=store()
TYPES={'near':(LongType(),pa.int64(),lambda n:rnd.randrange(n)),'far':(LongType(),pa.int64(),lambda n:rnd.randrange(n)*(1<<44)-(1<<58)),
       'day':(DateType(),pa.date32(),lambda n:datetime.date(2020,1,1)+datetime.timedelta(rnd.randrange(n))),'word':(StringType(),pa.string(),lambda n:'w%d'%rnd.randrange(n))}
def lit(c,v): return 'NULL' if v is None else f"DATE '{v}'" if c=='day' else f"'{v}'" if c=='word' else str(v)
def how(): return rnd.choice([{},{'use_dictionary':False},{'use_dictionary':False,'column_encoding':{'word':'DELTA_LENGTH_BYTE_ARRAY'}},{'use_dictionary':False,'column_encoding':{'word':'DELTA_BYTE_ARRAY'}}])
def text(v): return 'NULL' if v is None else str(v)
# Two pipelines of these take their rows from one scan.
SHARED=['SELECT (SELECT count(near) FROM T{}), (SELECT max(word) FROM T{}), (SELECT count(DISTINCT far) FROM T{})','SELECT (SELECT sum(length(word)) FROM T{}), (SELECT sum(strlen(word)) FROM T{}), (SELECT count(*) FROM T{}), (SELECT count(day) FROM T{})',
    'SELECT near k, count(*) n, count(word) c FROM T{} GROUP BY near UNION ALL SELECT far, count(near), sum(id) FROM T{} GROUP BY far','SELECT word k, count(*) n FROM T{} GROUP BY word UNION ALL SELECT day::varchar, count(word) FROM T{} GROUP BY day']
wrong=asked=vectors=0; EVERY='SELECT count(*), sum(id) FROM T'
for k in range(TABLES):
    name=f'kd{SEED}_{k}'; n=rnd.choice([5,60,3000,40000]); cols=list(TYPES); part=rnd.random()<.3
    schema=pa.schema([('id',pa.int64()),('p',pa.int64())]+[(c,TYPES[c][1]) for c in cols])
    shutil.rmtree(R+'wh/'+name,ignore_errors=True)
    spec=PartitionSpec(PartitionField(2,1000,IdentityTransform(),'p')) if part else PartitionSpec()
    tb=cat.create_table('d.'+name,schema=Schema(NestedField(1,'id',LongType()),NestedField(2,'p',LongType()),*[NestedField(3+i,c,TYPES[c][0]) for i,c in enumerate(cols)]),location='s3://wh/'+name,partition_spec=spec)
    val=lambda c:None if rnd.random()<.03 else TYPES[c][2](n)
    made=0
    def rows(m,p):
        global made
        t=pa.table([pa.array(range(made,made+m),pa.int64()),pa.array([p]*m,pa.int64())]+[pa.array([val(c) for _ in range(m)],TYPES[c][1]) for c in cols],schema=schema); made+=m
        return t
    first=rows(rnd.randrange(1,3000),0); tb.append(first); tb=cat.load_table('d.'+name); w=Work(tb); left=[(0,first)]; states=[(w.sid,left)]
    for j in range(rnd.randrange(2,9)):
        p=rnd.randrange(2)
        if rnd.random()<.45:
            t=rows(rnd.randrange(1,3000),p); orc=rnd.random()<.3
            if orc:
                q=w.path(f'data/d{j}.orc'); po.write_table(t.cast(pa.schema([pa.field(f.name,f.type,metadata={'iceberg.id':str(i+1)}) for i,f in enumerate(schema)])),R+q[5:],stripe_size=rnd.choice([20000,1<<26])); sz=os.path.getsize(R+q[5:])
            else: q,sz=w.put(f'd{j}.parquet',t.cast(pa.schema([pa.field(f.name,f.type,metadata={'PARQUET:field_id':str(i+1)}) for i,f in enumerate(schema)])),**how())
            w.parent=w.sid; w.sid=random.getrandbits(62); w.seq+=1; w.ts+=1000
            f=DataFile.from_args(2,content=DataFileContent.DATA,file_path=q,file_format=FileFormat.ORC if orc else FileFormat.PARQUET,partition=Record(p) if part else Record(),record_count=t.num_rows,file_size_in_bytes=sz)
            with ManifestWriterV2(w.t.spec(),w.t.schema(),w.t.io.new_output(w.path(f'metadata/data-{w.sid}.avro')),w.sid,'gzip') as mw: mw.add_entry(ManifestEntry.from_args(2,status=ManifestEntryStatus.ADDED,snapshot_id=w.sid,data_file=f))
            w.man.append(mw.to_manifest_file()); w.write_list(); left=left+[(p,t)]; states.append((w.sid,left)); continue
        keys=rnd.sample(cols,rnd.choice([1,1,1,2])); m=rnd.randrange(1,max(2,n//2)) if rnd.random()<.8 else 1
        own={tuple(r) for _,t in left for r in zip(*[t[c].to_pylist() for c in keys])}
        gone=[rnd.choice(sorted(own,key=str)) if own and len(keys)>1 and rnd.random()<.5 else tuple(val(c) for c in keys) for _ in range(min(m,4000))]
        d=pa.table([pa.array([g[i] for g in gone],TYPES[c][1]) for i,c in enumerate(keys)],schema=pa.schema([pa.field(c,TYPES[c][1],metadata={'PARQUET:field_id':str(3+cols.index(c))}) for c in keys]))
        q,sz=w.put(f'e{j}.parquet',d); w.commit([w.dele(DataFileContent.EQUALITY_DELETES,q,sz,len(gone),Record(p) if part else Record(),equality_ids=[3+cols.index(c) for c in keys])])
        gone=set(gone); left=[(o,t.filter(pa.array([tuple(r) not in gone for r in zip(*[t[c].to_pylist() for c in keys])],pa.bool_())) if t.num_rows and (o==p or not part) else t) for o,t in left]; states.append((w.sid,left))
    w.v=rnd.choice([2,3]); w.finish(); con.register('T',pa.concat_tables([t for _,t in left]))
    for _ in range(8):
        tests=[]
        for c in rnd.sample(cols,rnd.randrange(3)):
            a,b=lit(c,TYPES[c][2](n)),lit(c,TYPES[c][2](n))
            tests.append(rnd.choice([f'{c} = {a}',f'{c} < {a}',f'{c} BETWEEN {a} AND {b}',f'{c} IN ({a}, {b})',f'{c} IS NULL',f'({c} > {a} OR id < 100)',f'{c} IS NOT NULL',"word <> ''"]))
        s=rnd.choice(['SELECT count(*), sum(id) FROM T',*SHARED,'SELECT count(near) FROM T','SELECT count(far), count(day), count(word) FROM T','SELECT id FROM T','SELECT count(near), min(far), max(word) FROM T','SELECT p, count(*), sum(far) FROM T{} GROUP BY p','SELECT count(*) FROM T',"SELECT count(*), max(word) FROM T{} GROUP BY word <> 'w1' HAVING max(word) <> ''",'SELECT word FROM T{} ORDER BY word DESC NULLS LAST LIMIT 5','SELECT word FROM T{} ORDER BY word NULLS LAST LIMIT 5'])
        where=' WHERE '+' AND '.join(tests) if tests else ''; s=s.replace('{}',where) if '{}' in s else s+where
        r=subprocess.run([BIN,'--no-init','--folder','s3://wh',';'.join(q.replace('FROM T',f'FROM {name}') for q in [s,s,EVERY])],env=S3,capture_output=True,text=True)
        got=[l for l in r.stdout.split('\n') if l and not l.startswith('time_us')]; got,after=got[:-2],got[-1:]; h=len(got)//2; got=[sorted(got[1:h]),sorted(got[h+1:]),after]
        # What the scan skipped for this query, the next one may want.
        want,every=[sorted(','.join(map(text,x)) for x in con.execute(q).fetchall()) for q in (s,EVERY)]; asked+=1
        if r.returncode or got!=[want,want,every]: wrong+=1; print(name,s,r.stderr[:300],[sorted(set(g)^set(x))[:4] for g,x in zip(got,(want,want,every))])
    asks=[]
    for _ in range(12):
        sid,then=rnd.choice(states); c=rnd.choice(cols); some=rnd.choice(['','',' WHERE p = 0',' WHERE p = 1',f' WHERE {c} >= {lit(c,TYPES[c][2](n))}'])
        cur=con.cursor(); cur.register('S',pa.concat_tables([t for _,t in then])); want=cur.execute('SELECT count(*), sum(id), max(word) FROM S'+some).fetchone()
        asks.append((f'SELECT count(*), sum(id), max(word) FROM {name} AT (VERSION => {sid}){some}',','.join(map(text,want))))
    r=subprocess.run([BIN,'--no-init','--folder','s3://wh',';'.join(q for q,_ in asks)],env=S3,capture_output=True,text=True)
    got=[l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1::2]; asked+=len(asks)
    if r.returncode or got!=[x for _,x in asks]: wrong+=1; print(name,'snapshots',r.stderr[:300],[(q,x,g) for (q,x),g in zip(asks,got) if x!=g][:3])
    con.execute('CREATE OR REPLACE TABLE U AS FROM T')
    for _ in range(3):
        c=rnd.choice(cols); a=lit(c,TYPES[c][2](n)); test=rnd.choice([f'{c} < {a}',f'{c} >= {a}',f'id < {rnd.randrange(made+1)}',f'id >= {rnd.randrange(made+1)}','p = 1','p = 0 AND id > 50',f'{c} IS NOT NULL'])
        r=subprocess.run([BIN,'--no-init','--folder','s3://wh',f'SELECT count(*), sum(id) FROM {name}; DELETE FROM {name} WHERE {test}; SELECT id FROM {name}'],env=S3,capture_output=True,text=True)
        got=[l for l in r.stdout.split('\n') if l and not l.startswith('time_us')]; before=text(con.execute('SELECT count(*) FROM U').fetchone()[0])+','+text(con.execute('SELECT sum(id) FROM U').fetchone()[0]); want=[str(con.execute(f'DELETE FROM U WHERE {test}').fetchone()[0])]+sorted(str(x[0]) for x in con.execute('SELECT id FROM U').fetchall()); asked+=1
        ok=got[1:2]==[before]; got=got[2:]
        if r.returncode or not ok or got[1:2]+sorted(got[3:])!=want: wrong+=1; print(name,'DELETE',test,r.stderr[:300],got[1:2],want[:1],len(got)-3,len(want)-1); break
    con.unregister('T'); vectors+=len(glob.glob(R+'wh/'+name+'/**/*.puffin',recursive=True)); shutil.rmtree(R+'wh/'+name)
print(asked,'questions,',vectors,'files of deletion vectors,',wrong,'wrong'); sys.exit(wrong>0)
