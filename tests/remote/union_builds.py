#!/usr/bin/env python3
"""A fact table UNION ALL its returns, each of which has to look up its sale first, as web_sales in TPC-DS Q5: the first branch's columns are fetched while the
second builds its join table.

usage: union_builds.py S3SIM ICEBLOOD [OTHER_ICEBLOOD] [--rounds N]

Prints the median time and MB of a cold query 75 ms from the store. Checks that the answer is right. The tables are Iceberg's, written by ICEBLOOD, as only files that never change are fetched ahead. Needs pyarrow and fastavro; Linux or macOS."""
import argparse,os,re,socket,statistics,subprocess,sys,tempfile,time,urllib.request
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--rounds',type=int,default=5); a=ap.parse_args()
N=4_000_000; SITES=20; DAYS=1000
SQL='''select s.name, sum(x.price) as price, sum(x.back) as back from (
 select site, day, price, 0 as back from sales union all
 select f.site, r.day, 0, r.back from returns r left join sales f on r.item = f.item and r.id = f.id) x
 join sites s on x.site = s.site join days d on x.day = d.day where d.month = 7 group by all order by all'''
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-union-') as d:
    os.makedirs(f'{d}/b/sales'); g=np.random.default_rng(5); w=lambda t,p,**k: pq.write_table(pa.table(t),f'{d}/b/{p}.parquet',compression='zstd',**k)
    id_,item,site,day,price=np.arange(N)//8,g.integers(0,100_000,N),g.integers(0,SITES,N),g.integers(0,DAYS,N),g.integers(0,10_000,N)
    for f in range(3): s=slice(f*N//3,(f+1)*N//3); w({'id':id_[s],'item':item[s],'site':site[s],'day':day[s],'price':price[s],'note':g.integers(0,1<<60,s.stop-s.start)},f'sales/{f}',row_group_size=N//6)
    # One return each of some sales, whose keys nothing else has.
    keys=id_*100_000+item; one=np.unique(keys,return_index=True,return_counts=True); pick=g.permutation(one[1][one[2]==1])[:N//10]; rday,back=g.integers(0,DAYS,len(pick)),g.integers(0,10_000,len(pick))
    w({'id':id_[pick],'item':item[pick],'day':rday,'back':back},'returns'); w({'site':np.arange(SITES),'name':[f'site {i:02}' for i in range(SITES)]},'sites'); w({'day':np.arange(DAYS),'month':np.arange(DAYS)//30},'days')
    within=lambda x: x//30==7
    want=[f"site {i:02},{int(price[(site==i)&within(day)].sum())},{int(back[(site[pick]==i)&within(rday)].sum())}" for i in range(SITES)]
    made=''.join(f"create table {t} as select * from '{d}/b/{f}.parquet';" for t,f in [('sales','sales/*'),('returns','returns'),('sites','sites'),('days','days')])
    for c in ([a.bins[0],'--no-init','--folder',f'{d}/made',made],[sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),'to_store.py'),f'{d}/made',f'{d}/lake','s3://lake']):
        r=subprocess.run(c,capture_output=True,text=True)
        if r.returncode: raise SystemExit(r.stdout+r.stderr)
    p=port(); sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?latency-us=75000&jitter-us=0&conn-mbps=30&total-mbps=4000',data=b'',method='POST')).read()
        t={b:[] for b in a.bins}; mb={}
        for r in range(a.rounds):
            for b in a.bins[::1 if r%2 else -1]:
                o=subprocess.run([b,'--no-init','--folder','s3://lake','--workers','4','--mode','csv','--stats',SQL],env=env,capture_output=True,text=True); x=o.stdout+o.stderr
                if o.returncode: raise SystemExit(x)
                t[b].append(int(re.findall(r'time_us=(\d+)',x)[-1])/1e3); mb[b]=int(re.findall(r'TransportStats \{.*? bytes: (\d+)',x)[-1])/1e6
                if [l for l in o.stdout.split('\n') if l.startswith('site ')]!=want: print('WRONG ANSWER',b); bad=1
        for b in a.bins: print(f'{os.path.basename(b):20} {statistics.median(t[b]):6.0f} ms {mb[b]:6.1f} MB')
    finally: sim.kill(); sim.wait()
raise SystemExit(bad)
