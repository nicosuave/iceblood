#!/usr/bin/env python3
"""A scan whose remaining reads all belong to one row group: 208 pages of 10 KB, requested by the worker that evaluated the filter.

usage: last_group.py S3SIM ICEBLOOD [OTHER_ICEBLOOD] [--rounds N]

Prints latency, requests, peak requests in flight and KB, once with 4 workers that share 256 connections and once with an open file limit that
leaves each a share of 15. Checks that builds agree, and that the first one goes past the share. Needs pyarrow; Linux or macOS."""
import argparse,os,random,re,resource,socket,statistics,subprocess,tempfile,time,urllib.request
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=7); a=ap.parse_args()
ROWS=1_600_000; PAGE=2000; SHARE=15
SQL='select count(*), '+''.join(f'max(c{i}), ' for i in range(12))+"min(id) from 's3://b/t.parquet' where flag = 'hit'"
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
def count(name,out): return int(re.search(rf'\b{name}: (\d+)',out)[1])
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-last-') as d:
    os.mkdir(f'{d}/b'); g=np.random.default_rng(5); k=np.arange(ROWS)
    t={'id':k,'flag':pa.array(np.where((k//PAGE%50==0)&(k%PAGE==7),'hit','miss'))}
    for i in range(12): t[f'c{i}']=pa.array([f'{v:07x}' for v in g.integers(0,1<<28,ROWS)])
    pq.write_table(pa.table(t),f'{d}/b/t.parquet',compression='zstd',row_group_size=ROWS,write_page_index=True,max_rows_per_page=PAGE,write_batch_size=500,use_dictionary=False)
    p=port(); sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        op.open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?latency-us=25000&jitter-us=5000&conn-mbps=90&total-mbps=2000',data=b'',method='POST')).read()
        for files in (1024,164):
            runs={b:[] for b in a.bins}; rows=set()
            for _ in range(a.rounds):
                for b in random.sample(a.bins,len(a.bins)):
                    r=subprocess.run([b,'--workers','4','--stats',SQL],capture_output=True,text=True,env=env,preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_NOFILE,(files,files)))
                    if r.returncode: raise SystemExit(r.stdout+r.stderr)
                    o=r.stdout+r.stderr; net=o[o.index('TransportStats'):]
                    rows.add(tuple(x for x in r.stdout.splitlines()[:2])); runs[b].append((int(re.search(r'time_us=(\d+)',o)[1])/1000,count('requests',net),count('max_inflight',net),count('bytes',net)/1000))
            print(f'{files} open files')
            for b in a.bins:
                ms,asked,most,kb=(statistics.median(x) for x in zip(*runs[b])); print(f'  {os.path.basename(b)}: {ms:.0f} ms, {asked:.0f} requests, {most:.0f} in flight, {kb:.0f} KB',flush=True)
                if b==a.bins[0] and files==164 and most<2*SHARE: print('STAYED WITHIN ITS SHARE'); bad+=1
            if len(rows)>1: print('RESULTS DIFFER',rows); bad+=1
    finally: sim.kill(); sim.wait()
raise SystemExit(1 if bad else 0)
