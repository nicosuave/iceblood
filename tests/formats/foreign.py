# Compares iceblood's answers over ORC files of any writer with those over the same rows in Parquet, as Arrow's
# C++ reader reads them. Usage: foreign.py BINARY WORK_DIR CLASSPATH FILE.orc...; WORK_DIR must not exist.
import sys,os,subprocess,collections
import pyarrow as pa, pyarrow.orc as po, pyarrow.parquet as pq, pyarrow.compute as pc, numpy as np
from concurrent.futures import ThreadPoolExecutor
BIN,W,CP,FILES=sys.argv[1],sys.argv[2],sys.argv[3],sys.argv[4:]
os.makedirs(W+'/pq'); lines=[]; tabs={}
def floor_us(c):
    c=c.combine_chunks() if isinstance(c,pa.ChunkedArray) else c
    if isinstance(c,pa.ChunkedArray): c=pa.concat_arrays(c.chunks) if c.num_chunks else pa.array([],c.type)
    v=np.asarray(c.cast(pa.int64()).fill_null(0)); return pa.array(np.floor_divide(v,1000),mask=np.asarray(c.is_null())).cast(pa.timestamp('us',c.type.tz))
def fix(t):
    if pa.types.is_timestamp(t) : return pa.timestamp('us',t.tz)
    if pa.types.is_struct(t): return pa.struct([(f.name,fix(f.type)) for f in t])
    if pa.types.is_list(t): return pa.list_(fix(t.value_type))
    if pa.types.is_map(t): return pa.map_(fix(t.key_type),fix(t.item_type))
    return pa.int32() if t in (pa.int8(),pa.int16()) else t
for f in FILES:
    n=os.path.basename(f)[:-4].replace('.','_').replace('-','_').lower()
    try:
        t=po.ORCFile(f).read()
        t=pa.table({k:(floor_us(t[k]) if pa.types.is_timestamp(t[k].type) else t[k].cast(fix(t[k].type),safe=False)) for k in t.column_names})
        pq.write_table(t,f'{W}/pq/{n}.parquet'); lines.append(f'{n} {os.path.abspath(f)} {os.path.abspath(W)}/pq/{n}.parquet {len(t)}'); tabs[n]=t
    except Exception as e: print('SKIP',n,type(e).__name__,str(e)[:150])
r=subprocess.run(['java','-cp',CP,'Wrap',W],input='\n'.join(lines)+'\n',capture_output=True,text=True); print('\n'.join(l for l in r.stderr.split('\n') if 'SKIP' in l or 'rror' in l))
def ask(q):
    r=subprocess.run([BIN,'--warehouse',W,q],env={'PATH':'/usr/bin'},capture_output=True,text=True); return sorted(r.stdout.split('\n')) if r.returncode==0 else 'ERR '+r.stderr.strip()
def lit(v,t):
    if pa.types.is_string(t): return "'"+v.replace("'","''")+"'"
    if pa.types.is_date(t) or pa.types.is_timestamp(t): return "'"+str(v).replace('+00:00','')+"'"
    return repr(v) if pa.types.is_floating(t) else str(v)
jobs=[]
for n in r.stdout.split():
    t=tabs[n]; jobs+=[(n,'select * from {t}'),(n,'select count(*) from {t}')]
    for c in t.column_names:
        T=t[c].type; q='"'+c+'"'; jobs.append((n,f'select count({q}) from {{t}}'))
        if pa.types.is_nested(T) or pa.types.is_binary(T): continue
        jobs+=[(n,f'select {q} from {{t}} where {q} is null')]
        if not pa.types.is_boolean(T): jobs.append((n,f'select min({q}),max({q}) from {{t}}'))
        for i in {0,len(t)//3,len(t)-1}:
            if len(t)==0: break
            v=t[c][i].as_py()
            if v is None or v!=v: continue
            if pa.types.is_boolean(T): jobs.append((n,f'select * from {{t}} where {q}={v}')); continue
            for op in ('=','<','>='): jobs.append((n,f'select * from {{t}} where {q}{op}{lit(v,T)}'))
bad=collections.Counter(); both=collections.Counter()
with ThreadPoolExecutor(4) as ex:
    for (n,q),(x,y) in zip(jobs,ex.map(lambda j:(ask(j[1].format(t=j[0]+'_parquet')),ask(j[1].format(t=j[0]+'_orc'))),jobs)):
        if isinstance(x,str) and isinstance(y,str): both[(n,x[-110:])]+=1; continue
        if x!=y:
            bad[n]+=1
            if bad[n]<=2: print('DIFF',n,q[:140],'\n ',(x[:300] if isinstance(x,str) else (len(x),[a[:160] for a in (collections.Counter(x)-collections.Counter(y))][:2])),'\n ',(y[:300] if isinstance(y,str) else (len(y),[a[:160] for a in (collections.Counter(y)-collections.Counter(x))][:2])))
print(len(jobs),'answers from',len(set(n for n,_ in jobs)),'files,',sum(bad.values()),'differ',dict(bad)); [print('fails on both',k,v) for k,v in both.items()]
sys.exit(bool(bad) or not jobs)
