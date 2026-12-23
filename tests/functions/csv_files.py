# csv_files.py BINARY SEED N [REGEX]: random CSV files read by iceblood and DuckDB: names and types of columns, values, nulls and errors.
# Files differ in delimiter, quotes, line ends, header, faults and what is in them, and calls in their options. REGEX picks calls.
import random,sys,os,tempfile,collections,re,shutil,gzip
from concurrent.futures import ThreadPoolExecutor
import zstandard
from two_readers import Ours,duck
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); ONLY=sys.argv[4] if len(sys.argv)>4 else ''
R=random.Random(SEED); w=tempfile.mkdtemp(prefix='iceblood-csv-files-')
pick=lambda *xs: R.choice(xs)
def two(n): return '%02d'%n
def day(f): return f.replace('Y',str(R.randrange(1900,2100))).replace('y',two(R.randrange(100))).replace('m',two(R.randrange(1,13))).replace('d',two(R.randrange(1,29)))
def clock(f): return f.replace('H',two(R.randrange(24))).replace('I',two(R.randrange(1,13))).replace('M',two(R.randrange(60))).replace('S',two(R.randrange(60))).replace('f',str(R.randrange(10**6)))
# Each kind makes a function that gives values of one form.
def kind():
    f=pick('Y-m-d','Y-m-d','m-d-Y','d-m-Y','m-d-y','y-m-d','Y/m/d','m/d/Y','d.m.Y'); t=pick('Y-m-d H:M:S','Y-m-dTH:M:S','Y-m-dTH:M:SZ','Y-m-d H:M:S.f','Y-m-d H:M','m-d-Y I:M:S PM','d-m-Y H:M:S','Y/m/d H:M:S','Y-m-d H:M:S+02')
    stamp=lambda:clock(day(t).replace('f','F')).replace('F',str(R.randrange(10**6)))
    k=[lambda:str(R.randrange(-5,1000)),lambda:str(R.randrange(-5,1000)),lambda:str(R.randrange(10**12)),lambda:pick('1.5','-2.25','1e3','100.0','3','0.1','1E-7','.5','5.'),lambda:'%.2f'%(R.random()*1000),lambda:pick('true','false','TRUE','False'),lambda:pick('t','f'),
       lambda:pick('x','','é','a b','日本','longer text than the others are','-','NULL','nan','inf'),lambda:pick('a"b','it\'s','a,b','a|b;c','line\nbreak','tab\there','#1',' padded ','\\','a\\"b','"','""',"'q'",'x'),lambda:pick('one','two','three'),
       lambda:day(f),lambda:stamp(),lambda:clock('H:M:S'),lambda:'%08x-0000-4000-8000-%012x'%(R.randrange(2**32),R.randrange(2**48)),lambda:pick('18446744073709551615','9223372036854775808','5','-9223372036854775808'),
       lambda:pick('2020-01-01','2020-01-01 10:20:30'),lambda:pick('1','a','2020-01-01','1.5'),lambda:pick('007','+5','1_000','0x1F','1,5'),lambda:'',lambda:pick(' 1',' 2 ','3'),lambda:'1' if R.random()<.99 else pick('x','1.5','')]
    return R.choice(k)
def table():
    n=pick(1,2,2,3,3,4,5,12); ks=[kind() for _ in range(n)]; hole=pick(0,0,.05,.3); null=pick('','','','NULL','\\N','-')
    names=R.sample(['a','b','c','id','name','a b','x.y','é','A','n"q','','1','select','B2','col,1','_'],n)
    return names,ks,hole,null
ODD={}
def write(name,t,n,cut=False):
    names,ks,hole,null=t; delim=pick(',',',',',',';','|','\t',pick('||','::',' ','^','$')); q=pick('"','"','"',"'"); e=pick(q,q,q,'\\'); nl=pick('\n','\n','\n','\r\n','\r')
    always=R.random()<.1; bare=R.random()<.05; comments=R.random()<.08; ragged=pick(0,0,0,0,.01,.1); trailing=R.random()<.05
    def cell(v):
        if v is None: return null
        if bare: return re.sub('['+re.escape(delim)+'\r\n"\']','_',v)
        if always or delim in v or q in v or '\n' in v or '\r' in v or (comments and '#' in v) or R.random()<.01:
            return q+''.join(e+c if c==q or (c==e and e!=q) else c for c in v)+q
        return v
    def row(vs):
        s=[cell(v) for v in vs]
        if ragged and R.random()<ragged: s=s[:-1] if R.random()<.5 else s+['extra']
        s=delim.join(s)+(delim if trailing else '')
        if comments and R.random()<.02: s+=' # remark'
        # Longer than what is read past the end of a part.
        if R.random()<.0002 and not ragged: s=s.replace('longer text','longer text'+'x'*R.randrange(150000))
        return s
    out=[]
    for _ in range(pick(0,0,0,0,0,0,0,1,3)): out.append(pick('some words before','# note','','a report, made today','title;'))
    if R.random()<.65: out.append(row(names))
    for _ in range(n):
        if comments and R.random()<.05: out.append('# a comment')
        if R.random()<.0005: out.append('')
        out.append(row([None if R.random()<hole else k() for k in ks]))
    s=nl.join(out)+(nl if R.random()<.8 else '')
    if R.random()<.03 and s: # a fault somewhere
        i=R.randrange(len(s)); s=s[:i]+R.choice('",\'\\\n;')+s[i:]
    coded=pick(*['utf-8']*30,'utf-8-sig','latin-1','utf-16')
    if s[:1] in('\n','\r'): ODD[name]='DuckDB may take an empty first line for the header'
    if coded=='utf-8-sig' and s[:1]==q: ODD[name]='DuckDB takes the quote after a byte order mark for text'
    try: b=s.encode(coded)
    except UnicodeEncodeError: b,coded=s.encode(),'utf-8'
    pack=pick(*['']*8,'.gz','.zst')
    if pack=='.gz': b=gzip.compress(b)
    if pack=='.zst': b=zstandard.compress(b)
    open(f'{w}/{name}{pack}','wb').write(b); return f'{name}{pack}',delim,q,e,nl,null,coded
TYPES=['BIGINT','DOUBLE','VARCHAR','DATE','TIMESTAMP','BOOLEAN','DECIMAL(18,3)','UUID','TIME','INTEGER']
def text(s): return "'"+s.replace("'","''")+"'"
def call(i):
    t=table(); size=lambda:pick(5000,60000) if R.random()<.06 else pick(0,1,2,3,30,30,30,3000)
    files=[write(f'd{i}_{k}.csv',t if R.random()<.8 else table(),size()) for k in range(pick(*[1]*8,2,3))]
    f,delim,quote,esc,nl,null,coded=files[0]; o=[]
    if coded in('latin-1','utf-16'): o.append(f"encoding='{coded}'")
    say=pick(.05,.05,.05,.9)
    if R.random()<say: o.append('delim='+text(pick(delim,delim,delim,delim,',')))
    if R.random()<say: o.append('quote='+text(pick(quote,quote,quote,'')))
    if R.random()<say: o.append('escape='+text(pick(esc,esc,esc,'')))
    if R.random()<.15: o.append('header='+pick('true','false'))
    if null and R.random()<.7: o.append('nullstr='+text(null))
    if R.random()<.04: o.append("nullstr=['','NULL','-']")
    if R.random()<.1: o.append('skip=%d'%pick(0,1,2,3))
    if R.random()<.12: o.append('ignore_errors=true')
    if R.random()<.12: o.append('null_padding=true')
    if R.random()<.08: o.append('strict_mode=false')
    if R.random()<.05: o.append('all_varchar=true')
    if R.random()<.05: o.append('sample_size=%d'%pick(-1,1,3000))
    if R.random()<.04: o.append("comment='#'")
    if R.random()<.04: o.append('normalize_names=true')
    if R.random()<.04: o.append('filename=true')
    if R.random()<.03: o.append('allow_quoted_nulls=false')
    if R.random()<.03: o.append('parallel=false')
    if R.random()<.03: o.append("dateformat='%s'"%pick('%d-%m-%Y','%m/%d/%Y','%Y/%m/%d'))
    if R.random()<.03: o.append("timestampformat='%s'"%pick('%Y-%m-%dT%H:%M:%SZ','%Y-%m-%d %H:%M'))
    if R.random()<.03: o.append("decimal_separator=','")
    if R.random()<.03: o.append("auto_type_candidates=['BIGINT','DATE','VARCHAR']")
    n=len(t[0])
    if R.random()<.05: o.append('names=['+', '.join(text(f'n{k}') for k in range(R.randrange(1,n+1)))+']')
    elif R.random()<.05: o.append('columns={'+', '.join(text(f'c{k}')+': '+text(pick('VARCHAR','VARCHAR',*TYPES)) for k in range(n))+'}')
    if R.random()<.05 and not any('columns=' in x for x in o): o.append('types=['+', '.join(text(pick('VARCHAR',*TYPES)) for k in range(R.randrange(1,n+1)))+']')
    if len(files)>1 and R.random()<.4: o.append('union_by_name=true')
    fs='['+', '.join(f"'{x[0]}'" for x in files)+']' if len(files)>1 else f"'{f}'"
    if not o and len(files)==1: return fs
    return pick('read_csv','read_csv','read_csv_auto')+'('+', '.join([fs]+o)+')'
ours=Ours(B,w).read
# DuckDB's types that iceblood shows as others: see docs/csv.md.
def types(ts): return [re.sub(r'\b(INTEGER|SMALLINT|TINYINT)\b','BIGINT',t).replace('HUGEINT','DECIMAL(38,0)').replace('BIGNUM','VARCHAR').replace('"NULL"','VARCHAR') for t in ts]
def known(c,o,d):
    if 'ignore_errors' in c and 'strict_mode=false' in c and not isinstance(o,str) and not isinstance(d,str) and len(d[2])<len(o[2]): return 'DuckDB leaves out all rows with quotes'
    if isinstance(d,str) and ('ESCAPE must not appear in the NULL' in d or 'union_by_name' in c and 'auto-detected' in d): return 'DuckDB picks an escape or a type that does not fit'
    for name,why in ODD.items():
        if f"'{name}" in c: return why
    if re.search(r'names=\[',c) and isinstance(o,str) and 'the option names has' in o: return 'DuckDB leaves out the first row when names has too many'
    if isinstance(d,str) and 'null_padding in conjunction with quoted new lines' in d: return 'null_padding with line ends in quotes'
    if isinstance(d,str) and not isinstance(o,str) and 'It was not possible to' in d: return 'DuckDB finds no way to read it'
    if isinstance(o,str) or isinstance(d,str): return 'an internal error of DuckDB' if isinstance(d,str) and 'INTERNAL Error' in d else None
    if '[' in c and 'union_by_name' in c: return 'columns of files with faults, or of nothing but a header'
    if '[' in c and abs(len(o[2])-len(d[2]))==1: return 'DuckDB loses the only row of a file'
    if o[0]==d[0] and any(re.fullmatch('-?inf(inity)?',str(v)) for x in d[2] for v in x): return 'infinite dates'
    a,b=[sorted(tuple(v.strip("'") for v in r) for r in x[2]) for x in (o,d)]
    if '[' in c and a==b: return 'DuckDB leaves the quotes of later files, which differ from those of the first'
    if 'skip=' in c and len(o[2])<2 and len(d[2])<2: return 'skips more rows than there are'
    if 'null_padding' in c and len(a)==len(b) and sum(x!=y and '<null>' in y for x,y in zip(o[2],d[2]))<5 and o[0]==d[0]: return 'DuckDB loses values after a comment'
    return None
calls=[]
for i in range(N):
    c=call(i)
    if re.search(ONLY,c): calls.append(c)
os.chdir(w); n=collections.Counter()
with ThreadPoolExecutor(4) as ex:
    for c,o in zip(calls,ex.map(ours,calls)):
        d=duck(c)
        if isinstance(o,str) and isinstance(d,str): n['fail in both']+=1; continue
        if not isinstance(o,str) and not isinstance(d,str) and o[0]==d[0] and o[2]==d[2] and (not o[1] or types(o[1])==types(d[1])): n['same']+=1; continue
        if why:=known(c,o,d): n['known']+=1; continue
        n['bad']+=1; print('BAD',c,flush=True)
        if isinstance(o,str) or isinstance(d,str): print('   ours',str(o if isinstance(o,str) else ('ok',o[:2],o[2][:2]))[:400],'\n   duck',str(d if isinstance(d,str) else ('ok',d[:2],d[2][:2]))[:400])
        elif o[0]!=d[0] or types(o[1])!=types(d[1]): print('   ours',str(o[:2])[:400],'\n   duck',str(d[:2])[:400])
        else:
            a,b=collections.Counter(map(tuple,o[2])),collections.Counter(map(tuple,d[2])); print('   rows',len(o[2]),len(d[2]),'only ours',str(list((a-b))[:2])[:300],'only duck',str(list((b-a))[:2])[:300])
print('seed',SEED,'calls',len(calls),dict(n),'files in '+w if n['bad'] else '')
if not n['bad']: shutil.rmtree(w)
sys.exit(1 if n['bad'] else 0)
