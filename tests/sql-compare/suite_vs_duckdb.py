# suite_vs_duckdb.py QDIR LAKE BIN: best of 3 against DuckDB on the lake's own data files, 4 threads.
import subprocess,sys,glob,os,re,time,duckdb
qd,lake,b=sys.argv[1:4]; con=duckdb.connect(); con.execute('set threads=4; set parquet_metadata_cache=true')
for t in os.listdir(lake):
    if os.path.isdir(f'{lake}/{t}'): con.execute(f"create view {t} as from '{lake}/{t}/data/**/*.parquet'")
rows=[]
for f in sorted(glob.glob(qd+'/*.sql')):
    q=open(f).read(); d=[]
    for _ in range(3):
        t=time.time(); con.execute(q).fetchall(); d.append((time.time()-t)*1000)
    o=subprocess.run([b,'--workers','4','--repeat','3','--folder',lake,'--file',f],capture_output=True,text=True).stderr
    rows.append((os.path.basename(f)[:-4],min(map(int,re.findall(r'time_us=(\d+)',o)))/1000,min(d)))
print('total ours %.0f duck %.0f'%(sum(r[1] for r in rows),sum(r[2] for r in rows)))
print('by lost ms:',' '.join('%s %.0f/%.0f'%r for r in sorted(rows,key=lambda r:r[2]-r[1])[:14]))
print('by ratio:',' '.join('%s %.0f/%.0f'%r for r in sorted(rows,key=lambda r:r[2]/r[1])[:14]))
