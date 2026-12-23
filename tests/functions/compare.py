# compare.py BINARY SEED N [text|...]: random calls of scalar functions through iceblood and DuckDB, answers, nulls and errors.
import re,random,subprocess,sys,os,tempfile,duckdb,csv,io,collections
from concurrent.futures import ThreadPoolExecutor
csv.field_size_limit(10**9); LAKE=os.path.join(tempfile.gettempdir(),'iceblood-functions')+'/lake'
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); SETS=sys.argv[4].split(',') if len(sys.argv)>4 else ['text']
R=random.Random(SEED); broken=[]
def connect():
    c=duckdb.connect(); c.execute("set threads=1; set timezone='UTC'"); c.execute(f"create table f as from '{LAKE}/f.parquet'"); return c
con=connect()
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
UNITS="year quarter month week day hour minute second milliseconds microseconds decade century millennium isoyear".split()
PARTS=UNITS+"dow isodow doy yearweek era epoch julian timezone y w ms us mins hrs".split()
FORMS=['%Y-%m-%d','%d/%m/%y','%-d.%-m.%Y','%c','%x %X','%H:%M:%S.%f','%I:%M %p','%-I%p','%a %b %d %Y','%A, %B %-d','%j %Y','%-j','%U %W %V','%G-W%V-%u','%w%u','%g|%n','%z %Z','%%Y','x','%Y%m%d%H%M%S','%-y %-H %-M %-S']
def when(d=1): return R.choice(['ts','ts','ts2','day','day2','tz',"timestamp '2024-02-29 23:59:59.999999'","date '1999-12-31'",'null::timestamp'])
def date(d=1): return R.choice(['day','day2','day2',"date '2020-02-29'"])
def span(d=1): return "interval '"+R.choice(['1 day','2 weeks','10 minutes','1 hour','3 months','1 year','7 days','90 seconds','5 months','2 years'])+"'"
def read():
    f=R.choice(['%Y-%m-%d','%d/%m/%y','%Y-%m-%d %H:%M:%S','%I:%M %p %d %b %Y','%B %-d %Y','%j %Y','%G-W%V-%u','%Y %U %w','%Y %W %w','%Y-%m-%dT%H:%M:%S.%f','%H:%M %z %Y','%Y %V','%a %Y','%G %j','%m %G %V','%n %Y','%y %W','%A %d'])
    x=R.choice(['strftime(ts2,%s)','strftime(day2,%s)','s','strftime(ts,%s)'])
    g=f if R.random()<.8 else R.choice(['%Y-%m-%d','%Y %j','%d %m %Y'])
    x=x.replace('%s',q(f.replace('%z','+0'+str(R.randrange(1,9))+R.choice(['','30',':15'])).replace('%V' if R.random()<.05 else '%q','77')))
    return x,(q(g) if R.random()<.7 else '['+q('%d %d')+','+q(g)+']')
def reading(d=1): x,f=read(); return R.choice([f'try_strptime({x},{f})']*3+[f'strptime({x},{f})',f"try_strptime(' '||{x}||'  ',{f})"])
DATES={
 'i':["date_part('{P}',{w})","extract({P} from {w})","date_diff('{U}',{w},{w})","date_diff('{U}',{D},{D})","date_sub('{U}',{w},{w})","date_sub('{U}',{D},{D})","date_diff('{U}',tz,tz)","datediff('{U}',ts,ts2)",
  'year({w})','month({w})','day({w})','quarter({w})','week({w})','weekofyear({w})','dayofweek({w})','weekday({w})','isodow({w})','dayofyear({w})','yearweek({w})','isoyear({w})','era({w})','decade({w})','century({w})','millennium({w})',
  'hour({w})','minute({w})','second({w})','millisecond({w})','microsecond({w})','nanosecond({w})','epoch_ms({w})','epoch_us({w})','epoch_ns({D})','epoch_ns(ts)','days_in_month({w})','hour(tod)','minute(tod)','second(tod)','millisecond(tod)','microsecond(tod)','epoch_us(tod)',
  "date_diff('{V}',tod,time '12:30:15.5')","date_sub('{V}',tod,time '12:30:15.5')","date_part('{V}',tod)",'day-day2',"date_part('year',cast(day as varchar)::date)"],
 'd':['epoch({w})','julian({w})',"extract(epoch from {w})",'epoch(tod)'],
 'w':["date_trunc('{U}',{w})","date_trunc('{P}',{w})",'last_day({w})','make_date(2020,abs(n)+1,m+1)','make_date(id*7-900,m+1,28)','make_date({i},{k},{k})','make_date(n)','make_time(m,n,d)','make_time(m,m,e*60)','make_timestamp(2020,m+1,m+1,m,m,e*60)','make_timestamp({i},{k},1,2,3,{r})','make_timestamp(w)','make_timestamp_ms(id*100000007)',
  'to_timestamp(d)','to_timestamp(id*12345.678)','to_timestamp({r})','epoch_ms(id*1234567890)','time_bucket({s},{w})','time_bucket({s},{D})','time_bucket({s},{w},{s})',"time_bucket({s},ts,timestamp '2001-02-03 04:05:06')",'time_bucket({s},ts,ts2)','time_bucket({s},day,day2)',
  'date_add({w},{s})','{w}+{s}','{w}-{s}','day+n','{w}+to_days(3)','{w}+to_hours(5)','{w}-to_months(7)','{w}+to_seconds(1.5)','{R}','{R}','{R}'],
 't':["strftime({w},'{F}')","strftime({w},'{F}')","strftime('{F}',{w})",'dayname({w})','monthname({w})'],
}
ATOMS=['a','b','c','x','é','日',',','/',' ','.','.','\\d','\\w','\\s','\\W','\\D','[a-c]','[^a]','[^,/]','[[:alpha:]]','[[:^digit:]]','\\pL','\\p{Greek}','\\PL','[é-日]','[\\d,]','\\.','\\/','\\x61','\\x{e9}','ab','abc','[a-cx-z0-9]','(?:)','\\pM','[^\\pL\\d]']
EDGES=['^','$','\\b','\\B','\\A','\\z']
def pattern(d=3):
    r=R.random()
    if d==0 or r<.35: return R.choice(ATOMS) if R.random()<.9 else R.choice(EDGES)
    if r<.6: return pattern(d-1)+pattern(d-1)
    if r<.72: return '('+pattern(d-1)+')'
    if r<.80: return '('+pattern(d-1)+'|'+pattern(d-1)+')'
    if r<.83: return '(?'+R.choice(['i','s','m','U','is','-s','i-m'])+R.choice([':',')'] )+pattern(d-1)
    if r<.85: return '(?P<g'+str(R.randrange(9))+'>'+pattern(d-1)+')'
    q=R.choice(['*','+','?','*','+','?','{2}','{1,2}','{0,1}','{2,}','{0}'])+R.choice(['','','?'])
    x=pattern(d-1)
    return (x if len(x)==1 or x[0]=='[' and x[-1]==']' else R.choice(['(','(?:'])+x+')')+q
def reg():
    r=R.random()
    if r<.03: return R.choice(['u','t'])
    if r<.05: return 'null'
    if r<.08: return q(R.choice(['(','[','a**','+a','\\8','a{3,2}','(?z)a','[b-a]','a)','(?<x','\\']))
    if r<.2: return q(R.choice(['^','','(?i)','.*'])+R.choice(['ab','a','é','/a','a.b','a\\.b','x_y','%'])+R.choice(['$','','.*','']))
    p=pattern()
    while p.count('(?')and p.count('(')!=p.count(')'): p=p+')' if p.count('(')>p.count(')') else pattern()
    return q(p)
def rewrite(): return R.choice(["'<\\0>'","'<\\1>'","'\\2\\1'","'-'","''","'\\\\'","'é'","s","u","null","'\\'","'\\x'"][:R.choice([5,8,12])])
def flags(): return q(R.choice(['i','c','s','m','l','si','g','n p','is l','k','','z']))
def gflags(): return q(R.choice(['g','g','gi','gs','gl','i','g m']))
def subject(d=1): return R.choice(['s','s','l','l','t','u',"s||','||t","s||chr(10)||l",text()])
REGEX={
 'o':['{S} ~ {X}','{S} !~ {X}','{S} ~* {X}','{S} !~* {X}','{S} similar to {X}','{S} not similar to {X}','regexp_matches({S},{X})','regexp_matches({S},{X},{O})','regexp_full_match({S},{X})','regexp_full_match({S},{X},{O})','{S} ~~ \'%a%\''],
 't':['regexp_replace({S},{X},{Z})','regexp_replace({S},{X},{Z},{G})','regexp_replace({S},{X},{Z},{G})','regexp_replace({S},{X},{Z},{O})','regexp_extract({S},{X})','regexp_extract({S},{X},{k})','regexp_extract({S},{X},{N})','regexp_extract({S},{X},{N},{O})','regexp_extract({S},{X},{O})'],
 'l':['regexp_extract_all({S},{X})','regexp_extract_all({S},{X},{N})','regexp_extract_all({S},{X},{N},{O})','regexp_extract_all({S},{X},{k})','string_split_regex({S},{X})','regexp_split_to_array({S},{X})','string_split_regex({S},{X},{O})',"regexp_extract({S},{X},['a','B'])","regexp_extract({S},{X},['a'],{O})","regexp_extract_all({S},{X},['a'])","regexp_extract_all({S},{X},['a','b'],{O})"],
}
def deci(d=1): return R.choice(['d::decimal(9,3)','e::decimal(6,5)','d::decimal(12,1)','(w%1000000)::decimal(20,0)','2.5','-7.25','123.456','null::decimal(5,2)','-0.5','d::decimal(30,10)'])
def big(d=1): return R.choice(['n::bigint','m::bigint','w','(w>>30)','n::bigint*1000','12::bigint','w%100','0::bigint','7::bigint'])
def wild(d=1): return R.choice(['d','d','e','d/1000','d*1e10','1/nullif(d,0)','exp(d)','e*20','-e','n','w','2.5',"'0.25'",'1e300','-1e-300',"'inf'::double","'nan'::double",'0','1','-1','null'])
# 'x' is a double of which the last digits may differ, as DuckDB's come from the system's C library.
REALS='sin cos tan cot asin acos atan sinh cosh tanh asinh acosh atanh ln log log2 log10 exp cbrt gamma lgamma sqrt degrees radians'.split()
NUMBERS={
 'x':[f+'({W})' for f in REALS]+['atan2({W},{W})','atan2(d,e)','log({W},{W})','log(m,d)','pow({W},{W})','d**m','{W}^({W})','(1+e)**n','-d**2','2**-m','sin({W})*cos({W})+tan(d)','exp(ln(e))'],
 'd':['even({W})','even(d)','nextafter({W},{W})','nextafter(d,e)','fmod({W},{W})','fmod(d,m)','fdiv(d,{i})','fdiv(n,m)','trunc({W})','trunc(d,{i})','trunc({W},{i})','round_even(d,{i})','round_even({W},{k})','roundbankers(n/2,0)','roundbankers(d,1)','round_even(n*0.25::double,1)','@ {W}','pi()','pi()*d','add(d,{W})','subtract({W})','subtract(d,e)','multiply(d,{W})','@ d-5','round_even(m*10+n/4,m-1)'],
 'i':['sign({W})','sign({B})','sign({C})','factorial({k})','factorial(n+20)','factorial(m*8)','m!','(m*8)!','(m+4)!','binom({k},{k})','binom(n*n,m)','binom(m*20+9,abs(n)+m*8)','binom(m*20,m*5)','gcd({B},{B})','gcd({k},{k})','greatest_common_divisor(w,m)','lcm({B}%1000,{k})','lcm(n,m)','least_common_multiple(w>>32,m*7)','{B}&{B}','{B}|{B}','xor({B},{B})','~{B}','~n+1','~(~n)','{k}<<{k}','abs(w>>40)<<m','abs(n::bigint)<<{k}','{B}>>{k}','w>>{i}','{B}>>(m*20)','bit_count({B})',
  'n::bigint&w|m','1|2&n','n+1&m*3','n&m+1','-n&3','w>>1+m','@ n','@ n-7','@ w','trunc({B})','trunc({B},{i})','trunc(w,-m*4)','round_even({B},{i})','round_even(w,-m-1)','round_even(n*5,-1)','roundbankers(w%1000,-2)','add({k},{k})','subtract(n,m)','subtract(n)','multiply(n,m)','add(n)','divide(n,{k})','divide({B},{i})','mod(n,m+1)','n%(m+1)','n%({k})','-n%3','n//(m+1)','n&null','2+3*n**0::int'],
 'c':['trunc({C})','trunc({C},1)','trunc({C},0)','trunc({C},-1)','trunc({C},-3)','trunc({C},2)','trunc({C},9)','round_even({C},1)','round_even({C},0)','round_even({C},-1)','round_even({C},-2)','round_even({C},2)','roundbankers((n*5)::decimal(9,0),-1)','roundbankers((n*0.25)::decimal(9,2),1)','@ {C}','add({C},{C})','subtract({C},1)','multiply(2.5,{C})','typeof(trunc(12.345::decimal(5,3),1))','typeof(round_even(125::decimal(5,0),-1))'],
 'o':['signbit({W})','signbit(d)'],
}
TYPES=['int','bigint','smallint','tinyint','double','decimal(9,2)','decimal(4,1)','date','timestamp','boolean','varchar','uuid','time']
def named(): return R.choice(TYPES)
def odd(d=1): return R.choice(['s','s','l',"n::varchar","d::varchar","day::varchar","left(ts::varchar,19)","ok::varchar","'12.5'","' 7 '","'1e3'","'2024-02-30'","'true'","'-0'","''","'300'","'99999999999'","id::varchar||'.5'","'12:30:00'","n||'x'"])
def number(d=2):
    r=R.random()
    if d==0 or r<.4: return R.choice(['n','m','w','n+1','m*2','d::int','5','null::int'])
    a,b=number(d-1),number(d-1)
    return R.choice([f'nullif({a},{b})',f'greatest({a},{b})',f'least({a},{b},{number(d-1)})',f'({a}%1000+{b}%1000)',f'case when {a}>{b} then {a} else {b} end',f'coalesce({a},{b})'])
def step(): return R.choice(['1','2','-1','3','-2','0','m','null','n'])
def pace(): return "interval '"+R.choice(['1 day','36 hours','1 month','-1 month','3 months','-1 day','1 year','0 days','90 minutes'])+"'"
OTHERS={
 't':['try_cast({Q} as {T})::varchar','try_cast({Q} as {T})::varchar','try_cast({r} as {T})::varchar','try_cast(d as decimal(5,2))::varchar','nullif({t},{t})','greatest({t},{t})','least({t},{t},{t})','greatest(left({t},1),{t})','try(cast({Q} as bigint)+1)::varchar'],
 'l':['range({A}%20)','range({A}%9,{A}%9)','range({A}%9,{A}%9,{E})','generate_series({A}%9,{A}%9,{E})','generate_series({A}%20)','range(day,day+m,interval 1 day)','generate_series(day,(day+m*20),{H})','range(ts,ts+to_days(40),{H})','generate_series(ts,ts-to_days(40),{H})',"try_cast([{Q},{Q}] as int[])","try_cast([{Q},'x'] as decimal(6,2)[])",'list_transform([1,2,null],lambda x: nullif(x+{A}%7,3))','list_transform([m,2],lambda x: greatest(x*2,{A}%9,x+n%5))'],
 'i':['{A}','{A}','{A}','round({A},{k})','round(w,-m)','round({A},-2)','len(range({A}%50,{A}%70,3))','nullif({A}+1,{A})'],
 'x':['round({r},{k})','round({r},{i})','round(d,m)','round(e*1e5,-m)','nullif(d,e)','greatest(d,e,{r})','least(d/3,e*2)','round(d,25)','round(d*1000,-m-1)'],
 'd':["round({C},{j})"],
}
# FORMAT and PRINTF with every flag, mostly ones that go with the value.

VALUES={'i':['n','m','w','-5','0','123456789','null::int',"2147483648"],'r':['d','e','0.5','-1234567.891','1e15','1e-7','0.1','5e-324','2e-20*d',"'inf'::double","'-inf'::double","'nan'::double",'d*1e9','100.0::double','2.5','d::decimal(12,3)'],'t':['s','t','l',"'abc'","'日本é'","''",'day','ts','u','null::varchar'],'o':['ok','true','false']}
def spec(k,c):
    r=lambda p,xs: R.choice(xs) if R.random()<p else ''
    ty=r(.6,{'i':'dxXobBnc'if not c else 'dxXoic','r':'eEfFgGaA','t':'s','o':'ds'}[k] if R.random()<.93 else 'dxfsgepcAq')
    width=r(.5,['1','5','12','20']); pr=('.'+R.choice(['0','1','3','10','17','25','60','']) if R.random()<(.5 if k=='r' else .15) else '')
    if c: return ''.join(r(.15,[f]) for f in '-+ #0')+width+pr+r(.1,['l','ll','h'])+(ty or {'i':'d','r':'f','t':'s','o':'d'}[k])
    return r(.35,['<','>','^','*<','x>','.^','é^','=','*='])+(r(.25,['+','-',' ']) if k!='t' or R.random()<.1 else '')+(r(.15,['#']) if k!='t' else '')+(r(.2,['0']) if k!='t' else '')+width+(r(.15,[',','_',"'",'t']) if k in 'ir' else '')+pr+r(.03,['n'])+ty
def written(c):
    ks=[R.choice('iirrrtto') for _ in range(R.randrange(1,4))]; args=[R.choice(VALUES[k]) for k in ks]; out=''
    at=R.random()<.15
    for j in (R.sample(range(len(ks)),len(ks)) if at else range(len(ks))):
        z=spec(ks[j],c); z=z.replace('#','') if re.search(r'\.(0|\D|$)',z) else z; out+=R.choice(['','|',' a ','é']+(['%%'] if c else ['{{','}}']))
        out+=('%'+(f'{j+1}$' if at else '')+z) if c else '{'+(str(j) if at else '')+(':'+z if z or R.random()<.1 else '')+'}'
    if R.random()<.03: out+=R.choice(['{','}','{9}','%','%5'])
    return ('printf(' if c else 'format(')+q(out)+','+','.join(args)+')'
MARKS=['\u0301','\u0323','\u0300','\u0308','\u0327','\u0302','\u0345','\u0338','\u3099','\u0315','\u05b0','\u1dce']
def accents(d=1): return q(''.join(R.choice(['a','e','E','o','U','ß','é','ü','Å','ậ','ø','한','각','ᄒ','ᅡ','ᆫ','が','は','ﬁ','²','Ω','\u212b','\u1e69','日',' ','ﾞ','क़','\U0001d15e','ẛ','ǖ']+MARKS*2) for _ in range(R.randrange(0,9)))) if R.random()<.8 else R.choice(['s','t','u','l'])
def size(d=1): return q(R.choice(['','',' ','-'])+R.choice(['1','16','1.5','0.001','1e3','12.345','7','123456789','.5','','x'])+R.choice(['',' ','  '])+R.choice(['','B','b','KB','kb','k','MB','m','GB','g','TB','t','KiB','MiB','gib','TiB','PB','bytes','byte','kilobytes','q',' KB '])) if R.random()<.95 else 'null'
def bits(d=1): return R.choice(['s','t','l','b','encode(s)','d','e','n::bigint','w','abs(n)','m','day','ts','tod','ok','tz','n is null','d::decimal(9,3)','d::decimal(18,2)','d::decimal(30,5)','1','-1','2.5',"'a'",'null','md5(s)::uuid','true','5000000000',"date '1950-02-03'"])
def piece(d=1): return R.choice(['s','t',"'a'","'b/c'","'/x'","'..'","'../y'","'.'","''","'a/'","'//z'","'s3://b/k'","'file:/q'","'C:\\d'","'\\\\h\\s'","'a/../../b'","'http://h'","'x:'","'/'","null"])
ODDS={
 't':['format(\'{:.0f} {:.1f}\',n/2,m/4)','printf(\'%.0f %.2f\',n/2,m/8)','{G}']*14+['{Q}']*14+['strip_accents({A})','nfc_normalize({A})','strip_accents(s||t)','nfc_normalize({A}||{A})','path_join({J},{J})','path_join({J},{J},{J})','path_join({J})','switch({k},map {1:\'a\',2:\'é\',3:{q}})','switch({k},map {1:\'ab\',2:\'b\'},{t})','switch(map {true:\'x\',false:\'y\'})','switch(s,map {{q}:1,\'41\':2})::varchar','case when n>1000 then error(\'x\') else s end','assert_true(id>=0)::varchar','assert_true(n>1000,s)::varchar'],
 'i':['hash({H})','hash({H})','hash({H},{H})','hash({H},{H},{H})','hash(s,n::bigint,d)','parse_formatted_bytes({Y})','parse_formatted_bytes({Y})','md5_number_lower({t})','md5_number_upper({t})','md5_number_lower({b})','uuid_extract_version(md5({t})::uuid)','hash(s)%16','hash(id)&7'],
 'w':['error(s)','uuid_extract_timestamp((\'018f8e1a-\'||lpad(abs(n)::varchar,4,\'0\')||\'-7000-8000-123456789abc\')::uuid)','uuid_extract_timestamp(md5(s)::uuid)','uuid_extract_timestamp(\'ffffffff-ffff-7000-8000-123456789abc\')'],
 'l':['equi_width_bins({E},{E},{N},{O})','equi_width_bins({E},{E},{N},{O})','equi_width_bins({K},{K},{N},{O})','equi_width_bins({K},{K},{N},{O})'],
}
# Lists, maps, structs, rows and unions. {L} is a list of numbers, {Y} one of texts, {M} a map, {q} a row, {g} a struct, {u} a union.
LISTS={
 'z':['list_zip({L},{Y})','list_zip({L},{L},{o})','array_zip({Y},{L},{Y})','list_zip({L},null)','{L}[1:2]','row({i},{t},{L})','({i},{r})','row({q},{g})','unpivot_list({i},{i},{i})','array_value({t},{t})','struct_concat({g},{{\'z\':{i}}})','struct_concat({q},row({t}))',
  'struct_insert({g},z:={t},y:={L})','struct_update({g},a:={t})','struct_update({g},B:={i},z:={r})','struct_keys({g})','struct_values({g})','union_value(k:={t})','{u}','[{u},{u}]','{{\'u\':{u}}}','map_concat({M},{M})','map_concat({M},{M},{M})','map_entries({M})',
  'map_from_entries([({k},{t})])','map_from_entries(list_zip([1,2,3],{Y}))','map_from_entries(map_entries({M}))','map_extract({M},{k})','element_at({M},{i})','[{g},{{\'b\':{t},\'c\':{i}}}]','[{q},row({i},{t})]','{g}::struct(b varchar,a bigint)','[{g}]::struct(b varchar,q int)[]','{q}::struct(x double,y varchar)',
  'coalesce({g},{{\'a\':{i}}})','list_sort([{q},{q},{q}])','list_sort([{u},{u},{u}])','len(list_distinct([{q},{q}]))','list_concat({L},{L},{L})','concat({L},{L})','grade_up({L})','grade_up({L},\'DESC\')','array_cross_product([coalesce(d,1),coalesce(n,4),1.5]::double[3],[coalesce(m,1),2,3]::double[3])','list_aggregate({L},\'max\',2)','list_aggregate({L},\'min\',3)',
  'enum_range(null::enum(\'a\',\'b\'))','enum_range_boundary((case when ok then \'b\' end)::enum(\'a\',\'b\',\'c\'),null)','{M}::map(varchar,double)','least({q},{q})','greatest({g},{g})'],
 't':['union_tag({u})','{u}.b','union_extract({u},\'b\')','concat_ws(\',\',{L},{t},{Y})','concat_ws({t},{Y},{Y})','struct_extract_at({g},2)','{q}[2]','struct_extract({q},2)','list_zip({L},{Y})[1][2]'],
 'i':['{u}.a','{q}[1]','struct_extract_at({g},1)','struct_position(row({i},{i},{t}),{i})','struct_indexof(row({t},{t}),{t})','array_length({L},1)','list_bit_and({L})','list_bit_or({L})','list_bit_xor({L})','list_aggregate([ok,not ok,null],\'count_if\')','enum_code((case when ok then \'b\' end)::enum(\'a\',\'b\'))','cardinality(map_concat({M},{M}))'],
 'o':['map_contains({M},{i})','map_contains_value({M},{i})','map_contains_entry({M},{k},{i})','struct_contains(row({i},{t}),{i})','struct_has(row({t},{i}),{t})','{q}={q}','{q}<{q}','{g}<{g}','{g}={q}','{u}={u}','{u}<{u}','({i},{t})=({i},{t})','({i},{t})<>({i},{t})','({i},{t})<({i},{t})','({i},{t}) in (({i},{t}),(n,s))','not ({i},{t}) in ((2,\'a\'),(n,null))','{q} is null','{g} is not distinct from {g}'],
 'r':['list_skewness({L}||[d,e])','list_kurtosis({L}||[d,e,3])','list_kurtosis_pop({L}||[d,e])','list_sem({L})','list_aggregate({L},\'fsum\')','list_aggregate({L},\'favg\')'],
}
# Doubled braces are braces.
LISTS={k:[re.sub(r'\{\{|\}\}|\{.\}',lambda m:{'{{':'\1','}}':'\2'}.get(m[0],m[0]),t) for t in v] for k,v in LISTS.items()}
# Windows by keys that no two rows share, so that there is one order.
KEYS=['id','-id','id*id','id*0.37','make_timestamp(id*1728000123456789)',"date '2020-01-01'+id::int",'case when id%9>0 then id end','case when id%11>1 then id-300.5 end','case when id%7=0 then null else id/7.0::double end',"case id when 5 then 'inf'::double when 6 then '-inf'::double else id*1.0::double end"]
def over(d=1): return '('+R.choice(['','partition by id%7 ','partition by id%40 ','partition by m '])+'order by '+R.choice(KEYS)+R.choice(['',' desc',' nulls first'])+')'
def bitty(d=1):
    r=R.random()
    if r<.35: return "(repeat('10',abs(n)::int%5)||bin(id))::bit"
    if r<.6: return R.choice(['n::bigint::bit','id::bigint::bit','m::bigint::bit','d::double::bit','ok::bit'])
    if r<.75: return R.choice(["(s||'a')::blob::bit","nullif(b,''::blob)::bit","encode(u||'é')::bit"])
    if r<.8: return 'null::bit'
    return q(''.join(R.choice('01') for _ in range(R.choice([1,2,3,8,9,17,64]))))+'::bit'
def even(d=1): return R.choice(["bin(id+1024)::bit","bin(abs(n)%1000+1024)::bit","bin(abs(m)+1024)::bit","'10110011101'::bit","null::bit"])
BITS={
 'w':['{1} & {1}','{1} | {1}','xor({1},{1})','{0} & {0}','~{0}','{0} << abs(m)','{0} << {k}','{0} >> {k}','bitstring({0},{k}+20)','bitstring(bin(id),{k}+8)','bitstring({t},8)','set_bit({0},{k},{k})','set_bit({0},0,abs(m)%2)','{0}','({0})::blob::bit',
  'coalesce({0},{0})','greatest({1},{1})','{t}::bit','bin(id)::bit::blob::varchar','case when {0}<{0} then {0} end','({1})::varchar::bit','bit_or({1}) over (partition by m)','bit_and({1}) over (partition by m)','bit_xor({1}) over (partition by m)','bitstring_agg(id,0,600) over (partition by m)','min({0}) over (partition by m)','max({0}) over (partition by m)'],
 't':['({0})::varchar','{0}||{0}','{0}||s'],
 'i':['hash({0})','bit_count({0})','bit_length({0})','length({0})','octet_length({0})','len({0})','bit_position({0},{0})',"bit_position('01'::bit,{0})","bit_position('1'::bit,{0})",'get_bit({0},{k})','get_bit({0},0)','({0})::bigint','(id::bigint::bit)::bigint'],
 'o':['{0}={0}','{0}<{0}','{0}>={1}','{0} is distinct from {0}','right(bin(id),8)::bit::bool',"{0} in ('1'::bit,'101'::bit)"],
}
def gappy(d=1): return R.choice(['case when id%{0}<{1} then {2} end'.format(R.choice([3,5,8]),R.choice([1,2,3]),x) for x in ['n','m','w//1000','id*id',"d","e",'day','day2','ts','ts2','tz','tod','(n*1.25)::decimal(9,2)','(id*1.5)::decimal(18,3)','id::decimal(30,4)*1.5','n*1000000000000000000000::decimal(38,0)']]+['n','d','e','null::bigint'])
def ends(d=1): return R.choice(['id','id*1.5','d','e','make_timestamp(id*id*86400000001)','to_timestamp(id*7)',"date '2020-01-01'+id::int",'n','case when id%5>0 then id end'])
LINES={
 'w':['fill({2}) over {3}','fill({2}) over {3}','fill({2}) over {3}','fill({2} order by id) over (partition by m)','fill({2} order by -id) over (partition by m order by d)'],
 'l':["lttb({4},{5},{6} order by id) over (partition by id%7)","lttb({4},{5},{6} order by id) over (partition by id%3)"],
}
# Text cast to nested types: what the type looks like as text, with some of it broken.
def shape(d=2):
    r=R.random()
    if d==0 or r<.45: return R.choice(['int','varchar','varchar','double','date','boolean'])
    if r<.7: return shape(d-1)+'[]'
    if r<.88: return 'struct('+','.join(n+' '+shape(d-1) for n in R.sample(['a','b','"c d"'],R.randrange(1,4)))+')'
    return f"map({R.choice(['int','varchar'])},{shape(d-1)})"
def blank(): return R.choice(['','','',' ','  '])
def looks(t):
    if R.random()<.08: return R.choice(['null','NULL','"null"','x','','[]','{}','()'])
    if t.endswith('[]'): return '['+','.join(blank()+looks(t[:-2])+blank() for _ in range(R.randrange(0,4)))+']'
    if t.startswith('struct('):
        fs=[];d=0;one=''
        for c in t[7:-1]+',':
            if c==',' and d==0: fs.append(one); one=''; continue
            d+={'(':1,')':-1}.get(c,0); one+=c
        fs=[(f[:5],f[6:]) if f[0]=='"' else (f[0],f[2:]) for f in fs]
        if R.random()<.2: return '('+','.join(blank()+looks(k) for n,k in fs)+R.choice(['','',','])+')'
        if R.random()<.3: R.shuffle(fs)
        if R.random()<.1: fs.pop()
        return '{'+','.join(blank()+R.choice([n,n,n.strip('"'),"'"+n.strip('"')+"'"])+blank()+':'+blank()+looks(k)+blank() for n,k in fs)+'}'
    if t.startswith('map('):
        k,v=t[4:-1].split(',',1); return '{'+','.join(blank()+looks(k)+blank()+'='+blank()+looks(v)+blank() for _ in range(R.randrange(0,3)))+'}'
    return {'int':lambda:str(R.randrange(-5,99)),'double':lambda:R.choice(['1.5','-2','1e3']),'date':lambda:R.choice(['2024-02-29','"2020-01-01 "']),'boolean':lambda:R.choice(['true','f','1']),
        'varchar':lambda:R.choice(['a','b c','"a,b"',"'x y'",r'"q\"r"','é日',r'a\b',r'"\\"','{x}','[y, z]','(p)','"[u"',r"it\'s",'a"b"c','k=v','m:n',"''",r'\"'])}[t]()
def cast(d=1):
    t=shape(); s=looks(t)
    if R.random()<.3 and s: i=R.randrange(len(s)); s=s[:i]+R.choice(['','[',']','{','}','(',')',',',':','=','"',"'",'\\',' '])+s[i+R.randrange(2):]
    e=q(s)
    if R.random()<.3 and 'a' in s: e=f"replace({e},'a',coalesce({R.choice(['s','t','n::varchar'])},'a'))"
    return f"try_cast({e} as {t})" if R.random()<.6 else f"({e})::{t}"
CASTS={'z':['{!}'],'t':['({!})::varchar']}
KINDS={'casts':CASTS,'text':TEXT,'dates':DATES,'regex':REGEX,'numbers':NUMBERS,'others':OTHERS,'odds':ODDS,'lists':LISTS,'bits':BITS,'lines':LINES}
def near(a,b):
    # As good as equal: the last digits of a double, and zeros of either sign.
    a,b=a.strip('<>'),b.strip('<>').replace('-nan','nan')
    if a==b: return True
    try: x,y=float(a),float(b)
    except ValueError: return False
    return x==y or abs(x-y)<=4e-15*max(abs(x),abs(y))
def same(k,o,d): return o==d or k in 'xd' and isinstance(o,list) and isinstance(d,list) and len(o)==len(d) and all(near(a,b) if k=='x' else a==b or (a.strip('<>'),b.strip('<>')) in (('0.0','-0.0'),('nan','-nan')) for a,b in zip(o,d))
# What each letter of a template stands for, and what some stand for in some of the sets.
FILLS={'!':cast,'t':text,'i':num,'k':small,'r':dbl,'b':blob,'o':lambda:R.choice(['ok','true','false','null::boolean']),'w':when,'D':date,'s':span,'W':wild,'T':named,'Q':odd,'A':number,'E':step,'H':pace,'j':lambda:R.choice(['0','1','2','-1','-2','5','-9']),'B':big,'C':deci,'R':reading,'S':subject,'X':reg,'Z':rewrite,'O':flags,'G':gflags,'N':lambda:R.choice(['0','1','1','2','null','9']),'U':lambda:R.choice(UNITS),'V':lambda:R.choice(UNITS[5:10]),'P':lambda:R.choice(PARTS),'F':lambda:R.choice(FORMS),'p':lambda:R.choice(["'system'","'forward_slash'","'backslash'","'both_slash'","'x'","u"])}
ODD_FILLS={'G':lambda:written(False),'Q':lambda:written(True),'A':accents,'Y':size,'H':bits,'J':piece,'q':lambda:q(R.choice(WORDS)),'E':lambda:R.choice(['0.0','1.0','0.5','-3.7','123.456','1e6','1e-9','2','-1e300','1e300','1.0','99.9','12345.678']),'K':lambda:str(R.choice([0,1,10,-7,100,1234,99999,5000000000,-123456789,4611686018427387904,17,-4611686018427387904])),'N':lambda:R.choice(['1','2','3','5','10','7','100','0']),'O':lambda:R.choice(['true','false'])}
LIST_FILLS={'L':lambda:R.choice(['[n,m,3]','[n]','[m,null,n]','(case when ok then [n,m] end)','([]::bigint[])','[2,1,2,5]']),'Y':lambda:R.choice(['[s,t]','[u]','[s,null,\'b\']','(case when ok then [t] end)','([]::varchar[])']),'M':lambda:R.choice(['map{1:n,2:m}','map{2:n,3:null}','map{0:5}','map{coalesce(m,-9):n}','(case when ok then map{3:m,1:n} end)']),'q':lambda:R.choice(['row(n,s)','row(m,null::varchar)','row(1,t)','(case when ok then row(n,u) end)']),'g':lambda:R.choice(["{'a':n,'b':s}","{'a':m,'b':null::varchar}","(case when ok then {'a':1,'b':t} end)"]),'u':lambda:R.choice(['n::union(a bigint,b varchar)','s::union(a bigint,b varchar)','(case when ok then m::union(a bigint,b varchar) end)','union_value(b:=t)::union(a bigint,b varchar)'])}
POINT_FILLS={'0':bitty,'1':even,'2':gappy,'3':over,'4':ends,'5':lambda:R.choice(['d','e','n','m','id*id%17','case when id%4>0 then d end','id*1.1']),'6':lambda:R.choice(['2','3','4','5','10','25','200'])}
OWN_FILLS=[({t for v in s.values() for t in v},f) for s,f in ((ODDS,ODD_FILLS),(LISTS,LIST_FILLS),(BITS,POINT_FILLS),(LINES,POINT_FILLS))]
def fill(tpl):
    own=next((f for ones,f in OWN_FILLS if tpl in ones),{})
    out='';i=0
    while i<len(tpl):
        if tpl[i]=='{' and i+2<len(tpl) and tpl[i+2]=='}':
            k=tpl[i+1]; out+=(own.get(k) or FILLS[k])(); i+=3
        else: out+=tpl[i]; i+=1
    return out.replace('\1','{').replace('\2','}')
ALL=[(k,t) for s in SETS for k,v in KINDS[s].items() for t in v]
def call(kind,d=1): return fill(R.choice([t for k,t in ALL if k==kind]))
picks=[ALL[i%len(ALL)] for i in range(N)]
exprs=[(k,t,fill(t)) for k,t in picks]
def sql(k,e): return f"select id, case when x is null then 'null' else '<'||{'hex(x)' if k=='b' else 'hex(x)' if k=='t' else '(round(x,6)+0)::varchar' if k=='r' else 'x::varchar'}||'>' end from (select id, {e} as x from f) order by id"
def ours(x):
    p=subprocess.run([B,'--warehouse',LAKE,sql(x[0],x[2])],capture_output=True,timeout=60)
    if p.returncode: return 'ERR '+p.stderr.decode()[:200]
    if not p.stdout: return "ERR no output "+p.stderr.decode()[:200]
    return [r[1] if len(r)>1 else r for r in csv.reader(io.StringIO(p.stdout.decode(),newline=''))][1:]
bad=0;errs=collections.Counter();ok=collections.Counter();seen=collections.Counter()
with ThreadPoolExecutor(3) as ex:
    for x,o in zip(exprs,ex.map(ours,exprs)):
        try: d=[r[1] for r in con.execute(sql(x[0],x[2])).fetchall()]
        except Exception as e:
            d='ERR '+str(e)[:160].replace('\n',' ')
            if 'INTERNAL' in d or 'FATAL' in d:
                # A bug of DuckDB's, after which it takes no more queries.
                broken.append((x[2],d)); con=connect(); continue
        if isinstance(o,str) and isinstance(d,str): errs[x[1]]+=1; continue
        # DuckDB refuses these lengths and offsets, some calls it can't choose a type for, and whole numbers that leave their 64 bits. We take them.
        if isinstance(d,str) and ('outside of supported range' in d or 'best candidate' in d or 'INT32' in d and 'odds' in SETS or ('numbers' in SETS or 'others' in SETS) and ('Overflow' in d or 'No function matches' in d)): continue
        if same(x[0],o,d): ok[x[1]]+=1; continue
        bad+=1; seen[x[1]]+=1
        if seen[x[1]]==1 and len(seen)<25:
            if isinstance(o,str) or isinstance(d,str): print('BAD',x[2],'| ours',o if isinstance(o,str) else 'ok','| duck',d if isinstance(d,str) else 'ok')
            else:
                i=next(i for i in range(len(d)) if i>=len(o) or not same(x[0],[o[i]],[d[i]])); print('BAD',x[2],'| row',con.execute(f'select s,t,u,n,m,d,b from f where id={i}').fetchall()[0],'| ours',o[i] if i<len(o) else None,'| duck',d[i])
if broken: print('DuckDB broke on',len(broken),'such as',broken[0])
never=[t for k,t in ALL if errs[t] and not ok[t] and not seen[t]]
print('calls',N,'bad',bad,'both fail',sum(errs.values()),'only ever failed:',never)
