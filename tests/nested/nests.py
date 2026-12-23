# random nested tables, compared with DuckDB as text
from place import S3SIM,TESTS
import csv,io,os,shutil,random,subprocess,sys,duckdb,decimal,datetime,json,pyarrow as pa,pyarrow.parquet as pq
from pyiceberg.catalog.sql import SqlCatalog
BIN,NT,NQ,SEED=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4])
S3=os.environ.get('S3'); PORT=9200+SEED
W=f'{TESTS}/nests{SEED}'; shutil.rmtree(W,ignore_errors=True); os.makedirs(W+'/raw')
c=SqlCatalog('c',uri=f'sqlite:///{W}/c.db',warehouse=W); c.create_namespace('d'); con=duckdb.connect(); rnd=random.Random(SEED); con.execute("set timezone='UTC'")
D=decimal.Decimal
LEAF=[(pa.int32(),lambda:rnd.randrange(-50,50)),(pa.int64(),lambda:rnd.randrange(-10**12,10**12)),(pa.float64(),lambda:rnd.randrange(1000)/8),(pa.string(),lambda:rnd.choice(['','a','b c','null',"it's",'x,y','é','k=v',' z','long string here '*3+'z'])),
 (pa.bool_(),lambda:rnd.random()<.5),(pa.date32(),lambda:datetime.date(2020,1,1)+datetime.timedelta(rnd.randrange(999))),(pa.timestamp('us'),lambda:datetime.datetime(2020,1,1)+datetime.timedelta(seconds=rnd.randrange(10**7))),
 (pa.decimal128(9,2),lambda:D(rnd.randrange(-10**6,10**6))/100),(pa.decimal128(30,4),lambda:D(rnd.randrange(-10**20,10**20))/D(10**4)),(pa.binary(),lambda:bytes(rnd.randrange(256) for _ in range(rnd.randrange(4)))),(pa.float32(),lambda:rnd.randrange(100)/4)]
def typ(d):
    k=rnd.randrange(3) if d>0 else 9
    if d>0 and d<3 and rnd.random()<.35: k=9
    if k==9: return rnd.choice(LEAF)
    P=rnd.choice([0,.05,.5])
    N=lambda f,o: (lambda: None if o and rnd.random()<P else f())
    if k==0:
        o=rnd.random()<.7; t,f=typ(d-1); m=rnd.choice([1,3,8]); g=N(f,o)
        return pa.list_(pa.field('element',t,nullable=o)),(lambda:[g() for _ in range(rnd.randrange(m+1))])
    if k==1:
        fs=[(chr(97+i),*typ(d-1),rnd.random()<.7) for i in range(rnd.randrange(1,4))]; gs=[(n,N(f,o)) for n,_,f,o in fs]
        return pa.struct([pa.field(n,t,nullable=o) for n,t,_,o in fs]),(lambda:{n:g() for n,g in gs})
    kt,kf=rnd.choice(LEAF[:2]+LEAF[3:4]); vt,vf=typ(d-1); o=rnd.random()<.7; g=N(vf,o)
    def mk():
        ks=list(dict.fromkeys(kf() for _ in range(rnd.randrange(4)))); return [(k,g()) for k in ks]
    return pa.map_(kt,pa.field('value',vt,nullable=o)),mk
tabs=[]
for v in range(NT):
    cols=[]
    for i in range(2):
        while True:
            t,f=typ(rnd.choice([1,2,3]))
            if pa.types.is_nested(t): break
        o=rnd.random()<.7; p=rnd.choice([0,.1,.6]); cols.append((f'c{i}',t,(lambda f=f,o=o,p=p:None if o and rnd.random()<p else f()),o))
    sch=pa.schema([pa.field('id',pa.int64(),nullable=False)]+[pa.field(n,t,nullable=o) for n,t,_,o in cols]); n=rnd.choice([1,100,5000,20000])
    data=[dict(id=i,**{nm:f() for nm,_,f,_ in cols}) for i in range(n)]
    t=pa.Table.from_pylist(data,schema=sch); nm=f't{v}'; tb=c.create_table('d.'+nm,schema=sch,properties={'write.avro.compression-codec':'null'} if S3 else {}); mode=rnd.choice(['ids','1.0','2.0'])
    if mode=='ids':
        tb.append(t); f=tb.inspect.files()['file_path'][0].as_py()
    else:
        f=f'{W}/raw/{nm}.parquet'; pq.write_table(t,f,data_page_version=mode,data_page_size=rnd.choice([500,4000,1000000]),row_group_size=rnd.choice([3000,11000]),write_page_index=rnd.random()<.6,use_dictionary=rnd.random()<.5,compression=rnd.choice(['zstd','snappy','none'])); tb.add_files([f])
    m=c.load_table('d.'+nm).metadata_location; open(os.path.dirname(m)+'/version-hint.text','w').write(os.path.basename(m)[:-len('.metadata.json')])
    con.execute(f"create view {nm} as select * from read_parquet('{f}')"); tabs.append((nm,n,cols,mode))
if S3:
    B=f'{TESTS}/buckets{SEED}'; shutil.rmtree(B,ignore_errors=True); os.makedirs(B); shutil.copytree(W,f'{B}/nests{SEED}')
    for dp,_,fs in os.walk(B):
        for f in fs:
            if f.endswith(('.json','.avro')):
                p=dp+'/'+f; b=open(p,'rb').read(); x=b.replace(f'file://{W}'.encode(),b'file://'+W.encode()); assert b'file://' not in b; open(p,'wb').write(b.replace(W.encode(),f's3://nests{SEED}'.encode()))
    sim=subprocess.Popen([S3SIM,'--port',str(PORT),'--latency-us','2000','--conn-mbps','800','--total-mbps','4000',B],stdout=subprocess.DEVNULL); import time,atexit; time.sleep(.5); atexit.register(sim.kill)
def ask(q):
    if S3: return subprocess.run([BIN,*sys.argv[5:],'--folder',f's3://nests{SEED}/d',q],env={'PATH':'/usr/bin','AWS_ENDPOINT_URL':f'http://127.0.0.1:{PORT}'},capture_output=True,text=True)
    r=subprocess.run([BIN,*sys.argv[5:],'--folder',W+'/d',q],env={'PATH':'/usr/bin'},capture_output=True,text=True)
    return r
def exprs(e,t):
    out=[f'{e}::varchar',f'{e} is null']
    if pa.types.is_map(t):
        k={'int32':'3','int64':'5','string':"'a'"}[str(t.key_type)]
        out+=[f'cardinality({e})',f'map_keys({e})::varchar',f'map_values({e})::varchar',f'{e}[{k}]::varchar',f'map_keys({e})[1]::varchar']
    elif pa.types.is_list(t):
        out+=[f'len({e})',f'{e}[1]::varchar',f'{e}[-1]::varchar',f'{e}[{rnd.randrange(9)}]::varchar']
        vt=t.value_type
        if vt in(pa.int32(),pa.int64()): out+=[f'list_contains({e},{rnd.randrange(-50,50)})',f'{e}[1]+1']
        if vt==pa.string(): out+=[f"list_contains({e},'b c')",f'upper({e}[1])']
        if pa.types.is_struct(vt): out+=[f'{e}[1].a::varchar']
        if pa.types.is_list(vt): out+=[f'{e}[1][2]::varchar']
    else:
        for f in t: out+=[f'{e}.{f.name}::varchar']
    return out
def lists(e,t):
    out=[]
    if pa.types.is_map(t): out+=[(f'map_keys({e})',t.key_type),(f'map_values({e})',t.item_type)]
    elif pa.types.is_list(t):
        out.append((e,t.value_type))
        out+=lists(f'{e}[1]',t.value_type)
    elif pa.types.is_struct(t):
        for f in t: out+=lists(f'{e}.{f.name}',f.type)
    return out
def unq(nm,n,cols):
    L=[x for c in cols for x in lists(c[0],c[1])]
    if not L: return None
    (e,t),(e2,t2)=rnd.choice(L),rnd.choice(L); a=rnd.randrange(n+1); w=rnd.choice(['1=1',f'id < {a}',f'id between {a} and {a+50}','id%7=3',f'id % 1000 = {a%1000}'])
    num=pa.types.is_integer(t) or pa.types.is_floating(t); xw=rnd.choice(['1=1','x is not null','o>1']+(['x>3']*3 if num else [])); m=rnd.choice(cols)[0]
    lim=rnd.choice([5,1000,1000000]); k=rnd.randrange(13)
    U=f'unnest({e}) with ordinality u(x,o)'
    if k==0: return f'select id,o,x::varchar as v from {nm}, {U} where {w} and {xw} order by id,o limit {lim}'
    if k==1: return f'select id,o,x::varchar as v from {nm} left join {U} on true where {w} order by id,o limit {lim}'
    if k==2: return f'select id,o,x::varchar as v,{m}::varchar as m from {nm} join {U} on {xw} where {w} order by id,o limit {lim}'
    if k==3: return f'select x::varchar as v,count(*) as n,sum(id) as s,min(o) as o from {nm} cross join {U} where {w} group by 1 order by 3,2,4,1'
    if k==4: return f'select count(*) as n,count(x) as c,count(distinct x) as d,sum(id) as s from {nm}, {U} where {w} and {xw}'
    if k==5: return f'select id,unnest({e})::varchar as v,unnest({e2})::varchar as y from {nm} where {w} order by id,v,y'
    if k==6: return f'select v::varchar as v,count(*) as n,sum(id) as s from (select id,unnest({e}) as v from {nm} where {w}) group by 1 order by 3,2,1'
    if k==7: return f'select unnest({e})::varchar as v,count(*) as n from {nm} where {w} group by 1 order by 2,1'
    if k==8: return f'select a.id,o,x::varchar as v from {nm} a join {nm} b on a.id=b.id, unnest(a.{e}) with ordinality u(x,o) where a.{w if w!="1=1" else "id>=0"} order by a.id,o limit {lim}' if '(' not in e else None
    if k==9: return f'select id,o,row_number() over (partition by id order by o desc) as r from {nm}, {U} where {w} order by id,o limit {lim}'
    if k==10: return f'select count(*) as n,sum(p.id) as s from (select id,x from {nm}, {U} where {w}) p join (select id,x from {nm}, {U} where id<{rnd.randrange(300)}) q on p.x=q.x'
    if k==11:
        nest=lists('x',t)
        if not nest: return None
        return f'select id,o,p,y::varchar as v from {nm}, {U}, unnest({nest[0][0]}) with ordinality z(y,p) where {w} order by id,o,p limit {lim}'
    return f'select id,(select count(*) from {nm} where id<5) as q,x::varchar as v from {nm}, unnest({e}) u(x) where {w} order by id,v limit {lim}'
def corr(nm,n,cols):
    L=[x for c in cols for x in lists(c[0],c[1])]
    if not L: return None
    (e,t),(e2,t2)=rnd.choice(L),rnd.choice(L); a=rnd.randrange(n+1); w=rnd.choice(['1=1',f'id < {a}',f'id between {a} and {a+50}','id%7=3',f'id % 1000 = {a%1000}'])
    num=pa.types.is_integer(t) or pa.types.is_floating(t); I=pa.types.is_integer(t)
    F=['x is not null','o>1','o>id%3','1=1','x is null']+(['x>3','x>id%40-20','x<>id%9']*2 if num else []); f=rnd.choice(F)
    U=f'unnest({e}) with ordinality u(x,o)'; V=f'unnest({e2}) with ordinality v(y,p)'
    A=rnd.choice(['count(*)','count(x)','min(o)','max(o+id%5)','count(distinct x)','sum(o)','min(x::varchar)']+(['sum(x)','max(x)','sum(x)+count(*)','sum(x*(id%3))'] if I else [])); S=f'(select {A} from {U} where {f})'
    k=rnd.randrange(12); lit=f'{rnd.randrange(-9,30)}'; lim=rnd.choice([5,1000,1000000])
    if k==0: return f'select id,{S} as s from {nm} where {w} order by id limit {lim}'
    if k==1: return f'select id,{S} as s,(select count(*) from {V} where p<3) as n from {nm} where {w} order by id'
    if k==2: return f'select count(*) as n,sum(id) as s from {nm} where {w} and {rnd.choice(["","not "])}exists(select 1 from {U} where {f})'
    if k==3 and I: return f'select count(*) as n,sum(id) as s from {nm} where {w} and {rnd.choice([lit,"id%30","id"])} {rnd.choice(["in","not in"])} (select x from {U} where {f})'
    if k==4 and I: return f'select id,{rnd.choice([lit,"id%30","nullif(id%5,2)"])} {rnd.choice(["in","not in"])} (select x from {U} where {f}) as e from {nm} where {w} order by id'
    if k==5: return f'select id,exists(select 1 from {U} where {f}) as e from {nm} where {w} order by id'
    if k==6: return f'select id,o,x::varchar as v from {nm} left join {U} on {f} where {w} order by id,o limit {lim}'
    if k==7: return f'select {S} as s,count(*) as n,sum(id) as i from {nm} where {w} group by 1 order by 3,2,1'
    if k==8: return f'select id from {nm} where {w} and coalesce({S}::varchar,\'z\') <> \'1\' order by id'
    if k==9: return f'select id,(select count(*) from {U} join {V} on o=p) as s from {nm} where {w} order by id'
    if k==10: return f'select a.id,o,b.id as b from {nm} a, {U.replace("unnest(","unnest(a.")} {rnd.choice(["left join","join"])} {nm} b on b.id=o+{rnd.randrange(5)} where a.id<{rnd.randrange(n+1)} order by 1,2,3' if '(' not in e else None
    if k==11: return f'select id,(select count(*) from (select distinct x from {U} where {f}) q) as s from {nm} where {w} order by id'
def made(nm,n,cols):
    cn,t,_,_=rnd.choice(cols); cm=rnd.choice(cols)[0]; a=rnd.randrange(n+1); w=rnd.choice(['1=1',f'id < {a}',f'id between {a} and {a+50}','id%7=3',f'id % 1000 = {a%1000}'])
    L=lists(cn,t); e,et=(rnd.choice(L) if L else (cn,None)); i=lambda:rnd.choice(['1','2','3','-1','-2','0','id%4','-5','9','id%3-1','null']); lim=rnd.choice([5,1000,1000000]); d=rnd.choice(['',' desc',' nulls first',' desc nulls first'])
    sub=lambda c:f'(select {c} from {nm} where id={rnd.randrange(n)})'
    k=rnd.randrange(14)
    if k==0: return f'select id,{cn}::varchar as v from {nm} where {w} order by {cn}{d},id limit {lim}'
    if k==1 and L: return f'select id,{e}[{i()}:{i()}]::varchar as v,{e}[:{i()}]::varchar as x,{e}[{i()}:]::varchar as y from {nm} where {w} order by id'
    if k==2: return f'select min({cn})::varchar as v,max({cn})::varchar as x,min({e})::varchar as y,count(*) as n from {nm} where {w}'
    if k==3: return f'select id%5 as g,min({cn})::varchar as v,max({e})::varchar as x from {nm} where {w} group by 1 order by 1'
    if k==4: return f"select count(*) as n,sum(id) as s from {nm} where {w} and {cn} {rnd.choice(['<','<=','>','>=','=','<>'])} {sub(cn)}"
    if k==5: return f'select id,[{cn},{cn}]::varchar as v,{{\'a\':{cm},\'b c\':id}}::varchar as x from {nm} where {w} order by id limit {lim}'
    if k==6 and L: return f'select id,({e}||{e})::varchar as v,list_append({e},{e}[1])::varchar as x,list_prepend({e}[-1],{e})::varchar as y from {nm} where {w} order by id'
    if k==7: return f'select id,row_number() over (partition by id%3 order by {cn}{d},id) as r,(max({cn}) over (partition by id%11))::varchar as v from {nm} where {w} order by id limit {lim}'
    if k==8: return f'select distinct {cn}::varchar as v from (select distinct {cn} from {nm} where {w} order by {cn} limit 20) order by 1'
    if k==9: return f'select id,greatest({cn},{sub(cn)})::varchar as v,coalesce({cn},{sub(cn)})::varchar as x from {nm} where {w} order by id limit {lim}'
    if k==10: return f'select id from {nm} where {w} order by [{cn}],{{\'x\':id}} desc limit {lim}'
    if k==11: return f'select m[id%3]::varchar as v,count(*) as n from (select id,map([0,1],[{cn},{sub(cn)}]) as m from {nm} where {w}) group by 1 order by 2,1'
    if k==12: return f'select [id,null,id*2]=[{a},null,{2*a}] as v,count(*) as n,sum(list_append([id],2.5)[1]) as s from {nm} where {w} group by 1 order by 1'
    if k==13: return f'select id,unnest([id,id+1,null]) as u,{e}::varchar as v from {nm} where {w} order by id,u limit {lim}'
def kept(nm,n,cols):
    # stored values that are passed on, taken apart and read by lambdas
    L=[x for c in cols for x in lists(c[0],c[1])]
    if not L: return None
    (e,t),(e2,t2)=rnd.choice(L),rnd.choice(L); cn,ct,_,_=rnd.choice(cols); a=rnd.randrange(n+1); w=rnd.choice(['1=1',f'id < {a}',f'id between {a} and {a+50}','id%7=3',f'id % 1000 = {a%1000}'])
    num=pa.types.is_integer(t); lim=rnd.choice([5,1000,1000000]); x=rnd.choice(exprs('x',t) if pa.types.is_nested(t) else ['x::varchar','x is null',"coalesce(x::varchar,'-')||id"])
    f=rnd.choice(['x is not null','i > 1','(i + id) % 2 = 0',f'x::varchar = {e}[1]::varchar',f'i < len({e2})']+(['x > 3','x % 3 = id % 3'] if num else []))
    k=rnd.randrange(20)
    if k==0: return f'select id,list_filter({e}, lambda x, i: {f})::varchar as v from {nm} where {w} order by id limit {lim}'
    if k==1: return f'select id,list_transform({e}, lambda x, i: {x})::varchar as v from {nm} where {w} order by id limit {lim}'
    if k==2: return f'select id,[{x} for x, i in {e} if {f}]::varchar as v from {nm} where {w} order by id limit {lim}'
    if k==3 and num: return f'select id,list_reduce({e}, lambda s, x: coalesce(s,1) * 2 + coalesce(x,id) % 5, {rnd.choice(["0","id","len("+e2+")"])}) as v from {nm} where {w} order by id'
    if k==4 and num: return f'select id,list_reduce({e}, lambda s, x, i: greatest(s,x) + i) as v from {nm} where {w} and len({e}) > 0 order by id'
    if k==5: return f'select id,l[1]::varchar as v,len(l) as n,l::varchar as y from (select id,{e} as l from {nm} where {w}) where len(l) > {rnd.randrange(3)} order by id limit {lim}'
    if k==6: return f'select a.id,a.{e}[1]::varchar as v,len(b.{e}) as n,a.{cn}::varchar as y from {nm} a join {nm} b on a.id=b.id+{rnd.randrange(3)} where a.id<{a} order by 1 limit {lim}' if '(' not in e else None
    if k==7: return f'select id,{x} as v from {nm} {rnd.choice(["left join","join"])} unnest({e}) u(x) on {rnd.choice(["true","x is not null"])} where {w} order by id,v limit {lim}'
    if k==8: return f'select id,(case when id%3=0 then {cn} when id%3=1 then null else {cn} end)::varchar as v,coalesce({e},{e})::varchar as y from {nm} where {w} order by id limit {lim}'
    if k==9: return f'select len({e}) as g,{e2}[1]::varchar as h,count(*) as n,sum(id) as s from {nm} where {w} group by 1,2 order by 4,3,1,2'
    if k==10: return f'select count(*) as n,sum(id) as s from {nm} where {w} and len({e}) = {rnd.randrange(4)} and {e2}[1] is not null'
    if k==11: return f'select id,list_contains({e},{e}[2]) as v,{e} = {e} as y from {nm} where {w} order by id limit {lim}'
    if k==12: return f'select id,count(x) as n,max(x::varchar) as v from {nm}, unnest({e}) u(x) where {w} group by id order by id'
    if k==13: return f'select id,list_transform({e}, lambda x: list_transform({e2}, lambda y: x::varchar || y::varchar))::varchar as v from {nm} where {w} order by id limit 300'
    # filters only look for what is true, so an unknown one has to count as false
    # lists that are made and taken apart again
    g=lambda:rnd.choice([e,e,f'{e}[{rnd.choice(["2:",":2","-2:","id%3:",":-2","2:id%5"])}]',f'({e} || {e})',f'list_filter({e}, lambda x, i: {f})',f'list_transform({e}, lambda x, i: x)']+([f'[id, {e}[1], null]',f'[{e}[2]]',f'list_transform({e}, lambda x, i: x + i)'] if num else []))
    if k==16: return f'select id,len({g()}) as n,({g()})[2]::varchar as v,({g()})[-1]::varchar as y from {nm} where {w} order by id limit {lim}'
    if k==17: return f'select id,list_zip({g()},{g()},{e2})[{rnd.choice([1,2,-1])}]::varchar as v,len(list_zip({g()},{g()},true)) as n from {nm} where {w} order by id limit {lim}'
    if k==18: return f'select count(*) as n,sum(len(l)) as s,count(l[1]) as c from (select id,({g()} || {g()}) as l from {nm} where {w}) where len(l) > {rnd.randrange(4)} or l[1] is null'
    if k==19: return f'select id,x::varchar as v from {nm}, unnest({g()}[{rnd.choice(["1:","2:",":3"])}]) u(x) where {w} order by id,v limit {lim}'
    if k>=14: return f'select count(*) as n,sum(id) as s from {nm} where {rnd.choice(["","not "])}list_contains({e},{rnd.choice([e+"[1]",e+"[2]",e2+"[1]" if t2==t else e+"[-1]"])}) {rnd.choice(["and","or"])} {rnd.choice(["len("+e2+") = 1",e2+"[1] is null",cn+" is null","id%5=1"])}'
both=0; bad=0; UN=os.environ.get('UN')
for i in range(NQ):
    nm,n,cols,mode=rnd.choice(tabs); a=rnd.randrange(n+1); w=rnd.choice(['1=1',f'id < {a}',f'id >= {a}',f'id = {a}',f'id between {a} and {a+50}','id%7=3',f'id % 1000 = {a%1000}'])
    xs=[]
    for _ in range(rnd.randrange(1,4)):
        cn,t,_,_=rnd.choice(cols); xs.append(rnd.choice(exprs(cn,t)))
    k=rnd.random(); cn=rnd.choice(cols)[0]
    if k<.15:
        sub=lambda:f'(select {cn} from {nm} where id={rnd.randrange(n)})'
        c=rnd.choice([f'{cn} = {sub()}',f'{cn} <> {sub()}',f'{cn} = {sub()} or {cn} = {sub()}',f'{cn} in ({sub()},{sub()})',f'{cn} not in ({sub()},{sub()})',f'{cn} is distinct from {sub()}',f'{cn} in (select {cn} from {nm} where id<{rnd.randrange(50)})',f'coalesce({cn},{sub()}) = {sub()}',f'{cn} not in (select {cn} from {nm} where id<9 and {cn} is not null)'])
        q=f'select count(*) as n,sum(id) as s,min({sub()}::varchar) as v from {nm} where {c}'
    elif k<.55: q=f"select id,{','.join(f'{x} as x{j}' for j,x in enumerate(xs))} from {nm} where {w} order by id limit {rnd.choice([5,500,100000])}"
    elif k<.8: q=f"select {xs[0]} as k,count(*) as n,sum(id) as s from {nm} where {w} group by 1 order by 3,2,1"
    elif k<.9: q=f"select count(distinct {cols[0][0]}) as d,count({cols[1][0]}) as n from {nm} where {w}"
    else: q=f"select count(*) as n,sum(a.id) as s from {nm} a join {nm} b on a.{cols[0][0]}=b.{cols[0][0]} and a.id=b.id where a.{w if w!='1=1' else 'id>=0'}"
    if UN:
        q=None
        while q is None: nm,n,cols,mode=rnd.choice(tabs); q={'2':corr,'3':made,'4':kept}.get(UN,unq)(nm,n,cols)
    r=ask(q)
    try: want=con.execute(q).fetchall()
    except Exception as e: want=str(e)
    if r.returncode or isinstance(want,str):
        if (r.returncode!=0)!=isinstance(want,str): bad+=1; print('ERR',mode,q,'\n  ours',r.stderr[:300],'\n  theirs',str(want)[:200]) if bad<8 else 0
        both+=1
        continue
    N=lambda x: 'NULL' if x is None else ('true' if x else 'false') if isinstance(x,bool) else str(x)
    got=list(csv.reader(io.StringIO(r.stdout,newline='')))[1:]
    want=[[N(v) for v in y] for y in want]
    if got!=want:
        bad+=1
        if bad<8:
            d=next((i for i in range(min(len(got),len(want))) if got[i]!=want[i]),-1); print('BAD',mode,q,'\n ',len(want),len(got),'row',d,'\n  want',want[d:d+1] if want else '','\n  got ',got[d:d+1] if got else '')
print(NQ,'queries',bad,'wrong',both,'refused by both')
sys.exit(bool(bad))
