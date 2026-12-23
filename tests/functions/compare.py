# compare.py BINARY SEED N [text|...]: random calls of scalar functions through iceblood and DuckDB, answers, nulls and errors.
import random,subprocess,sys,os,tempfile,duckdb,csv,io,collections
from concurrent.futures import ThreadPoolExecutor
csv.field_size_limit(10**9); LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/lake'
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); SETS=sys.argv[4].split(',') if len(sys.argv)>4 else ['text']
R=random.Random(SEED); con=duckdb.connect(); con.execute("set threads=1; set timezone='UTC'"); con.execute(f"create table f as from '{LAKE}/f.parquet'")
def q(s): return "'"+s.replace("'","''")+"'"
WORDS=['a','ab','b',',',' ','','é','日','abcab','a,b,c','/a/b.c','xyz','e\u0301','👨‍👩‍👧','\u00a0','aé','  a ','a%20b+c','41','6g','0110','YWJj','YWI=','YQ==']
def text(d=1):
    r=R.random()
    if r<.62: return R.choice(['s','s','t','u','l'])
    if r<.9: return q(R.choice(WORDS))
    if r<.93 or d==0: return 'null'
    return call('t',d-1)
def num(d=1):
    r=R.random()
    if r<.5: return R.choice(['n','n','m'])
    if r<.55: return 'w'
    if r<.95: return str(R.randrange(-4,9))
    return R.choice(['null','5000000000','-5000000000','9223372036854775807'])
def small(d=1): return R.choice(['n','m','m','3','0','2','7','-1'])
def dbl(d=1): return R.choice(['d','e','0.5','1','n','null'] if R.random()<.5 else ['d','e'])
def blob(d=1): return R.choice(['b','b','b',"encode(s)","'a\\xFF'::blob","'abc'"])
def guard(c,x): return f"case when {c} then {x} end"
TEXT={
 't':['left({t},{i})','right({t},{i})','reverse({t})','repeat({t},{k})','lpad({t},{k},{t})','rpad({t},{k},{t})','lpad(s,{i},coalesce(nullif({t},\'\'),\'x\'))','translate({t},{t},{t})','trim({t})','ltrim({t})','rtrim({t})','trim({t},{t})','ltrim({t},{t})','rtrim({t},{t})',
  'overlay({t} placing {t} from {i})','overlay({t} placing {t} from {i} for {i})','split_part({t},{t},{i})','split_part(s,u,{i})','split_part(l,\',\',{i})','chr({i})','chr(abs(n)*100+m)','hex({t})','bin({t})','hex({b})','url_encode({t})','url_decode(s)','url_decode({t})','regexp_escape({t})',
  'left_grapheme({t},{i})','right_grapheme({t},{i})','substring_grapheme({t},{i},{i})','substring_grapheme({t},{i})','substring({t},{i},{i})','substring({t},{i})','substring({t} from {k} for {k})','substring({t} for {i})',
  'md5({t})','sha1({t})','sha256({t})','md5({b})','sha256({b})','parse_filename({t})','parse_filename({t},{o})','parse_filename({t},{o},{p})','parse_filename({t},{p})','parse_dirname({t})','parse_dirname({t},{p})','parse_dirpath({t})','parse_dirpath({t},{p})',
  'concat_ws({t},{t},{t},{i})','concat_ws({t},{t},{r})','concat_ws({t},{i},{t},null,{t})','decode({b},\'replace\')','decode({b},\'ignore\')','decode({b})','decode(encode(s))','to_base64({b})','trim(both {t} from {t})','trim(leading from {t})','trim(trailing {t} from {t})','upper({t})','lower({t})','replace({t},{t},{t})',
  'concat({t},{t},{i},{r})','concat_ws(u,{t},w,d,day,ts,ok,b)','concat({t},{b},{i})','concat(day,{i})','hex({i})','hex(w)','bin(w)','bin({i})','format_bytes({i})','format_bytes(w)','formatReadableDecimalSize(w)','to_base(abs({i}),{k}+2)','to_base(abs(n),16,{k})','to_base(m,m+2,8)','bar({r},{r},{r})','bar({r},{r},{r},{k})','bar(d,-3,3,20)'],
 'i':['length({t})','strlen({t})','bit_length({t})','octet_length({b})','ascii({t})','unicode({t})','ord({t})','strpos({t},{t})','instr(l,{t})','position({t} in {t})','levenshtein({t},{t})','levenshtein(l,{t})','damerau_levenshtein({t},{t})','hamming({t},{t})','hamming(left(s,1),right(s,1))','hamming(rpad(coalesce(s,\'\'),9,\'x\'),rpad(coalesce(t,\'\'),9,\'y\'))','length_grapheme({t})'],
 'd':['jaccard({t},{t})','jaccard(s||\'a\',t||\'b\')','jaro_similarity({t},{t})','jaro_similarity(l,{t})','jaro_winkler_similarity({t},{t})','jaro_winkler_similarity(s,l,0.6)','jaro_similarity(s,t,e)'],
 'o':['starts_with({t},{t})','{t} ^@ {t}','contains({t},{t})','ends_with({t},{t})','prefix(s,{t})','suffix(s,{t})'],
 'b':['encode({t})','from_hex({t})','from_hex(hex(s))','unbin(bin(s))','unbin({t})','from_base64({t})','from_base64(to_base64(b))','repeat({b},{k})'],
 'l':['string_split({t},{t})','str_split(l,u)','string_split(l,{t})','parse_path({t})','parse_path({t},{p})'],
}
KINDS={'text':TEXT}
def fill(tpl):
    out='';i=0
    while i<len(tpl):
        if tpl[i]=='{' and i+2<len(tpl) and tpl[i+2]=='}':
            k=tpl[i+1]; out+={'t':text,'i':num,'k':small,'r':dbl,'b':blob,'o':lambda:R.choice(['ok','true','false','null::boolean']),'p':lambda:R.choice(["'system'","'forward_slash'","'backslash'","'both_slash'","'x'","u"])}[k](); i+=3
        else: out+=tpl[i]; i+=1
    return out
ALL=[(k,t) for s in SETS for k,v in KINDS[s].items() for t in v]
def call(kind,d=1): return fill(R.choice([t for k,t in ALL if k==kind]))
picks=[ALL[i%len(ALL)] for i in range(N)]
exprs=[(k,t,fill(t)) for k,t in picks]
def sql(k,e): return f"select id, case when x is null then 'null' else '<'||{'hex(x)' if k=='b' else 'hex(x)' if k=='t' else 'x::varchar'}||'>' end from (select id, {e} as x from f) order by id"
def ours(x):
    p=subprocess.run([B,'--warehouse',LAKE,sql(x[0],x[2])],capture_output=True,timeout=60)
    if p.returncode: return 'ERR '+p.stderr.decode()[:200]
    if not p.stdout: return "ERR no output "+p.stderr.decode()[:200]
    return [r[1] if len(r)>1 else r for r in csv.reader(io.StringIO(p.stdout.decode(),newline=''))][1:]
bad=0;errs=collections.Counter();ok=collections.Counter();seen=collections.Counter()
with ThreadPoolExecutor(3) as ex:
    for x,o in zip(exprs,ex.map(ours,exprs)):
        try: d=[r[1] for r in con.execute(sql(x[0],x[2])).fetchall()]
        except Exception as e: d='ERR '+str(e)[:160].replace('\n',' ')
        if isinstance(o,str) and isinstance(d,str): errs[x[1]]+=1; continue
        # DuckDB refuses these lengths and offsets, and some calls it can't choose a type for. We take them.
        if isinstance(d,str) and ('outside of supported range' in d or 'best candidate' in d): continue
        if o==d: ok[x[1]]+=1; continue
        bad+=1; seen[x[1]]+=1
        if seen[x[1]]==1 and len(seen)<25:
            if isinstance(o,str) or isinstance(d,str): print('BAD',x[2],'| ours',o if isinstance(o,str) else 'ok','| duck',d if isinstance(d,str) else 'ok')
            else:
                i=next(i for i in range(len(d)) if i>=len(o) or o[i]!=d[i]); print('BAD',x[2],'| row',con.execute(f'select s,t,u,n,m,d,b from f where id={i}').fetchall()[0],'| ours',o[i] if i<len(o) else None,'| duck',d[i])
never=[t for k,t in ALL if errs[t] and not ok[t] and not seen[t]]
print('calls',N,'bad',bad,'both fail',sum(errs.values()),'only ever failed:',never)
