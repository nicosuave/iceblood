"""Times grouped list() and string_agg against DuckDB: grouped_speed.py BIN.. [--memory MB..] [--only NAME..] [--runs N]

Makes a Parquet file like store_sales of TPC-DS at SF10: 28.8 million rows, 12 to a ticket and in its order, with random items, customers by
ticket, and 100,000 different names. Prints the median wall time of the query, CPU time and peak memory for each binary and DuckDB, with 4
threads each and the limits given (0 is none), and fails if answers differ. DuckDB's time is without starting its process, ours with it."""
import argparse,os,re,statistics,subprocess,sys,time,duckdb
from place import TESTS
ap=argparse.ArgumentParser(); ap.add_argument('bins',nargs='+'); ap.add_argument('--memory',type=int,nargs='*',default=[0]); ap.add_argument('--only',nargs='*',default=[]); ap.add_argument('--runs',type=int,default=3); a=ap.parse_args()
F=f'{TESTS}/grouped_sales.parquet'
if not os.path.exists(F):
    os.makedirs(TESTS,exist_ok=True); c=duckdb.connect(); c.execute('select setseed(0.5)')
    c.execute(f"""copy (select (i//12)::bigint+1 as ticket, (random()*101999)::bigint+1 as item, (hash(i//12+7)%500000)::bigint+1 as customer,
        (random()*100)::decimal(7,2) as price, 'c'||(random()*99999)::int as name from range(28800000) t(i)) to '{F}.new' (format parquet, row_group_size 500000)"""); os.rename(F+'.new',F)
def q(key,agg,size): return f"select count(*), max({size}(x)) from (select {key}, {agg} x from '{F}' group by {key})"
Q={'lists by ticket':q('ticket','list(item)','len'),'lists by customer':q('customer','list(ticket)','len'),'lists by item':q('item','list(ticket)','len'),
 'ordered lists by item':q('item','list(ticket order by ticket)','len'),'different values by item':q('item','list(distinct customer)','len'),'different values of few groups':q('item % 1000','list(distinct ticket)','len'),
 'strings of numbers by ticket':q('ticket',"string_agg(item::varchar, ',')",'length'),
 'strings of names by customer':q('customer',"string_agg(name, ',')",'length')}
D='''import duckdb,sys,time
c=duckdb.connect(); c.execute("set threads=4"); c.execute("set enable_progress_bar=false")
if sys.argv[2]!='0': c.execute(f"set memory_limit='{sys.argv[2]}MB'")
t=time.time(); r=c.execute(sys.argv[1]).fetchall(); print(time.time()-t,*r[0])'''
def run(b,sql,m):
    cmd=[sys.executable,'-c',D,sql,str(m)] if b=='duckdb' else [b,'--no-init','--workers','4',*(['--memory',str(m)] if m else []),sql]
    t=time.time(); p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True); o=p.stdout.read(); _,st,u=os.wait4(p.pid,0); w=time.time()-t; p.returncode=st
    if st or not o.strip(): return None
    n=re.findall(r'[\d.]+',o if b=='duckdb' else o.split('\n')[1])
    return (float(n[0]) if b=='duckdb' else w)*1000,u.ru_utime+u.ru_stime,u.ru_maxrss/1048576,tuple(n[1:3] if b=='duckdb' else n[:2])
bad=0
for name,sql in Q.items():
    if a.only and name not in a.only: continue
    for m in a.memory:
        out=[]; said=set()
        for b in [*a.bins,'duckdb']:
            rs=[run(b,sql,m) for _ in range(a.runs)]
            if None in rs: out.append(f'{os.path.basename(b)} fails'); continue
            said|={r[3] for r in rs}; out.append(f'{os.path.basename(b)} {statistics.median(r[0] for r in rs):5.0f} ms {statistics.median(r[1] for r in rs):4.1f} s CPU {max(r[2] for r in rs):3.1f} GB')
        bad+=len(said)>1; print(f'{name}, {m or "no"} MB limit:',' | '.join(out),'' if len(said)<2 else f'DIFFERENT {said}',flush=True)
sys.exit(bool(bad))
