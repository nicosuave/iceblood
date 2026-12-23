# gen.py KITS OUT SEEDS...: TPC-H and TPC-DS queries with other substitution values, in DuckDB's dialect.
# KITS has tpch-kit and tpcds-kit, built.
import subprocess,sys,os,re,glob
K,out=map(os.path.abspath,sys.argv[1:3])
def ds(sql):
    sql=re.sub(r'^--.*$','',sql,flags=re.M)
    sql=re.sub(r"([+-])\s*(\d+)\s+days?\b",r"\1 interval '\2' day",sql,flags=re.I)
    return [q.strip() for q in sql.split(';') if q.strip()]
def put(kind,name,parts):
    os.makedirs(f'{out}/{kind}',exist_ok=True)
    for i,q in enumerate(parts): open(f"{out}/{kind}/{name}{'abcd'[i] if len(parts)>1 else ''}.sql",'w').write(q+'\n')
for s in map(int,sys.argv[3:]):
    for n in range(1,23):
        t=subprocess.run(['./qgen','-r',str(s*1000+n),str(n)],cwd=f'{K}/tpch-kit/dbgen',env={**os.environ,'DSS_QUERY':'queries'},capture_output=True,text=True).stdout
        t=re.sub(r'^--.*$','',t,flags=re.M); t=re.sub(r' \(\d+\)(?=\s|$)','',t,flags=re.M) if n==1 else t
        t=re.sub(r';\s*limit (-?\d+)\s*;?',lambda m:'' if m[1]=='-1' else f'\nlimit {m[1]}',t)
        if n==15:
            m=re.search(r'create view (\w+) \(([^)]*)\) as\s*(.*?);\s*(select.*?);?\s*drop view',t,re.S); t=f'with {m[1]} ({m[2]}) as ({m[3]})\n{m[4]}'
        put('tpch',f'q{n:02}_s{s}',[t.strip().rstrip(';')])
    for d in ('query_templates','query_variants'):
        for f in sorted(glob.glob(f'{K}/tpcds-kit/{d}/query*.tpl')):
            b=os.path.basename(f)
            if d=='query_variants': os.system(f'cp {f} {K}/tpcds-kit/query_templates/var_{b}'); b='var_'+b
            t=subprocess.run(['./dsqgen','-DIRECTORY','../query_templates','-TEMPLATE',b,'-DIALECT','netezza','-SCALE','1','-RNGSEED',str(s*7919+17),'-FILTER','Y','-QUIET','Y'],cwd=f'{K}/tpcds-kit/tools',capture_output=True,text=True,errors='replace')
            q=ds(t.stdout)
            if not q: print('no query',b,t.stderr[:100]); continue
            n=re.search(r'\d+a?',b)[0]; put('tpcds',('v' if d=='query_variants' else 'q')+n.zfill(2)+f'_s{s}',q)
