# plain_vs_duckdb.py QDIR PLAIN LAKE BIN: plain files (from plain_queries.py) against DuckDB views over them: first and best of 3
import subprocess,sys,glob,os,re,time,duckdb
qd,pl,lake,b=sys.argv[1:5]; con=duckdb.connect(); con.execute('set threads=4; set parquet_metadata_cache=true')
for t in os.listdir(lake):
    if os.path.isdir(f'{lake}/{t}'): con.execute(f"create view {t} as from read_parquet({sorted(glob.glob(f'{lake}/{t}/data/**/*.parquet',recursive=True))!r})")
rows=[]
for f in sorted(glob.glob(qd+'/*.sql')):
    q=open(f).read(); d=[]; n=os.path.basename(f)
    for _ in range(3):
        t=time.time(); con.execute(q).fetchall(); d.append((time.time()-t)*1000)
    o=subprocess.run([b,'--workers','4','--repeat','3','--folder',lake,'--file',pl+'/'+n],capture_output=True,text=True).stderr
    m=[int(x)/1000 for x in re.findall(r'time_us=(\d+)',o)]
    rows.append((n[:-4],min(m),min(d),m[0],d[0]))
print('total best ours %.0f duck %.0f, first %.0f %.0f'%tuple(sum(r[i] for r in rows) for i in (1,2,3,4)))
print('behind',sum(r[1]>r[2] for r in rows),'first',sum(r[3]>r[4] for r in rows))
print('best:',' '.join('%s %.0f/%.0f'%r[:3] for r in sorted(rows,key=lambda r:r[2]-r[1])[:14]))
print('first:',' '.join('%s %.0f/%.0f'%(r[0],r[3],r[4]) for r in sorted(rows,key=lambda r:r[4]-r[3])[:14]))
