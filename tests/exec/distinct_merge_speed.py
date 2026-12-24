# The merge of count(distinct) over few pairs a group, by number of workers. Elapsed and CPU ms, medians of 7 alternating runs.
# BIN [OTHER_BIN]. Data: 4M rows in a temporary directory.
import sys,os,subprocess,tempfile,statistics,time,duckdb
bins=sys.argv[1:3]
with tempfile.TemporaryDirectory() as d:
    duckdb.sql(f"""copy (select (hash(i,1)%200000)::int g, (hash(i,2)%1000000)::int v, case when hash(i,3)%2=0 then 0 else (hash(i,4)%200000)::int end heavy
      from range(4000000) t(i)) to '{d}/t.parquet' (format parquet, row_group_size 100000)""")
    queries={'20 values a group':'g','one group with half of the rows':'heavy','ROLLUP':'rollup(g)'}
    def run(b,w,by):
        q=f"select count(*), sum(c) from (select count(distinct v) c from '{d}/t.parquet' group by {by}) x"
        u=os.times(); s=time.time(); r=subprocess.run([b,'--no-init','--workers',str(w),q],capture_output=True,text=True); e=time.time()-s; v=os.times()
        assert r.returncode==0,r.stderr
        return e*1000,(v[2]+v[3]-u[2]-u[3])*1000,r.stdout
    for name,by in queries.items():
        for w in (4,32):
            got={b:[] for b in bins}
            for _ in range(7):
                for b in bins: got[b].append(run(b,w,by))
            assert len({x[2] for rs in got.values() for x in rs})==1
            print(f'{name}, {w} workers:',', '.join('%.0f / %.0f'%tuple(statistics.median(x[i] for x in got[b]) for i in (0,1)) for b in bins),flush=True)
