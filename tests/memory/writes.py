#!/usr/bin/env python3
"""Statements that write, over TPC-H data under low memory limits, beside DuckDB with the same limit: lost rows, failures, peak memory and time.

usage: writes.py ICEBLOOD OUT.jsonl --tpch LAKE [--memory MB..] [--only WORD..] [--timeout S]

LAKE is a folder of Iceberg tables from sql-compare/tpch_sf10_mk.py. COPY writes Parquet files, compared row by row (a sum of row hashes)
with those that DuckDB writes. The other statements change a table in a folder in iceblood and one in a database file in DuckDB, and the
tables are compared afterwards. Files that should be sorted are also checked for their order. Every statement runs in a process of its
own with 4 threads. Peaks are private memory (RssAnon), less what DuckDB's Python process held before. At SF10 it needs 15 GB of disk
beside OUT. Results are appended to OUT, and a run goes on where the last one ended. Linux only."""
import argparse,glob,json,os,re,shutil,subprocess,sys,tempfile,time
import duckdb,pyarrow.parquet as pq
ap=argparse.ArgumentParser(); ap.add_argument('bin'); ap.add_argument('out'); ap.add_argument('--tpch',required=True); ap.add_argument('--memory',type=int,nargs='*',default=[1000,500]); ap.add_argument('--only',nargs='*',default=[]); ap.add_argument('--timeout',type=int,default=400); a=ap.parse_args()
L,O='lineitem','orders'
WIDE=f'select l.*, o_custkey, o_orderdate, o_clerk, o_comment from {L} l join {O} on l_orderkey=o_orderkey'
# Name, query, options of COPY and the columns that each file has to be sorted by.
COPIES=[
 ('copy all',f'select * from {L}','',[]),
 ('copy filtered',f"select * from {L} where l_shipdate>=date '1995-01-01' and l_quantity>10",'',[]),
 ('copy per thread',f'select * from {L}','per_thread_output',[]),
 ('copy sorted by date',f'select * from {L} order by l_shipdate, l_orderkey, l_linenumber','',['l_shipdate','l_orderkey','l_linenumber']),
 ('copy sorted by text',f'select * from {L} order by l_comment, l_orderkey, l_linenumber','',['l_comment','l_orderkey','l_linenumber']),
 ('copy sorted by a computed key',f'select *, (l_orderkey*7919)%1000003 as k from {L} order by k, l_orderkey, l_linenumber','',['k','l_orderkey','l_linenumber']),
 ('copy by month',f'select *, year(l_shipdate) as y, month(l_shipdate) as m from {L}','partition_by (y, m)',[]),
 ('copy by day',f'select *, l_shipdate as d from {L}','partition_by (d)',[]),
 ('copy a join',WIDE,'',[]),
 ('copy a join by month',f'select *, year(o_orderdate) as y, month(o_orderdate) as m from ({WIDE})','partition_by (y, m)',[]),
 ('copy a sorted join',f'{WIDE} order by o_orderdate, l_orderkey, l_linenumber','',['o_orderdate','l_orderkey','l_linenumber']),
 ('copy a left join',f'select l.*, ps_availqty, ps_comment from {L} l left join (select * from partsupp where ps_availqty%3=0) on l_partkey=ps_partkey and l_suppkey=ps_suppkey','',[]),
 ('copy a full join',f'select a.*, b.l_orderkey as k2, b.l_linenumber as n2, b.l_comment as c2 from (select * from {L} where l_linenumber<4) a full join (select l_orderkey, l_linenumber, l_comment from {L} where l_linenumber between 2 and 5) b on a.l_orderkey=b.l_orderkey and a.l_linenumber=b.l_linenumber','',[]),
 ('copy an anti join',f'select * from {L} l where not exists (select 1 from {O} where o_orderkey=l_orderkey and o_custkey%3=0)','',[]),
 ('copy many groups',f'select l_orderkey, l_partkey, sum(l_quantity) as q, count(*) as n, max(l_comment) as c from {L} group by 1, 2','',[]),
 ('copy groups by text',f'select l_comment, count(*) as n, min(l_orderkey) as o, sum(l_extendedprice) as p from {L} group by 1','',[]),
 ('copy sorted groups',f'select l_partkey, l_suppkey, l_shipdate, sum(l_extendedprice) as p, count(*) as n from {L} group by all order by l_partkey, l_suppkey, l_shipdate','',['l_partkey','l_suppkey','l_shipdate']),
 ('copy lists',f'select l_orderkey, list(l_partkey order by l_linenumber) as ps, string_agg(l_comment, \'|\' order by l_linenumber) as cs from {L} group by 1','',[]),
 ('copy distinct rows',f'select distinct l_orderkey, l_comment, l_shipmode from {L}','',[]),
 ('copy count distinct',f'select l_partkey, count(distinct l_orderkey) as n, count(distinct l_comment) as c from {L} group by 1','',[]),
 ('copy rollup',f'select l_partkey, l_suppkey, l_shipmode, sum(l_quantity) as q, count(*) as n from {L} group by rollup (l_partkey, l_suppkey, l_shipmode)','',[]),
 ('copy numbered rows',f'select *, row_number() over (partition by l_suppkey order by l_shipdate, l_orderkey, l_linenumber) as r from {L}','',[]),
 ('copy running sums',f'select l_orderkey, l_linenumber, l_comment, sum(l_quantity) over (order by l_shipdate, l_orderkey, l_linenumber rows unbounded preceding) as s from {L}','',[]),
 ('copy latest rows',f'select * from {L} qualify row_number() over (partition by l_partkey, l_suppkey order by l_shipdate desc, l_orderkey, l_linenumber)=1','',[]),
 ('copy union',f'select l_orderkey, l_comment from {L} where l_linenumber<4 union select l_orderkey, l_comment from {L} where l_linenumber>2','',[]),
 ('copy except',f'select l_orderkey, l_partkey from {L} except all select l_orderkey, l_partkey from {L} where l_linenumber%2=0','',[]),
]
T=f'select l_orderkey as k, l_linenumber as n, l_partkey as p, l_suppkey as s, l_quantity as q, l_extendedprice as price, l_shipdate as d, l_shipmode as mode, l_comment as note from {L}'
# Name, statement and, if it doesn't begin with a full table t, None, else True.
CHANGES=[
 ('create table as',f'create table t as {T}',None,[]),
 ('create sorted table',f'create table t as {T} order by d, k, n',None,['d','k','n']),
 ('create table by month',(f'create table t partitioned by (month(d)) as {T}',f'create table t as {T}'),None,[]),
 ('create table by bucket, sorted',(f'create table t partitioned by (bucket(16, k)) as {T} order by p, k, n',f'create table t as {T}'),None,['p','k','n']),
 ('insert a join',f'insert into t select k+1000000000, n, p, s, q, price, o_orderdate, mode, o_comment from ({T}) join {O} on k=o_orderkey',True,[]),
 ('update a third','update t set price=price+1, note=\'changed \'||note where p%3=0',True,[]),
 ('update from a join',f'update t set note=o_comment, d=o_orderdate from {O} where k=o_orderkey and o_custkey%4=0',True,[]),
 ('update from a grouping','update t set price=x.m from (select p as pp, s as ss, max(price) as m from t group by 1, 2) x where p=pp and s=ss and n<4',True,[]),
 ('delete by a join',f'delete from t where k in (select o_orderkey from {O} where o_custkey%4=0)',True,[]),
 ('delete by a grouping','delete from t where (k, n) not in (select k, max(n) from t group by k)',True,[]),
 ('delete duplicates','delete from t where rowid not in (select min(rowid) from t group by k, mode)',True,[]),
 ('merge half',f'merge into t using (select l_orderkey+(case when l_orderkey%4=0 then 1000000000 else 0 end) as k2, l_linenumber as n2, l_partkey as p2, l_comment as c2, l_shipdate as d2 from {L} where l_orderkey%2=0) x on k=k2 and n=n2 when matched and p2%5=0 then delete when matched then update set note=\'merged \'||c2, p=p2+1 when not matched then insert (k, n, p, d, note) values (k2, n2, p2, d2, c2)',True,[]),
 ('merge all',f'merge into t using (select l_orderkey as k2, l_linenumber as n2, l_suppkey as s2 from {L}) x on k=k2 and n=n2 when matched then update set s=s2+1',True,[]),
 # Maintenance keeps the rows as they are.
 ('compact',("delete from t where k%7=0; call system.rewrite_data_files('t', options => map('rewrite-all', 'true'))",'delete from t where k%7=0'),True,[]),
 ('compact sorted',("call system.rewrite_data_files('t', sort_order => 'p, k, n', options => map('rewrite-all', 'true'))",'select 1'),True,['p','k','n']),
 ('compact by hilbert',("call system.rewrite_data_files('t', sort_order => 'hilbert(p, d)', options => map('rewrite-all', 'true'))",'select 1'),True,[]),
 ('compact by month',("alter table t add partition field month(d); call system.rewrite_data_files('t', options => map('rewrite-all', 'true'))",'select 1'),True,[]),
 ('merge delete files',("delete from t where k%7=0; delete from t where p%5=0; delete from t where s%11=0; call system.rewrite_position_delete_files('t', options => map('rewrite-all', 'true'))",'delete from t where k%7=0 or p%5=0 or s%11=0'),True,[]),
]
# Which of a group's rows has the lowest rowid depends on how each engine laid the table out: only the group's columns are compared.
KEPT={'delete duplicates':['k','mode']}
CHILD='''
import sys,time,duckdb,os
lake,limit,tmp,sql,db=sys.argv[1:]; c=duckdb.connect(db or ':memory:'); c.execute("set threads=4; set enable_progress_bar=false")
c.execute(f"set memory_limit='{limit}MB'"); c.execute(f"set temp_directory='{tmp}/duck.tmp'")
for t in os.listdir(lake):
    if os.path.isdir(f'{lake}/{t}/data'): c.execute(f"create or replace temp view {t} as from read_parquet('{lake}/{t}/data/**/*.parquet')")
print('ready',flush=True); sys.stdin.readline(); t=time.time(); c.execute(sql); print(time.time()-t,flush=True)
'''
def anon(p):
    try: return int(re.search(r'RssAnon:\s+(\d+)',open(f'/proc/{p.pid}/status').read())[1])/1000
    except (OSError,TypeError): return 0
def watch(p):
    t=time.time(); most=0
    while p.poll() is None:
        most=max(most,anon(p)); time.sleep(.005)
        if time.time()-t>a.timeout: p.kill(); p.wait(); return most,time.time()-t,'timeout'
    return most,time.time()-t,''
def ours(sql,limit):
    with tempfile.TemporaryFile('w+') as e:
        p=subprocess.Popen([a.bin,'--no-init','--workers','4','--folder',home,'--temp',home,*(['--memory',str(limit)] if limit else []),sql],stdout=subprocess.DEVNULL,stderr=e)
        most,s,bad=watch(p); e.seek(0); err=e.read(); m=re.search(r'(iceblood: .*)',err)
        return {'peak':most,'s':s,'error':bad or (m[1][:200] if m else f'ended with {p.returncode} {err[-200:]}' if p.returncode else '')}
def duck(sql,limit,db=''):
    with tempfile.TemporaryFile('w+') as e:
        p=subprocess.Popen([sys.executable,'-c',CHILD,a.tpch,str(limit),home,sql,db],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=e,text=True); p.stdout.readline(); base=anon(p)
        p.stdin.write('\n'); p.stdin.flush(); most,_,bad=watch(p); s=p.stdout.read(); e.seek(0); err=e.read().strip().split('\n')[-1]
        return {'peak':most-base,'s':float(s) if s.strip() else _,'error':bad or ('' if s.strip() else err[:200])}
def drop(*names):
    for n in names:
        for p in glob.glob(f'{home}/{n}'): shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
def reader(place): return f"read_parquet('{place}/**/*.parquet', hive_partitioning=true)" if os.path.isdir(place) else f"read_parquet('{place}')"
def mark(source,types=None,db=None):
    """Rows, and the sums of the hashes of whole rows and of single columns, so that a difference names its columns."""
    c=duckdb.connect(db or ':memory:',read_only=bool(db)) if db else duckdb.connect(); c.execute(f"set temp_directory='{home}/mark.tmp'; set memory_limit='8GB'")
    types=types or {n:t for n,t,*_ in c.execute(f'describe from {source}').fetchall()}
    cols=[f'"{n}"::{t}' for n,t in types.items()]
    r=c.execute(f"select count(*), sum(hash({', '.join(cols)})), {', '.join(f'sum(hash({x}))' for x in cols)} from {source}").fetchone(); c.close()
    return types,r
def unsorted(place,by):
    """Files whose rows aren't sorted by these columns. A rewrite leaves the files it replaces, which are links to those of the kept table."""
    bad=[]
    for f in glob.glob(f'{place}/**/*.parquet',recursive=True) if os.path.isdir(place) else [place]:
        if os.stat(f).st_nlink>1: continue
        last=None
        for b in pq.ParquetFile(f).iter_batches(batch_size=1<<20,columns=by):
            import pyarrow as pa
            c=duckdb.connect(); t=pa.Table.from_batches([b]).append_column('_i',pa.array(range(b.num_rows)))
            row=', '.join(f'"{x}"' for x in by)
            n=c.execute(f'select count(*) from (select row({row})<lag(row({row})) over (order by _i) as w from t) where w').fetchone()[0]
            first,final=[tuple(b.column(b.schema.get_field_index(x))[i].as_py() for x in by) for i in (0,b.num_rows-1)]
            if n or (last is not None and first<last): bad.append(os.path.basename(f)); break
            last=final
    return bad
def report(name,m,x,y,note):
    with open(a.out,'a') as f: f.write(json.dumps({'q':name,'memory':m,'same':not note,'note':note,'ours':x,'duck':y})+'\n')
    print(f"{name:32} {m:5} {x['s']:7.2f} s {x['peak']:5.0f} MB {x['error']} | DuckDB {y['s']:7.2f} s {y['peak']:5.0f} MB {y['error'][:90]} {note}",flush=True)
def compare(x,y):
    if x[1]==y[1]: return ''
    return f'DIFFERENT: {x[1][0]} rows against {y[1][0]}, columns {[n for n,p,q in zip(y[0],x[1][2:],y[1][2:]) if p!=q]}'
done=set()
if os.path.exists(a.out): done={(r['q'],r['memory']) for r in map(json.loads,open(a.out))}
home=tempfile.mkdtemp(prefix='iceblood-writes-',dir=os.path.dirname(os.path.abspath(a.out)))
def wanted(name): return [m for m in a.memory if (name,m) not in done] if not a.only or any(w in name for w in a.only) else []
try:
    for t in os.listdir(a.tpch):
        if os.path.isdir(f'{a.tpch}/{t}'): os.symlink(f'{a.tpch}/{t}',f'{home}/{t}')
    for name,q,options,by in COPIES:
        right=None
        for m in wanted(name):
            tail=f"(format parquet{', '+options if options else ''})"; drop('a','a.parquet','b','b.parquet'); end='' if options else '.parquet'
            x=ours(f"copy ({q}) to '{home}/a{end}' {tail}",m); y=duck(f"copy ({q}) to '{home}/b{end}' {tail}",m); note=''
            if not x['error']:
                if right is None:
                    if y['error']: drop('b','b.parquet'); duck(f"copy ({q}) to '{home}/b{end}' {tail}",10000)
                    right=mark(reader(f'{home}/b{end}'))
                note=compare(mark(reader(f'{home}/a{end}'),right[0]),right)
                bad=unsorted(f'{home}/a{end}',by) if by else []
                if bad: note+=f' NOT SORTED: {bad[:3]}'
            report(name,m,x,y,note)
    drop('a','a.parquet','b','b.parquet')
    if any(wanted(n) for n,_,full,_ in CHANGES if full):
        x=ours(f'create table t as {T}',0); assert not x['error'],x; os.rename(f'{home}/t',f'{home}/t.kept'); y=duck(f'create table t as {T}',10000,f'{home}/kept.db'); assert not y['error'],y
    for name,sql,full,by in CHANGES:
        right=None; mine,theirs=sql if isinstance(sql,tuple) else (sql,sql)
        for m in wanted(name):
            drop('t','b.db*','a.parquet')
            if full: shutil.copytree(f'{home}/t.kept',f'{home}/t',copy_function=os.link); shutil.copy(f'{home}/kept.db',f'{home}/b.db')
            x=ours(mine,m); y=duck(theirs,m,f'{home}/b.db'); note=''
            if not x['error']:
                if right is None:
                    if y['error']:
                        drop('b.db*')
                        if full: shutil.copy(f'{home}/kept.db',f'{home}/b.db')
                        duck(theirs,10000,f'{home}/b.db')
                    right=mark(f"(select {', '.join(KEPT.get(name,['*']))} from t)",db=f'{home}/b.db')
                z=ours(f"copy t to '{home}/a.parquet' (format parquet)",0); assert not z['error'],z
                note=compare(mark(reader(f'{home}/a.parquet'),right[0]),right); bad=unsorted(f'{home}/t/data',by) if by else []
                if bad: note+=f' NOT SORTED: {bad[:3]}'
            report(name,m,x,y,note)
finally: shutil.rmtree(home,ignore_errors=True)
