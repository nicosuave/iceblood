#!/usr/bin/env python3
"""Merge-on-read of position deletes: time, peak memory, CPU, requests and answers of queries over a table with many of them.

usage: position_deletes.py ICEBLOOD.. [--rows N] [--files N] [--density P] [--delay MS] [--rounds N]

Makes a v2 table of FILES data files of ROWS rows each and one position delete file for every two of them, in row groups of
122,880 rows, sorted by path and position. One delete file repeats some positions of another, and one more is unsorted. Serves
it from a store of its own that waits DELAY ms before each answer. Needs pyiceberg and numpy."""
import argparse,os,re,shutil,subprocess,sys,tempfile,threading,time,urllib.parse
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--rows',type=int,default=2_000_000); ap.add_argument('--files',type=int,default=8)
ap.add_argument('--density',type=float,default=.5); ap.add_argument('--delay',type=float,default=20); ap.add_argument('--rounds',type=int,default=2); a=ap.parse_args()
ROOT=tempfile.mkdtemp(prefix='iceblood-deletes-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,mk,pa,pq
import numpy as np
COUNT=[0,0]; LOCK=threading.Lock()
class Store(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*_): pass
    def do_GET(self):
        time.sleep(a.delay/1e3); u=urllib.parse.urlparse(self.path); f=R+urllib.parse.unquote(u.path).strip('/'); r=self.headers.get('Range')
        if 'list-type' in u.query or not os.path.isfile(f): body,code=b'',403 if 'list-type' in u.query else 404; more={}
        else:
            n=os.path.getsize(f); lo,hi=0,n-1
            if r:
                x,y=r[6:].split('-'); lo,hi=(max(n-int(y),0),n-1) if x=='' else (int(x),min(int(y or n),n-1))
            with open(f,'rb') as h: h.seek(lo); body=h.read(hi-lo+1)
            code=206 if r else 200; more={'ETag':f'"{os.stat(f).st_mtime_ns}"',**({'Content-Range':f'bytes {lo}-{hi}/{n}'} if r else {})}
        with LOCK: COUNT[0]+=1; COUNT[1]+=len(body)
        self.send_response(code); [self.send_header(k,v) for k,v in {'Content-Length':str(len(body)),**more}.items()]; self.end_headers(); self.wfile.write(body)
class Server(ThreadingHTTPServer): request_queue_size=512; handle_error=lambda *_: None
srv=Server(('127.0.0.1',0),Store); srv.daemon_threads=True; threading.Thread(target=srv.serve_forever,daemon=True).start()
ENV={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{srv.server_port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}

t=mk('gone',pa.table({'a':pa.array([0],pa.int64())}).slice(0,0)); rng=np.random.default_rng(1); os.makedirs(R+'wh/gone/data',exist_ok=True)
paths=[f's3://wh/gone/data/f{i}.parquet' for i in range(a.files)]; live=np.ones((a.files,a.rows),bool)
for i,p in enumerate(paths): pq.write_table(pa.table({'a':pa.array(np.arange(a.rows,dtype=np.int64)+i*a.rows)}),R+p[5:],row_group_size=1_000_000)
t.add_files(paths)
schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
made=[]
def deletes(of):
    """One delete file of (data file, positions) pairs, in that order."""
    p=f'wh/gone/data/d{len(made)}.parquet'
    with pq.ParquetWriter(R+p,schema,compression='snappy') as w:
        for i,x in of:
            live[i][x]=False
            w.write_table(pa.table([pa.DictionaryArray.from_arrays(np.zeros(len(x),np.int32),[paths[i]]).cast(pa.string()),pa.array(x)],schema=schema),row_group_size=122880)
    made.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+p,file_format=FileFormat.PARQUET,partition=Record(),record_count=sum(len(x) for _,x in of),file_size_in_bytes=os.path.getsize(R+p)))
some=lambda p: np.flatnonzero(rng.random(a.rows)<p).astype(np.int64)
for k in range(0,a.files,2): deletes([(i,some(a.density)) for i in range(k,min(k+2,a.files))])
deletes([(0,np.flatnonzero(~live[0])[::3].astype(np.int64)),(1,np.arange(a.rows//4,a.rows//2))])
deletes([(i,rng.permutation(some(.01))) for i in range(a.files)])
w=Work(t.refresh()); w.commit(made); w.finish()
rows=np.flatnonzero(live.reshape(-1)); part=rows[(rows>=a.rows+7)&(rows<a.rows*2-5)]
ASK={'select count(*) from gone':f'{len(rows)}','select sum(a),min(a),max(a) from gone':f'{rows.sum()},{rows[0]},{rows[-1]}',
     f'select count(*),sum(a) from gone where a>={a.rows+7} and a<{a.rows*2-5}':f'{len(part)},{part.sum()}'}
print(f'{sum(f.record_count for f in made):,} deletes of {a.files*a.rows:,} rows, {sum(f.file_size_in_bytes for f in made)/1e6:.0f} MB of delete files',flush=True)
RUN="import resource,subprocess,sys,time; t=time.time(); r=subprocess.run(sys.argv[1:],capture_output=True,text=True); w=time.time()-t; u=resource.getrusage(resource.RUSAGE_CHILDREN); print(r.stdout+r.stderr); print(w,u.ru_maxrss/1024,u.ru_utime+u.ru_stime)"
bad=0
for sql,want in ASK.items():
    print(sql)
    for b in a.bins:
        got=[]
        for _ in range(a.rounds):
            COUNT[:]=0,0; out=subprocess.run([sys.executable,'-c',RUN,os.path.abspath(b),'--folder','s3://wh',sql],capture_output=True,text=True,env=ENV).stdout.strip().split('\n')
            answer=[l for l in out[:-1] if re.fullmatch(r'[\d,]+',l)]
            if answer!=[want]: bad+=1; print('  WRONG',out[:-1],'not',want)
            got.append([*map(float,out[-1].split()),*COUNT])
        m=min(got); print(f'  {os.path.basename(b):12} {m[0]*1e3:6.0f} ms  {m[1]:5.0f} MB peak  {m[2]:5.1f} s CPU  {m[3]:4} requests  {m[4]/1e6:6.1f} MB read',flush=True)
shutil.rmtree(ROOT); print(f'{bad} wrong'); sys.exit(bad>0)
