"""run.py BIN [MODE LIFE TLIFE SLOW]: reads a table through restcat.py in many of its modes, or in one, and compares with DuckDB."""
import sys,os,re,json,socket,subprocess,time,glob,duckdb
from concurrent.futures import ThreadPoolExecutor
from place import DATA,TESTS
BIN=sys.argv[1]; HERE=os.path.dirname(os.path.abspath(__file__))
if not os.path.isdir(DATA+'wh/lineitem'): subprocess.run([sys.executable,HERE+'/../remote/lakemk.py','tpch:0.1','wh','200000'],check=True)
Q='select count(*), sum(l_orderkey), sum(l_quantity), max(l_comment) from lake.d.lineitem'
WANT=','.join(map(str,duckdb.sql(Q.replace('lake.d.lineitem',f"read_parquet('{DATA}wh/lineitem/data/*.parquet')")).fetchall()[0]))
# Each kind of credentials, each way to send answers and to hand out keys. Then keys (LIFE) and tokens (TLIFE) that run out while a query reads slowly.
MODES=[(m,0,0,0) for m in ('vended','tablecfg','oauth+vended','token+vended','sigv4+vended','oauth+vended+prefix','oauth+vended+expire',
 'vended+chunked','vended+gzip','vended+close','oauth+vended+chunked+gzip+prefix','sigv4+tablecfg+chunked+prefix')]+[
 ('oauth+vended',8,0,4),('oauth+vended+endpoint',8,0,4),('oauth+tablecfg',8,8,4),('oauth+vended+silent',8,0,4)]
KNOWN={'oauth+vended+silent'} # fails today: keys that end without notice aren't renewed. See README.md
if len(sys.argv)>2: MODES=[(sys.argv[2],*map(float,(sys.argv[3:]+['0']*3)[:3]))]
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
def one(m):
    mode,life,tlife,slow=m; p=port(); on=mode.split('+'); log=open(f'{TESTS}/restcat.{p}.log','w+')
    srv=subprocess.Popen([sys.executable,HERE+'/restcat.py',str(p),mode],env=os.environ|dict(LIFE=str(life),TLIFE=str(tlife),SLOW=str(slow)),stdout=log,stderr=log)
    env=dict(PATH='/usr/bin',AWS_EC2_METADATA_DISABLED='true',ICEBERG_CATALOG_URI=f'http://127.0.0.1:{p}/cat',ICEBERG_CATALOG_WAREHOUSE='my wh/1')
    if 'oauth' in on: env|=dict(ICEBERG_CATALOG_CREDENTIAL='me@x:p&w=1:2',ICEBERG_CATALOG_SCOPE='PRINCIPAL_ROLE:ALL')
    if 'token' in on: env|=dict(ICEBERG_CATALOG_TOKEN='tok123')
    if 'sigv4' in on: env|=dict(ICEBERG_CATALOG_AWS_SERVICE='glue',AWS_ACCESS_KEY_ID='AKIACATALOG',AWS_SECRET_ACCESS_KEY='catsecret',AWS_REGION='us-east-1')
    try:
        for _ in range(100):
            try: socket.create_connection(('127.0.0.1',p)).close(); break
            except OSError: time.sleep(.1)
        t=time.time(); r=subprocess.run([BIN,Q],env=env,capture_output=True,text=True,timeout=120); t=time.time()-t
    finally: srv.kill(); srv.wait()
    log.seek(0); l=log.read(); f=f'{TESTS}/restcat.{p}'; n=json.load(open(f)) if os.path.exists(f) else {}; ok=WANT in r.stdout and 'BADSIG' not in l
    return ok,f'{"ok  " if ok else "FAIL"} {mode} life={life} {tlife} slow={slow}: {t:.1f}s {n}'+('' if ok else '\n     '+(r.stdout+r.stderr)[:400]+'\n     '+'\n     '.join(re.findall(r'(?:ERR|BADSIG).*',l)[:3]))
bad=0
with ThreadPoolExecutor(4) as ex:
    for ok,line in ex.map(one,MODES): bad+=not ok and not(len(MODES)>1 and set(line.split()[1:2])&KNOWN); print(line,flush=True)
print(len(MODES),'modes',bad,'wrong'); sys.exit(bool(bad))
