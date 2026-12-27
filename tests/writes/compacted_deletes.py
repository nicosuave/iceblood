"""compacted_deletes.py ICEBLOOD SEED TABLES: random partitioned tables that are inserted into, deleted from, updated and compacted in between,
sorted and not, have the rows that DuckDB has after the same statements. A compaction of a table with more than FEW_DELETES delete files
(pkg/engine/recast.blood) hands each batch its own: build with 0 there to test that on every table."""
import random, shutil, subprocess, sys, tempfile
import duckdb
B,S,N=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]); bad=0
for k in range(N):
    r=random.Random(f'{S}-{k}'); d=tempfile.mkdtemp(prefix='cmp-'); v=r.choice([2,3]); n=r.choice([300,2000]); m=r.choice([1,7,60,250])
    part=r.choice(['p','p','bucket(5, a)','truncate(3, b)','p, truncate(1, b)','x','truncate(2, p)']); mode=lambda: r.choice(['merge-on-read']*3+['copy-on-write'])
    src=f"select i::int a, nullif(i % {m}, 3)::int p, 'v'||(i%{r.choice([3,40])}) b, (case when i%11=0 then null else i%5 end)::int x from range({n}) r(i)"
    q=[f"create table t (a int, p int, b varchar, x int) partitioned by ({part}) with ('format-version'='{v}','write.delete.mode'='{mode()}','write.update.mode'='{mode()}')"]
    c=duckdb.connect(); c.execute('create table t (a int, p int, b varchar, x int)')
    def both(s): q.append(s); c.execute(s)
    both('insert into t '+src)
    for _ in range(r.randint(1,5)):
        w=r.choice([f'a % {r.randint(2,9)} = 1',f'p = {r.randrange(m)}','x is null',f'a between {r.randrange(n)} and {r.randrange(n)}',"b = 'v1'"])
        both(r.choice([f'delete from t where {w}',f'delete from t where {w}',f'update t set x = {r.randint(0,9)} where {w}',f"update t set b = 'w' where {w}",f'insert into t select * from ({src}) where {w}']))
        if r.random()<.2 and part=='p': q.append('alter table t add partition field bucket(2, a)'); part=''
        if r.random()<.35: q.append(f"call system.rewrite_data_files(table => 't'{r.choice(['',chr(44)+chr(32)+'strategy => '+chr(39)+'sort'+chr(39)+', sort_order => '+chr(39)+'b desc, a'+chr(39)])}, options => map('rewrite-all','{r.choice(['true','true','false'])}'{r.choice(['',''', 'remove-dangling-deletes','true' '''])}))")
    q.append(f"call system.rewrite_data_files(table => 't'{r.choice(['',', strategy => '+chr(39)+'sort'+chr(39)+', sort_order => '+chr(39)+'x, b'+chr(39)])}, options => map('rewrite-all','true'))")
    q.append("copy (select * from t order by all) to 'out.csv'")
    p=subprocess.run([B,'--folder',d],input=';\n'.join(q)+';\n',capture_output=True,text=True,cwd=d)
    try: got=duckdb.sql(f"select * from read_csv('{d}/out.csv',columns={{a:'int',p:'int',b:'varchar',x:'int'}},header=true) order by all").fetchall()
    except Exception as e: got=[str(e)[:200]]
    want=c.execute('select * from t order by all').fetchall()
    err=[l for l in (p.stdout+p.stderr).split('\n') if 'rror' in l or 'iceblood:' in l]
    if got!=want or err: bad+=1; print('BAD',k,len(got),len(want),err[:3],'\n '+'\n '.join(x[:260] for x in q),flush=True)
    shutil.rmtree(d)
print(N, 'tables', bad, 'bad'); sys.exit(bad > 0)
