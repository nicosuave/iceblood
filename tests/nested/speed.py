# Times queries that build lists against DuckDB, best of 3: speed.py BIN LAKE LINEITEM.parquet
import subprocess,duckdb,time,sys
con=duckdb.connect(); con.execute('set threads=4')
import os
p=sys.argv[3]
con.execute(f"create view lineitem as select * from '{p}'")
for q in ["select sum(len(list_filter([l_orderkey, l_partkey, l_suppkey], lambda x: x % 2 = 0))) from lineitem",
"select sum(list_reduce([l_orderkey, l_partkey, l_suppkey], lambda a, x: a + x)) from lineitem",
"select max(list_transform([l_shipmode, l_returnflag], lambda s: lower(s))[1]) from lineitem",
"select sum(len(list_transform(l, lambda x: x + k))) from (select l_orderkey k, list(l_partkey) l from lineitem group by 1)",
"select count(*) from (select l_orderkey, arg_max(l_partkey, l_shipdate) m from lineitem group by 1)",
"select max(len(l)) from (select l_partkey, list(l_shipmode order by l_shipdate) l from lineitem group by 1)"]:
    a=[];b=[]
    for _ in range(3):
        t=time.time(); r=subprocess.run([sys.argv[1],'--warehouse',sys.argv[2],q],capture_output=True,text=True); a.append(time.time()-t)
        t=time.time(); w=con.execute(q).fetchall(); b.append(time.time()-t)
    print(f'{min(a):.2f} {min(b):.2f}',r.stdout.split('\n')[1:2],w,r.stderr[:100],q[:70])
