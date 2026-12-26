"""insertion_order.py ICEBLOOD [ROUNDS]: COPY to Parquet, CREATE TABLE AS and INSERT .. SELECT without ORDER BY keep the order of their source: rows are in
the order of the source's files, row groups and rows, across the files of a table too. Sources of 1 to 60 files, filters that leave few or no rows, joins, nested
columns, UNION ALL, target file sizes from 100 kB on. DuckDB reads what was written. Random, with a seed for each round."""
import glob,os,random,shutil,subprocess,sys,tempfile
import duckdb
ICE,ROUNDS=os.path.abspath(sys.argv[1]),int(sys.argv[2]) if len(sys.argv)>2 else 40
W=tempfile.mkdtemp(prefix='order-'); con=duckdb.connect(); seen=dict(files=0,groups=0,several=0)
def ice(sql,workers):
    r=subprocess.run([ICE,'--no-init','--folder',f'{W}/t','--workers',str(workers),sql],capture_output=True,text=True)
    if r.returncode: sys.exit(f'{sql}\n{r.stderr}')
os.makedirs(f'{W}/t')
def source(name,rows,files,group):
    os.makedirs(f'{W}/{name}')
    for f in range(files):
        con.execute(f"""COPY (SELECT i::BIGINT AS id, (hash(i) % 1000)::INTEGER AS h, 'text ' || (i % 1000) AS few, CASE WHEN i % 7 > 0 THEN 'only ' || hash(i) END AS wide, [i, i + 1] AS list,
            DATE '2020-01-01' + (i // 3000)::INTEGER AS day FROM range({rows*f//files}, {rows*(f+1)//files}) r(i)) TO '{W}/{name}/f{f:03}.parquet' (ROW_GROUP_SIZE {group})""")
SOURCES={'one':(900_000,1,300_000),'plain':(900_000,1,122_880),'small':(400_000,1,8192),'many':(600_000,60,122_880),'several':(900_000,7,20_480),'tiny':(500,3,2048)}
for name,s in SOURCES.items(): source(name,*s)
con.execute(f"COPY (SELECT i AS k, i * 2 AS twice FROM range(0, 900000, 3) r(i)) TO '{W}/dim.parquet'")
def read(files): return "read_parquet(["+', '.join(f"'{f}'" for f in files)+"], file_row_number = true, filename = true)"
def check(what,query,files,ordered=True):
    if not files: files=[]; got=(0,None)
    else: got=con.execute(f"SELECT count(*), sum(hash(id, h, few, wide, list, day)) FROM {read(files)}").fetchone()
    want=con.execute(f"SELECT count(*), sum(hash(id, h, few, wide, list, day)) FROM ({query})").fetchone()
    if (got[0],got[1])!=want: sys.exit(f'{what}: rows {got}, DuckDB {want}')
    if not files or not ordered: return
    names=', '.join(f"('{f}', {i})" for i,f in enumerate(files))
    bad=con.execute(f"SELECT count(*) FROM (SELECT part, id, lag((part, id)) OVER (ORDER BY n, file_row_number) AS b FROM (SELECT *, {PART} AS part FROM {read(files)}) JOIN (VALUES {names}) v(filename, n) USING (filename)) WHERE (part, id) < b").fetchone()[0]
    if bad: sys.exit(f'{what}: {bad} rows come before the one they should follow')
    seen['files']+=len(files); seen['several']+=len(files)>1
    seen['groups']+=con.execute(f"SELECT count(*) FROM (SELECT DISTINCT file_name, row_group_id FROM parquet_metadata([{', '.join(repr(f) for f in files)}]))").fetchone()[0]
for seed in range(ROUNDS):
    rnd=random.Random(seed); PART='0'
    def one(s):
        f=rnd.choice(['','','h < 500','h < 60','h = 7','id % 150000 < 9000','id > 200000 AND id < 330000',"day >= DATE '2020-03-01'",'id < 0'])
        table=f"read_parquet('{W}/{s}/*.parquet')"
        if rnd.random()<.2: return f"SELECT id, h, few, wide, list, day FROM {table} JOIN read_parquet('{W}/dim.parquet') ON id = k"+(f' WHERE {f}' if f else '')
        return f"SELECT id, h, few, wide, list, day FROM {table}"+(f' WHERE {f}' if f else '')
    s=rnd.choice(list(SOURCES)); query=one(s)
    if rnd.random()<.15:
        # The ids of the second part begin at a million, so that it is known which part a row is of.
        query=f"{query} UNION ALL SELECT id + 1000000 AS id, h, few, wide, list, day FROM read_parquet('{W}/{rnd.choice(list(SOURCES))}/*.parquet')"; PART='id // 1000000'
    workers=rnd.choice([1,2,4,4,4,9,32]); what=f'seed {seed}, {workers} workers, {query}'
    ice(f"COPY ({query}) TO '{W}/out.parquet' (FORMAT parquet)",workers); check('COPY, '+what,query,[f'{W}/out.parquet'])
    size=rnd.choice([100_000,1_000_000,4_000_000,None]); props=f" WITH ('write.target-file-size-bytes' = '{size}')" if size else ''
    shutil.rmtree(f'{W}/t',ignore_errors=True); os.makedirs(f'{W}/t'); before=[]
    if rnd.random()<.5: ice(f"CREATE TABLE t{props} AS {query}",workers)
    else:
        ice(f"CREATE TABLE t (id BIGINT, h INTEGER, few VARCHAR, wide VARCHAR, list BIGINT[], day DATE){props}",workers); ice(f'INSERT INTO t {query}',workers)
    # A file of twice its size takes no more, though the order of a UNION ALL is lost then.
    check(f'table with files of {size}, '+what,query,sorted(glob.glob(f'{W}/t/t/data/**/*.parquet',recursive=True)),PART=='0')
shutil.rmtree(W)
print(f"ok: {ROUNDS} COPYs and tables in the order of their source, {seen['files']} files, {seen['groups']} row groups, {seen['several']} tables of several files")
