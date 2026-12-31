#!/usr/bin/env python3
"""A UNION ALL whose first branch reads a stretch of every row group of a large table, which the scan before it began to read ahead.

usage: S3SIM=.. skipped_pages.py ICEBLOOD.. [--rounds N] [--workers N] [--net OPTIONS] [--keep DIR]

The table has 13 files of 4 row groups with position deletes, sorted by the join key, of which `picked` holds a fifth, side by side in every row group. The
scan of `dims`, the other join's table, has no filter, so it starts to read the large table's columns beside its own. The rows are grouped by key, in a union
with a small second branch. Prints the time of each round, the requests, the bytes, and the longest wait of a request before it was sent. Fails if an answer
is wrong. With --keep, the data stays in DIR for the next run, beside the last output and log of the store. Needs pyiceberg, pyarrow and numpy."""
import argparse,json,os,re,shutil,socket,statistics,subprocess,sys,tempfile,time,urllib.request
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=5)
ap.add_argument('--workers',type=int,action='append'); ap.add_argument('--net',default='latency-us=100000&jitter-us=40000&conn-mbps=22&total-mbps=1000'); ap.add_argument('--keep'); ap.add_argument('--share',type=int,default=20,help='percent of each row group that is read'); ap.add_argument('--scattered',action='store_true',help='that share in pages of its own instead of side by side'); ap.add_argument('--extra',default=''); a=ap.parse_args()
SIM=os.environ['S3SIM']; ROOT=a.keep or tempfile.mkdtemp(prefix='iceblood-skipped-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
import numpy as np
FILES,GROUPS,ROWS,SPAN,VALUES=13,4,500_000,10_000,6
DIMS=2_000_000
KEYS=FILES*GROUPS*ROWS//SPAN*10  # Ten keys a span of 10,000 rows.
def make():
    from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,mk,pa,pq
    rng=np.random.default_rng(1); schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
    cols=lambda n: {'d':pa.array(rng.integers(0,DIMS,n)),**{f'v{i}':pa.array(rng.integers(0,1<<40,n)) for i in range(VALUES)}}
    chosen=np.zeros(KEYS,bool)
    size=rng.integers(0,1<<30,DIMS)
    t=mk('facts',pa.table({'k':pa.array([0],pa.int64()),**cols(1)}).slice(0,0)); os.makedirs(R+'wh/facts/data',exist_ok=True)
    paths=[]; made=[]; rows=0; total=0; per=np.zeros(KEYS,np.int64); order=rng.permutation(FILES*GROUPS*ROWS//SPAN).reshape(FILES,GROUPS,-1); order=np.sort(order.reshape(FILES,-1),axis=1).reshape(order.shape)
    read=rng.random(order.shape).argsort(axis=2)<a.share//2 if a.scattered else np.arange(order.shape[2])//(a.share//2)==0
    for x in order[np.broadcast_to(read,order.shape)]: chosen[x*10:x*10+10]=True
    picked=np.flatnonzero(chosen)
    for i in range(FILES):
        n=GROUPS*ROWS; spans=order[i].ravel(); k=np.repeat(spans,SPAN)*10+rng.integers(0,10,n); v=cols(n)
        p=f's3://wh/facts/data/f{i}.parquet'; d=f'wh/facts/data/d{i}.parquet'; paths.append(p)
        pq.write_table(pa.table({'k':pa.array(k),**v}),R+p[5:],row_group_size=ROWS,write_page_index=True,use_dictionary=False,compression='none',data_page_size=80_000,write_batch_size=SPAN)
        at=np.flatnonzero(rng.random(n)<.02).astype(np.int64); live=np.ones(n,bool); live[at]=False; live&=chosen[k]
        rows+=int(live.sum()); total+=sum(int(v[c].to_numpy()[live].sum()) for c in v if c!='d')+int(size[v['d'].to_numpy()[live]].sum())
        pq.write_table(pa.table([pa.DictionaryArray.from_arrays(np.zeros(len(at),np.int32),[p]).cast(pa.string()),pa.array(at)],schema=schema),R+d)
        made.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+d,file_format=FileFormat.PARQUET,partition=Record(),record_count=len(at),file_size_in_bytes=os.path.getsize(R+d),
            lower_bounds={2147483546:p.encode()},upper_bounds={2147483546:p.encode()}))
    t.add_files(paths); w=Work(t.refresh()); w.commit(made); w.finish()
    for n,x in (('picked',pa.table({'k':pa.array(picked),'g':pa.array(picked%7)})),('dims',pa.table({'d':pa.array(np.arange(DIMS)),'size':pa.array(size)}))): mk(n,x).append(x)
    for n in ('facts','picked','dims'):
        c=R+f'wh/cat/v1/namespaces/d/tables/'; os.makedirs(c,exist_ok=True); m=sorted(f for f in os.listdir(R+f'wh/{n}/metadata') if f.endswith('metadata.json'))[-1]
        json.dump({'metadata-location':f's3://wh/{n}/metadata/{m}','metadata':json.load(open(R+f'wh/{n}/metadata/{m}')),'config':{}},open(c+n,'w'))
    open(R+'wh/cat/v1/config','w').write('{"defaults":{},"overrides":{}}'); json.dump([R,rows,total],open(ROOT+'/want','w'))
if not os.path.exists(ROOT+'/want'): os.makedirs(ROOT,exist_ok=True); make()
R,ROWS_LEFT,TOTAL=json.load(open(ROOT+'/want')); VS='+'.join(f'f.v{i}' for i in range(VALUES))
SQL=f'''select sum(n), sum(s) from (select k, count(v) as n, sum(v) as s from (
 select f.k, {VS}+d.size as v from big.d.facts f join big.d.picked p on f.k=p.k join big.d.dims d on f.d=d.d
 union all select k, null from big.d.picked) u group by k)'''
bad=0
with socket.socket() as s: s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
sim=subprocess.Popen([SIM,'--port',str(port),R],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1',port)).close(); break
        except OSError: time.sleep(.05)
    open(ROOT+'/init.sql','w').write("ATTACH '' AS big (TYPE iceberg, URI 'http://127.0.0.1:%d/wh/cat', AUTHORIZATION_TYPE 'none');"%port)
    op=urllib.request.build_opener(urllib.request.ProxyHandler({})); ask=lambda p,m='POST': op.open(urllib.request.Request(f'http://127.0.0.1:{port}/_sim/{p}',data=b'' if m=='POST' else None,method=m)).read().decode()
    env={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    ask('set?'+a.net)
    for workers in a.workers or [4,16,64]:
        print(a.net,workers,'workers')
        for name,sql in (('union',SQL),):
            runs={b:[] for b in a.bins}
            for r in range(a.rounds):
                for b in a.bins[::1 if r%2 else -1]:
                    ask('reset'); x=subprocess.run([b,'--init',ROOT+'/init.sql','--workers',str(workers),'--mode','csv','--stats',*a.extra.split(),sql],capture_output=True,text=True,env=env); o=x.stdout+x.stderr
                    open(f'{ROOT}/last-{os.path.basename(b)}.txt','w').write(o)
                    open(f'{ROOT}/last-{os.path.basename(b)}.log','w').write(ask('log','GET'))
                    if x.returncode or f'{ROWS_LEFT},{TOTAL}' not in x.stdout: print('WRONG',o[:600],'not',ROWS_LEFT,TOTAL); bad+=1; continue
                    n=o[o.index('TransportStats'):]; g=lambda k: int(re.search(rf'\b{k}: (\d+)',n)[1])
                    runs[b].append((int(re.findall(r'time_us=(\d+)',o)[-1])/1000,g('requests'),g('bytes')/1e6,g('send_wait_ns')/1e6))
            for b,x in runs.items():
                if x: print(f'  {name:17} {os.path.basename(b):10}',*(f'{t[0]:.0f}' for t in x),'ms, median {:.0f}, {:.0f} requests, {:.0f} MB, sent up to {:.0f} ms late'.format(*map(statistics.median,zip(*x))),flush=True)
finally:
    sim.kill(); sim.wait()
    if not a.keep: shutil.rmtree(ROOT)
sys.exit(bad>0)
