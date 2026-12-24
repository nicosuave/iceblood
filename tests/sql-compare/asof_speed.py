# asof_speed.py BIN LAKE: large ASOF and POSITIONAL joins over a TPC-H lake, ours and DuckDB's times in seconds, three of each.
import duckdb,subprocess,time,re,glob,sys
L=sys.argv[2]; c=duckdb.connect(); c.execute('set threads=4; set parquet_metadata_cache=true')
for t in ('lineitem','orders'): c.execute(f"create view {t} as from read_parquet({sorted(glob.glob(f'{L}/{t}/data/**/*.parquet',recursive=True))!r})")
Q=["select count(*), sum(l_shipdate - o_orderdate) from lineitem asof join orders on l_suppkey = o_custkey and l_shipdate >= o_orderdate",
"select count(*), count(o_orderdate) from lineitem asof left join (select * from orders where o_orderdate < date '1994-01-01') o on l_suppkey = o_custkey and l_shipdate > o_orderdate",
"select count(*), sum(a.o_orderdate - b.o_orderdate) from orders a asof join orders b on a.o_custkey = b.o_custkey and a.o_orderdate > b.o_orderdate",
"select count(*), sum(a.o_orderkey - b.o_orderkey) from orders a positional join orders b"]
for q in Q:
    d=[]
    for _ in range(3): t=time.time(); w=c.execute(q).fetchall(); d.append(time.time()-t)
    o=subprocess.run([sys.argv[1],'--workers','4','--repeat','3','--folder',L,q],capture_output=True,text=True)
    print([round(int(x)/1e6,2) for x in re.findall(r'time_us=(\d+)',o.stderr)],[round(x,2) for x in d],o.stdout.split('\n')[1],w,o.stderr[:150] if o.returncode else '',flush=True)
