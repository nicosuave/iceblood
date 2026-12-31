#!/usr/bin/env python3
"""Peak memory of queries under a low --memory, against what the system says that the process holds.

usage: peak.py ICEBLOOD.. [--memory MB] [--slack MB] [--only NAME..]

Makes Parquet files of 16 million short rows, of 8 million different texts and of 32,000 rows with JSON of 5 to 50 KB in pages over 64 MiB, and serves them over HTTP, so that
read buffers and the block cache are in play. Each query runs with --memory MB, where its peak may be MB + SLACK (three times MB for the wide
texts, as each worker holds a page of 100 MB, read and decompressed), and once
without a limit, which must give the same answer. The last one needs more than its limit whatever is spilled, and must say so
instead of growing. Linux only: private memory is read from /proc. Needs pyarrow and numpy."""
import argparse,os,re,shutil,subprocess,sys,tempfile,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import numpy as np,pyarrow as pa,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--memory',type=int,default=700); ap.add_argument('--slack',type=int,default=150); ap.add_argument('--only',nargs='*',default=[]); a=ap.parse_args()
ROOT=tempfile.mkdtemp(prefix='iceblood-memory-')
class Store(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*_): pass
    def do_HEAD(self): self.do_GET(False)
    def do_GET(self,body=True):
        f=os.path.join(ROOT,os.path.basename(self.path)); r=self.headers.get('Range')
        if not os.path.isfile(f): self.send_response(404); self.send_header('Content-Length','0'); self.end_headers(); return
        n=os.path.getsize(f); lo,hi=0,n-1
        if r:
            x,y=r[6:].split('-'); lo,hi=(max(n-int(y),0),n-1) if x=='' else (int(x),min(int(y or n),n-1))
        self.send_response(206 if r else 200)
        for k,v in {'Content-Length':hi-lo+1,'Accept-Ranges':'bytes','ETag':'"1"',**({'Content-Range':f'bytes {lo}-{hi}/{n}'} if r else {})}.items(): self.send_header(k,str(v))
        self.end_headers()
        if body:
            with open(f,'rb') as h: h.seek(lo); self.wfile.write(h.read(hi-lo+1))
class Server(ThreadingHTTPServer): request_queue_size=512; handle_error=lambda *_: None
srv=Server(('127.0.0.1',0),Store); srv.daemon_threads=True; threading.Thread(target=srv.serve_forever,daemon=True).start()
URL=f'http://127.0.0.1:{srv.server_port}/'

rng=np.random.default_rng(1); SHORT,WIDE=[],[]
for i in range(8):
    n=2_000_000; k=rng.integers(0,8_000_000,n); SHORT.append(URL+f't{i}.parquet')
    pq.write_table(pa.table({'k':k,'v':rng.integers(0,1<<40,n),'s':pa.array(np.char.add('user-',k.astype(str)))}),f'{ROOT}/t{i}.parquet',row_group_size=500_000)
WORDS=[rng.bytes(200).hex() for _ in range(2000)]
for i in range(4):
    n=8_000; WIDE.append(URL+f'w{i}.parquet'); text=[''.join(WORDS[y] for y in rng.integers(0,2000,int(rng.integers(12,125)))) for _ in range(n)]
    pq.write_table(pa.table({'id':np.arange(i*n,(i+1)*n),'j':['{"a":%d,"b":"%s"}'%(x,t) for x,t in enumerate(text)]}),f'{ROOT}/w{i}.parquet',row_group_size=n,data_page_size=1<<28,write_batch_size=4000,use_dictionary=False,compression='zstd')
# Strings that never come back, all in the dictionaries of their row groups.
DIFFERENT=[]
for i in range(4):
    n=2_000_000; DIFFERENT.append(URL+f'd{i}.parquet'); x=np.char.add('a text of sixty bytes that no other row has, whichever: ',np.arange(i*n,(i+1)*n).astype(str))
    pq.write_table(pa.table({'d':pa.array(x)}),f'{ROOT}/d{i}.parquet',row_group_size=100_000,dictionary_pagesize_limit=1<<26,write_batch_size=100_000)
lst=lambda xs: 'read_parquet(['+','.join(f"'{x}'" for x in xs)+'])'
T,W,D=lst(SHORT),lst(WIDE),lst(DIFFERENT)
ASK={
 'scan':f'select sum(k),sum(v),max(s) from {T}',
 'scan of texts':f"select count(*),max(length(d)) from {D} where d like '%7%'",
 'group by int':f'select count(*),sum(x) from (select k,sum(v) x from {T} group by k)',
 'group by text':f'select count(*),max(s),sum(x) from (select s,sum(v) x from {T} group by s)',
 'count(distinct)':f'select count(distinct s) from {T}',
 'grouped distinct':f'select k%10,count(distinct s) from {T} group by 1 order by 1',
 'sum(distinct)':f'select sum(distinct v) from {T}',
 'distinct rollup':f'select k%10,count(distinct v) from {T} group by rollup(1) order by 1',
 'window':f'select count(*),sum(r) from (select k,row_number() over (partition by k%1000 order by v) r from {T})',
 'window over all':f'select count(*),sum(r),sum(p) from (select row_number() over (order by v,k) r,rank() over (order by k) p from {T})',
 'skewed window':f'select count(*),max(r) from (select sum(v%1000) over (partition by case when k%10<8 then 0 else k%1000 end order by v,k) r from {T})',
 'window without order':f'select count(*),max(r) from (select v-min(v) over () r from {T})',
 'lists':f'select count(*),sum(len(x)),sum(y) from (select k,list(v order by v) x,sum(v) y from {T} group by k)',
 'string_agg':f"select count(*),sum(length(x)) from (select k,string_agg(cast(v as varchar),',') x from {T} group by k)",
 'strings of a join':"select count(*),max(length(x)) from (select 'k'||(a.i*4000+b.j) x from range(10000) a(i) join range(4000) b(j) on 'k'||(a.i*4000+b.j)>'k5')",
 'arg_max by two':"select g,arg_max('v'||i*j,(i+j,j)) from (select i%6 g,i,j from range(10000) a(i) join range(1000) b(j) on i+j>=0) group by g order by g",
 'functions of texts':f"with x as materialized (select distinct s,v%4 v from {lst(SHORT[:3])}) select (select max(v) from x),count(*),{','.join(f"max(replace(s,'-','{c}'))" for c in 'abcdefghijklmnop')} from x",
 'chain of tables':f"with a as materialized (select k,v,s,v%7 b,v%11 c,v%13 d,v%17 e,v+1 f,v+2 g,v+3 h from {lst(SHORT[:3])}), t as (select i n,range(i%3) xs,'name '||i name from range(1000) r(i)), x as (select a.*,name,unnest(xs) y from a join t on n=v%1000), z as (select x.*,tag from x join (select i y,'tag '||i tag from range(3) r(i)) using (y)) select count(*),sum(len(l)),max(l[1].f) from (select k,s,list({{v:v,b:b,c:c,d:d,e:e,f:f,g:g,h:h,name:name,tag:tag}} order by v) l from z group by k,s)",
 'join':f'select count(*),max(a.s) from {T} a join {T} b on a.k=b.k and a.v<b.v',
 'wide join':f"with x as (select id,j from {W}), y as (select * from x union all select id+1000000,j from x) select sum(length(y.j)),sum(cast(json_extract(z.j,'$.a') as bigint)) from y left join (select * from x where id%8=0) z on y.id=z.id",
}
# These run with that many workers and that limit. There are only as many threads as processors, but where rows are few for each worker, none keeps
# what a function returned for each string of the table.
MANY={'functions of texts':(64,2100)}
# Without a limit these take no more than that: the rows of a table leave once its last reader is done.
FREE={'chain of tables':3150}
# The one list stays in memory.
HUGE=('list',f'select length(string_agg(s,\',\' order by v)) from {T}',100)

def run(b,sql,*opts,workers=4):
    """The answer, what went wrong, the most private memory in MB, and seconds."""
    t=time.time(); most=0
    with tempfile.TemporaryFile('w+') as out,tempfile.TemporaryFile('w+') as err:
        p=subprocess.Popen([b,'--no-init','--workers',str(workers),*opts,sql],stdout=out,stderr=err)
        while p.poll() is None:
            try: most=max(most,int(re.search(r'RssAnon:\s+(\d+)',open(f'/proc/{p.pid}/status').read())[1])/1000)
            except (OSError,TypeError): pass
            time.sleep(.002)
        out.seek(0); err.seek(0); return out.read(),err.read(),p.returncode,most,time.time()-t

bad=0
print(f'{"":22}{"no limit":>18}{f"--memory {a.memory}":>18}')
try:
    for b in a.bins:
        if len(a.bins)>1: print(b)
        for name,sql in ASK.items():
            if a.only and name not in a.only: continue
            workers,limit=MANY.get(name,(4,a.memory*(3 if name=='wide join' else 1)))
            free=run(b,sql,workers=workers); held=run(b,sql,'--memory',str(limit),workers=workers); wrong=[]
            if free[2] or held[2]: wrong.append('failed: '+(free[1] if free[2] else held[1]).strip().split('\n')[-1])
            elif free[0]!=held[0]: wrong.append('another answer')
            if free[3]>FREE.get(name,1e9): wrong.append(f'OVER {FREE[name]} without a limit')
            if held[3]>limit+a.slack: wrong.append(f'OVER {limit}')
            bad+=len(wrong); print(f'{name:22}{free[3]:8.0f} MB {free[4]:5.1f}s{held[3]:8.0f} MB {held[4]:5.1f}s  {"; ".join(wrong)}',flush=True)
        if a.only: continue
        name,sql,limit=HUGE; _,e,code,most,s=run(b,sql,'--memory',str(limit)); ok='out of memory' in e and code in (1,53) and most<limit*1.25+512+1000
        bad+=not ok; print(f'{name:22}{most:8.0f} MB {s:5.1f}s with --memory {limit}: {"refused" if ok else "WRONG "+str(code)+" "+e.strip()[-200:]}')
finally: shutil.rmtree(ROOT)
print(f'{bad} wrong'); sys.exit(bad>0)
