#!/usr/bin/env python3
"""Time, CPU time and peak memory of groupings, a join and a full sort of 10 million rows under several limits, each query alone.

usage: hungry.py ICEBLOOD [--memory 8000 1000 600 300] [--workers 3] [--clickhouse PROGRAM] [--duckdb] [--only group top two export join sort] [--folder DIR]

The rows have a key without repeats, a number of 1,000 values and a name of 17 to 23 bytes of which the first 16 are alike and none repeats. They
are made once as an Iceberg table in ten files, which the other engines read as plain Parquet files, and kept in DIR if given. Fails if iceblood
fails or if two answers differ."""
import argparse,os,re,subprocess,sys,tempfile,time

Q=dict(group="select count(*), max(s), max(c) from (select name, sum(v) s, count(*) c from T group by name) t",
       top="select name, count(*) c from T group by name order by c desc, name limit 10",
       two="select count(*), max(s) from (select name, k, sum(v) s from T group by name, k) t",
       export="select name, sum(v) s, count(*) c from T group by name",
       join="select count(*), sum(x.v) from T x join T y on x.k = y.k + 1 and x.name <> y.name",
       sort="select max(r), sum(v) from (select v, row_number() over (order by name, v, k) as r from T) t")
p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument('iceblood'); p.add_argument('--memory',nargs='+',default=['8000','1000','600','300']); p.add_argument('--workers',default='3')
p.add_argument('--clickhouse'); p.add_argument('--duckdb',action='store_true'); p.add_argument('--only',nargs='+',default=list(Q)); p.add_argument('--folder')
a=p.parse_args(); a.iceblood=os.path.abspath(a.iceblood); tmp=tempfile.TemporaryDirectory(prefix='iceblood-hungry-')
lake=os.path.abspath(a.folder or tmp.name+'/lake'); files=lake+'/big/data/**/*.parquet'
if not os.path.exists(lake+'/big'):
    os.makedirs(lake,exist_ok=True)
    def ran(q): subprocess.run([a.iceblood,'--no-init','--folder',lake,q],check=True,stdout=subprocess.DEVNULL)
    ran('create table big(k bigint, v integer, name varchar)')
    for i in range(10): ran(f"insert into big select r::bigint, (r * 7919 % 1000)::integer, 'customer number ' || (r * 104729 % 10000000) from range({i*1000000},{(i+1)*1000000}) x(r)")

def query(q,engine,table):
    """The SQL of a query. The groups of `export` go to a Parquet file, whose rows aren't compared."""
    sql=Q[q].replace('T',table); out=tmp.name+'/out.parquet'
    if q!='export': return sql
    return f"{sql} into outfile '{out}' truncate format Parquet" if engine=='clickhouse' else f"copy ({sql}) to '{out}' (format parquet)"

def timed(cmd):
    begin=time.monotonic(); x=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT); out=x.stdout.read().decode(errors='replace')
    _,st,ru=os.wait4(x.pid,0); x.returncode=st
    return time.monotonic()-begin,ru,st,out

bad=0
print(f"{'query':6} {'engine':11} {'limit':>6} {'s':>6} {'peak MB':>8} {'CPU s':>6}")
for q in a.only:
    said=set()
    for m in a.memory:
        runs={'iceblood':[a.iceblood,'--no-init','--folder',lake,'--memory',m,'--workers',a.workers,query(q,'iceblood','big')]}
        if a.clickhouse: runs['clickhouse']=[a.clickhouse,'local','--max_threads',a.workers,'--max_memory_usage',m+'000000','--path',tmp.name+'/ch','-q',query(q,'clickhouse',f"file('{files}')")]
        if a.duckdb: runs['duckdb']=[sys.executable,'-c',f"import duckdb;c=duckdb.connect();c.execute(\"set threads={a.workers};set enable_progress_bar=false;set memory_limit='{m}MB';set temp_directory='{tmp.name}/duck'\");print(c.execute(\"{query(q,'duckdb',chr(39)+files+chr(39))}\").fetchall())"]
        for e,cmd in runs.items():
            s,ru,st,out=timed(cmd); got=re.findall(r'-?\d+',re.sub(r'time_us=.*','',out.split('\n',1)[1]) if e=='iceblood' else out) if st==0 and q!='export' else []
            if st==0: said.add(tuple(got))
            elif e=='iceblood': bad+=1
            print(f"{q:6} {e:11} {m:>6} {s:6.2f} {ru.ru_maxrss/1024:8.0f} {ru.ru_utime+ru.ru_stime:6.1f}"+('' if st==0 else '  '+out.strip()[-160:].replace('\n',' ')),flush=True)
    if len(said)>1: bad+=1; print('DIFFER',said)
sys.exit(bad>0)
