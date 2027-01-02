"""How often a query waits for the store before it has read its first data, with a small store of its own that logs requests.

usage: trips.py ICEBLOOD
Needs pyiceberg. Checks answers too, also where the store refuses to list, where the newest manifest list isn't the
table's, where a table has more manifests than are read on a guess, and from a server while tables change."""
import os,shutil,socket,subprocess,sys,tempfile,threading,time,urllib.parse,urllib.request
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from xml.sax.saxutils import escape
BIN=os.path.abspath(sys.argv[1]); ROOT=tempfile.mkdtemp(prefix='iceblood-trips-'); os.environ['ICEBLOOD_TESTS']=ROOT
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','nested'))
from fx import DataFile,DataFileContent,FileFormat,R,Record,Work,mk,pa,pin
import pyarrow.parquet as pq
DELAY=.15; LOG=[]; LISTS=True
class Together:
    """Holds the column requests of `tables` until each table has sent one. Whether they are sent together then doesn't depend on
    how fast the machine is. If they aren't, the first one held gives up after a while."""
    def __init__(self,tables): self.tables=tables; self.came=set(); self.all=threading.Event(); self.late=False
    def hold(self,path,start,size):
        for t in self.tables:
            # The footer is at the end, the first column in the first half.
            if f'/{t}/data/' in path and start<size//2:
                self.came.add(t)
                if len(self.came)==len(self.tables): self.all.set()
                if not self.all.wait(20): self.late=True; self.all.set()
TOGETHER=None
class Store(BaseHTTPRequestHandler):
    protocol_version='HTTP/1.1'
    def log_message(self,*a): pass
    def answer(self,code,body,more={}):
        time.sleep(DELAY); self.send_response(code)
        for k,v in {'Content-Length':len(body),'ETag':'"1"',**more}.items(): self.send_header(k,str(v))
        self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        LOG.append((time.monotonic(),self.path)); u=urllib.parse.urlparse(self.path); q=urllib.parse.parse_qs(u.query)
        if 'list-type' in q:
            if not LISTS: return self.answer(403,b'<Error><Code>AccessDenied</Code></Error>')
            d=u.path.strip('/'); p=q['prefix'][0]; out=''
            for n in sorted(os.listdir(f'{R}{d}/{p}')) if os.path.isdir(f'{R}{d}/{p}') else []:
                s=os.stat(f'{R}{d}/{p}{n}'); when=time.strftime('%Y-%m-%dT%H:%M:%S.000Z',time.gmtime(s.st_mtime))
                out+=f'<Contents><Key>{escape(p+n)}</Key><LastModified>{when}</LastModified><ETag>"{s.st_mtime_ns}"</ETag><Size>{s.st_size}</Size></Contents>'
            return self.answer(200,f'<ListBucketResult>{out}</ListBucketResult>'.encode())
        f=R+urllib.parse.unquote(u.path).strip('/')
        if not os.path.isfile(f): return self.answer(404,b'')
        s=os.stat(f); n=s.st_size; r=self.headers.get('Range'); tag={'ETag':f'"{s.st_mtime_ns}"'}
        if not r: return self.answer(200,open(f,'rb').read(),tag)
        a,z=r[6:].split('-'); a,z=(n-int(z),n-1) if a=='' else (int(a),min(int(z or n),n-1)); a=max(a,0)
        if TOGETHER: TOGETHER.hold(u.path,a,n)
        with open(f,'rb') as h: h.seek(a); b=h.read(z+1-a)
        self.answer(206,b,{'Content-Range':f'bytes {a}-{z}/{n}',**tag})
class Server(ThreadingHTTPServer): request_queue_size=256; handle_error=lambda *a: None
srv=Server(('127.0.0.1',0),Store); srv.daemon_threads=True; threading.Thread(target=srv.serve_forever,daemon=True).start()
ENV={'PATH':os.environ['PATH'],'HOME':ROOT,'AWS_ENDPOINT_URL':f'http://127.0.0.1:{srv.server_port}','AWS_ACCESS_KEY_ID':'x','AWS_SECRET_ACCESS_KEY':'y','AWS_REGION':'us-east-1'}
def waves():
    # Requests that go out together are one wait.
    waits=[]; last=0
    for t,p in sorted(LOG):
        if t-last>DELAY*.98: waits.append([]); last=t
        waits[-1].append(p)
    return waits
def run(sql,*more,folder='s3://wh'):
    LOG.clear(); r=subprocess.run([BIN,'--folder',folder,*more,sql],capture_output=True,text=True,env=ENV)
    if r.returncode: raise SystemExit(f'FAILED {sql}\n{r.stderr}')
    waits=waves()
    before=next(i for i,w in enumerate(waits) if any('/data/' in p for p in w))
    return [l for l in r.stdout.split('\n') if l and not l.startswith('time_us')][1:],before,[p for w in waits for p in w]
def run_all(sql,folder='s3://wh'):
    r=subprocess.run([BIN,'--folder',folder,sql],capture_output=True,text=True,env=ENV)
    if r.returncode: raise SystemExit(f'FAILED {sql}\n{r.stderr}')
    return [l for l in r.stdout.split('\n') if l and l[0].isdigit()]
bad=0
def check(name,got,want):
    global bad; ok=got==want; bad+=not ok; print('ok  ' if ok else 'BAD ',name,got if ok else f'{got}, not {want}',flush=True)
def table(name,commits,rows=1000):
    t=mk(name,pa.table({'a':pa.array([0],pa.int64()),'b':['']}).slice(0,0))
    for k in range(commits): t.append(pa.table({'a':pa.array(range(k*rows,(k+1)*rows),pa.int64()),'b':[f'x{i}' for i in range(rows)]}))
    pin(t)
    # Stores tell times in seconds, and these commits took less.
    for i,s in enumerate(t.metadata.snapshots): os.utime(R+s.manifest_list[5:],(time.time()-1000+i,)*2)
    return t
def total(n): return [f'{n*(n-1)//2},{n}']
Q="select sum(a),count(b) from {} where b<>'q'"
table('one',1); table('few',5); table('many',60)
# On a busy machine 60 requests take over 0.15 s to arrive.
for n,rows,waits,DELAY in ('one',1000,1,.15),('few',5000,1,.15),('many',60000,3,.5):
    a,w,_=run(Q.format(n)); check(f'{n}: answer',a,total(rows)); check(f'{n}: waits before data',w,waits)
DELAY=.15
a,w,p=run(f"select (select count(b) from one where b<>'q'),(select count(b) from few where b<>'q')"); check('two tables: answer',a,['1000,5000']); check('two tables: waits before data',w,1)
_,_,p=run(Q.format('few'),'--repeat','3'); check('listed once in three runs',sum('list-type' in x for x in p),2)
# The data cache is too small for either table's file, so a second probe must fetch its own, but even speculative read-ahead must
# leave the reused build alone, whose few rows fit. Without the join cache, and without any cache, the build is read again.
def join_reads():
    def texts(name, rows):
        t = mk(name, pa.table({'a': pa.array([0], pa.int64()), 'b': ['']}).slice(0, 0))
        # Texts that don't compress, and a few that the filter takes.
        t.append(pa.table({'a': pa.array(range(rows), pa.int64()), 'b': ['few' if i % 1000 == 7 else os.urandom(24).hex() for i in range(rows)]})); pin(t)
    texts("dim", 200000); texts("fact", 200000)
    first = "select sum(o.a),max(o.b),count(c.b) from fact o join dim c on o.a % 200000 = c.a where c.b = 'few' and o.a >= 0"
    both = first + "; " + first.replace(">= 0", ">= 1000")
    def reads(sql, memory, *opts):
        rows, _, paths = run(sql, "--cache-memory", memory, *opts)
        return rows, sum("/dim/data/" in p for p in paths), sum("/fact/data/" in p for p in paths)
    _, builds, probes = reads(first, "2")
    rows, warm, again = reads(both, "2")
    reference, cold, _ = reads(both, "2", "--without", "join-cache")
    _, one, _ = reads(first, "0")
    bare, two, _ = reads(both, "0")
    check("cached join answers", rows, reference); check("join answers without caches", bare, reference)
    check("remote build was read once", builds > 0 and warm == builds and cold > warm or (builds, warm, cold), True)
    check("second probe read its own files", again > probes or (again, probes), True)
    check("without a cache the build is read again", two > one or (one, two), True)
join_reads()
# Concurrent scans of large tables: after the footers, column requests of every table are sent before any of them is answered.
import numpy as np
want=[]
for i in range(3):
    t=mk(f'side{i}',pa.table({'a':pa.array([0],pa.int64()),'b':pa.array([0],pa.int64())}).slice(0,0)); x=np.random.default_rng(i).integers(0,1<<40,(2,3000000)); t.append(pa.table({'a':x[0],'b':x[1]})); pin(t); want.append(f'{x[0][x[1]%7!=i].sum()},{(x[1]%7!=i).sum()}')
TOGETHER=Together([f'side{i}' for i in range(3)]); a,w,_=run(' union all '.join(f'(select sum(a),count(b) from side{i} where b%7<>{i})' for i in range(3))); check('three scans: answer',sorted(a),sorted(want)); check('three scans: columns requested together',len(TOGETHER.came)==3 and not TOGETHER.late,True); TOGETHER=None
# Deletion vectors come with the footers of their files, and both during the scan before, also where the filter leaves out manifests.
make="create table s (d date); insert into s values (date '2026-01-05'), (date '2026-01-06'); create table v (d date, a bigint, b varchar) partitioned by (d) with ('format-version'='3');"
make+=''.join(f"insert into v select date '2026-01-0{k}', i, 'x' || i from range(1000) r(i);" for k in range(1,8))+"delete from v where a % 10 = 3;"
run_all(make,R+'made'); subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),'to_store.py'),R+'made',R+'wv','s3://wv'],check=True)
left=[i for i in range(1000) if i%10!=3]
LISTS=False; a,_,_=run("select sum(a),count(b) from v where d >= date '2026-01-03'",folder='s3://wv'); w=waves(); check('deletion vectors: answer',a,[f'{sum(left)*5},{len(left)*5}']); check('deletion vectors: waits from the first of them on',len(w)-next(i for i,x in enumerate(w) if any('.puffin' in p for p in x)),1)
a,w,_=run("select sum(a),count(b) from v join s on v.d = s.d where v.d >= date '2026-01-03'",folder='s3://wv'); check('deletion vectors of a second scan: answer',a,[f'{sum(left)*2},{len(left)*2}']); check('deletion vectors of a second scan: waits for data',len(waves())-w,1); LISTS=True
# The delete files of all tables of a UNION ALL come in one wait, with the footers of the data files, which hold these small files' columns too.
def with_position_deletes(name):
    """Four files of 1,000 rows and, for each, a position delete file for every tenth row. No bounds name the data file, so the deletes are read by a scan."""
    t=table(name,4); paths=sorted(x.file.file_path for x in t.scan().plan_files()); made=[]
    schema=pa.schema([pa.field('file_path',pa.string(),False,{b'PARQUET:field_id':b'2147483546'}),pa.field('pos',pa.int64(),False,{b'PARQUET:field_id':b'2147483545'})])
    for i,f in enumerate(paths):
        d=f'wh/{name}/data/gone{i}.parquet'; pq.write_table(pa.table([pa.array([f]*100),pa.array(range(3,1000,10),pa.int64())],schema=schema),R+d)
        made.append(DataFile.from_args(content=DataFileContent.POSITION_DELETES,file_path='s3://'+d,file_format=FileFormat.PARQUET,partition=Record(),record_count=100,file_size_in_bytes=os.path.getsize(R+d)))
    w=Work(t.refresh()); w.commit(made); w.finish()
for i in range(3): with_position_deletes(f'pos{i}')
make=''.join(f"create table vec{i} (a bigint, b varchar) with ('format-version'='3'); insert into vec{i} select i, 'x' || i from range(4000) r(i); delete from vec{i} where a % 10 = 3;" for i in range(3))
run_all(make,R+'made3'); subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),'to_store.py'),R+'made3',R+'w3','s3://w3'],check=True)
rest=[i for i in range(1000,4000) if i%10!=3]; LISTS=False
for n,folder,first in ('pos','s3://wh','/gone'),('vec','s3://w3','.puffin'):
    a,_,_=run(' union all '.join(f"(select sum(a),count(b) from {n}{i} where a>=1000)" for i in range(3)),folder=folder); w=waves()
    check(f'deletes of three tables, {n}: answer',a,[f'{sum(rest)},{len(rest)}']*3); check(f'deletes of three tables, {n}: waits from the first of them on',len(w)-next(i for i,x in enumerate(w) if any(first in p for p in x)),1)
# Position deletes come during the scan before, as deletion vectors do.
run_all("create table few_days (a bigint); insert into few_days values (1001), (1002), (1003);",R+'made4'); subprocess.run([sys.executable,os.path.join(os.path.dirname(os.path.abspath(__file__)),'to_store.py'),R+'made4',R+'w4','s3://w4'],check=True); shutil.copytree(R+'w4/few_days',R+'wh/few_days')
a,w,_=run('select sum(p.a),count(p.b) from pos0 p join few_days s on p.a=s.a'); check('position deletes of a second scan: answer',a,['2003,2']); check('position deletes of a second scan: waits for data',len(waves())-w,1)
# What a later scan needs first comes with the deletes of the first ones, not after them.
for n,folder in ('pos','s3://wh'),('vec','s3://w3'):
    a,_,_=run(f"select u.a,(select count(b) from {n}0 where a>=1000) m,(select count(t.b) from {n}2 t where t.a=u.a) n from {n}1 u where u.a>=1000 and u.a<1003",folder=folder); w=waves()
    at=[{t for x in ps for t in range(3) if f'/{n}{t}/data/' in x} for ps in w]
    check(f'a later scan of {n}: answer',sorted(a),['1000,2700,1','1001,2700,1','1002,2700,1']); check(f'a later scan of {n}: files of all three in the first wait for data',next(x for x in at if x),{0,1,2})
# Two scans of one table read its deletes and data files once. Which worker asks first differs, so with 16 of them and three times.
for n,folder in ('pos','s3://wh'),('vec','s3://w3'):
    again=[]
    for _ in range(3): _,_,p=run(f"select (select count(b) from {n}0 where a>=1000) m,(select sum(a) from {n}0 where b>'x100') n,(select count(b) from {n}1 where a>=2000) k",'--workers','16',folder=folder); again+=[x for x in set(p) if '/data/' in x and p.count(x)>1]
    check(f'two scans of {n}: files read again',again,[])
LISTS=True
# A file too long for the read of its end, whose start is asked for along with it, and one too long for both.
os.makedirs(R+'wh/half')
for n,rows,waits in ('h',60000,1),('long',200000,2):
    f=R+f'wh/half/{n}.parquet'; pq.write_table(pa.table({c:pa.array([(i*7919+k)%1000003 for i in range(rows)],pa.int32()) for k,c in enumerate('abcd')}),f,compression='none',use_dictionary=False)
    LOG.clear(); a=run_all(f"select sum(a),count(d) from read_parquet('s3://wh/half/{n}.parquet')"); check(f'a file of {os.path.getsize(f)} bytes: answer',a,[f'{sum(i*7919%1000003 for i in range(rows))},{rows}']); check(f'a file of {os.path.getsize(f)} bytes: waits',len(waves()),waits)
# Views of plain files, and a view of those, whose files are looked for together. Making each takes a wait too.
os.makedirs(R+'wh/plain')
for i in range(4): pq.write_table(pa.table({'a':pa.array(range(i*1000,(i+1)*1000),pa.int64())}),R+f'wh/plain/p{i}.parquet')
make=''.join(f"create {{0}} view v{i} as select * from read_parquet('s3://wh/plain/p{i}.parquet');" for i in range(4)); every=' union all '.join(f'select a from v{i}' for i in range(4))
both=f'create {{0}} view v as {every};'; ask_views='select sum(a),count(a) from v'
LOG.clear(); temp=(make+both).format('temp'); run_all(temp); made=len(waves())
LOG.clear(); a=run_all(temp+ask_views); check('views: answer',a,total(4000)); check('views: waits',len(waves())-made,1)
# The same kept in the folder: each depth is first looked for as tables, then as views in two waits, and the files come last.
run_all((make+both).format(''),R+'wh'); LOG.clear(); a=run_all(ask_views); check('kept views: answer',a,total(4000)); check('kept views: waits',len(waves()),7)
# Tables named by their metadata files, which making the views reads. The query then has a manifest list, with the listing of a small table's data
# directory beside it, and manifests, with the footers beside them. With many files the footers come after, and where nothing may be listed too.
def named(n): return f"create temp view n_{n} as select * from iceberg_scan('s3://wh/{n}/metadata/v1.metadata.json');"
for n,rows,waits,DELAY in ('one',1000,2,.15),('few',5000,2,.15),('many',60000,3,.5):
    a,w,p=run(named(n)+Q.format('n_'+n)); check(f'{n} by its metadata file: answer',a[-1:],total(rows)); check(f'{n} by its metadata file: waits before data',w,waits); check(f'{n} by its metadata file: nothing read twice',[x for x in set(p) if '/data/' not in x and 'v1.metadata' not in x and p.count(x)>1],[])
DELAY=.15; a,w,_=run(named('one')+named('few')+"select (select count(b) from n_one where b<>'q'),(select count(b) from n_few where b<>'q')"); check('two by their metadata files: answer',a[-1:],['1000,5000']); check('two by their metadata files: waits before data',w,3)
LISTS=False; a,w,_=run(named('few')+Q.format('n_few')); check('by its metadata file without listing: answer',a[-1:],total(5000)); check('by its metadata file without listing: waits before data',w,3); LISTS=True
# Speculative execution: with cached metadata, validation runs concurrently with the scan.
def ask(port,sql):
    LOG.clear(); b=urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f'http://127.0.0.1:{port}/v1/query',data=sql.encode()).read()
    return [f'{x},{y}' for r in pa.ipc.open_stream(b).read_all().to_pylist() for x,y in [r.values()]],waves()
s=socket.socket(); s.bind(('127.0.0.1',0)); port=s.getsockname()[1]; s.close()
served=subprocess.Popen([BIN,'serve','--no-init','--listen',f'127.0.0.1:{port}','--folder','s3://wh','--queries','1','--allow-paths'],env=ENV,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
try:
    for _ in range(100):
        try: socket.create_connection(('127.0.0.1',port),.2).close(); break
        except OSError: time.sleep(.05)
    t=table('kept',2); m=R+'wh/kept/metadata/'; q=Q.format('kept'); more=pa.table({'a':pa.array([1],pa.int64()),'b':['y']})
    ask(port,q); a,w=ask(port,q); check('opened again: answer',a,total(2000)); check('opened again: waits',len(w),1)
    # At a version, as often: the store is asked beside the query too. One committed since the metadata was read is found.
    at=lambda s: f"select sum(a),count(b) from kept at (version => {s}) where b<>'q'"; first=t.metadata.snapshots[-1].snapshot_id
    ask(port,at(first)); a,w=ask(port,at(first)); check('at a version, again: answer',a,total(2000)); check('at a version, again: waits',len(w),1)
    # The hint names another version.
    t.append(more); shutil.copy(R+t.metadata_location[5:],m+'v2.metadata.json'); open(m+'version-hint.text','w').write('2')
    a,_=ask(port,at(t.metadata.snapshots[-1].snapshot_id)); check('at a version committed since: answer',a,['1999001,2001'])
    a,_=ask(port,at(first)); check('at an older version, after a commit: answer',a,total(2000))
    a,_=ask(port,q); check('a new version: answer',a,['1999001,2001']); a,w=ask(port,q); check('a new version, again: waits',len(w),1)
    # The same name for another version, which writers shouldn't do.
    t.append(more); shutil.copy(R+t.metadata_location[5:],m+'v2.metadata.json'); a,_=ask(port,q); check('a version written over: answer',a,['1999002,2002'])
    # No hint, so the newest of the directory.
    for n in 'v1.metadata.json','v2.metadata.json','version-hint.text': os.remove(m+n)
    a,_=ask(port,q); check('no hint: answer',a,['1999002,2002']); a,w=ask(port,q); check('no hint, again: answer',a,['1999002,2002']); check('no hint, again: waits',len(w),1)
    t.append(more); a,_=ask(port,q); check('no hint, a new version: answer',a,['1999003,2003'])
    # A metadata file named by the query, and another one written over it.
    t=table('exact',1); n=R+'wh/exact/metadata/v1.metadata.json'; q=Q.format("iceberg_scan('s3://wh/exact/metadata/v1.metadata.json')"); ask(port,q); a,w=ask(port,q); check('named again: answer',a,total(1000)); check('named again: waits',len(w),1)
    t.append(more); shutil.copy(R+t.metadata_location[5:],n); a,_=ask(port,q); check('a named file written over: answer',a,['499501,1001'])
    # Cached metadata, uncached data: validation and the data read share one round trip.
    LISTS=False; t=table('wide',1,600000); ask(port,'select count(b),1 from wide'); a,w=ask(port,'select sum(length(b)),1 from wide'); check('opened, not read: answer',a,[f'{sum(len(f"x{i}") for i in range(600000))},1']); check('opened, not read: waits',len(w),1); LISTS=True
    # Parquet file overwritten in place.
    f="read_parquet('s3://wh/plain/p0.parquet')"; q=f'select sum(a),count(*) from {f}'; a,_=ask(port,q); check('a file: answer',a,total(1000)); a,w=ask(port,q); check('a file, again: answer',a,total(1000)); check('a file, again: waits',len(w),1)
    pq.write_table(pa.table({'a':pa.array([7]*1000,pa.int64())}),R+'wh/plain/p0.parquet'); a,_=ask(port,q); check('a file written over: answer',a,['7000,1000'])
    # Read-after-write: every query must see the commit before it, including after failed speculation.
    t=table('busy',1,10); old=[]
    for k in range(30):
        t.append(more); shutil.copy(R+t.metadata_location[5:],R+f'wh/busy/metadata/v{k+2}.metadata.json'); open(R+'wh/busy/metadata/version-hint.text','w').write(str(k+2))
        for _ in range(1+k%3): old+=[a for a in ask(port,'select count(a),1 from busy')[0] if a!=f'{11+k},1']
    check('thirty commits: old answers',old,[])
finally: served.kill(); served.wait()
# Files that aren't the table's are read early for nothing.
d=R+'wh/few/data/'; one=[n for n in os.listdir(d) if n.endswith('.parquet')][0]
shutil.copy(d+one,d+'left-over.parquet'); open(d+'broken.parquet','wb').write(b'PAR1'+bytes(range(256))*9+b'PAR1'); open(d+'empty.parquet','wb').close()
a,w,p=run(Q.format('few')); check('files of nobody: answer',a,total(5000)); check('files of nobody: waits before data',w,1); check('files of nobody: read once at most',max(p.count(x) for x in p if 'left-over' in x or 'broken' in x),1)
for n in 'left-over','broken','empty': os.remove(f'{d}{n}.parquet')
# A commit that lost, or that isn't the table's yet, left a newer list.
d=R+'wh/few/metadata/'; snaps=sorted((os.path.getmtime(d+n),n) for n in os.listdir(d) if n.startswith('snap-')); shutil.copy(d+snaps[0][1],d+'snap-1-0-00000000-0000-4000-8000-000000000000.avro')
os.utime(d+'snap-1-0-00000000-0000-4000-8000-000000000000.avro',(time.time()+60,)*2)
a,w,_=run(Q.format('few')); check('a wrong newest list: answer',a,total(5000)); check('a wrong newest list: waits before data',w,1)
LISTS=False
for n,rows,waits in ('one',1000,3),('few',5000,4): a,w,_=run(Q.format(n)); check(f'{n} without listing: answer',a,total(rows)); check(f'{n} without listing: waits before data',w,waits)
# Metadata has these counts: the footers of the files aren't read, and for a whole table no manifest either.
for q,n in ('count(*) from few',0),('count(*) from few where a>=0',5),('count(a) from few',5):
    LOG.clear(); a=run_all('select '+q); check(f'{q}: answer',a,['5000']); paths=[p.split('?')[0] for w in waves() for p in w]
    check(f'{q}: data files read',sum('/data/' in p for p in paths),0); check(f'{q}: manifests read',sum(p.endswith('.avro') and 'snap-' not in p for p in paths),n)
shutil.rmtree(ROOT); sys.exit(bad>0)
