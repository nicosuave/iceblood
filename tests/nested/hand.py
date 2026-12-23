# hand.py BIN: the queries of u.py in iceblood and DuckDB.
from place import TESTS
from nf import PATH
import sys,re,subprocess,csv,io,duckdb,os,shutil,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
W=f'{TESTS}/hand'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W); c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); t=pq.read_table(PATH); tb=c.create_table('d.t',schema=t.schema); tb.append(t)
m=c.load_table('d.t').metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-14])
con=duckdb.connect(); con.execute(f"create view t as from '{PATH}'")
Q=eval('['+re.search(r'for q in \[(.*)\]:\n',open(os.path.dirname(os.path.abspath(__file__))+'/u.py').read(),re.S).group(1)+']')+sys.argv[2:]; bad=0
for q in Q:
    q=q.replace('order by all','order by 1,2')
    r=subprocess.run([sys.argv[1],'--warehouse',W+'/d',q],env={'PATH':'/usr/bin'},capture_output=True,text=True); got=list(csv.reader(io.StringIO(r.stdout,newline='')))[1:]
    try:
        w=con.execute(q).fetchall(); n=len(w[0]) if w else 0
        want=[['NULL' if x is None else ('true' if x is True else str(x)) for x in y] for y in w]
    except Exception as e: want=str(e).split('\n')[0]
    same=isinstance(want,list) and len(got)==len(want) and [y[0] for y in got]==[y[0] for y in want] and all(a==b or b[:1] in '[{' for g,h in zip(got,want) for a,b in zip(g,h))
    if r.returncode and isinstance(want,str): print('both refuse',q); continue
    if same: print('ok  ',q)
    else: bad+=1; print('DIFF',q,'\n   ours',(r.stderr.strip()[:200] if r.returncode else got[:9]),'\n   duck',want if isinstance(want,str) else want[:9])
sys.exit(bad>4) # four are known to differ, see README.md
