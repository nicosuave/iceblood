#!/usr/bin/env python3
"""Late materialization where statistics can't tell that matches are clustered: `BETWEEN` keeps 2% of the rows, and every page's bounds include it.

usage: clustered_matches.py S3SIM ICEBLOOD [OTHER_ICEBLOOD] [--rounds N]

24M rows with five random BIGINT columns, 960 MB in pages of 20,000 rows. The values that match fill whole stretches of
100,000 rows in `runs`, and are at random places in `spread`, so that every page has some. Prints time, MB and the units read in one round or in two. Fails unless the
first build reads less than half as much for `runs` as for `spread`, or if builds disagree. Needs pyarrow, numpy; 1.3 GB of disk."""
import argparse,os,random,re,socket,statistics,subprocess,tempfile,time,urllib.request
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=5); a=ap.parse_args()
FILES,ROWS,RUN=8,3_000_000,100_000
NETS=['latency-us=30000&jitter-us=5000&conn-mbps=90&total-mbps=800','latency-us=40000&jitter-us=0&conn-mbps=22&total-mbps=88']
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
def count(name,out): return int(re.search(rf'\b{name}: (\d+)',out)[1])
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-clustered-') as d:
    os.mkdir(f'{d}/b'); g=np.random.default_rng(5)
    for f in range(FILES):
        t={'runs':np.repeat(g.random(ROWS//RUN)<.02,RUN),'spread':g.random(ROWS)<.02}
        if f==FILES-1: t['runs'][:RUN]=True
        t={k:np.where(v,500_000,1_000_000*g.integers(0,2,ROWS))+g.integers(0,10_000,ROWS) for k,v in t.items()}
        for i in range(5): t[f'c{i}']=g.integers(0,1<<62,ROWS)
        pq.write_table(pa.table(t),f'{d}/b/{f}.parquet',compression='none',row_group_size=1_000_000,write_page_index=True,max_rows_per_page=20_000,write_batch_size=1000,data_page_size=1<<30,use_dictionary=False)
    p=port(); sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for net in NETS:
            op.open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?{net}',data=b'',method='POST')).read(); print(net)
            read={}
            for col in ('runs','spread'):
                sql='select '+', '.join(f'max(c{i})' for i in range(5))+f", count(*) from 's3://b/*.parquet' where {col} between 500000 and 510000"
                got={b:[] for b in a.bins}; rows=set()
                for _ in range(a.rounds):
                    for b in random.sample(a.bins,len(a.bins)):
                        r=subprocess.run([b,'--no-init','--workers','4','--memory','2000','--fetch-memory','134217728','--stats',sql],capture_output=True,text=True,env=env)
                        if r.returncode: raise SystemExit(r.stdout+r.stderr)
                        o=r.stdout+r.stderr; rows.add(r.stdout.splitlines()[1])
                        got[b].append((int(re.search(r'time_us=(\d+)',o)[1])/1000,count('bytes',o[o.index('TransportStats'):])/1e6,count('early',o),count('late',o)))
                for b in a.bins:
                    ms,mb,one,two=(statistics.median(x) for x in zip(*got[b])); read.setdefault(col,mb)
                    print(f'  {col} {os.path.basename(b)}: {ms:.0f} ms, {mb:.0f} MB, {one:.0f} units in one round, {two:.0f} in two',flush=True)
                if len(rows)>1: print('RESULTS DIFFER',rows); bad+=1
            if read['runs']*2>read['spread']: print('READ PAGES WITHOUT MATCHES'); bad+=1
    finally: sim.kill(); sim.wait()
raise SystemExit(1 if bad else 0)
