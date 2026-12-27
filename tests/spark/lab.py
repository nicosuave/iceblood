"""Spark, iceblood and DuckDB side by side, over tables in Iceberg's own REST catalog, or with LAB_CATALOG=postgres in a PostgreSQL database that
Spark and iceblood both use directly. For the other scripts here."""
import os,sys,subprocess,csv,io,json,re,glob,tempfile,time,atexit,socket,urllib.request,duckdb
HERE=os.path.dirname(os.path.abspath(__file__))
SPARK='4.1'; ICEBERG='1.12.0'
def jars():
    "The jars of the catalog and of Iceberg for Spark, fetched once with Maven."
    d=os.path.join(os.environ.get('ICEBLOOD_TESTS',os.path.join(tempfile.gettempdir(),'iceblood-tests')),'spark','jars'); done=os.path.join(d,'done')
    if not os.path.exists(done):
        os.makedirs(d,exist_ok=True)
        subprocess.run(['mvn','-q','-f',HERE+'/pom.xml','dependency:copy-dependencies',f'-DoutputDirectory={d}/catalog'],check=True)
        subprocess.run(['mvn','-q','dependency:copy',f'-Dartifact=org.apache.iceberg:iceberg-spark-runtime-{SPARK}_2.13:{ICEBERG}',f'-DoutputDirectory={d}'],check=True)
        open(done,'w').close()
    if not glob.glob(d+'/postgresql-*.jar'): subprocess.run(['mvn','-q','dependency:copy','-Dartifact=org.postgresql:postgresql:42.7.7',f'-DoutputDirectory={d}'],check=True)
    return d
def norm(v):
    if isinstance(v,float): return float(f'{v:.12g}')
    if isinstance(v,dict): return {k:norm(v[k]) for k in sorted(v)}
    if isinstance(v,list): return [norm(x) for x in v]
    return v
def cell(v):
    if v is None or v=='NULL': return None
    s=str(v)
    if s[:1] in '[{"' or re.fullmatch(r'-?\d+(\.\d+)?([eE][-+]?\d+)?|true|false|null',s):
        try: return json.dumps(norm(json.loads(s,parse_int=float)))
        except ValueError: pass
    return s
def rows(rs): return sorted((tuple(cell(v) for v in r) for r in rs),key=lambda r:[(x is None,x or '') for x in r])
class Lab:
    def __init__(s,bin,mode=os.environ.get('LAB_CATALOG','rest')):
        J=jars(); s.bin=bin; s.W=tempfile.mkdtemp(prefix='spark-'); s.bad=0; s.D=duckdb.connect(); s.D.execute("set timezone='UTC'")
        reach=s.postgres() if mode=='postgres' else s.rest(J)
        import logging; from pyspark.sql import SparkSession
        logging.getLogger('SQLQueryContextLogger').disabled=True
        c={'spark.jars':','.join(glob.glob(J+'/iceberg-spark-runtime*.jar')+glob.glob(J+'/postgresql-*.jar')),'spark.sql.extensions':'org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions','spark.sql.catalog.l':'org.apache.iceberg.spark.SparkCatalog',
           **{'spark.sql.catalog.l.'+k:v for k,v in reach.items()},'spark.sql.catalog.l.cache-enabled':'false','spark.sql.defaultCatalog':'l','spark.sql.shuffle.partitions':'2','spark.ui.enabled':'false','spark.sql.session.timeZone':'UTC',
           'spark.driver.bindAddress':'127.0.0.1','spark.driver.host':'127.0.0.1','spark.sql.legacy.allowNegativeScaleOfDecimal':'false','spark.log.level':'OFF','spark.sql.geospatial.enabled':'true','spark.ui.showConsoleProgress':'false'}
        b=SparkSession.builder.master('local[4]')
        for k,v in c.items(): b=b.config(k,v)
        s.S=b.getOrCreate(); s.S.sparkContext.setLogLevel('OFF'); s.ice('create schema if not exists d')
    def rest(s,J):
        with socket.socket() as k: k.bind(('127.0.0.1',0)); port=k.getsockname()[1]
        env={**os.environ,'CATALOG_WAREHOUSE':s.W,'CATALOG_URI':f'jdbc:sqlite:{s.W}/catalog.db','CATALOG_JDBC_SCHEMA__VERSION':'V1','CATALOG_REST_PORT':str(port)}
        s.log=open(s.W+'/catalog.log','w'); s.server=subprocess.Popen(['java','-cp',J+'/catalog/*','org.apache.iceberg.rest.RESTCatalogServer'],env=env,stdout=s.log,stderr=s.log); atexit.register(s.server.kill)
        s.uri=f'http://127.0.0.1:{port}'
        for _ in range(100):
            try: urllib.request.urlopen(s.uri+'/v1/config').read(); break
            except OSError: time.sleep(.2)
        else: sys.exit('the catalog did not start, see '+s.W)
        s.env={'ICEBERG_CATALOG_URI':s.uri}; return {'type':'rest','uri':s.uri}
    def postgres(s):
        sys.path.insert(0,HERE+'/../sql-catalog'); import pg
        s.server=None; s.db=pg.Postgres(); s.env={'ICEBERG_CATALOG_URI':s.db.uri(),'ICEBERG_CATALOG_NAME':'l','ICEBERG_CATALOG_WAREHOUSE':'file://'+s.W}
        return {'type':'jdbc','uri':f'jdbc:postgresql://localhost:{s.db.port}/postgres','jdbc.user':'lake','jdbc.password':pg.PASSWORD,'jdbc.schema-version':'V1','warehouse':'file://'+s.W}
    def ice(s,q,*args):
        r=subprocess.run([s.bin,*args,q],capture_output=True,text=True,env={**os.environ,**s.env})
        if r.returncode: raise RuntimeError(r.stderr.strip()[:700])
        return [l for l in csv.reader(io.StringIO(r.stdout)) if l and not l[0].startswith('time_us')][1:]
    def spark(s,q):
        try: return [tuple(r) for r in s.S.sql(q).collect()]
        except Exception as e: raise RuntimeError(re.sub(r'\s+',' ',str(e))[:700]) from None
    def duck(s,q): return s.D.execute(q).fetchall()
    def same(s,what,*answers):
        "Counts and shows a difference between named answers."
        k=[rows(a) for _,a in answers]
        for (n,_),x in zip(answers[1:],k[1:]):
            if x!=k[0]:
                s.bad+=1; print('DIFF',what,'\n  ',answers[0][0],len(k[0]),[r for r in k[0] if r not in x][:3],'\n  ',n,len(x),[r for r in x if r not in k[0]][:3],flush=True)
        return all(x==k[0] for x in k)
    def fail(s,what,e): s.bad+=1; print('FAIL',what,'\n  ',str(e)[:700],flush=True)
    def end(s,said):
        print(said,s.bad,'different'); s.S.stop(); s.server and s.server.kill()
        if s.bad: print('tables kept in',s.W); sys.exit(1)
        import shutil; shutil.rmtree(s.W)
