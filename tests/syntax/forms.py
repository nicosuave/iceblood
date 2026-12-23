# forms.py BINARY [REGEX]: runs every form of a query in forms.txt through iceblood and DuckDB, and prints those that iceblood refuses or answers differently.
import csv,io,os,re,subprocess,sys,tempfile,duckdb
from concurrent.futures import ThreadPoolExecutor
B=sys.argv[1]; only=sys.argv[2] if len(sys.argv)>2 else ''
D=os.path.join(tempfile.gettempdir(),'iceblood-syntax'); os.makedirs(D,exist_ok=True)
TABLES={
 't':"values (1,1,1,'a'),(2,1,3,'b'),(3,2,2,'A'),(4,2,null,null),(5,3,5,'ab') v(id,g,x,s)",
 'u':"values (1,10,1),(3,null,2),(6,2,9) v(id,y,g)",
 'p':"values ('a',timestamp '2024-01-01 00:00:00',1.5),('a',timestamp '2024-01-01 00:00:02',2.5),('b',timestamp '2024-01-01 00:00:01',9.0) v(sym,tm,price)",
 'q':"values ('a',timestamp '2024-01-01 00:00:01',1),('a',timestamp '2024-01-01 00:00:02',2),('b',timestamp '2024-01-01 00:00:00',3),('c',timestamp '2024-01-01 00:00:05',4) v(sym,tm,n)"}
def connect():
    c=duckdb.connect(); c.execute("set timezone='UTC'")
    for t,v in TABLES.items(): c.execute(f"create table {t} as select * from ({v.rsplit(' v(',1)[0]}) v({v.rsplit(' v(',1)[1]}")
    return c
con=connect()
for t in TABLES:
    os.makedirs(f'{D}/{t}',exist_ok=True)
    if not os.path.exists(f'{D}/{t}/metadata/version-hint.text'): subprocess.run([B,'--folder',D,f"create table {t} as select * from ({TABLES[t].rsplit(' v(',1)[0]}) v({TABLES[t].rsplit(' v(',1)[1]}"],check=True,capture_output=True)
group='';forms=[]
for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'forms.txt')).read().split('\n'):
    if l.startswith('## '): group=l[3:]
    elif l and l[0]!='#' and re.search(only,l): forms.append((group,l))
def ours(f):
    p=subprocess.run([B,'--folder',D,f[1]],capture_output=True,text=True,timeout=60)
    return (p.stderr.strip().split('\n') or ['?'])[0][:150] if p.returncode else list(csv.reader(io.StringIO(p.stdout)))[1:]
def shown(v): return 'NULL' if v is None else str(v).lower() if isinstance(v,bool) else str(v)
def loose(v):
    # Python writes values its own way, so only their letters and digits count.
    v=re.sub(r'''[\s'"\\]|days?,?|(?<=\d)\.0+(?!\d)|decimal|datetime''','',v.lower()); return v.replace('none','null').replace('=',':')
count={'same':0,'missing':0,'different':0,'only we':0}; last=''
with ThreadPoolExecutor(4) as ex: got=list(ex.map(ours,forms))
for (g,q),o in zip(forms,got):
    try: d=con.execute(q).fetchall()
    except Exception as e: d=str(e).split('\n')[0][:120]
    if isinstance(d,str): what='only we' if isinstance(o,list) else 'same'
    elif isinstance(o,str): what='missing'
    else: what='same' if g=='Statements' or [[loose(x) for x in r] for r in o]==[[loose(shown(x)) for x in r] for r in d] else 'different'
    count[what]+=1
    if what=='same': continue
    if g!=last: print('##',g); last=g
    print(f'{what:10} {q}\n           {o if isinstance(o,str) else str(o)[:200]}'+('' if what=='missing' else f'\n           {str(d)[:200]}'))
print(count)
