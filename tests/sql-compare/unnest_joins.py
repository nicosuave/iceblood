# Random joins over UNNEST of lists from Parquet files, against DuckDB: every kind of join on either side, IN and EXISTS, conditions and outputs that
# read the list itself, and one list of 100,000, where a table that keeps the list beside each element takes minutes (SLOW).
# Usage: unnest_joins.py BIN SEED COUNT
import sys,random,duckdb,subprocess,csv,io,tempfile
csv.field_size_limit(10**9)
B,seed,n=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); r=random.Random(seed); C=r.choice; bad=ref=skipped=0
with tempfile.TemporaryDirectory(prefix='unnest-joins-') as d:
    c=duckdb.connect(config={'threads':2,'memory_limit':'2GB','temp_directory':d})
    for k in range(n):
        m,L,D=C([1,5,300,3000]),C([0,3,40,2000]),C([3,50,1000])
        if m*L>400000: L=40
        if k%25==0: m,L=1,200000
        if k%5==0:
            c.execute(f"select setseed({r.random()})")
            c.execute(f"copy (select i id, case when random()<.1 then null else (random()*{D})::int end g, case when random()<.1 and {m}>1 then null else [case when random()<.05 then null else (random()*{D})::int end for x in range(({L}*(.5+random()/2)+i*0)::int)] end xs, ['t'||((random()*{D})::int) for x in range((random()*{min(L,60)}+i*0)::int)] ss from range({m}) t(i)) to '{d}/t.parquet'")
            c.execute(f"copy (select (random()*{D})::int k, 't'||((random()*{D})::int) s, i j from range({C([1,20,400])}) t(i)) to '{d}/j.parquet'")
        text=r.random()<.4; col,key=('ss','s') if text else ('xs','k')
        u=C([f"(select id, g, {col}, unnest({col}) v from '{d}/t.parquet')",f"(select id, g, {col}, v from '{d}/t.parquet', unnest({col}) u(v))",f"(select id, g, {col}, v from '{d}/t.parquet' left join unnest({col}) u(v) on true)",f"(select id, g, {col}, xs, unnest(xs) w, unnest({col}) v from '{d}/t.parquet')"])
        if r.random()<.5: u=f"(select * from {u} where "+C(["v is null or id>1","g>1","v is not null","id%3<>1",f"len({col})>2"])+")"
        J=f"'{d}/j.parquet'"; on=f"a.v=j.{key}"+C([""]*3+[" and a.id<>j.j"," and a.g<=j.k",f" and len(a.{col})>j.j%9"])
        o=C(["count(*)","count(*), count(a.v), sum(j.j)","count(*), sum(a.id), sum(a.g)",f"count(*), sum(len(a.{col})), max(a.v)",f"count(distinct a.{col}), count(*)","j.j%7 q, count(*), min(a.id)",f"a.{col}::varchar q, count(*)"])
        gb=' group by q' if ' q,' in o else ''
        q=C([f"select {o} from {u} a {C(['right','left','full','inner'])} join {J} j on {on}{gb}"]*3+[f"select {o} from {J} j {C(['left','right','full'])} join {u} a on {on}{gb}"]*2+[f"select count(*), sum(j) from {J} j where {key} {C(['','not '])}in (select v from {u} a)",f"select count(*), sum(j) from {J} j where {C(['','not '])}exists (select 1 from {u} a where {on})",f"select count(*), sum(id) from {u} a where {C(['','not '])}exists (select 1 from {J} j where {on})",f"select count(*), sum(j.j) from {J} j left join {u} a on {on} left join {u} b on b.v=j.{key} and b.id=a.id"])
        try: w=sorted(str([None if x is None else str(x) for x in t]) for t in c.execute(q).fetchall())
        except (duckdb.OutOfMemoryException, duckdb.IOException): skipped+=1; continue
        except duckdb.Error: w=None
        try: p=subprocess.run([B,'--no-init','--workers',str(C([1,4])),q],capture_output=True,text=True,timeout=40)
        except subprocess.TimeoutExpired: print('SLOW',q); bad+=1; continue
        h=None if p.returncode else sorted(str([None if x=='NULL' else x for x in t]) for t in list(csv.reader(io.StringIO(p.stdout)))[1:])
        if h is None: ref+=1
        if h!=w and not(h is None and w is None): bad+=1; print('BAD',k,q.replace(d,'D'),p.stderr[:200],str(w)[:200],str(h)[:200])
print(f'seed {seed}: {n} queries, {bad} bad, {ref} refused, {skipped} too large for DuckDB'); sys.exit(bad>0)
