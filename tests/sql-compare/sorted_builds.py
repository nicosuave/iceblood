# ROLLUP, CUBE and GROUPING SETS by columns of a joined table whose rows come in order, against DuckDB. Workers group by the numbers of its rows, which then rise, unlike its columns. BIN SEED N
from place import TESTS
import sys,random,subprocess,tempfile,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
bad=0
text=lambda v: 'NULL' if v is None else str(v)
with tempfile.TemporaryDirectory(dir=TESTS) as D:
    for i in range(3):
        n=C([300,40_000,200_000])
        c.execute(f"copy (select i id, (hash(i,1)%{C([3,1000])})::int a, 'n'||(hash(i,2)%{C([5,5000])}) t, case when hash(i,3)%9>0 then 'u'||hash(i,3)%70 end u, i//{C([1,10,3000])} up from range({n}) t(i)) to '{D}/d{i}.parquet' (format parquet)")
        c.execute(f"copy (select (i//{C([1,5,5,20])})%{n} k, i v, i//{C([7,900])} w, 's'||hash(i,4)%{C([4,3000])} s from range({C([4000,1_000_000,1_000_000])}) t(i)) to '{D}/f{i}.parquet' (format parquet)")
    for i in range(N):
        t=R.randrange(3); keys=[C(['d.t','d.t','d.a','d.u'])]+R.sample(['d.id','d.up','f.w','f.s'],C([1,1,2])); R.random()<.3 and R.shuffle(keys); by=', '.join(map(str,range(1,len(keys)+1)))
        group=C([f'rollup({by})',f'cube({by})',f'grouping sets(({by}),(1))',f'grouping sets(({by}),())',by])
        f=C([f"'{D}/f{t}.parquet'"]*3+[f"(select * from '{D}/f{t}.parquet' union all select * from '{D}/f{t}.parquet' where v%3=0)"])
        q=f"select {', '.join(f'{k} k{j}' for j,k in enumerate(keys))}, {C(['count(*)','sum(v)','max(v), count(*)','count(distinct v%7)'])} from {f} f join '{D}/d{t}.parquet' d on f.k=d.id{C(['',' where d.id%5>0'])} group by {group}"
        opt=['--workers',C(['1','2','4'])]+C([[],[],['--memory','64']])
        want=sorted(tuple(map(text,x)) for x in c.execute(q).fetchall()); r=subprocess.run([B,'--no-init',*opt,'--mode','csv',q],capture_output=True,text=True)
        got=sorted(tuple(x) for x in list(csv.reader(io.StringIO(r.stdout)))[1:])
        if r.returncode or got!=want: bad+=1; print('BAD',opt,q,len(got),len(want),[p for p in zip(got,want) if p[0]!=p[1]][:1],r.stderr[-300:],flush=True)
print(seed,'bad',bad,'of',N)
sys.exit(bool(bad))
