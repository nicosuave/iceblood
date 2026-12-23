# json_files.py BINARY SEED N [REGEX]: random JSON files read by iceblood and DuckDB: names and types of columns, values, nulls and errors.
# Files differ in layout, packing and what is in them, and calls in their options. REGEX picks calls.
import random,subprocess,sys,os,tempfile,duckdb,csv,io,collections,json,re,shutil,gzip
from concurrent.futures import ThreadPoolExecutor
import zstandard
csv.field_size_limit(10**9)
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); ONLY=sys.argv[4] if len(sys.argv)>4 else ''
R=random.Random(SEED); w=tempfile.mkdtemp(prefix='iceblood-json-files-')
KEYS=['a','b','c','id','name','a b','x.y','é','A','n\\m','q"q','']
pick=lambda *xs: R.choice(xs)
def q(s): return json.dumps(s,ensure_ascii=R.random()<.3)
def two(n): return '%02d'%n
def day(f): return f.replace('Y',str(R.randrange(1900,2100))).replace('y',two(R.randrange(100))).replace('m',two(R.randrange(1,13))).replace('d',two(R.randrange(1,29)))
def clock(f): return f.replace('H',two(R.randrange(24))).replace('I',two(R.randrange(1,13))).replace('M',two(R.randrange(60))).replace('S',two(R.randrange(60))).replace('f',str(R.randrange(10**6)))
# Each kind makes a function that gives values of one form.
def kinds(d):
    f=pick('Y-m-d','Y-m-d','m-d-Y','d-m-Y','m-d-y','y-m-d','Y/m/d'); t=pick('Y-m-d H:M:S','Y-m-dTH:M:S','Y-m-dTH:M:SZ','Y-m-d H:M:S.f','Y-m-dTH:M:S.fZ','Y-m-dTH:M:S+02:00','Y-m-d H:M','m-d-Y I:M:S PM','d-m-Y H:M:S','Y-m-d H:M:S+02')
    k=[lambda:str(R.randrange(-5,1000)),lambda:str(R.randrange(10**12)),lambda:pick('1.5','-2.25','1e3','100.0','3','0.1','1E-7'),lambda:pick('true','false'),lambda:'null',
       lambda:q(pick('x','','é','a"b','line\nbreak','日本','longer text than the others are')),lambda:q(day(f)),lambda:q(clock(day(t).replace('.f','.F').replace('F','f')) if 'f' in t else clock(day(t))),
       lambda:q(clock('H:M:S')),lambda:q('%08x-0000-4000-8000-%012x'%(R.randrange(2**32),R.randrange(2**48))),lambda:pick('18446744073709551615','9223372036854775808','5','-9223372036854775808'),lambda:q(str(R.randrange(1000))),
       lambda:q(pick('2020-01-01','2020-01-01 10:20:30')),lambda:q(pick('2020-01-01T10:20:30','2020-01-01T10:20:30Z')),lambda:pick('1','"a"','[1]','{"z":1}'),lambda:pick('123456789012345678901234567890','1.23456789012345678901'),lambda:'{}',lambda:'[]']
    if d>0:
        inner,other=kinds(d-1),kinds(d-1); ks=R.sample(KEYS[:7],R.randrange(1,4)); many=R.random()<.3
        k+=[lambda:'['+pick(',',', ').join(maybe(inner) for _ in range(R.randrange(4)))+']']*3
        k+=[lambda:'{'+','.join(q(x)+':'+maybe(inner if i%2 else other) for i,x in enumerate(ks) if R.random()<.9)+'}']*3
        if many: k+=[lambda:'{'+','.join(q('k%d'%i)+':'+maybe(inner) for i in R.sample(range(400),3))+'}']*2
    return R.choice(k)
def maybe(f): return 'null' if R.random()<.07 else f()
def broken(s):
    i=R.randrange(len(s)+1)
    return pick(s[:i],s+' x',s[:i]+R.choice('{}[],:"\\')+s[i:],'nope',s+(s if s[0]=='{' else ' x'))
def lines(): # some rows of one form
    cols=[(k,kinds(2)) for k in R.sample(KEYS,R.randrange(1,5))]; r=R.random(); alone=kinds(2)
    share=pick(1,1,.9,.5); sort=R.random()<.8
    def row():
        if r<.12: return maybe(alone)
        c=cols if sort else R.sample(cols,len(cols)); sep=pick(',',', ')
        s='{'+sep.join(q(k)+pick(':',': ')+maybe(f) for k,f in c if R.random()<=share)+'}'
        if R.random()<.004: s=pick('null','[1]','7','{"new":1}','{"a":1,"a":2}')
        # Longer than what is read past the end of a part.
        if R.random()<.0003: s=s[:-1]+(', ' if s[1:-1].strip() else '')+'"long":"'+'x'*R.randrange(150000)+'"}' if s[0]=='{' else s
        return s
    return row
BARE=set()
def write(name,row,n):
    rows=[row() for _ in range(n)]
    # DuckDB takes a number, true, false or null to end at the next comma or bracket, and one value after another for one.
    form=pick('lines','lines','lines','array','values') if all(x[0] in '{["' for x in rows) else 'lines'
    if any(x[0] not in '{["' for x in rows): BARE.add(name)
    if form=='lines':
        wrong=R.random()<.15
        s=''.join((broken(x) if wrong and R.random()<.1 else x)+pick('\n','\n','\n','\r\n','\n\n',' \n  ') for x in rows)
        if R.random()<.3: s=s.rstrip()
    elif form=='array': s=pick('','','  ','\n')+'['+pick(',',',\n',' , ').join(rows)+']'+pick('','\n')
    else: s=pick(' ','\n','').join(json.dumps(json.loads(x),indent=pick(None,1)) for x in rows)
    if R.random()<.03: s=s[:-3]
    b=s.encode(); pack=pick('','','','','.gz','.zst')
    if pack=='.gz': b=gzip.compress(b)
    if pack=='.zst': b=zstandard.compress(b)
    open(f'{w}/{name}{pack}','wb').write(b); return f'{name}{pack}'
TYPES=['BIGINT','DOUBLE','VARCHAR','JSON','DATE','TIMESTAMP','BOOLEAN','BIGINT[]','STRUCT(a BIGINT, b VARCHAR)','MAP(VARCHAR, JSON)','DECIMAL(18,3)','JSON[]','UUID','TIME']
def call(i):
    row=lines(); files=[write(f'd{i}_{k}.json',row if R.random()<.7 else lines(),20000 if R.random()<.04 else pick(0,1,3,30,30,30,3000)) for k in range(pick(1,1,1,1,2,3))]
    fn=pick(*['read_json']*8,'read_json_auto','read_ndjson','read_json_objects','read_ndjson_objects'); o=[]
    if R.random()<.25: o.append('ignore_errors=true')
    if R.random()<.08: o.append("format='%s'"%pick('auto','nd','newline_delimited','array','unstructured'))
    if R.random()<.05: o.append('filename=true')
    if 'objects' not in fn:
        if R.random()<.1: o.append('records='+pick("'auto'","'true'","'false'",'true','false'))
        if R.random()<.08: o.append('maximum_depth=%d'%pick(-1,0,1,2,3))
        if R.random()<.08: o.append('sample_size=%d'%pick(-1,1,2,20))
        if R.random()<.06: o.append('map_inference_threshold=%d'%pick(-1,0,1,2,3,10))
        if R.random()<.06: o.append('field_appearance_threshold=%s'%pick('0','0.3','1'))
        if R.random()<.06: o.append('convert_strings_to_integers=true')
        if R.random()<.05: o.append('union_by_name=true')
        if R.random()<.04: o.append("dateformat='%s'"%pick('%d-%m-%Y','iso','%Y/%m/%d'))
        if R.random()<.04: o.append("timestampformat='%s'"%pick('%Y-%m-%dT%H:%M:%SZ','iso','%Y-%m-%d %H:%M'))
        if R.random()<.12:
            n=pick(1,1,2,3)
            # With one column DuckDB decides for each file whether it is the whole row.
            if n==1 and len(files)>1 and not any('records' in x for x in o): o.append('records='+pick("'true'","'false'"))
            o.append('columns={'+', '.join("'%s': '%s'"%(k,pick(*TYPES)) for k in R.sample(KEYS[:-1],n))+'}')
    p="'%s'"%files[0] if len(files)==1 else '['+','.join("'%s'"%f for f in files)+']'
    if len(files)==1 and not o and R.random()<.3: return p
    return f"{fn}({', '.join([p]+o)})"
def run(s):
    p=subprocess.run([B,s],capture_output=True,timeout=60,cwd=w)
    if p.returncode or not p.stdout: return 'ERR '+p.stderr.decode()[:300]
    return [r or [''] for r in csv.reader(io.StringIO(p.stdout.decode(),newline=''))]
def ident(c): return '"'+c.replace('"','""')+'"'
def ask(c,names): return 'select '+', '.join(f"coalesce({ident(n)}::varchar, '<null>') as c{i}" for i,n in enumerate(names))+' from '+c
def kind(c,names): return 'select '+', '.join(f"typeof({ident(n)}) as c{i}" for i,n in enumerate(names))+' from '+c+' limit 1'
def ours(c):
    h=run(f'select * from {c} limit 0')
    if isinstance(h,str): return h
    a=run(ask(c,h[0]))
    if isinstance(a,str): return a
    t=run(kind(c,h[0]))
    return h[0],t[1] if len(t)>1 else [],sorted(a[1:])
con=duckdb.connect(); con.execute("set timezone='UTC'"); os.chdir(w)
def duck(c):
    try:
        names=[d[0] for d in con.execute(f'select * from {c} limit 0').description]
        return names,[t for r in con.execute(kind(c,names)).fetchall() for t in r],sorted(map(list,con.execute(ask(c,names)).fetchall()))
    except Exception as x: return 'ERR '+str(x)[:300].replace('\n',' ')
# What of a type is ours alone: whole numbers of both signs stay BIGINT where they fit, more is a decimal, and what is null throughout is JSON.
def plain(t): return re.sub(r'\b(INTEGER|HUGEINT|DECIMAL\(38,0\))','BIGINT',t.replace('"NULL"','JSON').replace('"',''))
DATE=re.compile(r'(\d\d)?\d\d-\d\d-\d\d')
def known(o,d,c):
    # One of several files ends in the middle of a value, which DuckDB says of the file alone, but not always of all.
    if isinstance(o,str) and isinstance(d,str): return False
    if isinstance(o,str):
        m=re.search(r'malformed JSON in (\S+), .*unexpected end of data',o)
        return bool(m) and len(re.findall(r"'d\d+_",c))>1 and isinstance(duck(c.split('(')[0]+f"('{m[1]}')"),str)
    # An empty file has no records, says DuckDB, and we that it has none that are wrong.
    if isinstance(d,str) and 'expected records' in d and any(os.path.getsize(f)<20 for f in re.findall(r"'(d\d+_\d+\.json[.a-z]*)'",c)): return True
    # A number, true, false or null with another value after it, which is all nulls with ignore_errors.
    if "'unstructured'" in c and any(f in BARE for f in re.findall(r"'(d\d+_\d+\.json)",c)): return True
    # A type that not all of the sample fits.
    if isinstance(d,str): return 'JSON transform error' in d and 'columns=' not in c
    # DuckDB finds the order of day, month and year anew in each batch, and we once for all files.
    if o[0]!=d[0]: return False
    if list(map(plain,o[1]))!=list(map(plain,d[1])):
        moments=lambda ts: [re.sub(r'\b(DATE|TIMESTAMP( WITH TIME ZONE)?|TIME)\b','VARCHAR',plain(t)) for t in ts]
        return len(re.findall(r"'d\d+_",c))>1 and moments(o[1])==moments(d[1])
    flat=lambda rows: sorted([DATE.sub(lambda m: ''.join(sorted(m[0])),x) for x in r] for r in rows)
    return len(o[2])==len(d[2]) and flat(o[2])==flat(d[2])
# KEEP names a folder for the files of calls that differ.
KEEP=os.environ.get('KEEP')
calls=[c for c in (call(i) for i in range(N)) if re.search(ONLY,c)]
bad=0;good=0;fails=0;shown=0;skipped=0
with ThreadPoolExecutor(3) as ex:
    for c,o in zip(calls,ex.map(ours,calls)):
        d=duck(c)
        if isinstance(o,str) and isinstance(d,str): fails+=1; continue
        if not isinstance(o,str) and not isinstance(d,str) and o[0]==d[0] and o[2]==d[2] and (not o[1] or list(map(plain,o[1]))==list(map(plain,d[1]))): good+=1; continue
        if known(o,d,c): skipped+=1; continue
        bad+=1
        if shown>=25: continue
        shown+=1; print('BAD',c)
        if KEEP:
            for f in re.findall(r"'(d\d+_\d+\.json[.a-z]*)'",c): shutil.copy(f,KEEP)
        if isinstance(o,str) or isinstance(d,str): print('   ours',o if isinstance(o,str) else ('ok',o[:2],o[2][:2]),'\n   duck',d if isinstance(d,str) else ('ok',d[:2],d[2][:2])); continue
        if o[0]!=d[0] or list(map(plain,o[1]))!=list(map(plain,d[1])): print('   ours',o[:2],'\n   duck',d[:2])
        else:
            a,b=collections.Counter(map(tuple,o[2])),collections.Counter(map(tuple,d[2])); print('   rows',len(o[2]),len(d[2]),'only ours',list((a-b))[:2],'only duck',list((b-a))[:2])
os.chdir('/'); shutil.rmtree(w)
print('seed',SEED,'calls',len(calls),'bad',bad,'same',good,'fail in both',fails,'known',skipped)
sys.exit(1 if bad else 0)
