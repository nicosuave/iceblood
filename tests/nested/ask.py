# Compares the queries on stdin, one a line, with DuckDB: ask.py BIN < lists.sql. A line that starts with ! only prints the answer.
from place import TESTS
import sys,subprocess,csv,io,duckdb,concurrent.futures as cf
c=duckdb.connect(); c.execute("set timezone='UTC'"); c.execute("set threads=1")
def ask(q):
    try: r=subprocess.run([sys.argv[1],*sys.argv[2:],'--warehouse',f'{TESTS}/wh',q.lstrip('!')],env={},capture_output=True,text=True,timeout=60)
    except subprocess.TimeoutExpired: return q,'TIMEOUT',None
    if r.returncode: return q,'ERR '+r.stderr.strip()[:600],None
    t=list(csv.reader(io.StringIO(r.stdout,newline=''))); return q,t[1:],t[0]
bad=n=0
with cf.ThreadPoolExecutor(4) as ex:
    for q,g,h in ex.map(ask,[l.strip() for l in sys.stdin if l.strip()]):
        n+=1
        if q[0]=='!': print(q,'\n   ',h,g); continue
        try:
            d=c.execute(q); wh=[x[0] for x in d.description]
            d.fetchall()
            w=[['NULL' if x is None else x for x in y] for y in c.execute(f'select columns(*)::varchar from ({q})').fetchall()]
        except Exception as e: w='ERR '+str(e)[:200].split('\n')[0]; wh=None
        if isinstance(g,str) and isinstance(w,str) and g[:3]=='ERR'==w[:3]: print('both err',q,'\n    ',g.split('\n')[0],'\n    ',w); continue
        a,b=g,w
        if 'order by' not in q.lower() and isinstance(g,list) and isinstance(w,list): a,b=sorted(g),sorted(w)
        if a!=b: bad+=1; print('DIFF',q,'\n    ',g if isinstance(g,str) else g[:12],'\n    ',w if isinstance(w,str) else w[:12])
        elif len(sys.argv)>9: print('ok',q)
print(n,bad,'different')
sys.exit(bad>13) # 13 lines of lists.sql are known to differ, see README.md
