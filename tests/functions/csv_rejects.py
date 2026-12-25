# csv_rejects.py BINARY SEED N: random CSV files with faulty rows, read by iceblood and DuckDB with store_rejects: the rows, reject_errors and reject_scans.
# Files have values of wrong types, missing and extra ones, stray quotes, long lines, comments and bytes that aren't UTF-8. They have no blank
# lines and no CRLF, where DuckDB starts a row at the line feed before it, and no cut characters, which it shows with the bytes that follow. Nor do they
# have values too many that are empty, which it doesn't count, or errors in values with doubled quotes, which it shows as they are written.
import random,sys,os,tempfile,json,collections,subprocess,shutil,duckdb
from concurrent.futures import ThreadPoolExecutor
B,SEED,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
R=random.Random(SEED); w=tempfile.mkdtemp(prefix='iceblood-csv-rejects-'); pick=lambda *xs: R.choice(xs)
GOOD={'INTEGER':lambda:str(R.randrange(-9,999)),'DATE':lambda:'20%02d-0%d-1%d'%(R.randrange(99),R.randrange(1,9),R.randrange(9)),'DOUBLE':lambda:'%.2f'%(R.random()*99),'VARCHAR':lambda:pick('x','','é','a b','日本','some longer text'),'DECIMAL(9,2)':lambda:'%.2f'%(R.random()*99),'TIMESTAMP':lambda:'2024-01-0%d 10:20:3%d'%(R.randrange(1,9),R.randrange(9)),'BOOLEAN':lambda:pick('true','false')}
def make(i):
    n=pick(1,2,2,3,4,5); types=[pick(*GOOD) for _ in range(n)]; delim=pick(',',',',';','|','||'); nl='\n'; header=pick(True,False); strict=pick(True,True,False); pad=R.random()<.15; most=pick(None,None,30); comment=R.random()<.2; faulty=pick(.02,.2,.6)
    files=[]
    for k in range(pick(1,1,1,2,3)):
        lines=[]
        if header: lines.append(delim.join(f'c{j}' for j in range(n)).encode())
        for _ in range(pick(0,3,10,10,40,3000 if R.random()<.2 else 5)):
            if comment and R.random()<.05: lines.append(b'# a remark'); continue
            v=[(GOOD[t]() if R.random()>faulty/2 else pick('bad','12x','ü',' 7','2024-13-01')).encode() for t in types]
            if R.random()<.1: j=R.randrange(n); v[j]=b'"'+v[j].replace(b' ',pick(b' ',b' ',b'""' if types[j]=='VARCHAR' else b' ',delim.encode(),b'\n'))+b'"'
            if R.random()<faulty/4: v=v[:R.randrange(1,n+1)]
            if R.random()<faulty/4: v+=[pick(b'1',b'extra',b'"q"') for _ in range(pick(1,2))]
            if R.random()<faulty/8 and strict: j=R.randrange(len(v)); v[j]=b'"ab"cd'
            if R.random()<faulty/8: j=R.randrange(len(v)); v[j]=pick(b'a\xffb',b'\xff',b'1\xff\xff')
            if R.random()<faulty/8: v[-1]=b'l'*pick(40,200)
            # Nor a blank line of one empty value, or a row of just the most bytes, which it counts with its line break or without.
            line=delim.encode().join(v)
            if line and len(line)!=most: lines.append(line)
        name=f'f{i}_{k}.csv'; open(f'{w}/{name}','wb').write(nl.encode().join(lines)+(nl.encode() if R.random()<.8 else b'')); files.append(name)
    o=['auto_detect=false','columns={'+', '.join(f"'c{j}': '{t}'" for j,t in enumerate(types))+'}',f"delim='{delim}'","quote='\"'","escape='\"'",f'header={str(header).lower()}',f'strict_mode={str(strict).lower()}','store_rejects=true']
    if pad: o.append('null_padding=true')
    if comment: o.append("comment='#'")
    if most: o.append(f'max_line_size={most}')
    if R.random()<.1: o.append(f'rejects_line_size_limit={pick(1,3,5,8)}')
    if R.random()<.2: o.append(f'parallel={pick("true","false")}')
    return f"read_csv([{', '.join(chr(39)+f+chr(39) for f in files)}], {', '.join(o)})"
ERRORS="select file_id, line, line_byte_position, byte_position, column_idx, column_name, error_type::varchar as error_type, csv_line, error_message from reject_errors"
SCANS="select file_id, file_path, delimiter, quote, escape, newline_delimiter, skip_rows, has_header, columns, user_arguments from reject_scans"
# DuckDB's message ends where the value has a line break.
def cut(r):
    if 'error_message' in r: r['error_message']=r['error_message'].split('\n')[0]
    return r
def rows(p): return sorted((json.dumps(cut(json.loads(l)),ensure_ascii=False) for l in open(p,encoding='utf-8',errors='replace')))
def script(c,i,who): return [f"copy (select * from {c}) to '{who}{i}.json'",f"copy ({ERRORS}) to '{who}{i}e.json'",f"copy ({SCANS}) to '{who}{i}s.json'"]
def ours(i,c):
    open(f'{w}/{i}.sql','w').write(';\n'.join(script(c,i,'o'))+';')
    p=subprocess.run([B,'--file',f'{i}.sql'],capture_output=True,cwd=w,timeout=120)
    return 'ERR '+p.stderr.decode(errors='replace')[:300] if p.returncode else [rows(f'{w}/o{i}{s}.json') for s in ('','e','s')]
def duck(i,c):
    con=duckdb.connect()
    try:
        for s in script(c,i,'d'): con.execute(s)
    except Exception as x: return 'ERR '+str(x)[:300].replace('\n',' ')
    return [rows(f'{w}/d{i}{s}.json') for s in ('','e','s')]
os.chdir(w); n=collections.Counter(); calls=[make(i) for i in range(N)]
with ThreadPoolExecutor(4) as ex:
    for i,(c,o) in enumerate(zip(calls,ex.map(ours,range(N),calls))):
        d=duck(i,c)
        if isinstance(o,str) and isinstance(d,str): n['fail in both']+=1; continue
        if isinstance(d,str) and 'CSV Error on Line' in d and not isinstance(o,str): n['DuckDB fails all the same']+=1; continue
        if o==d: n['same']+=1; n['errors']+=len(o[1]); continue
        n['bad']+=1; print('BAD',i,c,flush=True)
        if isinstance(o,str) or isinstance(d,str): print('   ours',str(o)[:300],'\n   duck',str(d)[:300]); continue
        for what,a,b in zip(('rows','errors','scans'),o,d):
            x,y=collections.Counter(a),collections.Counter(b)
            if x!=y: print('  ',what,len(a),len(b),'\n     only ours',str(list((x-y))[:2])[:700],'\n     only duck',str(list((y-x))[:2])[:700])
print('seed',SEED,'calls',len(calls),dict(n),'files in '+w if n['bad'] else '')
if not n['bad']: shutil.rmtree(w)
sys.exit(1 if n['bad'] else 0)
