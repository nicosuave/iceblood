# Bytes read from a shredded variant column over the simulated S3 server, beside DuckDB's over the same files:
# bytes.py BIN S3SIM [ROWS] [EVERY]. One row in EVERY (10, or 0 for none) has a field that isn't shredded. Needs duckdb-core-ext-httpfs from PyPI. The answers are compared too.
import sys,os,shutil,tempfile,subprocess,csv,io,json,time,glob,site,urllib.request,duckdb
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from tab import table
B,SIM=sys.argv[1:3]; N=int(sys.argv[3]) if len(sys.argv)>3 else 1500000; EVERY=int(sys.argv[4]) if len(sys.argv)>4 else 10; P=9137
W=tempfile.mkdtemp(prefix='bytes'); os.makedirs(W+'/lake'); c=duckdb.connect()
SHAPE='STRUCT(kind VARCHAR, "user" BIGINT, "at" TIMESTAMP, price DECIMAL(9,2), url VARCHAR, geo STRUCT(city VARCHAR, lat DOUBLE, lon DOUBLE), body VARCHAR)'
files=[]
for f in range(2):
    p=f'{W}/f{f}.parquet'; n=N//2
    e="""'kind':['view','click','buy','error'][1+(hash(i)%4)::int],'user':(hash(i+7)%50000)::bigint,'at':timestamp '2026-01-01'+to_seconds(i),
      'price':((hash(i+1)%100000)/100)::decimal(9,2),'url':'https://example.com/'||md5((hash(i)%100000)::varchar),
      'geo':{'city':'c'||(hash(i+2)%500),'lat':(hash(i+3)%180)::double/7,'lon':(hash(i+4)%360)::double/7},'body':md5(i::varchar)||md5((i+1)::varchar)"""
    more=",'extra':{'k':i%7,'note':md5((i+2)::varchar)}"
    c.execute(f"copy (select i id, case when {f'i%{EVERY}=0' if EVERY else 'false'} then {{{e}{more}}}::variant else {{{e}}}::variant end v from range({f*n},{(f+1)*n}) r(i)) to '{p}' (format parquet, compression zstd, row_group_size 122880, shredding {{'v':'{SHAPE}'}})"); files.append(p)
table(W+'/lake/t',[{'id':1,'name':'id','type':'long','required':False},{'id':2,'name':'v','type':'variant','required':False}],files,at='s3://lake/t')
os.makedirs(W+'/lake/raw'); [shutil.copy(x,W+'/lake/raw/') for x in files]
Q=['''select count(*) from t where v.kind = 'buy' ''','select sum(v.price::decimal(9,2)) from t','select v.geo.city::varchar c, count(*) from t group by 1 order by 1 limit 5',
"select count(*), sum(v.price::decimal(9,2)) from t where v.at::timestamp between timestamp '2026-01-03 00:00:00' and timestamp '2026-01-03 06:00:00'",
"select id, v.url::varchar from t where v.at::timestamp = timestamp '2026-01-05 01:02:03'",'select sum(v.extra.k::bigint) from t','select v."user"::bigint, count(*) n from t group by 1 order by n desc, 1 limit 5','select max(length(v::varchar)) from t']
print(f'{sum(os.path.getsize(x) for x in files)/1e6:.0f} MB in {len(files)} files'); sim=subprocess.Popen([SIM,'--port',str(P),W],stdout=subprocess.DEVNULL); time.sleep(1)
def sim_(m,x): return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f'http://127.0.0.1:{P}/_sim/{x}',method=m)).read()
env={k:v for k,v in os.environ.items() if 'proxy' not in k.lower()}|{'AWS_ACCESS_KEY_ID':'k','AWS_SECRET_ACCESS_KEY':'s','AWS_REGION':'us-east-1','AWS_ENDPOINT_URL':f'http://127.0.0.1:{P}'}
D=f'''import duckdb,sys,glob
c=duckdb.connect(config={{'extension_directory':[d for s in {site.getsitepackages()!r} for d in glob.glob(s+'/.duckdb_extensions')][0]}})
c.sql("set enable_progress_bar=false"); c.sql("load httpfs"); c.sql("create secret (type s3, key_id 'k', secret 's', endpoint '127.0.0.1:{P}', url_style 'path', use_ssl false, region 'us-east-1')")
c.sql("create view t as from 's3://lake/raw/*.parquet'")
print([tuple('NULL' if v is None else str(v) for v in r) for r in c.sql(sys.argv[1]).fetchall()])'''
bad=0
try:
    for q in Q:
        out=[]; got=[]
        for who in (0,1):
            sim_('POST','reset'); t=time.time()
            p=subprocess.run([B,'--warehouse','s3://lake','--file','/dev/stdin'],input=q+';',env=env,capture_output=True,text=True) if who==0 else subprocess.run([sys.executable,'-I','-c',D,q],env=env,capture_output=True,text=True)
            s=json.loads(sim_('GET','stats')); got.append([tuple(x) for x in list(csv.reader(io.StringIO(p.stdout)))[1:]] if who==0 else eval(p.stdout or '[]')); out.append(s['bytes']/1e6)
            if p.returncode: print(p.stderr[-600:])
        same=got[0]==got[1]; bad+=not same
        print(f'{out[0]:9.2f} MB  DuckDB {out[1]:9.2f} MB  {"same" if same else "DIFF"}  {q[:110]}'); 
        if not same: print('  ',str(got[0])[:200],'\n  ',str(got[1])[:200])
finally: sim.terminate(); shutil.rmtree(W)
sys.exit(bad>0)
