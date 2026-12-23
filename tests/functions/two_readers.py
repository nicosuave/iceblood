# What iceblood and DuckDB read in files, for json_files.py, csv_files.py and csv_cases.py: names and types of the columns, and all values as text.
import csv,io,subprocess,tempfile,zlib,duckdb
csv.field_size_limit(10**9)
con=duckdb.connect(); con.execute("set timezone='UTC'")
def ident(c): return '"'+c.replace('"','""')+'"'
def ask(c,names): return 'select '+', '.join(f"coalesce({ident(n)}::varchar, '<null>') as c{i}" for i,n in enumerate(names))+' from '+c
def kind(c,names): return 'select '+', '.join(f"typeof({ident(n)}) as c{i}" for i,n in enumerate(names))+' from '+c+' limit 1'
# Rows in order, or for many of them only how many there are and a sum over all, as memory is short.
def settled(rows):
    kept,n,total=[],0,0
    for r in rows:
        n+=1; total+=zlib.crc32(repr(tuple(r)).encode(errors='replace'))
        if n<=20000: kept.append(list(r))
    return sorted(kept) if n<=20000 else [[f'{n} rows',str(total)]]
def fetched(q):
    while b:=q.fetchmany(5000): yield from b
class Ours:
    def __init__(self,binary,folder): self.binary,self.folder=binary,folder
    def run(self,s):
        with tempfile.NamedTemporaryFile('w') as f: # it may be long, or have zero bytes
            f.write(s); f.flush()
            try: p=subprocess.run([self.binary,'--file',f.name],capture_output=True,timeout=120,cwd=self.folder)
            except subprocess.TimeoutExpired: return 'ERR timeout'
        if p.returncode or not p.stdout: return 'ERR '+p.stderr.decode(errors='replace')[:300]
        rows=(r or [''] for r in csv.reader(io.TextIOWrapper(io.BytesIO(p.stdout),'utf-8',newline='')))
        head=next(rows)
        return head,settled(rows)
    # Names, types and rows of the call `c`, or an error.
    def read(self,c):
        h=self.run(f'select * from {c} limit 0')
        if isinstance(h,str): return h
        a=self.run(ask(c,h[0]))
        if isinstance(a,str): return a
        t=self.run(kind(c,h[0]))
        if isinstance(t,str): return t
        return h[0],t[1][0] if t[1] else [],a[1]
# The same of DuckDB, which has to run in the folder.
def duck(c):
    try:
        names=[d[0] for d in con.execute(f'select * from {c} limit 0').description]
        return names,[t for r in con.execute(kind(c,names)).fetchall() for t in r],settled(fetched(con.execute(ask(c,names))))
    except Exception as x: return 'ERR '+str(x)[:300].replace('\n',' ')
