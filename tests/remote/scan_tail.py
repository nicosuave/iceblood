#!/usr/bin/env python3
"""Scans with hardly more row groups than workers, of uneven sizes, where the last ones to run decide the time.

usage: scan_tail.py S3SIM ICEBLOOD.. [--runs N]

One file of 5 row groups, 800,000 to 1.2M rows, read with 4 workers. `warm` groups it 60 times in a session. The others are cold, a process for
each run. `numbers` sums columns with many bytes, which are split before they are requested. `texts` filters long texts that compress 100 to 1, so that
few bytes take long to decode: 1 row in 5,000 passes, all in few pages. `filters` is the same with payload that is only fetched after the filter. `union` copies four scans to a Parquet file, of which
the last has few rows that take long: it should not run on alone once the others are done, as it would if whole row groups went to one worker. Prints the 10th, 50th and 90th percentile in ms and the median time that workers were idle. Fails if builds disagree. Needs pyarrow, numpy."""
import argparse,os,random,re,socket,subprocess,tempfile,time,urllib.request
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('sim'); ap.add_argument('bins',nargs='+'); ap.add_argument('--runs',type=int,default=60); a=ap.parse_args()
SIZES=[800_000,1_000_000,900_000,1_000_000,1_200_000]; ROWS=sum(SIZES)
FROM="from 's3://b/t.parquet'"
QUERIES=[('warm',f'select g, count(*), sum(v), max(w) {FROM} group by g order by g',True),
         ('numbers',f'select g, count(*), sum(v), max(w) {FROM} group by g order by g',False),
         ('texts',f"select count(*), max(g) {FROM} where t like '%/hit/%'",False),
         ('filters',f"select g, count(*), sum(v), max(w), max(x), max(y) {FROM} where t like '%/hit/%' group by g order by g",False),
         ('union',"copy ("+' union all '.join([f"select g, v, 'light' as h {FROM}"]*3+[f"select g, v, md5(md5(md5(concat(v, '-', w)))) || md5(concat(x, y)) as h {FROM}"])+") to 'OUT'",False)]
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
def at(v,p): return sorted(v)[int((len(v)-1)*p)]
bad=0
with tempfile.TemporaryDirectory(prefix='iceblood-tail-') as d:
    os.mkdir(f'{d}/b'); g=np.random.default_rng(3); k=np.arange(ROWS)
    text=['https://example.com/'+('hit' if i%400_000<80 else 'page')+f'/{i//50}'+'/products/list?category=all&sort=price&direction=ascending&page=1&size=100'*3 for i in range(ROWS)]
    t=pa.table({'g':g.integers(0,1000,ROWS),'v':g.integers(0,1<<40,ROWS),'w':g.integers(0,1<<40,ROWS),'x':g.integers(0,1<<60,ROWS),'y':g.integers(0,1<<60,ROWS),'t':text})
    with pq.ParquetWriter(f'{d}/b/t.parquet',t.schema,compression='zstd',write_page_index=True,max_rows_per_page=20_000,write_batch_size=1000,use_dictionary=['g']) as w:
        o=0
        for n in SIZES: w.write_table(t.slice(o,n),row_group_size=n); o+=n
    p=port(); sim=subprocess.Popen([a.sim,'--port',str(p),d],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    env={'PATH':os.environ['PATH'],'HOME':d,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{p}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.05)
        op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
        op.open(urllib.request.Request(f'http://127.0.0.1:{p}/_sim/set?latency-us=25000&jitter-us=5000&conn-mbps=90&total-mbps=2000',data=b'',method='POST')).read()
        for name,sql,warm in QUERIES:
            got={b:[] for b in a.bins}; idle={b:[] for b in a.bins}; rows=set()
            for _ in range(4 if warm else a.runs//3):
                for b in random.sample(a.bins,len(a.bins)):
                    r=subprocess.run([b,'--no-init','--workers','4','--stats','--repeat',str(a.runs//4+1 if warm else 1),*(['--payload','late'] if name=='filters' else []),sql.replace('OUT',f'{d}/out.parquet')],capture_output=True,text=True,env=env)
                    if r.returncode: raise SystemExit(r.stdout+r.stderr)
                    if name=='union': r.stdout+=str(pq.read_metadata(f'{d}/out.parquet').num_rows); os.remove(f'{d}/out.parquet')
                    ms=[int(x)/1000 for x in re.findall(r'time_us=(\d+)',r.stdout+r.stderr)]; got[b]+=ms[1:] if warm else ms
                    idle[b].append(max(map(int,re.findall(r'idle_ns: (\d+)',r.stdout+r.stderr)))/1e6); rows.add('\n'.join(sorted({x for x in r.stdout.splitlines() if 'time_us' not in x})))
            print(name)
            for b in a.bins: print(f'  {os.path.basename(b)}: '+', '.join(f'{at(got[b],q):.0f}' for q in (.1,.5,.9))+f' ms, idle {at(idle[b],.5):.0f}',flush=True)
            if len(rows)>1: print('RESULTS DIFFER'); bad+=1
    finally: sim.kill(); sim.wait()
raise SystemExit(1 if bad else 0)
