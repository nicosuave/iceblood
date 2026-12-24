#!/usr/bin/env python3
"""count(*) over a table with 300 MB of position delete files, which is all that the query reads.

usage: S3SIM=.. large_deletes.py ICEBLOOD.. [--rounds N] [--workers N] [--net OPTIONS] [--no-sizes] [--files MB,..]

Four delete files of 13 to 132 MB with incompressible positions, one for each data file, in row groups of 1M rows. The store waits 100 ms and
sends 22 MB/s over a connection, 1,000 MB/s in all: an EC2 instance at 25 ms, 88 MB/s and 32 Gbit/s, slowed down four times for a container of
4 cores. Runs with 4, 16 and 64 workers: more workers cut row groups into more units, which wait for whole-file requests together. When each look
at one copied all of them, 64 workers took 8 to 20 s. A client's link (40 ms, 88 MB/s) comes last, where nothing may get worse. `--no-sizes`
leaves the column sizes out of the manifest, `--files` gives other sizes: with many or larger files the order of variants can change. Prints medians. Needs pyiceberg."""
import argparse,json,os,re,shutil,socket,random,statistics,subprocess,sys,tempfile,time,urllib.request
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=5)
ap.add_argument('--workers',type=int,action='append'); ap.add_argument('--net',action='append'); ap.add_argument('--no-sizes',action='store_true'); ap.add_argument('--files',default='13,36,115,132'); a=ap.parse_args()
NETS=a.net or ['latency-us=100000&jitter-us=20000&conn-mbps=22&total-mbps=1000','latency-us=40000&jitter-us=0&conn-mbps=22&total-mbps=88']
SIM=os.environ['S3SIM']; ROOT=tempfile.mkdtemp(prefix='iceblood-large-deletes-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,mk,pa,pq
import numpy as np
bad=0; sim=None
with socket.socket() as s: s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
try:
    t=mk('gone',pa.table({'a':pa.array([0],pa.int64())}).slice(0,0)); rng=np.random.default_rng(1); os.makedirs(R+'wh/gone/data',exist_ok=True)
    schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
    paths=[]; made=[]; left=0
    for i,mb in enumerate(map(int,a.files.split(','))):
        gone=mb*125_000; rows=gone*3//2; p=f's3://wh/gone/data/f{i}.parquet'; d=f'wh/gone/data/d{i}.parquet'; paths.append(p); left+=rows-gone
        pq.write_table(pa.table({'a':pa.array(np.zeros(rows,np.int64))}),R+p[5:],row_group_size=1_000_000)
        at=np.sort(rng.choice(rows,gone,replace=False)).astype(np.int64)
        with pq.ParquetWriter(R+d,schema,compression='none',use_dictionary=['file_path']) as w:
            for k in range(0,gone,1_000_000):
                x=at[k:k+1_000_000]; w.write_table(pa.table([pa.DictionaryArray.from_arrays(np.zeros(len(x),np.int32),[p]).cast(pa.string()),pa.array(x)],schema=schema))
        m=pq.ParquetFile(R+d).metadata; sizes={f:sum(m.row_group(g).column(c).total_compressed_size for g in range(m.num_row_groups)) for c,f in ((0,2147483546),(1,2147483545))}
        made.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+d,file_format=FileFormat.PARQUET,partition=Record(),record_count=gone,file_size_in_bytes=os.path.getsize(R+d),
            column_sizes=None if a.no_sizes else sizes,lower_bounds={2147483546:p.encode()},upper_bounds={2147483546:p.encode()}))
    t.add_files(paths); w=Work(t.refresh()); w.commit(made); w.finish()
    # A REST catalog of files, since listing a directory would bring the footers early.
    c=R+'wh/cat/v1/'; os.makedirs(c+'namespaces/d/tables'); open(c+'config','w').write('{"defaults":{},"overrides":{}}')
    json.dump({'metadata-location':'s3://wh/gone/metadata/v1.metadata.json','metadata':json.load(open(R+'wh/gone/metadata/v1.metadata.json')),'config':{}},open(c+'namespaces/d/tables/gone','w'))
    open(ROOT+'/init.sql','w').write("ATTACH '' AS big (TYPE iceberg, URI 'http://127.0.0.1:%d/wh/cat', AUTHORIZATION_TYPE 'none');"%port)
    sim=subprocess.Popen([SIM,'--port',str(port),R],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1',port)).close(); break
        except OSError: time.sleep(.05)
    env={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for net,workers in [(n,w) for n in NETS for w in a.workers or [4,16,64]]:
        op.open(urllib.request.Request(f'http://127.0.0.1:{port}/_sim/set?{net}',data=b'',method='POST')).read(); print(net,workers,'workers'); runs={b:[] for b in a.bins}
        for _ in range(a.rounds):
            for b in random.sample(a.bins,len(a.bins)):
                r=subprocess.run([b,'--init',ROOT+'/init.sql','--workers',str(workers),'--stats','select count(*) from big.d.gone'],capture_output=True,text=True,env=env); o=r.stdout+r.stderr
                if r.returncode or str(left) not in r.stdout.split(): print('WRONG',o[:500],'not',left); bad+=1; continue
                n=o[o.index('TransportStats'):]; runs[b].append([int(re.search(r'time_us=(\d+)',o)[1])/1000,*(int(re.search(rf'\b{k}: (\d+)',n)[1]) for k in ('requests','max_inflight','bulk_limit')),int(re.search(r'\bbytes: (\d+)',n)[1])/1e6])
        for b,x in runs.items(): print('  {}: {:.0f} ms, {:.0f} requests, {:.0f} in flight, limit {:.0f}, {:.0f} MB'.format(os.path.basename(b),*map(statistics.median,zip(*x))),flush=True)
finally:
    if sim: sim.kill(); sim.wait()
    shutil.rmtree(ROOT)
sys.exit(bad>0)
