"""Random INSERT, DELETE, UPDATE, MERGE, ALTER and TRUNCATE through iceblood and through DuckDB, compared after each.
dml_random.py ICEBLOOD SEED STEPS [--catalog] [--v2] [--turns]. At the end PyIceberg and DuckDB's iceberg extension read the tables too.
The tables go in a temporary directory, which stays, with its place printed, if anything was wrong.
With --catalog they go in a namespace of their own in the REST catalog that ICEBERG_CATALOG_URI names, set up as for iceblood.
With --turns each step is a transaction of up to six statements (including ALTER, failing statements, ROLLBACK and reads in between),
of which some are rolled back, some fail and some never end. What
it reads of all tables is compared after every statement, and at the end no file may be left that no table names. In a catalog
it changes several tables, and otherwise one.
Deliberate difference: rows matched several times count once, and MERGE refuses to update them."""
import os,re,sys,random,subprocess,shutil,csv,io,tempfile,atexit,duckdb
bin,seed,steps=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
R=random.Random(seed); W=tempfile.mkdtemp(prefix=f"dml{seed}-"); good=False
atexit.register(lambda: shutil.rmtree(W) if good else print("tables kept in",W))
D=duckdb.connect(); CAT="--catalog" in sys.argv; NS=f"dml{seed}_{os.getpid()}"
if CAT:
    from pyiceberg.catalog import load_catalog
    C=load_catalog("c",type="rest",uri=os.environ["ICEBERG_CATALOG_URI"],**{k:os.environ[v] for k,v in (("warehouse","ICEBERG_CATALOG_WAREHOUSE"),("credential","ICEBERG_CATALOG_CREDENTIAL"),("token","ICEBERG_CATALOG_TOKEN"),("scope","ICEBERG_CATALOG_SCOPE")) if v in os.environ})
    C.create_namespace(NS)
def ice(q):
    if CAT: q=re.sub(r"\b(from|into|update|table|truncate|using) (t\d+)\b",rf"\1 {NS}.\2",q)
    r=subprocess.run([bin,*([] if CAT else ["--folder",W]),q],capture_output=True,text=True)
    if r.returncode: return ("ERR",r.stderr.strip())
    return ("OK",[l for l in csv.reader(io.StringIO(r.stdout)) if not l or not l[0].startswith("time_us")][1:])
def duck(q):
    try: return ("OK",[["NULL" if v is None else str(v) for v in r] for r in D.execute(q).fetchall()])
    except Exception as e: return ("ERR",str(e).split("\n")[0])
def both(q): return ice(q),duck(q)
T=[]
for v in (2,2) if "--v2" in sys.argv else (2,3): # --v2: for catalogs without version 3
    for part in ("","partitioned by (g)","partitioned by (bucket(4, id), truncate(1, s))"):
        n=f"t{v}{len(T)}"; T.append(n)
        r=ice(f"create table {n} (id bigint, g int, x bigint, s varchar, d decimal(10,2), l int[]) {part} with ('format-version'='{v}')"); assert r[0]=="OK",r
        D.execute(f"create table {n} (id bigint, g int, x bigint, s varchar, d decimal(10,2), l int[])")
def val(): return f"({R.randint(0,60)},{R.choice([0,1,2,'null'])},{R.choice([R.randint(-50,50),'null'])},{R.choice(['null',repr(R.choice('abcd')+str(R.randint(0,9)))])},{R.randint(-999,999)/100},{R.choice(['null','[]','[1, 2]','[null, 3]'])})"
def rows(n): return ", ".join(val() for _ in range(n))
def cond(t,u=None):
    c=[f"{t}.id < {R.randint(0,60)}",f"{t}.id = {R.randint(0,60)}",f"{t}.g = {R.randint(0,2)}",f"{t}.g is null",f"{t}.x > {R.randint(-50,50)}",f"{t}.s like '{R.choice('abcd')}%'",f"{t}.id % {R.randint(2,7)} = 0",
       f"{t}.id in (select id from {R.choice(T)} where x > {R.randint(-20,60)})",f"exists (select 1 from {R.choice(T)} q where q.id = {t}.id and q.g = {R.randint(0,2)})",f"{t}.x = (select max(x) from {R.choice(T)})","true",f"not ({t}.g = 1)"]
    if u: c+= [f"{u}.x > {t}.x",f"{u}.g = {t}.g"]
    e=R.choice(c)
    if R.random()<.35: e=f"({e} {R.choice(['and','or'])} {R.choice(c)})"
    return e
def sets(t,u=None):
    o={"x":[f"{t}.x + 1","null","7",f"{t}.id * 2",f"(select count(*) from {R.choice(T)})"],"g":["1",f"{t}.g + 1","'2'"],"s":[f"{t}.s || 'z'","'q'","null","default"],"d":[f"{t}.d * 2","1.005",f"{t}.id"],"l":["[9]","null",f"{t}.l"]}
    if u: o["x"]+= [f"{u}.x",f"{u}.x - {t}.x"]; o["s"].append(f"{u}.s"); o["l"].append(f"{u}.l")
    k=R.sample(list(o),R.randint(1,3)); return ", ".join(f"{c} = {R.choice(o[c])}" for c in k)
def src(uniq): 
    u=R.choice(T)
    return R.choice([f"(select id, max(g) g, max(x) x, max(s) s, max(d) d, max(l) l from {u} where {cond(u)} group by id)", f"(select id, max(g) g, max(x) x, max(s) s, max(d) d, max(l) l from (values {rows(5)}) v(id,g,x,s,d,l) group by id)"]) if uniq else R.choice([u,f"(values {rows(4)})"])
def stmt(extra=None):
    t=R.choice(T); k=R.random(); has_extra=bool(extra and extra[t])
    cols=" (id, g, x, s, d, l)" if has_extra else ""
    if k<.2: return t,f"insert into {t}{cols} values {rows(R.randint(1,30))}"
    if k<.27: return t,f"insert into {t}{cols} select id + {R.randint(1,9)}, g, x, s, d, l from {R.choice(T)} where {R.choice(['g','id'])} < 2"
    if k<.42: return t,f"delete from {t} where {cond(t)}"
    if k<.48: return t,f"delete from {t} using {R.choice(T)} u where {t}.id = u.id and {cond(t,'u')}"
    if k<.65: return t,f"update {t} set {sets(t)} where {cond(t)}"
    if k<.73: return t,f"update {t} set {sets(t,'u')} from {src(True)} u where {t}.id = u.id and {cond(t,'u')}"
    if k<.75: return t,R.choice([f"truncate {t}",f"delete from {t}"])
    w=[]
    also=lambda *a: f" and {cond(*a)}" if R.random()<.5 else ""
    matched_acts=["delete",f"update set {sets('a','u')}","do nothing","update by name"] + ([] if has_extra else ["update set *"])
    not_matched_acts=["insert (id, g, x, s, d, l) values (u.id, u.g, u.x, u.s, u.d, u.l)","insert (id, s) values (id, 'm')","insert by name","do nothing","insert (id, x) values (id + 1, default)"] + ([] if has_extra else ["insert *"])
    for kind,a,acts in [("matched",("a","u"),matched_acts),("not matched",("u",),not_matched_acts),("not matched by source",("a",),["delete",f"update set {sets('a')}","do nothing"])]:
        for _ in range(R.choice([0,1,1,2])):
            c=also(*a); w.append(f"when {kind}{c} then {R.choice(acts)}")
            if not c: break
    if not w: w=["when matched then delete"]
    return t,f"merge into {t} a using {src(True)} u on {R.choice(['a.id = u.id','a.id = u.id','a.id = u.id and a.g = u.g'])} {' '.join(w)}"
bad=0; done=0; errs=0; turns={}; extras={t:[] for t in T}; col_seq=0
def alter_stmt(t, cur_extras):
    global col_seq
    k=R.random()
    if not cur_extras[t] or k<.4:
        col_seq+=1; c=f"e{col_seq}"; typ=R.choice(["int","varchar"])
        cur_extras[t].append((c,typ))
        return f"alter table {t} add column {c} {typ}"
    if k<.65:
        c,typ=cur_extras[t][-1]
        if typ=="int":
            cur_extras[t][-1]=(c,"bigint")
            return f"alter table {t} alter column {c} set data type bigint"
        col_seq+=1; n=f"e{col_seq}"; cur_extras[t][-1]=(n,typ)
        return f"alter table {t} rename column {c} to {n}"
    if k<.82:
        c,_=cur_extras[t].pop()
        return f"alter table {t} drop column {c}"
    return R.choice([f"alter table {t} alter column x set not null", f"alter table {t} alter column x drop not null"])
def look(k,t,cur_extras=None):
    ex="".join(f", count({c})" for c,_ in (cur_extras[t] if cur_extras else []))
    return f"select '@{k}' m, count(*) n, sum(id) i, sum(g) g, sum(x) x, count(s) s, sum(length(s)) z, sum(d) d, sum(len(l)) l{ex} from {t}"
def marked(r): return [x for x in r if x and x[0].startswith("@")]
def turn(i):
    global bad, extras
    base,qs,k=R.choice(T),["begin"],0
    cur_extras={t:list(extras[t]) for t in T}
    for _ in range(R.randint(1,6)):
        r=R.random()
        if r<.05: qs.append("select nope from "+base); continue
        if r<.18:
            t=R.choice(T) if CAT else base
            qs.append(alter_stmt(t,cur_extras))
        else:
            t,q=stmt(cur_extras)
            while not CAT and t!=base: t,q=stmt(cur_extras)
            qs.append(q)
        for u in {t,R.choice(T)}: qs.append(look(k,u,cur_extras)); k+=1
    end=R.choice(["commit","commit","commit","rollback",None])
    if end: qs.append(end)
    a=ice("; ".join(qs)); D.execute("begin") ; b=("OK",[]); at=0
    for q in qs[1:]:
        if q in ("commit","rollback"): continue
        r=duck(q)
        if r[0]=="ERR": b=r; break
        if q.startswith("select '@"): b[1].extend(r[1])
    # What iceblood refuses and DuckDB doesn't, such as rows that MERGE matches twice, is rolled back by both.
    kept=a[0]==b[0]=="OK" and end=="commit"; D.execute("commit" if kept else "rollback")
    if kept: extras=cur_extras
    if a[0]=="OK" and b[0]=="OK" and marked(a[1])!=b[1] or a[0]=="OK" and b[0]=="ERR": bad+=1; print("TURN",i,"; ".join(qs),"\n  ice",a,"\n  duck",b)
    what="failed" if a[0]!="OK" else end or "left"; turns[what]=turns.get(what,0)+1
    if a[0]!=b[0]: turns["refused by iceblood alone"]=turns.get("refused by iceblood alone",0)+1; print("  alone:",a[1].splitlines()[-1][:200])
    for t in T:
        ex="".join(f",{c}" for c,_ in extras[t])
        nc=6+len(extras[t])
        o=f"select id,g,x,s,d,l::varchar l{ex} from {t} order by {','.join(str(j) for j in range(1,nc+1))}"; x,y=both(o)
        if x!=y: print("ROWS",i,t,"; ".join(qs),x[0],len(x[1]),len(y[1])); sys.exit(1)
if "--turns" in sys.argv:
    for i in range(steps): turn(i)
    print("transactions:",turns)
    for t in [] if CAT else T:
        named={r[0].split("/")[-1] for r in ice(f"select file_path from {t}.all_files")[1]}; there=set(os.listdir(f"{W}/{t}/data")) if os.path.isdir(f"{W}/{t}/data") else set()
        if there!=named: bad+=1; print("FILES",t,len(there-named),"left over",len(named-there),"gone")
        lists={r[0].split("/")[-1] for r in ice(f"select manifest_list from {t}.snapshots")[1]}; there={f for f in os.listdir(f"{W}/{t}/metadata") if f.startswith("snap-")}
        if there!=lists: bad+=1; print("LISTS",t,len(there-lists),"left over",len(lists-there),"gone")
for i in range(0 if "--turns" in sys.argv else steps):
    t,q=stmt(); a,b=both(q)
    if a[0]!=b[0] or (a[0]=="OK" and a[1]!=b[1] and not (q.startswith("delete") and " using " in q)):
        bad+=1; print("ANSWER",i,q,"\n  ice",a,"\n  duck",b)
        if a[0]!=b[0]:
            if a[0]=="OK": break
            sys.exit(1)
    done+=a[0]=="OK"; errs+=a[0]!="OK"
    o=f"select id,g,x,s,d,l::varchar l from {t} order by 1,2,3,4,5,6"
    x,y=both(o)
    if x!=y: bad+=1; print("ROWS",i,q,len(x[1]),len(y[1])); print([r for r in x[1] if r not in y[1]][:5],[r for r in y[1] if r not in x[1]][:5]); sys.exit(1)
from pyiceberg.table import StaticTable
import duckdb_ext_dir as X
E=X.connect()
for t in T:
    ex="".join(f",{c}" for c,_ in extras[t])
    want=D.execute(f"select id,g,x,s,d,l{ex} from {t} order by all").fetchall()
    if CAT: s=C.load_table(f"{NS}.{t}"); m=s.metadata_location
    else:
        v=int(open(f"{W}/{t}/metadata/version-hint.text").read()); m=f"{W}/{t}/metadata/v{v}.metadata.json"
        s=StaticTable.from_metadata(m)
    p=s.scan().to_arrow()
    got=D.execute(f"select id,g,x,s,d,l{ex} from p order by all").fetchall()
    if got!=want: bad+=1; print("PYICEBERG",t,len(got),len(want))
    if CAT: continue
    got=E.execute(f"select id,g,x,s,d,l{ex} from iceberg_scan('{m}') order by all").fetchall()
    if got!=want: bad+=1; print("DUCKDB",t,len(got),len(want))
print("seed",seed,"done",done,"refused by both",errs,"bad",bad)
good=not bad; sys.exit(bad>0)
