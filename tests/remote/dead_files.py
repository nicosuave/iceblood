#!/usr/bin/env python3
"""Data files whose every row is deleted by position: answers, time and bytes, first and repeated, from one server.

usage: dead_files.py ICEBLOOD.. [--rows N] [--delay MS]

Of eight data files, four are deleted completely, by two position delete files that share one of them. A fifth has as many
deletes as rows, but one position twice, so a row is left. Asks before and after an append, for the snapshot before the
deletes, and for one that lacks one of the two delete files. Needs pyiceberg and numpy."""
import argparse,os,shutil,socket,subprocess,sys,tempfile,threading,time,urllib.parse,urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--rows',type=int,default=2_000_000); ap.add_argument('--delay',type=float,default=20); a=ap.parse_args()
ROOT=tempfile.mkdtemp(prefix='iceblood-dead-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,cat,mk,pa,pq
import numpy as np
LOG=[]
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
        LOG.append((u.path,len(body)))
        self.send_response(code); [self.send_header(k,v) for k,v in {'Content-Length':str(len(body)),**more}.items()]; self.end_headers(); self.wfile.write(body)
class Server(ThreadingHTTPServer): request_queue_size=512; handle_error=lambda *_: None
srv=Server(('127.0.0.1',0),Store); srv.daemon_threads=True; threading.Thread(target=srv.serve_forever,daemon=True).start()
ENV={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{srv.server_port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}

N=a.rows; t=mk('t',pa.table({'a':pa.array([0],pa.int64())}).slice(0,0)); os.makedirs(R+'wh/t/data',exist_ok=True); D=R+'wh/t/metadata/'
schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
def files(at):
    for i in at: pq.write_table(pa.table({'a':pa.array(np.arange(N,dtype=np.int64)+i*N)}),R+f'wh/t/data/f{i}.parquet')
    t.refresh().add_files([f's3://wh/t/data/f{i}.parquet' for i in at]); current()
VERSION=[1]
def current(at=None):
    # Under a name of its own each time, as writers do it. The next one starts from there.
    global t
    VERSION[0]+=1; v=f'v{VERSION[0]}.metadata.json'; shutil.copy(R+(at or t.refresh().metadata_location[5:]),D+v); open(D+'version-hint.text','w').write(str(VERSION[0]))
    cat.drop_table(t.name()); t=cat.register_table(t.name(),'s3://wh/t/metadata/'+v)
def deletes(name,of):
    p=f'wh/t/data/{name}.parquet'
    with pq.ParquetWriter(R+p,schema,compression='snappy') as w:
        for i,x in of: w.write_table(pa.table([pa.DictionaryArray.from_arrays(np.zeros(len(x),np.int32),[f's3://wh/t/data/f{i}.parquet']).cast(pa.string()),pa.array(x)],schema=schema),row_group_size=122880)
    f=DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+p,file_format=FileFormat.PARQUET,partition=Record(),record_count=sum(len(x) for _,x in of),file_size_in_bytes=os.path.getsize(R+p))
    w=Work(t.refresh()); w.commit([f]); w.finish(); current('wh/t/metadata/v1.metadata.json')
every=np.arange(N,dtype=np.int64); twice=every.copy(); twice[N//2]=N//2-1
def want(whole,*rows): xs=[(N,N*i*N+N*(N-1)//2) for i in whole]+[(1,r) for r in rows]; return [sum(x[0] for x in xs),sum(x[1] for x in xs)]
snap=lambda: t.refresh().current_snapshot().snapshot_id
files(range(8)); s0=snap()
deletes('d0',[(0,every),(1,every),(2,every[:N//2])]); s1=snap()
deletes('d1',[(2,every[N//2:]),(3,every),(4,twice)]); left=4*N+N//2
Q='select count(*) c, sum(a) s from t'
bad=0
def check(name,got,right):
    global bad; ok=got==right; bad+=not ok; print('  ok  ' if ok else '  BAD ',name,'' if ok else f'{got}, not {right}',flush=True)
def ask(port,sql):
    LOG.clear(); t0=time.time(); b=urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f'http://127.0.0.1:{port}/v1/query',data=sql.encode()).read(); w=time.time()-t0
    return [int(v) for v in pa.ipc.open_stream(b).read_all().to_pylist()[0].values()],w
for k,b in enumerate(a.bins):
    print(os.path.basename(b)); s=socket.socket(); s.bind(('127.0.0.1',0)); port=s.getsockname()[1]; s.close()
    served=subprocess.Popen([os.path.abspath(b),'serve','--no-init','--listen',f'127.0.0.1:{port}','--folder','s3://wh','--queries','1'],env=ENV,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',port),.2).close(); break
            except OSError: time.sleep(.05)
        whole=[5,6,7]+list(range(8,8+k)); right=want(whole,left)
        for name in 'first','again','third':
            got,w=ask(port,Q); check(f'{name}: {w*1e3:.0f} ms, {sum(n for _,n in LOG)/1e6:.1f} MB',got,right)
        got,w=ask(port,'select count(*) c, 0 z from t'); check(f'count(*): {w*1e3:.0f} ms',got,[right[0],0])
        got,w=ask(port,f'select count(*) c, 0 z from t where a<{4*N}'); check(f'only files without rows: {w*1e3:.0f} ms',got,[0,0])
        check('before the deletes',ask(port,f'select count(*) c, sum(a) s from t for version as of {s0}')[0],want(range(8)))
        got=want([3,4,5,6,7]); half=sum(range(2*N+N//2,3*N)); check('with one of the delete files',ask(port,f'select count(*) c, sum(a) s from t for version as of {s1}')[0],[got[0]+N-N//2,got[1]+half])
        files([8+k]); got,w=ask(port,Q); check(f'after an append: {w*1e3:.0f} ms',got,want(whole+[8+k],left))
    finally: served.kill(); served.wait()
shutil.rmtree(ROOT); print(f'{bad} wrong'); sys.exit(bad>0)
