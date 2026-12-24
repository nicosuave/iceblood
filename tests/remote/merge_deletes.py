#!/usr/bin/env python3
"""A sum over a table of which position deletes take two thirds, from a store without delays: time spent on building the sets of deleted rows.

usage: S3SIM=.. merge_deletes.py ICEBLOOD.. [--rounds N] [--files N] [--workers N ..]

N data files (30) of 17 row groups of 440,000 rows. Every second row group is deleted whole, the others lose two thirds of their rows at random.
Eight delete files, each with half of the deletes of a quarter of the data files: 154M positions, 620 MB. Prints medians and checks the sums.
Needs pyiceberg."""
import argparse,os,random,re,shutil,socket,statistics,subprocess,sys,tempfile,time
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=7)
ap.add_argument('--files',type=int,default=30); ap.add_argument('--workers',nargs='+',default=['4','64']); a=ap.parse_args()
SIM=os.environ['S3SIM']; ROOT=tempfile.mkdtemp(prefix='iceblood-merge-deletes-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,mk,pa,pq
import numpy as np
GROUPS,G=17,440_000; bad=0; sim=None
with socket.socket() as s: s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
try:
    t=mk('gone',pa.table({'a':pa.array([0],pa.int64())}).slice(0,0)); rng=np.random.default_rng(1); os.makedirs(R+'wh/gone/data',exist_ok=True)
    schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
    paths=[]; dels=[[] for _ in range(8)]; made=[]; left=total=0
    for i in range(a.files):
        n=GROUPS*G; p=f's3://wh/gone/data/f{i:03d}.parquet'; paths.append(p); v=rng.integers(0,1<<20,n//40).repeat(40)
        pq.write_table(pa.table({'a':pa.array(v)}),R+p[5:],row_group_size=G)
        m=np.ones(n,bool)
        for g in range(1,GROUPS,2): m[g*G:(g+1)*G]=rng.random(G)<.67
        at=np.nonzero(m)[0]; left+=n-len(at); total+=int(v[~m].sum()); k=rng.random(len(at))<.5
        dels[i%8].append((i,at[k])); dels[(i+3)%8].append((i,at[~k]))
    for j,l in enumerate(dels):
        if not l: continue
        l.sort(key=lambda x:x[0]); d=f'wh/gone/data/d{j}.parquet'
        ids=np.concatenate([np.full(len(x),i,np.int32) for i,x in l]); at=np.concatenate([x for _,x in l])
        with pq.ParquetWriter(R+d,schema,compression='snappy',use_dictionary=['file_path']) as w:
            for k in range(0,len(at),1_000_000): w.write_table(pa.table([pa.DictionaryArray.from_arrays(ids[k:k+1_000_000],paths).cast(pa.string()),pa.array(at[k:k+1_000_000])],schema=schema))
        made.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+d,file_format=FileFormat.PARQUET,partition=Record(),record_count=len(at),
            file_size_in_bytes=os.path.getsize(R+d),lower_bounds={2147483546:paths[l[0][0]].encode()},upper_bounds={2147483546:paths[l[-1][0]].encode()}))
    t.add_files(paths); w=Work(t.refresh()); w.commit(made); w.finish()
    sim=subprocess.Popen([SIM,'--port',str(port),R],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1',port)).close(); break
        except OSError: time.sleep(.05)
    env={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    for n in a.workers:
        runs={b:[] for b in a.bins}
        for _ in range(a.rounds):
            for b in random.sample(a.bins,len(a.bins)):
                r=subprocess.run([b,'--folder','s3://wh','--workers',n,'select sum(a), count(*) from gone'],capture_output=True,text=True,env=env); o=r.stdout+r.stderr
                if r.returncode or f'{total},{left}' not in r.stdout.split(): print('WRONG',o[:500],'not',total,left); bad+=1; continue
                runs[b].append(int(re.search(r'time_us=(\d+)',o)[1])/1000)
        for b,x in runs.items():
            if x: print(f'{n} workers, {os.path.basename(b)}: {statistics.median(x):.0f} ms',flush=True)
finally:
    if sim: sim.kill(); sim.wait()
    shutil.rmtree(ROOT)
sys.exit(bad>0)
