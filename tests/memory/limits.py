#!/usr/bin/env python3
"""TPC-H and TPC-DS under low memory limits, beside DuckDB with the same limit: failures, peak memory and time.

usage: limits.py ICEBLOOD OUT.jsonl [--tpch LAKE] [--tpcds LAKE] [--h2o DIR] [--clickbench QUERIES HITS] [--memory MB..] [--only h1 ds23 cb33..] [--report]

LAKE is a folder of Iceberg tables from sql-compare/tpch_sf10_mk.py or tpcds_sf10_mk.py. DuckDB reads the same data files through
read_parquet. DIR has files of benchmark/more_suites_make.py: db-benchmark's groupings (g1 ..) and joins (j1 ..), each below an aggregate over every
column of its result. QUERIES is ClickBench's duckdb-parquet/queries.sql and HITS a folder of its hits_N.parquet; as many rows tie there, only the
number of rows is compared below a LIMIT. Every query runs in a process of its own with 4 threads and once unmeasured before, to fill the system's file cache.
iceblood's time is that of its process, DuckDB's that of the query alone. Peaks are private memory (RssAnon), less what DuckDB's Python
process held before the query. Results are appended to OUT, and a run goes on where the last one ended. Linux only."""
import argparse,glob,hashlib,json,math,os,re,shutil,subprocess,sys,tempfile,time
ap=argparse.ArgumentParser(); ap.add_argument('bin'); ap.add_argument('out'); ap.add_argument('--tpch'); ap.add_argument('--tpcds'); ap.add_argument('--h2o'); ap.add_argument('--clickbench',nargs=2,metavar=('QUERIES','HITS')); ap.add_argument('--memory',type=int,nargs='*',default=[1000,2000]); ap.add_argument('--only',nargs='*',default=[]); ap.add_argument('--report',action='store_true'); ap.add_argument('--timeout',type=int,default=180); a=ap.parse_args()
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','sql-compare'))
CHILD='''
import sys,time,json,duckdb,os
lake,limit,tmp,sql,out=sys.argv[1:]; c=duckdb.connect(); c.execute("set threads=4; set enable_progress_bar=false")
if limit!='0': c.execute(f"set memory_limit='{limit}MB'")
c.execute(f"set temp_directory='{tmp}'")
for t in os.listdir(lake):
    if os.path.isdir(f'{lake}/{t}/data'): c.execute(f"create view {t} as from read_parquet('{lake}/{t}/data/**/*.parquet')")
print('ready',flush=True); sys.stdin.readline(); t=time.time()
c.execute(f"copy ({sql}) to '{out}' (format csv, header false, nullstr 'NULL')"); print(json.dumps(time.time()-t),flush=True)
'''
def anon(p):
    try: return int(re.search(r'RssAnon:\s+(\d+)',open(f'/proc/{p.pid}/status').read())[1])/1000
    except (OSError,TypeError): return 0
def watch(p):
    t=time.time(); most=0
    while p.poll() is None:
        most=max(most,anon(p)); time.sleep(.005)
        if time.time()-t>a.timeout: p.kill(); p.wait(); return most,time.time()-t,'timeout'
    return most,time.time()-t,''
def ours(lake,sql,limit,tmp):
    with tempfile.TemporaryFile('w+') as o,tempfile.TemporaryFile('w+') as e:
        most,s,bad=watch(subprocess.Popen([a.bin,'--no-init','--workers','4','--folder',lake,'--temp',tmp,*(['--memory',str(limit)] if limit else []),sql],stdout=o,stderr=e))
        o.seek(0); e.seek(0); out=o.read().split('\n')[1:]; err=e.read(); p=re.search(r'(iceblood: .*)',err)
        return {'peak':most,'s':s,'error':bad or (p[1][:200] if p else ''),'rows':out}
def duck(lake,sql,limit,tmp):
    f=f'{tmp}/out.csv'
    with tempfile.TemporaryFile('w+') as e:
        p=subprocess.Popen([sys.executable,'-c',CHILD,lake,str(limit),tmp,sql,f],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=e,text=True); p.stdout.readline(); base=anon(p)
        p.stdin.write('\n'); p.stdin.flush(); most,_,bad=watch(p); s=p.stdout.read(); e.seek(0); err=e.read().strip().split('\n')[-1]
        return {'peak':most-base,'s':float(s) if s.strip() else _,'error':bad or ('' if s.strip() else err[:200]),'rows':open(f).read().split('\n') if s.strip() else []}
def h2o(c,place):
    """The queries that DIR has files for, with those written into them."""
    import ast
    tree=ast.parse(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','benchmark','more_suites.py')).read())
    sets={n.targets[0].id:{k.arg:ast.literal_eval(k.value) for k in n.value.keywords} for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','') in ('GROUP','JOIN')}
    out=[]; empty=f'{place}/none'; os.makedirs(empty,exist_ok=True)
    for kind,files in (('GROUP',{'x':f'{place}/G1_*.parquet'}),('JOIN',{n:f'{place}/J1_*_{n}.parquet' for n in ('x','small','medium','big')})):
        if not all(glob.glob(f) for f in files.values()): continue
        for n,q in sets[kind].items():
            w='with '+', '.join(f"{t} as (select * from read_parquet('{os.path.abspath(glob.glob(f)[0])}'))" for t,f in files.items() if re.search(rf'\b{t}\b',q))
            cols=c.execute(f'describe {w} {q}').fetchall()
            out.append((f'{kind[0].lower()}{n[1:]}',empty,f"{w} select count(*), "+', '.join(f'max("{x}")' if t=='VARCHAR' else f'sum("{x}")' for x,t,*_ in cols)+f' from ({q}) ans'))
    return out
def clickbench(queries,hits,place):
    empty=f'{place}/none'; os.makedirs(empty,exist_ok=True)
    t=f"(select * replace (make_date(EventDate) as EventDate) from read_parquet('{os.path.abspath(hits)}/hits_*.parquet', binary_as_string=true)) hits"
    lines=[x.strip().rstrip(';') for x in open(queries) if x.strip()]
    return [(f'cb{n}',empty,re.sub(r'\bFROM hits\b',lambda _: 'FROM '+t,q).replace('toDateTime(','to_timestamp(')) for n,q in enumerate(lines)]
def key(rows):
    """Rows in any order, numbers to nine digits."""
    import csv
    def one(x):
        try: return f'{float(x):.8g}'
        except ValueError: return x
    return sorted([one(x) for x in r] for r in csv.reader(x for x in rows if x))
def near(x,y):
    if len(x)!=len(y): return False
    for r,q in zip(x,y):
        for u,v in zip(r,q):
            if u==v or {u,v}<={'','NULL'}: continue
            try:
                if not math.isclose(float(u),float(v),rel_tol=1e-5,abs_tol=.02): return False
            except ValueError: return False
    return True
if not a.report:
    import duckdb; from place import extensions
    done=set()
    if os.path.exists(a.out): done={(r['q'],r['memory']) for r in map(json.loads,open(a.out))}
    c=duckdb.connect(); extensions(c,'tpch','tpcds'); Q=[]
    for kind,lake in [('h',a.tpch),('ds',a.tpcds)]:
        if lake: Q+=[(f'{kind}{n}',lake,q.strip().rstrip(';')) for n,q in c.execute('select query_nr,query from '+('tpch' if kind=='h' else 'tpcds')+'_queries() order by 1').fetchall()]
    if a.h2o: Q+=h2o(c,a.h2o)
    if a.clickbench: Q+=clickbench(*a.clickbench,os.path.dirname(os.path.abspath(a.out)))
    for q,lake,sql in Q:
        todo=[m for m in a.memory if (q,m) not in done]
        if not todo or (a.only and q not in a.only): continue
        tmp=tempfile.mkdtemp(prefix='iceblood-limits-',dir=os.path.dirname(os.path.abspath(a.out))); warm=ours(lake,sql,0,tmp); free=duck(lake,sql,0,tmp)
        for m in todo:
            x,y=ours(lake,sql,m,tmp),duck(lake,sql,m,tmp); k=key(x.pop('rows')); f=key(free['rows']); right=bool(x['error']) or near(k,f) or q.startswith('cb') and ' LIMIT ' in sql and len(k)==len(f)
            y.pop('rows'); r={'q':q,'memory':m,'same':right,'ours':x,'duck':y,'free':[warm['s'],warm['peak'],free['s'],free['peak']]}
            with open(a.out,'a') as f: f.write(json.dumps(r)+'\n')
            print(q,m,'' if right else 'ANOTHER ANSWER',f"{x['s']:.2f} s {x['peak']:.0f} MB {x['error']} | DuckDB {y['s']:.2f} s {y['peak']:.0f} MB {y['error'][:80]}",flush=True)
        shutil.rmtree(tmp)
R=[json.loads(x) for x in open(a.out)]
for m in a.memory:
    r=[x for x in R if x['memory']==m]; both=[x for x in r if not x['ours']['error'] and not x['duck']['error']]
    if not r: continue
    print(f"\n--memory {m}: {len(r)} queries, iceblood fails {sum(bool(x['ours']['error']) for x in r)}, DuckDB fails {sum(bool(x['duck']['error']) for x in r)}, other answers {sum(not x['same'] for x in r)}, over by 10%: {sum(x['ours']['peak']>m*1.1 for x in r)} (DuckDB {sum(x['duck']['peak']>m*1.1 for x in r)})")
    if both: print(f"DuckDB's time over ours, geometric mean of {len(both)}: {math.exp(sum(math.log(x['duck']['s']/x['ours']['s']) for x in both)/len(both)):.2f}")
    for x in sorted(r,key=lambda x:(not x['ours']['error'],x['same'],x['duck']['s']/x['ours']['s'])):
        o,d=x['ours'],x['duck']
        if o['error'] or not x['same'] or o['peak']>m*1.1 or (o['s']>d['s'] and not d['error']): print(f"  {x['q']:5} {o['s']:6.2f} s {o['peak']:5.0f} MB, DuckDB {d['s']:6.2f} s {d['peak']:5.0f} MB, no limit {x['free'][0]:.2f} and {x['free'][2]:.2f} s  {o['error']}{'' if x['same'] else ' ANOTHER ANSWER'}{' (DuckDB: '+d['error'][:60]+')' if d['error'] else ''}")
