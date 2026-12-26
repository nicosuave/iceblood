#!/usr/bin/env python3
"""A star join run again with the data cache off: small tables are read ahead side by side, and every run downloads as much as the first.

usage: nothing_kept.py S3SIM ICEBLOOD [OTHER_ICEBLOOD] [--rounds N]

Prints the time of a first and a later run in one process and the MB of each, 75 ms from the store. Checks that builds agree, and that the first one's later
run downloads at least 98% of what its first run did beyond metadata. Needs pyarrow; Linux or macOS."""
import argparse,os,re,socket,statistics,subprocess,tempfile,time,urllib.request
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=3); a=ap.parse_args()
N=3_000_000; DIMS=4
SQL='select '+', '.join(f'd{i}.name' for i in range(DIMS))+", sum(v), count(*) from 's3://b/fact/*.parquet' f "+' '.join(f"join 's3://b/d{i}.parquet' d{i} on f.k{i} = d{i}.k and d{i}.g = {i}" for i in range(DIMS))+' group by all order by all limit 5'
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-kept-') as d:
    os.makedirs(f'{d}/b/fact'); g=np.random.default_rng(3)
    for i in range(DIMS):
        n=200_000; pq.write_table(pa.table({'k':g.permutation(n),'g':g.integers(0,DIMS,n),'name':[f'name {x%97} of {i}' for x in range(n)],'text':[f'{x:032x}' for x in g.integers(0,1<<62,n)]}),f'{d}/b/d{i}.parquet',compression='zstd')
    for f in range(3): pq.write_table(pa.table({f'k{i}':g.integers(0,200_000,N) for i in range(DIMS)}|{'v':g.integers(0,1<<30,N)}),f'{d}/b/fact/{f}.parquet',compression='zstd',row_group_size=N//3)
    p=port(); sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        op.open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?latency-us=75000&jitter-us=0&conn-mbps=30&total-mbps=4000',data=b'',method='POST')).read()
        rows={}
        for b in a.bins:
            first,later,mb=[],[],{}
            for r in range(a.rounds):
                for runs in (1,3):
                    o=subprocess.run([b,'--no-init','--workers','4','--cache-memory','0','--repeat',str(runs),'--stats',SQL],env=env,capture_output=True,text=True); x=o.stdout+o.stderr
                    if o.returncode: raise SystemExit(x)
                    t=[int(v)/1e3 for v in re.findall(r'time_us=(\d+)',x)]; mb[runs]=int(re.findall(r'TransportStats \{.*? bytes: (\d+)',x)[-1])/1e6; rows[b]=re.sub(r'time_us=.*','',o.stdout)
                    first.append(t[0]); later+=t[1:]
            again=(mb[3]-mb[1])/2; print(f'{os.path.basename(b):20} first {statistics.median(first):6.0f} ms {mb[1]:6.1f} MB   later {statistics.median(later):6.0f} ms {again:6.1f} MB',flush=True)
            if b==a.bins[0] and again<mb[1]*.98: print('A LATER RUN FOUND BYTES OF AN EARLIER ONE'); bad+=1
        if len({v.split('\n')[1] for v in rows.values()})>1: print('RESULTS DIFFER'); bad+=1
    finally: sim.kill(); sim.wait()
raise SystemExit(1 if bad else 0)
