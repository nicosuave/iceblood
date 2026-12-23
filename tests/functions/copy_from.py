# copy_from.py BINARY: COPY .. FROM for CSV and JSON files into a table, by iceblood and DuckDB: the rows, or whether it fails.
import duckdb,subprocess,sys,tempfile,os,shutil,csv,io
from concurrent.futures import ThreadPoolExecutor
B=sys.argv[1]; w=tempfile.mkdtemp(prefix='iceblood-copy-from-'); AB='a varchar, b bigint'; S='a varchar, b varchar'
C=[(b,o,AB,'','x.csv') for b,o in [(b'a,b\n007,1\n',''),(b'x,y\n007,1\n',''),(b'b,a\n1,007\n',''),(b'007,1\n008,2\n',''),(b'a,b\n007,1\n','(header)'),(b'a|b\n007|1\n',''),(b'a|b\n007|1\n',"(delim '|')"),(b'a,b\n007,1\n',"(delim '|')"),(b'a,b,c\n007,1,2\n',''),(b'a\n007\n',''),(b'a,b\n007,z\nx,2\n','(ignore_errors)'),
  (b'a,b\n007,z\nx,2\n',''),(b'a,b\nNA,2\n',"(nullstr 'NA')"),(b'a,b\nNA,2\n,3\n',"(nullstr ('NA',''))"),(b'a,b\nNA,2\n',"(auto_detect false)"),(b'a,b\nNA,2\n',"(auto_detect false, header)"),(b'a,b\nNA,2\n,3\n',"(nullstr 'NA', force_not_null (a))"),(b'a,b\nNA,2\n','(all_varchar)'),(b'a,b\nNA,2\n','(filename true)'),
  (b'a,b\nq,2\n','(sample_size 1)'),(b'#x\nq,2\n','(skip 1)'),(b"a,b\n'q,r',2\n","(quote '''')"),(b'a,b\nq,2\n','(format csv, bogus 1)'),(b'','')]]
C+=[(b,o,S,'','x.csv') for b,o in [(b'a,b\nc,d\n',''),(b'x,y\nc,d\n',''),(b'x,y\nc,d\n','(header false)')]]
C+=[(b'b\n1\n','',AB,'(b)','x.csv'),(b'1\n','',AB,'(b)','x.csv'),(b'5,q\n','',AB,'(b, a)','x.csv'),(b'5,q\n','',AB,'(b, zz)','x.csv'),(b'a,b\nNA,2\n',"(null 'NA', format csv)",AB,'','x.txt'),(b'a,b\nq,2\n','',AB,'','x.txt'),(b'a,b\nq,2\n','(format bogus)',AB,'','x.csv'),
  (b'a\n05/01/2020\n',"(dateformat '%d/%m/%Y')",'a date','','x.csv'),(b'a\n05/01/2020\n','','a date','','x.csv'),(b'a,b,c,d\n1.55,2020-01-01 10:00:00,true,3\n','','a decimal(9,1), b timestamp, c boolean, d integer','','x.csv'),(b'3000000000\n','','a integer','','x.csv')]
C+=[(b,o,AB,'','x.json') for b,o in [(b'{"a":"q","b":2}\n',''),(b'{"b":2,"a":"q"}\n{"c":2}\n',''),(b'[{"b":2},{"a":"5"}]\n','(array)'),(b'[{"b":2},{"a":"5"}]\n','(array true)'),(b'[{"b":2},{"a":"5"}]\n',''),(b'{"a":"q","b":"zz"}\n{"b":2}\n','(ignore_errors true)'),(b'{"a":"q","b":"zz"}\n',''),(b'{"a":"q","b":2}\n','(auto_detect false)'),(b'{"a":"q","b":2}\n','(delim 1)')]]
C+=[(b'{"b":2}\n','',AB,'(b)','x.json'),(b'{"a":"q","b":2}\n','(format json)',AB,'','x.txt'),(b'{"a":"05/01/2020"}\n',"(dateformat '%d/%m/%Y')",'a date','','x.json'),(b'{"a":[1,2],"s":{"x":1,"y":"t"}}\n','','a bigint[], s struct(x bigint, y varchar)','','x.json')]
def ours(i):
    b,o,cols,sub,n=C[i]; d=f'{w}/{i}'; os.makedirs(d+'/lake'); open(f'{d}/{n}','wb').write(b); q="cast(columns(*) as varchar)"
    open(d+'/q.sql','w').write(f"create table t({cols}); copy t{sub} from '{d}/{n}' {o}; from t;")
    r=subprocess.run([B,'--folder',d+'/lake','--file',d+'/q.sql'],capture_output=True,text=True)
    return r.stderr[:200] if r.returncode else sorted(list(x) for x in csv.reader(io.StringIO(r.stdout)) if x)
with ThreadPoolExecutor(4) as ex: got=list(ex.map(ours,range(len(C))))
bad=both=0
for i,(b,o,cols,sub,n) in enumerate(C):
    c=duckdb.connect(); c.execute(f'create table t({cols})')
    try:
        c.execute(f"copy t{sub} from '{w}/{i}/{n}' {o}"); c.execute(f"copy t to '{w}/{i}/d.csv' (nullstr 'NULL', force_quote *)"); d=sorted(list(x) for x in csv.reader(open(f'{w}/{i}/d.csv')))
    except Exception as e: d=str(e)[:200]
    a=got[i]
    if isinstance(a,str) and isinstance(d,str): both+=1; continue
    # What the other statements print comes before the rows.
    if isinstance(a,list) and isinstance(d,list) and all(x in a for x in d) and len(a)-len(d) in range(5) and (len(a)-len(d)==len(got[0])-2 if isinstance(got[0],list) else True): continue
    bad+=1; print('BAD',b,o,cols,sub,n,'\n   ours',a,'\n   duck',d)
print(len(C),'statements,',both,'fail in both,',bad,'bad'); shutil.rmtree(w); sys.exit(bad>0)
