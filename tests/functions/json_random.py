# json_random.py BINARY SEED N [REGEX]: random calls of JSON functions, operators and casts over random JSON, iceblood against DuckDB: answers, nulls and errors.
# Calls that fail for some row are asked again for single rows, so that errors are compared one by one.
import random,subprocess,sys,os,tempfile,duckdb,csv,io,collections,json,re,shutil
from concurrent.futures import ThreadPoolExecutor
csv.field_size_limit(10**9)
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); ONLY=sys.argv[4] if len(sys.argv)>4 else ''
R=random.Random(SEED); ROWS=60
KEYS=['a','b','c','a b','','é','a"q','0','A','x.y','日','$','*','n\\m']
NUMS=['0','1','-1','2','42','-0','1.5','-2.25','0.1','1e3','1E-7','1e21','1e22','123456789012345678','18446744073709551615','18446744073709551616','-9223372036854775808','-9223372036854775809','12345678901234567890123','1.0','100.00','0.30000000000000004','3.14159265358979','5e-324','1.7976931348623157e308','0e5','2.50','99999999999999999','NaN','-Infinity','Infinity','Inf','nan']
TEXTS=['"a"','"x"','""','"é"','"\\u00e9"','"\\n\\t"','"a\\"b"','"\\/"','"/"','"\\ud83d\\ude00"','"1"','"1.5"','"true"','"2020-01-31"','"2020-01-31 10:20:30"','"null"','"\\u0001"','"b\\\\"','"[1]"','"日本"']
def blank(): return R.choice(['','','','',' ','\n ','\t'])
def key(): return json.dumps(R.choice(KEYS[:4]) if R.random()<.7 else R.choice(KEYS),ensure_ascii=R.random()<.5)
def value(d):
    r=R.random()
    if d==0 or r<.45: return R.choice([lambda:R.choice(NUMS[:12]),lambda:R.choice(NUMS),lambda:R.choice(TEXTS),lambda:R.choice(TEXTS),lambda:R.choice(['true','false','null'])])()
    n=R.choice([0,1,2,2,3,4])
    if r<.7: return '['+blank()+(','+blank()).join(value(d-1)+blank() for _ in range(n))+']'
    return '{'+blank()+(','+blank()).join(key()+blank()+':'+blank()+value(d-1)+blank() for _ in range(n))+'}'
def broken():
    s=value(2); k=R.random()
    if k<.3 and s: i=R.randrange(len(s)); return s[:i]
    if k<.6: i=R.randrange(len(s)+1); return s[:i]+R.choice('{}[],:"\\x01-.')+s[i:]
    return R.choice(['','  ','nope','{a:1}','[1,]','{"a":1,}',"'a'",'01','1.','.5','+1','"\t"','"\\x"','"\\ud800"','[1 2]','{"a" 1}','nul','tru','1 2','[1]]','--1','1e','/*c*/1','"a','\ufeff1'])
rows=[(i,None if R.random()<.05 else value(3),None if R.random()<.05 else value(2),None if R.random()<.1 else (broken() if R.random()<.5 else value(2)),
  None if R.random()<.1 else R.choice(['a','b','$.a','$.b.a','$[0]','$[1]','$.a[0]','/a','/a/0','/0','$','$."a b"','a b','','$[-1]','$[#-1]','c']),
  None if R.random()<.1 else R.randrange(-3,4), None if R.random()<.1 else R.choice([0.0,1.5,-2.25,1e21,1e-7,float('nan'),float('inf'),123456.789]),
  None if R.random()<.1 else R.choice(['a','b','é','q"q','\n','']), R.random()<.5) for i in range(ROWS)]
w=tempfile.mkdtemp(prefix='iceblood-json-')
import pyarrow as pa
from pyiceberg.catalog.sql import SqlCatalog
sch=pa.schema([('id',pa.int64()),('j',pa.string()),('k',pa.string()),('bad',pa.string()),('p',pa.string()),('n',pa.int64()),('d',pa.float64()),('s',pa.string()),('ok',pa.bool_())])
tab=pa.Table.from_pydict({f.name:[r[i] for r in rows] for i,f in enumerate(sch)},schema=sch)
cat=SqlCatalog('x',uri=f'sqlite:///{w}/cat.db',warehouse=f'file://{w}'); cat.create_namespace('m')
ice=cat.create_table('m.f',sch,location=f'file://{w}/f'); ice.append(tab)
shutil.copy(ice.metadata_location.replace('file://',''),f'{w}/f/metadata/v1.metadata.json'); open(f'{w}/f/metadata/version-hint.text','w').write('1')
def fresh():
    global con
    con=duckdb.connect(); con.execute("set threads=1; set timezone='UTC'"); con.execute('create table f as from tab')
fresh()
def q(s): return "'"+s.replace("'","''")+"'"
def js(d=1):
    r=R.random()
    if r<.5: return R.choice(['j','k'])
    if r<.75: return R.choice(['j::json','k::json'])
    if r<.85: return q(value(2))
    if r<.88 or d==0: return R.choice(['null','bad'])
    return '('+fill(R.choice(MAKES),0)+')'
def path(d=1):
    return R.choice([lambda:q(R.choice(['$','$.a','$.b','$.a.b','$.a[0]','$[0]','$[1].a','$[-1]','$[#-1]','$[#-2].a','$."a b"','a','b','c','0','/a','/a/0','/0/a','/a~1b','','$.x.y','$."x.y"','$.é','$[#]','/','a b','$.a.a.a']))]*4
      +[lambda:'p',lambda:q(R.choice(['$.*','$[*]','$.a.*','$[*].a','$.a[*]','$.**','$**.a','$[*][*]','$.*.b','$.**.a']))]
      +[lambda:q(R.choice(['$[','$.','$[a]','a"b','$[1','$x','$..a','$[-0]','$."a','$[#+1]','$.*x','null']))]*(R.random()<.3)+[lambda:'['+','.join(q(R.choice(['a','$.b','$[0]','/a','$'])) for _ in range(R.randrange(1,4)))+']']*(d>0))()
def idx(d=1): return R.choice(['n','0','1','-1','2','5'])
def plain(d=1): return R.choice(['n','d','s','ok','null',"date '2020-01-02'","timestamp '2020-01-02 03:04:05.5'",'1.5','n::decimal(9,2)','d::float8','[n,1]','[s,null]',"{'a':n,'b':s}","[{'x':d}]",'map{coalesce(n,9):s}',"map{'k':[ok]}",'j::json','[json(k)]','true','2','\'x\'','[]',"time '10:20:30'","'a\\xFF'::blob","{'a b':{'c':null}}",'12345678901234567890.5::decimal(30,3)'])
KIND=['BIGINT','BIGINT','INTEGER','TINYINT','USMALLINT','UINTEGER','DOUBLE','VARCHAR','BOOLEAN','DATE','TIMESTAMP','JSON','DECIMAL(9,2)','DECIMAL(25,3)']
def shape(d=2):
    r=R.random()
    if d==0 or r<.55: return json.dumps(R.choice(KIND+['NULL']))
    if r<.75: return '['+shape(d-1)+']'
    if r<.95: ks=R.sample(['a','b','c','a b'],R.randrange(1,4)); return '{'+','.join(json.dumps(k)+':'+shape(d-1) for k in ks)+'}'
    return '"MAP(VARCHAR,'+R.choice(KIND[:12])+')"'
def typ(d=1): return R.choice(KIND+['BIGINT[]','VARCHAR[]','JSON[]','DOUBLE[][]','STRUCT(a BIGINT)','STRUCT(a VARCHAR, b JSON)','MAP(VARCHAR,JSON)','MAP(VARCHAR,BIGINT)','STRUCT(a BIGINT)[]','TINYINT[]','STRUCT(a INTEGER, b UTINYINT)','MAP(VARCHAR,SMALLINT)'])
MAKES=['json_extract({j},{p})','{j}->{p}','json_merge_patch({j},{j})','json_set({j},{p},{j})','to_json({x})','json_array({x},{x})',"json_object('a',{x},'b',{x})",'json({j})']
CALLS=MAKES+['json_extract_path({j},{p})','json_extract_string({j},{p})','{j}->>{p}','json_extract_path_text({j},{p})','json_value({j},{p})','json_extract({j},{i})','{j}->{i}','{j}->>{i}','json_extract_string({j},{i})','{j}->{p}->>{p}','{j}->{p}->{i}->>{p}',
 'json_exists({j},{p})','json_type({j})','json_type({j},{p})','json_array_length({j})','json_array_length({j},{p})','json_keys({j})','json_keys({j},{p})','len(json_keys({j}))','json_keys({c})[{i}]','json_keys({j}->{p})[2]',"list_contains(json_keys({j}),'a')",'len(json_keys(bad))','json_valid(bad)','json_valid({j})','json_contains({j},{j})','json_contains(j,\'1\')','json_contains(j,json_extract(j,p))','json_structure({j})',
 'json_pretty({j})','json_normalize({j})','json_strip_nulls({j})','json_merge_patch({j},{j},{j})','json_deep_merge({j},{j})','json_deep_merge({j},{j},{j})','json_merge_patch_diff({j},{j})','json_merge_patch(j,json_merge_patch_diff(j,k))','json_insert({j},{p},{j})','json_replace({j},{p},{j})','json_remove({j},{p})',
 "json_object(s,{x})","json_object({x},{x})",'json_quote({x})','json_array({x},{x},{j})','array_to_json([n,{i}])',"row_to_json({'v':{x},'w':{x}})",'to_json([{x},{x}])',"to_json({'v':{x}})",'bad::json','{j}::json::{t}','({j}->{p})::{t}','({j}->>{p})::{k}',
 'from_json({j},{f})','from_json({j},{f})','from_json({j},{f})','json_transform({j},{f})','from_json_strict({j},{f})','json_transform_strict({j}->{p},{f})','from_json({j},json_structure(\'{"a":[1,"x"],"b":null}\'))','(j::json).a','(k::json)[0]',"(j::json)['a']",'j::json = k::json','j::json < k','j::json::varchar','{x}::json',
 "j::json || 'x'",'length(j::json)','case when ok then j::json else k end','coalesce(j::json->\'a\',{x})','j::json in (k::json,\'1\')','[j::json,k]','upper(j::json)',"j::json like '%a%'",'greatest(j::json,k::json)','json_array(j::json,k)','nullif(j::json,k::json)']
def fill(t,d=1):
    f={'j':js,'p':path,'i':idx,'x':plain,'f':lambda d:q(shape()),'t':typ,'c':lambda d:R.choice(['j','k','j::json','k::json','json(j)',"j->'a'"]),'v':lambda d:q(value(3)),'l':lambda d:q(R.choice(['$','$.a','$.b','a','$[0]','/a','$[-1]','$.a[0]','$.*','$.a b','','$.x.y'])),'k':lambda d:R.choice(['VARCHAR','JSON','JSON[]'])}
    return re.sub(r'\{([jpixftkcvl])\}',lambda m:f[m[1]](d),t)
# Whole queries: aggregates and table functions. They start with SELECT and give any columns.
WHOLE=['select id, unnest(json_keys({j})) x from f order by 1, 2','select x, count(*) c from (select unnest(json_keys({c})) x from f) group by 1 order by 1','select ok, count(x) c, min(x) lo from (select ok, unnest(json_keys({j}->{p})) x from f where n > 0) group by 1 order by 1 nulls first',
 'select n g, json_group_array({x}) x from f group by 1 order by 1','select n g, json_group_array({j}) x from f group by 1 order by 1','select json_group_array(s) x from (select * from f order by id)',
 "select n g, json_group_object('k'||id,{x}) x from f group by 1 order by 1",'select n g, json_group_object(id,{j}) x from f group by 1 order by 1','select n g, json_group_array(j->{p}) x from f where ok group by 1 order by 1',
 'select n g, json_group_structure({j}) x from f group by 1 order by 1','select json_group_structure({j}) x from f','select json_group_structure(j) x from f where ok',
 'select f.id, e.key, e.value, e.type, e.atom, e.id eid, e.parent, e.fullkey, e.path from f, json_each({c}) e order by f.id, e.id','select f.id, e.key, e.value, e.type, e.atom, e.id eid, e.parent, e.fullkey, e.path from f, json_tree({c}) e order by f.id, e.id',
 'select f.id, e.key, e.value, e.type, e.atom, e.id eid, e.parent, e.fullkey, e.path from f, json_each({c},{l}) e order by f.id, e.id','select f.id, e.key, e.value, e.type, e.atom, e.id eid, e.parent, e.fullkey, e.path from f, json_tree({c},{l}) e order by f.id, e.id',
 'select key, count(*) c from f, json_tree({c}) group by 1 order by 1 nulls first','select f.id, count(e.id) c from f left join json_each({c}) e on true group by 1 order by 1','select * from json_tree({v}) order by id','select * from json_each({v},{l}) order by id',
 'select json_type(j) t, count(*) c, min(j::json) lo, max(k::json) hi from f group by 1 order by 1 nulls first','select distinct json_type(j,{p}) x from f order by 1 nulls first','select id, j->{p} x from f order by j::json, id','select j::json x, count(*) c from f group by 1 order by 1 nulls first',
 'select a.id, b.id bid from f a join f b on a.j::json->>{p} = b.k::json->>{p} order by 1, 2','select id from f where j->>{p} is not null and json_type(k) = \'OBJECT\' order by 1','select id, (select count(*) from json_each(f.j::json)) c from f order by 1']
ALL=[c for c in CALLS+WHOLE if re.search(ONLY,c)]
exprs=[(t,fill(t)) for t in (ALL[i%len(ALL)] for i in range(N))]
def sql(e,row=None):
    if e.startswith('select '): return e if row is None else e.replace('from f','from (select * from f where id=%d) f'%row).replace('join f b','join (select * from f) b')
    return f"select id, case when x is null then 'null' else '<'||hex(x::varchar)||'>' end from (select id, {e} as x from f{'' if row is None else f' where id={row}'}) order by id"
def ours(e,row=None):
    p=subprocess.run([B,'--folder',w,sql(e,row)],capture_output=True,timeout=60)
    if p.returncode or not p.stdout: return 'ERR '+p.stderr.decode()[:300]
    rows=list(csv.reader(io.StringIO(p.stdout.decode(),newline='')))[1:]
    return ['|'.join(r) for r in rows] if e.startswith('select ') else [r[1] for r in rows]
def duck(e,row=None):
    try:
        if e.startswith('select '):
            names=[c[0] for c in con.execute('describe '+sql(e,row)).fetchall()]
            return ['|'.join('NULL' if v is None else v for v in r) for r in con.execute('select '+','.join(f'"{c}"::varchar' for c in names)+' from ('+sql(e,row)+')').fetchall()]
        return [r[1] for r in con.execute(sql(e,row)).fetchall()]
    except Exception as x:
        if 'FATAL' in str(x): fresh() # some calls bring DuckDB 2.0.1 down
        return 'ERR '+str(x)[:300].replace('\n',' ')
def said(x): return x if not re.fullmatch('<([0-9A-F][0-9A-F])*>',x) else bytes.fromhex(x[1:-1]).decode(errors='replace')
# DuckDB doesn't indent numbers that it keeps as text (more digits than a double holds); ours are indented.
def flat(x): return re.sub(r'\n +(?=-?(\d|Inf|nan|NaN))','\n',said(x))
def known(e,o,d):
    if isinstance(o,str) and ('has both' in o or "can't become" in o): return True # text compared with a list, structs with other fields in one list, a list as a number: not JSON's business
    if isinstance(o,str) and "Input: \"x\"" in o and "'x'" in e: return True # a constant that isn't JSON is an error even if no row needs it
    if isinstance(o,str): return ('wildcard' in o or 'JSON path error' in o) and set(d)=={'null'} # a wrong constant path is wrong even if no row gets that far
    if isinstance(d,str): return 'FATAL' in d or 'Input: "[' in d and ("['" in e or 'NULL' in d) or 'Malformed' in d and 'bad' in e # null before broken JSON; and it writes a list with nulls as [NULL], which its own reader refuses
    return 'json_pretty' in e and list(map(flat,o))==list(map(flat,d)) or [said(x) for x in o]==[said(x).replace('NULL','null') for x in d]
bad=0;skipped=0;ok=collections.Counter();errs=collections.Counter();seen=collections.Counter()
def report(t,e,o,d,row=None):
    global bad
    bad+=1; seen[t]+=1
    if seen[t]>2 or sum(1 for v in seen.values() if v)>30: return
    if isinstance(o,str) or isinstance(d,str): print('BAD',e,'' if row is None else f'| row {rows[row]}','| ours',o if isinstance(o,str) else 'ok '+str([said(x) for x in o[:3]]),'| duck',d if isinstance(d,str) else 'ok '+str([said(x) for x in d[:3]])); return
    i=next(i for i in range(max(len(d),len(o))) if i>=len(o) or i>=len(d) or o[i]!=d[i]); print('BAD',e,'| row',rows[i if row is None else row] if t in CALLS else i,'| ours',said(o[i]) if i<len(o) else None,'| duck',said(d[i]) if i<len(d) else None)
pick=random.Random(SEED+1)
def one(x):
    o=ours(x[1])
    if isinstance(o,str): return o,[(r,ours(x[1],r)) for r in pick.sample(range(ROWS),5)]
    return o,[]
with ThreadPoolExecutor(3) as ex:
    for (t,e),(o,single) in zip(exprs,ex.map(one,exprs)):
        d=duck(e)
        if not isinstance(o,str) or not isinstance(d,str):
            if o==d: ok[t]+=1
            elif known(e,o,d): skipped+=1
            else: report(t,e,o,d)
            continue
        errs[t]+=1
        for r,x in single:
            y=duck(e,r)
            if isinstance(x,str) and isinstance(y,str) or x==y:
                if not isinstance(x,str): ok[t]+=1
                continue
            if known(e,x,y): skipped+=1; continue
            report(t,e,x,y,r); break
shutil.rmtree(w)
print('seed',SEED,'calls',N,'bad',bad,'known',skipped,'fail in both',sum(errs.values()),'never answered:',[t for t in ALL if not ok[t] and not seen[t]])
sys.exit(1 if bad else 0)
