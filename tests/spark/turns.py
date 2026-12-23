"""Spark and iceblood change the same tables in turn, through Iceberg's own REST catalog. After every step both read the table, and
DuckDB, which got the same statements, says what should be there. On version 3 every row has to keep its row id too.
Left out, because Spark 4.1 with Iceberg 1.12 can't: columns with defaults, geometries in Avro files, partition statistics
in ORC, and its batch reader on files with shredded variants.
turns.py ICEBLOOD [SEED [STEPS]]"""
import sys,random
from lab import *
bin=sys.argv[1]; seed=int(sys.argv[2]) if len(sys.argv)>2 else 1; steps=int(sys.argv[3]) if len(sys.argv)>3 else 60
R=random.Random(seed); L=Lab(bin); q1=lambda s: "'"+s.replace("'","''")+"'"
import struct
def wkb(kind,*p): return (b'\1'+struct.pack('<I',kind)+(b'' if kind==1 else struct.pack('<I',len(p)))+b''.join(struct.pack('<dd',*x) for x in p)).hex().upper()
KEY=[0]
# With this Spark shreds variants too, and can then read them only row by row.
SPLIT="'write.parquet.shred-variants'='true', 'read.parquet.vectorization.enabled'='false', "
def variant():
    r=R.random(); n=R.randint(-300,70000)
    if r<.6: return {'a':n,'b':'s%d'%(n%9),'o':{'d':n/4,'t':n%2==0}} if R.random()<.8 else {'a':str(n),'l':[n,None,{'x':1}]}
    return R.choice([n,'text',True,2.5,[1,'q'],{}])
def row():
    KEY[0]+=1; none=lambda v,p=.15: None if R.random()<p else v
    return dict(k=KEY[0],g=none(R.randint(0,3)),x=none(R.randint(-10**10,10**10)),s=none(R.choice('abcd')+str(R.randint(0,9))),d=none(f'{R.randint(-99999,99999)/100:.2f}'),f=none(R.choice([.1,-2.5,1e300,3.0])),
        t=none(f'202{R.randint(3,6)}-0{R.randint(1,9)}-1{R.randint(0,9)} 0{R.randint(0,9)}:15:00.12345{R.randint(0,9)}'),day=none(f'202{R.randint(3,6)}-0{R.randint(1,9)}-1{R.randint(0,9)}'),
        l=none([none(R.randint(0,9),.3) for _ in range(R.randint(0,3))]),v=none(variant()),p=none(wkb(1,(R.randint(-9,9),R.randint(-9,9))) if R.random()<.6 else wkb(2,(0,0),(R.randint(1,9),R.randint(1,9)))))
TYPES={'k':'bigint','g':'int','x':'bigint','s':'varchar','d':'decimal(12,2)','f':'double','t':'timestamptz','day':'date','l':'int[]','v':'variant','p':'geometry'}
SPARK_TYPES={**TYPES,'s':'string','t':'timestamp','l':'array<int>','p':'geometry(4326)'}
def lit(c,v,who):
    if v is None: return f'cast(null as {(SPARK_TYPES if who=="spark" else TYPES)[c]})'
    if c in 'kgx' and c!='': return str(v) if v>=0 else f'({v})'
    if c=='s': return q1(v)
    if c=='d': return f"cast('{v}' as decimal(12,2))"
    if c=='f': return f"cast('{v!r}' as double)"
    if c=='t': return f"timestamp '{v}'" if who=='spark' else f"timestamptz '{v}+00'"
    if c=='day': return f"date '{v}'"
    if c=='l': a=', '.join('null' if x is None else str(x) for x in v); return f'cast(array({a}) as array<int>)' if who=='spark' else f'[{a}]::int[]'
    if c=='v': j=json.dumps(v); return f'parse_json({q1(j)})' if who=='spark' else f'{q1(j)}::json::variant'
    if c=='p': return f"ST_SetSRID(ST_GeomFromWKB(X'{v}'),4326)" if who=='spark' else f"ST_GeomFromWKB(from_hex('{v}'))"
class T:
    def __init__(s,n,version,part,cols,maker,mode,files='parquet'):
        s.n=n; s.version=version; s.cols=list(cols); s.ids={}; s.part=part; s.files=files; s.extra=[]; s.split=0
        ps={'':'','g':'g','bucket':'bucket(4, k)','trunc':'truncate(s, 1)' ,'day':'day(t)'}[part]
        if maker=='spark':
            ps=ps.replace('truncate(s, 1)','truncate(1, s)').replace('day(t)','days(t)')
            L.spark(f"create table d.{n} ({', '.join(f'{c} {SPARK_TYPES[c]}' for c in cols)}) using iceberg {'partitioned by ('+ps+')' if ps else ''} tblproperties('format-version'='{version}', {SPLIT if n=='t3' else ''}'write.format.default'='{files}', {', '.join(f'{chr(39)}write.{k}.mode{chr(39)}={chr(39)}{mode}{chr(39)}' for k in ('delete','update','merge'))})")
        else:
            ps=ps.replace('truncate(s, 1)','truncate(1, s)')
            L.ice(f"create table d.{n} ({', '.join(f'{c} {TYPES[c]}' for c in cols)}) {'partitioned by ('+ps+')' if ps else ''} with ('format-version'='{version}', {', '.join(f'{chr(39)}write.{k}.mode{chr(39)}={chr(39)}{mode}{chr(39)}' for k in ('delete','update','merge'))})")
        L.duck(f"create table {n} ({', '.join(f'{c} {TYPES[c]}' for c in cols)})")
    def values(s,rs,who): return ', '.join('('+', '.join(lit(c,r[c],who) for c in s.cols)+')' for r in rs)
    def view(s,who,name):
        "The same text from all three."
        f={'ice':{'l':'to_json(l)','v':'to_json(v)','p':'hex(ST_AsWKB(p))','t':'epoch_us(t)','day':'day::varchar'},'duck':{'l':'to_json(l)','v':'to_json(v)','p':'hex(ST_AsWKB(p))','t':'epoch_us(t)','day':'day::varchar'},
           'spark':{'l':'to_json(l)','v':'to_json(v)','p':'hex(ST_AsBinary(p))','t':'unix_micros(t)','day':'cast(day as string)','d':'cast(d as string)'}}[who]
        return f"select {', '.join([f.get(c,c) for c in s.cols]+s.extra)} from {name}"
    def check(s,what):
        try: return L.same(f'{s.n} after {what}',('duckdb',L.duck(s.view('duck',s.n))),('iceblood',L.ice(s.view('ice','d.'+s.n))),('spark',L.spark(s.view('spark','d.'+s.n)))) and s.lineage(what)
        except RuntimeError as e: L.fail(f'reading {s.n} after {what}',e); return False
    def lineage(s,what):
        if s.version<3: return True
        now={k:(i,n) for k,i,n in L.spark(f'select k,_row_id,_last_updated_sequence_number from d.{s.n}')}
        moved=[(k,s.ids[k],now[k]) for k in now if k in s.ids and s.ids[k][0]!=now[k][0]]
        if None in [i for i,_ in now.values()] or len({i for i,_ in now.values()})!=len(now): L.fail(f'{s.n} after {what}','row ids missing or used twice'); return False
        if moved: L.fail(f'{s.n} after {what}',f'{len(moved)} rows got other row ids: {moved[:3]}'); return False
        s.ids=now; return True
    def cond(s,a=''):
        return R.choice([f'{a}k % {R.randint(2,5)} = {R.randint(0,1)}',f'{a}k > {R.randint(0,KEY[0])}',f'{a}g = {R.randint(0,3)}',f'{a}g is null',f'{a}x > 0',f"{a}s like '{R.choice('abcd')}%'",f'{a}d < 10 and {a}k < {R.randint(0,KEY[0])}']+(['V'] if 'v' in s.cols else []))
    def said(s,c,who,a=''): return c.replace('V',f"variant_get({a}v, '$.a', 'int') > 20000 and k % 2 = 0" if who=='spark' else f"{a}v.a > 20000 and k % 2 = 0") if c=='V' else c
    def change(s,who):
        "The same statement for the engine whose turn it is and for DuckDB."
        r=R.random(); n=s.n
        if r<.4: rs=[row() for _ in range(R.choice([1,5,40]))]; return 'insert',lambda w,t: f"insert into {t} ({', '.join(s.cols)}) values {s.values(rs,w)}"
        c=s.cond()
        while c=='V' and who=='spark' and r>=.4: c=s.cond() # Spark fails on the variants that have no number there
        if r<.6: return f'delete where {c}',lambda w,t: f'delete from {t} where {s.said(c,w)}'
        new=row(); KEY[0]-=1; cs=R.sample([x for x in s.cols if x!='k'],R.randint(1,3))
        if r<.8: return f'update {cs} where {c}',lambda w,t: f"update {t} set {', '.join(f'{x} = {lit(x,new[x],w)}' for x in cs)} where {s.said(c,w)}"
        old=[k for k,in L.duck(f'select k from {n} order by k')]; rs=[{**row(),'k':k} for k in R.sample(old,min(len(old),R.randint(0,6)))]; KEY[0]+=0; rs+=[row() for _ in range(R.randint(1,4))]
        dele=R.random()<.4
        def merge(w,t):
            src=f"(select * from values {s.values(rs,w)} as v({', '.join(s.cols)}))" if w=='spark' else f"(select * from (values {s.values(rs,w)}) v({', '.join(s.cols)}))"
            return f"merge into {t} a using {src} b on a.k = b.k {'when matched and b.k % 2 = 0 then delete ' if dele else ''}when matched then update set {', '.join(f'{x} = b.{x}' for x in cs)} when not matched then insert ({', '.join(s.cols)}) values ({', '.join('b.'+x for x in s.cols)})"
        return f'merge {cs}'+' with delete'*dele,merge
    def upkeep(s,who):
        t=f"'d.{s.n}'"; sys_='l.system' if who=='spark' else 'system'
        o=[f"call {sys_}.rewrite_data_files(table => {t}, options => map('rewrite-all','true'))",f"call {sys_}.rewrite_data_files(table => {t}, options => map('min-input-files','2','delete-file-threshold','1'))",f"call {sys_}.rewrite_data_files(table => {t}, strategy => 'sort', sort_order => 'k desc nulls last', options => map('rewrite-all','true'))",
           f"call {sys_}.rewrite_position_delete_files(table => {t}, options => map('rewrite-all','true'))",f"call {sys_}.rewrite_manifests({t})",f"call {sys_}.expire_snapshots(table => {t}, older_than => timestamp '2100-01-01 00:00:00', retain_last => 2)",f"call {sys_}.compute_table_stats(table => {t}, columns => array('k','s'))" if who=='spark' else f"call {sys_}.compute_table_stats(table => {t}, columns => ['k','s'])",f"call {sys_}.compute_partition_stats({t})"]
        if who=='spark': o.append(f"call {sys_}.rewrite_data_files(table => {t}, strategy => 'sort', sort_order => 'zorder(x, s)', options => map('rewrite-all','true'))")
        return R.choice([q for q in o if 'partition_stats' not in q or s.part and (who=='ice' or s.files!='orc')])
    def alter(s,who):
        "A change of the columns, for DuckDB too, or of the partitions."
        r=R.random(); n='n%d'%R.randint(100,999)
        if s.version==3 and who=='ice' and r<.25 and n not in s.extra: s.extra.append(n); return f'add column {n} int default {R.randint(1,9)}',True
        if r<.5 and n not in s.extra: s.extra.append(n); return f'add column {n} int',True
        if r<.6 and s.extra: x=R.choice(s.extra); s.extra.remove(x); s.extra.append(n); return f'rename column {x} to {n}',True
        if r<.7 and s.extra: x=R.choice(s.extra); s.extra.remove(x); return f'drop column {x}',True
        s.split+=1
        if s.split%2: s.part='x'; return 'add partition field bucket(3, x)',False
        return 'drop partition field bucket(3, x)',False
cols=['k','g','x','s','d','f','t','day','l']; TS=[]
for i,(v,part,maker,mode,*files) in enumerate([(2,'','spark','merge-on-read'),(2,'bucket','ice','merge-on-read'),(3,'','ice','merge-on-read'),(3,'g','spark','merge-on-read'),(3,'day','ice','copy-on-write'),(3,'trunc','spark','merge-on-read'),(2,'g','spark','merge-on-read','orc'),(3,'','spark','merge-on-read','avro')]):
    TS.append(T(f't{i}',v,part,cols+{2:[],3:['v','p'] if files!=['avro'] else ['v']}[v],maker,mode,*files))
dead=set(); done={}
for i in range(steps):
    live=[t for t in TS if t.n not in dead]
    if not live: break
    t=R.choice(live); who=R.choice(['ice','spark']); run=getattr(L,who)
    r=R.random()
    if r<.1:
        what,both=t.alter(who); q=f'alter table d.{t.n} {what}'
        try: run(q)
        except RuntimeError as e: L.fail(f'{i} {who}: {q}',e); dead.add(t.n); continue
        if both: L.duck(f'alter table {t.n} {what}')
        what='alter '+what
    elif r<.35:
        what=q=t.upkeep(who)
        try: run(q)
        except RuntimeError as e:
            L.fail(f'{i} {who}: {q}',e)
    else:
        what,f=t.change(who); q=f(who,'d.'+t.n)
        try: run(q)
        except RuntimeError as e: L.fail(f'{i} {who}: {q}',e); dead.add(t.n); continue
        L.duck(f('duck',t.n))
    kind=who+' '+(what.split('(')[0] if what.startswith('call') else what.split()[0]); done[kind]=done.get(kind,0)+1
    if not t.check(f'{i} {who}: {what}'): dead.add(t.n)
print(', '.join(f'{n} {k}' for k,n in sorted(done.items())))
L.end(f'seed {seed}, {sum(done.values())} steps:')
