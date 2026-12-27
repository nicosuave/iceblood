# Differential test of conditional aggregates over one column (CASE and FILTER, with and without ELSE 0, beside plain
# aggregates) computed as a pivot, against DuckDB and --without pivot. BIN SEED N.
from place import TESTS
import sys,random,subprocess,duckdb,csv,io
B,seed,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); R=random.Random(seed); c=duckdb.connect(); C=R.choice
for t in ['t1','t3','t4']: c.execute(f"create view {t} as from '{TESTS}/fuzz/lake/{t}.parquet'")
def gen():
    t=C(['t3']*8+['t1','t4'])
    # The column, and constants of which some may match nothing.
    col,vals=C([('k',[str(i) for i in range(12)]),('w',[f"'{x}'" for x in ['Mon','Tue','Wed','Thu','Fri','Sat','none']]),('n',['0','1','2','3','4','5','99'])])
    src=f"(select *, ['Mon','Tue','Wed','Thu','Fri','Sat','Sun',null][1+id%8] w, case when id%11=0 then null else id%6 end n from {t})"
    xs=R.sample(['m','id','b','k','n'],C([1,1,2])); keys=R.sample(['g','b','id%5','id//400','k','d'],C([1,1,2]))
    out=[]
    for x in xs:
        kind=C(['sum','sum','sum','count','min','max','avg']); style=C(['case','case0','filter','case'])
        if style=='case0' and kind not in ('sum','min','max'): style='case'
        # More of the condition, the same for all or not.
        more=C([lambda: '']*2+[lambda: ' and g<5',lambda: C([' and g<5',' and m>20','']),lambda: C([f' and ({col}<>{vals[0]} or m>20)',' and s is not null'])])
        for v in R.sample(vals,R.randint(4,len(vals))):
            cond=C([f'{col}={v}',f'{v}={col}'])+more()
            out.append(f'{kind}({x}) filter (where {cond})' if style=='filter' else f"{kind}(case when {cond} then {x} {'else 0 ' if style=='case0' else C(['','else null '])}end)")
    out+=R.sample(['count(*)','sum(m)','max(s)',f"count(*) filter (where {col}={vals[0]})",'min(d)'],C([0,0,1,2])); R.shuffle(out)
    if R.random()<.25: keys=[]
    ks=[f'k{i}' for i in range(len(keys))]; vs=[f'v{i}' for i in range(len(out))]
    cols=', '.join(f'{e} {n}' for e,n in zip(keys+out,ks+vs))
    frm=f'{src} a'+C(['','',' join (select g gg from t1 group by g) z on a.g=z.gg'])
    where=C(['','','where m>10','where false',f'where {col} is not null'])
    having=C(['','','',f' having {out[0]} is not null',f' having count(*)>3'])
    by=f" group by {', '.join(map(str,range(1,len(keys)+1)))}" if keys else ''
    return f"select {cols} from {frm} {where}{by}{having}"+(f" order by {', '.join(k+' nulls last' for k in ks)}" if keys else '')
def norm(v):
    if v is None or v=='NULL': return 'NULL'
    if isinstance(v,bool): return str(v).lower()
    try: return '%.9g'%float(v)
    except (ValueError,TypeError): return str(v)
def ours(q,*o):
    r=subprocess.run([B,*o,'--folder',f'{TESTS}/fuzz/lake',q],capture_output=True,text=True)
    return r,[[norm(v) for v in (x or [''])] for x in csv.reader(io.StringIO(r.stdout))][1:]
ok=bad=err=rows=used=0
for i in range(N):
    q=gen()
    try: want=[[norm(v) for v in x] for x in c.execute(q).fetchall()]
    except duckdb.Error as e: err+=1; print(str(e)[:150]) if err<3 else 0; continue
    rows+=len(want)>0
    for o in ([],['--without','pivot']):
        r,got=ours(q,*o)
        if r.returncode or got!=want: bad+=1; print('BAD',o,q,r.stderr[-600:],got[:2],want[:2],len(got),len(want),flush=True); break
    else: ok+=1
    used+=ours('explain analyze '+q)[0].stdout.count('into groups')>1
print(seed,'ok',ok,'bad',bad,'duckdb refused',err,'with rows',rows,'grouped twice',used)
sys.exit(bool(bad))
